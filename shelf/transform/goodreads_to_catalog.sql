-- Goodreads staging -> canonical catalog. Set-based and idempotent:
-- identity is carried by catalog.external_id, so re-running only adds what
-- is new. Internal ids are pre-allocated in mapping tables so the external
-- id rows and the entity rows are inserted consistently.
-- Runs inside one transaction (see shelf/transform/goodreads.py).

------------------------------------------------------------------ WORKS
-- every work referenced by a book or listed in the works file
CREATE TEMP TABLE m_work ON COMMIT DROP AS
SELECT src.gr_work_id, coalesce(x.entity_id, nextval('catalog.work_work_id_seq')) AS work_id,
       x.entity_id IS NULL AS is_new
FROM (SELECT work_id AS gr_work_id FROM staging.gr_work
      UNION SELECT work_id FROM staging.gr_book WHERE work_id IS NOT NULL) src
LEFT JOIN catalog.external_id x
       ON x.entity_type = 'work' AND x.id_type = 'goodreads_work' AND x.value = src.gr_work_id::text;

-- representative edition per work: the "best book", else most-rated edition
CREATE TEMP TABLE best_book ON COMMIT DROP AS
SELECT DISTINCT ON (m.gr_work_id) m.gr_work_id, b.*
FROM m_work m
JOIN staging.gr_book b ON b.work_id = m.gr_work_id
LEFT JOIN staging.gr_work w ON w.work_id = m.gr_work_id
ORDER BY m.gr_work_id, (b.book_id = w.best_book_id) DESC NULLS LAST, b.ratings_count DESC NULLS LAST, b.book_id;

INSERT INTO catalog.work (work_id, title, original_title, first_published_year, original_language, description)
SELECT m.work_id,
       coalesce(w.original_title, bb.title_without_series, bb.title, '[untitled work ' || m.gr_work_id || ']'),
       w.original_title, w.original_publication_year, bb.language_code, bb.description
FROM m_work m
LEFT JOIN staging.gr_work w ON w.work_id = m.gr_work_id
LEFT JOIN best_book bb      ON bb.gr_work_id = m.gr_work_id
WHERE m.is_new;

INSERT INTO catalog.external_id (entity_type, entity_id, id_type, value, source_id)
SELECT 'work', work_id, 'goodreads_work', gr_work_id::text, 'goodreads_ucsd' FROM m_work WHERE is_new;

-- field-level provenance for work fields
INSERT INTO catalog.assertion (entity_type, entity_id, field, value, source_id, batch_id)
SELECT 'work', m.work_id, f.field, f.value, 'goodreads_ucsd', coalesce(w.batch_id, bb.batch_id)
FROM m_work m
LEFT JOIN staging.gr_work w ON w.work_id = m.gr_work_id
LEFT JOIN best_book bb      ON bb.gr_work_id = m.gr_work_id
CROSS JOIN LATERAL (VALUES
    ('title',                to_jsonb(coalesce(w.original_title, bb.title_without_series, bb.title))),
    ('first_published_year', to_jsonb(w.original_publication_year)),
    ('original_language',    to_jsonb(bb.language_code)),
    ('description',          to_jsonb(bb.description))
) AS f(field, value)
WHERE f.value IS NOT NULL AND f.value <> 'null'::jsonb
ON CONFLICT (entity_type, entity_id, field, source_id)
DO UPDATE SET value = EXCLUDED.value, batch_id = EXCLUDED.batch_id, retrieved_at = now();

------------------------------------------------------------------ EDITIONS
CREATE TEMP TABLE m_edition ON COMMIT DROP AS
SELECT b.book_id, coalesce(x.entity_id, nextval('catalog.edition_edition_id_seq')) AS edition_id,
       x.entity_id IS NULL AS is_new, mw.work_id
FROM staging.gr_book b
JOIN m_work mw ON mw.gr_work_id = b.work_id          -- books without a work are skipped (DQ check)
LEFT JOIN catalog.external_id x
       ON x.entity_type = 'edition' AND x.id_type = 'goodreads_book' AND x.value = b.book_id::text;

INSERT INTO catalog.edition (edition_id, work_id, title, publisher, pub_year, pub_month, pub_day,
                             language, format, num_pages, is_ebook, cover_url)
SELECT m.edition_id, m.work_id, coalesce(b.title, '[untitled]'), b.publisher, b.publication_year,
       b.publication_month, b.publication_day, b.language_code, b.format, b.num_pages, b.is_ebook,
       CASE WHEN b.image_url NOT LIKE '%nophoto%' THEN b.image_url END
FROM m_edition m JOIN staging.gr_book b USING (book_id)
WHERE m.is_new;

INSERT INTO catalog.external_id (entity_type, entity_id, id_type, value, source_id)
SELECT 'edition', m.edition_id, t.id_type, t.value, 'goodreads_ucsd'
FROM m_edition m JOIN staging.gr_book b USING (book_id)
CROSS JOIN LATERAL (VALUES ('goodreads_book', b.book_id::text),
                           ('isbn13', b.isbn13),
                           ('asin', b.asin),
                           ('asin', b.kindle_asin)) AS t(id_type, value)
WHERE t.value IS NOT NULL
ON CONFLICT DO NOTHING;   -- ISBN/ASIN collisions keep the first claimant; measured by quality checks

------------------------------------------------------------------ AUTHORS
CREATE TEMP TABLE m_author ON COMMIT DROP AS
SELECT a.author_id AS gr_author_id, a.name,
       coalesce(x.entity_id, nextval('catalog.author_author_id_seq')) AS author_id, x.entity_id IS NULL AS is_new
FROM staging.gr_author a
LEFT JOIN catalog.external_id x
       ON x.entity_type = 'author' AND x.id_type = 'goodreads_author' AND x.value = a.author_id::text;

INSERT INTO catalog.author (author_id, name) SELECT author_id, name FROM m_author WHERE is_new;
INSERT INTO catalog.external_id (entity_type, entity_id, id_type, value, source_id)
SELECT 'author', author_id, 'goodreads_author', gr_author_id::text, 'goodreads_ucsd' FROM m_author WHERE is_new;

-- contributors come from the representative edition, keeping order and role
INSERT INTO catalog.work_author (work_id, author_id, role, position)
SELECT mw.work_id, ma.author_id,
       coalesce(nullif(lower(btrim(a.elem->>'role')), ''), 'author'), min(a.ord)
FROM best_book bb
JOIN m_work mw ON mw.gr_work_id = bb.gr_work_id
CROSS JOIN LATERAL jsonb_array_elements(coalesce(bb.authors, '[]')) WITH ORDINALITY AS a(elem, ord)
JOIN m_author ma ON ma.gr_author_id = (a.elem->>'author_id')::bigint
GROUP BY 1, 2, 3
ON CONFLICT DO NOTHING;

------------------------------------------------------------------ SERIES
CREATE TEMP TABLE m_series ON COMMIT DROP AS
SELECT s.series_id AS gr_series_id, coalesce(x.entity_id, nextval('catalog.series_series_id_seq')) AS series_id,
       x.entity_id IS NULL AS is_new
FROM staging.gr_series s
LEFT JOIN catalog.external_id x
       ON x.entity_type = 'series' AND x.id_type = 'goodreads_series' AND x.value = s.series_id::text;

INSERT INTO catalog.series (series_id, title, description, is_numbered)
SELECT m.series_id, coalesce(s.title, '[untitled series]'), s.description, s.numbered
FROM m_series m JOIN staging.gr_series s ON s.series_id = m.gr_series_id WHERE m.is_new;
INSERT INTO catalog.external_id (entity_type, entity_id, id_type, value, source_id)
SELECT 'series', series_id, 'goodreads_series', gr_series_id::text, 'goodreads_ucsd' FROM m_series WHERE is_new;

-- Position is only present inside the edition title: "Title (Series Name, #2.5)"
INSERT INTO catalog.series_work (series_id, work_id, position_label, position_sort)
SELECT DISTINCT ON (ms.series_id, mw.work_id) ms.series_id, mw.work_id, pos.label,
       CASE WHEN pos.label ~ '^\d+(\.\d+)?$' THEN pos.label::numeric END
FROM staging.gr_book b
JOIN m_work mw ON mw.gr_work_id = b.work_id
CROSS JOIN LATERAL jsonb_array_elements_text(coalesce(b.series_ids, '[]')) AS sid(v)
JOIN m_series ms ON ms.gr_series_id = sid.v::bigint
LEFT JOIN LATERAL (SELECT (regexp_match(b.title, '#\s*([0-9][0-9.\-]*)\)\s*$'))[1] AS label) pos ON true
ORDER BY ms.series_id, mw.work_id, pos.label NULLS LAST
ON CONFLICT (series_id, work_id) DO UPDATE
   SET position_label = coalesce(catalog.series_work.position_label, EXCLUDED.position_label),
       position_sort  = coalesce(catalog.series_work.position_sort, EXCLUDED.position_sort);

------------------------------------------------------------------ SUBJECTS
-- (a) fuzzy genres: keys are composite labels like "history, historical fiction, biography"
-- (b) top user shelves (folksonomy), excluding status shelves like "to-read"
CREATE TEMP TABLE subj_raw ON COMMIT DROP AS
SELECT mw.work_id, 'goodreads_genre' AS scheme, g.key AS label, sum(g.value::int)::real AS weight
FROM staging.gr_genre gg
JOIN staging.gr_book b USING (book_id)
JOIN m_work mw ON mw.gr_work_id = b.work_id
CROSS JOIN LATERAL jsonb_each_text(gg.genres) AS g(key, value)
GROUP BY 1, 2, 3
UNION ALL
SELECT mw.work_id, 'goodreads_shelf', lower(sh.elem->>'name'), max((sh.elem->>'count')::int)::real
FROM best_book bb
JOIN m_work mw ON mw.gr_work_id = bb.gr_work_id
CROSS JOIN LATERAL jsonb_array_elements(coalesce(bb.popular_shelves, '[]')) WITH ORDINALITY AS sh(elem, ord)
WHERE sh.ord <= 15
  AND (sh.elem->>'count') ~ '^\d+$' AND (sh.elem->>'count')::int >= 2
  AND lower(sh.elem->>'name') !~ '^(to-read|currently-reading|read|owned|books-i-own|default|favorites|kindle|ebook|ebooks|library|wish-?list|tbr|my-books|i-own|own|owned-books|default-shelf|to-buy|abandoned|did-not-finish|dnf)$'
GROUP BY 1, 2, 3;

INSERT INTO catalog.subject (scheme, label)
SELECT DISTINCT scheme, label FROM subj_raw ON CONFLICT DO NOTHING;

INSERT INTO catalog.work_subject (work_id, subject_id, weight, source_id)
SELECT r.work_id, s.subject_id, r.weight, 'goodreads_ucsd'
FROM subj_raw r JOIN catalog.subject s USING (scheme, label)
ON CONFLICT (work_id, subject_id, source_id) DO UPDATE SET weight = EXCLUDED.weight;
