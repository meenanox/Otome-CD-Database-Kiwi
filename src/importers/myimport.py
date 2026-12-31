"""Your own import file (otome-cd-import.zip → data/cds.json) as a reference catalog.

The file is a snapshot made by tools/build_db.py:
    {"series": [...], "cds": [...], "tracks": [...], "user_cds": [...]}

It is converted into data/catalogs/myimport.json and searched like the other
catalogs. Nothing enters your library until you import it from Add CD.

Mapping (as chosen):
    kind "tokuten"       → type "Bonus CD" (notes say which CD it came with)
    user status wanted   → tag "Wanted"
    user status owned    → switched to "In my collection" when you import it
    have_audio           → ignored
    cover_path           → used only if that image file exists under the app folder
    cd_type / cast_json  → type and voice actors checked against HIBIKIFORUM by build_db.py
    hibiki_url           → HIBIKIFORUM link
    status unclear       → a note in the description (owned / wanted needs checking)
"""
import glob
import json
import os
import re

from tools.rejet_validate import parse_cv
from .base import Source, SourceError
from .team_e import kanji_order

KIND_TYPE = {"tokuten": "Bonus CD", "music": "Music", "main": "Situation CD", "original": "Situation CD",
             "main_or_fandisc": "Situation CD", "cd": None}


def _safe_link(u):
    u = (u or "").strip()
    return u if re.match(r"^https?://", u, re.I) else None


def convert(snap, root):
    if not isinstance(snap, dict) or not isinstance(snap.get("cds"), list):
        raise SourceError("That file isn't an otome-cd-import snapshot (no 'cds' list).")
    series = {str(s["id"]): s for s in snap.get("series", [])}
    status = {u["cd_id"]: u for u in snap.get("user_cds", [])}
    tracks = {}
    for t in snap.get("tracks", []):
        tracks.setdefault(t["cd_id"], []).append(t)
    out_series, records = {}, {}
    for cd in snap["cds"]:
        s = series.get(str(cd.get("series_id"))) or {}
        series_name = cd.get("official_series") or s.get("name_jp") or s.get("name_en")
        sid = str(cd.get("series_id")) if not cd.get("official_series") or cd.get("official_series") == s.get("name_jp") \
            else f"{cd.get('series_id')}:{cd.get('official_series')}"
        title_jp = (cd.get("title_jp") or "").strip() or None
        title = (cd.get("title_en") or "").strip() or title_jp or cd.get("ext_id")
        kind = cd.get("kind") or "cd"
        tags = []
        st = (status.get(cd["id"]) or {}).get("status")
        if s.get("type_tag"):
            tags.append(s["type_tag"])
        if st == "wanted":
            tags.append("Wanted")
        rec = {"source": "myimport", "source_id": cd["ext_id"], "title": title, "title_jp": title_jp,
               "release_date": cd.get("release_date"), "label": s.get("publisher", "Rejet"),
               "series": series_name, "series_id": sid, "tags": tags,
               "cd_type": cd.get("cd_type") or KIND_TYPE.get(kind) or ("Situation CD" if re.search(r"シチュエーション|ドS|吸血CD|添い寝", title_jp or "")
                                               else "Drama CD"),
               "voice_actors": [], "tracks": [], "bonuses": [], "links": []}
        if st == "owned":
            rec["owned_hint"] = True
        notes = []
        if kind == "tokuten" and cd.get("tokuten_of"):
            notes.append(f"Bonus disc for: {cd['tokuten_of']}")
        if cd.get("notes"):
            notes.append(cd["notes"])
        if st == "unclear" and not any("status unclear" in n for n in notes):
            notes.append("Owned / wanted status unclear in your list")
        if cd.get("date_quality") == "spotify":
            notes.append("Release date from Spotify")
        elif cd.get("date_quality") and cd["date_quality"] != "official":
            notes.append(f"Release date is {cd['date_quality']}, not official")
        if notes:
            rec["synopsis"] = "\n".join(notes)
        try:
            cast = json.loads(cd.get("cast_json") or "[]")
        except ValueError:
            cast = []
        for v in cast if isinstance(cast, list) else []:
            if isinstance(v, dict) and (v.get("name") or v.get("name_jp")):
                rec["voice_actors"].append({"name": v.get("name") or v.get("name_jp"), "name_jp": v.get("name_jp"),
                                            "character": v.get("character")})
        if not rec["voice_actors"]:
            for name in parse_cv(" ".join(filter(None, [title_jp, cd.get("title_en")]))):
                rec["voice_actors"].append({"name": name, "name_jp": name, "character": None})
        seen_posts = set()
        for t in tracks.get(cd["id"], []):
            name = (t.get("title_jp") or t.get("title_en") or "").strip()
            if name:
                sec = t.get("duration_s")
                rec["tracks"].append({"no": len(rec["tracks"]) + 1, "title": name,
                                      "duration": f"{sec // 60}:{sec % 60:02d}" if isinstance(sec, int) else None})
            post = _safe_link(t.get("post_url"))
            if post and post not in seen_posts and len(seen_posts) < 10:
                seen_posts.add(post)
                rec["links"].append({"label": "Fan translation", "url": post, "note": t.get("title_en")})
        src_label = "Spotify" if cd.get("source") == "open.spotify.com" else "Source page"
        for u, label in ((cd.get("source_url"), src_label), (cd.get("hibiki_url"), "HIBIKIFORUM"), (cd.get("link"), "Link")):
            if _safe_link(u) and not any(l["url"] == u for l in rec["links"]):
                rec["links"].append({"label": label, "url": u, "note": None})
        cp = cd.get("cover_path")
        if cp:
            full = os.path.normpath(os.path.join(root, cp))
            if full.startswith(os.path.normpath(root) + os.sep) and os.path.isfile(full):
                rec["cover_file"] = os.path.relpath(full, root)
        rec["series_order"] = kanji_order(title_jp or title)
        records[cd["ext_id"]] = {k: v for k, v in rec.items() if v not in (None, "", [])}
        if sid not in out_series:
            out_series[sid] = {"id": sid, "name": series_name or f"Series {sid}"}
    return {"source": "myimport", "built": None, "complete": True, "progress": {},
            "series": out_series, "records": records}


def snapshot_files():
    from core import db
    files = []
    for pat in (os.path.join(db.DATA_DIR, "cds.json"), os.path.join(db.DATA_DIR, "imports", "*.json"),
                os.path.join(db.ROOT, "import", "data", "cds.json")):
        for f in glob.glob(pat):
            try:
                with open(f, encoding="utf-8") as fh:
                    head = fh.read(400)
                if '"cds"' in head or '"series"' in head:
                    files.append(f)
            except OSError:
                pass
    return files


class MyImportSource(Source):
    key = "myimport"
    name = "My import file"
    homepage = ""
    description = "Your otome-cd-import snapshot (data/cds.json): Rejet works and DIABOLIK LOVERS, " \
                  "with your owned / wanted marks."
    supports = ("search", "series", "catalog")
    quick_search = True
    catalog_only = True

    def catalog(self):
        from core import catalogs
        from core import db
        files = snapshot_files()
        if files:
            newest = max(os.path.getmtime(f) for f in files)
            if (catalogs.saved_at(self.key) or 0) < newest:
                merged = {"series": {}, "records": {}}
                for f in files:
                    with open(f, encoding="utf-8") as fh:
                        d = convert(json.load(fh), db.ROOT)
                    merged["series"].update(d["series"])
                    merged["records"].update(d["records"])
                cat = catalogs.Catalog.open_for_build(self.key)     # adds to / updates the saved CDs
                cat.series.update(merged["series"])
                for rid, rec in merged["records"].items():
                    cat.put(rid, rec, merge=False)
                cat.data["complete"] = True
                cat.save()
        cat = catalogs.Catalog.load(self.key)
        return cat if cat and cat.records else None

    def build_catalog(self, cat, details=False, log=print, should_stop=lambda: False):
        if not snapshot_files():
            raise SourceError("No import snapshot found (expected data\\cds.json).")
        from core import catalogs
        catalogs.conn().execute("UPDATE catalog_meta SET saved_at = 0 WHERE source = ?", (self.key,))  # re-read the snapshot
        catalogs.conn().commit()
        c = self.catalog()
        cat.data = c.data if c else cat.data
        log("done", 1, 1, f"{len(cat.records)} CDs")

    def check(self):
        return "Using " + ", ".join(os.path.basename(f) for f in snapshot_files()) if snapshot_files() \
            else "No import snapshot found"

    @staticmethod
    def _out(rec):
        from core import catalogs
        out = catalogs.public(rec)
        out["tags"] = list(rec.get("tags", []))
        out["voice_actors"] = [dict(v) for v in rec.get("voice_actors", [])]
        return out

    def search(self, query, releases=True):
        cat = self.catalog()
        if not cat:
            raise SourceError("No import snapshot found (expected data\\cds.json).")
        series = []
        for s in cat.search_series(query):
            n = len(cat.series_records(s["id"]))
            if n:
                series.append({"id": s["id"], "name": s["name"], "name_jp": None, "count": n,
                               "url": None, "source": self.key})
        recs = [self._out(r) for r in cat.search_records(query, limit=40)] if releases else []
        return {"series": series, "releases": recs}

    def series_releases(self, series_id):
        cat = self.catalog()
        if not cat or str(series_id) not in cat.series:
            raise SourceError("That series isn't in your import file.")
        s = cat.series[str(series_id)]
        recs = [self._out(r) for r in cat.series_records(series_id)]
        return {"id": s["id"], "name": s["name"], "count": len(recs), "source": self.key}, recs
