"""Recommendations for the reader app: hybrid of semantic similarity and
"readers also enjoyed" links, with a grounded reason for every pick.

1. Taste vector: weighted sum of the embeddings of works on the user's shelf
   (5 stars pulls strongly, 1-2 stars pushes away, reading / want-to-read / owned
   pull gently).
2. Retrieval: nearest works to the taste vector (pgvector HNSW), excluding
   anything already shelved, owned or dismissed.
3. Re-rank: + links from books the user liked, + a little popularity/quality.
4. Reason: the liked book closest to each pick, plus themes they share.
"""
from __future__ import annotations

import math

from .embed import DEFAULT_MODEL, vec

STATUS_WEIGHT = {"reading": 0.6, "want_to_read": 0.35}
RATING_WEIGHT = {5: 1.0, 4: 0.7, 3: 0.25, 2: -0.3, 1: -0.6}
OWNED_WEIGHT = 0.3

GENERIC_TAGS = {
    "young-adult", "ya", "fiction", "books", "favourites", "favorite", "favorites", "favorite-books",
    "series", "teen", "ya-fiction", "young-adult-fiction", "ya-books", "my-library", "audiobook",
    "audiobooks", "audio", "e-book", "kindle-unlimited", "re-read", "reread", "books-i-have", "novels",
    "ya-lit", "youngadult", "young-adult-books", "teen-fiction", "to-read-ya", "default", "all-time-favorites",
    "owned-ebook", "library-books", "maybe", "borrowed", "sequel", "fiction-ya", "finished", "standalone",
    "paperback", "hardcover", "physical-tbr", "on-hold", "giveaways", "netgalley", "arc", "arcs", "ya-reads",
    "read-in-2017", "read-in-2016", "read-in-2015", "read-in-2014", "read-in-2013", "read-2017", "read-2016",
    "2017-reads", "2016-reads", "2015-reads", "2017", "2016", "2015", "2014", "2013", "dnf", "fav",
    "favs", "faves", "teen-ya", "ya-novels", "english", "own-it", "owned-books", "ya-teen",
}

# near-duplicate reader tags shown as one theme
TAG_ALIASES = {
    "dystopia": "dystopian", "dystopian-fiction": "dystopian", "sci-fi": "science-fiction", "scifi": "science-fiction",
    "sf": "science-fiction", "ya-fantasy": "fantasy", "fantasy-ya": "fantasy", "urban-fantasy": "urban-fantasy",
    "paranormal-romance": "paranormal", "supernatural": "paranormal", "ya-romance": "romance", "romantic": "romance",
    "ya-contemporary": "contemporary", "contemporary-fiction": "contemporary", "contemporary-ya": "contemporary",
    "realistic": "realistic-fiction", "historical": "historical-fiction", "mystery-thriller": "mystery",
    "thriller": "thriller", "vampire": "vampires", "magic-school": "magic", "humour": "humor", "funny": "humor",
    "post-apocalyptic": "dystopian", "ya-dystopian": "dystopian", "ya-paranormal": "paranormal", "fairy-tales": "fairy-tale",
    "fairytale": "fairy-tale", "retellings": "retelling", "lgbt": "lgbtq", "lgbtq+": "lgbtq", "glbt": "lgbtq",
}

SEEDS_SQL = """
SELECT s.work_id, s.weight, e.embedding::text AS emb
FROM (
    SELECT re.work_id,
           CASE WHEN re.status = 'read' THEN coalesce(%(r)s::jsonb ->> re.rating::text, '0.45')::real
                ELSE (%(s)s::jsonb ->> re.status)::real END AS weight
    FROM library.reading_entry re WHERE re.user_id = %(u)s
    UNION ALL
    SELECT DISTINCT e.work_id, %(owned)s::real
    FROM library.copy c JOIN catalog.edition e USING (edition_id)
    WHERE c.owner_id = %(u)s
      AND NOT EXISTS (SELECT 1 FROM library.reading_entry r WHERE r.user_id = %(u)s AND r.work_id = e.work_id)
) s
JOIN reco.work_embedding e ON e.work_id = s.work_id AND e.model_id = %(m)s
"""

EXCLUDE_SQL = """
SELECT work_id FROM library.reading_entry WHERE user_id = %(u)s
UNION SELECT e.work_id FROM library.copy c JOIN catalog.edition e USING (edition_id) WHERE c.owner_id = %(u)s
UNION SELECT work_id FROM reco.recommendation WHERE user_id = %(u)s AND feedback = 'dismissed'
"""


def _parse(emb: str) -> list[float]:
    return [float(x) for x in emb.strip("[]").split(",")]


def taste_vector(conn, user_id: int, model_id: str = DEFAULT_MODEL) -> tuple[list[float] | None, list[dict]]:
    import json
    seeds = conn.execute(SEEDS_SQL, {"u": user_id, "m": model_id, "owned": OWNED_WEIGHT,
                                     "r": json.dumps({str(k): v for k, v in RATING_WEIGHT.items()}),
                                     "s": json.dumps(STATUS_WEIGHT)}).fetchall()
    if not any(s["weight"] > 0 for s in seeds):
        return None, []
    centroid: list[float] = []
    for s in seeds:
        v = _parse(s["emb"])
        centroid = centroid or [0.0] * len(v)
        for i, x in enumerate(v):
            centroid[i] += s["weight"] * x
    norm = math.sqrt(sum(x * x for x in centroid)) or 1.0
    return [x / norm for x in centroid], [{"work_id": s["work_id"], "weight": s["weight"]} for s in seeds]


def for_user(conn, user_id: int, k: int = 24, model_id: str = DEFAULT_MODEL) -> list[dict]:
    q, seeds = taste_vector(conn, user_id, model_id)
    if q is None:
        return []
    liked = [s["work_id"] for s in seeds if s["weight"] >= 0.6]
    positive = [s["work_id"] for s in seeds if s["weight"] > 0]
    conn.execute("SET LOCAL hnsw.ef_search = 200")
    rows = conn.execute(f"""
        WITH excluded AS ({EXCLUDE_SQL}),
        near AS (
            SELECT e.work_id, 1 - (e.embedding <=> %(q)s::vector) AS sim
            FROM reco.work_embedding e
            WHERE e.model_id = %(m)s
            ORDER BY e.embedding <=> %(q)s::vector LIMIT 300)
        SELECT n.work_id, n.sim, coalesce(k.popularity, 0) AS popularity, k.avg_rating,
               (SELECT count(*) FROM reco.work_link l
                 WHERE (l.work_id = ANY(%(liked)s) AND l.other_work_id = n.work_id)
                    OR (l.other_work_id = ANY(%(liked)s) AND l.work_id = n.work_id)) AS links,
               (SELECT min(catalog.norm_key(s.title)) FROM catalog.series_work x JOIN catalog.series s USING (series_id) WHERE x.work_id = n.work_id) AS series_id
        FROM near n LEFT JOIN catalog.work_card k USING (work_id)
        WHERE n.work_id NOT IN (SELECT work_id FROM excluded)""",
                        {"q": vec(q), "m": model_id, "u": user_id, "liked": liked or [0]}).fetchall()
    if not rows:
        return []
    max_pop = max(r["popularity"] for r in rows) or 1.0
    for r in rows:
        quality = (float(r["avg_rating"]) - 3.9) if r["avg_rating"] else 0.0
        r["score"] = (r["sim"] + 0.05 * min(r["links"], 3) + 0.09 * r["popularity"] / max_pop
                      + 0.04 * max(-1.0, min(1.0, quality)))
    rows.sort(key=lambda r: r["score"], reverse=True)

    picks, seen_series = [], set()
    for r in rows:            # one book per series keeps the list varied
        if r["series_id"] is not None:
            if r["series_id"] in seen_series:
                continue
            seen_series.add(r["series_id"])
        picks.append(r)
        if len(picks) == k:
            break
    _add_reasons(conn, picks, positive, model_id, user_id)
    return picks


def reason_verb(status: str | None, rating: int | None) -> str:
    """How a reason refers to the user's book ("Because you liked X"): only 4-5 stars count as liked."""
    if rating and rating >= 4:
        return "you liked"
    if status == "reading":
        return "you’re reading"
    if status == "want_to_read":
        return "you want to read"
    if status == "read" or rating:
        return "you read"
    return "you own"


def _add_reasons(conn, picks: list[dict], positive: list[int], model_id: str, user_id: int | None = None) -> None:
    """Grounded "because": the shelved book each pick is closest to, and shared themes."""
    if not picks or not positive:
        return
    ids = [p["work_id"] for p in picks]
    because = {r["work_id"]: r for r in conn.execute("""
        SELECT c.work_id, b.work_id AS because_id, w.title AS because_title,
               EXISTS (SELECT 1 FROM reco.work_link l WHERE (l.work_id, l.other_work_id) IN
                       ((c.work_id, b.work_id), (b.work_id, c.work_id))) AS linked
        FROM reco.work_embedding c
        CROSS JOIN LATERAL (
            SELECT s.work_id FROM reco.work_embedding s
            WHERE s.model_id = c.model_id AND s.work_id = ANY(%(pos)s)
            ORDER BY s.embedding <=> c.embedding LIMIT 1) b
        JOIN catalog.work w ON w.work_id = b.work_id
        WHERE c.model_id = %(m)s AND c.work_id = ANY(%(ids)s)""",
                                                     {"pos": positive, "ids": ids, "m": model_id})}
    themes = shared_themes(conn, [(p["work_id"], because[p["work_id"]]["because_id"])
                                  for p in picks if p["work_id"] in because])
    entries = {}
    if user_id is not None:
        entries = {r["work_id"]: r for r in conn.execute(
            "SELECT work_id, status, rating FROM library.reading_entry WHERE user_id = %s AND work_id = ANY(%s)",
            (user_id, list({b["because_id"] for b in because.values()})))}
    for p in picks:
        b = because.get(p["work_id"])
        if b:
            e = entries.get(b["because_id"]) or {}
            p.update(because_id=b["because_id"], because_title=b["because_title"], linked=b["linked"],
                     themes=themes.get(p["work_id"], []),
                     because_verb=reason_verb(e.get("status"), e.get("rating")) if user_id is not None else "you liked")


def top_tags(conn, work_ids: list[int], per_work: int = 12) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for r in conn.execute("""
        SELECT ws.work_id, s.label FROM catalog.work_subject ws JOIN catalog.subject s USING (subject_id)
        WHERE ws.work_id = ANY(%s) AND s.scheme = 'goodreads_shelf'
        ORDER BY ws.work_id, ws.weight DESC""", (work_ids,)):
        tags = out.setdefault(r["work_id"], [])
        label = TAG_ALIASES.get(r["label"], r["label"])
        if label not in GENERIC_TAGS and label not in tags and len(tags) < per_work:
            tags.append(label)
    return out


def shared_themes(conn, pairs: list[tuple[int, int]], n: int = 3) -> dict[int, list[str]]:
    tags = top_tags(conn, list({w for p in pairs for w in p}))
    return {a: [t for t in tags.get(a, []) if t in set(tags.get(b, []))][:n] for a, b in pairs}


def similar_to(conn, work_id: int, k: int = 12, model_id: str = DEFAULT_MODEL,
               exclude_user: int | None = None) -> list[dict]:
    """'More like this' for a book page: neighbours, boosted when readers also linked them."""
    rows = conn.execute("""
        SELECT o.work_id, 1 - (o.embedding <=> q.embedding) AS sim,
               EXISTS (SELECT 1 FROM reco.work_link l WHERE (l.work_id, l.other_work_id) IN
                       ((q.work_id, o.work_id), (o.work_id, q.work_id))) AS linked,
               (SELECT min(catalog.norm_key(s.title)) FROM catalog.series_work x JOIN catalog.series s USING (series_id) WHERE x.work_id = o.work_id) AS series_id
        FROM reco.work_embedding q
        CROSS JOIN LATERAL (
            SELECT work_id, embedding FROM reco.work_embedding o
            WHERE o.model_id = q.model_id AND o.work_id <> q.work_id
            ORDER BY o.embedding <=> q.embedding LIMIT 60) o
        WHERE q.work_id = %(w)s AND q.model_id = %(m)s""", {"w": work_id, "m": model_id}).fetchall()
    own_series = {r["k"] for r in conn.execute("""SELECT catalog.norm_key(s.title) AS k FROM catalog.series_work x
                                                  JOIN catalog.series s USING (series_id) WHERE x.work_id = %s""", (work_id,))}
    excluded = set()
    if exclude_user:
        excluded = {r["work_id"] for r in conn.execute(EXCLUDE_SQL, {"u": exclude_user})}
    rows = [r for r in rows if r["work_id"] not in excluded and r["series_id"] not in own_series - {None}]
    rows.sort(key=lambda r: r["sim"] + (0.08 if r["linked"] else 0), reverse=True)
    out, seen = [], set()
    for r in rows:
        if r["series_id"] is not None:
            if r["series_id"] in seen:
                continue
            seen.add(r["series_id"])
        out.append(r)
        if len(out) == k:
            break
    return out


def next_in_series(conn, user_id: int, k: int = 12) -> list[dict]:
    """For each series the user has read (and not disliked) or is reading, the next book they
    haven't shelved. Series are matched by name: Goodreads often has duplicate series records."""
    return conn.execute("""
        WITH sw AS (
            SELECT catalog.norm_key(s.title) AS skey, s.title, x.work_id, x.position_label, x.position_sort
            FROM catalog.series_work x JOIN catalog.series s USING (series_id)
            WHERE x.position_sort IS NOT NULL AND x.position_sort = floor(x.position_sort)),
        mine AS (
            SELECT sw.skey, max(sw.position_sort) AS upto
            FROM library.reading_entry re JOIN sw USING (work_id)
            WHERE re.user_id = %(u)s AND (re.status = 'reading' OR (re.status = 'read' AND coalesce(re.rating, 3) >= 3))
            GROUP BY sw.skey)
        SELECT DISTINCT ON (m.skey) sw.work_id, sw.title AS series_title, sw.position_label
        FROM mine m JOIN sw ON sw.skey = m.skey
        WHERE sw.position_sort > m.upto
          AND NOT EXISTS (SELECT 1 FROM library.reading_entry r WHERE r.user_id = %(u)s AND r.work_id = sw.work_id)
        ORDER BY m.skey, sw.position_sort, sw.work_id
        LIMIT %(k)s""", {"u": user_id, "k": k}).fetchall()
