"""User-facing library operations: uploads, reading status, groups, lending.

Lending rules themselves live in the database (constraints + trigger in
004_library.sql); this module only translates violations into clear errors.
"""
from __future__ import annotations

import shutil
from dataclasses import asdict
from pathlib import Path

import psycopg

from . import config
from .datasets.download import sha256_file
from .ingest.ebook import epub_cover, extract
from .resolve import resolve


class LendingError(Exception):
    pass


def create_user(conn, handle: str, display_name: str | None = None) -> int:
    uid = conn.execute("INSERT INTO library.app_user (handle, display_name) VALUES (%s, %s) RETURNING user_id",
                       (handle, display_name or handle)).fetchone()["user_id"]
    conn.commit()
    return uid


def storage_key(sha: str, media_type: str) -> str:
    return f"{sha[:2]}/{sha[2:4]}/{sha}.{media_type}"


def upload(conn, user_id: int, path: str | Path, storage_dir: Path = config.STORAGE_DIR,
           original_name: str | None = None) -> dict:
    """Store a file (deduplicated by content hash), identify it, add it to the user's library."""
    path = Path(path)
    md = extract(path)
    sha = sha256_file(path)
    key = storage_key(sha, md.media_type)
    dest = storage_dir / key
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)

    with conn.transaction():
        conn.execute("""INSERT INTO library.file_blob (sha256, size_bytes, media_type, storage_key)
                        VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                     (sha, path.stat().st_size, md.media_type, key))
        existing = conn.execute("SELECT copy_id, edition_id FROM library.copy WHERE owner_id=%s AND sha256=%s",
                                (user_id, sha)).fetchone()
        if existing:
            return {"copy_id": existing["copy_id"], "duplicate": True, "metadata": asdict(md)}
        m = resolve(conn, md)
        cover_key = None
        if md.media_type == "epub" and (cover := epub_cover(path)):
            cover_key = f"covers/{sha[:2]}/{sha}.{cover[1]}"
            (storage_dir / cover_key).parent.mkdir(parents=True, exist_ok=True)
            (storage_dir / cover_key).write_bytes(cover[0])
        copy_id = conn.execute("""
            INSERT INTO library.copy (owner_id, sha256, edition_id, original_filename, match_method, match_confidence,
                                      cover_key)
            VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING copy_id""",
            (user_id, sha, m.edition_id, original_name or path.name, m.method, m.confidence, cover_key)).fetchone()["copy_id"]
        # background enrichment + embedding refresh for the (possibly new) work
        for kind in ("enrich_openlibrary", "build_document"):
            conn.execute("""INSERT INTO meta.job (kind, payload) VALUES (%s, jsonb_build_object('work_id', %s::bigint))
                            ON CONFLICT DO NOTHING""", (kind, m.work_id))
    return {"copy_id": copy_id, "duplicate": False, "work_id": m.work_id, "edition_id": m.edition_id,
            "match_method": m.method, "confidence": m.confidence, "metadata": asdict(md)}


def set_status(conn, user_id: int, work_id: int, status: str, rating: int | None = None,
               notes: str | None = None) -> None:
    conn.execute("""
        INSERT INTO library.reading_entry (user_id, work_id, status, rating, notes,
                                           started_on, finished_on)
        VALUES (%(u)s, %(w)s, %(s)s, %(r)s, %(n)s,
                CASE WHEN %(s)s IN ('reading','read') THEN current_date END,
                CASE WHEN %(s)s = 'read' THEN current_date END)
        ON CONFLICT (user_id, work_id) DO UPDATE SET
            status = EXCLUDED.status,
            rating = CASE WHEN EXCLUDED.status = 'read' THEN coalesce(EXCLUDED.rating, library.reading_entry.rating) END,
            notes  = coalesce(EXCLUDED.notes, library.reading_entry.notes),
            started_on = CASE WHEN EXCLUDED.status = 'want_to_read' THEN NULL
                              ELSE coalesce(library.reading_entry.started_on, EXCLUDED.started_on) END,
            finished_on = EXCLUDED.finished_on""",
                 {"u": user_id, "w": work_id, "s": status, "r": rating, "n": notes})
    conn.commit()


def create_group(conn, owner_id: int, name: str, members: list[int] = ()) -> int:
    with conn.transaction():
        gid = conn.execute("INSERT INTO library.friend_group (name, created_by) VALUES (%s, %s) RETURNING group_id",
                           (name, owner_id)).fetchone()["group_id"]
        conn.execute("INSERT INTO library.group_member (group_id, user_id, role) VALUES (%s, %s, 'owner')",
                     (gid, owner_id))
        for m in members:
            conn.execute("INSERT INTO library.group_member (group_id, user_id) VALUES (%s, %s)", (gid, m))
    return gid


def lend(conn, copy_id: int, lender_id: int, borrower_id: int, group_id: int, days: int = 21) -> int:
    try:
        with conn.transaction():
            return conn.execute("""
                INSERT INTO library.loan (copy_id, lender_id, borrower_id, group_id, due_at)
                VALUES (%s, %s, %s, %s, now() + make_interval(days => %s)) RETURNING loan_id""",
                (copy_id, lender_id, borrower_id, group_id, days)).fetchone()["loan_id"]
    except psycopg.errors.UniqueViolation as e:
        raise LendingError(f"copy {copy_id} is already lent out") from e
    except psycopg.errors.CheckViolation as e:
        raise LendingError(str(e.diag.message_primary)) from e


def return_loan(conn, loan_id: int) -> None:
    conn.execute("UPDATE library.loan SET returned_at = now() WHERE loan_id = %s AND returned_at IS NULL", (loan_id,))
    conn.commit()


def export_user_data(conn, user_id: int) -> dict:
    """GDPR-style export: everything Shelf stores about one user."""
    q = lambda sql: [dict(r) for r in conn.execute(sql, (user_id,))]
    return {
        "user": q("SELECT * FROM library.app_user WHERE user_id = %s"),
        "copies": q("SELECT * FROM library.copy WHERE owner_id = %s"),
        "reading": q("SELECT * FROM library.reading_entry WHERE user_id = %s"),
        "reading_history": q("SELECT * FROM library.reading_event WHERE user_id = %s ORDER BY at"),
        "groups": q("SELECT * FROM library.group_member WHERE user_id = %s"),
        "loans": q("SELECT * FROM library.loan WHERE %s IN (lender_id, borrower_id)"),
        "recommendations": q("SELECT * FROM reco.recommendation WHERE user_id = %s"),
        "bookcases": q("SELECT * FROM library.bookcase WHERE user_id = %s ORDER BY position"),
    }
