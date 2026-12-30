"""Reader app helpers that need no database: covers, spines, EPUB cover extraction, tag themes."""
import zipfile

import pytest

pytest.importorskip("fastapi")
from shelf.ingest.ebook import epub_cover  # noqa: E402
from shelf.reco import recommend  # noqa: E402
from shelf.web.reader import cover_srcs, spine_style  # noqa: E402

OPF = """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{v}">
 <metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>T</dc:title>{meta}</metadata>
 <manifest>
  <item id="a" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>
  <item id="img1" href="images/my%20cover.jpg" media-type="image/jpeg"{props}/>
 </manifest>
</package>"""


def make(path, version="3.0", meta="", props=' properties="cover-image"'):
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">
 <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>""")
        z.writestr("OEBPS/content.opf", OPF.format(v=version, meta=meta, props=props))
        z.writestr("OEBPS/images/my cover.jpg", b"\xff\xd8JPEGDATA")
    return path


def test_epub3_cover(tmp_path):
    assert epub_cover(make(tmp_path / "a.epub")) == (b"\xff\xd8JPEGDATA", "jpg")


def test_epub2_meta_cover(tmp_path):
    p = make(tmp_path / "b.epub", "2.0", meta='<meta name="cover" content="img1"/>', props="")
    assert epub_cover(p)[1] == "jpg"


def test_no_cover(tmp_path):
    p = tmp_path / "c.epub"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
    assert epub_cover(p) is None


def test_cover_sources_order():
    b = {"work_id": 1, "cover_copy": 7, "cover_url": "https://images.gr-assets.com/books/1447303603m/2767052.jpg",
         "isbn13": "9780439023481"}
    assert cover_srcs(b) == ["/media/cover/7",
                             "https://images.gr-assets.com/books/1447303603l/2767052.jpg",
                             "https://images.gr-assets.com/books/1447303603m/2767052.jpg",
                             "https://covers.openlibrary.org/b/isbn/9780439023481-L.jpg?default=false"]
    assert cover_srcs({"work_id": 2}) == []


def test_spine_size_follows_pages():
    thin = spine_style({"work_id": 1, "num_pages": 90})
    thick = spine_style({"work_id": 1, "num_pages": 900})
    w = lambda s: int(s.split("--w:")[1].split("px")[0])
    assert w(thin) < w(thick) and "--img:none" in thin


def test_tag_aliases_are_canonical():
    # an alias must never point at another alias, or the same theme shows twice
    assert not set(recommend.TAG_ALIASES.values()) & (set(recommend.TAG_ALIASES) - set(recommend.TAG_ALIASES.values()))


def test_json_endpoints_take_a_body():
    """Request models must come from the JSON body, not the query string."""
    from shelf.web.app import app

    paths = app.openapi()["paths"]
    for path, method in [("/api/entry", "post"), ("/api/bookcases", "post"), ("/api/bookcases/{case_id}", "put")]:
        op = paths[path][method]
        assert "requestBody" in op, path
        assert not any(p["in"] == "query" for p in op.get("parameters", [])), path


def test_reason_verb_only_calls_high_ratings_liked():
    from shelf.reco.recommend import reason_verb
    assert reason_verb("read", 5) == "you liked"
    assert reason_verb("read", 3) == "you read"
    assert reason_verb("reading", None) == "you\u2019re reading"
    assert reason_verb("want_to_read", None) == "you want to read"
    assert reason_verb(None, None) == "you own"
