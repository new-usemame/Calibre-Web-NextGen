"""Looking up a word from the web reader (#325)."""
from cps.services import dictionary


def _entry(kind, language, *definitions):
    return {"partOfSpeech": kind, "language": language,
            "definitions": [{"definition": d} for d in definitions]}


PAST_OF_GO = ('<style>.x{}</style><span class="form-of-definition">simple past of '
              '<span class="form-of-definition-link"><a href="/wiki/go#English">go</a></span></span>')
PAGES = {
    "went": {"nl": [_entry("Verb", "Dutch", "x")], "en": [_entry("Verb", "English", PAST_OF_GO)]},
    "go": {"en": [_entry("Noun", "English", "a turn"), _entry("Verb", "English", "to <b>move</b>")]},
    "haus": {"de": [_entry("Verb", "German", "dwell!")]},
    "Haus": {"de": [_entry("Noun", "German", "house")]},
}


def _look_up(monkeypatch, text, language):
    monkeypatch.setattr(dictionary, "_page", PAGES.get)
    answer = dictionary.look_up(text, language)
    return answer["word"], [(e["word"], e["meanings"]) for e in answer["entries"]]


def test_a_word_is_found_as_the_book_prints_it(monkeypatch):
    # Quoted, at the start of a sentence, and a form of another word.
    assert _look_up(monkeypatch, "\u201cWent,", "en-GB") == (
        "went", [("went", ["simple past of go"]), ("go", ["to move"])])
    assert _look_up(monkeypatch, "Haus", "de") == ("Haus", [("Haus", ["house"])])
    assert _look_up(monkeypatch, "zzqx", "en") == ("zzqx", [])
