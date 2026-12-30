# Datasets

The full registry is in `shelf/datasets/catalog.py`, and in the database (`meta.dataset`) after
`shelf init`. Print it with `shelf datasets list`.

## Recommended loading plan

The complete files are large: 2 GB of books, 4–11 GB of interactions and about 229 M records.
Start with one genre subset and grow from there.

| step | dataset(s) | approx. records | purpose |
|---|---|---:|---|
| 1 | `gr_books_poetry` (or `comics_graphic`, `young_adult`) | 36 k | first catalogue, quick to iterate on |
| 2 | `gr_authors`, `gr_works`, `gr_series`, `gr_genres` (complete files) | 0.4–2.4 M | joined against the subset; rows for other books are harmless |
| 3 | `gr_interactions_poetry` with `--only-known-books` | 2.7 M | recommender training and evaluation |
| 4 | `gr_reviews_spoiler_raw` with `--only-known-books` | ≤1.4 M | review context plus spoiler labels for explanations |
| 5 | Open Library enrichment (`shelf enrich`) | per ISBN | CC0 descriptions and subjects that take precedence over Goodreads |

```bash
shelf datasets fetch gr_books_poetry
shelf load books data/raw/goodreads_ucsd/goodreads_books_poetry.json.gz
shelf load authors data/raw/goodreads_ucsd/goodreads_book_authors.json.gz
shelf load works data/raw/goodreads_ucsd/goodreads_book_works.json.gz
shelf load series data/raw/goodreads_ucsd/goodreads_book_series.json.gz
shelf load genres data/raw/goodreads_ucsd/goodreads_book_genres_initial.json.gz
shelf load interactions data/raw/goodreads_ucsd/goodreads_interactions_poetry.json.gz --only-known-books
shelf transform && shelf quality --out docs/quality-report.md
```

## File formats (as handled by `shelf/ingest/goodreads.py`)

* **books**: one JSON object per line. Every value is a string and missing values are `""`.
  `authors` is `[{author_id, role}]`, `series` is a list of ids, `popular_shelves` is
  `[{name, count}]`. The series position only appears inside the title ("Dune (Dune Chronicles #1)")
  and is parsed out during the transform.
* **works**: `rating_dist` is a packed string `"5:n|4:n|…|total:n"`, which is parsed to JSON.
* **genres**: `{"book_id", "genres": {"fiction": 120, …}}`. The labels are composite
  (`"fantasy, paranormal"`) and are kept as scheme `goodreads_genre`.
* **interactions (json)**: dates look like `"Fri Aug 25 13:55:02 -0700 2017"`, and a rating of 0
  means not rated.
* **interactions (csv)**: uses dense integer ids. These are resolved through `user_id_map.csv` and
  `book_id_map.csv` during the insert, so those two files must be loaded first.
* **reviews_spoiler**: `review_sentences = [[is_spoiler, text], …]`, which is joined into the review text.

## Open APIs (enrichment)

| source | access | used for | status |
|---|---|---|---|
| Open Library | free, no key | edition, work and author by ISBN; descriptions; subjects; OLIDs | implemented (`shelf/ingest/openlibrary.py`) |
| Google Books | API key | cover and description fallback | planned |
| Hardcover | GraphQL with a token | modern metadata, series | planned |
| Wikidata | SPARQL | author and work identifiers, awards | planned |
| BookBrainz | REST | CC0 alternative | planned |
