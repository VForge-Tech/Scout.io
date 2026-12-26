"""Plain text from web pages and uploaded files."""

import os
import re
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from uuid import UUID
from xml.etree import ElementTree

from app.core.net import OutboundError

UPLOAD_PREFIX = "/uploads/"
MAX_DOCX_XML = 50 * 1024 * 1024
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def upload_root() -> Path:
    return Path(os.getenv("UPLOAD_DIR", "/tmp/scout_uploads"))


class _Page(HTMLParser):
    HIDDEN = {"script", "style", "noscript", "template", "svg", "head"}
    BREAKS = {"p", "div", "li", "br", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.hidden = 0  # </head> is optional
        elif tag in self.HIDDEN:
            self.hidden += 1
        elif tag in self.BREAKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN and self.hidden:
            self.hidden -= 1
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    page = _Page()
    page.feed(html)
    page.close()
    lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(page.parts).split("\n"))
    return "\n".join(line for line in lines if line)


def read_upload(uri: str, organization_id: UUID | str) -> str:
    """Text of a file this organization uploaded, by the address uploading returned."""
    owner = (upload_root() / str(organization_id)).resolve()
    path = (upload_root() / uri.removeprefix(UPLOAD_PREFIX)).resolve()
    if not path.is_relative_to(owner):
        raise OutboundError("The file does not belong to this organization")
    if not path.is_file():
        raise OutboundError("The uploaded file is not available to the worker")
    kind = path.suffix.lower()
    if kind == ".pdf":
        text = _pdf(path)
    elif kind == ".docx":
        text = _docx(path)
    else:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip():
        raise OutboundError("No text was found in the file. Scanned pages are not supported")
    return text


def _pdf(path: Path) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    except PyPdfError as exc:
        raise OutboundError("The PDF could not be read") from exc


def _docx(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            if archive.getinfo("word/document.xml").file_size > MAX_DOCX_XML:
                raise OutboundError("The document is too large")
            root = ElementTree.fromstring(archive.read("word/document.xml"))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError) as exc:
        raise OutboundError("The document could not be read") from exc
    return "\n".join(
        "".join(run.text or "" for run in paragraph.iter(f"{_WORD}t"))
        for paragraph in root.iter(f"{_WORD}p")
    )
