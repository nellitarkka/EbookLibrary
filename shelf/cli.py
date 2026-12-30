"""shelf — command line entry point.

  shelf init                               create/upgrade schema, sync dataset catalog
  shelf datasets list [--genre poetry]     show the dataset registry
  shelf datasets fetch gr_books_poetry     download a dataset (resumable, checksummed)
  shelf datasets subset young_adult        most popular works of a genre + what they reference
  shelf load books FILE [--limit N]        load a Goodreads file into staging
  shelf transform                          staging -> canonical catalog
  shelf enrich [--limit N]                 Open Library enrichment for works with ISBNs
  shelf quality [--out report.md]          run data-quality checks
  shelf lineage                            show load batches
  shelf upload USER FILE                   add an ebook to a user's library
  shelf embed                              build documents + embeddings
  shelf cards                              refresh cover/rating cards and similar-book links
  shelf worker                             process queued background jobs
  shelf web [--port 8000]                  data console in the browser (http://127.0.0.1:8000)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import db, library, quality
from .datasets import catalog, download
from .ingest import goodreads
from .reco import documents, embed


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to cp1252
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="shelf", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    ds = sub.add_parser("datasets")
    ds.add_argument("action", choices=["list", "fetch", "json", "subset"])
    ds.add_argument("dataset_id", nargs="?")
    ds.add_argument("--genre")
    ds.add_argument("--works", type=int, default=15000, help="subset: number of works to keep")
    ld = sub.add_parser("load")
    ld.add_argument("kind", choices=sorted(goodreads.SPECS))
    ld.add_argument("file", type=Path)
    ld.add_argument("--dataset-id")
    ld.add_argument("--limit", type=int)
    ld.add_argument("--only-known-books", action="store_true",
                    help="keep only interactions/reviews for books already in staging")
    sub.add_parser("transform")
    en = sub.add_parser("enrich")
    en.add_argument("--limit", type=int, default=50)
    q = sub.add_parser("quality")
    q.add_argument("--out", type=Path)
    sub.add_parser("lineage")
    up = sub.add_parser("upload")
    up.add_argument("handle")
    up.add_argument("file", type=Path)
    sub.add_parser("embed")
    sub.add_parser("cards")
    li = sub.add_parser("lists", help="refresh trending / BookTok / NYT bestseller lists")
    li.add_argument("--force", action="store_true", help="refresh every list, not only stale ones")
    li.add_argument("--only", nargs="*", help="ol_trending_daily ol_trending_weekly ol_trending_monthly booktok nyt")
    sub.add_parser("worker")
    web = sub.add_parser("web")
    web.add_argument("--host", default="127.0.0.1", help="keep local: the console has no login yet")
    web.add_argument("--port", type=int, default=8000)
    a = p.parse_args(argv)

    if a.cmd == "datasets" and a.action in ("list", "json"):
        if a.action == "json":
            print(catalog.as_json())
            return 0
        for d in catalog.DATASETS:
            if a.genre and d.genre_subset != a.genre:
                continue
            recs = f"{d.approx_records:>12,}" if d.approx_records else " " * 12
            print(f"{d.dataset_id:34} {d.entity:12} {recs}  {d.loader or '-':18} {d.role}")
        return 0
    if a.cmd == "web":
        import uvicorn
        uvicorn.run("shelf.web.app:app", host=a.host, port=a.port)
        return 0
    if a.cmd == "datasets" and a.action == "fetch":
        print(download.fetch(a.dataset_id))
        return 0
    if a.cmd == "datasets" and a.action == "subset":
        from .datasets import subset
        for kind, path in subset.make(a.dataset_id, max_works=a.works).items():
            print(kind, path)
        return 0

    with db.connect() as conn:
        if a.cmd == "init":
            print("applied:", db.migrate(conn) or "nothing new")
            print("datasets registered:", catalog.sync(conn))
        elif a.cmd == "load":
            dsid = a.dataset_id or _guess_dataset(a.file)
            print(json.dumps(goodreads.load_file(conn, a.kind, a.file, dataset_id=dsid, limit=a.limit,
                                                 only_known_books=a.only_known_books)))
        elif a.cmd == "transform":
            from .transform import goodreads as t
            print(json.dumps(t.run(conn)))
        elif a.cmd == "enrich":
            from .ingest.openlibrary import OpenLibraryClient, enrich_work
            client = OpenLibraryClient()
            ids = [r["work_id"] for r in conn.execute("""
                SELECT DISTINCT e.work_id FROM catalog.edition e JOIN catalog.external_id x
                  ON x.entity_type='edition' AND x.entity_id=e.edition_id AND x.id_type='isbn13'
                WHERE NOT EXISTS (SELECT 1 FROM catalog.external_id o WHERE o.entity_type='work'
                                  AND o.entity_id=e.work_id AND o.id_type='olid_work')
                ORDER BY 1 LIMIT %s""", (a.limit,))]
            for wid in ids:
                print(json.dumps(enrich_work(conn, client, wid)))
        elif a.cmd == "quality":
            md = quality.to_markdown(quality.run(conn))
            if a.out:
                a.out.write_text(md + "\n", encoding="utf-8")
            print(md)
        elif a.cmd == "lineage":
            for r in conn.execute("""SELECT batch_id, dataset_id, status, rows_read, rows_loaded, rows_rejected,
                                     params->>'kind' kind, finished_at - started_at took, file_path
                                     FROM meta.load_batch ORDER BY batch_id"""):
                print(" | ".join(str(v) for v in r.values()))
        elif a.cmd == "upload":
            uid = conn.execute("SELECT user_id FROM library.app_user WHERE handle=%s", (a.handle,)).fetchone()
            uid = uid["user_id"] if uid else library.create_user(conn, a.handle)
            res = library.upload(conn, uid, a.file)
            res.pop("metadata")
            print(json.dumps(res))
        elif a.cmd == "cards":
            from .reco import cards
            print(json.dumps(cards.refresh(conn)))
        elif a.cmd == "lists":
            import logging
            from .ingest import lists
            logging.basicConfig(level=logging.INFO, format="%(message)s")
            print(json.dumps(lists.refresh(conn, only=a.only, force=a.force)))
        elif a.cmd == "embed":
            print("documents:", documents.build(conn))
            e = embed.get_embedder()
            print(f"embedded ({e.model_id}):", embed.embed_stale(conn, e))
        elif a.cmd == "worker":
            from .worker import run_all
            print("jobs processed:", run_all(conn))
    return 0


def _guess_dataset(path: Path) -> str | None:
    name = path.name
    for d in catalog.DATASETS:
        if d.url.endswith("/" + name):
            return d.dataset_id
    return None


if __name__ == "__main__":
    sys.exit(main())
