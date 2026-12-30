"""Metadata extraction from uploaded ebook files (EPUB, MOBI/AZW3, PDF).

Only the standard library is used. The goal is identification, not
rendering: title, creators, language and above all identifiers (ISBN),
which the resolver uses to link the file to a catalogue edition.
"""
from __future__ import annotations

import posixpath
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from ..ids import normalize_isbn

NS = {"c": "urn:oasis:names:tc:opendocument:xmlns:container",
      "opf": "http://www.idpf.org/2007/opf",
      "dc": "http://purl.org/dc/elements/1.1/"}


@dataclass
class FileMetadata:
    media_type: str
    title: str | None = None
    authors: list[str] = field(default_factory=list)
    language: str | None = None
    publisher: str | None = None
    date: str | None = None
    description: str | None = None
    subjects: list[str] = field(default_factory=list)
    isbns: list[str] = field(default_factory=list)       # normalised ISBN-13s
    other_ids: dict[str, str] = field(default_factory=dict)

    def add_isbn(self, raw: str | None) -> None:
        if (n := normalize_isbn(raw)) and n not in self.isbns:
            self.isbns.append(n)


class UnsupportedFile(Exception):
    pass


def sniff(path: Path) -> str:
    with open(path, "rb") as fh:
        head = fh.read(68)
    if head.startswith(b"%PDF"):
        return "pdf"
    if head[60:68] == b"BOOKMOBI":
        return "azw3" if path.suffix.lower() in (".azw3", ".azw") else "mobi"
    if head.startswith(b"PK") and zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            if "mimetype" in z.namelist() and z.read("mimetype").strip() == b"application/epub+zip":
                return "epub"
    raise UnsupportedFile(f"not an EPUB/MOBI/AZW3/PDF file: {path.name}")


def extract(path: str | Path) -> FileMetadata:
    path = Path(path)
    kind = sniff(path)
    md = {"epub": read_epub, "mobi": read_mobi, "azw3": read_mobi, "pdf": read_pdf}[kind](path)
    md.media_type = kind
    if not md.title:   # last resort: "Author - Title.ext"
        stem = path.stem.replace("_", " ")
        if " - " in stem:
            author, md.title = (p.strip() for p in stem.split(" - ", 1))
            md.authors = md.authors or [author]
        else:
            md.title = stem.strip()
    return md


# ---------------------------------------------------------------- EPUB
def read_epub(path: Path) -> FileMetadata:
    md = FileMetadata("epub")
    with zipfile.ZipFile(path) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        opf_path = container.find(".//c:rootfile", NS).get("full-path")
        meta = ET.fromstring(z.read(opf_path)).find("opf:metadata", NS)
    if meta is None:
        return md

    def texts(tag):
        return [e.text.strip() for e in meta.findall(f"dc:{tag}", NS) if e.text and e.text.strip()]

    md.title = (texts("title") or [None])[0]
    md.authors = texts("creator")
    md.language = (texts("language") or [None])[0]
    md.publisher = (texts("publisher") or [None])[0]
    md.date = (texts("date") or [None])[0]
    md.description = (texts("description") or [None])[0]
    md.subjects = texts("subject")
    for e in meta.findall("dc:identifier", NS):
        value = (e.text or "").strip()
        scheme = (e.get(f"{{{NS['opf']}}}scheme") or "").lower()
        low = value.lower()
        if scheme == "isbn" or low.startswith(("urn:isbn:", "isbn:")) or normalize_isbn(value):
            md.add_isbn(value.split(":")[-1])
        elif low.startswith("urn:uuid:") or scheme == "uuid":
            md.other_ids["uuid"] = value.split(":")[-1]
        elif scheme or ":" in value:
            md.other_ids[scheme or value.split(":")[0].lower()] = value
    return md


IMAGE_TYPES = {"image/jpeg": "jpg", "image/jpg": "jpg", "image/png": "png", "image/gif": "gif", "image/webp": "webp"}
MAX_COVER_BYTES = 5 * 1024 * 1024


def epub_cover(path: str | Path) -> tuple[bytes, str] | None:
    """The cover image of an EPUB as (bytes, extension), or None.

    EPUB 3 marks it with properties="cover-image"; EPUB 2 with
    <meta name="cover" content="ITEM-ID">; otherwise take an image item whose
    id or file name says "cover".
    """
    try:
        with zipfile.ZipFile(path) as z:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            opf_path = container.find(".//c:rootfile", NS).get("full-path")
            opf = ET.fromstring(z.read(opf_path))
            items = [i for i in opf.findall("opf:manifest/opf:item", NS)
                     if (i.get("media-type") or "").lower() in IMAGE_TYPES]
            meta_id = next((m.get("content") for m in opf.findall("opf:metadata/opf:meta", NS)
                            if m.get("name") == "cover"), None)
            # (Elements without children are falsy, so compare with None explicitly.)
            item = None
            for test in (lambda i: "cover-image" in (i.get("properties") or "").split(),
                         lambda i: meta_id is not None and i.get("id") == meta_id,
                         lambda i: "cover" in (i.get("id", "") + i.get("href", "")).lower()):
                item = next((i for i in items if test(i)), None)
                if item is not None:
                    break
            if item is None:
                return None
            base = opf_path.rsplit("/", 1)[0] + "/" if "/" in opf_path else ""
            href = posixpath.normpath(base + unquote(item.get("href")))
            info = z.getinfo(href)
            if info.file_size > MAX_COVER_BYTES:
                return None
            return z.read(info), IMAGE_TYPES[item.get("media-type").lower()]
    except (KeyError, AttributeError, ET.ParseError, zipfile.BadZipFile, OSError):
        return None


# ---------------------------------------------------------------- MOBI / AZW3
EXTH = {100: "author", 101: "publisher", 103: "description", 104: "isbn", 105: "subject",
        106: "date", 113: "asin", 503: "title", 524: "language"}


def read_mobi(path: Path) -> FileMetadata:
    md = FileMetadata("mobi")
    data = path.read_bytes()
    rec0 = struct.unpack(">I", data[78:82])[0]          # offset of record 0 from the PDB record list
    if data[rec0 + 16:rec0 + 20] != b"MOBI":
        return md
    mobi_len, = struct.unpack(">I", data[rec0 + 20:rec0 + 24])
    name_off, name_len = struct.unpack(">II", data[rec0 + 84:rec0 + 92])
    md.title = data[rec0 + name_off:rec0 + name_off + name_len].decode("utf-8", "replace") or None
    exth_flags, = struct.unpack(">I", data[rec0 + 128:rec0 + 132])
    if exth_flags & 0x40:
        pos = rec0 + 16 + mobi_len
        if data[pos:pos + 4] == b"EXTH":
            count, = struct.unpack(">I", data[pos + 8:pos + 12])
            pos += 12
            for _ in range(count):
                rtype, rlen = struct.unpack(">II", data[pos:pos + 8])
                val = data[pos + 8:pos + rlen].decode("utf-8", "replace").strip()
                pos += rlen
                key = EXTH.get(rtype)
                if key == "author":
                    md.authors.append(val)
                elif key == "isbn":
                    md.add_isbn(val)
                elif key == "subject":
                    md.subjects.append(val)
                elif key == "asin":
                    md.other_ids["asin"] = val
                elif key == "title":
                    md.title = val
                elif key:
                    setattr(md, key, val)
    return md


# ---------------------------------------------------------------- PDF
def read_pdf(path: Path) -> FileMetadata:
    """Best effort: the uncompressed Info dictionary + any ISBN in the first 2 MB."""
    md = FileMetadata("pdf")
    head = path.read_bytes()[:2_000_000]
    for key, attr in ((b"Title", "title"), (b"Author", "authors")):
        m = re.search(rb"/" + key + rb"\s*\(((?:\\.|[^\\)])*)\)", head)
        if m:
            val = m.group(1).decode("latin-1").replace("\\(", "(").replace("\\)", ")").strip()
            if val:
                setattr(md, attr, [val] if attr == "authors" else val)
    for m in re.finditer(rb"ISBN(?:-1[03])?:?\s*([0-9Xx][0-9Xx \-]{8,16}[0-9Xx])", head):
        md.add_isbn(m.group(1).decode())
    return md
