"""Reader-facing app: the visual shelf, book pages, uploads, ratings,
recommendations and reading insights. Mounted on the console app (app.py),
which provides the login, the DB connection and the templates.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from .. import config, library
from ..ingest.ebook import UnsupportedFile
from ..reco import cards, documents, recommend
from ..reco.embed import embed_stale, get_embedder
from . import bookcase as bc
from .. import db
from ..ingest import lists as booklists

router = APIRouter()
OWNER_HANDLE = os.environ.get("SHELF_OWNER_HANDLE", "reader")
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
SPINE_COLORS = ["#7b2d26", "#2f4858", "#33658a", "#5b3758", "#3e5641", "#8a5a44", "#264653",
                "#6d597a", "#9c6644", "#355070", "#4a5759", "#7f4f24", "#3d405b", "#606c38"]


# ------------------------------------------------------------------ helpers
def owner_id(conn) -> int:
    row = conn.execute("SELECT user_id FROM library.app_user WHERE handle = %s", (OWNER_HANDLE,)).fetchone()
    if row:
        return row["user_id"]
    return library.create_user(conn, OWNER_HANDLE, "My shelf")


def cover_srcs(b: dict) -> list[str]:
    srcs = []
    if b.get("cover_copy"):
        srcs.append(f"/media/cover/{b['cover_copy']}")
    if url := b.get("cover_url"):
        large = re.sub(r"(\d+)m/(\d+\.jpg)$", r"\1l/\2", url)
        srcs += [large] if large == url else [large, url]
    if b.get("isbn13"):
        srcs.append(f"https://covers.openlibrary.org/b/isbn/{b['isbn13']}-L.jpg?default=false")
    return srcs


def spine_style(b: dict) -> str:
    pages = b.get("num_pages") or 320
    h = 168 + round(min(pages, 800) / 800 * 44)
    w = 26 + round(min(pages, 900) / 900 * 22)
    color = SPINE_COLORS[int(hashlib.md5(str(b["work_id"]).encode()).hexdigest(), 16) % len(SPINE_COLORS)]
    img = cover_srcs(b)
    bg = f"url('{img[0]}')" if img else "none"
    return f"--h:{h}px;--w:{w}px;--c:{color};--img:{bg}"


def book_json(b: dict) -> dict:
    """What the bookcase renderer needs about one book."""
    return {"t": b["title"], "a": (b["authors"] or "").split(",")[0], "p": b["num_pages"], "src": cover_srcs(b),
            "fc": fallback_color(b["work_id"]), "st": b["status"], "r": b["rating"],
            "yr": b["year"], "ar": float(b["avg_rating"]) if b["avg_rating"] else None}


def fallback_color(work_id: int) -> str:
    return SPINE_COLORS[int(hashlib.md5(str(work_id).encode()).hexdigest(), 16) % len(SPINE_COLORS)]


BOOK_SQL = """
SELECT w.work_id, w.title, w.first_published_year AS year, w.description,
       coalesce(
         (SELECT string_agg(a.name, ', ' ORDER BY wa.position) FROM catalog.work_author wa
            JOIN catalog.author a USING (author_id) WHERE wa.work_id = w.work_id AND wa.role = 'author'),
         (SELECT string_agg(a.name, ', ' ORDER BY wa.position) FROM catalog.work_author wa
            JOIN catalog.author a USING (author_id) WHERE wa.work_id = w.work_id)) AS authors,
       k.cover_url, k.isbn13, k.num_pages, k.avg_rating, k.ratings_count, k.rating_source,
       re.status, re.rating, re.finished_on, re.started_on, re.updated_at AS entry_at,
       (SELECT c.copy_id FROM library.copy c JOIN catalog.edition e USING (edition_id)
         WHERE e.work_id = w.work_id AND c.owner_id = %(u)s AND c.cover_key IS NOT NULL
         ORDER BY c.copy_id LIMIT 1) AS cover_copy,
       (SELECT max(c.uploaded_at) FROM library.copy c JOIN catalog.edition e USING (edition_id)
         WHERE e.work_id = w.work_id AND c.owner_id = %(u)s) AS uploaded_at,
       (SELECT s.title || coalesce(' #' || sw.position_label, '') FROM catalog.series_work sw
          JOIN catalog.series s USING (series_id) WHERE sw.work_id = w.work_id
          ORDER BY sw.position_sort NULLS LAST LIMIT 1) AS series
FROM catalog.work w
LEFT JOIN catalog.work_card k USING (work_id)
LEFT JOIN library.reading_entry re ON re.work_id = w.work_id AND re.user_id = %(u)s
WHERE w.work_id = ANY(%(ids)s)
"""


def books(conn, uid: int, ids: list[int]) -> list[dict]:
    """Book cards in the order of `ids`."""
    if not ids:
        return []
    by_id = {r["work_id"]: r for r in conn.execute(BOOK_SQL, {"u": uid, "ids": ids})}
    return [by_id[i] for i in ids if i in by_id]


def shelf_ids(conn, uid: int, tab: str) -> list[int]:
    rows = conn.execute("""
        WITH mine AS (
            SELECT work_id, status, updated_at AS at FROM library.reading_entry WHERE user_id = %(u)s
            UNION ALL
            SELECT e.work_id, NULL, c.uploaded_at FROM library.copy c JOIN catalog.edition e USING (edition_id)
            WHERE c.owner_id = %(u)s)
        SELECT work_id, max(at) AS at, max(status) AS status,
               bool_or(status IS NULL) AS owned
        FROM mine GROUP BY work_id ORDER BY max(at) DESC""", {"u": uid}).fetchall()
    if tab in ("reading", "want_to_read", "read"):
        rows = [r for r in rows if r["status"] == tab]
    elif tab == "ebooks":
        rows = [r for r in rows if r["owned"]]
    return [r["work_id"] for r in rows]


def shelf_counts(conn, uid: int) -> dict:
    r = conn.execute("""
        SELECT count(*) FILTER (WHERE status = 'reading') AS reading,
               count(*) FILTER (WHERE status = 'want_to_read') AS want_to_read,
               count(*) FILTER (WHERE status = 'read') AS read
        FROM library.reading_entry WHERE user_id = %s""", (uid,)).fetchone()
    owned = conn.execute("""SELECT count(DISTINCT e.work_id) AS n FROM library.copy c
                            JOIN catalog.edition e USING (edition_id) WHERE c.owner_id = %s""", (uid,)).fetchone()
    return dict(r, ebooks=owned["n"], all=len(shelf_ids(conn, uid, "all")))


def popular_ids(conn, uid: int, n: int = 24, offset: int = 0, tag: str | None = None,
                exclude_shelved: bool = False) -> list[int]:
    return [r["work_id"] for r in conn.execute("""
        SELECT k.work_id FROM catalog.work_card k
        WHERE (%(tag)s::text IS NULL OR EXISTS (
                 SELECT 1 FROM catalog.work_subject ws JOIN catalog.subject s USING (subject_id)
                 WHERE ws.work_id = k.work_id AND s.scheme = 'goodreads_shelf' AND s.label = ANY(%(labels)s)))
          AND (NOT %(ex)s OR k.work_id NOT IN (SELECT work_id FROM library.reading_entry WHERE user_id = %(u)s))
        ORDER BY k.popularity DESC, k.work_id LIMIT %(n)s OFFSET %(o)s""",
        {"tag": tag, "labels": [tag] + [k for k, v in recommend.TAG_ALIASES.items() if v == tag],
         "ex": exclude_shelved, "u": uid, "n": n, "o": offset})]


def search_ids(conn, q: str, n: int = 48) -> list[int]:
    return [r["work_id"] for r in conn.execute("""
        WITH t AS (SELECT catalog.norm_key(%(q)s) AS k),
        hits AS (
            SELECT w.work_id, similarity(w.title_key, t.k) AS s FROM catalog.work w, t
            WHERE w.title_key %% t.k OR w.title_key LIKE '%%' || t.k || '%%'
            UNION ALL
            SELECT wa.work_id, similarity(a.name_key, t.k) - 0.05 FROM catalog.author a
            JOIN catalog.work_author wa USING (author_id), t
            WHERE a.name_key %% t.k OR a.name_key LIKE '%%' || t.k || '%%')
        SELECT h.work_id FROM hits h LEFT JOIN catalog.work_card k USING (work_id)
        GROUP BY h.work_id, k.popularity
        ORDER BY max(h.s) + coalesce(k.popularity, 0) / 40 DESC LIMIT %(n)s""", {"q": q, "n": n})]


THEME_TAGS_SQL = """
SELECT s.label, count(*) AS n FROM catalog.work_subject ws JOIN catalog.subject s USING (subject_id)
WHERE s.scheme = 'goodreads_shelf' GROUP BY s.label ORDER BY count(*) DESC LIMIT 80
"""


def theme_tags(conn, n: int = 18) -> list[str]:
    out = []
    for r in conn.execute(THEME_TAGS_SQL):
        label = recommend.TAG_ALIASES.get(r["label"], r["label"])
        if label not in recommend.GENERIC_TAGS and label not in out:
            out.append(label)
    return out[:n]


# ------------------------------------------------------------------ pages

# ------------------------------------------------------------------ book lists (trending, BookTok, NYT)

def list_entries(conn, list_id: str, include_hidden: bool = False) -> list[dict]:
    return conn.execute("""
        SELECT work_id, rank, weeks_on_list, added_by, hidden FROM catalog.book_list_entry
        WHERE list_id = %s AND (%s OR NOT hidden)
        ORDER BY (added_by = 'user'), rank NULLS LAST, added_at, work_id""", (list_id, include_hidden)).fetchall()


def all_lists(conn) -> list[dict]:
    return conn.execute("""SELECT l.*, (SELECT count(*) FROM catalog.book_list_entry e
                                         WHERE e.list_id = l.list_id AND NOT e.hidden) AS n
                           FROM catalog.book_list l ORDER BY position, name""").fetchall()


def lists_for_work(conn, work_id: int) -> list[dict]:
    return conn.execute("""
        SELECT l.list_id, l.name, l.kind, e.rank, e.weeks_on_list, e.hidden, e.added_by
        FROM catalog.book_list_entry e JOIN catalog.book_list l USING (list_id)
        WHERE e.work_id = %s ORDER BY l.position""", (work_id,)).fetchall()


def chart_picks(conn, uid: int, k: int = 12) -> list[dict]:
    """Books on any trending / BookTok / bestseller list, ranked by closeness to the user's taste."""
    q, seeds = recommend.taste_vector(conn, uid)
    if q is None:
        return []
    rows = conn.execute(f"""
        WITH cands AS (SELECT DISTINCT work_id FROM catalog.book_list_entry WHERE NOT hidden),
        excluded AS ({recommend.EXCLUDE_SQL})
        SELECT e.work_id, 1 - (e.embedding <=> %(q)s::vector) AS sim
        FROM reco.work_embedding e JOIN cands USING (work_id)
        WHERE e.model_id = %(m)s AND e.work_id NOT IN (SELECT work_id FROM excluded)
        ORDER BY e.embedding <=> %(q)s::vector LIMIT %(k)s""",
                        {"q": recommend.vec(q), "m": recommend.DEFAULT_MODEL, "u": uid, "k": k}).fetchall()
    picks = [dict(r) for r in rows]
    recommend._add_reasons(conn, picks, [s["work_id"] for s in seeds if s["weight"] > 0], recommend.DEFAULT_MODEL, uid)
    return picks


# Request bodies live at module level: with `from __future__ import annotations` FastAPI cannot
# resolve a model defined inside register() and would treat it as a query parameter.
class Entry(BaseModel):
    work_id: int
    status: str | None = None          # want_to_read | reading | read | none (remove)
    rating: int | None = None          # 1..5, 0 clears
    finished_on: date | None = None


class CaseIn(BaseModel):
    name: str | None = None
    layout: dict | None = None
    copy_from: int | None = None


def register(app, get_conn, templates):
    """Attach the reader routes; uses the console's DB dependency and templates."""
    static = Path(__file__).parent / "static"
    asset_v = hashlib.md5(b"".join((static / f).read_bytes() for f in ("reader.css", "reader.js", "studio.css", "studio.js", "decor.js"))).hexdigest()[:10]
    templates.env.globals.update(cover_srcs=cover_srcs, spine_style=spine_style, asset_v=asset_v,
                                 fallback_color=fallback_color, tojson=json.dumps, today=date.today)
    C = Depends(get_conn)

    def page(request, name, conn, uid, **ctx):
        ctx.setdefault("nav", name.split("/")[-1].split(".")[0])
        return templates.TemplateResponse(request, name, dict(ctx, counts=shelf_counts(conn, uid)))

    @router.get("/", response_class=HTMLResponse)
    def shelf(request: Request, tab: str = "all", view: str = "case", case: int | None = None,
              edit: bool = False, conn=C):
        uid = owner_id(conn)
        if view == "covers":                       # the filterable "All books" grid
            ids = shelf_ids(conn, uid, tab)
            return page(request, "reader/shelf.html", conn, uid, tab=tab, view=view,
                        books=books(conn, uid, ids), starters=[])
        cases = bc.ensure_cases(conn, uid)
        current = next((c for c in cases if c["bookcase_id"] == case), cases[0])
        lib = bc.library_ids(conn, uid)
        lib_books = books(conn, uid, lib)
        picks = [] if lib else books(conn, uid, popular_ids(conn, uid, 12))
        studio = {
            "case": {"id": current["bookcase_id"], "name": current["name"], "layout": bc.clean(current["layout"])},
            "cases": [{"id": c["bookcase_id"], "name": c["name"]} for c in cases],
            "books": {str(b["work_id"]): book_json(b) for b in lib_books},
            "placed": {str(w): c["bookcase_id"] for c in cases for w in bc.book_ids(bc.clean(c["layout"]))},
            "options": {"woods": bc.WOODS, "backs": bc.BACKS, "tops": bc.TOPS, "lights": bc.LIGHTS,
                        "widths": bc.WIDTHS, "wallpapers": bc.WALLPAPERS, "floors": bc.FLOORS,
                        "decor": bc.DECOR, "sizes": bc.SIZES},
            "edit": edit,
        }
        return page(request, "reader/shelf.html", conn, uid, tab=tab, view="case", studio=studio,
                    books=lib_books, starters=picks)

    @router.post("/api/bookcases")
    def api_case_create(c: CaseIn, conn=C):
        uid = owner_id(conn)
        return {"id": bc.create(conn, uid, c.name or "New bookcase", c.copy_from)}

    @router.put("/api/bookcases/{case_id}")
    def api_case_save(case_id: int, c: CaseIn, conn=C):
        uid = owner_id(conn)
        if not bc.save(conn, uid, case_id, layout=c.layout, name=c.name):
            raise HTTPException(404, "Bookcase not found")
        if c.layout is not None:   # everything the user has placed counts as handled
            bc._mark_seen(conn, uid, bc.book_ids(bc.clean(c.layout)))
            conn.commit()
        return {"ok": True}

    @router.delete("/api/bookcases/{case_id}")
    def api_case_delete(case_id: int, conn=C):
        uid = owner_id(conn)
        if not bc.delete(conn, uid, case_id):
            raise HTTPException(409, "You need to keep at least one bookcase")
        return {"ok": True}

    @router.get("/discover", response_class=HTMLResponse)
    def discover(request: Request, q: str | None = None, tag: str | None = None, page_no: int = 1, conn=C):
        uid = owner_id(conn)
        page_no = max(1, page_no)
        if q and q.strip():
            ids = search_ids(conn, q.strip())
        else:
            ids = popular_ids(conn, uid, 36, (page_no - 1) * 36, tag)
        return page(request, "reader/discover.html", conn, uid, q=q or "", tag=tag, page_no=page_no,
                    books=books(conn, uid, ids), tags=theme_tags(conn))

    @router.get("/for-you", response_class=HTMLResponse)
    def for_you(request: Request, conn=C):
        uid = owner_id(conn)
        series = recommend.next_in_series(conn, uid)
        series_books = books(conn, uid, [s["work_id"] for s in series])
        in_series_row = {s["work_id"] for s in series}
        recs = [r for r in recommend.for_user(conn, uid, k=30) if r["work_id"] not in in_series_row][:24]
        rec_books = books(conn, uid, [r["work_id"] for r in recs])
        info = {r["work_id"]: r for r in recs}
        onboarding = [] if recs else books(conn, uid, popular_ids(conn, uid, 24, exclude_shelved=True))
        return page(request, "reader/foryou.html", conn, uid, recs=rec_books, info=info,
                    series=series_books, onboarding=onboarding)

    @router.get("/insights", response_class=HTMLResponse)
    def insights(request: Request, conn=C):
        uid = owner_id(conn)
        return page(request, "reader/insights.html", conn, uid, s=insight_data(conn, uid))

    @router.get("/book/{work_id}", response_class=HTMLResponse)
    def book(request: Request, work_id: int, conn=C):
        uid = owner_id(conn)
        found = books(conn, uid, [work_id])
        if not found:
            raise HTTPException(404, "Book not found")
        b = found[0]
        tags = recommend.top_tags(conn, [work_id]).get(work_id, [])[:10]
        similar = books(conn, uid, [r["work_id"] for r in recommend.similar_to(conn, work_id, 12, exclude_user=uid)])
        in_series = conn.execute("""
            WITH mine AS (SELECT catalog.norm_key(s.title) AS k, s.title FROM catalog.series_work sw
                          JOIN catalog.series s USING (series_id) WHERE sw.work_id = %s
                          ORDER BY sw.position_sort NULLS LAST LIMIT 1)
            SELECT DISTINCT ON (sw.position_sort) mine.title, sw.work_id, sw.position_label
            FROM mine JOIN catalog.series s ON catalog.norm_key(s.title) = mine.k
            JOIN catalog.series_work sw USING (series_id)
            WHERE sw.position_sort = floor(sw.position_sort)
            ORDER BY sw.position_sort, sw.work_id LIMIT 20""", (work_id,)).fetchall()
        series_books = books(conn, uid, [r["work_id"] for r in in_series])
        copies = conn.execute("""
            SELECT c.copy_id, c.original_filename, b.media_type, b.size_bytes, c.uploaded_at, c.match_method
            FROM library.copy c JOIN catalog.edition e USING (edition_id) JOIN library.file_blob b USING (sha256)
            WHERE e.work_id = %s AND c.owner_id = %s ORDER BY c.uploaded_at""", (work_id, uid)).fetchall()
        return page(request, "reader/book.html", conn, uid, b=b, tags=tags, similar=similar,
                    series_books=series_books, series_title=in_series[0]["title"] if in_series else None,
                    copies=copies, nav="book", on_lists=lists_for_work(conn, work_id))


    # -------------------------------------------------------------- trending
    @router.get("/trending", response_class=HTMLResponse)
    def trending(request: Request, period: str = "weekly", nyt: str | None = None, conn=C):
        uid = owner_id(conn)
        if booklists.stale(conn):
            booklists.refresh_in_background(db.connect)
        period = period if period in dict(booklists.TRENDING) else "weekly"
        lists = all_lists(conn)
        nyt_lists = [l for l in lists if l["kind"] == "bestseller" and l["n"]]
        nyt_sel = next((l for l in nyt_lists if l["list_id"] == nyt), nyt_lists[0] if nyt_lists else None)

        def entries_books(list_id, n=40):
            es = list_entries(conn, list_id)[:n]
            return books(conn, uid, [e["work_id"] for e in es]), {e["work_id"]: e for e in es}

        trend_books, trend_info = entries_books(f"ol_trending_{period}")
        tok_books, tok_info = entries_books("booktok", 200)
        hc_books, hc_info = entries_books("hardcover_trending")
        nyt_books, nyt_info = entries_books(nyt_sel["list_id"], 15) if nyt_sel else ([], {})
        picks = chart_picks(conn, uid)
        pick_books = books(conn, uid, [p["work_id"] for p in picks])
        meta = {l["list_id"]: l for l in lists}
        return page(request, "reader/trending.html", conn, uid, period=period, periods=booklists.TRENDING,
                    trend_books=trend_books, trend_info=trend_info, hc_books=hc_books, hc_info=hc_info, tok_books=tok_books, tok_info=tok_info,
                    nyt_lists=nyt_lists, nyt_sel=nyt_sel, nyt_books=nyt_books, nyt_info=nyt_info,
                    picks=pick_books, pick_info={p["work_id"]: p for p in picks}, meta=meta,
                    refreshing=booklists.refreshing(), nyt_enabled=bool(booklists.nyt_key()))

    @router.post("/api/lists/booktok/{work_id}")
    def api_booktok_add(work_id: int, conn=C):
        if not conn.execute("SELECT 1 FROM catalog.work WHERE work_id = %s", (work_id,)).fetchone():
            raise HTTPException(404, "Book not found")
        conn.execute("""INSERT INTO catalog.book_list (list_id, name, source_id, kind, position)
                        VALUES ('booktok', 'BookTok favourites', 'curated', 'booktok', 10) ON CONFLICT DO NOTHING""")
        conn.execute("""INSERT INTO catalog.book_list_entry (list_id, work_id, added_by) VALUES ('booktok', %s, 'user')
                        ON CONFLICT (list_id, work_id) DO UPDATE SET hidden = false""", (work_id,))
        conn.commit()
        return {"ok": True, "on_list": True}

    @router.delete("/api/lists/booktok/{work_id}")
    def api_booktok_remove(work_id: int, conn=C):
        # books the user added are deleted; books from the built-in list are hidden so a refresh won't bring them back
        conn.execute("DELETE FROM catalog.book_list_entry WHERE list_id = 'booktok' AND work_id = %s AND added_by = 'user'", (work_id,))
        conn.execute("UPDATE catalog.book_list_entry SET hidden = true WHERE list_id = 'booktok' AND work_id = %s", (work_id,))
        conn.commit()
        return {"ok": True, "on_list": False}

    # -------------------------------------------------------------- api
    @router.post("/api/entry")
    def api_entry(e: Entry, conn=C):
        uid = owner_id(conn)
        save_entry(conn, uid, e)
        row = conn.execute("SELECT status, rating, finished_on FROM library.reading_entry WHERE user_id=%s AND work_id=%s",
                           (uid, e.work_id)).fetchone()
        return JSONResponse(jsonable(row or {"status": None, "rating": None, "finished_on": None}))

    @router.post("/api/dismiss/{work_id}")
    def api_dismiss(work_id: int, conn=C):
        uid = owner_id(conn)
        conn.execute("""INSERT INTO reco.recommendation (user_id, work_id, score, model_id, evidence, feedback)
                        VALUES (%s, %s, 0, %s, '{}'::jsonb, 'dismissed')""",
                     (uid, work_id, get_embedder().model_id))
        conn.commit()
        return {"ok": True}

    @router.post("/api/upload")
    async def api_upload(file: UploadFile = File(...), conn=C):
        uid = owner_id(conn)
        name = Path(file.filename or "upload").name
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / (re.sub(r"[^\w.\- ]", "_", name) or "upload")
            size = 0
            with open(path, "wb") as out:
                while chunk := await file.read(1 << 20):
                    size += len(chunk)
                    if size > MAX_UPLOAD_BYTES:
                        return JSONResponse({"ok": False, "file": name, "error": "File is larger than 200 MB."}, 413)
                    out.write(chunk)
            try:
                res = library.upload(conn, uid, path, config.STORAGE_DIR, original_name=name)
            except UnsupportedFile:
                return JSONResponse({"ok": False, "file": name,
                                     "error": "Not an ebook Shelf can read (EPUB, MOBI, AZW3 or PDF)."}, 415)
        work_id = res.get("work_id") or conn.execute(
            "SELECT e.work_id FROM library.copy c JOIN catalog.edition e USING (edition_id) WHERE c.copy_id=%s",
            (res["copy_id"],)).fetchone()["work_id"]
        if not res.get("duplicate"):
            documents.build(conn, [work_id])
            cards.refresh(conn, [work_id])
            embed_stale(conn, get_embedder(), work_ids=[work_id])
        title = conn.execute("SELECT title FROM catalog.work WHERE work_id=%s", (work_id,)).fetchone()["title"]
        how = {"isbn": "matched by ISBN", "fuzzy": "matched by title and author",
               "created": "new to the catalogue", "manual": "matched"}.get(res.get("match_method"), "")
        return {"ok": True, "file": name, "work_id": work_id, "title": title, "duplicate": res.get("duplicate", False),
                "how": "already on your shelf" if res.get("duplicate") else how}

    @router.post("/api/copy/{copy_id}/delete")
    def api_copy_delete(copy_id: int, conn=C):
        uid = owner_id(conn)
        conn.execute("DELETE FROM library.loan WHERE copy_id = %s AND returned_at IS NOT NULL", (copy_id,))
        n = conn.execute("DELETE FROM library.copy WHERE copy_id = %s AND owner_id = %s", (copy_id, uid)).rowcount
        conn.commit()
        return {"ok": bool(n)}

    @router.get("/media/cover/{copy_id}")
    def media_cover(copy_id: int, conn=C):
        r = conn.execute("SELECT cover_key FROM library.copy WHERE copy_id=%s AND owner_id=%s",
                         (copy_id, owner_id(conn))).fetchone()
        path = _storage_path(r and r["cover_key"])
        return FileResponse(path, headers={"Cache-Control": "private, max-age=86400"})

    @router.get("/media/file/{copy_id}")
    def media_file(copy_id: int, conn=C):
        r = conn.execute("""SELECT c.original_filename, b.storage_key FROM library.copy c
                            JOIN library.file_blob b USING (sha256) WHERE c.copy_id=%s AND c.owner_id=%s""",
                         (copy_id, owner_id(conn))).fetchone()
        path = _storage_path(r and r["storage_key"])
        return FileResponse(path, filename=r["original_filename"])

    app.include_router(router)


def _storage_path(key: str | None) -> Path:
    if not key:
        raise HTTPException(404, "File not found")
    root = config.STORAGE_DIR.resolve()
    path = (root / key).resolve()
    if root not in path.parents or not path.is_file():
        raise HTTPException(404, "File not found")
    return path


def jsonable(row: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in dict(row).items()}


def save_entry(conn, uid: int, e) -> None:
    if e.status == "none":
        conn.execute("DELETE FROM library.reading_entry WHERE user_id=%s AND work_id=%s", (uid, e.work_id))
        conn.execute("""DELETE FROM library.bookcase_seen WHERE user_id=%(u)s AND work_id=%(w)s AND NOT EXISTS (
                            SELECT 1 FROM library.copy c JOIN catalog.edition e USING (edition_id)
                            WHERE c.owner_id=%(u)s AND e.work_id=%(w)s)""", {"u": uid, "w": e.work_id})
        conn.commit()
        return
    status = e.status
    if e.rating:                       # rating a book means you read it
        status = "read"
    if status is None:                 # only a date or a cleared rating
        cur = conn.execute("SELECT status FROM library.reading_entry WHERE user_id=%s AND work_id=%s",
                           (uid, e.work_id)).fetchone()
        status = cur["status"] if cur else ("read" if e.finished_on else None)
        if status is None:
            return
    if status not in ("want_to_read", "reading", "read"):
        raise HTTPException(422, "unknown status")
    conn.execute("""
        INSERT INTO library.reading_entry (user_id, work_id, status, rating, started_on, finished_on)
        VALUES (%(u)s, %(w)s, %(s)s,
                CASE WHEN %(s)s = 'read' THEN nullif(%(r)s, 0) END,
                CASE WHEN %(s)s IN ('reading', 'read') THEN least(current_date, coalesce(%(f)s, current_date)) END,
                CASE WHEN %(s)s = 'read' THEN coalesce(%(f)s, current_date) END)
        ON CONFLICT (user_id, work_id) DO UPDATE SET
            status = EXCLUDED.status,
            rating = CASE WHEN EXCLUDED.status <> 'read' THEN NULL
                          WHEN %(r)s::int IS NULL THEN library.reading_entry.rating
                          ELSE nullif(%(r)s, 0) END,
            finished_on = CASE WHEN EXCLUDED.status <> 'read' THEN NULL
                               ELSE coalesce(%(f)s, library.reading_entry.finished_on, current_date) END,
            started_on = CASE WHEN EXCLUDED.status = 'want_to_read' THEN NULL
                              ELSE least(coalesce(library.reading_entry.started_on, current_date),
                                         coalesce(%(f)s, library.reading_entry.finished_on, current_date)) END,
            updated_at = now()""",
                 {"u": uid, "w": e.work_id, "s": status, "r": e.rating, "f": e.finished_on})
    conn.commit()


# ------------------------------------------------------------------ insights
def insight_data(conn, uid: int) -> dict:
    q = lambda sql, **p: conn.execute(sql, dict(p, u=uid)).fetchall()
    totals = q("""
        SELECT count(*) FILTER (WHERE re.status = 'read') AS read,
               count(*) FILTER (WHERE re.status = 'reading') AS reading,
               count(*) FILTER (WHERE re.status = 'want_to_read') AS want,
               coalesce(sum(k.num_pages) FILTER (WHERE re.status = 'read'), 0) AS pages,
               round(avg(re.rating), 2) AS avg_rating,
               count(re.rating) AS rated,
               round(avg(re.rating - k.avg_rating) FILTER (WHERE re.rating IS NOT NULL AND k.avg_rating IS NOT NULL), 2)
                   AS vs_community,
               round(avg(re.finished_on - re.started_on) FILTER (
                   WHERE re.status = 'read' AND re.finished_on > re.started_on)) AS avg_days
        FROM library.reading_entry re LEFT JOIN catalog.work_card k USING (work_id)
        WHERE re.user_id = %(u)s""")[0]
    months = q("""
        SELECT to_char(m, 'Mon') AS label, to_char(m, 'Mon YYYY') AS full_label,
               count(re.work_id) AS n
        FROM generate_series(date_trunc('month', current_date) - interval '11 months',
                             date_trunc('month', current_date), interval '1 month') m
        LEFT JOIN library.reading_entry re ON re.user_id = %(u)s AND re.status = 'read'
             AND date_trunc('month', re.finished_on) = m
        GROUP BY m ORDER BY m""")
    ratings = q("""
        SELECT g.r AS stars, count(re.rating) AS n FROM generate_series(5, 1, -1) g(r)
        LEFT JOIN library.reading_entry re ON re.user_id = %(u)s AND re.rating = g.r
        GROUP BY g.r ORDER BY g.r DESC""")
    # themes: tags of books you read, weighted by how much you liked them
    liked = q("""SELECT work_id, coalesce(rating, 3) AS r FROM library.reading_entry
                 WHERE user_id = %(u)s AND status IN ('read', 'reading')""")
    weights = {r["work_id"]: {5: 2.0, 4: 1.5, 3: 1.0, 2: 0.4, 1: 0.1}[r["r"]] for r in liked}
    theme_score: dict[str, float] = {}
    for wid, tags in recommend.top_tags(conn, list(weights), per_work=8).items():
        for t in tags:
            theme_score[t] = theme_score.get(t, 0) + weights[wid]
    themes = sorted(theme_score.items(), key=lambda kv: -kv[1])[:8]
    authors = q("""
        SELECT a.name, count(*) AS n, round(avg(re.rating), 1) AS avg FROM library.reading_entry re
        JOIN catalog.work_author wa ON wa.work_id = re.work_id AND wa.role = 'author'
        JOIN catalog.author a USING (author_id)
        WHERE re.user_id = %(u)s AND re.status IN ('read', 'reading')
        GROUP BY a.name ORDER BY count(*) DESC, avg(re.rating) DESC NULLS LAST LIMIT 6""")
    opinions = q("""
        SELECT re.work_id, re.rating, k.avg_rating, re.rating - k.avg_rating AS diff
        FROM library.reading_entry re JOIN catalog.work_card k USING (work_id)
        WHERE re.user_id = %(u)s AND re.rating IS NOT NULL AND k.avg_rating IS NOT NULL
          AND abs(re.rating - k.avg_rating) >= 1.2
        ORDER BY abs(re.rating - k.avg_rating) DESC LIMIT 6""")
    gems = q("""
        SELECT re.work_id FROM library.reading_entry re JOIN catalog.work_card k USING (work_id)
        WHERE re.user_id = %(u)s AND re.rating >= 4
          AND k.popularity < (SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY popularity) FROM catalog.work_card)
        ORDER BY re.rating DESC, k.popularity LIMIT 6""")
    decades = q("""
        SELECT (w.first_published_year / 10 * 10)::text || 's' AS label, count(*) AS n
        FROM library.reading_entry re JOIN catalog.work w USING (work_id)
        WHERE re.user_id = %(u)s AND re.status = 'read' AND w.first_published_year IS NOT NULL
        GROUP BY 1 ORDER BY 1""")
    op_books = {b["work_id"]: b for b in books(conn, uid, [o["work_id"] for o in opinions])}
    return {"t": totals, "months": months, "ratings": ratings, "themes": themes, "authors": authors,
            "opinions": [dict(o, book=op_books.get(o["work_id"])) for o in opinions],
            "gems": books(conn, uid, [g["work_id"] for g in gems]), "decades": decades,
            "max_month": max([m["n"] for m in months] + [1]),
            "max_rating": max([r["n"] for r in ratings] + [1]),
            "max_theme": max([v for _, v in themes] + [1]),
            "max_decade": max([d["n"] for d in decades] + [1])}
