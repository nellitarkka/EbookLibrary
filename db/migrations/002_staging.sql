-- =====================================================================
-- 002 STAGING: typed landing tables for external datasets.
-- Close to the source format (one table per file type), but typed and
-- cleaned: empty strings -> NULL, numbers parsed, ISBNs validated.
-- Each row keeps batch_id for lineage. Rebuilt freely; never queried by
-- the app directly.
-- =====================================================================
CREATE SCHEMA IF NOT EXISTS staging;

CREATE TABLE staging.gr_book (
    book_id             bigint PRIMARY KEY,     -- Goodreads edition id
    work_id             bigint,
    title               text,
    title_without_series text,
    description         text,
    isbn10_raw          text,
    isbn13_raw          text,
    isbn13              text,                   -- validated + normalised (from isbn13_raw or converted isbn10)
    isbn_status         text NOT NULL,          -- valid13 | valid10 | invalid | missing
    asin                text,
    kindle_asin         text,
    language_code       text,
    country_code        text,
    publisher           text,
    format              text,
    edition_information text,
    num_pages           integer,
    publication_year    smallint,
    publication_month   smallint,
    publication_day     smallint,
    is_ebook            boolean,
    average_rating      numeric(4,2),
    ratings_count       integer,
    text_reviews_count  integer,
    image_url           text,
    url                 text,
    authors             jsonb,                  -- [{"author_id": "..", "role": ".."}]
    series_ids          jsonb,                  -- ["123", ...]
    popular_shelves     jsonb,                  -- [{"name": "..", "count": ".."}]
    similar_books       jsonb,
    batch_id            bigint NOT NULL REFERENCES meta.load_batch
);
CREATE INDEX ON staging.gr_book (work_id);
CREATE INDEX ON staging.gr_book (isbn13);

CREATE TABLE staging.gr_author (
    author_id          bigint PRIMARY KEY,
    name               text NOT NULL,
    average_rating     numeric(4,2),
    ratings_count      integer,
    text_reviews_count integer,
    batch_id           bigint NOT NULL REFERENCES meta.load_batch
);

CREATE TABLE staging.gr_work (
    work_id                  bigint PRIMARY KEY,
    best_book_id             bigint,
    original_title           text,
    original_publication_year smallint,
    original_language_id     text,
    media_type               text,
    books_count              integer,
    ratings_count            integer,
    ratings_sum              integer,
    rating_dist              jsonb,          -- {"5": n, "4": n, ..., "total": n}
    batch_id                 bigint NOT NULL REFERENCES meta.load_batch
);

CREATE TABLE staging.gr_series (
    series_id          bigint PRIMARY KEY,
    title              text,
    description        text,
    note               text,
    numbered           boolean,
    series_works_count integer,
    primary_work_count integer,
    batch_id           bigint NOT NULL REFERENCES meta.load_batch
);

CREATE TABLE staging.gr_genre (
    book_id   bigint PRIMARY KEY,
    genres    jsonb NOT NULL,                 -- {"fiction": 120, "poetry": 30}
    batch_id  bigint NOT NULL REFERENCES meta.load_batch
);

-- Detailed interactions (goodreads_interactions_dedup / by-genre files).
-- Benchmark data for the recommender: NOT Shelf users. UNLOGGED because it
-- is large and fully reproducible from the source file.
CREATE UNLOGGED TABLE staging.gr_interaction (
    user_id      text NOT NULL,               -- anonymised hash in the dataset
    book_id      bigint NOT NULL,
    review_id    text,
    is_read      boolean,
    rating       smallint CHECK (rating BETWEEN 0 AND 5),  -- 0 = not rated
    date_added   timestamptz,
    date_updated timestamptz,
    read_at      timestamptz,
    started_at   timestamptz,
    batch_id     bigint NOT NULL,
    PRIMARY KEY (user_id, book_id)
);
CREATE INDEX ON staging.gr_interaction (book_id);

-- Compact CSV variant (goodreads_interactions.csv) uses dense integer ids
-- that must be joined through the two id-map files.
CREATE TABLE staging.gr_user_id_map (
    user_id_csv integer PRIMARY KEY,
    user_id     text NOT NULL UNIQUE,
    batch_id    bigint NOT NULL REFERENCES meta.load_batch
);
CREATE TABLE staging.gr_book_id_map (
    book_id_csv integer PRIMARY KEY,
    book_id     bigint NOT NULL UNIQUE,
    batch_id    bigint NOT NULL REFERENCES meta.load_batch
);

CREATE UNLOGGED TABLE staging.gr_review (
    review_id   text PRIMARY KEY,
    user_id     text NOT NULL,
    book_id     bigint NOT NULL,
    rating      smallint,
    review_text text,
    date_added  timestamptz,
    n_votes     integer,
    n_comments  integer,
    has_spoiler boolean,                       -- only known for the spoiler subset
    batch_id    bigint NOT NULL
);
CREATE INDEX ON staging.gr_review (book_id);
