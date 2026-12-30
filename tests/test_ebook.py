import struct
import zipfile

import pytest

from shelf.ingest.ebook import UnsupportedFile, extract

from .sample_data import DUNE_13


def make_epub(path, title="Dune", author="Frank Herbert", isbn=DUNE_13, lang="en"):
    opf = f"""<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:title>{title}</dc:title><dc:creator opf:role="aut">{author}</dc:creator>
    <dc:language>{lang}</dc:language><dc:publisher>Ace</dc:publisher><dc:date>2005-08-02</dc:date>
    {f'<dc:identifier opf:scheme="ISBN">{isbn}</dc:identifier>' if isbn else ''}
    <dc:identifier id="id">urn:uuid:1234-abcd</dc:identifier>
    <dc:subject>Science Fiction</dc:subject>
  </metadata><manifest/><spine/>
</package>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""")
        z.writestr("OEBPS/content.opf", opf)
    return path


def make_mobi(path, title="Dune Messiah", author="Frank Herbert", isbn="9780593198469"):
    exth_recs = b""
    for t, v in ((100, author), (104, isbn), (503, title)):
        data = v.encode()
        exth_recs += struct.pack(">II", t, 8 + len(data)) + data
    exth = b"EXTH" + struct.pack(">II", 12 + len(exth_recs), 3) + exth_recs
    mobi_len = 232
    rec0 = bytearray(16 + mobi_len) + exth
    name = b"Dune_Messiah"
    name_off = len(rec0)
    rec0 += name
    rec0[16:20] = b"MOBI"
    rec0[20:24] = struct.pack(">I", mobi_len)
    rec0[84:92] = struct.pack(">II", name_off, len(name))
    rec0[128:132] = struct.pack(">I", 0x40)
    header = bytearray(78 + 8 + 2)
    header[60:68] = b"BOOKMOBI"
    header[76:78] = struct.pack(">H", 1)
    rec0_offset = len(header)
    header[78:82] = struct.pack(">I", rec0_offset)
    path.write_bytes(bytes(header) + bytes(rec0))
    return path


def test_epub_metadata(tmp_path):
    md = extract(make_epub(tmp_path / "dune.epub"))
    assert md.media_type == "epub"
    assert (md.title, md.authors, md.language, md.publisher) == ("Dune", ["Frank Herbert"], "en", "Ace")
    assert md.isbns == [DUNE_13]
    assert md.other_ids["uuid"] == "1234-abcd"
    assert md.subjects == ["Science Fiction"]


def test_mobi_exth_metadata(tmp_path):
    md = extract(make_mobi(tmp_path / "messiah.mobi"))
    assert md.media_type == "mobi"
    assert md.title == "Dune Messiah" and md.authors == ["Frank Herbert"]
    assert md.isbns == ["9780593198469"]


def test_pdf_info_and_filename_fallback(tmp_path):
    p = tmp_path / "Walt Whitman - Leaves of Grass.pdf"
    p.write_bytes(b"%PDF-1.4\n1 0 obj << /Producer (x) >> endobj\nISBN 0-345-33968-1\n")
    md = extract(p)
    assert md.title == "Leaves of Grass" and md.authors == ["Walt Whitman"]
    assert md.isbns == ["9780345339683"]


def test_rejects_unknown_format(tmp_path):
    p = tmp_path / "notes.txt"
    p.write_text("hello")
    with pytest.raises(UnsupportedFile):
        extract(p)
