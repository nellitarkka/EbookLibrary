-- =====================================================================
-- 009 BOOK LISTS: trending / BookTok / bestseller lists, and books that come
-- from sources other than the Goodreads dataset (which stops in 2017).
-- =====================================================================

INSERT INTO meta.source (source_id, name, homepage, license, usage_terms, trust_rank) VALUES
 ('nyt',     'New York Times Books API', 'https://developer.nytimes.com/docs/books-product/1/overview',
             'Proprietary API', 'API key required; show "Data provided by The New York Times"; 500 requests/day', 22),
 ('curated', 'Hand-picked list maintained in Shelf', NULL, 'n/a', 'Editorial list, not measured data', 35)
ON CONFLICT DO NOTHING;

-- A ranked list of works from one source. list_id examples:
--   ol_trending_daily | ol_trending_weekly | ol_trending_monthly | booktok | nyt_hardcover-fiction
CREATE TABLE catalog.book_list (
    list_id      text PRIMARY KEY,
    name         text NOT NULL,
    source_id    text NOT NULL REFERENCES meta.source,
    kind         text NOT NULL CHECK (kind IN ('trending', 'booktok', 'bestseller')),
    position     smallint NOT NULL DEFAULT 100,     -- display order among lists
    published_on date,                             -- list date as stated by the source
    refreshed_at timestamptz
);

CREATE TABLE catalog.book_list_entry (
    list_id       text NOT NULL REFERENCES catalog.book_list ON DELETE CASCADE,
    work_id       bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    rank          smallint,
    weeks_on_list smallint,
    added_by      text NOT NULL DEFAULT 'source' CHECK (added_by IN ('source', 'user')),
    hidden        boolean NOT NULL DEFAULT false,  -- removed by the user: stays removed on refresh
    added_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (list_id, work_id)
);
CREATE INDEX ON catalog.book_list_entry (work_id);

-- Community rating/popularity from sources other than Goodreads (Open Library
-- reading logs and ratings), used for works the Goodreads data doesn't cover.
CREATE TABLE catalog.work_stat (
    work_id        bigint NOT NULL REFERENCES catalog.work ON DELETE CASCADE,
    source_id      text NOT NULL REFERENCES meta.source,
    avg_rating     numeric(3,2),
    ratings_count  integer,
    readers_count  integer,          -- e.g. Open Library "want to read" + "already read"
    refreshed_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (work_id, source_id)
);

-- Where a card's community rating comes from (goodreads_ucsd | openlibrary).
ALTER TABLE catalog.work_card ADD COLUMN rating_source text;
