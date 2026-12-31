"""VNDB lookups for the Tokuten tab: find a game, then read its releases.

Uses VNDB's public HTTPS API (api.vndb.org/kana, no key). Game tokuten drama CDs
come with pre-orders and limited editions, so for a chosen game this returns:
  * the game (titles, release date, cover, developer),
  * its official website (from the releases' / game's external links),
  * every release (edition) with its notes, plus the note lines that talk about
    bonuses (特典, limited edition, drama CD…) so they can be offered as
    suggestions. Nothing is saved here.
It also lists a game's characters (names, spellings, genders, voice actors) for the
translator's vocabulary, see characters().
"""
import json
import os
import re

import requests

from importers.base import USER_AGENT

API = "https://api.vndb.org/kana"
ID_RE = re.compile(r"^\s*(?:https?://)?(?:www\.)?(?:vndb\.org/)?(v\d+)\s*/?\s*$", re.I)
BONUS_RE = re.compile(r"特典|ドラマ|限定|初回|予約|店舗|bonus|drama|limited|pre-?order|first[- ]press|store", re.I)
FORMAT_CODES = re.compile(r"\[(?:/?(?:spoiler|b|i|u|quote|raw|code))\]", re.I)
URL_CODE = re.compile(r"\[url=[^\]]*\](.*?)\[/url\]", re.I | re.S)

VN_FIELDS = "id,title,alttitle,released,image.url,image.thumbnail,image.sexual,developers.name,extlinks.url,extlinks.name,extlinks.label"
RELEASE_FIELDS = ("id,title,alttitle,released,notes,catalog,gtin,official,platforms,"
                  "languages.lang,languages.main,producers.name,producers.publisher,"
                  "extlinks.url,extlinks.name,extlinks.label")


class VndbError(Exception):
    pass


def _post(endpoint, body, page=False):
    """The results of one query; with page=True, (results, more) so callers can page on."""
    body = dict(body, **{"results": body.get("results", 25)})
    try:
        r = requests.post(f"{API}/{endpoint}", json=body, timeout=20, headers={"User-Agent": USER_AGENT})
    except requests.RequestException as e:
        raise VndbError(f"Couldn't reach VNDB: {e}") from e
    if r.status_code == 429:
        raise VndbError("VNDB is rate-limiting this PC — wait a minute and try again.")
    if r.status_code >= 400:
        raise VndbError(f"VNDB answered {r.status_code}: {r.text.strip()[:200]}")
    try:
        data = r.json()
    except ValueError as e:
        raise VndbError("VNDB sent something that isn't JSON.") from e
    results = data.get("results") or []
    return (results, bool(data.get("more"))) if page else results


def clean_notes(text):
    """VNDB notes use BBCode-ish codes; keep the words."""
    text = URL_CODE.sub(r"\1", text or "")
    return FORMAT_CODES.sub("", text).strip()


def bonus_hints(notes):
    """Lines of a release's notes that mention bonuses, longest tidy form first-come order."""
    out = []
    for line in re.split(r"[\r\n]+", clean_notes(notes)):
        line = line.strip(" -*・")
        if line and BONUS_RE.search(line) and line not in out:
            out.append(line)
    return out


def website(links):
    """The official-website entry of an extlinks list, or ''."""
    for link in links or []:
        label = (link.get("label") or "").lower()
        if link.get("name") == "website" or "official" in label:
            return link.get("url") or ""
    return ""


def summary(vn):
    img = vn.get("image") or {}
    return {
        "vndb_id": vn["id"],
        "title": vn.get("title") or "",
        "title_jp": vn.get("alttitle") or "",
        "released": vn.get("released") if re.match(r"^\d{4}-\d\d-\d\d$", vn.get("released") or "") else "",
        "image": img.get("thumbnail") or img.get("url") or "",
        "image_full": img.get("url") or "",       # the full-size cover, kept (shrunk) on this PC
        "nsfw": (img.get("sexual") or 0) >= 1,
        "developer": ", ".join(d.get("name") or "" for d in vn.get("developers") or [] if d.get("name")),
        "official_url": website(vn.get("extlinks")),
    }


def search(query):
    """Games matching a title, or the one named by a VNDB id / vndb.org link."""
    query = (query or "").strip()
    if not query:
        raise VndbError("Type a game title to search for.")
    m = ID_RE.match(query)
    flt = ["id", "=", m.group(1).lower()] if m else ["search", "=", query]
    rows = _post("vn", {"filters": flt, "fields": VN_FIELDS, "sort": "searchrank" if not m else "id", "results": 15})
    return [summary(v) for v in rows]


def _release(r):
    langs = r.get("languages") or []
    main = next((l.get("lang") for l in langs if l.get("main")), None)
    publishers = [p["name"] for p in r.get("producers") or [] if p.get("publisher") and p.get("name")]
    return {
        "id": r["id"], "title": r.get("title") or "", "title_jp": r.get("alttitle") or "",
        "released": r.get("released") if re.match(r"^\d{4}-\d\d-\d\d$", r.get("released") or "") else "",
        "japanese": main == "ja", "official": bool(r.get("official")),
        "platforms": r.get("platforms") or [], "catalog": r.get("catalog") or "", "jan": r.get("gtin") or "",
        "publisher": ", ".join(publishers), "notes": clean_notes(r.get("notes")),
        "hints": bonus_hints(r.get("notes")), "official_url": website(r.get("extlinks")),
    }


def game(vndb_id):
    """The game plus its releases (oldest first); official_url prefers a Japanese official release's site."""
    m = ID_RE.match(vndb_id or "")
    if not m:
        raise VndbError("That isn't a VNDB game id (like v1234).")
    vid = m.group(1).lower()
    vns = _post("vn", {"filters": ["id", "=", vid], "fields": VN_FIELDS, "results": 1})
    if not vns:
        raise VndbError(f"VNDB has no game {vid}.")
    out = summary(vns[0])
    rels = [_release(r) for r in _post("release", {"filters": ["vn", "=", ["id", "=", vid]], "fields": RELEASE_FIELDS,
                                                    "sort": "released", "results": 100})]
    rels.sort(key=lambda r: (not r["japanese"], r["released"] or "9999"))
    out["releases"] = rels
    out["official_url"] = (next((r["official_url"] for r in rels if r["japanese"] and r["official"] and r["official_url"]), "")
                           or next((r["official_url"] for r in rels if r["official_url"]), "") or out["official_url"])
    return out


ROLE_ORDER = {"main": 0, "primary": 1, "side": 2, "appears": 3}
GENDERS = {"m": "male", "f": "female", "o": "non-binary", "a": "ambiguous", "b": "both", "n": "sexless"}


def _gender(c):
    """The non-spoiler gender (falling back to the apparent sex), as a word, or ''."""
    for field in ("gender", "sex"):
        pair = c.get(field) or []
        if pair and pair[0]:
            return GENDERS.get(pair[0], "")
    return ""


def characters(vndb_id):
    """A game's characters, protagonist and leads first: name (romaji, VNDB's family-first order), original
    (Japanese spelling), aliases, gender, role and the voice actors credited for them. Characters VNDB marks
    as a major spoiler for this game are left out."""
    m = ID_RE.match(vndb_id or "")
    if not m:
        raise VndbError("That isn't a VNDB game id (like v1234).")
    vid = m.group(1).lower()
    rows, page = [], 1
    while page <= 10:
        got, more = _post("character", {"filters": ["vn", "=", ["id", "=", vid]], "results": 100, "page": page,
                                         "fields": "id,name,original,aliases,gender,sex,vns.id,vns.role,vns.spoiler"},
                          page=True)
        rows += got
        if not more:
            break
        page += 1
    cast = {}
    for v in _post("vn", {"filters": ["id", "=", vid], "fields": "va.character.id,va.staff.name,va.staff.original",
                          "results": 1}):
        for va in v.get("va") or []:
            cid, staff = (va.get("character") or {}).get("id"), va.get("staff") or {}
            if cid and staff.get("name"):
                who = {"name": staff["name"], "original": staff.get("original") or ""}
                if who not in cast.setdefault(cid, []):
                    cast[cid].append(who)
    out = []
    for c in rows:
        mine = [x for x in c.get("vns") or [] if x.get("id") == vid]
        if not mine or min(x.get("spoiler") or 0 for x in mine) >= 2:
            continue
        role = min((x.get("role") or "appears" for x in mine), key=lambda r: ROLE_ORDER.get(r, 9))
        out.append({"id": c["id"], "name": c.get("name") or "", "original": c.get("original") or "",
                    "aliases": [a for a in c.get("aliases") or [] if a], "gender": _gender(c), "role": role,
                    "voices": cast.get(c["id"], [])})
    out.sort(key=lambda c: ROLE_ORDER.get(c["role"], 9))
    return out


SPOILER_BLOCK = re.compile(r"\[spoiler\].*?\[/spoiler\]", re.I | re.S)


def story(vndb_id):
    """The game's story as VNDB tells it: {title, title_jp, description, tags}. Spoiler blocks are cut out of the
    description, and only tags VNDB doesn't mark as spoilers are kept (best-rated first)."""
    m = ID_RE.match(vndb_id or "")
    if not m:
        raise VndbError("That isn't a VNDB game id (like v1234).")
    vid = m.group(1).lower()
    rows = _post("vn", {"filters": ["id", "=", vid], "results": 1,
                        "fields": "id,title,alttitle,description,tags.name,tags.rating,tags.spoiler"})
    if not rows:
        raise VndbError(f"VNDB has no game {vid}.")
    vn = rows[0]
    desc = clean_notes(SPOILER_BLOCK.sub("", vn.get("description") or ""))
    desc = re.sub(r"\n?\[From [^\]]*\]\s*$", "", desc, flags=re.I).strip()
    tags = sorted((t for t in vn.get("tags") or [] if not t.get("spoiler") and t.get("name")),
                  key=lambda t: -(t.get("rating") or 0))
    return {"title": vn.get("title") or "", "title_jp": vn.get("alttitle") or "", "description": desc,
            "tags": [t["name"] for t in tags[:15]]}


def _cache_path(vid):
    from core import db
    return os.path.join(db.DATA_DIR, "vndb", f"{vid}.json")


def parse_id(text):
    """'v17', '17' or a vndb.org link -> 'v17'; '' when it isn't one."""
    text = (text or "").strip()
    if re.fullmatch(r"\d+", text):
        text = "v" + text
    m = ID_RE.match(text)
    return m.group(1).lower() if m else ""


def cached(vndb_id):
    """The saved info for a game, or None when it hasn't been pulled yet (never touches the network)."""
    try:
        with open(_cache_path(vndb_id), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def info(vndb_id, refresh=False):
    """{story, characters} for a game, kept on disk so transcribing and vocab mining work offline after the first
    lookup. Raises VndbError when it isn't cached and VNDB can't be reached."""
    m = ID_RE.match(vndb_id or "")
    if not m:
        raise VndbError("That isn't a VNDB game id (like v1234).")
    vid = m.group(1).lower()
    path = _cache_path(vid)
    if not refresh:
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    data = {"story": story(vid), "characters": characters(vid)}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
    except OSError:
        pass
    return data
