"""Cut a Goodreads genre collection down to its most popular works, plus exactly
the authors, works, series and genre rows those books reference.

The complete side files (1.5 M works, 2.4 M genre rows, 830 k authors) are far
larger than a small hosted database; a consistent subset keeps every foreign
reference resolvable while staying a few hundred MB.

    shelf datasets subset young_adult --works 15000
"""
from __future__ import annotations

import gzip
import json
from collections import defaultdict
from pathlib import Path

from .. import config
from .download import target_path

MAX_SHELVES = 20


def _rows(path: Path):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield line, json.loads(line)


def _filter(src: Path, dest: Path, key: str, keep: set[str]) -> int:
    n = 0
    with gzip.open(dest, "wt", encoding="utf-8") as out:
        for line, d in _rows(src):
            if str(d.get(key, "")) in keep:
                out.write(line)
                n += 1
    return n


def _int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def make(genre: str, max_works: int = 15000, editions_per_work: int = 4,
         out_dir: Path | None = None) -> dict[str, Path]:
    books_src = target_path(f"gr_books_{genre}")
    out_dir = out_dir or config.DATA_DIR / "subset" / genre
    out_dir.mkdir(parents=True, exist_ok=True)

    # pass 1: popularity per work (sum of ratings over its editions in the collection)
    work_pop: dict[str, int] = defaultdict(int)
    editions: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
    for _, d in _rows(books_src):
        w = str(d.get("work_id") or "")
        if not w:
            continue
        rc = _int(d.get("ratings_count"))
        work_pop[w] += rc
        # prefer English editions that have a cover, then the most rated
        lang = (d.get("language_code") or "").lower()
        has_cover = "nophoto" not in (d.get("image_url") or "nophoto")
        editions[w].append(((lang.startswith("en") or lang == "") + has_cover, rc, str(d["book_id"])))

    top_works = set(sorted(work_pop, key=work_pop.get, reverse=True)[:max_works])
    keep_books = {b for w in top_works for _, _, b in sorted(editions[w], reverse=True)[:editions_per_work]}

    # pass 2: write books, collect what they reference
    authors, series = set(), set()
    files = {"books": out_dir / f"goodreads_books_{genre}.json.gz"}
    with gzip.open(files["books"], "wt", encoding="utf-8") as out:
        for line, d in _rows(books_src):
            if str(d.get("book_id")) in keep_books:
                # the transform reads only the top 15 shelves; the long tail is most of the file
                d["popular_shelves"] = (d.get("popular_shelves") or [])[:MAX_SHELVES]
                out.write(json.dumps(d, ensure_ascii=False) + "\n")
                authors.update(str(a.get("author_id")) for a in d.get("authors") or [])
                series.update(str(s) for s in d.get("series") or [])

    counts = {"works_selected": len(top_works), "books": len(keep_books)}
    for kind, ds, key, keep in [("works", "gr_works", "work_id", top_works),
                                ("authors", "gr_authors", "author_id", authors),
                                ("series", "gr_series", "series_id", series),
                                ("genres", "gr_genres", "book_id", keep_books)]:
        src = target_path(ds)
        files[kind] = out_dir / src.name
        counts[kind] = _filter(src, files[kind], key, keep)
    print(json.dumps(counts))
    return files
