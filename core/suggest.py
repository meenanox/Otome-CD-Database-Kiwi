"""Suggest similar CDs: score the library against what the user said they liked about a CD.

The questionnaire sends the chosen cast, themes, tags, length and setting answers; every skipped
question is simply absent, so it adds nothing. Each match is returned with the reasons that earned it.
"""
from core import db

W_CV, W_THEME, W_TAG, W_SERIES, W_SOURCE, W_TYPE, W_LENGTH = 3, 2, 2, 2, 2, 1, 1
LOW_RATING = 2          # CDs rated this or lower are pushed down
LENGTH_BAND = 0.25      # "similar" means within this fraction of the CD's runtime
LIMIT = 3


def minutes(runtime):
    """"64:12" -> 64.2, "1:02:30" -> 62.5, anything else -> None."""
    parts = (runtime or "").strip().split(":")
    if len(parts) not in (2, 3) or not all(p.isdigit() for p in parts):
        return None
    h, m, s = ([0] + [int(p) for p in parts])[-3:]
    return h * 60 + m + s / 60


def _low(s):
    return (s or "").strip().casefold()


def _cast(cd):
    return {v["id"]: v["name"] for v in cd.get("voice_actors") or []}


def _themes(cd):
    """Genre names and genre-kind tags, so a DLsite id and its plain-text twin both count."""
    names = {_low(g): g for g in cd.get("genres") or []}
    for t in cd.get("tag_items") or []:
        if t.get("kind") == "genre":
            names.setdefault(_low(t.get("name_en") or t["name"]), t.get("name_en") or t["name"])
    return names


def _tags(cd):
    return {_low(t): t for t in cd.get("tags") or []}


def options(cd):
    """What the questionnaire can offer for this CD: its cast, themes and tags."""
    flag = {"dummy_head": "Dummy head"} if cd.get("dummy_head") else {}
    return {"cast": [{"id": i, "name": n} for i, n in _cast(cd).items()],
            "themes": sorted(_themes(cd).values(), key=str.casefold),
            "tags": sorted(set(_tags(cd).values()) | set(flag.values()), key=str.casefold),
            "minutes": minutes(cd.get("runtime"))}


def score(base, cd, ans):
    """(points, reasons) for one candidate against the base CD and the answers."""
    pts, why = 0, []
    cast = _cast(cd)
    hit = [cast[i] for i in ans.get("cast") or [] if i in cast]
    if hit:
        pts += W_CV * len(hit)
        why.append("Same CV: " + ", ".join(hit))
    themes = _themes(cd)
    hit = [themes[k] for k in (_low(x) for x in ans.get("themes") or []) if k in themes]
    if hit:
        pts += W_THEME * len(hit)
        why.append("Theme: " + ", ".join(hit))
    tags = _tags(cd)
    if cd.get("dummy_head"):
        tags.setdefault("dummy head", "Dummy head")
    hit = [tags[k] for k in (_low(x) for x in ans.get("tags") or []) if k in tags]
    if hit:
        pts += W_TAG * len(hit)
        why.append("Tag: " + ", ".join(hit))
    for pick in ans.get("setting") or []:
        if pick == "series" and _low(base.get("series")) and _low(cd.get("series")) == _low(base.get("series")):
            pts += W_SERIES
            why.append("Same series")
        elif pick == "source" and _low(base.get("original_work")) and _low(cd.get("original_work")) == _low(base.get("original_work")):
            pts += W_SOURCE
            why.append("Same source: " + cd["original_work"])
        elif pick == "type" and _low(base.get("cd_type")) and _low(cd.get("cd_type")) == _low(base.get("cd_type")):
            pts += W_TYPE
            why.append("Same type: " + cd["cd_type"])
    want, mine, theirs = ans.get("length"), minutes(base.get("runtime")), minutes(cd.get("runtime"))
    if want in ("shorter", "similar", "longer") and mine and theirs:
        r = theirs / mine
        if (want == "similar" and abs(r - 1) <= LENGTH_BAND) or (want == "shorter" and r < 1 - LENGTH_BAND) \
                or (want == "longer" and r > 1 + LENGTH_BAND):
            pts += W_LENGTH
            why.append(f"{'Similar length' if want == 'similar' else want.capitalize()} ({round(theirs)} min)")
    if pts and 0 < (cd.get("rating") or 0) <= LOW_RATING:
        pts -= 1
    return pts, why


def suggest(cd_id, ans, include_unowned=True, cds=None):
    """Up to three matches, best first, avoiding a repeat of the same series where there is a choice."""
    cds = db.list_cds() if cds is None else cds
    base = next((c for c in cds if c["id"] == cd_id), None)
    if not base:
        return None
    scored = []
    for c in cds:
        if c["id"] == cd_id or (not include_unowned and not c.get("owned")):
            continue
        pts, why = score(base, c, ans)
        if pts > 0:
            scored.append((pts, why, c))
    scored.sort(key=lambda x: (-x[0], _low(x[2]["title"])))
    picked, series = [], set()
    for item in scored:
        key = _low(item[2].get("series"))
        if len(picked) < LIMIT and not (key and key in series):
            picked.append(item)
            series.add(key)
    for item in scored:
        if len(picked) < LIMIT and item not in picked:
            picked.append(item)
    return [{"id": c["id"], "title": c["title"], "owned": c["owned"], "cover": c.get("cover_path"),
             "cover_url": c.get("cover_url"), "runtime": c.get("runtime"), "cast": [v["name"] for v in c.get("voice_actors") or []][:3],
             "points": pts, "why": why} for pts, why, c in picked]
