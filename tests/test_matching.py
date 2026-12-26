"""Search finds a word however it is written, and marks and replaces exactly that."""

import pytest

from transcriptor import editing, history, library, matching


@pytest.mark.parametrize("text, query, found", [
    ("Meet at the Café, CAFE!", "cafe", ["Café", "CAFE"]),
    ("Meet at the cafe\u0301 now", "café", ["cafe\u0301"]),                  # the accent as a letter of its own
    ("این كتاب من است", "کتاب", ["كتاب"]),                                  # Arabic kaf, Persian kaf
    ("علي گفت", "علی", ["علي"]),
    ("من می\u200cروم", "میروم", ["می\u200cروم"]),                            # the half-space
    ("كِتَابٌ جديد", "کتاب", ["كِتَابٌ"]),                                          # vowel marks
    ("سال ۱۴۰۳ بود", "1403", ["۱۴۰۳"]),
    ("Straße 5", "strasse", ["Straße"]),
    ("don’t", "don't", ["don’t"]),
    ("ISTANBUL and istanbul", "Istanbul", ["ISTANBUL", "istanbul"]),
    ("한국어", "하", []),                                                      # part of a syllable is no match
    ("nothing here", "xyz", []), ("anything", " ", []), ("", "a", []),
])
def test_what_is_found(text, query, found):
    assert [text[a:b] for a, b in matching.spans(text, query)] == found


def test_whole_words():
    assert len(matching.spans("cat, category, Cat", "cat", whole_words=True)) == 2


def test_what_find_shows_is_what_is_replaced():
    assert editing.replace("علي و علی", "علی", "رضا") == ("رضا و رضا", 2)
    assert editing.replace("Café cafe", "Cafe", "bar") == ("bar bar", 2)
    assert editing.replace("Café Cafe", "Cafe", "bar", match_case=True) == ("Café bar", 1)
    assert editing.replace(r"a \1 b", r"\1", r"\2") == (r"a \2 b", 1)


def test_the_library_uses_it():
    assert "كتاب" in history.snippet("یک كتاب خوب", "کتاب")
    assert library.words("CAFÉ كتاب") == library.words("cafe کتاب")


def test_the_review_marks_them(qapp):
    from transcriptor import core
    from transcriptor.gui.review import ReviewModel
    model = ReviewModel(core.Transcript([(0.0, 1.0, "Un café"), (1.0, 2.0, "nothing")]))
    assert model.matches("cafe") == [0] and model.matches(" ") == []
