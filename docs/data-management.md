# Shelf: data and information management design

This document covers the data side of Shelf: what data exists, where it comes from, how it is
modelled, how it is kept trustworthy, and who may see it. It is the main document for the
information-management part of the project.

## 1. Data layers

```
 external datasets & APIs          uploaded files
 (Goodreads UCSD, Open Library,    (EPUB / MOBI / PDF)
  Google Books, Hardcover, ...)            │
            │                              │  metadata extraction (OPF, EXTH, PDF Info)
            ▼                              ▼
   ┌──────────────┐   transform    ┌──────────────┐   derive    ┌──────────────┐
   │   staging    │ ─────────────▶ │   catalog    │ ──────────▶ │     reco     │
   │ typed copies │  (set-based,   │  canonical   │ (documents, │ embeddings,  │
   │ of source    │   idempotent)  │ work/edition │  vectors)   │ recommend.   │
   │ files        │                │ model + prov.│             │              │
   └──────────────┘                └──────┬───────┘             └──────────────┘
            ▲                             │ referenced by
            │ lineage                     ▼
   ┌──────────────┐                ┌──────────────┐
   │     meta     │                │   library    │  personal data:
   │ catalog of   │                │ users, files,│  copies, reading status,
   │ datasets,    │                │ status, loans│  groups, loans
   │ batches, DQ  │                └──────────────┘
   └──────────────┘
```

| Schema | Holds | Can be rebuilt? | Contains personal data? |
|---|---|---|---|
| `meta` | source & dataset registry, load batches, rejected records, quality results, job queue | no (it is the audit log) | no |
| `staging` | typed, cleaned copies of external files, one table per file type | yes, by reloading the files | pseudonymous benchmark users (Goodreads hashes) |
| `catalog` | works, editions, authors, series, subjects, identifier crosswalk, field-level provenance | mostly (except `user` assertions and works created from uploads) | no |
| `library` | users, file blobs, copies, reading status and history, groups, loans | **no** (primary data) | **yes** |
| `reco` | embedding documents, vectors, generated recommendations | yes (documents and vectors) | recommendations only |

Personal data is kept to `library` and `reco.recommendation`, so a GDPR export or erasure only has
to cover those two places (`library.export_user_data`, `ON DELETE CASCADE` from `app_user`).

## 2. Conceptual model

Shelf separates the work from the edition, following FRBR/IFLA-LRM and Open Library:

* A **work** is the abstract book ("Dune"). Reading status, ratings, genres and recommendations
  attach to works, because a reader reads *Dune*, not ISBN 9780441013593.
* An **edition** is one concrete publication (the 2005 Ace paperback, or an EPUB). Files,
  ISBNs and loans attach to editions and copies.
* A **copy** is one user's ownership of one file. The file itself (`file_blob`) is stored once,
  keyed by its SHA-256. If two friends upload the same EPUB, there are two copies and one blob.

```mermaid
erDiagram
    WORK ||--o{ EDITION : "realised as"
    WORK ||--o{ WORK_AUTHOR : ""
    AUTHOR ||--o{ WORK_AUTHOR : "role, position"
    SERIES ||--o{ SERIES_WORK : "position"
    WORK ||--o{ SERIES_WORK : ""
    WORK ||--o{ WORK_SUBJECT : "weight, source"
    SUBJECT ||--o{ WORK_SUBJECT : "scheme"
    EDITION ||--o{ COPY : ""
    FILE_BLOB ||--o{ COPY : "sha256"
    APP_USER ||--o{ COPY : owns
    APP_USER ||--o{ READING_ENTRY : ""
    WORK ||--o{ READING_ENTRY : ""
    READING_ENTRY ||--o{ READING_EVENT : "history (trigger)"
    FRIEND_GROUP ||--o{ GROUP_MEMBER : ""
    APP_USER ||--o{ GROUP_MEMBER : ""
    COPY ||--o{ LOAN : "max 1 active"
    WORK ||--o| WORK_DOCUMENT : "text for embedding"
    WORK ||--o{ WORK_EMBEDDING : "per model"
    EXTERNAL_ID }o--|| WORK : "crosswalk (also edition/author/series)"
    ASSERTION }o--|| WORK : "field-level provenance"
```

## 3. Identity and integration of several sources

The same book shows up as a Goodreads book id, an ISBN-10, an ISBN-13, an ASIN, an Open Library
OLID and a Wikidata QID. Shelf handles this with an identifier crosswalk, `catalog.external_id`:

* `(entity_type, id_type, value)` is the primary key, so one identifier can only point at one entity.
* Every transform looks up its entity through this table, which makes loads idempotent:
  running the same file twice adds nothing (this is tested).
* ISBNs are normalised before they are stored: separators are stripped, the checksum is
  validated and ISBN-10 is converted to ISBN-13 (`shelf/ids.py`). A 1982 edition listed only
  with ISBN-10 `0345339681` and a file carrying `978-0-345-33968-3` resolve to the same edition.
* When two source records claim the same ISBN (a known Goodreads defect), the first one keeps
  it. The collision is counted by the quality check `isbn_collision_count`, not silently merged.

Uploaded files are linked to the catalogue by `shelf/resolve.py`, starting from the strongest
evidence:

1. ISBN found in the file → exact edition (confidence 1.0)
2. trigram similarity of normalised title and author (`pg_trgm`, `catalog.norm_key`) → existing
   work with a new edition (`fuzzy`, with a score; low scores are flagged for the user to confirm)
3. no match → a new work is created from the file's own metadata (`created`)

## 4. Provenance and conflicting sources

Sources disagree. Goodreads and Open Library often have different descriptions, page counts and
publication years. Shelf does not overwrite one with the other. It records **assertions**:

```
catalog.assertion(entity_type, entity_id, field, value, source_id, batch_id, retrieved_at)
```

The value shown in the app (the column on `work`, `edition` or `author`) is taken from the most
trusted source for each field. `meta.source.trust_rank` sets the order:

| rank | source | why |
|---:|---|---|
| 0 | `user` | a manual correction by the owner always wins |
| 10 | Open Library | CC0 and curated by librarians |
| 15 | Wikidata, BookBrainz | CC0, structured |
| 20–25 | Hardcover, Google Books | good coverage, but proprietary terms |
| 30 | Goodreads UCSD | large, but a 2017 snapshot and academic-only |
| 40 | file metadata (OPF/EXTH) | often missing or wrong |

`catalog.v_current_assertion` picks the winner for each field and `shelf/merge.py` writes it into
the entity columns. `catalog.v_conflict` lists every field where sources disagree, which gives
curation work and a measurable quality indicator. Each assertion also carries its `batch_id`, so
any value can be traced back to the exact file (and its SHA-256) it came from.

## 5. Lineage

* `meta.dataset` is the data catalogue: all 37 UCSD files with URL, size, record count, entity
  type and their role in the project (`shelf datasets list`).
* `shelf datasets fetch` writes a `*.manifest.json` next to every downloaded file with the URL,
  byte size, SHA-256 and download time.
* Every load creates a `meta.load_batch` row (file path, SHA-256, parameters, rows
  read/loaded/rejected, status). Staging rows and assertions keep their `batch_id`.
* Records that fail to parse go to `meta.rejected_record` with the reason and the original line.
  Nothing is dropped silently.

## 6. Data quality

`shelf quality` runs the checks in `shelf/quality.py` and stores the results in
`meta.quality_result`, so quality can be compared between loads. The checks cover four
dimensions:

| dimension | examples |
|---|---|
| validity | invalid ISBN checksums, out-of-range years and pages (set to NULL on load) |
| completeness | share of works with a description, an author or a genre |
| consistency / referential integrity | books without a work, author ids that are missing from the authors file, interactions for unknown books |
| uniqueness | ISBN collisions, possible duplicate works (same normalised title and author) |
| timeliness of derived data | embeddings whose source document has changed (`reco.v_stale_embedding`) |

`docs/quality-report-sample.md` is an example report from the bundled sample files. Those files
contain deliberate defects, so several checks fail on purpose.

## 7. Business rules in the database

The rules sit in the schema rather than only in application code, so no client can get around them:

* **One copy, one reader:** a partial unique index `loan(copy_id) WHERE returned_at IS NULL`.
* **Only the owner lends, only lendable copies, and only within a shared friend group:**
  trigger `library.check_loan`.
* **A rating requires status `read`**, and the finish date cannot be before the start date
  (CHECK constraints).
* **Reading history:** status changes are appended to `library.reading_event` by an AFTER
  trigger. This covers re-reads, reading pace and audit.

## 8. Data for the recommender

* `reco.work_document` is the text that gets embedded and is later retrieved as RAG context:
  title, authors, year, series and position, top genres and reader tags, and the description
  (cut to 2,000 characters). It contains no user data, so it is the same for every user.
* Each document is hashed. Each embedding stores the hash it was computed from, so a stale
  vector can be detected and recomputed after a metadata update.
* Embeddings are versioned by `model_id`. Several models can coexist, which makes evaluation
  possible.
* Retrieval for a user starts from a weighted centroid of their own works (read and rated
  above want-to-read) and of works friends rated 4 or higher. The seeds are returned as
  `evidence`. These are the only facts the LLM explanation step may cite, which keeps
  explanations grounded.
* Goodreads interactions and reviews in `staging` are **benchmark data**: offline training and
  evaluation (for example hit-rate@k on held-out reads), never mixed with real Shelf users. The
  spoiler-labelled review subset is the intended filter for keeping spoilers out of generated
  explanations.

## 9. Licensing and ethics

| data | licence | consequence |
|---|---|---|
| UCSD Goodreads | academic use only, citation required | fine for the thesis. **Must not be shipped in a public or self-hosted release**: such a release starts from Open Library instead |
| Open Library, Wikidata, BookBrainz | CC0 | can be stored and redistributed |
| Google Books | API terms restrict caching | store identifiers, fetch display data again when needed |
| Hardcover | API terms | check before storing |
| user files | owned by the user | only DRM-free files; lending is limited to one reader at a time |

Citations for the Goodreads data:
* Mengting Wan, Julian McAuley. *Item Recommendation on Monotonic Behavior Chains.* RecSys 2018.
* Mengting Wan, Rishabh Misra, Ndapa Nakashole, Julian McAuley. *Fine-Grained Spoiler Detection
  from Large-Scale Review Corpora.* ACL 2019.

## 10. Data console (web)

`shelf web` starts a server-rendered console at http://127.0.0.1:8000 (`shelf/web/`). Its pages
correspond to the sections above, so every design decision in this document can be shown on live data:

| page | shows | section |
|---|---|---|
| Overview | row counts per layer, recent loads, quality status, job queue | 1 |
| Datasets | registry joined with files on disk and load batches: stage *registered → downloaded → loaded*; **integrity** (manifest SHA-256 vs. the SHA-256 recorded by the last load); **registry drift** (database copy differs from `catalog.py`) | 5 |
| Lineage | every batch, its parameters and file hash, rejected records grouped by reason with the original line, how many staging rows the batch still owns (a later load re-stamps rows it updates), and the catalogue assertions it produced | 5 |
| Sources | trust ranking, licence and usage terms, and how much each source contributes | 4, 9 |
| Works | fuzzy search on normalised titles and author names; **issue filters** that list the records behind each quality check | 2, 6 |
| Work | field provenance (every source's value, winner marked, link to its batch), identifier crosswalk, subjects per vocabulary, editions, embedding freshness | 3, 4, 8 |
| Conflicts | `catalog.v_conflict`, filterable by field | 4 |
| Quality | latest value of each check, pass/fail against its rule, a trend over the last 20 runs, "run now", and a link to the affected records | 6 |
| Users | personal data per user, match confidence of uploads, loans, and the GDPR export as JSON | 1, 7 |

**Curation.** A correction made on a work page is not an edit of the column. It is stored as an
assertion from source `user` (trust rank 0), and the canonical value is derived again through
`merge.apply_canonical`. The values it overrides stay visible, the correction can be withdrawn
(the next most trusted source wins again), and only the fields in `merge.FIELDS` can be curated,
with input typed per field.

The console has no login yet, and it binds to 127.0.0.1 by default because the library pages
show personal data.
