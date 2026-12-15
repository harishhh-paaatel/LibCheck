"""create books_fts (SQLite FTS5 search index)

Revision ID: 7a1c3f9d2b10
Revises: c6355e2b2498
Create Date: 2026-12-16
"""

from collections.abc import Sequence

from alembic import op

revision: str = "7a1c3f9d2b10"
down_revision: str | None = "c6355e2b2498"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # rowid = books.id. The service keeps this index in step with the books table inside
    # the same transaction. unicode61 + remove_diacritics: case/accent-insensitive words.
    # prefix='2 3' makes "pro*" style (prefix) matching fast.
    op.execute(
        """
        CREATE VIRTUAL TABLE books_fts USING fts5(
            title, authors, isbn, category,
            tokenize = 'unicode61 remove_diacritics 2',
            prefix = '2 3'
        )
        """
    )
    # Index the books that already exist.
    op.execute(
        """
        INSERT INTO books_fts (rowid, title, authors, isbn, category)
        SELECT b.id, b.title,
               COALESCE((SELECT group_concat(a.name, ' ')
                           FROM book_authors ba JOIN authors a ON a.id = ba.author_id
                          WHERE ba.book_id = b.id), ''),
               b.isbn, c.name
          FROM books b JOIN categories c ON c.id = b.category_id
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE books_fts")
