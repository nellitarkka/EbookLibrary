"""End-to-end: Goodreads files -> staging -> catalog -> enrichment -> quality."""
import pytest

from shelf import quality
from shelf.ingest import goodreads
from shelf.ingest.openlibrary import OpenLibraryClient, enrich_work
from shelf.merge import apply_canonical, assert_fields
from shelf.transform import goodreads as transform

from .sample_data import DUNE_13, HOBBIT_10, write_all

ORDER = ["books", "authors", "works", "series", "genres", "user_id_map", "book_id_map"]


@pytest.fixture(scope="module")
def loaded(conn, tmp_path_factory):
    files = write_all(tmp_path_factory.mktemp("gr"))
    stats = {k: goodreads.load_file(conn, k, files[k]) for k in ORDER}
    stats["interactions"] = goodreads.load_file(conn, "interactions", files["interactions"])
    stats["interactions_csv"] = goodreads.load_file(conn, "interactions_csv", files["interactions_csv"])
    stats["reviews"] = goodreads.load_file(conn, "reviews", files["reviews"], only_known_books=True)
    stats["transform"] = transform.run(conn)
    return stats


def one(conn, sql, *args):
    return conn.execute(sql, args).fetchone()


def test_staging_load_stats_and_rejects(conn, loaded):
    assert loaded["books"] == {"batch_id": loaded["books"]["batch_id"], "read": 9, "loaded": 8, "rejected": 1}
    assert loaded["authors"]["rejected"] == 1                       # author without id
    rej = one(conn, "SELECT reason FROM meta.rejected_record WHERE batch_id = %s", loaded["books"]["batch_id"])
    assert "JSONDecodeError" in rej["reason"]
    batch = one(conn, "SELECT status, file_sha256, rows_loaded FROM meta.load_batch WHERE batch_id = %s",
                loaded["books"]["batch_id"])
    assert batch["status"] == "succeeded" and len(batch["file_sha256"]) == 64 and batch["rows_loaded"] == 8


def test_typing_and_isbn_normalisation(conn, loaded):
    b = one(conn, "SELECT * FROM staging.gr_book WHERE book_id = 1046")
    assert b["isbn_status"] == "valid10" and b["isbn13"] == "978" + HOBBIT_10[:9] + "3"
    assert b["description"] is None and b["publication_month"] is None   # "" -> NULL
    assert one(conn, "SELECT isbn_status FROM staging.gr_book WHERE book_id = 27494")["isbn_status"] == "invalid"
    w = one(conn, "SELECT rating_dist FROM staging.gr_work WHERE work_id = 1540236")
    assert w["rating_dist"]["total"] == 1615
    i = one(conn, "SELECT read_at FROM staging.gr_interaction WHERE user_id = 'u1' AND book_id = 5907")
    assert i["read_at"].year == 2017


def test_csv_interactions_resolved_through_id_maps(conn, loaded):
    rows = conn.execute("SELECT user_id, book_id, rating FROM staging.gr_interaction "
                        "WHERE user_id IN ('u3','u4') ORDER BY 1, 2").fetchall()
    assert [(r["user_id"], r["book_id"], r["rating"]) for r in rows] == [("u3", 34, 0), ("u3", 5907, 4), ("u4", 5907, 5)]


def test_catalog_works_editions_authors(conn, loaded):
    t = loaded["transform"]
    assert t["works"] == 5            # 4 from works file + Leaves of Grass derived from its book
    assert t["editions"] == 7         # orphan edition (no work_id) skipped
    hobbit = one(conn, """SELECT w.* FROM catalog.work w JOIN catalog.external_id x
                          ON x.entity_type='work' AND x.entity_id=w.work_id
                          WHERE x.id_type='goodreads_work' AND x.value='1540236'""")
    assert hobbit["title"] == "The Hobbit, or There and Back Again" and hobbit["first_published_year"] == 1937
    s = one(conn, "SELECT * FROM catalog.v_work_summary WHERE work_id = %s", hobbit["work_id"])
    assert s["authors"] == "J.R.R. Tolkien" and s["edition_count"] == 2
    assert s["genres"][0] == "fantasy, paranormal"
    # 'nophoto' placeholder covers are not stored
    assert one(conn, """SELECT cover_url FROM catalog.edition e JOIN catalog.external_id x
                        ON x.entity_type='edition' AND x.entity_id=e.edition_id
                        WHERE x.id_type='goodreads_book' AND x.value='1046'""")["cover_url"] is None


def test_series_position_parsed_from_title(conn, loaded):
    rows = conn.execute("""SELECT w.title, sw.position_label, sw.position_sort FROM catalog.series_work sw
                           JOIN catalog.series s USING (series_id) JOIN catalog.work w USING (work_id)
                           WHERE s.title = 'Dune Chronicles' ORDER BY sw.position_sort""").fetchall()
    assert [(r["title"], r["position_label"]) for r in rows] == [("Dune", "1"), ("Dune Messiah", "2")]


def test_shelves_filtered_and_isbn_collision_kept_once(conn, loaded):
    labels = {r["label"] for r in conn.execute("SELECT label FROM catalog.subject WHERE scheme='goodreads_shelf'")}
    assert "fantasy" in labels and "to-read" not in labels
    n = one(conn, "SELECT count(*) n FROM catalog.external_id WHERE id_type='isbn13' AND value=%s", DUNE_13)
    assert n["n"] == 1


def test_transform_is_idempotent(conn, loaded):
    assert all(v == 0 for v in transform.run(conn).values())


def test_provenance_trust_ranking(conn, loaded):
    dune = one(conn, "SELECT entity_id FROM catalog.external_id WHERE id_type='goodreads_work' AND value='3634639'")
    wid = dune["entity_id"]
    pages = {
        f"https://openlibrary.org/isbn/{DUNE_13}.json": {"key": "/books/OL1M", "title": "Dune",
                                                         "publishers": ["Ace Books"], "number_of_pages": 617,
                                                         "works": [{"key": "/works/OL893415W"}]},
        "https://openlibrary.org/works/OL893415W.json": {
            "title": "Dune", "first_publish_date": "1965",
            "description": {"type": "/type/text", "value": "Open Library description of Dune."},
            "subjects": ["Science fiction", "Desert"], "authors": [{"author": {"key": "/authors/OL79034A"}}]},
        "https://openlibrary.org/authors/OL79034A.json": {"name": "Frank Herbert"},
    }
    import tempfile
    from pathlib import Path
    client = OpenLibraryClient(cache_dir=Path(tempfile.mkdtemp()), fetcher=pages.get)
    res = enrich_work(conn, client, wid)
    assert res["editions_found"] == 1 and res["work_key"] == "/works/OL893415W"
    w = one(conn, "SELECT description FROM catalog.work WHERE work_id = %s", wid)
    assert w["description"] == "Open Library description of Dune."      # OL (rank 10) beats Goodreads (30)
    assert one(conn, "SELECT count(*) n FROM catalog.v_conflict WHERE entity_id=%s AND field='description'",
               wid)["n"] == 1
    assert one(conn, "SELECT value FROM catalog.external_id WHERE entity_type='author' AND id_type='olid_author'")
    # a user's correction beats every source, and stays traceable
    assert_fields(conn, "work", wid, {"description": "My own blurb."}, "user")
    apply_canonical(conn, "work", wid)
    assert one(conn, "SELECT description FROM catalog.work WHERE work_id=%s", wid)["description"] == "My own blurb."
    assert one(conn, "SELECT count(*) n FROM catalog.assertion WHERE entity_id=%s AND field='description'",
               wid)["n"] == 3


def test_quality_checks_detect_seeded_defects(conn, loaded):
    r = {x["check"]: x for x in quality.run(conn)}
    assert r["book_isbn_invalid_count"]["value"] == 1 and not r["book_isbn_invalid_count"]["passed"]
    assert r["book_without_work_count"]["value"] == 1
    assert r["author_reference_missing_count"]["value"] == 1          # illustrator 999999
    assert r["isbn_collision_count"]["value"] == 1
    assert r["interaction_unknown_book_pct"]["value"] > 0
    assert r["work_without_edition_count"]["value"] == 0
    assert "| staging |" in quality.to_markdown(list(r.values()))
