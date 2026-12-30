"""Run the staging -> catalog transform, then re-derive canonical values."""
from __future__ import annotations

from pathlib import Path

from ..merge import apply_canonical

SQL = (Path(__file__).parent / "goodreads_to_catalog.sql").read_text()


def run(conn) -> dict:
    before = _counts(conn)
    with conn.transaction():
        conn.execute(SQL)
    apply_canonical(conn)
    after = _counts(conn)
    return {k: after[k] - before[k] for k in after}


def _counts(conn) -> dict:
    return conn.execute("""SELECT (SELECT count(*) FROM catalog.work) works,
                                  (SELECT count(*) FROM catalog.edition) editions,
                                  (SELECT count(*) FROM catalog.author) authors,
                                  (SELECT count(*) FROM catalog.series) series,
                                  (SELECT count(*) FROM catalog.work_subject) work_subjects,
                                  (SELECT count(*) FROM catalog.external_id) external_ids""").fetchone()
