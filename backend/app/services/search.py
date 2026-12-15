"""Smart search: SQLite FTS5 first, a typo-tolerant fallback when FTS finds nothing.

How a search goes
1. The user's text is cleaned into plain word tokens. Every character that FTS5 treats
   as syntax (quotes, *, :, -, parentheses, AND/OR/NOT/NEAR ...) is thrown away, and each
   token is then wrapped in double quotes. So user input can never be read as FTS syntax
   and can never cause an error.
2. Each token gets a trailing * (prefix matching: "tolk" finds "Tolkien"). Tokens are
   ANDed. Results are ranked with bm25, with a title match worth more than an author
   match, which is worth more than a category match.
3. If FTS returns nothing, compare the words typed with the words in every title/author
   (difflib similarity) and return the books above a similarity threshold.
"""

import re
from difflib import SequenceMatcher

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models.catalogue import Author, Book, BookAuthor
from app.settings import Settings

_TOKEN = re.compile(r"\w+", re.UNICODE)
_ISBN = re.compile(r"\d{9}[\dX]|\d{13}")
# bm25 column weights, in the order of the FTS columns: title, authors, isbn, category
_WEIGHTS = "10.0, 5.0, 8.0, 2.0"


def tokens(user_text: str) -> list[str]:
    return [t.lower() for t in _TOKEN.findall(user_text)]


def build_match_query(user_text: str) -> str | None:
    """Safe FTS5 MATCH string, or None when the text holds no searchable word."""
    compact = re.sub(r"[\s-]", "", user_text).upper()
    if _ISBN.fullmatch(compact):  # "978-0-14-312854-0" -> exact ISBN lookup
        return f'isbn : "{compact}"'
    words = tokens(user_text)
    if not words:
        return None
    return " AND ".join(f'"{word}"*' for word in words)


# ----------------------------------------------------------------- index upkeep


def reindex_book(db: Session, book: Book) -> None:
    """Make the FTS row of one book match the books/authors/categories tables."""
    db.execute(text("DELETE FROM books_fts WHERE rowid = :id"), {"id": book.id})
    db.execute(
        text(
            "INSERT INTO books_fts (rowid, title, authors, isbn, category) "
            "VALUES (:id, :title, :authors, :isbn, :category)"
        ),
        {
            "id": book.id,
            "title": book.title,
            "authors": " ".join(a.name for a in book.authors),
            "isbn": book.isbn,
            "category": book.category.name,
        },
    )


def remove_from_index(db: Session, book_id: int) -> None:
    db.execute(text("DELETE FROM books_fts WHERE rowid = :id"), {"id": book_id})


def rebuild_index(db: Session) -> int:
    db.execute(text("DELETE FROM books_fts"))
    books = db.scalars(select(Book)).all()
    for book in books:
        reindex_book(db, book)
    return len(books)


# ---------------------------------------------------------------------- search


def fts_ranked_ids(db: Session, settings: Settings, user_text: str) -> list[int]:
    """Book ids, best match first. Empty list if nothing matches."""
    match = build_match_query(user_text)
    if match is None:
        return []
    rows = db.execute(
        text(
            "SELECT rowid FROM books_fts WHERE books_fts MATCH :q "
            f"ORDER BY bm25(books_fts, {_WEIGHTS}) LIMIT :n"
        ),
        {"q": match, "n": settings.search_max_candidates},
    )
    return [row[0] for row in rows]


def _words(value: str) -> set[str]:
    return set(tokens(value))


def fuzzy_ranked_ids(db: Session, settings: Settings, user_text: str) -> list[int]:
    """Typo tolerance. Score = average, over the typed words, of the best similarity
    (0..1) to any word in the book's title or authors. Fine for a library-sized
    catalogue (it reads titles and author names, not every row's full data)."""
    typed = tokens(user_text)
    if not typed:
        return []
    author_names: dict[int, list[str]] = {}
    for book_id, name in db.execute(
        select(BookAuthor.book_id, Author.name).join(Author, Author.id == BookAuthor.author_id)
    ):
        author_names.setdefault(book_id, []).append(name)

    scored: list[tuple[float, int]] = []
    for book_id, title in db.execute(select(Book.id, Book.title)):
        words = _words(title)
        for name in author_names.get(book_id, []):
            words |= _words(name)
        if not words:
            continue
        best = [max(SequenceMatcher(None, t, w).ratio() for w in words) for t in typed]
        score = sum(best) / len(best)
        if min(best) >= settings.fuzzy_min_score and score >= settings.fuzzy_min_score:
            scored.append((score, book_id))
    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    return [book_id for _, book_id in scored[: settings.fuzzy_max_results]]
