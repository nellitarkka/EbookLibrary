"""Shelf Studio: user-designed bookcases.

A bookcase's arrangement is one JSON document (library.bookcase.layout):

    {"v": 1,
     "style": {"wood": "walnut", "back": "wood", "backColor": "#3b2416", "top": "classic",
               "lights": "none", "width": "L", "wall": "#e9dfcf", "wallpaper": "plain",
               "floor": "oak", "autoAdd": true},
     "shelves": [{"items": [
         {"t": "book", "w": 123, "m": "spine"|"cover"|"lean", "c": null|"#rrggbb"},
         {"t": "stack", "ws": [1, 2, 3], "top": null|<decor>},
         {"t": "decor", "d": "plant", "s": "s"|"m"|"l", "f": false, "c": null|"#rrggbb"},
         {"t": "gap", "n": 40}]}]}

Everything is validated and normalised here, so the client can only store
known keys, known decoration types and sane sizes.
"""
from __future__ import annotations

import copy
import json
import re

HEX = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_SHELVES, MAX_ITEMS, MAX_STACK = 8, 120, 12

WOODS = ["oak", "walnut", "cherry", "ebony", "maple", "white", "sage", "blush", "navy", "mustard"]
BACKS = ["wood", "plain", "stripes", "dots", "damask", "stars", "brick"]
TOPS = ["classic", "modern", "arched"]
LIGHTS = ["none", "warm", "fairy"]
WIDTHS = {"S": 620, "M": 860, "L": 1100, "XL": 1220}
WALLPAPERS = ["plain", "stripes", "dots", "floral", "check", "panels"]
FLOORS = ["oak", "dark", "tiles", "rug", "carpet"]

# decoration id -> base width in px at size "m" (height is drawn by the client)
DECOR = {
    "plant": 72, "cactus": 38, "succulent": 48, "ivy": 64, "vase": 46, "candles": 52, "lamp": 70,
    "globe": 56, "hourglass": 30, "cat": 86, "mug": 40, "teapot": 64, "frame": 52, "painting": 84,
    "crystal": 42, "clock": 50, "snowglobe": 44, "vinyl": 86, "trophy": 40, "bookend": 30,
    "starjar": 36, "potions": 52, "owl": 40, "dragon": 74, "radio": 76, "camera": 54,
}
SIZES = {"s": 0.72, "m": 1.0, "l": 1.35}
BOOK_MODES = ["spine", "cover", "lean"]

DEFAULT_STYLE = {"wood": "walnut", "back": "wood", "backColor": "#3b2416", "top": "classic", "lights": "none",
                 "width": "L", "wall": "#efe6d6", "wallpaper": "plain", "floor": "oak", "autoAdd": True}
PADDING = 52   # bookcase side panels + inner padding


def _color(v):
    return v if isinstance(v, str) and HEX.match(v) else None


def _choice(v, allowed, default):
    return v if v in allowed else default


def _int(v, lo, hi):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None


def _decor(d) -> dict | None:
    if not isinstance(d, dict) or d.get("d") not in DECOR:
        return None
    return {"t": "decor", "d": d["d"], "s": _choice(d.get("s"), SIZES, "m"), "f": bool(d.get("f")),
            "c": _color(d.get("c"))}


def clean(layout, allowed_works: set[int] | None = None) -> dict:
    """Validate and normalise a layout; drops anything unknown."""
    layout = layout if isinstance(layout, dict) else {}
    st = layout.get("style") if isinstance(layout.get("style"), dict) else {}
    style = {
        "wood": _choice(st.get("wood"), WOODS, DEFAULT_STYLE["wood"]),
        "back": _choice(st.get("back"), BACKS, DEFAULT_STYLE["back"]),
        "backColor": _color(st.get("backColor")) or DEFAULT_STYLE["backColor"],
        "top": _choice(st.get("top"), TOPS, DEFAULT_STYLE["top"]),
        "lights": _choice(st.get("lights"), LIGHTS, DEFAULT_STYLE["lights"]),
        "width": _choice(st.get("width"), WIDTHS, DEFAULT_STYLE["width"]),
        "wall": _color(st.get("wall")) or DEFAULT_STYLE["wall"],
        "wallpaper": _choice(st.get("wallpaper"), WALLPAPERS, DEFAULT_STYLE["wallpaper"]),
        "floor": _choice(st.get("floor"), FLOORS, DEFAULT_STYLE["floor"]),
        "autoAdd": bool(st.get("autoAdd", DEFAULT_STYLE["autoAdd"])),
    }
    seen: set[int] = set()

    def book_ok(w) -> int | None:
        w = _int(w, 1, 2**62)
        if w is None or w in seen or (allowed_works is not None and w not in allowed_works):
            return None
        seen.add(w)
        return w

    shelves = []
    raw = layout.get("shelves") if isinstance(layout.get("shelves"), list) else []
    for sh in raw[:MAX_SHELVES]:
        items = []
        for it in (sh.get("items") if isinstance(sh, dict) and isinstance(sh.get("items"), list) else [])[:MAX_ITEMS]:
            if not isinstance(it, dict):
                continue
            t = it.get("t")
            if t == "book" and (w := book_ok(it.get("w"))):
                items.append({"t": "book", "w": w, "m": _choice(it.get("m"), BOOK_MODES, "spine"), "c": _color(it.get("c"))})
            elif t == "stack":
                ws = [w for w in (book_ok(x) for x in (it.get("ws") or [])[:MAX_STACK]) if w]
                top = _decor(it.get("top"))
                if ws:
                    items.append({"t": "stack", "ws": ws, "top": top})
                elif top:
                    items.append(top)
            elif t == "decor" and (d := _decor(it)):
                items.append(d)
            elif t == "gap" and (n := _int(it.get("n"), -2**31, 2**31)) is not None:
                items.append({"t": "gap", "n": max(8, min(400, n))})
        shelves.append({"items": items})
    if not shelves:
        shelves = [{"items": []}]
    return {"v": 1, "style": style, "shelves": shelves}


def book_ids(layout: dict) -> list[int]:
    out = []
    for sh in layout["shelves"]:
        for it in sh["items"]:
            if it["t"] == "book":
                out.append(it["w"])
            elif it["t"] == "stack":
                out += it["ws"]
    return out


# ------------------------------------------------------------------ widths (mirror reader.js)
def spine_width(pages: int | None) -> int:
    return 26 + round(min(pages or 320, 900) / 900 * 22) + 3


def item_width(it: dict, pages: dict[int, int | None]) -> int:
    t = it["t"]
    if t == "book":
        return {"cover": 128, "lean": spine_width(pages.get(it["w"])) + 34}.get(it["m"], spine_width(pages.get(it["w"])))
    if t == "stack":
        return 150
    if t == "decor":
        return round(DECOR[it["d"]] * SIZES[it["s"]]) + 6
    return it.get("n", 0)


def inner_width(style: dict) -> int:
    return WIDTHS[style["width"]] - PADDING


def place_books(layout: dict, work_ids: list[int], pages: dict[int, int | None]) -> dict:
    """Append books as spines where there is room: emptiest-last shelf first, then new shelves."""
    layout = copy.deepcopy(layout)
    cap = inner_width(layout["style"])
    used = [sum(item_width(i, pages) for i in sh["items"]) for sh in layout["shelves"]]
    for w in work_ids:
        need = spine_width(pages.get(w))
        target = next((i for i, u in enumerate(used) if u + need <= cap), None)
        if target is None and len(layout["shelves"]) < MAX_SHELVES:
            layout["shelves"].append({"items": []})
            used.append(0)
            target = len(used) - 1
        if target is None:                       # bookcase full: last shelf overflows visibly
            target = len(used) - 1
        layout["shelves"][target]["items"].append({"t": "book", "w": w, "m": "spine", "c": None})
        used[target] += need
    return layout


def starter_layout(work_ids: list[int], pages: dict[int, int | None]) -> dict:
    """A friendly first bookcase: books spread evenly over the shelves, a few decorations."""
    n_shelves = max(3, min(MAX_SHELVES, -(-sum(spine_width(pages.get(w)) for w in work_ids) // 700)))
    per = -(-len(work_ids) // n_shelves) if work_ids else 0
    decor = [("plant", 0, "start"), ("succulent", 1, "end"), ("candles", 2, "start"), ("globe", 2, "end")]
    shelves = []
    for i in range(n_shelves):
        chunk = work_ids[i * per:(i + 1) * per]
        items = [{"t": "book", "w": w, "m": "spine"} for w in chunk]
        for d, si, where in decor:
            if si == i:
                items.insert(0, {"t": "decor", "d": d, "s": "m"}) if where == "start" else items.append({"t": "decor", "d": d, "s": "m"})
        shelves.append({"items": items})
    return clean({"style": DEFAULT_STYLE, "shelves": shelves})


# ------------------------------------------------------------------ persistence
def library_ids(conn, uid: int) -> list[int]:
    return [r["work_id"] for r in conn.execute("""
        SELECT work_id FROM (
            SELECT work_id, updated_at AS at FROM library.reading_entry WHERE user_id = %(u)s
            UNION ALL
            SELECT e.work_id, c.uploaded_at FROM library.copy c JOIN catalog.edition e USING (edition_id)
            WHERE c.owner_id = %(u)s) x
        GROUP BY work_id ORDER BY min(at)""", {"u": uid})]


def pages_for(conn, ids: list[int]) -> dict[int, int | None]:
    if not ids:
        return {}
    return {r["work_id"]: r["num_pages"] for r in conn.execute(
        "SELECT work_id, num_pages FROM catalog.work_card WHERE work_id = ANY(%s)", (ids,))}


def list_cases(conn, uid: int) -> list[dict]:
    return conn.execute("""SELECT bookcase_id, name, position, layout FROM library.bookcase
                           WHERE user_id = %s ORDER BY position, bookcase_id""", (uid,)).fetchall()


def _mark_seen(conn, uid: int, ids: list[int]) -> None:
    if ids:
        conn.execute("""INSERT INTO library.bookcase_seen (user_id, work_id) SELECT %s, unnest(%s::bigint[])
                        ON CONFLICT DO NOTHING""", (uid, ids))


def ensure_cases(conn, uid: int) -> list[dict]:
    """The user's bookcases; creates a starter one, and places newly added books into the
    first auto-add bookcase. A book taken off a bookcase on purpose is not put back."""
    cases = list_cases(conn, uid)
    lib = library_ids(conn, uid)
    if not cases:
        layout = starter_layout(lib, pages_for(conn, lib))
        conn.execute("INSERT INTO library.bookcase (user_id, name, layout) VALUES (%s, %s, %s)",
                     (uid, "My bookcase", json.dumps(layout)))
        _mark_seen(conn, uid, lib)
        conn.commit()
        return list_cases(conn, uid)
    seen = {r["work_id"] for r in conn.execute("SELECT work_id FROM library.bookcase_seen WHERE user_id=%s", (uid,))}
    placed = {w for c in cases for w in book_ids(clean(c["layout"]))}
    new = [w for w in lib if w not in seen and w not in placed]
    if new:
        auto = next((c for c in cases if clean(c["layout"])["style"]["autoAdd"]), None)
        if auto:
            layout = place_books(clean(auto["layout"]), new, pages_for(conn, new))
            save(conn, uid, auto["bookcase_id"], layout=layout)
        _mark_seen(conn, uid, new)
        conn.commit()
        return list_cases(conn, uid)
    return cases


def save(conn, uid: int, case_id: int, layout: dict | None = None, name: str | None = None) -> bool:
    sets, params = [], {"u": uid, "id": case_id}
    if layout is not None:
        sets.append("layout = %(layout)s")
        params["layout"] = json.dumps(clean(layout, set(library_ids(conn, uid))))
    if name is not None:
        sets.append("name = %(name)s")
        params["name"] = name.strip()[:60] or "Bookcase"
    if not sets:
        return False
    n = conn.execute(f"""UPDATE library.bookcase SET {", ".join(sets)}, updated_at = now()
                         WHERE bookcase_id = %(id)s AND user_id = %(u)s""", params).rowcount
    conn.commit()
    return bool(n)


def create(conn, uid: int, name: str, copy_style_from: int | None = None) -> int:
    style = DEFAULT_STYLE
    if copy_style_from:
        r = conn.execute("SELECT layout FROM library.bookcase WHERE bookcase_id=%s AND user_id=%s",
                         (copy_style_from, uid)).fetchone()
        if r:
            style = clean(r["layout"])["style"]
    layout = clean({"style": dict(style, autoAdd=False), "shelves": [{"items": []}, {"items": []}, {"items": []}]})
    pos = conn.execute("SELECT coalesce(max(position), 0) + 1 AS p FROM library.bookcase WHERE user_id=%s",
                       (uid,)).fetchone()["p"]
    cid = conn.execute("""INSERT INTO library.bookcase (user_id, name, position, layout)
                          VALUES (%s, %s, %s, %s) RETURNING bookcase_id""",
                       (uid, name.strip()[:60] or "New bookcase", pos, json.dumps(layout))).fetchone()["bookcase_id"]
    conn.commit()
    return cid


def delete(conn, uid: int, case_id: int) -> bool:
    if conn.execute("SELECT count(*) AS n FROM library.bookcase WHERE user_id=%s", (uid,)).fetchone()["n"] <= 1:
        return False                      # always keep one bookcase
    n = conn.execute("DELETE FROM library.bookcase WHERE bookcase_id=%s AND user_id=%s", (case_id, uid)).rowcount
    conn.commit()
    return bool(n)
