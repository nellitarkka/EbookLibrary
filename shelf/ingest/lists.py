"""Trending, BookTok and bestseller lists.

Sources
  - Open Library trending (daily / weekly / monthly), free, no key, CC0
  - BOOKTOK: a hand-picked list (shelf/ingest/booktok.py): there is no official BookTok data
  - New York Times bestseller lists, when SHELF_NYT_API_KEY is set (free developer key)
  - Hardcover (hardcover.app) trending, when SHELF_HARDCOVER_TOKEN is set (free account token)

Each listed book is matched to the catalogue (ISBN, Open Library id, then title + author).
Books the catalogue doesn't have yet, which is most books after 2017, are created
from Open Library, then given a card, a document and an embedding, so they
show up in search, recommendations and the reader app like any other book.
"""
from __future__ import annotations

import difflib
from collections import Counter
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

import requests

from .. import config
from ..merge import add_external_id, assert_fields
from .booktok import BOOKTOK
from .openlibrary import BASE, OpenLibraryClient, _olid, _text, _year

log = logging.getLogger("shelf.lists")

OL_FIELDS = ("key,title,author_name,author_key,first_publish_year,cover_i,number_of_pages_median,"
             "ratings_average,ratings_count,want_to_read_count,already_read_count,edition_count,isbn,subject")
TRENDING = [("daily", "Trending today"), ("weekly", "Trending this week"), ("monthly", "Trending this month")]
NYT_OVERVIEW = "https://api.nytimes.com/svc/books/v3/lists/overview.json"
HARDCOVER_API = "https://api.hardcover.app/v1/graphql"
# how old a list may get before it is refreshed
MAX_AGE = {"ol_trending_daily": timedelta(hours=6), "ol_trending_weekly": timedelta(hours=24),
           "ol_trending_monthly": timedelta(hours=24), "booktok": timedelta(days=7), "nyt": timedelta(hours=24),
           "hardcover_trending": timedelta(hours=24)}
BOX_SET = re.compile(r"\b(box(ed)? set|collection set|books? collection|\d+ books? set|series collection)\b", re.I)


def nyt_key() -> str | None:
    return os.environ.get("SHELF_NYT_API_KEY") or None


def hardcover_token() -> str | None:
    """Personal API token from hardcover.app (Settings -> Hardcover API). With or without "Bearer "."""
    t = (os.environ.get("SHELF_HARDCOVER_TOKEN") or "").strip()
    if not t:
        return None
    return t if t.lower().startswith("bearer ") else f"Bearer {t}"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _short_title(t: str) -> str:
    """'Fourth Wing: Discover the instant...' -> 'Fourth Wing'; drop '(Empyrean, #1)'."""
    t = re.sub(r"\s*\([^)]*#\s*\d[^)]*\)\s*$", "", t or "")
    return re.split(r"\s*[:;]\s+", t, maxsplit=1)[0].strip()


def _sim(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def _author_ok(want: str | None, names: list[str] | None) -> bool:
    if not want:
        return True
    w = _norm(want)
    last = w.split()[-1] if w else ""
    return any(_sim(want, n) > 0.75 or (last and last in _norm(n).split()) for n in names or [])


# ---------------------------------------------------------------------- matching

def find_in_catalog(conn, title: str, author: str | None = None, isbn13: str | None = None,
                    ol_key: str | None = None) -> int | None:
    if isbn13:
        r = conn.execute("""SELECT e.work_id FROM catalog.external_id x JOIN catalog.edition e ON e.edition_id = x.entity_id
                            WHERE x.entity_type='edition' AND x.id_type='isbn13' AND x.value=%s""", (isbn13,)).fetchone()
        if r:
            return r["work_id"]
    if ol_key:
        r = conn.execute("""SELECT entity_id FROM catalog.external_id
                            WHERE entity_type='work' AND id_type='olid_work' AND value=%s""", (_olid(ol_key),)).fetchone()
        if r:
            return r["entity_id"]
    short = _short_title(title)
    r = conn.execute("""
        SELECT w.work_id FROM catalog.work w
        JOIN catalog.work_author wa USING (work_id) JOIN catalog.author a USING (author_id)
        LEFT JOIN catalog.work_card k USING (work_id)
        WHERE (w.title_key = catalog.norm_key(%(t)s) OR w.title_key = catalog.norm_key(%(s)s))
          AND (%(a)s::text IS NULL OR similarity(a.name_key, catalog.norm_key(%(a)s)) > 0.45)
        ORDER BY k.popularity DESC NULLS LAST, w.work_id LIMIT 1""", {"t": title, "s": short, "a": author}).fetchone()
    return r["work_id"] if r else None


def ol_search(client: OpenLibraryClient, title: str, author: str | None) -> dict | None:
    """Best Open Library work for a title + author, skipping box sets and other books."""
    params = {"title": _short_title(title), "fields": OL_FIELDS, "limit": 8}
    if author:
        params["author"] = author
    docs = (client.get("/search.json?" + urlencode(params)) or {}).get("docs") or []
    best = _pick(docs, title, author)
    if best is None:   # title search is literal ("and" vs "&"): retry as a free-text search
        q = {"q": f"{_short_title(title).replace('&', ' ')} {author or ''}".strip(), "fields": OL_FIELDS, "limit": 8}
        best = _pick((client.get("/search.json?" + urlencode(q)) or {}).get("docs") or [], title, author)
    return best


def _pick(docs: list[dict], title: str, author: str | None) -> dict | None:
    best, best_score = None, 0.0
    for d in docs:
        if BOX_SET.search(d.get("title", "")) or "book_set" in (d.get("subject") or []):
            continue
        if not _author_ok(author, d.get("author_name")):
            continue
        s = _sim(_short_title(title), _short_title(d.get("title", "")))
        if s < 0.72:
            continue
        readers = (d.get("want_to_read_count") or 0) + (d.get("already_read_count") or 0)
        score = s + min(readers, 50_000) / 50_000 * 0.3 + min(d.get("edition_count") or 0, 50) / 50 * 0.1
        if score > best_score:
            best, best_score = d, score
    return best


def ol_doc_by_key(client: OpenLibraryClient, key: str) -> dict | None:
    docs = (client.get("/search.json?" + urlencode({"q": f'key:"{key}"', "fields": OL_FIELDS})) or {}).get("docs")
    return docs[0] if docs else None


def _author_id(conn, name: str, ol_author: str | None) -> int:
    if ol_author:
        r = conn.execute("""SELECT entity_id FROM catalog.external_id
                            WHERE entity_type='author' AND id_type='olid_author' AND value=%s""", (ol_author,)).fetchone()
        if r:
            return r["entity_id"]
    r = conn.execute("""SELECT a.author_id FROM catalog.author a
                        LEFT JOIN catalog.work_author wa USING (author_id)
                        WHERE a.name_key = catalog.norm_key(%s)
                        GROUP BY a.author_id ORDER BY count(wa.work_id) DESC, a.author_id LIMIT 1""", (name,)).fetchone()
    aid = r["author_id"] if r else conn.execute(
        "INSERT INTO catalog.author (name) VALUES (%s) RETURNING author_id", (name,)).fetchone()["author_id"]
    if ol_author:
        add_external_id(conn, "author", aid, "olid_author", ol_author, "openlibrary")
    return aid


def _subjects(labels) -> list[str]:
    out = []
    for s in labels or []:
        if not isinstance(s, str) or ":" in s or "=" in s or len(s) > 40 or not s.isascii():
            continue
        s = s.strip()
        if s.lower() not in {o.lower() for o in out}:
            out.append(s)
    return out[:12]


JUNK_TITLE = re.compile(r"original english.language work|^no,\s", re.I)


_EN_WORDS = {"the", "a", "an", "of", "and", "to", "in", "on", "for", "with", "how", "my", "your", "is", "you",
             "we", "it", "at", "from", "by", "be", "all", "what", "who", "us", "love", "life", "night", "art"}


def _looks_english(t: str) -> bool:
    words = _norm(t).split()
    return any(w in _EN_WORDS for w in words)


def english_title(client: OpenLibraryClient, key: str, current: str | None) -> str | None:
    """Open Library work titles are often the original-language title ("Die Verwandlung") or,
    occasionally, junk. Use the most common English edition title instead when they differ."""
    eds = (client.get(f"{key}/editions.json?limit=80") or {}).get("entries") or []
    english = Counter(e["title"].strip() for e in eds if e.get("title")
                      and any(l.get("key") == "/languages/eng" for l in e.get("languages") or []))
    english = Counter({t: n for t, n in english.items() if not JUNK_TITLE.search(t) and t.isascii()
                       and not BOX_SET.search(t) and ";" not in t and " / " not in t and len(t) <= 80})
    key_of = lambda t: re.sub(r"^(the|a|an) ", "", _norm(_short_title(t)))   # "The Little Prince" ~ "Little Prince"
    groups: dict[str, Counter] = {}
    for t, n in english.items():
        groups.setdefault(key_of(t), Counter())[t] += n
    ranked = sorted(groups.values(), key=lambda g: -sum(g.values()))
    if current and not JUNK_TITLE.search(current):
        if not ranked or sum(english.values()) < 2:
            return current
        same = sum(groups.get(key_of(current), Counter()).values())
        if same and (same * 3 >= sum(ranked[0].values()) or groups[key_of(current)] is ranked[0]):
            return current          # same title, only spelled differently ("&" / "and")
        # an English-looking title that English editions really use is kept: a different
        # English title is then usually another book merged into the same Open Library work
        if same and _looks_english(current):
            return current
    if ranked:
        top = ranked[0].most_common()
        with_article = [t for t, n in top if re.match(r"(?i)(the|a|an) ", t) and n * 2 >= top[0][1]]
        return _short_title(with_article[0] if with_article else top[0][0])
    return None if (current and JUNK_TITLE.search(current)) else current


def create_from_ol(conn, client: OpenLibraryClient, doc: dict, isbn13: str | None = None,
                   fallback: dict | None = None) -> int:
    """New catalogue work (+ authors, one edition, ids, subjects, stats) from an Open Library search doc."""
    w = client.work(doc["key"]) or {}
    fallback = fallback or {}
    if fallback.get("source_id") == "hardcover" and fallback.get("title"):
        title = fallback["title"]           # Hardcover titles are clean English titles
    else:
        title = english_title(client, doc["key"], doc.get("title")) or fallback.get("title") or doc.get("title")
    description = _text(w.get("description")) or fallback.get("description")
    year = doc.get("first_publish_year") or _year(w.get("first_publish_date"))
    work_id = conn.execute("""INSERT INTO catalog.work (title, first_published_year, description)
                              VALUES (%s, %s, %s) RETURNING work_id""", (title, year, description)).fetchone()["work_id"]
    assert_fields(conn, "work", work_id, {"title": title, "description": _text(w.get("description")),
                                          "first_published_year": year}, "openlibrary")
    add_external_id(conn, "work", work_id, "olid_work", _olid(doc["key"]), "openlibrary")
    names, keys = doc.get("author_name") or [], doc.get("author_key") or []
    for i, name in enumerate(names[:3]):
        aid = _author_id(conn, name, keys[i] if i < len(keys) else None)
        conn.execute("""INSERT INTO catalog.work_author (work_id, author_id, position) VALUES (%s, %s, %s)
                        ON CONFLICT DO NOTHING""", (work_id, aid, i + 1))
    cover = (f"https://covers.openlibrary.org/b/id/{doc['cover_i']}-L.jpg" if doc.get("cover_i")
             else fallback.get("cover_url"))
    edition_id = conn.execute("""INSERT INTO catalog.edition (work_id, title, pub_year, num_pages, cover_url)
                                 VALUES (%s, %s, %s, %s, %s) RETURNING edition_id""",
                              (work_id, title, year, doc.get("number_of_pages_median") or None, cover)).fetchone()["edition_id"]
    isbns = ([isbn13] if isbn13 else []) + [i for i in doc.get("isbn") or [] if len(i) == 13 and i[:3] in ("978", "979")]
    for isbn in isbns[:6]:
        if add_external_id(conn, "edition", edition_id, "isbn13", isbn, "openlibrary"):
            break
    for label in _subjects(w.get("subjects") or doc.get("subject")):
        sid = conn.execute("""INSERT INTO catalog.subject (scheme, label) VALUES ('openlibrary', %s)
                              ON CONFLICT (scheme, label) DO UPDATE SET label = EXCLUDED.label
                              RETURNING subject_id""", (label,)).fetchone()["subject_id"]
        conn.execute("""INSERT INTO catalog.work_subject (work_id, subject_id, weight, source_id)
                        VALUES (%s, %s, 1, 'openlibrary') ON CONFLICT DO NOTHING""", (work_id, sid))
    save_stats(conn, work_id, doc)
    return work_id


def save_stats(conn, work_id: int, doc: dict) -> None:
    readers = (doc.get("want_to_read_count") or 0) + (doc.get("already_read_count") or 0)
    avg = doc.get("ratings_average")
    conn.execute("""
        INSERT INTO catalog.work_stat (work_id, source_id, avg_rating, ratings_count, readers_count)
        VALUES (%s, 'openlibrary', %s, %s, %s)
        ON CONFLICT (work_id, source_id) DO UPDATE SET avg_rating = EXCLUDED.avg_rating,
            ratings_count = EXCLUDED.ratings_count, readers_count = EXCLUDED.readers_count, refreshed_at = now()""",
                 (work_id, round(avg, 2) if avg and (doc.get("ratings_count") or 0) >= 5 else None,
                  doc.get("ratings_count") if (doc.get("ratings_count") or 0) >= 5 else None, readers or None))


def create_minimal(conn, title: str, author: str | None, isbn13: str | None, description: str | None,
                   cover_url: str | None, source_id: str) -> int:
    """Last resort when Open Library doesn't know the book: what the list itself says."""
    work_id = conn.execute("INSERT INTO catalog.work (title, description) VALUES (%s, %s) RETURNING work_id",
                           (title, description)).fetchone()["work_id"]
    assert_fields(conn, "work", work_id, {"title": title, "description": description}, source_id)
    for i, name in enumerate([a.strip() for a in re.split(r"\s+and\s+|,", author or "") if a.strip()][:3]):
        conn.execute("INSERT INTO catalog.work_author (work_id, author_id, position) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                     (work_id, _author_id(conn, name, None), i + 1))
    edition_id = conn.execute("""INSERT INTO catalog.edition (work_id, title, cover_url) VALUES (%s, %s, %s)
                                 RETURNING edition_id""", (work_id, title, cover_url)).fetchone()["edition_id"]
    if isbn13:
        add_external_id(conn, "edition", edition_id, "isbn13", isbn13, source_id)
    return work_id


def resolve(conn, client: OpenLibraryClient, title: str, author: str | None, *, isbn13: str | None = None,
            ol_doc: dict | None = None, fallback: dict | None = None, created: list[int] | None = None) -> int | None:
    """Catalogue work for a listed book, creating it if needed. New ids are appended to `created`."""
    wid = find_in_catalog(conn, title, author, isbn13, ol_doc.get("key") if ol_doc else None)
    if wid:
        return wid
    doc = ol_doc or ol_search(client, title, author)
    if doc:
        wid = find_in_catalog(conn, doc.get("title", title), (doc.get("author_name") or [author])[0], None, doc["key"])
        if not wid:
            wid = create_from_ol(conn, client, doc, isbn13, fallback)
            if created is not None:
                created.append(wid)
        return wid
    if fallback is not None:
        wid = create_minimal(conn, fallback.get("title") or title, author, isbn13, fallback.get("description"),
                             fallback.get("cover_url"), fallback.get("source_id", "curated"))
        if created is not None:
            created.append(wid)
        return wid
    return None


# ---------------------------------------------------------------------- lists

def save_list(conn, list_id: str, name: str, source_id: str, kind: str, position: int,
              entries: list[tuple[int, int | None, int | None]], published_on: date | None = None) -> int:
    """Replace a list's source entries; the user's hidden/added entries are kept."""
    conn.execute("""
        INSERT INTO catalog.book_list (list_id, name, source_id, kind, position, published_on, refreshed_at)
        VALUES (%s, %s, %s, %s, %s, %s, now())
        ON CONFLICT (list_id) DO UPDATE SET name = EXCLUDED.name, position = EXCLUDED.position,
            published_on = EXCLUDED.published_on, refreshed_at = now()""",
                 (list_id, name, source_id, kind, position, published_on))
    seen, rows = set(), []
    for wid, rank, weeks in entries:
        if wid and wid not in seen:
            seen.add(wid)
            rows.append((list_id, wid, rank, weeks))
    conn.execute("""DELETE FROM catalog.book_list_entry
                    WHERE list_id = %s AND added_by = 'source' AND NOT hidden AND NOT (work_id = ANY(%s))""",
                 (list_id, list(seen)))
    with conn.cursor() as cur:
        cur.executemany("""
            INSERT INTO catalog.book_list_entry (list_id, work_id, rank, weeks_on_list) VALUES (%s, %s, %s, %s)
            ON CONFLICT (list_id, work_id) DO UPDATE SET rank = EXCLUDED.rank, weeks_on_list = EXCLUDED.weeks_on_list""",
                        rows)
    conn.commit()
    return len(rows)


def refresh_trending(conn, client: OpenLibraryClient, period: str, name: str, position: int,
                     created: list[int], limit: int = 40) -> int:
    data = client._fetch(f"{BASE}/trending/{period}.json?limit={limit}") or {}
    entries = []
    for rank, w in enumerate(data.get("works") or [], 1):
        title, author = w.get("title"), (w.get("author_name") or [None])[0]
        if not title or BOX_SET.search(title):
            continue
        wid = find_in_catalog(conn, title, author, None, w.get("key"))
        if not wid:
            doc = ol_doc_by_key(client, w["key"]) if w.get("key") else None
            wid = resolve(conn, client, title, author, ol_doc=doc, created=created)
        conn.commit()
        entries.append((wid, rank, None))
    return save_list(conn, f"ol_trending_{period}", name, "openlibrary", "trending", position, entries)


def refresh_booktok(conn, client: OpenLibraryClient, created: list[int]) -> int:
    entries = []
    for rank, (title, author) in enumerate(BOOKTOK, 1):
        try:
            wid = resolve(conn, client, title, author, created=created)
            conn.commit()
        except Exception:                      # one bad record never stops the list
            conn.rollback()
            log.exception("booktok: %s", title)
            continue
        if wid:
            entries.append((wid, rank, None))
        else:
            log.warning("booktok: not found on Open Library: %s / %s", title, author)
    return save_list(conn, "booktok", "BookTok favourites", "curated", "booktok", 10, entries)


def refresh_nyt(conn, client: OpenLibraryClient, created: list[int], key: str | None = None) -> int:
    key = key or nyt_key()
    if not key:
        return 0
    r = requests.get(NYT_OVERVIEW, params={"api-key": key}, timeout=30,
                     headers={"User-Agent": config.HTTP_USER_AGENT})
    r.raise_for_status()
    res = r.json()["results"]
    published = date.fromisoformat(res["published_date"]) if res.get("published_date") else None
    total = 0
    for pos, lst in enumerate(res.get("lists") or []):
        entries = []
        for b in lst.get("books") or []:
            title = (b.get("title") or "").title().replace("'S ", "'s ")
            author = b.get("author") or None
            isbn = b.get("primary_isbn13") or None
            try:
                wid = resolve(conn, client, title, author, isbn13=isbn, created=created,
                              fallback={"title": title, "description": b.get("description") or None,
                                        "cover_url": b.get("book_image") or None, "source_id": "nyt"})
                conn.commit()
            except Exception:
                conn.rollback()
                log.exception("nyt: %s", title)
                continue
            entries.append((wid, b.get("rank"), b.get("weeks_on_list") or None))
        total += save_list(conn, f"nyt_{lst['list_name_encoded']}", lst.get("display_name") or lst["list_name"],
                           "nyt", "bestseller", 100 + pos, entries, published)
    return total


def hardcover(query: str, variables: dict | None = None, token: str | None = None) -> dict:
    """One GraphQL call to Hardcover (server side only: the token is personal)."""
    r = requests.post(HARDCOVER_API, json={"query": query, "variables": variables or {}}, timeout=30,
                      headers={"authorization": token or hardcover_token() or "",
                               "content-type": "application/json", "User-Agent": config.HTTP_USER_AGENT})
    r.raise_for_status()
    body = r.json()
    if body.get("errors"):
        raise RuntimeError("Hardcover: " + "; ".join(e.get("message", "?") for e in body["errors"]))
    return body["data"]


HC_TRENDING = """query Trending($from: date!, $to: date!, $limit: Int!) {
  books_trending(from: $from, to: $to, limit: $limit, offset: 0) { ids }
}"""
HC_BOOKS = """query Books($ids: [Int!]) {
  books(where: {id: {_in: $ids}}) {
    id title release_year description
    image { url }
    contributions { contribution author { name } }
    default_physical_edition { isbn_13 }
  }
}"""


def refresh_hardcover(conn, client: OpenLibraryClient, created: list[int], days: int = 30, limit: int = 40,
                      per_author: int = 2) -> int:
    """Books Hardcover readers have been adding most over the last `days` days. Hardcover gives the
    ranking and ids; book details come from Open Library where it knows the book."""
    if not hardcover_token():
        return 0
    today = date.today()
    ids = hardcover(HC_TRENDING, {"from": (today - timedelta(days=days)).isoformat(), "to": today.isoformat(),
                                  "limit": limit * 3})["books_trending"]["ids"] or []
    by_id = {b["id"]: b for b in hardcover(HC_BOOKS, {"ids": ids})["books"]} if ids else {}
    entries, per = [], Counter()
    for hid in ids:
        if len(entries) >= limit:
            break
        b = by_id.get(hid)
        if not b or not b.get("title") or BOX_SET.search(b["title"]):
            continue
        authors = [c["author"]["name"] for c in b.get("contributions") or []
                   if c.get("author") and (c.get("contribution") or "Author") == "Author"]   # not illustrators/translators
        author = authors[0] if authors else None
        if per[_norm(author or "")] >= per_author:     # one hot series shouldn't fill the whole list
            continue
        per[_norm(author or "")] += 1
        rank = len(entries) + 1
        isbn = (b.get("default_physical_edition") or {}).get("isbn_13")
        try:
            wid = resolve(conn, client, b["title"], author, isbn13=isbn, created=created,
                          fallback={"title": b["title"], "description": b.get("description"),
                                    "cover_url": (b.get("image") or {}).get("url"), "source_id": "hardcover"})
            if wid:
                add_external_id(conn, "work", wid, "hardcover", str(hid), "hardcover")
            conn.commit()
        except Exception:
            conn.rollback()
            log.exception("hardcover: %s", b.get("title"))
            continue
        entries.append((wid, rank, None))
    return save_list(conn, "hardcover_trending", "Popular on Hardcover", "hardcover", "trending", 5, entries)


def finish(conn, created: list[int]) -> None:
    """Cards, documents and embeddings for newly created works."""
    if not created:
        return
    from ..reco import cards, documents
    from ..reco.embed import embed_stale, get_embedder
    documents.build(conn, created)
    cards.refresh(conn, created)
    embed_stale(conn, get_embedder(), work_ids=created)


def stale(conn) -> list[str]:
    """Which refresh jobs are due: 'ol_trending_daily', ..., 'booktok', 'nyt'."""
    rows = {r["list_id"]: r["refreshed_at"] for r in conn.execute(
        "SELECT list_id, refreshed_at FROM catalog.book_list")}
    now = datetime.now(timezone.utc)
    due = []
    for job, age in MAX_AGE.items():
        if job == "hardcover_trending" and not hardcover_token():
            continue
        if job == "nyt":
            if not nyt_key():
                continue
            times = [t for lid, t in rows.items() if lid.startswith("nyt_")]
            last = min(times) if times else None
        else:
            last = rows.get(job)
        if last is None or now - last > age:
            due.append(job)
    return due


def refresh(conn, only: list[str] | None = None, force: bool = False) -> dict:
    client = OpenLibraryClient(min_interval=0.6)
    jobs = only or (list(MAX_AGE) if force else stale(conn))
    created: list[int] = []
    result = {}
    for job in jobs:
        t0 = time.monotonic()
        try:
            if job.startswith("ol_trending_"):
                period = job.rsplit("_", 1)[1]
                name = dict(TRENDING)[period]
                result[job] = refresh_trending(conn, client, period, name, [p for p, _ in TRENDING].index(period), created)
            elif job == "booktok":
                result[job] = refresh_booktok(conn, client, created)
            elif job == "nyt":
                result[job] = refresh_nyt(conn, client, created)
            elif job == "hardcover_trending":
                result[job] = refresh_hardcover(conn, client, created)
        except Exception as e:                 # network trouble: keep the old list, try again later
            conn.rollback()
            log.exception("list refresh %s failed", job)
            result[job] = f"error: {e}"
        log.info("list %s refreshed in %.1fs", job, time.monotonic() - t0)
    finish(conn, created)
    result["new_books"] = len(created)
    return result


# ---------------------------------------------------------------------- background refresh (web app)

_lock = threading.Lock()
_running = threading.Event()


def refreshing() -> bool:
    return _running.is_set()


def refresh_in_background(connect) -> bool:
    """Start a refresh thread unless one is running. `connect` opens a new DB connection."""
    if not _lock.acquire(blocking=False):
        return False

    def run():
        _running.set()
        try:
            conn = connect()
            try:
                refresh(conn)
            finally:
                conn.close()
        except Exception:
            log.exception("background list refresh failed")
        finally:
            _running.clear()
            _lock.release()

    threading.Thread(target=run, name="list-refresh", daemon=True).start()
    return True
