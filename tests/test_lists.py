from shelf.ingest import lists


class FakeClient:
    def __init__(self, pages):
        self.pages = pages

    def get(self, path):
        for prefix, data in self.pages.items():
            if path.startswith(prefix):
                return data
        return None


def eds(*titles_langs):
    return {"entries": [{"title": t, "languages": [{"key": f"/languages/{l}"}]} for t, l in titles_langs]}


def test_short_title_and_author_match():
    assert lists._short_title("Fourth Wing: Discover the instant Sunday Times bestseller") == "Fourth Wing"
    assert lists._short_title("Six of Crows (Six of Crows, #1)") == "Six of Crows"
    assert lists._author_ok("Sarah J. Maas", ["Sarah J Maas"])
    assert lists._author_ok("V. E. Schwab", ["Victoria Schwab"])          # same last name
    assert not lists._author_ok("Rebecca Yarros", ["Suzanne Collins"])
    assert lists.BOX_SET.search("Empyrean Series, 3 Books Collection Set")


def test_english_title_fixes_foreign_and_junk_titles():
    c = FakeClient({"/works/A/": eds(("The Alchemist", "eng"), ("The Alchemist", "eng"), ("El alquimista", "spa"))})
    assert lists.english_title(c, "/works/A", "O Alquimista") == "The Alchemist"
    c = FakeClient({"/works/J/": eds(("The Psychology of Money", "eng"), ("The Psychology of Money", "eng"))})
    assert lists.english_title(c, "/works/J", "No, original English-language work") == "The Psychology of Money"


def test_english_title_keeps_good_titles():
    c = FakeClient({"/works/S/": eds(("The Serpent and the Wings of Night", "eng"),
                                     ("The Serpent & the Wings of Night", "eng"))})
    assert lists.english_title(c, "/works/S", "The Serpent & the Wings of Night") == "The Serpent & the Wings of Night"
    c = FakeClient({"/works/C/": eds(("The Art of Seduction", "eng"), ("The Art of Seduction", "eng"),
                                     ("The Art of Seduction", "eng"), ("The Concise Art of Seduction", "eng"))})
    assert lists.english_title(c, "/works/C", "The Concise Art of Seduction") == "The Concise Art of Seduction"
    assert lists.english_title(FakeClient({}), "/works/X", "Fourth Wing") == "Fourth Wing"


def test_ol_search_skips_box_sets_and_other_authors():
    docs = {"docs": [
        {"key": "/works/BOX", "title": "Fourth Wing Box Set", "author_name": ["Rebecca Yarros"]},
        {"key": "/works/OTHER", "title": "Fourth Wing", "author_name": ["Someone Else"]},
        {"key": "/works/OK", "title": "Fourth Wing", "author_name": ["Rebecca Yarros"], "want_to_read_count": 3000},
    ]}
    assert lists.ol_search(FakeClient({"/search.json": docs}), "Fourth Wing", "Rebecca Yarros")["key"] == "/works/OK"


def test_nyt_without_key_does_nothing(monkeypatch):
    monkeypatch.delenv("SHELF_NYT_API_KEY", raising=False)
    assert lists.refresh_nyt(None, None, []) == 0
    assert "nyt" not in lists.MAX_AGE or lists.nyt_key() is None


def test_hardcover_token_format(monkeypatch):
    monkeypatch.setenv("SHELF_HARDCOVER_TOKEN", "abc123")
    assert lists.hardcover_token() == "Bearer abc123"
    monkeypatch.setenv("SHELF_HARDCOVER_TOKEN", "Bearer abc123 ")
    assert lists.hardcover_token() == "Bearer abc123"
    monkeypatch.delenv("SHELF_HARDCOVER_TOKEN")
    assert lists.hardcover_token() is None
    assert lists.refresh_hardcover(None, None, []) == 0
