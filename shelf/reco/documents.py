"""Build the text document that represents a work for embedding and RAG.

What goes into this document is an information-management decision: it
determines what "similar" means. We include title, authors, series,
the top genres/subjects and the description; we exclude user data
(ratings, notes) so documents are shareable and identical for every user.
"""
from __future__ import annotations

import hashlib

DOC_SQL = """
SELECT w.work_id, w.title, w.first_published_year, w.description,
       (SELECT string_agg(a.name, ', ' ORDER BY wa.position) FROM catalog.work_author wa
          JOIN catalog.author a USING (author_id) WHERE wa.work_id = w.work_id) AS authors,
       (SELECT string_agg(s.title || coalesce(' #' || sw.position_label, ''), '; ') FROM catalog.series_work sw
          JOIN catalog.series s USING (series_id) WHERE sw.work_id = w.work_id) AS series,
       (SELECT string_agg(label, ', ') FROM (
            SELECT s.label FROM catalog.work_subject ws JOIN catalog.subject s USING (subject_id)
            WHERE ws.work_id = w.work_id AND s.scheme IN ('goodreads_genre','openlibrary')
            ORDER BY ws.weight DESC, s.label LIMIT 8) g) AS genres,
       (SELECT string_agg(label, ', ') FROM (
            SELECT s.label FROM catalog.work_subject ws JOIN catalog.subject s USING (subject_id)
            WHERE ws.work_id = w.work_id AND s.scheme = 'goodreads_shelf'
            ORDER BY ws.weight DESC, s.label LIMIT 8) t) AS tags
FROM catalog.work w
"""

MAX_DESCRIPTION_CHARS = 2000


def render(row: dict) -> str:
    parts = [f"Title: {row['title']}"]
    if row["authors"]:
        parts.append(f"Authors: {row['authors']}")
    if row["first_published_year"]:
        parts.append(f"First published: {row['first_published_year']}")
    if row["series"]:
        parts.append(f"Series: {row['series']}")
    if row["genres"]:
        parts.append(f"Genres: {row['genres']}")
    if row["tags"]:
        parts.append(f"Reader tags: {row['tags']}")
    if row["description"]:
        parts.append(f"Description: {row['description'][:MAX_DESCRIPTION_CHARS]}")
    return "\n".join(parts)


def build(conn, work_ids: list[int] | None = None) -> int:
    where = " WHERE w.work_id = ANY(%s)" if work_ids else ""
    rows = conn.execute(DOC_SQL + where, (work_ids,) if work_ids else None).fetchall()
    data = []
    for r in rows:
        doc = render(r)
        data.append((r["work_id"], doc, hashlib.sha256(doc.encode()).hexdigest()))
    with conn.cursor() as cur:
        cur.executemany("""
            INSERT INTO reco.work_document (work_id, document, doc_sha256) VALUES (%s, %s, %s)
            ON CONFLICT (work_id) DO UPDATE SET document = EXCLUDED.document, doc_sha256 = EXCLUDED.doc_sha256,
                built_at = now() WHERE reco.work_document.doc_sha256 <> EXCLUDED.doc_sha256""", data)
    conn.commit()
    return len(data)
