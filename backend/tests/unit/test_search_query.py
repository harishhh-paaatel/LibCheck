from app.services.search import build_match_query, tokens


def test_words_become_quoted_prefix_terms_joined_with_and():
    assert build_match_query("tolk ring") == '"tolk"* AND "ring"*'


def test_syntax_characters_are_stripped():
    assert build_match_query('"hello" OR *world* -x (y) a:b') == (
        '"hello"* AND "or"* AND "world"* AND "x"* AND "y"* AND "a"* AND "b"*'
    )


def test_operators_become_plain_quoted_words():
    # AND / OR / NOT / NEAR can never act as FTS operators: they are quoted like any word.
    assert build_match_query("NOT NEAR") == '"not"* AND "near"*'


def test_only_punctuation_means_no_query():
    assert build_match_query('"*()-:^') is None
    assert build_match_query("   ") is None


def test_isbn_with_hyphens_becomes_an_exact_isbn_query():
    assert build_match_query("978-0-14-312854-0") == 'isbn : "9780143128540"'
    assert build_match_query("0 306 40615 2") == 'isbn : "0306406152"'


def test_unicode_words_are_kept():
    assert tokens("Café déjà vu") == ["café", "déjà", "vu"]
