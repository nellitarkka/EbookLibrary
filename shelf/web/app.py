"""Shelf web console: a server-rendered view over the data layer.

Run with `shelf web` (binds to 127.0.0.1). Set SHELF_ADMIN_PASSWORD to require a
login (see auth.py); always set it before exposing this on a network.
"""
from __future__ import annotations

import asyncio
import json
import os
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Iterator
from urllib.parse import quote, urlencode

import psycopg
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import db, library, merge, quality
from ..datasets import catalog
from . import auth
from . import queries as Q

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))
templates.env.globals["auth_enabled"] = auth.enabled


# ------------------------------------------------------------------ template filters
def _num(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, Decimal):
        v = int(v) if v == v.to_integral_value() else float(v)
    return f"{v:,}" if isinstance(v, int) else f"{v:,.2f}"


def _bytes(v) -> str:
    if not v:
        return "–"
    v = float(v)
    for unit in ("B", "KB", "MB", "GB"):
        if v < 1024 or unit == "GB":
            return f"{v:.0f} {unit}" if unit == "B" else f"{v:.1f} {unit}"
        v /= 1024


def _when(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    return str(v)


def _took(v) -> str:
    if not isinstance(v, timedelta):
        return "–"
    s = v.total_seconds()
    return f"{s:.1f} s" if s < 120 else f"{s / 60:.1f} min"


def _jsonval(v) -> str:
    return json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v


def _page_url(request: Request, page: int) -> str:
    params = dict(request.query_params)
    params["page"] = str(page)
    return str(request.url.path) + "?" + urlencode(params)


templates.env.filters.update(num=_num, bytes=_bytes, when=_when, took=_took, jsonval=_jsonval)
templates.env.globals.update(sparkline=Q.sparkline, issues=Q.ISSUES, page_url=_page_url)


# ------------------------------------------------------------------ app
def get_conn() -> Iterator[psycopg.Connection]:
    with db.connect() as conn:
        yield conn


Conn = Depends(get_conn)

if os.environ.get("RAILWAY_ENVIRONMENT") and not auth.enabled():
    raise RuntimeError("Refusing to start on Railway without SHELF_ADMIN_PASSWORD set")

app = FastAPI(title="Shelf console", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")


@app.middleware("http")
async def require_login(request: Request, call_next):
    if auth.enabled() and not auth.is_open(request.url.path) \
            and not auth.valid_token(request.cookies.get(auth.COOKIE)):
        if request.method == "GET":
            target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
            return RedirectResponse(f"/login?next={quote(target)}", status_code=303)
        return JSONResponse({"detail": "login required"}, status_code=401)
    return await call_next(request)


def _safe_next(target: str | None) -> str:
    # only same-site paths, never "//host" or absolute URLs
    return target if target and target.startswith("/") and not target.startswith("//") else "/"


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.get("/login", response_class=HTMLResponse)
def login_form(request: Request, next: str = "/"):
    if not auth.enabled() or auth.valid_token(request.cookies.get(auth.COOKIE)):
        return RedirectResponse(_safe_next(next), status_code=303)
    return render(request, "login.html", next=_safe_next(next), error=None)


@app.post("/login")
async def login(request: Request, password: str = Form(""), next: str = Form("/")):
    if not auth.check_password(password):
        await asyncio.sleep(1)  # slow down guessing
        return templates.TemplateResponse(request, "login.html", {
            "next": _safe_next(next), "error": "Wrong password."}, status_code=401)
    resp = RedirectResponse(_safe_next(next), status_code=303)
    resp.set_cookie(auth.COOKIE, auth.make_token(), max_age=auth.MAX_AGE, httponly=True,
                    samesite="lax", secure=request.url.scheme == "https"
                    or request.headers.get("x-forwarded-proto") == "https")
    return resp


@app.post("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(auth.COOKIE)
    return resp


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    return templates.TemplateResponse(request, name, ctx)


@app.exception_handler(psycopg.OperationalError)
async def db_unavailable(request: Request, exc: psycopg.OperationalError):
    return templates.TemplateResponse(request, "error.html", {
        "title": "Database unavailable",
        "message": "Shelf could not reach PostgreSQL. Check SHELF_DATABASE_URL (or start a local one "
                   "with `docker compose up -d`), then run `shelf init`.", "detail": str(exc)}, status_code=503)


def _404(what: str):
    raise HTTPException(status_code=404, detail=f"{what} not found")


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    return templates.TemplateResponse(request, "error.html", {
        "title": f"{exc.status_code}", "message": exc.detail, "detail": None}, status_code=exc.status_code)


# ------------------------------------------------------------------ overview
@app.get("/console", response_class=HTMLResponse)
def overview(request: Request, conn=Conn):
    datasets = Q.dataset_overview(conn)
    stages = {s: sum(d["stage"] == s for d in datasets) for s in ("registered", "downloaded", "loaded")}
    return render(request, "overview.html", layers=Q.layer_counts(conn), quality=Q.latest_quality(conn),
                  batches=Q.batches(conn)[:8], jobs=Q.job_summary(conn), stages=stages,
                  drift=sum(bool(d["drift"]) for d in datasets),
                  batch_total=conn.execute("SELECT count(*) AS n FROM meta.load_batch").fetchone()["n"])


# ------------------------------------------------------------------ datasets
@app.get("/datasets", response_class=HTMLResponse)
def datasets(request: Request, entity: str | None = None, genre: str | None = None,
             stage: str | None = None, conn=Conn):
    rows = Q.dataset_overview(conn)
    allrows = rows
    if entity:
        rows = [d for d in rows if d["entity"] == entity]
    if genre:
        rows = [d for d in rows if (d["genre_subset"] or "complete") == genre]
    if stage:
        rows = [d for d in rows if d["stage"] == stage]
    return render(request, "datasets.html", rows=rows, entity=entity, genre=genre, stage=stage,
                  entities=sorted({d["entity"] for d in allrows}),
                  genres=["complete"] + sorted(catalog.GENRES),
                  drift=sum(bool(d["drift"]) for d in allrows))


@app.post("/datasets/sync")
def datasets_sync(conn=Conn):
    catalog.sync(conn)
    return RedirectResponse("/datasets", status_code=303)


@app.get("/datasets/{dataset_id}", response_class=HTMLResponse)
def dataset(request: Request, dataset_id: str, conn=Conn):
    d = Q.dataset_detail(conn, dataset_id) or _404(f"dataset {dataset_id}")
    return render(request, "dataset.html", d=d)


# ------------------------------------------------------------------ lineage
@app.get("/batches", response_class=HTMLResponse)
def batches(request: Request, status: str | None = None, page: int = 1, conn=Conn):
    return render(request, "batches.html", rows=Q.batches(conn, status, page), status=status, page=page,
                  page_size=Q.PAGE_SIZE)


@app.get("/batches/{batch_id}", response_class=HTMLResponse)
def batch(request: Request, batch_id: int, page: int = 1, conn=Conn):
    b = Q.batch_detail(conn, batch_id, page) or _404(f"batch {batch_id}")
    return render(request, "batch.html", b=b, page=page, page_size=Q.PAGE_SIZE)


@app.get("/sources", response_class=HTMLResponse)
def sources(request: Request, conn=Conn):
    return render(request, "sources.html", rows=Q.sources(conn))


# ------------------------------------------------------------------ catalogue + provenance
@app.get("/works", response_class=HTMLResponse)
def works(request: Request, q: str | None = None, issue: str | None = None, page: int = 1, conn=Conn):
    q = (q or "").strip() or None
    return render(request, "works.html", rows=Q.search_works(conn, q, issue, page), q=q, issue=issue,
                  page=page, page_size=Q.PAGE_SIZE)


@app.get("/works/{work_id}", response_class=HTMLResponse)
def work(request: Request, work_id: int, error: str | None = None, conn=Conn):
    w = Q.work_detail(conn, work_id) or _404(f"work {work_id}")
    return render(request, "work.html", w=w, error=error)


@app.post("/works/{work_id}/correct")
def work_correct(work_id: int, field: str = Form(...), value: str = Form(""), action: str = Form("set"),
                 conn=Conn):
    try:
        if action == "withdraw":
            merge.withdraw_user_correction(conn, "work", work_id, field)
        else:
            merge.user_correction(conn, "work", work_id, field, value)
    except (ValueError, psycopg.errors.DataError, psycopg.errors.IntegrityError) as e:
        conn.rollback()
        return RedirectResponse(f"/works/{work_id}?error={quote(str(e)[:200])}#provenance", status_code=303)
    return RedirectResponse(f"/works/{work_id}#provenance", status_code=303)


@app.get("/conflicts", response_class=HTMLResponse)
def conflicts(request: Request, field: str | None = None, page: int = 1, conn=Conn):
    return render(request, "conflicts.html", rows=Q.conflicts(conn, field, page), fields=Q.conflict_fields(conn),
                  field=field, page=page, page_size=Q.PAGE_SIZE)


# ------------------------------------------------------------------ quality
@app.get("/quality", response_class=HTMLResponse)
def quality_page(request: Request, conn=Conn):
    return render(request, "quality.html", checks=Q.quality_history(conn), latest=Q.latest_quality(conn))


@app.post("/quality/run")
def quality_run(conn=Conn):
    quality.run(conn)
    return RedirectResponse("/quality", status_code=303)


@app.get("/jobs", response_class=HTMLResponse)
def jobs(request: Request, status: str | None = None, conn=Conn):
    return render(request, "jobs.html", rows=Q.jobs(conn, status), summary=Q.job_summary(conn), status=status)


# ------------------------------------------------------------------ library (personal data)
@app.get("/users", response_class=HTMLResponse)
def users(request: Request, conn=Conn):
    return render(request, "users.html", rows=Q.users(conn))


@app.get("/users/{handle}", response_class=HTMLResponse)
def user(request: Request, handle: str, conn=Conn):
    u = Q.user_detail(conn, handle) or _404(f"user {handle}")
    return render(request, "user.html", u=u)


def _jsonable(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, (Decimal, timedelta)):
        return str(v)
    raise TypeError(type(v).__name__)


@app.get("/users/{handle}/export.json")
def user_export(handle: str, conn=Conn):
    u = Q.user_detail(conn, handle) or _404(f"user {handle}")
    data = library.export_user_data(conn, u["user_id"])
    body = json.dumps(data, default=_jsonable, ensure_ascii=False, indent=2)
    return JSONResponse(content=json.loads(body), headers={
        "Content-Disposition": f'attachment; filename="shelf-export-{handle}.json"'})


# ------------------------------------------------------------------ reader app
from . import reader  # noqa: E402

reader.register(app, get_conn, templates)
