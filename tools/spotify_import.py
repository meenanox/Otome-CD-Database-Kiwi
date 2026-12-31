"""Spotify album catalogues (data/JSONS/spotify/<franchise>.csv) → snapshot rows for build_db.py.

The CSVs come from a friend's Spotify backup scripts (HYPMIC SPOTIFY BACKUP,
PARADOX LIVE ARCHIVE): one row per track with album, release_date,
total_tracks, disc, track_no, title, artists, duration_s, album_id, track_id.
Only that catalogue is used. The backups' file lists, YouTube index and podcast
search results are not CD metadata.

<franchise>_recheck.csv is an optional later pass of the same search. Albums
it no longer lists are kept, with a note.

Checks (flags): the album must belong to the franchise (search results can drag
in other things), every track must be there once, all tracks must share one
release date, and the date must be plausible. Releases with a Drama Track /
Voice Drama part are typed Drama CD, the rest Music. Every release gets the
franchise's tag (All-Ages).
"""
import csv
import datetime
import os
import re

FRANCHISES = {
    "hypmic": {"series": "ヒプノシスマイク -Division Rap Battle-", "series_en": "Hypnosis Mic -Division Rap Battle-",
               "tag": "All-Ages", "belongs": re.compile(r"hypnosis\s*mic|ヒプノシスマイク|hypnosismic", re.I), "field": "artists"},
    "paralive": {"series": "Paradox Live", "series_en": "Paradox Live",
                 "tag": "All-Ages", "belongs": re.compile(r"paradox\s*live", re.I), "field": "album"},
}
DRAMA_RE = re.compile(r"drama|ドラマ", re.I)
CAST_RE = re.compile(r"([^;()（）]+?)\s*[(（]\s*CV\s*[.．:：]?\s*([^)）]+)[)）]")
JP_RE = re.compile(r"[぀-ヿ㐀-鿿]")


def load(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def cast_of(artists):
    """'朱雀野アレン(CV.梶原岳人); 燕夏準(CV.村瀬歩); 他' → [{'name': '梶原岳人', 'name_jp': …, 'character': '朱雀野アレン'}, …]"""
    out = []
    for part in (artists or "").split(";"):
        m = CAST_RE.search(part)
        if m:
            name = m.group(2).strip()
            if name and not any(v["name"] == name for v in out):
                out.append({"name": name, "name_jp": name, "character": m.group(1).strip()})
    return out


def albums(rows, franchise, recheck_ids=None, today=None):
    """Track rows → one dict per album with tracks, flags and notes (first-seen order)."""
    cfg = FRANCHISES[franchise]
    grouped = {}
    for r in rows:
        grouped.setdefault(r["album_id"], []).append(r)
    latest = ((today or datetime.date.today()) + datetime.timedelta(days=400)).isoformat()
    names = {}
    for tr in grouped.values():
        names.setdefault(tr[0]["album"].strip(), []).append(tr[0]["album_id"])
    out = []
    for aid, tr in grouped.items():
        first, flags, notes = tr[0], [], []
        if not any(cfg["belongs"].search(t[cfg["field"]] or "") for t in tr):
            flags.append("not_this_franchise")
        tr = sorted(tr, key=lambda t: (int(t["disc"] or 1), int(t["track_no"] or 0)))
        nos = [(int(t["disc"] or 1), int(t["track_no"] or 0)) for t in tr]
        total = int(first["total_tracks"] or 0)
        if len(set(nos)) != len(nos) or (total and len(tr) != total):
            flags.append("incomplete_tracklist")
            notes.append(f"Tracklist has {len(tr)} of {total} tracks")
        dates = {t["release_date"] for t in tr}
        d = first["release_date"] if len(dates) == 1 else None
        if len(dates) > 1:
            flags.append("mixed_dates")
        if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            d = None
        if not d:
            flags.append("bad_date")
        elif not "2005-01-01" <= d <= latest:
            flags.append("date_out_of_range")
        if recheck_ids is not None and aid not in recheck_ids:
            flags.append("not_in_recheck")
            notes.append("Not found in the later Spotify recheck: may have left Spotify")
        if len(names[first["album"].strip()]) > 1:
            flags.append("same_title")
            notes.append("Spotify has more than one release with this title (single / album / edition)")
        drama = [t for t in tr if DRAMA_RE.search(t["title"] or "")]
        cast = []
        for t in tr:
            for v in cast_of(t["artists"]):
                if not any(c["name"] == v["name"] for c in cast):
                    cast.append(v)
        out.append({"album_id": aid, "title": first["album"].strip(), "release_date": d, "flags": flags, "notes": notes,
                    "kind": "cd" if drama else "music", "cd_type": "Drama CD" if drama else "Music",
                    "cast": cast, "tracks": tr, "url": f"https://open.spotify.com/album/{aid}"})
    return out


def franchise_files(raw_dir):
    """{franchise: (catalogue.csv, recheck.csv or None)} for the files present."""
    d = os.path.join(raw_dir, "spotify")
    found = {}
    for key in FRANCHISES:
        main = os.path.join(d, f"{key}.csv")
        if os.path.isfile(main):
            rc = os.path.join(d, f"{key}_recheck.csv")
            found[key] = (main, rc if os.path.isfile(rc) else None)
    return found


def is_japanese(s):
    return bool(JP_RE.search(s or ""))
