import pytest
from sqlalchemy import text

from app.schemas.catalogue import BookCreate
from app.services import catalogue, search

API = "/api/v1"

CATALOGUE = [
    # title, author, category, isbn
    ("The Hobbit", "J. R. R. Tolkien", "Fantasy", "9780261102217"),
    ("The Lord of the Rings", "J. R. R. Tolkien", "Fantasy", "9780261103252"),
    ("Learning Python", "Mark Lutz", "Programming", "9780596158064"),
    ("Snakes of Asia", "Rita Rao", "Python Reptiles", "9780000000011"),
    ("Cooking Basics", "Anita Desai", "Cooking", "9780000000028"),
    ("Café Culture", "Élodie Martin", "Society", "9780000000035"),
]


@pytest.fixture
def stocked(app, admin, client, member, headers_for):
    """The catalogue above, each book with one copy. Returns {title: book id}."""
    ids = {}
    categories, authors = {}, {}
    with app.state.db.write_session() as db:
        for title, author, category, isbn in CATALOGUE:
            if category not in categories:
                categories[category] = catalogue.create_category(db, admin, category).id
            if author not in authors:
                authors[author] = catalogue.create_author(db, admin, author).id
            book = catalogue.create_book(
                db, admin,
                BookCreate(
                    isbn=isbn, title=title, category_id=categories[category],
                    author_ids=[authors[author]],
                ),
            )  # fmt: skip
            catalogue.add_copy(db, app.state.settings, admin, book.id, f"S-{book.id}")
            ids[title] = book.id
    ids["_categories"] = categories
    ids["_headers"] = headers_for(member)
    return ids


def search_for(client, stocked, query="", **filters):
    params = {"q": query, **filters}
    response = client.get(f"{API}/books", params=params, headers=stocked["_headers"])
    assert response.status_code == 200, response.text
    return response.json()


def titles(body):
    return [b["title"] for b in body["items"]]


def test_search_by_title_word(client, stocked):
    body = search_for(client, stocked, "hobbit")
    assert titles(body) == ["The Hobbit"] and body["search_mode"] == "fts"


def test_search_by_author_and_prefix(client, stocked):
    body = search_for(client, stocked, "tolk")
    assert sorted(titles(body)) == ["The Hobbit", "The Lord of the Rings"]


def test_search_by_category(client, stocked):
    assert titles(search_for(client, stocked, "cook")) == ["Cooking Basics"]


def test_search_by_isbn_with_and_without_hyphens(client, stocked):
    assert titles(search_for(client, stocked, "9780596158064")) == ["Learning Python"]
    assert titles(search_for(client, stocked, "978-0-596-15806-4")) == ["Learning Python"]


def test_multiple_words_must_all_match(client, stocked):
    assert titles(search_for(client, stocked, "lord rings")) == ["The Lord of the Rings"]
    assert search_for(client, stocked, "hobbit cooking")["total"] == 0


def test_case_and_accents_do_not_matter(client, stocked):
    assert titles(search_for(client, stocked, "CAFE")) == ["Café Culture"]
    assert titles(search_for(client, stocked, "elodie")) == ["Café Culture"]


def test_results_are_ranked_title_before_category(client, stocked):
    """'python' is in the TITLE of one book and only the CATEGORY of another."""
    assert titles(search_for(client, stocked, "python")) == ["Learning Python", "Snakes of Asia"]


def test_filter_by_category_and_availability_combine_with_search(client, stocked, app):
    fantasy = stocked["_categories"]["Fantasy"]
    assert search_for(client, stocked, "tolkien", category_id=fantasy)["total"] == 2
    assert search_for(client, stocked, "python", category_id=fantasy)["total"] == 0
    with app.state.db.write_session() as db:  # lend out the only copy of The Hobbit
        db.execute(
            text("UPDATE copies SET status = 'on_loan' WHERE book_id = :b"),
            {"b": stocked["The Hobbit"]},
        )
        db.commit()
    assert titles(search_for(client, stocked, "tolkien", available="true")) == [
        "The Lord of the Rings"
    ]
    assert titles(search_for(client, stocked, "tolkien", available="false")) == ["The Hobbit"]


def test_pagination_applies_to_search(client, stocked):
    body = search_for(client, stocked, "tolkien", page_size=1, page=2)
    assert body["total"] == 2 and len(body["items"]) == 1


# ----------------------------------------------------------- typo tolerance


def test_small_typos_fall_back_to_similarity(client, stocked):
    body = search_for(client, stocked, "hobit")
    assert body["search_mode"] == "fuzzy" and titles(body) == ["The Hobbit"]
    assert titles(search_for(client, stocked, "pyhton")) == ["Learning Python"]  # swapped letters
    assert titles(search_for(client, stocked, "tolkein"))[:2] == [
        "The Hobbit",
        "The Lord of the Rings",
    ]
    assert titles(search_for(client, stocked, "lerning pythn")) == ["Learning Python"]


def test_nonsense_finds_nothing_without_error(client, stocked):
    body = search_for(client, stocked, "zzzzqqqq")
    assert body["total"] == 0 and body["items"] == []


def test_fuzzy_results_respect_filters(client, stocked):
    fantasy = stocked["_categories"]["Fantasy"]
    assert search_for(client, stocked, "hobit", category_id=fantasy)["total"] == 1
    assert search_for(client, stocked, "hobit", available="false")["total"] == 0


# ------------------------------------- hostile input never causes an error

HOSTILE = [
    '"',
    "'",
    "*",
    '""',
    '"unclosed',
    "AND",
    "OR",
    "NOT",
    "NEAR(",
    "NEAR(a b)",
    "(",
    ")",
    "((()))",
    ":",
    "title:",
    "title : hobbit",
    "-",
    "--",
    "^",
    "a^b",
    "a+b",
    "{",
    "}",
    "[",
    "]",
    "\\",
    "%",
    "_",
    ";",
    "; DROP TABLE books; --",
    "' OR 1=1 --",
    'a" OR "b',
    "*:*",
    "isbn:*",
    "a AND",
    "OR OR OR",
    "\x00",
    "\n",
    "\t",
    "🙂",
    "कितab",
    "x" * 100,
    "a-b-c",
    "!!!???",
]


@pytest.mark.parametrize("hostile", HOSTILE)
def test_special_characters_never_cause_an_error(client, stocked, hostile):
    response = client.get(f"{API}/books", params={"q": hostile}, headers=stocked["_headers"])
    assert response.status_code == 200, (hostile, response.text)


def test_too_long_search_text_is_a_clean_422(client, stocked):
    response = client.get(f"{API}/books", params={"q": "x" * 101}, headers=stocked["_headers"])
    assert response.status_code == 422


def test_whitespace_only_search_lists_everything(client, stocked):
    assert search_for(client, stocked, "   ")["total"] == len(CATALOGUE)


def test_search_requires_login(client):
    assert client.get(f"{API}/books?q=hobbit").status_code == 401


# ------------------------------------------------ the index stays in step


def test_index_follows_create_update_and_delete(client, stocked, app, librarian, headers_for):
    h = headers_for(librarian)
    book_id = stocked["Cooking Basics"]
    client.patch(f"{API}/books/{book_id}", json={"title": "Baking Mastery"}, headers=h)
    assert titles(search_for(client, stocked, "baking")) == ["Baking Mastery"]
    assert search_for(client, stocked, "cooking")["total"] == 1  # category still "Cooking"
    created = client.post(
        f"{API}/books",
        json={
            "isbn": "9780000000099", "title": "Zebra Studies",
            "category_id": stocked["_categories"]["Fantasy"], "author_ids": [1],
        },
        headers=h,
    ).json()  # fmt: skip
    assert titles(search_for(client, stocked, "zebra")) == ["Zebra Studies"]
    client.delete(f"{API}/books/{created['id']}", headers=h)
    assert search_for(client, stocked, "zebra")["total"] == 0


def test_rebuild_index_matches_the_live_index(app, stocked):
    def snapshot(db):
        return db.execute(
            text("SELECT rowid, title, authors, isbn, category FROM books_fts ORDER BY rowid")
        ).all()

    with app.state.db.write_session() as db:
        before = snapshot(db)
        assert search.rebuild_index(db) == len(CATALOGUE)
        assert snapshot(db) == before
