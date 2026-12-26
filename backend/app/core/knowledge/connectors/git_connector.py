import os
import re
import subprocess
import tempfile
from pathlib import Path

import httpx

from app.core.knowledge.connectors.base import BaseKnowledgeConnector, ConnectorConfig
from app.core.knowledge.connectors.registry import ConnectorRegistry
from app.core.net import OutboundError, resolve_public

DEFAULT_EXTENSIONS = [".md", ".py", ".js", ".ts", ".txt", ".rst"]
MAX_FILE_KB = 1024
MAX_FILES = 5_000
TIMEOUT_SECONDS = 180


def _https_options(uri: str) -> list[str]:
    try:
        url = httpx.URL(uri)
    except httpx.InvalidURL as exc:
        raise OutboundError("The repository address is not valid") from exc
    if url.scheme != "https":
        raise OutboundError("Only https repository addresses are supported")
    port = url.port or 443
    address = resolve_public(url.host, port)[0]
    pinned = f"[{address}]" if ":" in address else address
    return [
        "-c", "protocol.https.allow=always",
        "-c", "http.followRedirects=false",
        # Connect to the address that was checked.
        "-c", f"http.curloptResolve={url.host}:{port}:{pinned}",
    ]  # fmt: skip


def clone(uri: str, branch: str, target: str, options: list[str]) -> None:
    if not re.fullmatch(r"[\w./+-]{1,200}", branch) or branch.startswith("-"):
        raise OutboundError("The branch name is not valid")
    command = [
        "git",
        "-c", "protocol.allow=never",
        # A link in the repository must not lead to files on this machine.
        "-c", "core.symlinks=false",
        "-c", "core.hooksPath=/dev/null",
        *options,
        "clone", "--quiet", "--depth=1", "--single-branch", "--no-tags",
        f"--branch={branch}", "--", uri, target,
    ]  # fmt: skip
    environment = {
        **{k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP")},
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    try:
        done = subprocess.run(
            command, env=environment, capture_output=True, timeout=TIMEOUT_SECONDS, check=False
        )
    except subprocess.TimeoutExpired:
        # Not chained: the original error holds the address, which may have a token.
        raise OutboundError(f"Cloning took longer than {TIMEOUT_SECONDS} seconds") from None
    if done.returncode != 0:
        raise OutboundError("The repository or branch could not be cloned")


class GitConnector(BaseKnowledgeConnector):
    connector_type = "git"

    def validate(self, config: ConnectorConfig) -> bool:
        return bool(config.uri)

    def sync(self, config: ConnectorConfig) -> list[tuple[str, dict]]:
        options = config.config
        extensions = {str(e).lower() for e in options.get("include_extensions") or DEFAULT_EXTENSIONS}
        try:
            size_limit = min(int(options.get("max_file_size_kb") or 100), MAX_FILE_KB) * 1024
        except (TypeError, ValueError) as exc:
            raise OutboundError("The file size limit must be a number") from exc

        git_options = _https_options(config.uri)
        with tempfile.TemporaryDirectory(prefix="scout_git_", ignore_cleanup_errors=True) as folder:
            clone(config.uri, str(options.get("branch") or "main"), folder, git_options)
            chunks = []
            root = Path(folder)
            for path in sorted(root.rglob("*")):
                relative = path.relative_to(root)
                if relative.parts[0] == ".git" or path.suffix.lower() not in extensions:
                    continue
                if path.is_symlink() or not path.is_file() or path.stat().st_size > size_limit:
                    continue
                if len(chunks) >= MAX_FILES:
                    raise OutboundError(f"The repository has more than {MAX_FILES} matching files")
                content = path.read_text(encoding="utf-8", errors="ignore")
                if content.strip():
                    chunks.append((f"{relative.as_posix()}\n{content}", {}))
            return chunks


ConnectorRegistry.register("git", GitConnector)
