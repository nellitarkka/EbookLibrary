"""Resumable dataset download with a checksum manifest.

Each downloaded file gets a sidecar <file>.manifest.json recording URL, size,
SHA-256 and time, so a load batch can prove exactly which bytes it read.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import requests

from .. import config
from .catalog import BY_ID


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def target_path(dataset_id: str, data_dir: Path = config.DATA_DIR) -> Path:
    d = BY_ID[dataset_id]
    return data_dir / "raw" / d.source_id / d.url.rsplit("/", 1)[-1]


def fetch(dataset_id: str, data_dir: Path = config.DATA_DIR, session: requests.Session | None = None) -> Path:
    d = BY_ID[dataset_id]
    dest = target_path(dataset_id, data_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    s = session or requests.Session()
    s.headers["User-Agent"] = config.HTTP_USER_AGENT
    if dest.exists():
        return dest
    offset = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    with s.get(d.url, headers=headers, stream=True, timeout=60) as r:
        r.raise_for_status()
        mode = "ab" if offset and r.status_code == 206 else "wb"
        with open(part, mode) as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    part.rename(dest)
    manifest = {"dataset_id": dataset_id, "url": d.url, "bytes": dest.stat().st_size,
                "sha256": sha256_file(dest), "downloaded_at": datetime.now(timezone.utc).isoformat()}
    dest.with_name(dest.name + ".manifest.json").write_text(json.dumps(manifest, indent=2))
    return dest
