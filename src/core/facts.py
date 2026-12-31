"""What a CD is, as real values: the audience it is for, the kind of recording, and how long it runs.

Sources and people write these in many ways ("Situation CD [R18]", "Bonus CD", a tag "18+", "約64分"). tidy() turns any
record or edit into the few values the library keeps, and core/db.py runs it on everything it saves:

  audience    "All-Ages", "Adult" or None
  cd_type     one of KINDS or None
  runtime     the length as it was written, e.g. "63:52 / ~62:00" (two discs)
  runtime_s   the same in seconds: what sorting, filters and comparisons use

Words that can't be placed aren't thrown away: they become a tag.
"""
import re
import unicodedata
from functools import lru_cache

AUDIENCES = ("All-Ages", "Adult")
TOKUTEN, MUSIC = "Tokuten (特典)", "Music"
# static/app.js has the same list for its menus (CD_TYPES; tests/test_facts.py compares the two)
KINDS = ("Situation CD", "Drama CD", "Character CD", "Reading CD", "Radio / Talk CD", MUSIC, TOKUTEN, "Other")

_ADULT = r"r-?18\+?|18\+|18禁|adults?(?:[ -]only)?|成人向け?|成人|大人|18歳以上(?:推奨)?"
_ALL_AGES = r"all[ -]?ages?|全年齢(?:対象|向け?)?|sfw"
_IS_ADULT, _IS_ALL_AGES = re.compile(_ADULT, re.I), re.compile(_ALL_AGES, re.I)
_MARK = re.compile(rf"(?<![a-z0-9])(?:(?P<adult>{_ADULT})|(?P<all>{_ALL_AGES}))(?![a-z0-9])", re.I)

# read from the top: a "ドラマCD (特典)" is a store bonus first, a "Situation Drama CD" a situation CD
_KIND_WORDS = (
    (TOKUTEN, r"tokuten|特典|bonus"),
    ("Situation CD", r"situation|シチュ|シチュエーション"),
    ("Character CD", r"character|キャラ"),
    ("Drama CD", r"drama|ドラマ|\bbl ?cds?\b"),
    ("Reading CD", r"reading|recitation|朗読|audio ?book|オーディオブック"),
    ("Radio / Talk CD", r"radio|talk|ラジオ|トーク"),
    (MUSIC, r"music|songs?\b|音楽|サントラ|soundtrack|album|single|\bost\b"),
)
_KIND_WORDS = tuple((kind, re.compile(words, re.I)) for kind, words in _KIND_WORDS)
_BL = re.compile(r"\bbl(?=\b| ?cd)|ボーイズ ?ラブ|boys'? ?love", re.I)
_KIND_KEYS = {k.casefold(): k for k in KINDS}


def _plain(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(text or ""))).strip()


def audience_of(word):
    """"R18" -> "Adult", "全年齢" -> "All-Ages"; None for a word that says nothing about it."""
    word = _plain(word)
    return "Adult" if _IS_ADULT.fullmatch(word) else "All-Ages" if _IS_ALL_AGES.fullmatch(word) else None


def strictest(audiences):
    """Adult when any of them is; None when nothing is known."""
    have = set(audiences)
    return next((a for a in ("Adult", "All-Ages") if a in have), None)


def kind_of(text):
    """(kind or None, audience or None, [words to keep as tags]) for a type as someone wrote it."""
    text = _plain(text)
    if text.casefold() in _KIND_KEYS:
        return _KIND_KEYS[text.casefold()], None, []
    marks = {"Adult" if m["adult"] else "All-Ages" for m in _MARK.finditer(text)}
    rest = re.sub(r"[(\[【]\s*[)\]】]", " ", _MARK.sub(" ", text))
    rest = re.sub(r"\s+", " ", rest).strip(" -–/,、・·|")
    tags = ["BL"] if _BL.search(rest) else []
    kind = next((k for k, words in _KIND_WORDS if words.search(rest)), None)
    if not kind and rest and not _BL.fullmatch(rest):
        tags.append(rest)
    return kind, strictest(marks), tags


# ---------------------------------------------------------------- length

_CLOCK = re.compile(r"(?<![\d:])(\d{1,3}):([0-5]\d)(?::([0-5]\d))?(?![\d:])")
_HOURS, _MINUTES, _SECONDS = r"h(?:ours?|rs?)?\.?|時間", r"m(?:in(?:ute)?s?)?\.?|分", r"s(?:ec(?:ond)?s?)?\.?|秒"
_UNITS = re.compile(rf"(?<![\d.])(?:(\d{{1,2}})\s*(?:{_HOURS})(?![a-z]))?\s*(?:(\d{{1,4}})\s*(?:(?:{_MINUTES})(?![a-z])|(?(1)(?=\s*$)|(?!))))?"
                    rf"\s*(?:(\d{{1,2}})\s*(?:{_SECONDS})(?![a-z]))?", re.I)
_LONGEST = 100 * 3600


@lru_cache(maxsize=20000)
def seconds(text):
    """"64:12", "1:04:12", "64 min", "約64分", "1時間4分" -> seconds. The discs of a set ("63:52 / ~62:00", also after a
    disc count) are added up, unless the total is written next to them. A bare number is minutes. None = no length."""
    text = _plain(text)
    if re.fullmatch(r"\d{1,4}", text):
        total = int(text) * 60
    else:
        parts = []
        for m in _CLOCK.finditer(text):
            a, b, c = m.groups()
            parts.append(int(a) * 3600 + int(b) * 60 + int(c) if c else int(a) * 60 + int(b))
        if not parts:
            for m in _UNITS.finditer(text):
                if any(m.groups()):
                    h, mi, s = (int(g or 0) for g in m.groups())
                    parts.append(h * 3600 + mi * 60 + s)
        total = sum(parts)
        if len(parts) > 2 and abs(2 * max(parts) - total) <= 60:        # one of them is the sum of the others
            total = max(parts)
    return total if 0 < total <= _LONGEST else None


def length(cd):
    """A CD's length in seconds: the one written down, else the tracklist added up when every track has a time."""
    if cd.get("runtime_s"):
        return cd["runtime_s"]
    if cd.get("runtime") and seconds(cd["runtime"]):
        return seconds(cd["runtime"])
    times = [seconds(t.get("duration")) for t in cd.get("tracks") or () if isinstance(t, dict)]
    return sum(times) if times and all(times) else None


# ---------------------------------------------------------------- a whole record

def tidy(data):
    """A copy of a record, or of the fields of an edit, with audience, cd_type and runtime_s as real values. What is
    missing from an edit stays missing. An audience you give wins over one found in the tags or the type; ValueError
    when it is neither. Tags found in an edit that has none of its own come back as "add_tags"."""
    data = dict(data)
    data.pop("runtime_s", None)         # only ever made from runtime
    add, found = [], []
    if "cd_type" in data:
        data["cd_type"], mark, add = kind_of(data["cd_type"])
        found.append(mark)
    if data.get("tags") is not None:
        tags = [t.strip() for t in data["tags"] if isinstance(t, str) and t.strip()]
        found += [audience_of(t) for t in tags]
        tags = [t for t in tags if not audience_of(t)]
        if data.get("cd_type", "?") in (None, MUSIC) and any(t.casefold() == "music" for t in tags):
            data["cd_type"], tags = MUSIC, [t for t in tags if t.casefold() != "music"]
        have = {t.casefold() for t in tags}
        data["tags"] = tags + [t for t in add if t.casefold() not in have]
    elif add:
        data["add_tags"] = add
    said = data.get("audience")
    if said not in (None, ""):
        data["audience"] = audience_of(said)
        if not data["audience"]:
            raise ValueError("The audience is All-Ages or Adult.")
    elif strictest(found):
        data["audience"] = strictest(found)
    elif "audience" in data:
        data["audience"] = None
    if "runtime" in data:
        data["runtime"] = _plain(data["runtime"]) or None
        data["runtime_s"] = seconds(data["runtime"])
    return data
