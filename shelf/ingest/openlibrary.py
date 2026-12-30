"""Open Library enrichment (https://openlibrary.org/developers/api).

Open Library data is CC0, which makes it the preferred metadata source.
Responses are cached on disk (re-runs cost no requests) and the client
throttles itself. Results become assertions with source 'openlibrary' and
identifier crosswalk rows (olid_edition / olid_work / olid_author).
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Callable

import requests

from .. import config
from ..merge import add_external_id, apply_canonical, assert_fields

BASE = "https://openlibrary.org"
Fetcher = Callable[[str], dict | None]


class OpenLibraryClient:
    def __init__(self, cache_dir: Path | None = None, min_interval: float = 1.0,
                 fetcher: Fetcher | None = None):
        self.cache_dir = cache_dir or (config.DATA_DIR / "cache" / "openlibrary")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.min_interval, self._last = min_interval, 0.0
        self._fetch = fetcher or self._http
        self.session = requests.Session()
        self.session.headers["User-Agent"] = config.HTTP_USER_AGENT

    def _http(self, url: str) -> dict | None:
        wait = self.min_interval - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.monotonic()
        r = self.session.get(url, timeout=30)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def get(self, path: str) -> dict | None:
        url = BASE + path
        cache = self.cache_dir / (hashlib.sha1(url.encode()).hexdigest() + ".json")
        if cache.exists():
            return json.loads(cache.read_text())
        data = self._fetch(url)
        cache.write_text(json.dumps(data))   # caches 404s as null too
        return data

    def edition_by_isbn(self, isbn13: str) -> dict | None:
        return self.get(f"/isbn/{isbn13}.json")

    def work(self, key: str) -> dict | None:       # key like "/works/OL45883W"
        return self.get(f"{key}.json")

    def author(self, key: str) -> dict | None:
        return self.get(f"{key}.json")


def _text(v) -> str | None:
    """OL descriptions are either a string or {"type": "/type/text", "value": ...}."""
    if isinstance(v, dict):
        v = v.get("value")
    return v.strip() if isinstance(v, str) and v.strip() else None


def _year(v) -> int | None:
    m = re.search(r"\b(\d{4})\b", v or "")
    return int(m.group(1)) if m else None


def _olid(key: str | None) -> str | None:
    return key.rsplit("/", 1)[-1] if key else None


def enrich_work(conn, client: OpenLibraryClient, work_id: int) -> dict:
    """Look up each edition ISBN of a work on Open Library and record what it says."""
    isbns = [r["value"] for r in conn.execute("""
        SELECT x.value FROM catalog.edition e
        JOIN catalog.external_id x ON x.entity_type='edition' AND x.entity_id=e.edition_id AND x.id_type='isbn13'
        WHERE e.work_id = %s ORDER BY e.edition_id""", (work_id,))]
    result = {"work_id": work_id, "editions_found": 0, "work_key": None, "conflicts": []}
    for isbn in isbns:
        ed = client.edition_by_isbn(isbn)
        if not ed:
            continue
        result["editions_found"] += 1
        edition_id = conn.execute("""SELECT entity_id FROM catalog.external_id
                                     WHERE entity_type='edition' AND id_type='isbn13' AND value=%s""",
                                  (isbn,)).fetchone()["entity_id"]
        add_external_id(conn, "edition", edition_id, "olid_edition", _olid(ed.get("key")), "openlibrary")
        assert_fields(conn, "edition", edition_id, {
            "title": ed.get("title"),
            "publisher": (ed.get("publishers") or [None])[0],
            "num_pages": ed.get("number_of_pages"),
            "pub_year": _year(ed.get("publish_date")),
        }, "openlibrary")
        for wk in ed.get("works") or []:
            key = wk.get("key")
            if result["work_key"] is None and key:
                result["work_key"] = key
                if not add_external_id(conn, "work", work_id, "olid_work", _olid(key), "openlibrary"):
                    # this OL work is already linked to another Shelf work: likely duplicates
                    result["conflicts"].append(f"olid_work {_olid(key)} already linked to a different work")
    if result["work_key"]:
        w = client.work(result["work_key"]) or {}
        assert_fields(conn, "work", work_id, {
            "title": w.get("title"),
            "description": _text(w.get("description")),
            "first_published_year": _year(w.get("first_publish_date")),
        }, "openlibrary")
        subjects = [s for s in (w.get("subjects") or [])[:25] if isinstance(s, str)]
        for label in subjects:
            sid = conn.execute("""INSERT INTO catalog.subject (scheme, label) VALUES ('openlibrary', %s)
                                  ON CONFLICT (scheme, label) DO UPDATE SET label = EXCLUDED.label
                                  RETURNING subject_id""", (label,)).fetchone()["subject_id"]
            conn.execute("""INSERT INTO catalog.work_subject (work_id, subject_id, weight, source_id)
                            VALUES (%s, %s, 1, 'openlibrary') ON CONFLICT DO NOTHING""", (work_id, sid))
        for a in w.get("authors") or []:
            akey = (a.get("author") or {}).get("key")
            if akey:
                _link_author(conn, client, work_id, akey)
    conn.commit()
    apply_canonical(conn, "work", work_id)
    return result


def _link_author(conn, client: OpenLibraryClient, work_id: int, akey: str) -> None:
    """Attach the OLID to the matching existing author of this work (by name), never invent one."""
    a = client.author(akey) or {}
    name = a.get("name")
    if not name:
        return
    row = conn.execute("""
        SELECT au.author_id FROM catalog.work_author wa JOIN catalog.author au USING (author_id)
        WHERE wa.work_id = %s AND similarity(au.name_key, catalog.norm_key(%s)) > 0.6
        ORDER BY similarity(au.name_key, catalog.norm_key(%s)) DESC LIMIT 1""",
                       (work_id, name, name)).fetchone()
    if row:
        add_external_id(conn, "author", row["author_id"], "olid_author", _olid(akey), "openlibrary")
