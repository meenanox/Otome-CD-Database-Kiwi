"""Every field of a CD in one place: what kind of value it holds, whose it is, and what people call it.

core/db.py makes its column lists from FIELDS and runs clean() on everything it saves, so a CD can't be stored with a
rating of 99 or a release date in month 13:

  - a field nobody knows, or a list where text belongs, is a mistake in the code: TypeError, always
  - a value that can't be true is a mistake in the data. check() raises ValueError with a sentence for people (what you
    type); clean() leaves such a field out and says so in the console (what a source, a phone or a file sends)

A new field of a CD is one line here and one column in db.py's SCHEMA (and ADDED_COLUMNS); tests/test_fields.py
compares the two. What the words of a type, an audience or a running time mean is core/facts.py's business.
"""
import math
import re
from datetime import date
from typing import Callable, NamedTuple

from core import facts

SOURCE, USER, APP = "source", "user", "app"


# ---------------------------------------------------------------- the kinds of value

def _exact(v):
    """Text kept to the letter: what you write yourself, and names of folders."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = str(v)                          # a barcode or a source's number
    if not isinstance(v, str):
        raise TypeError("must be text")
    return v


def _text(v):
    return _exact(v).strip() or None


def _name(v):
    return _exact(v) or None


# a full date may have more behind it: a weekday, a time
_DATE = re.compile(r"(\d{4})(?:\s*[-/.年]\s*(\d{1,2})(?:\s*[-/.月]\s*(\d{1,2})(?:日|(?!\d)).*|月?)|年?)", re.S)


def day(v):
    """"2019-05-22", "2019/5/22", "2019年5月22日" -> "2019-05-22". A source may only know the month ("2019-05") or the
    year ("2019"): that stays what it is."""
    v = _text(v)
    if v is None:
        return None
    m = _DATE.fullmatch(v)
    if not m:
        raise ValueError(f"“{v[:40]}” isn't a date. Write it as 2019-05-22, 2019-05 or 2019.")
    y, mo, d = (int(g) if g else None for g in m.groups())
    try:
        date(y, 1 if mo is None else mo, 1 if d is None else d)
    except ValueError:
        raise ValueError(f"“{v[:40]}” isn't a day that exists.") from None
    return "-".join([f"{y:04d}"] + [f"{n:02d}" for n in (mo, d) if n is not None])


def _number(v):
    if isinstance(v, str):
        v = v.strip().replace(",", ".")
        if not v:
            return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"“{v}” isn't a number.") from None
    if isinstance(v, bool) or not math.isfinite(n):
        raise ValueError(f"“{v}” isn't a number.")
    return n


def _stars(v):
    n = _number(v)
    if n is None:
        return 0
    if n != int(n) or not 0 <= n <= 5:
        raise ValueError("A rating is 1 to 5 stars, or 0 for none.")
    return int(n)


def _yes(v):
    if v == "":
        return False
    if v not in (0, 1):                     # True and False are 1 and 0; the text "false" would count as yes
        raise ValueError("must be yes or no.")
    return bool(v)


def _known_yes(v):
    """Yes or not known: a source that doesn't say it isn't saying no."""
    return _yes(v) or None


def _texts(v):
    """A list of words; blanks and repeats go."""
    if not isinstance(v, (list, tuple)):
        raise TypeError("must be a list")
    return list(dict.fromkeys(t for t in map(_text, (x for x in v if x is not None)) if t))


def _rows(v):
    if not isinstance(v, (list, tuple)) or not all(isinstance(r, dict) for r in v):
        raise TypeError("must be a list of {name: value}")
    return list(v)


def _map(v):
    if not isinstance(v, dict):
        raise TypeError("must be {name: value}")
    return v


def _audience(v):
    v = _text(v)
    if v and not facts.audience_of(v):
        raise ValueError("The audience is All-Ages or Adult.")
    return v and facts.audience_of(v)


# ---------------------------------------------------------------- the fields

class Field(NamedTuple):
    whose: str              # SOURCE: an import may change it (unless you edited it) · USER: only you · APP: only the app
    read: Callable          # the value as it is stored; ValueError: can't be true, TypeError: a mistake in the code
    label: str
    empty: type = None      # nothing is stored as an empty one of these; without it as None


FIELDS = {
    "title": Field(SOURCE, _text, "Title"),
    "title_jp": Field(SOURCE, _text, "Japanese title"),
    "title_romaji": Field(SOURCE, _text, "Romaji title"),
    "release_date": Field(SOURCE, day, "Release date"),
    "catalog_no": Field(SOURCE, _text, "Catalogue no."),
    "jan": Field(SOURCE, _text, "JAN"),
    "label": Field(SOURCE, _text, "Label"),
    "series": Field(SOURCE, _text, "Series"),
    "series_jp": Field(SOURCE, _text, "Series (Japanese)"),
    "series_order": Field(SOURCE, _number, "Series order"),
    "cd_type": Field(SOURCE, _text, "Type"),                    # facts.tidy() makes it one of facts.KINDS
    "audience": Field(SOURCE, _audience, "Audience"),
    "scenario": Field(SOURCE, _text, "Scenario"),
    "illustrator": Field(SOURCE, _text, "Illustrator"),
    "synopsis": Field(SOURCE, _exact, "Story"),
    "characters": Field(SOURCE, _exact, "Characters"),
    "tracks": Field(SOURCE, _rows, "Tracklist", list),            # {no, title, duration}
    "bonuses": Field(SOURCE, _rows, "Bonuses", list),             # {store, items: [text]}
    "links": Field(SOURCE, _rows, "Links", list),                 # {label, url, note}
    "cover_url": Field(SOURCE, _text, "Cover address"),
    "source_url": Field(SOURCE, _text, "Source page"),
    "runtime": Field(SOURCE, _text, "Runtime"),                 # facts.tidy() makes runtime_s from it
    "genres": Field(SOURCE, _texts, "Genre", list),
    "original_work": Field(SOURCE, _text, "Based on"),
    "original_author": Field(SOURCE, _text, "Original author"),
    "dummy_head": Field(SOURCE, _known_yes, "Dummy-head mic"),
    "credits": Field(SOURCE, _rows, "Other credits", list),       # {role, name}

    "owned": Field(USER, _yes, "In my collection", bool),
    "favorite": Field(USER, _yes, "Favourite", bool),
    "formats": Field(USER, _texts, "Formats", list),
    "rating": Field(USER, _stars, "Rating", int),
    "notes": Field(USER, _exact, "Notes", str),
    "title_en": Field(USER, _text, "English title"),
    "translations": Field(USER, _map, "Translations", dict),
    "audio_dir": Field(USER, _name, "Audio folder"),
    "glossary": Field(USER, _exact, "Glossary"),                # 日本語=English, one per line
    "tone_notes": Field(USER, _exact, "Voice notes"),           # how each speaker talks
    "whisper_prompt": Field(USER, _exact, "Names for Whisper"),
    "subseries": Field(USER, _text, "Season"),

    "source": Field(APP, _text, "Source"),
    "source_id": Field(APP, _name, "Source entry"),
    "source_checked": Field(APP, _text, "Checked"),
    "cover_path": Field(APP, _name, "Cover"),
    "local_path": Field(APP, _name, "Linked folder"),
}
# saved with a CD, in tables of their own; None leaves them as they are, [] takes them away
RELATIONS = {
    "voice_actors": Field(SOURCE, _rows, "Voice actors"),       # {name, name_jp, character, credited_as}
    "tags": Field(SOURCE, _texts, "Tags"),
    "genre_tags": Field(SOURCE, _rows, "Genre tags"),           # {key, name_jp, name_en}
}
# columns only core/db.py writes. In a CD you got from the library and hand back they are passed over, like what is
# made when a CD is read
KEPT_BY_DB = ("id", "hidden", "edited", "runtime_s", "added_at", "updated_at")
MADE_ON_READING = ("length_s", "tag_items", "title_reading", "series_reading", "label_reading")

LABELS = {name: f.label for name, f in {**FIELDS, **RELATIONS}.items()}


def of(*whose):
    """The names of the fields that belong to these, in order."""
    return tuple(name for name, f in FIELDS.items() if f.whose in whose)


JSON = tuple(name for name, f in FIELDS.items() if f.empty in (list, dict))


def _clean(data, wrong, broken=None):
    out = {}
    for name, value in data.items():
        if name in KEPT_BY_DB or name in MADE_ON_READING:
            continue
        field = FIELDS.get(name) or RELATIONS.get(name)
        if not field:
            raise TypeError(f"A CD has no field “{name}”.")
        try:
            out[name] = field.read(value) if value is not None else field.empty and field.empty()
        except TypeError as e:
            if not broken:
                raise TypeError(f"{LABELS[name]} ({name}) {e}") from None
            broken(name, str(e))
        except ValueError as e:
            wrong(name, str(e))
    if "title" in out and not out["title"]:
        del out["title"]
        wrong("title", "A title is required.")
    return out


def _tell(name, why):
    print(f"[library ] {LABELS[name]} not saved: {why}")


def check(data):
    """What you typed, as the library stores it. ValueError with a sentence for you when a value can't be true."""
    def wrong(name, why):
        raise ValueError(why if why.startswith(("A ", "The ")) else f"{LABELS[name]}: {why}")
    return _clean(data, wrong)


def clean(data):
    """The same for everything that is saved: a value that can't be true is left out, and the console says so."""
    return _clean(data, _tell)


def known(record):
    """The part of a source's record that the library keeps. Records also carry prices, picture files and the like."""
    return {k: v for k, v in record.items() if k in FIELDS or k in RELATIONS}


def record(rec, tell=False):
    """A source's record as the library would store it, with the rest of the record as it came. A source's mistakes,
    of either sort, only cost it that field."""
    say = _tell if tell else lambda name, why: None
    mine = known(rec)
    return facts.tidy({**{k: v for k, v in rec.items() if k not in mine}, **_clean(mine, say, say)})
