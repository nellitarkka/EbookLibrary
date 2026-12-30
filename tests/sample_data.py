"""Small files in the exact UCSD Goodreads format, with deliberate defects:
an invalid ISBN, an ISBN-10-only edition, an ISBN collision, a book without
work_id, a missing author reference, a malformed JSON line, empty strings
for missing values. Used by tests and by `python -m tests.sample_data DIR`.
"""
from __future__ import annotations

import csv
import gzip
import json
import sys
from pathlib import Path

from shelf.ids import isbn13_check_digit


def isbn13(prefix12: str) -> str:
    return prefix12 + isbn13_check_digit(prefix12)


HOBBIT_13 = isbn13("978061826030")
FELLOWSHIP_13 = isbn13("978054792822")
DUNE_13 = isbn13("978044101359")
MESSIAH_13 = isbn13("978059319846")
HOBBIT_10 = "0345339681"     # valid ISBN-10 (1982 Ballantine)


def book(**kw) -> dict:
    base = {k: "" for k in ["isbn", "text_reviews_count", "country_code", "language_code", "asin", "is_ebook",
                            "average_rating", "kindle_asin", "description", "format", "link", "publisher",
                            "num_pages", "publication_day", "isbn13", "publication_month", "edition_information",
                            "publication_year", "url", "image_url", "ratings_count", "work_id", "title",
                            "title_without_series"]}
    base.update(series=[], popular_shelves=[], similar_books=[], authors=[])
    base.update(kw)
    return base


BOOKS = [
    book(book_id="5907", work_id="1540236", title="The Hobbit (Middle-earth Universe)",
         title_without_series="The Hobbit", isbn13=HOBBIT_13, isbn="0618260307", language_code="eng",
         publisher="Houghton Mifflin", num_pages="366", publication_year="2002", publication_month="8",
         publication_day="15", is_ebook="false", average_rating="4.25", ratings_count="2530894",
         description="Bilbo Baggins is a hobbit who enjoys a comfortable life, rarely travelling further than "
                     "his pantry. But his contentment is disturbed when the wizard Gandalf and a company of "
                     "dwarves arrive to sweep him away on an adventure to reclaim a dragon's treasure.",
         authors=[{"author_id": "656983", "role": ""}], series=["262012"], format="Paperback",
         popular_shelves=[{"count": "5000", "name": "to-read"}, {"count": "800", "name": "fantasy"},
                          {"count": "300", "name": "classics"}, {"count": "120", "name": "adventure"}],
         image_url="https://images.gr-assets.com/books/1.jpg"),
    book(book_id="1046", work_id="1540236", title="The Hobbit", title_without_series="The Hobbit",
         isbn=HOBBIT_10, language_code="eng", publisher="Ballantine", num_pages="304",
         publication_year="1982", ratings_count="1200", authors=[{"author_id": "656983", "role": ""}],
         image_url="https://s.gr-assets.com/assets/nophoto/book/111x148.png"),
    book(book_id="34", work_id="3204327", title="The Fellowship of the Ring (The Lord of the Rings, #1)",
         title_without_series="The Fellowship of the Ring", isbn13=FELLOWSHIP_13, language_code="eng",
         num_pages="432", publication_year="2012", ratings_count="2000000",
         description="One Ring to rule them all. Frodo inherits the Ring and must journey to Mordor "
                     "with the fellowship to destroy it.",
         authors=[{"author_id": "656983", "role": ""}, {"author_id": "999999", "role": "Illustrator"}],
         series=["66175"], popular_shelves=[{"count": "900", "name": "fantasy"}, {"count": "40", "name": "epic"}]),
    book(book_id="44767458", work_id="3634639", title="Dune (Dune Chronicles #1)", title_without_series="Dune",
         isbn13=DUNE_13, language_code="eng", publisher="Ace", num_pages="604", publication_year="2005",
         ratings_count="900000",
         description="Set on the desert planet Arrakis, Dune is the story of Paul Atreides, heir to a noble "
                     "family tasked with ruling an inhospitable world where the only thing of value is the spice.",
         authors=[{"author_id": "58", "role": ""}], series=["45935"],
         popular_shelves=[{"count": "700", "name": "science-fiction"}, {"count": "200", "name": "classics"}]),
    book(book_id="44492285", work_id="3634570", title="Dune Messiah (Dune Chronicles #2)",
         title_without_series="Dune Messiah", isbn13=MESSIAH_13, language_code="eng", num_pages="256",
         publication_year="2019", ratings_count="200000",
         description="Twelve years after the events of Dune, Paul Atreides rules as emperor of the known "
                     "universe, but his jihad and the spice have a terrible price.",
         authors=[{"author_id": "58", "role": ""}], series=["45935"],
         popular_shelves=[{"count": "300", "name": "science-fiction"}]),
    # defect: ISBN with a bad checksum
    book(book_id="27494", work_id="1255581", title="Leaves of Grass", title_without_series="Leaves of Grass",
         isbn13="9780140421991", language_code="eng", publication_year="1855", ratings_count="70000",
         description="Walt Whitman's poetry collection celebrating the self, democracy and nature.",
         authors=[{"author_id": "1938", "role": ""}], popular_shelves=[{"count": "90", "name": "poetry"}]),
    # defect: no work_id
    book(book_id="777", title="Orphan Edition", authors=[{"author_id": "58", "role": ""}]),
    # defect: same ISBN as the 2005 Dune edition (collision)
    book(book_id="888", work_id="3634639", title="Dune", title_without_series="Dune", isbn13=DUNE_13,
         publication_year="2006", authors=[{"author_id": "58", "role": ""}]),
]

AUTHORS = [
    {"average_rating": "4.36", "author_id": "656983", "text_reviews_count": "1", "name": "J.R.R. Tolkien",
     "ratings_count": "1"},
    {"average_rating": "4.0", "author_id": "58", "text_reviews_count": "1", "name": "Frank Herbert",
     "ratings_count": "1"},
    {"average_rating": "4.1", "author_id": "1938", "text_reviews_count": "1", "name": "Walt Whitman",
     "ratings_count": "1"},
    {"average_rating": "", "author_id": "", "text_reviews_count": "", "name": "No Id", "ratings_count": ""},
]

WORKS = [
    {"work_id": "1540236", "best_book_id": "5907", "original_title": "The Hobbit, or There and Back Again",
     "original_publication_year": "1937", "original_language_id": "", "media_type": "book", "books_count": "2",
     "ratings_count": "2531000", "ratings_sum": "10000000", "rating_dist": "5:1000|4:500|3:100|2:10|1:5|total:1615"},
    {"work_id": "3204327", "best_book_id": "34", "original_title": "The Fellowship of the Ring",
     "original_publication_year": "1954", "media_type": "book", "rating_dist": ""},
    {"work_id": "3634639", "best_book_id": "44767458", "original_title": "Dune",
     "original_publication_year": "1965", "media_type": "book", "rating_dist": ""},
    {"work_id": "3634570", "best_book_id": "44492285", "original_title": "Dune Messiah",
     "original_publication_year": "1969", "media_type": "book", "rating_dist": ""},
    # 1255581 (Leaves of Grass) intentionally missing: work must be derived from its book
]

SERIES = [
    {"numbered": "true", "note": "", "description": "Tolkien's legendarium", "title": "Middle-earth Universe",
     "series_works_count": "30", "series_id": "262012", "primary_work_count": "5"},
    {"numbered": "true", "note": "", "description": "", "title": "The Lord of the Rings",
     "series_works_count": "3", "series_id": "66175", "primary_work_count": "3"},
    {"numbered": "true", "note": "", "description": "Herbert's desert saga", "title": "Dune Chronicles",
     "series_works_count": "6", "series_id": "45935", "primary_work_count": "6"},
]

GENRES = [
    {"book_id": "5907", "genres": {"fantasy, paranormal": 900, "children": 120, "fiction": 400}},
    {"book_id": "34", "genres": {"fantasy, paranormal": 1000, "fiction": 500}},
    {"book_id": "44767458", "genres": {"fiction": 600, "fantasy, paranormal": 100}},
    {"book_id": "44492285", "genres": {"fiction": 200}},
    {"book_id": "27494", "genres": {"poetry": 300}},
]

INTERACTIONS = [
    {"user_id": "u1", "book_id": "5907", "review_id": "r1", "is_read": True, "rating": 5,
     "review_text_incomplete": "", "date_added": "Fri Aug 25 13:55:02 -0700 2017",
     "date_updated": "Mon Oct 09 08:55:59 -0700 2017", "read_at": "Sat Oct 07 00:00:00 -0700 2017",
     "started_at": "Sat Aug 26 00:00:00 -0700 2017"},
    {"user_id": "u1", "book_id": "44767458", "review_id": "r2", "is_read": False, "rating": 0,
     "date_added": "Fri Aug 25 13:55:02 -0700 2017", "date_updated": "", "read_at": "", "started_at": ""},
    {"user_id": "u2", "book_id": "34", "review_id": "r3", "is_read": True, "rating": 4,
     "date_added": "Tue Jan 02 10:00:00 -0800 2018", "date_updated": "", "read_at": "", "started_at": ""},
    {"user_id": "u2", "book_id": "123456789", "review_id": "r4", "is_read": True, "rating": 3,
     "date_added": "", "date_updated": "", "read_at": "", "started_at": ""},          # unknown book
]

REVIEWS = [
    {"user_id": "u1", "book_id": "5907", "review_id": "r1", "rating": 5,
     "review_text": "A cosy adventure that grows into something much bigger.",
     "date_added": "Fri Aug 25 13:55:02 -0700 2017", "n_votes": 3, "n_comments": 0},
]


def write_jsonl_gz(path: Path, records: list, extra_lines: list[str] = ()) -> Path:
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r) + "\n")
        for line in extra_lines:
            fh.write(line + "\n")
    return path


def write_all(d: Path) -> dict[str, Path]:
    d.mkdir(parents=True, exist_ok=True)
    files = {
        "books": write_jsonl_gz(d / "goodreads_books.json.gz", BOOKS, ['{"book_id": "broken json']),
        "authors": write_jsonl_gz(d / "goodreads_book_authors.json.gz", AUTHORS),
        "works": write_jsonl_gz(d / "goodreads_book_works.json.gz", WORKS),
        "series": write_jsonl_gz(d / "goodreads_book_series.json.gz", SERIES),
        "genres": write_jsonl_gz(d / "goodreads_book_genres_initial.json.gz", GENRES),
        "interactions": write_jsonl_gz(d / "goodreads_interactions_dedup.json.gz", INTERACTIONS),
        "reviews": write_jsonl_gz(d / "goodreads_reviews_dedup.json.gz", REVIEWS),
    }
    with open(d / "user_id_map.csv", "w", newline="") as fh:
        csv.writer(fh).writerows([["user_id_csv", "user_id"], [0, "u3"], [1, "u4"]])
    with open(d / "book_id_map.csv", "w", newline="") as fh:
        csv.writer(fh).writerows([["book_id_csv", "book_id"], [0, "5907"], [1, "34"]])
    with open(d / "goodreads_interactions.csv", "w", newline="") as fh:
        csv.writer(fh).writerows([["user_id", "book_id", "is_read", "rating", "is_reviewed"],
                                  [0, 0, 1, 4, 0], [0, 1, 0, 0, 0], [1, 0, 1, 5, 1]])
    files.update(user_id_map=d / "user_id_map.csv", book_id_map=d / "book_id_map.csv",
                 interactions_csv=d / "goodreads_interactions.csv")
    return files


if __name__ == "__main__":
    for k, v in write_all(Path(sys.argv[1] if len(sys.argv) > 1 else "data/sample")).items():
        print(k, v)
