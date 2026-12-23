"""Names and terms learned from corrections."""

import pytest

from transcriptor import terms


@pytest.mark.parametrize("before, after, language, expected", [
    ("We asked Doctor Yousef Connie about it.", "We asked Doctor Yousefkhani about it.", "en", ["Yousefkhani"]),
    ("the protein pee fifty three stops it", "the protein p53 stops it", "en", ["p53"]),
    ("data from chat gpt users", "data from ChatGPT users", "en", ["ChatGPT"]),
    ("then marry curry spoke", "then Marie Curie spoke", "en", ["Marie Curie"]),
    ("I saw ana and burt, yes", "I saw Anna, Bert, yes", "en", ["Anna", "Bert"]),
    ("he said their right", "he said they're right", "en", []),             # a plain mistake, not a name
    ("so it ends. than we go", "so it ends. Then we go", "en", []),         # a capital that only starts a sentence
    ("wir sehen das hause", "wir sehen das Haus", "de", []),                # German nouns all have capitals
    ("we met Paris in paris", "we met Paris in Paris", "en", []),           # nothing new
])
def test_what_a_correction_teaches(before, after, language, expected):
    assert terms.learned([before], [after], language) == expected


def test_only_changed_lines_count_and_lines_may_be_split():
    before = ["Hello Rome.", "We thank mister abadi.", "Bye."]
    after = ["Hello Rome.", "We thank", "mister Ebadi.", "Bye."]
    assert terms.learned(before, after, "en") == ["Ebadi"]
    assert terms.learned(before, before + ["Added by Hand here"], "en") == []


def test_the_list_keeps_what_was_typed_and_has_a_limit():
    assert terms.add("CRISPR,  Cas9", ["Ebadi", "crispr"]) == ("CRISPR, Cas9, Ebadi", ["Ebadi"])
    assert terms.add("CRISPR,  Cas9", ["cas9"]) == ("CRISPR,  Cas9", [])
    full = "x" * terms.MOST
    assert terms.add(full, ["Ebadi"]) == (full, [])


def test_saving_a_correction_remembers_the_name(window, media_dir):
    from transcriptor import core
    media = media_dir / "a.mp3"
    out = core.output_path(media, None, "txt")
    segs = [(0.0, 2.0, "We thank mister abadi."), (2.0, 4.0, "Good.")]
    out.write_text(core.render(segs, "txt"), encoding="utf-8")
    core.write_review(media, segs, None, None, {"file": media.name, "language": "en"}, [out])
    for learn, expected in ((False, ""), (True, "Ebadi")):
        window.cfg.learn_terms = learn
        assert window.review.open(media, [out]) is not False
        model = window.review.model
        model.setData(model.index(0, 1), "We thank mister Ebadi.")
        assert window.review.save()
        assert window.cfg.prompt == expected
        model.setData(model.index(0, 1), "We thank mister abadi.")
        window.review.save()
        window.review.close()
