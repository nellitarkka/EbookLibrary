"""Dataset registry: every external dataset the project can use, why, and how
it is loaded. Synced into meta.dataset so lineage rows can reference it.

Sizes/record counts are from the UCSD dataset page (Wan & McAuley).
Licence: academic/non-commercial use; cite
  M. Wan, J. McAuley. "Item Recommendation on Monotonic Behavior Chains". RecSys 2018.
  M. Wan, R. Misra, N. Nakashole, J. McAuley. "Fine-Grained Spoiler Detection from
  Large-Scale Review Corpora". ACL 2019.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass

BASE = "https://mcauleylab.ucsd.edu/public_datasets/gdrive/goodreads/"


@dataclass(frozen=True)
class Dataset:
    dataset_id: str
    title: str
    url: str
    entity: str
    file_format: str
    role: str
    loader: str | None
    approx_bytes: int | None = None
    approx_records: int | None = None
    genre_subset: str | None = None
    source_id: str = "goodreads_ucsd"


GB = 1024**3

DATASETS: list[Dataset] = [
    # --- book metadata -----------------------------------------------------
    Dataset("gr_books", "Detailed book graph (editions)", BASE + "goodreads_books.json.gz", "book",
            "jsonl.gz", "Seed catalogue: editions, ISBNs, descriptions, shelves", "books",
            approx_bytes=2 * GB, approx_records=2_360_655),
    Dataset("gr_authors", "Authors", BASE + "goodreads_book_authors.json.gz", "author",
            "jsonl.gz", "Author names for the catalogue", "authors", approx_records=829_529),
    Dataset("gr_works", "Works (abstract books)", BASE + "goodreads_book_works.json.gz", "work",
            "jsonl.gz", "Groups editions into works; original title/year", "works",
            approx_records=1_521_962),
    Dataset("gr_series", "Book series", BASE + "goodreads_book_series.json.gz", "series",
            "jsonl.gz", "Series membership for 'next in series' signals", "series",
            approx_records=400_390),
    Dataset("gr_genres", "Fuzzy genres", BASE + "goodreads_book_genres_initial.json.gz", "genre",
            "jsonl.gz", "Genre subjects (from shelf keyword matching)", "genres",
            approx_records=2_360_655),
    # --- shelves / interactions ---------------------------------------------
    Dataset("gr_interactions_csv", "User-book interactions (compact CSV)", BASE + "goodreads_interactions.csv",
            "interaction", "csv", "Offline training/evaluation data for the recommender",
            "interactions_csv", approx_bytes=int(4.1 * GB), approx_records=228_648_342),
    Dataset("gr_book_id_map", "book_id_map.csv", BASE + "book_id_map.csv", "id_map", "csv",
            "Maps CSV book ids to Goodreads book ids", "book_id_map"),
    Dataset("gr_user_id_map", "user_id_map.csv", BASE + "user_id_map.csv", "id_map", "csv",
            "Maps CSV user ids to anonymised user ids", "user_id_map"),
    Dataset("gr_interactions", "User-book interactions (detailed)", BASE + "goodreads_interactions_dedup.json.gz",
            "interaction", "jsonl.gz", "Interactions with dates: reading timelines", "interactions",
            approx_bytes=11 * GB, approx_records=228_648_342),
    Dataset("gr_book_clubs", "User - book club mapping", BASE + "book_clubs.json", "club", "json",
            "Reference for group behaviour (friend-group analogue); not loaded yet", None),
    # --- reviews --------------------------------------------------------------
    Dataset("gr_reviews", "Complete reviews (multilingual)", BASE + "goodreads_reviews_dedup.json.gz",
            "review", "jsonl.gz", "Review text as RAG context for explanations", "reviews",
            approx_records=15_739_967),
    Dataset("gr_reviews_spoiler", "English reviews, sentence-level spoiler labels",
            BASE + "goodreads_reviews_spoiler.json.gz", "review", "jsonl.gz",
            "Filter spoilers out of generated explanations", "reviews_spoiler",
            approx_records=1_378_033),
    Dataset("gr_reviews_spoiler_raw", "English reviews, raw text, spoiler flag",
            BASE + "goodreads_reviews_spoiler_raw.json.gz", "review", "jsonl.gz",
            "As above, unparsed", "reviews_spoiler_raw", approx_records=1_378_033),
]

# By-genre subsets: same file formats, much smaller -> the practical choice
# for development and for the thesis experiments.
GENRES = {
    "children": (124_082, 10_059_349, 734_640),
    "comics_graphic": (89_411, 7_347_630, 542_338),
    "fantasy_paranormal": (258_585, 55_397_550, 3_424_641),
    "history_biography": (302_935, 31_479_229, 2_066_193),
    "mystery_thriller_crime": (219_235, 24_799_896, 1_849_236),
    "poetry": (36_514, 2_734_350, 154_555),
    "romance": (335_449, 42_792_856, 3_565_378),
    "young_adult": (93_398, 34_919_254, 2_389_900),
}
for g, (nb, ni, nr) in GENRES.items():
    DATASETS += [
        Dataset(f"gr_books_{g}", f"Books: {g}", f"{BASE}byGenre/goodreads_books_{g}.json.gz", "book",
                "jsonl.gz", "Genre-scoped catalogue subset", "books", approx_records=nb, genre_subset=g),
        Dataset(f"gr_interactions_{g}", f"Interactions: {g}", f"{BASE}byGenre/goodreads_interactions_{g}.json.gz",
                "interaction", "jsonl.gz", "Genre-scoped recommender data", "interactions",
                approx_records=ni, genre_subset=g),
        Dataset(f"gr_reviews_{g}", f"Reviews: {g}", f"{BASE}byGenre/goodreads_reviews_{g}.json.gz", "review",
                "jsonl.gz", "Genre-scoped review text", "reviews", approx_records=nr, genre_subset=g),
    ]

BY_ID = {d.dataset_id: d for d in DATASETS}


def sync(conn) -> int:
    """Upsert the registry into meta.dataset."""
    cols = ["dataset_id", "source_id", "title", "url", "entity", "file_format",
            "approx_bytes", "approx_records", "genre_subset", "role", "loader"]
    sql = (f"INSERT INTO meta.dataset ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
           f"ON CONFLICT (dataset_id) DO UPDATE SET "
           + ", ".join(f"{c} = EXCLUDED.{c}" for c in cols[1:]))
    with conn.cursor() as cur:
        cur.executemany(sql, [tuple(asdict(d)[c] for c in cols) for d in DATASETS])
    conn.commit()
    return len(DATASETS)


def as_json() -> str:
    return json.dumps([asdict(d) for d in DATASETS], indent=2)
