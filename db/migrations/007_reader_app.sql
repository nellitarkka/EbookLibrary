-- =====================================================================
-- 007 READER APP: derived, rebuildable tables for the reader-facing app
-- (shelf, book pages, recommendations, insights). Refreshed by
-- shelf/reco/cards.py after each transform / upload.
-- =====================================================================

-- Semantic sentence-embedding model (fastembed, ONNX, runs on CPU).
INSERT INTO reco.embedding_model VALUES
  ('bge-small-384', 384, 'BAAI/bge-small-en-v1.5 sentence embeddings via fastembed')
ON CONFLICT DO NOTHING;

-- One display row per work: what a cover card / spine needs, in one lookup.
CREATE TABLE catalog.work_card (
    work_id        bigint PRIMARY KEY REFERENCES catalog.work ON DELETE CASCADE,
    cover_url      text,             -- best edition cover (Goodreads)
    isbn13         text,             -- for the Open Library cover fallback
    num_pages      integer,
    avg_rating     numeric(3,2),     -- Goodreads community rating
    ratings_count  integer,
    popularity     real NOT NULL DEFAULT 0,   -- ln(1 + ratings_count), for ranking
    refreshed_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON catalog.work_card (popularity DESC);

-- "Readers also enjoyed" links between works (Goodreads similar_books),
-- a collaborative signal that complements embedding similarity.
CREATE TABLE reco.work_link (
    work_id       bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    other_work_id bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    source        text NOT NULL DEFAULT 'goodreads_similar',
    PRIMARY KEY (work_id, other_work_id, source),
    CHECK (work_id <> other_work_id)
);
CREATE INDEX ON reco.work_link (other_work_id);

-- Cover image extracted from an uploaded EPUB (stored next to the file).
ALTER TABLE library.copy ADD COLUMN cover_key text;

-- Dismissed recommendations stay dismissed.
CREATE INDEX ON reco.recommendation (user_id, work_id) WHERE feedback = 'dismissed';
