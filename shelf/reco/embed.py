"""Embedding + retrieval (the "R" of RAG).

`HashingEmbedder` is a dependency-free baseline (hashed word uni/bi-grams,
L2-normalised) so the pipeline is testable end-to-end. A real sentence
embedding model can be plugged in by implementing `Embedder` and
registering its model_id in reco.embedding_model.
"""
from __future__ import annotations

import hashlib
import math
import os
import re
from functools import lru_cache
from typing import Protocol


class Embedder(Protocol):
    model_id: str
    dimensions: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class HashingEmbedder:
    model_id, dimensions = "hashing-384", 384
    _tok = re.compile(r"[a-z0-9]+")
    _stop = set("the a an and or of to in on for with by is are was were be this that it as at from his her "
                "their its title authors author description genres reader tags first published series".split())

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for t in texts:
            toks = [w for w in self._tok.findall(t.lower()) if w not in self._stop]
            v = [0.0] * self.dimensions
            for feat in toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]:
                h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "big")
                v[h % self.dimensions] += 1.0 if (h >> 63) else -1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


class FastEmbedder:
    """Semantic sentence embeddings (BAAI/bge-small-en-v1.5, ONNX on CPU via fastembed)."""
    model_id, dimensions = "bge-small-384", 384
    model_name = "BAAI/bge-small-en-v1.5"

    def __init__(self):
        from fastembed import TextEmbedding  # optional dependency: pip install shelf[ml]
        self._model = TextEmbedding(self.model_name, cache_dir=os.environ.get("SHELF_MODEL_CACHE"))

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.embed(texts, batch_size=64)]


DEFAULT_MODEL = os.environ.get("SHELF_EMBED_MODEL", "bge-small-384")


@lru_cache(maxsize=None)
def get_embedder(model_id: str = DEFAULT_MODEL) -> Embedder:
    """The configured embedder; falls back to the hashing baseline if fastembed is missing."""
    if model_id == FastEmbedder.model_id:
        try:
            return FastEmbedder()
        except ImportError:
            pass
    return HashingEmbedder()


def vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def embed_stale(conn, embedder: Embedder, batch: int = 256, work_ids: list[int] | None = None) -> int:
    """Embed documents that are new or changed; only `work_ids` if given."""
    n = 0
    while True:
        rows = conn.execute("""SELECT d.work_id, d.document, d.doc_sha256 FROM reco.v_stale_embedding s
                               JOIN reco.work_document d USING (work_id)
                               WHERE s.model_id = %s AND (%s::bigint[] IS NULL OR s.work_id = ANY(%s::bigint[]))
                               LIMIT %s""", (embedder.model_id, work_ids, work_ids, batch)).fetchall()
        if not rows:
            return n
        vecs = embedder.embed([r["document"] for r in rows])
        with conn.cursor() as cur:
            cur.executemany("""
                INSERT INTO reco.work_embedding (work_id, model_id, doc_sha256, embedding) VALUES (%s, %s, %s, %s)
                ON CONFLICT (work_id, model_id) DO UPDATE SET doc_sha256 = EXCLUDED.doc_sha256,
                    embedding = EXCLUDED.embedding, created_at = now()""",
                [(r["work_id"], embedder.model_id, r["doc_sha256"], vec(v)) for r, v in zip(rows, vecs)])
        conn.commit()
        n += len(rows)


def similar_works(conn, work_id: int, model_id: str = "hashing-384", k: int = 10) -> list[dict]:
    return conn.execute("""
        SELECT o.work_id, w.title, 1 - (o.embedding <=> q.embedding) AS similarity
        FROM reco.work_embedding q
        JOIN reco.work_embedding o ON o.model_id = q.model_id AND o.work_id <> q.work_id
        JOIN catalog.work w ON w.work_id = o.work_id
        WHERE q.work_id = %s AND q.model_id = %s
        ORDER BY o.embedding <=> q.embedding LIMIT %s""", (work_id, model_id, k)).fetchall()


SEEDS_SQL = """
SELECT re.work_id, e.embedding::text AS emb, 'own' AS why,
       CASE WHEN re.status = 'read' THEN coalesce(re.rating, 3) / 3.0
            WHEN re.status = 'reading' THEN 1.0 ELSE 0.7 END AS weight
FROM library.reading_entry re
JOIN reco.work_embedding e ON e.work_id = re.work_id AND e.model_id = %(m)s
WHERE re.user_id = %(u)s
UNION ALL
SELECT DISTINCT re.work_id, e.embedding::text, 'friend', 0.5
FROM library.reading_entry re
JOIN reco.work_embedding e ON e.work_id = re.work_id AND e.model_id = %(m)s
WHERE re.rating >= 4 AND re.user_id IN (
    SELECT p.user_id FROM library.group_member me
    JOIN library.group_member p ON p.group_id = me.group_id AND p.user_id <> me.user_id
    WHERE me.user_id = %(u)s)
"""


def candidates_for_user(conn, user_id: int, model_id: str = "hashing-384", k: int = 20) -> list[dict]:
    """Retrieval step for a user's recommendations.

    Query vector = weighted centroid of the user's own works (read+rated high >
    reading > want-to-read) and of works friends rated >= 4. Works already on the
    user's shelves are excluded. `evidence` lists the seeds, which is exactly what
    the LLM explanation step is allowed to cite (grounding).
    """
    seeds = conn.execute(SEEDS_SQL, {"u": user_id, "m": model_id}).fetchall()
    if not seeds:
        return []
    dims = None
    centroid: list[float] = []
    for s in seeds:
        v = [float(x) for x in s["emb"].strip("[]").split(",")]
        if dims is None:
            dims, centroid = len(v), [0.0] * len(v)
        for i, x in enumerate(v):
            centroid[i] += float(s["weight"]) * x
    evidence = [{"work_id": s["work_id"], "why": s["why"], "weight": round(float(s["weight"]), 2)} for s in seeds]
    rows = conn.execute("""
        SELECT e.work_id, w.title, 1 - (e.embedding <=> %(q)s::vector) AS score
        FROM reco.work_embedding e JOIN catalog.work w USING (work_id)
        WHERE e.model_id = %(m)s
          AND e.work_id NOT IN (SELECT work_id FROM library.reading_entry WHERE user_id = %(u)s)
        ORDER BY e.embedding <=> %(q)s::vector LIMIT %(k)s""",
                        {"q": vec(centroid), "m": model_id, "u": user_id, "k": k}).fetchall()
    return [dict(r, evidence=evidence) for r in rows]
