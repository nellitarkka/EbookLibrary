"""Background worker: claims jobs with FOR UPDATE SKIP LOCKED, so several
workers can run in parallel without double-processing."""
from __future__ import annotations

import json
import traceback

from .ingest.openlibrary import OpenLibraryClient, enrich_work
from .reco import documents
from .reco import cards
from .reco.embed import embed_stale, get_embedder

MAX_ATTEMPTS = 5


def handle(conn, kind: str, payload: dict, ol: OpenLibraryClient | None) -> None:
    if kind == "enrich_openlibrary":
        enrich_work(conn, ol or OpenLibraryClient(), payload["work_id"])
        conn.execute("""INSERT INTO meta.job (kind, payload) VALUES ('build_document', %s)
                        ON CONFLICT DO NOTHING""", (json.dumps(payload),))
    elif kind == "build_document":
        documents.build(conn, [payload["work_id"]])
        cards.refresh(conn, [payload["work_id"]])
        embed_stale(conn, get_embedder(), work_ids=[payload["work_id"]])
    else:
        raise ValueError(f"unknown job kind {kind}")


def run_once(conn, ol: OpenLibraryClient | None = None) -> bool:
    job = conn.execute("""
        UPDATE meta.job SET status = 'running', locked_at = now(), attempts = attempts + 1
        WHERE job_id = (SELECT job_id FROM meta.job WHERE status = 'queued' AND run_after <= now()
                        ORDER BY job_id FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING job_id, kind, payload, attempts""").fetchone()
    conn.commit()
    if not job:
        return False
    try:
        handle(conn, job["kind"], job["payload"], ol)
        conn.execute("UPDATE meta.job SET status = 'done' WHERE job_id = %s", (job["job_id"],))
    except Exception:
        conn.rollback()
        retry = job["attempts"] < MAX_ATTEMPTS
        conn.execute("""UPDATE meta.job SET status = %s, last_error = %s,
                        run_after = now() + make_interval(mins => power(2, attempts)::int)
                        WHERE job_id = %s""",
                     ("queued" if retry else "failed", traceback.format_exc()[-2000:], job["job_id"]))
    conn.commit()
    return True


def run_all(conn, ol: OpenLibraryClient | None = None) -> int:
    n = 0
    while run_once(conn, ol):
        n += 1
    return n
