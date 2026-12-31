r"""Fill in a CD's series when the source it was matched to doesn't give one.

Only CDs with no series are touched. Tried in order:
1. Another catalog's entry for the same CD that names a series: HIBIKIFORUM lists 花の嫁入り without one,
   Stella Player has 花の嫁入りシリーズ. Titles are compared without what shops add to them (「／河村眞人」,
   【ステラワース限定版】, (CV：…)), so editions and sites line up. A series a site gives beats one grouped
   from HIBIKIFORUM titles (hibiki.title_series: Pandemonium volume 1–3 share a name and a label).
2. The CD's folder: the nearest folder above it whose name the title starts with
   (…\パンデモニウム\パンデモニウム volume1 …\). Folders naming one volume, generic folders and the
   Main Collection folders themselves are skipped.

Runs when metadata is applied and when folder imports (Main Collection, Scan folder) add CDs.

Maintenance → Fix series (fix_series_plan / fix_series_apply, below) goes further for CDs already in the
library and shows everything for review first: DLsite's series for RJ / BJ codes, titles that start with a
known series name, CDs that share a title stem, one series under several spellings, and volume order.
"""
import os
import re
import threading
import time
import unicodedata

from core import db
from meta import names

_index = {"at": 0, "keys": None}
_lock = threading.Lock()
INDEX_TTL = 600     # seconds; catalogs only change when one is rebuilt


def work_key(title):
    """A title without the shop's additions, for telling two sites' entries for one CD apart from other CDs."""
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(r"【[^】]*】", " ", t)
    t = re.sub(r"[(][^)]*(?:CV|出演)[^)]*[)]", " ", t, flags=re.I)
    t = re.sub(r"(?<=\S)/[^/\s]{1,20}\s*$", "", t.strip())     # "…－／河村眞人": the shop's VA credit
    t = re.sub(r"(?i)(?:\bvol(?:ume)?\.?|第)\s*0*(\d+)", r"vol\1", t)
    return re.sub(r"[\W_]+", "", t.lower())


def _catalogs():
    from importers import SOURCES
    out = []
    for src in SOURCES.values():
        if src.status != "ready" or not hasattr(src, "catalog"):
            continue
        try:
            cat = src.catalog()
        except Exception:
            cat = None
        if cat:
            out.append((src, cat))
    return out


def _build_index():
    """work key → [(rank, series, series_jp, series_order, source)] over every catalog entry that has a series."""
    from importers import hibiki
    try:
        hibiki.ensure_title_series()
    except Exception as e:      # still usable without the grouped HIBIKIFORUM series
        print(f"[series  ] couldn't group HIBIKIFORUM titles: {e}")
    keys = {}
    for src, cat in _catalogs():
        for r in cat.records.values():
            if not r.get("series"):
                continue
            from_titles = (cat.series.get(str(r.get("series_id"))) or {}).get("from") == "titles"
            hit = (1 if from_titles else 0, r["series"], r.get("series_jp"), r.get("series_order"), src.key)
            for t in {r.get("title"), r.get("title_jp")}:
                k = work_key(t)
                if len(k) >= 4:
                    keys.setdefault(k, []).append(hit)
    return keys


def _keys():
    with _lock:
        if _index["keys"] is None or time.time() - _index["at"] > INDEX_TTL:
            _index["keys"], _index["at"] = _build_index(), time.time()
        return _index["keys"]


def reset():
    with _lock:
        _index["keys"] = None


def from_catalogs(cd):
    hits = [h for t in {cd.get("title"), cd.get("title_jp"), cd.get("title_en")} for h in _keys().get(work_key(t), [])]
    if not hits:
        return None
    best = min(hits, key=lambda h: (h[0], -sum(1 for x in hits if x[1] == h[1])))
    order = next((h[3] for h in hits if h[1] == best[1] and isinstance(h[3], (int, float))), None)
    from importers import SOURCES
    name = SOURCES[best[4]].name if best[4] in SOURCES else best[4]
    return {"series": best[1], "series_jp": best[2], "series_order": order, "how": f"same CD on {name}"}


def collection_roots():
    from core import collection
    return collection.get_settings()["directories"]


def from_folder(cd, roots=None, levels=4):
    """The nearest folder above the CD whose name its title starts with (not one volume's folder)."""
    from scanning import scanner
    path = cd.get("local_path") or cd.get("audio_dir")
    keys = [k for k in (scanner.skey(cd.get("title")), scanner.skey(cd.get("title_jp"))) if k]
    if not path or not keys:
        return None
    stop = {os.path.normcase(os.path.abspath(r)) for r in (collection_roots() if roots is None else roots)}
    d = os.path.dirname(os.path.abspath(path))
    for _ in range(levels):
        if not d or os.path.dirname(d) == d or os.path.normcase(d) in stop:
            return None
        name = scanner.folder_label(os.path.basename(d)).strip()
        k = scanner.skey(name)
        if k and not scanner.is_generic(name) and scanner.volume(name, leading=False) is None \
                and len(k) >= (2 if scanner.JAPANESE.search(k) else 4) \
                and any(t.startswith(k) and len(t) > len(k) + 1 for t in keys):
            return {"series": name, "how": "its folder"}
        d = os.path.dirname(d)
    return None


def _library_spelling(name):
    """The library's own spelling of a series with the same name, so one series isn't split in two."""
    from scanning import scanner
    k = scanner.skey(name)
    for s, sjp in db.db().execute("SELECT DISTINCT series, series_jp FROM cds WHERE series IS NOT NULL AND series != ''"):
        if k in (scanner.skey(s), scanner.skey(sjp)):
            return s
    return name


def suggest(cd, roots=None):
    """What fill() would set: {series, series_jp?, series_order?, how}, or None."""
    if not cd or (cd.get("series") or "").strip():
        return None
    s = from_catalogs(cd) or from_folder(cd, roots)
    if not s:
        return None
    if s.get("series_jp") and db.JAPANESE.search(cd.get("title") or "") and not db.JAPANESE.search(s["series"]):
        s["series"] = s["series_jp"]
    s["series"] = _library_spelling(s["series"])
    return s


def fill(cd_id, roots=None):
    """Give the CD a series if it has none and one can be found. Returns the changes made (for job results)."""
    cd = db.get_cd(cd_id)
    s = suggest(cd, roots)
    if not s:
        return []
    data = {"series": s["series"]}
    if s.get("series_jp") and not cd.get("series_jp"):
        data["series_jp"] = s["series_jp"]
    if s.get("series_order") is not None and cd.get("series_order") is None:
        data["series_order"] = s["series_order"]
    db.update_cd(cd_id, data)
    return [f"Series: {s['series'][:50]} (from {s['how']})"]


# ---------------------------------------------------------------- Maintenance → Fix series
#
# A preview in three parts, each item ticked off by the user before anything is written:
#   fill   CDs with no series: the matches above, then DLsite's own series for an RJ / BJ code, then a series
#          name (library or catalog) the title starts with, then CDs in the library that share a title stem
#   merge  one series under several spellings: 『やさしい楽園』 / やさしい楽園, 渇愛軍人 / 渇愛軍人 特典トラック付
#   order  volume numbers read from titles (Vol.2, Act.01, 第5日目) for CDs in a series with no order yet

# series names that say what kind of work it is, not which series (a circle's catch-all, a shop heading)
GENERIC_SERIES = {"シチュエーションボイス", "シチュエーションcd", "ドラマcd", "situationcd", "dramacd", "situationvoice",
                  "asmr", "ボイス", "音声作品", "バイノーラル", "ダミーヘッド", "特典", "特典cd", "tokuten", "cd", "drama",
                  "ボイスドラマ", "音声ドラマ", "voicedrama"}
UMBRELLA = 25       # a series this big is a franchise of sub-lines (DIABOLIK LOVERS): its "Vol.1"s don't order it
SERIES_SUFFIX = re.compile(r"\s*[(（【\[]?\s*(?:特典(?:トラック|CD|音声)?付き?|(?:初回)?限定版|通常版|完全版|豪華版|初回(?:限定)?盤)"
                           r"\s*[)）】\]]?\s*$")
# where a title's series name ends: a volume marker or the start of its subtitle
STEM_END = re.compile(r"(?i)\s*(?:(?<![a-z])(?:vol(?:ume)?|act|case|file|episode|ep|night|ch(?:apter)?)\s*[.,]?\s*\d"
                      r"|#\s*\d|第\s*[\d一二三四五六七八九十]|[〜～~―–—「『(（]|\s-\s|\s\d{1,2}(?:\s|$)).*$")


def series_key(name):
    """A series name compared loosely: no punctuation, no shop suffix (特典トラック付, 限定版)."""
    from scanning import scanner
    return scanner.skey(SERIES_SUFFIX.sub("", unicodedata.normalize("NFKC", name or "")))


def _min_len(k):
    from scanning import scanner
    return 3 if scanner.JAPANESE.search(k) else 5


def _usable(k):
    return k and len(k) >= _min_len(k) and k not in GENERIC_SERIES


def _volume(cd):
    from scanning import scanner
    for t in (cd.get("title_jp"), cd.get("title")):
        n = scanner.volume(t, leading=False)
        if n is not None:
            return n
    return None


def _title(cd):
    return cd.get("title_jp") or cd.get("title") or ""


def from_dlsite(cds):
    """{cd id: suggestion} from DLsite's series ("title") for CDs with an RJ / BJ code. Asks DLsite in batches of 50."""
    from importers import SOURCES, dlsite
    pids = {}
    for cd in cds:
        text = " ".join(str(cd.get(f) or "") for f in ("source_id", "catalog_no", "local_path", "audio_dir", "title"))
        text += " " + " ".join(l.get("url") or "" for l in cd.get("links") or [])
        pid = dlsite.product_id(text)
        if pid:
            pids[cd["id"]] = pid
    info = {}
    for key, prefix in (("dlsite-girls", "RJ"), ("dlsite-garumani", "BJ")):
        ids = sorted({p for p in pids.values() if p.startswith(prefix)})
        if ids and key in SOURCES:
            info.update(SOURCES[key].product_info(ids))
    out = {}
    for cid, pid in pids.items():
        i = info.get(pid)
        name = isinstance(i, dict) and i.get("title_id") and (i.get("title_name") or "").strip()
        if name and _usable(series_key(name)):
            out[cid] = {"series": name, "series_order": i.get("title_volumn"), "how": f"DLsite series ({pid})"}
    return out, len(set(pids.values()))


def _series_pool(lib_rows):
    """Two {series key: (name, series_jp)} a title may start with: the library's series, and catalog series with 2+ CDs."""
    pool, counts = {}, {}
    for _src, cat in _catalogs():
        for r in cat.records.values():
            if r.get("series"):
                for k in {series_key(r["series"]), series_key(r.get("series_jp"))} - {""}:
                    counts[k] = counts.get(k, 0) + 1
                    pool.setdefault(k, (r["series"], r.get("series_jp")))
    lib = {}
    for s, sjp in lib_rows:
        for k in {series_key(s), series_key(sjp)} - {""}:
            lib.setdefault(k, (s, sjp))
    return ({k: v for k, v in lib.items() if _usable(k)},
            {k: v for k, v in pool.items() if counts[k] >= 2 and _usable(k) and k not in lib})


def _script(ch):
    if ch.isdigit():
        return "digit"
    if "぀" <= ch <= "ゟ":
        return "hira"
    if "゠" <= ch <= "ヿ":
        return "kata"
    if "㐀" <= ch <= "鿿":
        return "kanji"
    return "latin" if ch.isalpha() else "other"


def starts_with_series(text, k):
    """Does the title start with series key k and end it at a word break? (not "禁忌のドキュメンタ|リー")"""
    from scanning import scanner
    t = unicodedata.normalize("NFKC", text or "").lower()
    if not scanner.skey(t).startswith(k) or len(scanner.skey(t)) <= len(k) + 1:
        return False
    n, last = 0, None
    for i, ch in enumerate(t):
        if scanner.skey(ch):
            n += 1
            last = ch
            if n == len(k):
                nxt = t[i + 1:i + 2]
                return not nxt or not scanner.skey(nxt) or _script(nxt) != _script(last)
    return False


def _title_parts(cd):
    """The title, the title without 【shop tags】, and what's inside its 「」『』 (ドラマCD「Monthly 冬ノ熊肉」)."""
    out = []
    for t in (cd.get("title"), cd.get("title_jp")):
        if t:
            t = unicodedata.normalize("NFKC", t)
            out += [t, re.sub(r"【[^】]*】|\[[^\]]*\]", "", t).strip()]
            out += re.findall(r"[「『]([^」』]+)[」』]", t)
    return list(dict.fromkeys(x for x in out if x))


def from_prefix(cd, pools):
    """The longest series name the CD's title starts with, the library's own series before a catalog's
    (Beat#Mix vol.1 浦紬 晃哉 → Beat#Mix)."""
    parts = _title_parts(cd)
    for pool, how in zip(pools, ("title starts with a series in your library", "title starts with a catalog series")):
        best = max((k for k in pool if any(starts_with_series(t, k) for t in parts)), key=len, default=None)
        if best:
            s, sjp = pool[best]
            return {"series": s, "series_jp": sjp, "how": how}
    return None


def title_stem(title):
    """A title cut where its series name probably ends: "Enemy Coupling Vol. 01" → "Enemy Coupling"."""
    t = unicodedata.normalize("NFKC", title or "")
    t = re.sub(r"【[^】]*】|\[[^\]]*\]", " ", t)
    t = re.sub(r"[(（][^)）]*(?:CV|出演)[^)）]*[)）]", " ", t, flags=re.I).strip()
    return STEM_END.sub("", t).strip(" 　-_:：、,.・")


def from_shared_stems(cds):
    """{cd id: suggestion} for CDs without a series whose titles share a stem with another such CD."""
    from scanning import scanner
    groups = {}
    for cd in cds:
        stem = title_stem(_title(cd))
        k = scanner.skey(stem)
        if _usable(k) and len(k) < len(scanner.skey(_title(cd))):
            groups.setdefault(k, []).append((cd, stem))
    out = {}
    for members in groups.values():
        if len({work_key(_title(cd)) for cd, _ in members}) < 2:     # one work twice (editions), not a series
            continue
        name = min((stem for _, stem in members), key=len)
        for cd, _ in members:
            out[cd["id"]] = {"series": name, "how": f"shares its title with {len(members) - 1} other CD{'s' if len(members) > 2 else ''}"}
    return out


def _plain(name):
    """No shop suffix and no brackets or tildes around it: やさしい楽園, not 『やさしい楽園』 or 渇愛軍人 特典トラック付."""
    t = unicodedata.normalize("NFKC", name or "").strip()
    return not SERIES_SUFFIX.search(t) and not re.match(r"^[「『【\[(]|.*[」』】\])~〜～]$", t)


def split_series(lib_counts, apart=()):
    """Series names that are one series spelled differently. lib_counts: {(series, series_jp): CDs}.
    apart: pairs you said are two series."""
    groups = {}
    for (s, sjp), n in lib_counts.items():
        groups.setdefault(series_key(s), {}).setdefault(s, 0)
        groups[series_key(s)][s] += n
    out = []
    for found in groups.values():
        for group in names.groups([{"name": s, "uses": n} for s, n in found.items()],
                                  [(i, j) for j in range(len(found)) for i in range(j)], apart):
            into = max(group, key=lambda m: (_plain(m["name"]), m["uses"], -len(m["name"])))["name"]
            out.append({"into": into, "names": [{"name": m["name"], "cds": m["uses"]} for m in group],
                        "cds": sum(m["uses"] for m in group)})
    return sorted(out, key=lambda g: g["into"].lower())


def missing_order(cds):
    """CDs in a series of 2+ with no series_order whose title gives a volume number."""
    sizes = {}
    for cd in cds:
        if cd.get("series"):
            sizes[cd["series"]] = sizes.get(cd["series"], 0) + 1
    out = []
    for cd in cds:
        if cd.get("series") and 1 < sizes[cd["series"]] < UMBRELLA and cd.get("series_order") is None:
            n = _volume(cd)
            if n is not None:
                out.append({"id": cd["id"], "title": _title(cd), "series": cd["series"], "order": n})
    return sorted(out, key=lambda i: (i["series"].lower(), i["order"]))


def fix_series_plan():
    """What Fix series would change. Nothing is written."""
    con = db.db()
    ids = [r[0] for r in con.execute("SELECT id FROM cds WHERE COALESCE(hidden, 0) = 0")]
    cds = [db.get_cd(i) for i in ids]
    lib_counts = {}
    for cd in cds:
        if (cd.get("series") or "").strip():
            key = (cd["series"], cd.get("series_jp"))
            lib_counts[key] = lib_counts.get(key, 0) + 1
    missing = [cd for cd in cds if not (cd.get("series") or "").strip()]
    roots = collection_roots()
    notes, found = [], {}
    for cd in missing:
        s = suggest(cd, roots)
        if s:
            found[cd["id"]] = s
    try:
        dl, asked = from_dlsite([cd for cd in missing if cd["id"] not in found])
        found.update(dl)
        if asked:
            notes.append(f"Asked DLsite about {asked} RJ / BJ code{'s' if asked != 1 else ''}: {len(dl)} belong to a series.")
    except Exception as e:      # offline: the rest still works
        notes.append(f"Couldn't ask DLsite ({e}). The other matches below don't need it.")
    pools = _series_pool(list(lib_counts))
    for cd in missing:
        if cd["id"] not in found:
            s = from_prefix(cd, pools)
            if s:
                found[cd["id"]] = s
    found.update(from_shared_stems([cd for cd in missing if cd["id"] not in found]))

    merge = split_series(lib_counts, names.told_apart("series"))
    merged_into = {n["name"]: g["into"] for g in merge for n in g["names"]}
    sizes = {}
    for (s, _sjp), n in lib_counts.items():
        sizes[s] = sizes.get(s, 0) + n
    by_id = {cd["id"]: cd for cd in missing}
    fill_items = []
    for cid, s in found.items():
        cd = by_id[cid]
        name = s["series"]
        if s.get("series_jp") and db.JAPANESE.search(cd.get("title") or "") and not db.JAPANESE.search(name):
            name = s["series_jp"]
        name = _library_spelling(name)
        name = merged_into.get(name, name)
        order = s.get("series_order") if isinstance(s.get("series_order"), (int, float)) else _volume(cd)
        if sizes.get(name, 0) >= UMBRELLA:
            order = None
        fill_items.append({"id": cid, "title": _title(cd), "owned": bool(cd.get("owned")), "series": name,
                           "series_jp": s.get("series_jp") if s.get("series_jp") != name else None,
                           "series_order": order, "how": s["how"]})
    fill_items.sort(key=lambda i: (i["series"].lower(), i["series_order"] if i["series_order"] is not None else 1e9))
    return {"checked": len(missing), "fill": fill_items, "merge": merge,
            "order": missing_order(cds), "notes": notes}


def fix_series_apply(fill_items=(), merge=(), order=()):
    """Write the ticked parts of a plan. Never overwrites a series or order the CD already has."""
    filled = merged = ordered = 0
    for it in fill_items:
        cd = db.get_cd(int(it["id"]))
        name = (it.get("series") or "").strip()
        if not cd or (cd.get("series") or "").strip() or not name:
            continue
        data = {"series": name}
        if it.get("series_jp") and not cd.get("series_jp"):
            data["series_jp"] = it["series_jp"]
        if isinstance(it.get("series_order"), (int, float)) and cd.get("series_order") is None:
            data["series_order"] = it["series_order"]
        db.update_cd(cd["id"], data)
        filled += 1
    for g in merge:                 # joined, so an import doesn't bring the other spelling back, and it can be undone in Browse
        into = (g.get("into") or "").strip()
        others = [n["name"] if isinstance(n, dict) else n for n in g.get("names") or []]
        if into and set(others) - {into}:
            merged += names.join("series", into, others)["cds"]
    for it in order:
        cd = db.get_cd(int(it["id"]))
        if cd and cd.get("series_order") is None and isinstance(it.get("order"), (int, float)):
            db.update_cd(cd["id"], {"series_order": it["order"]})
            ordered += 1
    reset()
    return {"filled": filled, "merged": merged, "ordered": ordered}
