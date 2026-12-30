-- =====================================================================
-- 003 CATALOG: the canonical bibliographic model, independent of any one
-- source. Work / Edition split follows FRBR/LRM (and Open Library):
--   work    = the abstract book ("Dune")
--   edition = a concrete publication (2005 Ace paperback, an EPUB, ...)
-- Reading status and recommendations attach to WORKS (you read "Dune",
-- not ISBN 9780441013593); files and loans attach to EDITIONS.
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS unaccent;
CREATE SCHEMA IF NOT EXISTS catalog;

-- Normalised matching key: accents removed, lower case, punctuation -> space.
-- "Harry Potter & the Sorcerer's Stone" -> "harry potter the sorcerer s stone"
CREATE FUNCTION catalog.norm_key(t text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT AS $$
    SELECT btrim(regexp_replace(lower(public.unaccent('public.unaccent'::regdictionary, t)),
                                '[^[:alnum:]]+', ' ', 'g'))
$$;

CREATE TABLE catalog.work (
    work_id              bigserial PRIMARY KEY,
    title                text NOT NULL,
    title_key            text GENERATED ALWAYS AS (catalog.norm_key(title)) STORED,
    original_title       text,
    first_published_year smallint,
    original_language    text,
    description          text,
    created_at           timestamptz NOT NULL DEFAULT now(),
    updated_at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX work_title_trgm ON catalog.work USING gin (title_key gin_trgm_ops);

CREATE TABLE catalog.author (
    author_id  bigserial PRIMARY KEY,
    name       text NOT NULL,
    name_key   text GENERATED ALWAYS AS (catalog.norm_key(name)) STORED,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX author_name_trgm ON catalog.author USING gin (name_key gin_trgm_ops);

CREATE TABLE catalog.work_author (
    work_id   bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    author_id bigint NOT NULL REFERENCES catalog.author ON DELETE CASCADE,
    role      text NOT NULL DEFAULT 'author',   -- author | translator | illustrator | editor | ...
    position  smallint NOT NULL DEFAULT 1,
    PRIMARY KEY (work_id, author_id, role)
);
CREATE INDEX ON catalog.work_author (author_id);

CREATE TABLE catalog.edition (
    edition_id  bigserial PRIMARY KEY,
    work_id     bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    title       text NOT NULL,
    publisher   text,
    -- partial dates are common ("1965", "March 1965"), so no DATE column
    pub_year    smallint,
    pub_month   smallint CHECK (pub_month BETWEEN 1 AND 12),
    pub_day     smallint CHECK (pub_day BETWEEN 1 AND 31),
    language    text,                              -- ISO 639 code where known
    format      text,                              -- Paperback | Hardcover | ebook | ...
    num_pages   integer CHECK (num_pages > 0),
    is_ebook    boolean,
    cover_url   text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON catalog.edition (work_id);

CREATE TABLE catalog.series (
    series_id    bigserial PRIMARY KEY,
    title        text NOT NULL,
    description  text,
    is_numbered  boolean
);

CREATE TABLE catalog.series_work (
    series_id     bigint NOT NULL REFERENCES catalog.series ON DELETE CASCADE,
    work_id       bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    position_label text,             -- as printed: "1", "0.5", "1-3"
    position_sort  numeric,          -- for ordering; NULL if not numeric
    PRIMARY KEY (series_id, work_id)
);

-- Subjects come from several vocabularies; never mixed into one list.
CREATE TABLE catalog.subject (
    subject_id serial PRIMARY KEY,
    scheme     text NOT NULL,        -- goodreads_genre | goodreads_shelf | openlibrary | user_tag
    label      text NOT NULL,
    UNIQUE (scheme, label)
);

CREATE TABLE catalog.work_subject (
    work_id    bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    subject_id integer NOT NULL REFERENCES catalog.subject ON DELETE CASCADE,
    weight     real NOT NULL DEFAULT 1,   -- e.g. number of users who shelved it so
    source_id  text NOT NULL REFERENCES meta.source,
    PRIMARY KEY (work_id, subject_id, source_id)
);

-- Identifier crosswalk: every external id of every entity, in one table.
-- This is how records from different sources are linked to one entity.
CREATE TABLE catalog.external_id (
    entity_type text NOT NULL CHECK (entity_type IN ('work','edition','author','series')),
    entity_id   bigint NOT NULL,
    id_type     text NOT NULL CHECK (id_type IN (
                   'isbn13','asin',
                   'goodreads_book','goodreads_work','goodreads_author','goodreads_series',
                   'olid_work','olid_edition','olid_author',
                   'google_books','wikidata','hardcover','bookbrainz')),
    value       text NOT NULL,
    source_id   text NOT NULL REFERENCES meta.source,
    created_at  timestamptz NOT NULL DEFAULT now(),
    -- one identifier value identifies at most one entity of a type.
    -- Collisions (same ISBN on two Goodreads editions) are rejected here
    -- and surfaced by the quality checks.
    PRIMARY KEY (entity_type, id_type, value)
);
CREATE INDEX ON catalog.external_id (entity_type, entity_id);

-- ---------------------------------------------------------------------
-- Provenance: field-level assertions. Each source states what it thinks a
-- field's value is; the canonical column on work/edition/author is derived
-- from the most trusted assertion (meta.source.trust_rank). Users can
-- override with source 'user'. Nothing is lost when sources disagree.
-- ---------------------------------------------------------------------
CREATE TABLE catalog.assertion (
    entity_type  text NOT NULL CHECK (entity_type IN ('work','edition','author','series')),
    entity_id    bigint NOT NULL,
    field        text NOT NULL,
    value        jsonb NOT NULL,
    source_id    text NOT NULL REFERENCES meta.source,
    batch_id     bigint REFERENCES meta.load_batch,
    retrieved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (entity_type, entity_id, field, source_id)
);

CREATE VIEW catalog.v_current_assertion AS
SELECT DISTINCT ON (a.entity_type, a.entity_id, a.field)
       a.entity_type, a.entity_id, a.field, a.value, a.source_id, a.retrieved_at
FROM catalog.assertion a
JOIN meta.source s USING (source_id)
WHERE a.value <> 'null'::jsonb
ORDER BY a.entity_type, a.entity_id, a.field, s.trust_rank, a.retrieved_at DESC;

-- Fields where sources currently disagree -> useful for curation & reports
CREATE VIEW catalog.v_conflict AS
SELECT entity_type, entity_id, field,
       count(DISTINCT value) AS distinct_values,
       jsonb_object_agg(source_id, value) AS values_by_source
FROM catalog.assertion
WHERE value <> 'null'::jsonb
GROUP BY entity_type, entity_id, field
HAVING count(DISTINCT value) > 1;

-- Convenience read model for the app / API
CREATE VIEW catalog.v_work_summary AS
SELECT w.work_id, w.title, w.first_published_year, w.original_language,
       (SELECT string_agg(a.name, ', ' ORDER BY wa.position)
          FROM catalog.work_author wa JOIN catalog.author a USING (author_id)
         WHERE wa.work_id = w.work_id AND wa.role = 'author')            AS authors,
       (SELECT count(*) FROM catalog.edition e WHERE e.work_id = w.work_id) AS edition_count,
       (SELECT array_agg(s.label ORDER BY ws.weight DESC)
          FROM catalog.work_subject ws JOIN catalog.subject s USING (subject_id)
         WHERE ws.work_id = w.work_id AND s.scheme = 'goodreads_genre')  AS genres
FROM catalog.work w;
