"""Rescan a CD's audio folder: merge files that appeared since the import into its tracklist.

The Player and the Transcription tab read the folder live, so a new file plays at once. The CD's
tracklist (``cds.tracks``), though, is metadata from the import, and it never changed by itself: a bonus
voice file dropped into the folder later stayed invisible on the card, in translations and in exports.

This adds such files to the tracklist, and also compares with the CD's own source page (e.g. its DLsite
entry) when one is known. The merge is append-only and never denies a file the page doesn't list:

- existing entries are never removed, reordered or renamed (appending keeps ``translations.tracks`` aligned);
- a file matches a track by title (ignoring the leading number, spacing and punctuation), or by its
  number alone when the file name has no title of its own ("05.mp3");
- anything left is added with the file name as its title and ``from_folder: True``, even when the source
  page doesn't list it;
- tracks the page lists but the stored tracklist lacks are added too (the page may have been updated).
"""
import os

from audio import transcribe
from core import db
from scanning import archives


def rescan(cd):
    """Merge the linked folder and the CD's source page into its tracklist.

    Returns {cd, added_files, added_page, already, files, page_ok, page_error, total}. The CD is written
    only when something was added."""
    audio_dir = archives.folder(cd.get("audio_dir"), unpack=True)
    if not audio_dir or not os.path.isdir(audio_dir):
        raise FileNotFoundError("Link this CD's audio folder first.")
    page, page_error = _page_tracks(cd)
    tracks = [dict(t) for t in cd.get("tracks") or []]
    added_page = _merge_page(tracks, page)
    files = [t for t in transcribe.scan(audio_dir) if not t.get("alt_mix")]
    added_files, already = _merge_files(tracks, files, audio_dir)
    if added_page or added_files:
        db.update_cd(cd["id"], {"tracks": tracks})
    return {"cd": db.get_cd(cd["id"]), "added_files": added_files, "added_page": added_page,
            "already": already, "files": len(files), "page_ok": page_error is None,
            "page_error": page_error, "total": len(tracks)}


# ------------------------------------------------------------------ the source page

def _page_tracks(cd):
    """([{no,title,duration}], error) for the CD's own source page. No page or a page that can't be read is
    not an error for the rescan: the folder side still runs."""
    url = (cd.get("source_url") or "").strip()
    if not url:
        return [], None
    try:
        from importers import source_for_url
        res = source_for_url(url).fetch_url(url)
    except Exception as e:      # offline, site changed, no importer for the stored link: folder only
        return [], f"{type(e).__name__}: {e}"
    releases = [r for r in res.get("releases") or [] if r]
    if len(releases) == 1:
        rec = releases[0]
    else:                       # a series page: only take the release this CD was imported as
        sid = str(cd.get("source_id") or "")
        rec = next((r for r in releases if str(r.get("source_id") or "") == sid), None)
        if rec is None:
            return [], None
    return [dict(t) for t in rec.get("tracks") or [] if str(t.get("title") or "").strip()], None


def _merge_page(tracks, page):
    """Append page tracks the stored tracklist doesn't have. Returns how many were added."""
    added = 0
    for pt in page:
        title = str(pt.get("title") or "").strip()
        if not title or _match(tracks, set(), title, pt.get("no")) is not None:
            continue
        tracks.append({"no": _next_no(tracks), "title": title, "duration": pt.get("duration") or None})
        added += 1
    return added


# ------------------------------------------------------------------ folder files

def _merge_files(tracks, files, audio_dir):
    """Append folder files no track describes. Returns (added, files already listed)."""
    used, added, already = set(), 0, 0
    for f in files:
        hit = _match(tracks, used, f["name"])
        if hit is not None:
            used.add(hit)
            already += 1
            continue
        full = os.path.join(audio_dir, f["path"])
        tracks.append({"no": _next_no(tracks),
                       "title": os.path.splitext(os.path.basename(f["name"]))[0],
                       "duration": _fmt_dur(transcribe.track_length(full)),
                       "from_folder": True})
        added += 1
    return added, already


def _match(tracks, used, name, no=None):
    """Index of the track this file name describes, or None. Exact title, then one title inside the other,
    then the bare number only when the file has no title of its own."""
    num, title = _key(name)
    key = db.norm(title)
    numbered = [(i, t) for i, t in enumerate(tracks) if i not in used]
    if key:
        for i, t in numbered:
            if db.norm(_key(t.get("title"))[1]) == key:
                return i
        if len(key) >= 3:
            best = None
            for i, t in numbered:
                other = db.norm(_key(t.get("title"))[1])
                if other and min(len(key), len(other)) >= 3 and (key in other or other in key):
                    # the closest length wins when two tracks both contain the name (e.g. a scene and its sequel)
                    if best is None or abs(len(other) - len(key)) < abs(len(_key(tracks[best].get("title"))[1]) - len(key)):
                        best = i
            if best is not None:
                return best
    if num is not None and not key:          # "05.mp3": nothing but the number to go on
        for i, t in numbered:
            if _track_no(t) == num:
                return i
    try:
        no = int(no) if no is not None else None
    except (TypeError, ValueError):
        no = None
    if no is not None:                       # page-side call: its own track number
        for i, t in numbered:
            if _track_no(t) == no:
                return i
    return None


def _key(name):
    """(number, title) of a file or track name; an empty key when there is nothing to go on."""
    k = transcribe._loose_key(str(name or ""))
    return k if k else (None, "")


def _track_no(track):
    try:
        return int(track.get("no"))
    except (TypeError, ValueError):
        return _key(track.get("title"))[0]


def _next_no(tracks):
    nums = [n for n in (_track_no(t) for t in tracks) if n is not None]
    return (max(nums) if nums else len(tracks)) + 1


def _fmt_dur(seconds):
    """3:46 / 1:02:03, the way the importers write a track length; None when the header can't be read."""
    if not seconds:
        return None
    total = int(round(seconds))
    h, rest = divmod(total, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"
