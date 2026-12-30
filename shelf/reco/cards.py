"""Refresh the reader app's derived tables: catalog.work_card and reco.work_link.

Both are rebuildable from staging + catalog, so this is safe to run any time
(`shelf cards`). Works without Goodreads data (e.g. created from an upload) get
a card from their own editions.
"""
from __future__ import annotations

CARD_SQL = """
INSERT INTO catalog.work_card (work_id, cover_url, isbn13, num_pages, avg_rating, ratings_count, popularity, rating_source)
SELECT w.work_id,
       best.cover_url, isbn.value, best.num_pages,
       coalesce(gw.avg_rating, ol.avg_rating), coalesce(gw.ratings_count, ol.ratings_count),
       -- Open Library has far fewer users than Goodreads: its reader count is scaled up so
       -- new books rank sensibly next to the 2017 Goodreads numbers (an approximation).
       ln(1 + greatest(coalesce(gw.ratings_count, 0), coalesce(ol.readers_count, 0) * 25)),
       CASE WHEN gw.ratings_count IS NOT NULL THEN 'goodreads_ucsd'
            WHEN ol.avg_rating IS NOT NULL THEN 'openlibrary' END
FROM catalog.work w
-- edition with a cover, most pages known, first
LEFT JOIN LATERAL (
    SELECT e.cover_url, e.num_pages FROM catalog.edition e
    LEFT JOIN catalog.external_id gb ON gb.entity_type = 'edition' AND gb.entity_id = e.edition_id
                                    AND gb.id_type = 'goodreads_book'
    LEFT JOIN staging.gr_book b ON b.book_id = gb.value::bigint
    WHERE e.work_id = w.work_id
    ORDER BY (e.cover_url IS NOT NULL) DESC, b.ratings_count DESC NULLS LAST, e.edition_id
    LIMIT 1) best ON true
LEFT JOIN LATERAL (
    SELECT x.value FROM catalog.edition e
    JOIN catalog.external_id x ON x.entity_type = 'edition' AND x.entity_id = e.edition_id AND x.id_type = 'isbn13'
    WHERE e.work_id = w.work_id ORDER BY e.edition_id LIMIT 1) isbn ON true
LEFT JOIN LATERAL (
    SELECT CASE WHEN s.ratings_count > 0 THEN round(s.ratings_sum::numeric / s.ratings_count, 2) END AS avg_rating,
           s.ratings_count
    FROM catalog.external_id x JOIN staging.gr_work s ON s.work_id = x.value::bigint
    WHERE x.entity_type = 'work' AND x.entity_id = w.work_id AND x.id_type = 'goodreads_work'
    LIMIT 1) gw ON true
LEFT JOIN catalog.work_stat ol ON ol.work_id = w.work_id AND ol.source_id = 'openlibrary'
{where}
ON CONFLICT (work_id) DO UPDATE SET
    cover_url = EXCLUDED.cover_url, isbn13 = EXCLUDED.isbn13, num_pages = EXCLUDED.num_pages,
    avg_rating = EXCLUDED.avg_rating, ratings_count = EXCLUDED.ratings_count,
    popularity = EXCLUDED.popularity, rating_source = EXCLUDED.rating_source, refreshed_at = now()
"""

LINK_SQL = """
INSERT INTO reco.work_link (work_id, other_work_id)
SELECT DISTINCT xe.work_id, oe.work_id
FROM staging.gr_book b
CROSS JOIN LATERAL jsonb_array_elements_text(coalesce(b.similar_books, '[]')) AS sim(book_id)
JOIN catalog.external_id xa ON xa.entity_type = 'edition' AND xa.id_type = 'goodreads_book' AND xa.value = b.book_id::text
JOIN catalog.edition xe ON xe.edition_id = xa.entity_id
JOIN catalog.external_id xb ON xb.entity_type = 'edition' AND xb.id_type = 'goodreads_book' AND xb.value = sim.book_id
JOIN catalog.edition oe ON oe.edition_id = xb.entity_id
WHERE xe.work_id <> oe.work_id
ON CONFLICT DO NOTHING
"""


def refresh(conn, work_ids: list[int] | None = None) -> dict:
    where = "WHERE w.work_id = ANY(%(ids)s)" if work_ids else ""
    if not work_ids:  # full rebuild: hosted Postgres often caps statements at a few minutes
        conn.execute("SET statement_timeout = '15min'")
    cards = conn.execute(CARD_SQL.format(where=where), {"ids": work_ids}).rowcount
    links = 0 if work_ids else conn.execute(LINK_SQL).rowcount
    conn.commit()
    return {"cards": cards, "links": links}
