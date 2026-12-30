-- =====================================================================
-- 001 META: data catalog, lineage, data quality, job queue
-- Everything that describes *other* data lives here.
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS meta;

-- Every origin of data in the system. trust_rank decides which source wins
-- when two sources assert different values for the same field (lower wins).
CREATE TABLE meta.source (
    source_id    text PRIMARY KEY,
    name         text NOT NULL,
    homepage     text,
    license      text NOT NULL,
    usage_terms  text,
    trust_rank   smallint NOT NULL CHECK (trust_rank >= 0)
);

INSERT INTO meta.source (source_id, name, homepage, license, usage_terms, trust_rank) VALUES
 ('user',          'Manual correction by a Shelf user', NULL, 'n/a', 'Private to the instance', 0),
 ('openlibrary',   'Open Library', 'https://openlibrary.org/developers', 'CC0 (data)', 'Identify client; be gentle with rate', 10),
 ('wikidata',      'Wikidata', 'https://www.wikidata.org', 'CC0', NULL, 15),
 ('bookbrainz',    'BookBrainz', 'https://bookbrainz.org', 'CC0', NULL, 15),
 ('hardcover',     'Hardcover API', 'https://hardcover.app', 'Proprietary API', 'API token required; check ToS before storing', 20),
 ('google_books',  'Google Books API', 'https://developers.google.com/books', 'Proprietary API', 'Caching restricted by ToS; store IDs, refetch display data', 25),
 ('goodreads_ucsd','UCSD Goodreads Datasets (Wan & McAuley 2018/2019)', 'https://cseweb.ucsd.edu/~jmcauley/datasets/goodreads.html', 'Academic use only', 'Cite RecSys''18 and ACL''19 papers; do not redistribute', 30),
 ('epub_opf',      'Metadata embedded in an uploaded file', NULL, 'n/a', NULL, 40);

-- Registry of external datasets (the "data catalog"). Filled from
-- shelf/datasets/catalog.py by `shelf datasets sync`.
CREATE TABLE meta.dataset (
    dataset_id      text PRIMARY KEY,
    source_id       text NOT NULL REFERENCES meta.source,
    title           text NOT NULL,
    url             text NOT NULL,
    entity          text NOT NULL,          -- book | author | work | series | genre | interaction | review | id_map | club
    file_format     text NOT NULL,          -- jsonl.gz | csv | json
    approx_bytes    bigint,
    approx_records  bigint,
    genre_subset    text,                   -- NULL = complete dataset
    role            text NOT NULL,          -- why the project needs it
    loader          text                    -- loader key in shelf.ingest.goodreads, NULL = not loadable yet
);

-- Lineage: one row per file load. Every staging row points back here.
CREATE TABLE meta.load_batch (
    batch_id      bigserial PRIMARY KEY,
    dataset_id    text REFERENCES meta.dataset,
    source_id     text NOT NULL REFERENCES meta.source,
    file_path     text,
    file_sha256   text,
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    status        text NOT NULL DEFAULT 'running' CHECK (status IN ('running','succeeded','failed')),
    rows_read     bigint NOT NULL DEFAULT 0,
    rows_loaded   bigint NOT NULL DEFAULT 0,
    rows_rejected bigint NOT NULL DEFAULT 0,
    params        jsonb NOT NULL DEFAULT '{}'::jsonb,
    error         text
);

-- Records that failed parsing/validation are kept, not silently dropped.
CREATE TABLE meta.rejected_record (
    batch_id  bigint NOT NULL REFERENCES meta.load_batch ON DELETE CASCADE,
    line_no   bigint NOT NULL,
    reason    text NOT NULL,
    payload   text,
    PRIMARY KEY (batch_id, line_no)
);

-- Data quality measurements over time.
CREATE TABLE meta.quality_result (
    run_id      uuid NOT NULL,
    check_name  text NOT NULL,
    layer       text NOT NULL,              -- staging | catalog | library | reco
    value       numeric,
    threshold   numeric,
    passed      boolean NOT NULL,
    detail      text,
    measured_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, check_name)
);

-- Minimal job queue for the background worker (enrichment, embeddings).
CREATE TABLE meta.job (
    job_id      bigserial PRIMARY KEY,
    kind        text NOT NULL,
    payload     jsonb NOT NULL,
    status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
    attempts    smallint NOT NULL DEFAULT 0,
    run_after   timestamptz NOT NULL DEFAULT now(),
    locked_at   timestamptz,
    last_error  text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX job_ready_idx ON meta.job (run_after) WHERE status = 'queued';
-- the same job (kind + payload) is never queued twice
CREATE UNIQUE INDEX job_dedup_idx ON meta.job (kind, payload) WHERE status IN ('queued','running');
