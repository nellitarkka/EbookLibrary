"""Uploads, resolution, reading status, lending rules, recommendations."""
import pytest

from shelf import library, worker
from shelf.ingest import goodreads
from shelf.ingest.openlibrary import OpenLibraryClient
from shelf.reco import documents
from shelf.reco.embed import HashingEmbedder, candidates_for_user, embed_stale, similar_works
from shelf.transform import goodreads as transform

from .sample_data import DUNE_13, write_all
from .test_ebook import make_epub, make_mobi


@pytest.fixture(scope="module")
def world(conn, tmp_path_factory):
    files = write_all(tmp_path_factory.mktemp("gr"))
    for k in ["books", "authors", "works", "series", "genres"]:
        goodreads.load_file(conn, k, files[k])
    transform.run(conn)
    users = {h: library.create_user(conn, h) for h in ("alice", "bob", "carol")}
    return {"users": users, "storage": tmp_path_factory.mktemp("storage"), "dir": tmp_path_factory.mktemp("up")}


def work_of(conn, gr_work):
    return conn.execute("SELECT entity_id FROM catalog.external_id WHERE id_type='goodreads_work' AND value=%s",
                        (gr_work,)).fetchone()["entity_id"]


def test_upload_matches_by_isbn_and_dedups(conn, world):
    alice, d, st = world["users"]["alice"], world["dir"], world["storage"]
    f = make_epub(d / "dune.epub", isbn=DUNE_13)
    r = library.upload(conn, alice, f, storage_dir=st)
    assert r["match_method"] == "isbn" and r["work_id"] == work_of(conn, "3634639")
    assert (st / library.storage_key(conn.execute("SELECT sha256 FROM library.copy WHERE copy_id=%s",
                                                  (r["copy_id"],)).fetchone()["sha256"], "epub")).exists()
    again = library.upload(conn, alice, f, storage_dir=st)
    assert again["duplicate"] and again["copy_id"] == r["copy_id"]
    # bob uploads the same bytes: one blob, two copies
    library.upload(conn, world["users"]["bob"], f, storage_dir=st)
    assert conn.execute("SELECT count(*) n FROM library.file_blob").fetchone()["n"] == 1
    assert conn.execute("SELECT count(*) n FROM library.copy").fetchone()["n"] == 2


def test_upload_fuzzy_and_new_work(conn, world):
    alice, d, st = world["users"]["alice"], world["dir"], world["storage"]
    r = library.upload(conn, alice, make_epub(d / "hobbit.epub", title="The Hobbit: or There and Back Again",
                                                author="J. R. R. Tolkien", isbn=None), storage_dir=st)
    assert r["match_method"] == "fuzzy" and r["work_id"] == work_of(conn, "1540236")
    r2 = library.upload(conn, alice, make_mobi(d / "x.mobi", title="A Wizard of Earthsea",
                                               author="Ursula K. Le Guin", isbn="9780547773742"), storage_dir=st)
    assert r2["match_method"] == "created"
    w = conn.execute("SELECT * FROM catalog.v_work_summary WHERE work_id=%s", (r2["work_id"],)).fetchone()
    assert w["title"] == "A Wizard of Earthsea" and w["authors"] == "Ursula K. Le Guin"
    src = conn.execute("SELECT source_id FROM catalog.assertion WHERE entity_type='work' AND entity_id=%s LIMIT 1",
                       (r2["work_id"],)).fetchone()
    assert src["source_id"] == "epub_opf"


def test_reading_status_rules_and_history(conn, world):
    alice, hobbit = world["users"]["alice"], work_of(conn, "1540236")
    library.set_status(conn, alice, hobbit, "want_to_read")
    library.set_status(conn, alice, hobbit, "reading")
    library.set_status(conn, alice, hobbit, "read", rating=5, notes="Lovely")
    e = conn.execute("SELECT * FROM library.reading_entry WHERE user_id=%s AND work_id=%s", (alice, hobbit)).fetchone()
    assert (e["status"], e["rating"], e["notes"]) == ("read", 5, "Lovely") and e["finished_on"]
    hist = [r["to_status"] for r in conn.execute(
        "SELECT to_status FROM library.reading_event WHERE user_id=%s AND work_id=%s ORDER BY event_id", (alice, hobbit))]
    assert hist == ["want_to_read", "reading", "read"]
    import psycopg
    with pytest.raises(psycopg.errors.CheckViolation):        # rating only allowed once read
        conn.execute("INSERT INTO library.reading_entry (user_id, work_id, status, rating) VALUES (%s,%s,'reading',4)",
                     (world["users"]["bob"], hobbit))
    conn.rollback()


def test_lending_rules(conn, world):
    u = world["users"]
    alice_copy = conn.execute("SELECT copy_id FROM library.copy WHERE owner_id=%s ORDER BY copy_id LIMIT 1",
                              (u["alice"],)).fetchone()["copy_id"]
    group = library.create_group(conn, u["alice"], "Book club", [u["bob"]])
    loan = library.lend(conn, alice_copy, u["alice"], u["bob"], group)
    with pytest.raises(library.LendingError, match="already lent"):          # one copy, one reader
        library.lend(conn, alice_copy, u["alice"], u["bob"], group)
    with pytest.raises(library.LendingError, match="only the owner"):
        library.lend(conn, alice_copy, u["bob"], u["carol"], group)
    holder = conn.execute("SELECT holder_id, is_lent_out FROM library.v_copy_holder WHERE copy_id=%s",
                          (alice_copy,)).fetchone()
    assert holder == {"holder_id": u["bob"], "is_lent_out": True}
    library.return_loan(conn, loan)
    with pytest.raises(library.LendingError, match="belong to group"):       # carol is not in the group
        library.lend(conn, alice_copy, u["alice"], u["carol"], group)
    assert library.lend(conn, alice_copy, u["alice"], u["bob"], group)
    visible = conn.execute("SELECT DISTINCT owner_id FROM library.v_visible_copy WHERE viewer_id=%s",
                           (u["bob"],)).fetchall()
    assert [r["owner_id"] for r in visible] == [u["alice"]]


def test_documents_embeddings_and_retrieval(conn, world):
    assert documents.build(conn) >= 5
    doc = conn.execute("SELECT document FROM reco.work_document WHERE work_id=%s",
                       (work_of(conn, "3634639"),)).fetchone()["document"]
    assert "Authors: Frank Herbert" in doc and "Series: Dune Chronicles #1" in doc
    assert embed_stale(conn, HashingEmbedder()) >= 5
    assert embed_stale(conn, HashingEmbedder()) == 0                 # nothing stale
    sims = similar_works(conn, work_of(conn, "3634639"), k=1)
    assert sims[0]["title"] == "Dune Messiah"
    # bob rated Dune highly; alice (friend) should get Dune Messiah ranked first
    bob, alice = world["users"]["bob"], world["users"]["alice"]
    library.set_status(conn, bob, work_of(conn, "3634639"), "read", rating=5)
    library.set_status(conn, alice, work_of(conn, "3634639"), "read", rating=5)
    cands = candidates_for_user(conn, alice, k=3)
    assert cands[0]["title"] == "Dune Messiah"
    assert {e["why"] for e in cands[0]["evidence"]} == {"own", "friend"}


def test_worker_processes_upload_jobs(conn, world, tmp_path):
    client = OpenLibraryClient(cache_dir=tmp_path, fetcher=lambda url: None)    # OL knows nothing
    assert worker.run_all(conn, client) >= 1
    assert conn.execute("SELECT count(*) n FROM meta.job WHERE status <> 'done'").fetchone()["n"] == 0


def test_user_data_export(conn, world):
    data = library.export_user_data(conn, world["users"]["alice"])
    assert data["user"][0]["handle"] == "alice" and data["copies"] and data["loans"] and data["reading_history"]
