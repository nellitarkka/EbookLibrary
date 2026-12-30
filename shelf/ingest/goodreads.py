"""Streaming loaders for the UCSD Goodreads datasets -> staging schema.

Design:
* files are read line by line (gzip or plain), never fully in memory;
* every value is typed and cleaned here (Goodreads uses "" for missing);
* rows are COPY'd into a temp table, then upserted into staging, so loads
  are idempotent and re-runnable;
* every load is a meta.load_batch (lineage), and records that fail to parse
  are written to meta.rejected_record instead of being dropped.
"""
from __future__ import annotations

import csv
import gzip
import io
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Iterator

from ..datasets.download import sha256_file
from ..ids import classify


class Reject(Exception):
    """Raised by a parser for a record that cannot be loaded."""


# ---------------------------------------------------------------- helpers
def s(v: Any) -> str | None:
    if v is None:
        return None
    v = str(v).strip()
    return v or None


def i(v: Any) -> int | None:
    v = s(v)
    if v is None:
        return None
    try:
        return int(float(v))
    except ValueError:
        return None


def f(v: Any) -> float | None:
    v = s(v)
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def b(v: Any) -> bool | None:
    if isinstance(v, bool):
        return v
    v = s(v)
    return None if v is None else v.lower() in ("true", "1", "t", "yes")


def bounded(v: int | None, lo: int, hi: int) -> int | None:
    return v if v is not None and lo <= v <= hi else None


def gr_date(v: Any) -> datetime | None:
    """Goodreads timestamps look like 'Fri Aug 25 13:55:02 -0700 2017'."""
    v = s(v)
    if v is None:
        return None
    for fmt in ("%a %b %d %H:%M:%S %z %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            pass
    return None


def jdump(v: Any) -> str | None:
    return None if v in (None, "", [], {}) else json.dumps(v)


def required_id(d: dict, key: str) -> int:
    v = i(d.get(key))
    if v is None:
        raise Reject(f"missing {key}")
    return v


def open_text(path: Path) -> io.TextIOBase:
    return gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else open(path, encoding="utf-8")


def iter_jsonl(path: Path) -> Iterator[tuple[int, Any]]:
    with open_text(path) as fh:
        for n, line in enumerate(fh, 1):
            if line.strip():
                yield n, line


def iter_csv(path: Path) -> Iterator[tuple[int, Any]]:
    with open_text(path) as fh:
        reader = csv.DictReader(fh)
        for n, row in enumerate(reader, 2):
            yield n, row


# ---------------------------------------------------------------- parsers
def parse_book(d: dict) -> tuple:
    isbn13, status = classify(d.get("isbn"), d.get("isbn13"))
    return (
        required_id(d, "book_id"), i(d.get("work_id")), s(d.get("title")), s(d.get("title_without_series")),
        s(d.get("description")), s(d.get("isbn")), s(d.get("isbn13")), isbn13, status,
        s(d.get("asin")), s(d.get("kindle_asin")), s(d.get("language_code")), s(d.get("country_code")),
        s(d.get("publisher")), s(d.get("format")), s(d.get("edition_information")),
        bounded(i(d.get("num_pages")), 1, 100_000),
        bounded(i(d.get("publication_year")), -3000, 2100),
        bounded(i(d.get("publication_month")), 1, 12), bounded(i(d.get("publication_day")), 1, 31),
        b(d.get("is_ebook")), f(d.get("average_rating")), i(d.get("ratings_count")),
        i(d.get("text_reviews_count")), s(d.get("image_url")), s(d.get("url")),
        jdump(d.get("authors")), jdump(d.get("series")), jdump(d.get("popular_shelves")),
        jdump(d.get("similar_books")),
    )


def parse_author(d: dict) -> tuple:
    name = s(d.get("name"))
    if name is None:
        raise Reject("author without name")
    return (required_id(d, "author_id"), name, f(d.get("average_rating")),
            i(d.get("ratings_count")), i(d.get("text_reviews_count")))


def parse_rating_dist(v: Any) -> str | None:
    # "5:2000|4:1500|3:500|2:100|1:50|total:4150"
    v = s(v)
    if not v:
        return None
    out = {}
    for part in v.split("|"):
        k, _, n = part.partition(":")
        if (n := i(n)) is not None:
            out[k] = n
    return jdump(out)


def parse_work(d: dict) -> tuple:
    return (required_id(d, "work_id"), i(d.get("best_book_id")), s(d.get("original_title")),
            bounded(i(d.get("original_publication_year")), -3000, 2100), s(d.get("original_language_id")),
            s(d.get("media_type")), i(d.get("books_count")), i(d.get("ratings_count")),
            i(d.get("ratings_sum")), parse_rating_dist(d.get("rating_dist")))


def parse_series(d: dict) -> tuple:
    return (required_id(d, "series_id"), s(d.get("title")), s(d.get("description")), s(d.get("note")),
            b(d.get("numbered")), i(d.get("series_works_count")), i(d.get("primary_work_count")))


def parse_genre(d: dict) -> tuple:
    genres = {k: i(v) or 0 for k, v in (d.get("genres") or {}).items()}
    return (required_id(d, "book_id"), json.dumps(genres))


def parse_interaction(d: dict) -> tuple:
    uid = s(d.get("user_id"))
    if uid is None:
        raise Reject("missing user_id")
    return (uid, required_id(d, "book_id"), s(d.get("review_id")), b(d.get("is_read")),
            bounded(i(d.get("rating")), 0, 5), gr_date(d.get("date_added")), gr_date(d.get("date_updated")),
            gr_date(d.get("read_at")), gr_date(d.get("started_at")))


def parse_interaction_csv(d: dict) -> tuple:
    return (required_id(d, "user_id"), required_id(d, "book_id"), b(d.get("is_read")),
            bounded(i(d.get("rating")), 0, 5))


def parse_review(d: dict) -> tuple:
    rid, uid = s(d.get("review_id")), s(d.get("user_id"))
    if rid is None or uid is None:
        raise Reject("missing review_id/user_id")
    text = s(d.get("review_text"))
    if text is None and d.get("review_sentences"):  # sentence-level spoiler file: [[is_spoiler, "text"], ...]
        text = " ".join(sent for _, sent in d["review_sentences"])
    has_spoiler = d.get("has_spoiler")
    return (rid, uid, required_id(d, "book_id"), bounded(i(d.get("rating")), 0, 5), text,
            gr_date(d.get("date_added") or d.get("timestamp")), i(d.get("n_votes")), i(d.get("n_comments")),
            b(has_spoiler) if has_spoiler is not None else None)


def parse_user_map(d: dict) -> tuple:
    return (required_id(d, "user_id_csv"), s(d["user_id"]))


def parse_book_map(d: dict) -> tuple:
    return (required_id(d, "book_id_csv"), required_id(d, "book_id"))


# ---------------------------------------------------------------- specs
@dataclass
class Spec:
    table: str
    columns: list[str]
    parse: Callable[[dict], tuple]
    key: list[str]
    reader: Callable[[Path], Iterator] = iter_jsonl
    json_lines: bool = True
    temp_types: dict[str, str] = field(default_factory=dict)   # only for custom temp tables
    insert_sql: str | None = None                                # custom temp -> staging insert
    book_filter_column: str | None = None                        # supports only_known_books

    def default_insert(self, only_known_books: bool) -> str:
        cols = ", ".join(self.columns)
        upd = ", ".join(f"{c} = EXCLUDED.{c}" for c in self.columns + ["batch_id"] if c not in self.key)
        where = ""
        if only_known_books and self.book_filter_column:
            where = f"WHERE {self.book_filter_column} IN (SELECT book_id FROM staging.gr_book)"
        return (f"INSERT INTO {self.table} ({cols}, batch_id) SELECT {cols}, %(batch)s FROM _load {where} "
                f"ON CONFLICT ({', '.join(self.key)}) DO UPDATE SET {upd}")


BOOK_COLS = ["book_id", "work_id", "title", "title_without_series", "description", "isbn10_raw", "isbn13_raw",
             "isbn13", "isbn_status", "asin", "kindle_asin", "language_code", "country_code", "publisher",
             "format", "edition_information", "num_pages", "publication_year", "publication_month",
             "publication_day", "is_ebook", "average_rating", "ratings_count", "text_reviews_count",
             "image_url", "url", "authors", "series_ids", "popular_shelves", "similar_books"]
INTERACTION_COLS = ["user_id", "book_id", "review_id", "is_read", "rating", "date_added", "date_updated",
                    "read_at", "started_at"]
REVIEW_COLS = ["review_id", "user_id", "book_id", "rating", "review_text", "date_added", "n_votes",
               "n_comments", "has_spoiler"]

SPECS: dict[str, Spec] = {
    "books": Spec("staging.gr_book", BOOK_COLS, parse_book, ["book_id"]),
    "authors": Spec("staging.gr_author", ["author_id", "name", "average_rating", "ratings_count",
                                          "text_reviews_count"], parse_author, ["author_id"]),
    "works": Spec("staging.gr_work", ["work_id", "best_book_id", "original_title", "original_publication_year",
                                      "original_language_id", "media_type", "books_count", "ratings_count",
                                      "ratings_sum", "rating_dist"], parse_work, ["work_id"]),
    "series": Spec("staging.gr_series", ["series_id", "title", "description", "note", "numbered",
                                         "series_works_count", "primary_work_count"], parse_series, ["series_id"]),
    "genres": Spec("staging.gr_genre", ["book_id", "genres"], parse_genre, ["book_id"]),
    "interactions": Spec("staging.gr_interaction", INTERACTION_COLS, parse_interaction, ["user_id", "book_id"],
                         book_filter_column="book_id"),
    "reviews": Spec("staging.gr_review", REVIEW_COLS, parse_review, ["review_id"], book_filter_column="book_id"),
    "user_id_map": Spec("staging.gr_user_id_map", ["user_id_csv", "user_id"], parse_user_map, ["user_id_csv"],
                        reader=iter_csv, json_lines=False),
    "book_id_map": Spec("staging.gr_book_id_map", ["book_id_csv", "book_id"], parse_book_map, ["book_id_csv"],
                        reader=iter_csv, json_lines=False),
    # compact CSV interactions: dense ids are resolved through the two id maps on insert
    "interactions_csv": Spec(
        "staging.gr_interaction", ["user_id_csv", "book_id_csv", "is_read", "rating"], parse_interaction_csv,
        ["user_id", "book_id"], reader=iter_csv, json_lines=False,
        temp_types={"user_id_csv": "integer", "book_id_csv": "integer", "is_read": "boolean", "rating": "smallint"},
        insert_sql="""
            INSERT INTO staging.gr_interaction (user_id, book_id, is_read, rating, batch_id)
            SELECT um.user_id, bm.book_id, l.is_read, l.rating, %(batch)s
            FROM _load l
            JOIN staging.gr_user_id_map um ON um.user_id_csv = l.user_id_csv
            JOIN staging.gr_book_id_map bm ON bm.book_id_csv = l.book_id_csv
            {filter}
            ON CONFLICT (user_id, book_id) DO UPDATE SET is_read = EXCLUDED.is_read,
                rating = EXCLUDED.rating, batch_id = EXCLUDED.batch_id""",
        book_filter_column="bm.book_id"),
}
SPECS["reviews_spoiler"] = SPECS["reviews_spoiler_raw"] = SPECS["reviews"]


# ---------------------------------------------------------------- driver
def load_file(conn, kind: str, path: str | Path, *, dataset_id: str | None = None, limit: int | None = None,
              only_known_books: bool = False, chunk_rows: int = 50_000) -> dict:
    """Load one source file into staging. Returns batch statistics."""
    spec, path = SPECS[kind], Path(path)
    params = {"kind": kind, "limit": limit, "only_known_books": only_known_books}
    batch = conn.execute(
        "INSERT INTO meta.load_batch (dataset_id, source_id, file_path, file_sha256, params) "
        "VALUES (%s, 'goodreads_ucsd', %s, %s, %s) RETURNING batch_id",
        (dataset_id, str(path), sha256_file(path), json.dumps(params))).fetchone()["batch_id"]
    conn.commit()

    stats = {"batch_id": batch, "read": 0, "loaded": 0, "rejected": 0}
    rejects: list[tuple] = []
    try:
        if spec.temp_types:
            cols_sql = ", ".join(f"{c} {t}" for c, t in spec.temp_types.items())
            conn.execute(f"CREATE TEMP TABLE _load ({cols_sql})")
        else:
            conn.execute(f"CREATE TEMP TABLE _load (LIKE {spec.table})")
            conn.execute("ALTER TABLE _load DROP COLUMN batch_id")
        insert = (spec.insert_sql.format(filter=(f"WHERE {spec.book_filter_column} IN "
                                                 "(SELECT book_id FROM staging.gr_book)") if only_known_books else "")
                  if spec.insert_sql else spec.default_insert(only_known_books))

        def flush(rows: list[tuple]) -> None:
            with conn.cursor() as cur:
                with cur.copy(f"COPY _load ({', '.join(spec.columns)}) FROM STDIN") as cp:
                    for r in rows:
                        cp.write_row(r)
                cur.execute(insert, {"batch": batch})
                stats["loaded"] += cur.rowcount
                cur.execute("TRUNCATE _load")
            conn.commit()  # commit per chunk: multi-GB files must not be one giant transaction

        buf: list[tuple] = []
        for line_no, raw in spec.reader(path):
            if limit is not None and stats["read"] >= limit:
                break
            stats["read"] += 1
            try:
                rec = json.loads(raw) if spec.json_lines else raw
                buf.append(spec.parse(rec))
            except (Reject, json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
                stats["rejected"] += 1
                rejects.append((batch, line_no, f"{type(e).__name__}: {e}",
                                raw if isinstance(raw, str) else json.dumps(raw)))
            if len(buf) >= chunk_rows:
                flush(buf)
                buf = []
        if buf:
            flush(buf)
        if rejects:
            with conn.cursor() as cur:
                cur.executemany("INSERT INTO meta.rejected_record VALUES (%s, %s, %s, %s)", rejects)
        conn.execute("DROP TABLE _load")
        conn.execute("""UPDATE meta.load_batch SET status='succeeded', finished_at=now(),
                        rows_read=%s, rows_loaded=%s, rows_rejected=%s WHERE batch_id=%s""",
                     (stats["read"], stats["loaded"], stats["rejected"], batch))
        conn.commit()
    except Exception as e:
        conn.rollback()
        conn.execute("DROP TABLE IF EXISTS _load")
        conn.execute("UPDATE meta.load_batch SET status='failed', finished_at=now(), error=%s WHERE batch_id=%s",
                     (str(e), batch))
        conn.commit()
        raise
    return stats
