"""Web console: every page renders against real sample data, and the
information-management features (dataset lifecycle, integrity, lineage,
provenance and curation, quality drill-down, GDPR export) behave correctly."""
import json

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from shelf import library, quality  # noqa: E402
from shelf.datasets.download import sha256_file, target_path  # noqa: E402
from shelf.ingest import goodreads  # noqa: E402
from shelf.transform import goodreads as transform  # noqa: E402
from shelf.web import queries as Q  # noqa: E402
from shelf.web.app import app, get_conn  # noqa: E402

from .sample_data import write_all  # noqa: E402

ORDER = ["books", "authors", "works", "series", "genres", "interactions"]
HOBBIT_GR_WORK = "1540236"


@pytest.fixture(scope="module")
def client(conn, tmp_path_factory):
    files = write_all(tmp_path_factory.mktemp("gr"))
    for k in ORDER:
        goodreads.load_file(conn, k, files[k])
    transform.run(conn)
    quality.run(conn)
    uid = library.create_user(conn, "reader_one", "Reader One")
    library.set_status(conn, uid, hobbit_id(conn), "read", rating=5)

    def override():
        yield conn
    app.dependency_overrides[get_conn] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def hobbit_id(conn) -> int:
    return conn.execute("""SELECT entity_id FROM catalog.external_id WHERE entity_type = 'work'
                           AND id_type = 'goodreads_work' AND value = %s""", (HOBBIT_GR_WORK,)).fetchone()["entity_id"]


@pytest.mark.parametrize("path", ["/console", "/datasets", "/datasets?entity=book&genre=poetry", "/datasets/gr_books_poetry",
                                  "/batches", "/batches?status=failed", "/sources", "/works", "/works?q=hobit",
                                  "/works?issue=no_description", "/conflicts", "/quality", "/jobs", "/users",
                                  "/users/reader_one"])
def test_pages_render(client, path):
    r = client.get(path)
    assert r.status_code == 200, r.text[:500]
    assert "<h1>" in r.text


def test_unknown_things_are_404(client):
    assert client.get("/works/999999").status_code == 404
    assert client.get("/datasets/nope").status_code == 404
    assert client.get("/no-such-page").status_code == 404


def test_fuzzy_search_finds_misspelt_title(client, conn):
    assert any(w["work_id"] == hobbit_id(conn) for w in Q.search_works(conn, "hobit"))
    assert any("Herbert" in (w["authors"] or "") for w in Q.search_works(conn, "herbert"))


def test_batch_page_shows_rejects_and_lineage(client, conn):
    b = conn.execute("""SELECT batch_id FROM meta.load_batch WHERE params->>'kind' = 'books'
                        ORDER BY batch_id DESC LIMIT 1""").fetchone()["batch_id"]
    d = Q.batch_detail(conn, b)
    assert d["rows_rejected"] == 1 and d["reject_reasons"][0]["kind"] == "JSONDecodeError"
    assert d["rows_current"] == d["rows_loaded"]           # nothing reloaded since
    assert "JSONDecodeError" in client.get(f"/batches/{b}").text
    works_batch = conn.execute("""SELECT batch_id FROM meta.load_batch WHERE params->>'kind' = 'works'
                                  ORDER BY batch_id DESC LIMIT 1""").fetchone()["batch_id"]
    fields = {a["field"] for a in Q.batch_detail(conn, works_batch)["assertions"]}
    assert "first_published_year" in fields, "work assertions point back to the works file batch"


def test_dataset_lifecycle_and_integrity(conn, tmp_path):
    ds = "gr_books_poetry"
    state = lambda: next(d for d in Q.dataset_overview(conn, tmp_path) if d["dataset_id"] == ds)
    assert state()["stage"] == "registered" and state()["drift"] is None

    path = target_path(ds, tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"pretend gzip")
    assert state()["stage"] == "downloaded"

    sha = sha256_file(path)
    path.with_name(path.name + ".manifest.json").write_text(json.dumps({"sha256": sha}))
    conn.execute("""INSERT INTO meta.load_batch (dataset_id, source_id, file_path, file_sha256, status, rows_loaded)
                    VALUES (%s, 'goodreads_ucsd', %s, %s, 'succeeded', 10)""", (ds, str(path), sha))
    s = state()
    assert s["stage"] == "loaded" and s["integrity"] == "verified" and s["batch"]["rows_loaded"] == 10

    path.write_bytes(b"different bytes")
    path.with_name(path.name + ".manifest.json").write_text(json.dumps({"sha256": sha256_file(path)}))
    assert state()["integrity"] == "file changed since load"
    conn.rollback()


def test_registry_drift_is_detected(conn):
    conn.execute("UPDATE meta.dataset SET role = 'edited by hand' WHERE dataset_id = 'gr_authors'")
    d = next(d for d in Q.dataset_overview(conn) if d["dataset_id"] == "gr_authors")
    assert d["drift"] == "role"
    conn.rollback()


def test_provenance_marks_winner(conn, client):
    fields = {f["field"]: f for f in Q.provenance(conn, "work", hobbit_id(conn))}
    year = fields["first_published_year"]["values"]
    assert [v["wins"] for v in year] == [True] and year[0]["source_id"] == "goodreads_ucsd"


def test_user_correction_wins_then_withdraws(client, conn):
    wid = hobbit_id(conn)
    r = client.post(f"/works/{wid}/correct", data={"field": "first_published_year", "value": "1938"},
                    follow_redirects=False)
    assert r.status_code == 303
    assert conn.execute("SELECT first_published_year y FROM catalog.work WHERE work_id=%s", (wid,)).fetchone()["y"] == 1938
    year = {f["field"]: f for f in Q.provenance(conn, "work", wid)}["first_published_year"]
    assert year["conflict"] and {v["source_id"]: v["wins"] for v in year["values"]} == {"user": True, "goodreads_ucsd": False}

    client.post(f"/works/{wid}/correct", data={"field": "first_published_year", "action": "withdraw"})
    assert conn.execute("SELECT first_published_year y FROM catalog.work WHERE work_id=%s", (wid,)).fetchone()["y"] == 1937


def test_bad_correction_is_refused(client, conn):
    wid = hobbit_id(conn)
    r = client.post(f"/works/{wid}/correct", data={"field": "first_published_year", "value": "nineteen"},
                    follow_redirects=False)
    assert r.status_code == 303 and "error=" in r.headers["location"]
    r = client.post(f"/works/{wid}/correct", data={"field": "work_id", "value": "1"}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    assert not conn.execute("SELECT 1 FROM catalog.assertion WHERE source_id='user' AND entity_id=%s", (wid,)).fetchone()


def test_quality_run_and_drilldown(client, conn):
    runs = lambda: conn.execute("SELECT count(DISTINCT run_id) n FROM meta.quality_result").fetchone()["n"]
    before = runs()
    assert client.post("/quality/run", follow_redirects=False).status_code == 303
    assert runs() == before + 1
    checks = {c["check"]: c for c in Q.quality_history(conn)}
    assert len(checks["work_description_pct"]["history"]) == before + 1
    assert checks["work_description_pct"]["issue"] == "no_description"
    assert checks["book_isbn_valid_pct"]["direction"] == "min"


def test_sparkline():
    assert Q.sparkline([1]) is None
    pts = Q.sparkline([0, 5, 10]).split()
    assert len(pts) == 3 and pts[0].startswith("0.0,") and pts[-1].startswith("120.0,")


def test_gdpr_export(client):
    r = client.get("/users/reader_one/export.json")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    data = r.json()
    assert data["user"][0]["handle"] == "reader_one"
    assert data["reading"][0]["rating"] == 5 and data["reading_history"]
