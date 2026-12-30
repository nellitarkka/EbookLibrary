# Shelf: data layer

Shelf is a self-hosted, social ebook library with reading tracking and recommendations. This
repository holds its data and information-management core: the database model, dataset
ingestion, metadata enrichment and provenance, ebook identification, lending rules, data
quality, and the data side of the RAG recommender.

* **Design rationale:** [`docs/data-management.md`](docs/data-management.md)
* **Datasets and loading plan:** [`docs/datasets.md`](docs/datasets.md)

## Layout

```
db/migrations/          001_meta … 005_reco, 006_console_indexes (PostgreSQL 16 + pgvector)
shelf/ids.py            ISBN validation and normalisation
shelf/datasets/         dataset registry (catalogue) and checksummed, resumable downloader
shelf/ingest/goodreads.py   streaming JSONL/CSV loaders -> staging (lineage, rejects)
shelf/transform/        set-based, idempotent staging -> catalog transform (SQL)
shelf/merge.py          field-level provenance -> canonical values (trust ranking)
shelf/ingest/openlibrary.py  cached, throttled Open Library enrichment
shelf/ingest/ebook.py   EPUB (OPF), MOBI/AZW3 (EXTH) and PDF metadata extraction
shelf/resolve.py        file -> edition/work entity resolution (ISBN, then fuzzy, then create)
shelf/library.py        uploads (content-addressed), reading status, groups, lending, GDPR export
shelf/quality.py        data-quality checks -> meta.quality_result
shelf/reco/             embedding documents, embeddings (pgvector), retrieval for RAG
shelf/worker.py         background job queue (SKIP LOCKED)
shelf/web/              data console: datasets, lineage, provenance and curation, quality, library (FastAPI)
tests/                  sample files in Goodreads format with deliberate defects, and tests
```

## Quick start

```bash
docker compose up -d                      # PostgreSQL 16 + pgvector
pip install -e ".[dev]"
shelf init                                # migrations and dataset registry
python -m tests.sample_data data/sample   # small Goodreads-format files
shelf load books data/sample/goodreads_books.json.gz
shelf load authors data/sample/goodreads_book_authors.json.gz
shelf load works data/sample/goodreads_book_works.json.gz
shelf load series data/sample/goodreads_book_series.json.gz
shelf load genres data/sample/goodreads_book_genres_initial.json.gz
shelf transform
shelf quality
shelf lineage
shelf web                                 # data console on http://127.0.0.1:8000
pytest
```

The database URL defaults to `postgresql://shelf:shelf@localhost:5432/shelf`. Override it with
`SHELF_DATABASE_URL`.

## Reader app

`shelf web` now serves two things behind one login (`SHELF_ADMIN_PASSWORD`):

* **`/`: the reader app.** A visual bookshelf (spines and covers), ebook uploads (EPUB covers are
  extracted), reading status and 1-5 star ratings, Discover (search and themes), For You
  (recommendations with grounded reasons, plus "continue your series") and Insights (reading stats
  and taste profile).
* **`/console`: the data console** (datasets, lineage, provenance, quality).

Loading a genre collection the size a free hosted database can hold:

```bash
shelf datasets fetch gr_books_young_adult   # plus gr_authors, gr_works, gr_series, gr_genres
shelf datasets subset young_adult --works 15000
shelf load books data/subset/young_adult/goodreads_books_young_adult.json.gz --dataset-id gr_books_young_adult
#   ... authors, works, series, genres from data/subset/young_adult/
shelf transform
shelf cards        # cover/rating cards + "readers also enjoyed" links
shelf embed        # semantic embeddings (fastembed, BAAI/bge-small-en-v1.5): pip install -e ".[ml]"
```

Settings live in a git-ignored `.env` (`SHELF_DATABASE_URL`, `SHELF_ADMIN_PASSWORD`,
`SHELF_SECRET_KEY`). The `Dockerfile` deploys to Railway with a volume at `/app/storage` for uploads.

## Not built yet

Multi-user accounts (the app has one owner and one password), the LLM explanation step (retrieval and evidence
are ready in `shelf/reco/recommend.py`), a background worker on Railway (uploads are
processed inline; Open Library enrichment jobs queue up), and the other enrichment sources (Google Books, Hardcover, Wikidata).
