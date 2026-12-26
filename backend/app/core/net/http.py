"""HTTP client for tenant-supplied URLs."""

import time
from dataclasses import dataclass

import httpx

from app.core.net.address import OutboundError, resolve_public

MAX_BYTES = 10 * 1024 * 1024
MAX_SECONDS = 60
MAX_REDIRECTS = 3
_REDIRECTS = {301, 302, 303, 307, 308}
# Set by the client, or able to confuse the server about who is being asked.
_OWN_HEADERS = {"host", "content-length", "transfer-encoding", "connection", "accept-encoding"}


@dataclass(frozen=True)
class Response:
    url: str
    status_code: int
    content_type: str
    text: str


def _transport() -> httpx.BaseTransport:
    return httpx.HTTPTransport(retries=0)


def _origin(url: httpx.URL) -> tuple[str, str, int | None]:
    return url.scheme, url.host, url.port


def fetch(
    url: str,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json: object = None,
    content: bytes | None = None,
    max_redirects: int = MAX_REDIRECTS,
) -> Response:
    """Fetch a public http(s) URL, checking every redirect.

    The connection goes to the address that was checked, so a second DNS answer
    cannot redirect it; TLS still verifies the original name. Raises
    ``OutboundError`` for a refused target and ``httpx.HTTPError`` for a failure
    that may be temporary.
    """
    deadline = time.monotonic() + MAX_SECONDS
    try:
        target = httpx.URL(url)
    except httpx.InvalidURL as exc:
        raise OutboundError("The address is not a valid URL") from exc
    sent = {k: str(v) for k, v in (headers or {}).items() if k.lower() not in _OWN_HEADERS}

    with httpx.Client(
        transport=_transport(), timeout=httpx.Timeout(20, connect=10), trust_env=False
    ) as client:
        for _ in range(max_redirects + 1):
            client.cookies.clear()
            if target.scheme not in ("http", "https"):
                raise OutboundError("Only http and https addresses are supported")
            address = resolve_public(target.host, target.port or 443)[0]
            request = client.build_request(
                method,
                target.copy_with(host=address, fragment=None),
                headers={
                    "User-Agent": "Scout.io",
                    **sent,
                    "Host": target.netloc.decode("ascii"),
                    "Accept-Encoding": "identity",
                },
                json=json,
                content=content,
                extensions={"sni_hostname": target.raw_host.decode("ascii")},
            )
            response = client.send(request, stream=True)
            try:
                if response.status_code in _REDIRECTS and "Location" in response.headers:
                    following = target.join(response.headers["Location"])
                    if _origin(following) != _origin(target):
                        sent = {}  # they were meant for the first site
                    if response.status_code in (301, 302, 303) and method != "GET":
                        method, json, content = "GET", None, None
                    target = following
                    continue
                body = _read(response, deadline)
                if response.status_code >= 500 or response.status_code == 429:
                    raise httpx.TransportError(f"The server answered {response.status_code}")
                if response.status_code >= 300:
                    raise OutboundError(f"The server answered {response.status_code}")
                encoding = response.charset_encoding or "utf-8"
                try:
                    text = body.decode(encoding, errors="replace")
                except LookupError:
                    text = body.decode("utf-8", errors="replace")
                return Response(
                    url=str(target.copy_with(userinfo=b"")),
                    status_code=response.status_code,
                    content_type=response.headers.get("Content-Type", "").split(";")[0].lower(),
                    text=text,
                )
            finally:
                response.close()
    raise OutboundError(
        f"More than {max_redirects} redirects" if max_redirects else "The server answered a redirect"
    )


def _read(response: httpx.Response, deadline: float) -> bytes:
    body = bytearray()
    for part in response.iter_bytes(64 * 1024):
        body += part
        if len(body) > MAX_BYTES:
            raise OutboundError(f"The response is larger than {MAX_BYTES // 1024 // 1024} MB")
        if time.monotonic() > deadline:
            raise httpx.ReadTimeout(f"The response took longer than {MAX_SECONDS} seconds")
    return bytes(body)
