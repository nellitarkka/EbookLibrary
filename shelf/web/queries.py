"""Read models for the web console.

All SQL used by the web pages lives here, separate from the routes, so each
query can be tested on its own and the pages stay thin. The console is about
information management: which datasets exist and in what state, where every
row came from (lineage), which source each canonical value came from
(provenance), and how good the data is (quality).
"""
from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from .. import config
from ..datasets import catalog
from ..datasets.download import target_path
from ..ingest.goodreads import SPECS
from ..merge import FIELDS
from ..quality import CHECKS as QUALITY_CHECKS

PAGE_SIZE = 50

# Staging tables too large to count per batch (hundreds of millions of rows, no batch index).
LARGE_TABLES = {"staging.gr_interaction", "staging.gr_review"}

LAYER_TABLES = {
    "staging": ["gr_book", "gr_author", "gr_work", "gr_series", "gr_genre", "gr_interaction",
                "gr_review", "gr_user_id_map", "gr_book_id_map"],
    "catalog": ["work", "edition", "author", "series", "subject", "work_subject", "external_id", "assertion"],
    "library": ["app_user", "file_blob", "copy", "reading_entry", "friend_group", "loan"],
    "reco": ["work_document", "work_embedding", "recommendation"],
}


def _rows(conn, sql: str, params=None) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params)]


def _one(conn, sql: str, params=None) -> dict | None:
    r = conn.execute(sql, params).fetchone()
    return dict(r) if r else None


# ------------------------------------------------------------------ overview
def table_count(conn, qualified: str) -> tuple[int, bool]:
    """(row count, is_estimate). Exact for small tables, planner estimate for big ones."""
    est = conn.execute("SELECT reltuples::bigint AS n FROM pg_class WHERE oid = %s::regclass",
                       (qualified,)).fetchone()["n"]
    if est is not None and est > 200_000:
        return est, True
    return conn.execute(f"SELECT count(*) AS n FROM {qualified}").fetchone()["n"], False


def layer_counts(conn) -> dict[str, list[dict]]:
    out = {}
    for schema, tables in LAYER_TABLES.items():
        out[schema] = []
        for t in tables:
            n, est = table_count(conn, f"{schema}.{t}")
            out[schema].append({"table": t, "rows": n, "estimate": est})
    return out


def latest_quality(conn) -> dict | None:
    run = _one(conn, """SELECT run_id, max(measured_at) AS at FROM meta.quality_result
                        GROUP BY run_id ORDER BY at DESC LIMIT 1""")
    if not run:
        return None
    results = _rows(conn, """SELECT * FROM meta.quality_result WHERE run_id = %(r)s
                             ORDER BY layer, check_name""", {"r": run["run_id"]})
    return {"run_id": run["run_id"], "at": run["at"], "results": results,
            "failed": sum(not r["passed"] for r in results)}


def job_summary(conn) -> list[dict]:
    return _rows(conn, "SELECT kind, status, count(*) AS n FROM meta.job GROUP BY 1, 2 ORDER BY 1, 2")


# ------------------------------------------------------------------ datasets
def _manifest(path: Path) -> dict | None:
    m = path.with_name(path.name + ".manifest.json")
    if not m.exists():
        return None
    try:
        return json.loads(m.read_text())
    except (OSError, ValueError):
        return {"error": "unreadable manifest"}


def local_file_state(dataset_id: str, data_dir: Path | None = None) -> dict:
    """What is on disk for a dataset: nothing, a partial download, or a file with a manifest."""
    path = target_path(dataset_id, data_dir or config.DATA_DIR)
    part = path.with_suffix(path.suffix + ".part")
    if path.exists():
        return {"state": "downloaded", "path": str(path), "bytes": path.stat().st_size, "manifest": _manifest(path)}
    if part.exists():
        return {"state": "partial", "path": str(part), "bytes": part.stat().st_size, "manifest": None}
    return {"state": "absent", "path": str(path), "bytes": None, "manifest": None}


REGISTRY_COLS = ["source_id", "title", "url", "entity", "file_format", "approx_bytes",
                 "approx_records", "genre_subset", "role", "loader"]


def dataset_overview(conn, data_dir: Path | None = None) -> list[dict]:
    """The registry (code) joined with the database copy, files on disk and load batches.

    Lifecycle per dataset: registered -> downloaded -> loaded. Integrity compares
    the SHA-256 in the download manifest with the SHA-256 the last load recorded.
    """
    db_rows = {r["dataset_id"]: r for r in _rows(conn, "SELECT * FROM meta.dataset")}
    batches = {r["dataset_id"]: r for r in _rows(conn, """
        SELECT DISTINCT ON (dataset_id) dataset_id, batch_id AS last_batch, status AS last_status,
               file_sha256 AS last_sha, finished_at AS last_loaded_at,
               count(*) OVER w AS batch_count,
               sum(rows_loaded) FILTER (WHERE status = 'succeeded') OVER w AS rows_loaded,
               sum(rows_rejected) OVER w AS rows_rejected
        FROM meta.load_batch WHERE dataset_id IS NOT NULL
        WINDOW w AS (PARTITION BY dataset_id)
        ORDER BY dataset_id, batch_id DESC""")}
    out = []
    for d in catalog.DATASETS:
        reg = asdict(d)
        row = db_rows.get(d.dataset_id)
        drift = ("missing in database" if row is None else
                 ", ".join(c for c in REGISTRY_COLS if row[c] != reg[c]) or None)
        local = local_file_state(d.dataset_id, data_dir)
        b = batches.get(d.dataset_id)
        manifest_sha = (local["manifest"] or {}).get("sha256")
        if not b:
            integrity = None
        elif not manifest_sha:
            integrity = "unverified"
        else:
            integrity = "verified" if manifest_sha == b["last_sha"] else "file changed since load"
        stage = "loaded" if b and b["last_status"] == "succeeded" else (
            "downloaded" if local["state"] == "downloaded" else "registered")
        out.append({**reg, "drift": drift, "local": local, "batch": b, "integrity": integrity, "stage": stage})
    return out


def dataset_detail(conn, dataset_id: str, data_dir: Path | None = None) -> dict | None:
    if dataset_id not in catalog.BY_ID:
        return None
    ds = next(d for d in dataset_overview(conn, data_dir) if d["dataset_id"] == dataset_id)
    ds["source"] = _one(conn, "SELECT * FROM meta.source WHERE source_id = %(s)s", {"s": ds["source_id"]})
    ds["batches"] = _rows(conn, """SELECT *, finished_at - started_at AS took FROM meta.load_batch
                                   WHERE dataset_id = %(d)s ORDER BY batch_id DESC""", {"d": dataset_id})
    return ds


# ------------------------------------------------------------------ lineage
def batches(conn, status: str | None = None, page: int = 1) -> list[dict]:
    return _rows(conn, """
        SELECT b.*, b.finished_at - b.started_at AS took, b.params->>'kind' AS kind
        FROM meta.load_batch b
        WHERE %(st)s::text IS NULL OR b.status = %(st)s
        ORDER BY b.batch_id DESC LIMIT %(lim)s OFFSET %(off)s""",
                 {"st": status, "lim": PAGE_SIZE, "off": (page - 1) * PAGE_SIZE})


def batch_detail(conn, batch_id: int, page: int = 1) -> dict | None:
    b = _one(conn, """SELECT b.*, b.finished_at - b.started_at AS took, b.params->>'kind' AS kind,
                             d.title AS dataset_title
                      FROM meta.load_batch b LEFT JOIN meta.dataset d USING (dataset_id)
                      WHERE batch_id = %(b)s""", {"b": batch_id})
    if not b:
        return None
    b["reject_reasons"] = _rows(conn, """
        SELECT split_part(reason, ':', 1) AS kind, count(*) AS n, min(line_no) AS first_line
        FROM meta.rejected_record WHERE batch_id = %(b)s GROUP BY 1 ORDER BY 2 DESC""", {"b": batch_id})
    b["rejects"] = _rows(conn, """
        SELECT line_no, reason, left(payload, 400) AS payload, length(payload) AS payload_len
        FROM meta.rejected_record WHERE batch_id = %(b)s ORDER BY line_no
        LIMIT %(lim)s OFFSET %(off)s""", {"b": batch_id, "lim": PAGE_SIZE, "off": (page - 1) * PAGE_SIZE})
    # Upserts re-stamp batch_id, so this shows how much of the batch is still the current version.
    spec = SPECS.get(b["kind"] or "")
    b["staging_table"] = spec.table if spec else None
    if spec and spec.table not in LARGE_TABLES:
        b["rows_current"] = conn.execute(f"SELECT count(*) AS n FROM {spec.table} WHERE batch_id = %(b)s",
                                         {"b": batch_id}).fetchone()["n"]
    else:
        b["rows_current"] = None
    b["assertions"] = _rows(conn, """SELECT entity_type, field, count(*) AS n FROM catalog.assertion
                                     WHERE batch_id = %(b)s GROUP BY 1, 2 ORDER BY 1, 2""", {"b": batch_id})
    return b


# ------------------------------------------------------------------ sources
def sources(conn) -> list[dict]:
    return _rows(conn, """
        SELECT s.*,
               (SELECT count(*) FROM meta.dataset d WHERE d.source_id = s.source_id) AS datasets,
               (SELECT count(*) FROM meta.load_batch b WHERE b.source_id = s.source_id) AS batches,
               (SELECT count(*) FROM catalog.assertion a WHERE a.source_id = s.source_id) AS assertions,
               (SELECT count(*) FROM catalog.external_id x WHERE x.source_id = s.source_id) AS external_ids,
               (SELECT count(*) FROM catalog.work_subject ws WHERE ws.source_id = s.source_id) AS subjects
        FROM meta.source s ORDER BY s.trust_rank, s.source_id""")


# ------------------------------------------------------------------ catalogue
# Data-quality drill-downs: each maps a quality check to the works it counts.
ISSUES = {
    "no_description": ("Works without a description", "w.description IS NULL"),
    "no_author": ("Works without an author",
                  "NOT EXISTS (SELECT 1 FROM catalog.work_author wa WHERE wa.work_id = w.work_id)"),
    "no_subject": ("Works without a subject",
                   "NOT EXISTS (SELECT 1 FROM catalog.work_subject ws WHERE ws.work_id = w.work_id)"),
    "no_edition": ("Works without an edition",
                   "NOT EXISTS (SELECT 1 FROM catalog.edition e WHERE e.work_id = w.work_id)"),
    "conflict": ("Works where sources disagree",
                 "EXISTS (SELECT 1 FROM catalog.v_conflict c WHERE c.entity_type = 'work' AND c.entity_id = w.work_id)"),
    "duplicate": ("Possible duplicate works (same title key and author)",
                  """EXISTS (SELECT 1 FROM catalog.work w2 JOIN catalog.work_author a2 USING (work_id)
                             JOIN catalog.work_author a1 ON a1.author_id = a2.author_id AND a1.work_id = w.work_id
                             WHERE w2.title_key = w.title_key AND w2.work_id <> w.work_id)"""),
}
CHECK_TO_ISSUE = {
    "work_description_pct": "no_description", "work_without_author_pct": "no_author",
    "work_genre_pct": "no_subject", "work_without_edition_count": "no_edition",
    "field_conflict_count": "conflict", "possible_duplicate_work_count": "duplicate",
}


def search_works(conn, q: str | None = None, issue: str | None = None, page: int = 1) -> list[dict]:
    where, order, params = ["TRUE"], "w.work_id", {"lim": PAGE_SIZE, "off": (page - 1) * PAGE_SIZE}
    if q:
        params["q"] = q
        where.append("""(w.title_key %% catalog.norm_key(%(q)s)
                         OR w.title_key LIKE '%%' || catalog.norm_key(%(q)s) || '%%'
                         OR EXISTS (SELECT 1 FROM catalog.work_author wa JOIN catalog.author a USING (author_id)
                                    WHERE wa.work_id = w.work_id AND a.name_key LIKE '%%' || catalog.norm_key(%(q)s) || '%%'))""")
        order = "similarity(w.title_key, catalog.norm_key(%(q)s)) DESC, w.work_id"
    if issue in ISSUES:
        where.append(ISSUES[issue][1])
    return _rows(conn, f"""
        SELECT s.*, w.description IS NOT NULL AS has_description
        FROM catalog.work w JOIN catalog.v_work_summary s USING (work_id)
        WHERE {' AND '.join(where)}
        ORDER BY {order} LIMIT %(lim)s OFFSET %(off)s""", params)


def provenance(conn, entity_type: str, entity_id: int) -> list[dict]:
    """Every field with every source's value; the winner is the most trusted non-null one."""
    rows = _rows(conn, """
        SELECT a.field, a.value, a.source_id, s.trust_rank, a.batch_id, a.retrieved_at,
               (cur.source_id = a.source_id) AS wins
        FROM catalog.assertion a
        JOIN meta.source s USING (source_id)
        LEFT JOIN catalog.v_current_assertion cur
               ON cur.entity_type = a.entity_type AND cur.entity_id = a.entity_id AND cur.field = a.field
        WHERE a.entity_type = %(t)s AND a.entity_id = %(i)s
        ORDER BY a.field, s.trust_rank""", {"t": entity_type, "i": entity_id})
    fields: dict[str, dict] = {}
    for r in rows:
        f = fields.setdefault(r["field"], {"field": r["field"], "values": [], "conflict": False})
        f["values"].append(r)
    for f in fields.values():
        distinct = {json.dumps(v["value"], sort_keys=True) for v in f["values"] if v["value"] is not None}
        f["conflict"] = len(distinct) > 1
    return list(fields.values())


def work_detail(conn, work_id: int) -> dict | None:
    w = _one(conn, "SELECT * FROM catalog.work WHERE work_id = %(w)s", {"w": work_id})
    if not w:
        return None
    p = {"w": work_id}
    w["authors"] = _rows(conn, """SELECT a.author_id, a.name, wa.role FROM catalog.work_author wa
                                  JOIN catalog.author a USING (author_id) WHERE wa.work_id = %(w)s
                                  ORDER BY wa.position, a.name""", p)
    w["editions"] = _rows(conn, """
        SELECT e.*, (SELECT string_agg(x.id_type || ':' || x.value, ' ' ORDER BY x.id_type)
                     FROM catalog.external_id x
                     WHERE x.entity_type = 'edition' AND x.entity_id = e.edition_id) AS ids,
               (SELECT count(*) FROM library.copy c WHERE c.edition_id = e.edition_id) AS copies
        FROM catalog.edition e WHERE e.work_id = %(w)s ORDER BY e.pub_year NULLS LAST, e.edition_id""", p)
    w["series"] = _rows(conn, """SELECT s.series_id, s.title, sw.position_label FROM catalog.series_work sw
                                 JOIN catalog.series s USING (series_id) WHERE sw.work_id = %(w)s""", p)
    w["subjects"] = _rows(conn, """
        SELECT s.scheme, ws.source_id, array_agg(s.label ORDER BY ws.weight DESC) AS labels
        FROM catalog.work_subject ws JOIN catalog.subject s USING (subject_id)
        WHERE ws.work_id = %(w)s GROUP BY 1, 2 ORDER BY 1, 2""", p)
    w["external_ids"] = _rows(conn, """SELECT id_type, value, source_id, created_at FROM catalog.external_id
                                       WHERE entity_type = 'work' AND entity_id = %(w)s ORDER BY id_type""", p)
    w["provenance"] = provenance(conn, "work", work_id)
    w["editable_fields"] = list(FIELDS["work"][2])
    w["usage"] = _one(conn, """SELECT
        (SELECT count(*) FROM library.reading_entry WHERE work_id = %(w)s) AS readers,
        (SELECT count(*) FROM library.copy c JOIN catalog.edition e USING (edition_id) WHERE e.work_id = %(w)s) AS copies,
        (SELECT count(*) FROM staging.gr_book b WHERE b.work_id IN (
            SELECT x.value::bigint FROM catalog.external_id x
            WHERE x.entity_type = 'work' AND x.id_type = 'goodreads_work' AND x.entity_id = %(w)s)) AS source_editions""", p)
    w["document"] = _one(conn, "SELECT document, doc_sha256, built_at FROM reco.work_document WHERE work_id = %(w)s", p)
    w["embeddings"] = _rows(conn, """
        SELECT e.model_id, e.created_at, (d.doc_sha256 IS DISTINCT FROM e.doc_sha256) AS stale
        FROM reco.work_embedding e LEFT JOIN reco.work_document d USING (work_id)
        WHERE e.work_id = %(w)s""", p)
    return w


def conflicts(conn, field: str | None = None, page: int = 1) -> list[dict]:
    return _rows(conn, """
        SELECT c.*, cur.source_id AS winner,
               CASE c.entity_type WHEN 'work' THEN (SELECT title FROM catalog.work WHERE work_id = c.entity_id)
                                  WHEN 'edition' THEN (SELECT title FROM catalog.edition WHERE edition_id = c.entity_id)
                                  WHEN 'author' THEN (SELECT name FROM catalog.author WHERE author_id = c.entity_id)
               END AS label,
               CASE c.entity_type WHEN 'edition' THEN (SELECT work_id FROM catalog.edition WHERE edition_id = c.entity_id)
                                  WHEN 'work' THEN c.entity_id END AS work_id
        FROM catalog.v_conflict c
        LEFT JOIN catalog.v_current_assertion cur USING (entity_type, entity_id, field)
        WHERE %(f)s::text IS NULL OR c.field = %(f)s
        ORDER BY c.entity_type, c.field, c.entity_id LIMIT %(lim)s OFFSET %(off)s""",
                 {"f": field, "lim": PAGE_SIZE, "off": (page - 1) * PAGE_SIZE})


def conflict_fields(conn) -> list[dict]:
    return _rows(conn, "SELECT entity_type, field, count(*) AS n FROM catalog.v_conflict GROUP BY 1, 2 ORDER BY 3 DESC")


# ------------------------------------------------------------------ quality
def quality_history(conn, runs: int = 20) -> list[dict]:
    """Latest result per check plus its last `runs` values, oldest first, for a trend line."""
    direction = {name: d for name, _layer, _sql, _t, d, _detail in QUALITY_CHECKS}
    rows = _rows(conn, """
        WITH recent AS (SELECT run_id, max(measured_at) AS at FROM meta.quality_result
                        GROUP BY run_id ORDER BY at DESC LIMIT %(n)s)
        SELECT q.check_name, q.layer, q.value, q.threshold, q.passed, q.detail, r.at
        FROM meta.quality_result q JOIN recent r USING (run_id)
        ORDER BY q.layer, q.check_name, r.at""", {"n": runs})
    checks: dict[str, dict] = {}
    for r in rows:
        c = checks.setdefault(r["check_name"], {"check": r["check_name"], "layer": r["layer"], "history": []})
        c["history"].append({"value": r["value"], "passed": r["passed"], "at": r["at"]})
        c.update(latest=r["value"], threshold=r["threshold"], passed=r["passed"], detail=r["detail"],
                 measured_at=r["at"], issue=CHECK_TO_ISSUE.get(r["check_name"]),
                 direction=direction.get(r["check_name"], "max"))
    return list(checks.values())


def sparkline(values: list, width: int = 120, height: int = 24) -> str | None:
    """SVG polyline points for a trend, or None when there is nothing to draw."""
    vals = [float(v) for v in values if v is not None]
    if len(vals) < 2:
        return None
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    step = width / (len(vals) - 1)
    return " ".join(f"{i * step:.1f},{height - 2 - (v - lo) / span * (height - 4):.1f}" for i, v in enumerate(vals))


# ------------------------------------------------------------------ jobs
def jobs(conn, status: str | None = None) -> list[dict]:
    return _rows(conn, """SELECT * FROM meta.job WHERE %(s)s::text IS NULL OR status = %(s)s
                          ORDER BY job_id DESC LIMIT 200""", {"s": status})


# ------------------------------------------------------------------ library (personal data)
def users(conn) -> list[dict]:
    return _rows(conn, """
        SELECT u.*,
               (SELECT count(*) FROM library.copy c WHERE c.owner_id = u.user_id) AS copies,
               (SELECT count(*) FROM library.reading_entry r WHERE r.user_id = u.user_id) AS reading_entries,
               (SELECT count(*) FROM library.group_member g WHERE g.user_id = u.user_id) AS groups,
               (SELECT count(*) FROM library.loan l WHERE l.returned_at IS NULL
                  AND u.user_id IN (l.lender_id, l.borrower_id)) AS active_loans
        FROM library.app_user u ORDER BY u.handle""")


def user_detail(conn, handle: str) -> dict | None:
    u = _one(conn, "SELECT * FROM library.app_user WHERE handle = %(h)s", {"h": handle})
    if not u:
        return None
    p = {"u": u["user_id"]}
    u["shelves"] = _rows(conn, """
        SELECT r.*, s.title, s.authors FROM library.reading_entry r
        JOIN catalog.v_work_summary s USING (work_id) WHERE r.user_id = %(u)s
        ORDER BY r.status, r.updated_at DESC""", p)
    u["copies"] = _rows(conn, """
        SELECT c.*, b.media_type, b.size_bytes, e.title AS edition_title, e.work_id, h.is_lent_out, h.due_at
        FROM library.copy c JOIN library.file_blob b USING (sha256)
        LEFT JOIN catalog.edition e USING (edition_id)
        LEFT JOIN library.v_copy_holder h USING (copy_id)
        WHERE c.owner_id = %(u)s ORDER BY c.uploaded_at DESC""", p)
    u["groups"] = _rows(conn, """
        SELECT g.group_id, g.name, m.role, (SELECT count(*) FROM library.group_member x
                                            WHERE x.group_id = g.group_id) AS members
        FROM library.group_member m JOIN library.friend_group g USING (group_id) WHERE m.user_id = %(u)s""", p)
    u["loans"] = _rows(conn, """
        SELECT l.*, lu.handle AS lender, bu.handle AS borrower, c.original_filename,
               l.returned_at IS NULL AND l.due_at < now() AS overdue
        FROM library.loan l JOIN library.app_user lu ON lu.user_id = l.lender_id
        JOIN library.app_user bu ON bu.user_id = l.borrower_id JOIN library.copy c USING (copy_id)
        WHERE %(u)s IN (l.lender_id, l.borrower_id) ORDER BY l.returned_at NULLS FIRST, l.lent_at DESC""", p)
    u["recommendations"] = _rows(conn, """
        SELECT r.*, w.title FROM reco.recommendation r JOIN catalog.work w USING (work_id)
        WHERE r.user_id = %(u)s ORDER BY r.generated_at DESC, r.score DESC LIMIT 20""", p)
    return u
