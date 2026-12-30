"""Entity resolution: link an uploaded file to a catalogue edition/work.

Strategy, strongest evidence first:
  1. ISBN-13 found in the file -> exact edition match          (confidence 1.0)
  2. fuzzy title + author against works (pg_trgm similarity)   (score >= threshold)
  3. otherwise create a new work + edition from the file's own metadata,
     recorded as 'epub_opf' assertions so better sources can override later.
"""
from __future__ import annotations

from dataclasses import dataclass

from .ingest.ebook import FileMetadata
from .merge import add_external_id, apply_canonical, assert_fields

FUZZY_ACCEPT = 0.75


@dataclass
class Match:
    work_id: int
    edition_id: int
    method: str          # isbn | fuzzy | created
    confidence: float


def candidates(conn, title: str, author: str | None, limit: int = 5) -> list[dict]:
    """Ranked fuzzy candidates; also used by the UI 'is this the right book?' picker."""
    return conn.execute("""
        WITH q AS (SELECT catalog.norm_key(%(t)s) AS tk, catalog.norm_key(coalesce(%(a)s, '')) AS ak)
        SELECT w.work_id, w.title, ts.title_sim, coalesce(asim.author_sim, 0) AS author_sim,
               CASE WHEN q.ak = '' THEN ts.title_sim
                    ELSE 0.6 * ts.title_sim + 0.4 * coalesce(asim.author_sim, 0) END AS score
        FROM q, catalog.work w
        CROSS JOIN LATERAL (SELECT similarity(w.title_key, q.tk) AS title_sim) ts
        LEFT JOIN LATERAL (
            SELECT max(similarity(a.name_key, q.ak)) AS author_sim
            FROM catalog.work_author wa JOIN catalog.author a USING (author_id)
            WHERE wa.work_id = w.work_id) asim ON true
        WHERE w.title_key %% q.tk
        ORDER BY score DESC, w.work_id LIMIT %(n)s""", {"t": title, "a": author, "n": limit}).fetchall()


def resolve(conn, md: FileMetadata, create: bool = True) -> Match | None:
    for isbn in md.isbns:
        row = conn.execute("""
            SELECT e.edition_id, e.work_id FROM catalog.external_id x
            JOIN catalog.edition e ON e.edition_id = x.entity_id
            WHERE x.entity_type = 'edition' AND x.id_type = 'isbn13' AND x.value = %s""", (isbn,)).fetchone()
        if row:
            return Match(row["work_id"], row["edition_id"], "isbn", 1.0)

    if md.title:
        best = next(iter(candidates(conn, md.title, md.authors[0] if md.authors else None, 1)), None)
        if best and best["score"] >= FUZZY_ACCEPT:
            work_id = best["work_id"]
            edition_id = _new_edition(conn, work_id, md)
            return Match(work_id, edition_id, "fuzzy", round(float(best["score"]), 3))

    if not create:
        return None
    work_id = conn.execute("INSERT INTO catalog.work (title, original_language, description) "
                           "VALUES (%s, %s, %s) RETURNING work_id",
                           (md.title or "[unknown title]", md.language, md.description)).fetchone()["work_id"]
    assert_fields(conn, "work", work_id, {"title": md.title, "description": md.description,
                                          "original_language": md.language}, "epub_opf")
    for pos, name in enumerate(md.authors, 1):
        author_id = _find_or_create_author(conn, name)
        conn.execute("INSERT INTO catalog.work_author (work_id, author_id, position) VALUES (%s, %s, %s) "
                     "ON CONFLICT DO NOTHING", (work_id, author_id, pos))
    edition_id = _new_edition(conn, work_id, md)
    return Match(work_id, edition_id, "created", 0.0)


def _new_edition(conn, work_id: int, md: FileMetadata) -> int:
    year = int(md.date[:4]) if md.date and md.date[:4].isdigit() else None
    edition_id = conn.execute("""
        INSERT INTO catalog.edition (work_id, title, publisher, pub_year, language, format, is_ebook)
        VALUES (%s, %s, %s, %s, %s, %s, true) RETURNING edition_id""",
        (work_id, md.title or "[unknown title]", md.publisher, year, md.language, md.media_type)
    ).fetchone()["edition_id"]
    assert_fields(conn, "edition", edition_id, {"title": md.title, "publisher": md.publisher,
                                                "language": md.language, "pub_year": year}, "epub_opf")
    for isbn in md.isbns:
        add_external_id(conn, "edition", edition_id, "isbn13", isbn, "epub_opf")
    apply_canonical(conn, "edition", edition_id, commit=False)
    return edition_id


def _find_or_create_author(conn, name: str) -> int:
    row = conn.execute("""SELECT author_id FROM catalog.author
                          WHERE name_key = catalog.norm_key(%s) ORDER BY author_id LIMIT 1""", (name,)).fetchone()
    if row:
        return row["author_id"]
    return conn.execute("INSERT INTO catalog.author (name) VALUES (%s) RETURNING author_id",
                        (name,)).fetchone()["author_id"]
