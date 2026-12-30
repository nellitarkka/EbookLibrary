from shelf.web import bookcase as bc


def test_clean_rejects_bad_values_and_duplicates():
    raw = {"style": {"wood": "<script>", "backColor": "red;}", "width": "XL", "lights": "fairy"},
           "shelves": [{"items": [
               {"t": "book", "w": 1, "m": "cover"},
               {"t": "book", "w": 1},                        # duplicate
               {"t": "book", "w": 99},                       # not in the library
               {"t": "decor", "d": "cat", "s": "l", "f": True, "c": "#ABCDEF"},
               {"t": "decor", "d": "nope"},
               {"t": "stack", "ws": [2, 3, 2], "top": {"t": "decor", "d": "mug"}},
               {"t": "gap", "n": 99999},
               {"t": "evil"},
           ]}] * 20}
    out = bc.clean(raw, allowed_works={1, 2, 3})
    st = out["style"]
    assert st["wood"] == bc.DEFAULT_STYLE["wood"] and st["backColor"] == bc.DEFAULT_STYLE["backColor"]
    assert st["width"] == "XL" and st["lights"] == "fairy"
    assert len(out["shelves"]) == bc.MAX_SHELVES
    items = out["shelves"][0]["items"]
    assert [i["t"] for i in items] == ["book", "decor", "stack", "gap"]
    assert items[1]["c"].lower() == "#abcdef" and items[1]["s"] == "l"
    assert items[2]["ws"] == [2, 3] and items[2]["top"]["d"] == "mug"
    assert items[3]["n"] <= 400
    assert bc.book_ids(out) == [1, 2, 3]          # each book once across all shelves


def test_starter_layout_places_every_book_once():
    ids = list(range(1, 41))
    out = bc.starter_layout(ids, {i: 300 for i in ids})
    assert sorted(bc.book_ids(out)) == ids
    assert len(out["shelves"]) >= 3
    assert any(i["t"] == "decor" for sh in out["shelves"] for i in sh["items"])


def test_place_books_appends_new_books():
    layout = bc.starter_layout([1, 2], {1: 200, 2: 200})
    out = bc.place_books(layout, [3, 4], {3: 200, 4: 200})
    assert sorted(bc.book_ids(out)) == [1, 2, 3, 4]
