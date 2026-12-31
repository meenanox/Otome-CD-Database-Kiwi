"""Build data/otome_cd.sqlite + data/cds.json from raw scrapes.
Usage: python build_db.py <rejet_dir> <dl_catalog.json> <out_dir> [hibiki.json]
hibiki.json (or the app's data/catalogs/catalogs.db) is optional: with it the Rejet rows are
cross-checked against HIBIKIFORUM and empty series are filled from it.
Re-runnable; raw inputs are never modified. Writes import_report.md next to cds.json."""
import json, re, sqlite3, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rejet_validate as rv
import spotify_import as sp
rej_dir, dl_path, out = sys.argv[1:4]
hib_path = sys.argv[4] if len(sys.argv) > 4 else None
os.makedirs(out, exist_ok=True)

def rd(p): return json.load(open(p, encoding="utf-8-sig"))
def iso(s):
    m = re.search(r"\d{4}-\d{2}-\d{2}", s or ""); return m[0] if m else None

db_path = os.path.join(out, "otome_cd.sqlite")
if os.path.exists(db_path): os.remove(db_path)
db = sqlite3.connect(db_path)
db.executescript("""
CREATE TABLE series(id INTEGER PRIMARY KEY, name_jp TEXT, name_en TEXT, publisher TEXT, type_tag TEXT, category TEXT);
CREATE TABLE cds(id INTEGER PRIMARY KEY, series_id INTEGER REFERENCES series(id), ext_id TEXT UNIQUE,
  title_jp TEXT, title_en TEXT, release_date TEXT, date_quality TEXT, kind TEXT, tokuten_of TEXT,
  group_name TEXT, season REAL, volumes INTEGER, official_series TEXT, bundle_entity TEXT,
  cover_path TEXT, cover_candidates TEXT, link TEXT, source TEXT, source_url TEXT, notes TEXT, flags TEXT,
  cd_type TEXT, cast_json TEXT, hibiki_url TEXT);
CREATE TABLE tracks(id INTEGER PRIMARY KEY, cd_id INTEGER REFERENCES cds(id), title_en TEXT, title_jp TEXT, cv TEXT, audio_url TEXT, post_url TEXT, duration_s INTEGER);
CREATE TABLE user_cds(cd_id INTEGER PRIMARY KEY REFERENCES cds(id), status TEXT, have_audio INTEGER, notes TEXT);
CREATE INDEX i_cds_series ON cds(series_id); CREATE INDEX i_cds_date ON cds(release_date);
""")
sid = {}
def series(name_jp, name_en=None, publisher="Rejet", cat=None, tag=None):
    if name_jp not in sid:
        sid[name_jp] = db.execute("INSERT INTO series(name_jp,name_en,publisher,type_tag,category) VALUES(?,?,?,?,?)",
                                  (name_jp, name_en, publisher, tag, cat)).lastrowid
    return sid[name_jp]

# ---- Rejet (every check lives in rejet_validate.py)
rows = rd(os.path.join(rej_dir, "rejet_unshared_catalog.json"))
def hibiki_records(path):
    """The HIBIKIFORUM catalog: an old hibiki.json file, or the app's catalogs.db."""
    if path.endswith(".db"):
        con = sqlite3.connect(path)
        return {i: json.loads(d) for i, d in con.execute(
            "SELECT id, data FROM catalog_records WHERE source = 'hibiki'")}
    return rd(path)["records"]


hib = rv.rejet_records(hibiki_records(hib_path)) if hib_path else {}
report = []                    # (ext_id, title, flags, notes) for import_report.md
for s in rows:                 # keep the scrape's series order, empty series included
    series(s["series"], cat=s["category"])

def add_rejet(ext_id, sname, cat, title, d, dq, kind, src, url, status, flags, notes, cd_type=None, cast=None, hurl=None, title_en=None):
    flags = flags + rv.date_flags(d)
    cur = db.execute("""INSERT INTO cds(series_id,ext_id,title_jp,title_en,release_date,date_quality,kind,official_series,source,source_url,
        notes,flags,cd_type,cast_json,hibiki_url) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (series(sname, cat=cat), ext_id, title, title_en, d, dq if d else None, kind, sname, src, url, "\n".join(notes) or None,
         ",".join(flags), cd_type or rv.cd_type_of(title, kind), json.dumps(cast, ensure_ascii=False) if cast else None, hurl))
    db.execute("INSERT INTO user_cds(cd_id,status) VALUES(?,?)", (cur.lastrowid, status))
    if flags: report.append((ext_id, title, flags, notes))

n_rej = n_gap = 0
for n, m in enumerate(rv.merge_listings(rows), 1):     # n keeps the old rejet:<n> ids stable
    e, flags, notes = m["entry"], list(m["flags"]), []
    d, kind = rv.jp_date(e["release"]), rv.kind_of(e["title"])
    if "cross_listed" in flags or "status_conflict" in flags:
        notes.append("Owned / wanted status unclear: found while searching " + ", ".join(dict.fromkeys(m["found_in"])))
    if "from_tokuten_list" in flags:
        notes.append("From your Tokutens-only list: this is the regular release, not a bonus disc")
    cd_type = cast = hurl = None
    if hib and d:
        k, f, note = rv.match_hibiki(e["title"], d, m["series"], hib)
        flags += f
        if note: notes.append(note)
        if k:
            r = hib[k]
            hurl = r.get("source_url")
            if kind == "cd" and r.get("cd_type"): cd_type = r["cd_type"]
            if "cast_mismatch" not in f: cast = r.get("voice_actors") or None
    add_rejet(f"rejet:{n}", m["series"], m["category"], e["title"], d, "official", kind, "rejet.jp", e["source"],
              m["status"], flags, notes, cd_type, cast, hurl)
    n_rej += 1

# series the scrape returned empty -> filled from HIBIKIFORUM (not the Tokutens-only lists)
for s in rows:
    if s["entries"] or s["category"] == "Tokutens only" or not hib: continue
    for k, r in rv.gap_fill(s["series"], hib):
        title = r.get("title_jp") or r["title"]
        kind = rv.kind_of(title)
        add_rejet(f"hibiki:{k}", s["series"], s["category"], title, r.get("release_date"), "hibiki", kind,
                  "hibikiforum.net", r.get("source_url"), rv.STATUS.get(s["status"], "unclear"), ["from_hibiki"],
                  ["Added from HIBIKIFORUM: the Rejet scrape found nothing for this series"],
                  r.get("cd_type") if kind == "cd" else None, r.get("voice_actors") or None, r.get("source_url"), r.get("title"))
        n_gap += 1

# ---- Diabolik Lovers
c = rd(dl_path)
ent = {m: e for e in c["jiten_entities"] for m in e["member_item_ids"]}
dl = series("DIABOLIK LOVERS", "DIABOLIK LOVERS", "Rejet", "Drama CD series", None)
n_dl = n_tr = 0
for sea in c["seasons"]:
    for g in sea["product_groups"]:
        for it in g["items"]:
            off, inf = it.get("official_release"), it.get("inferred_release")
            d = iso(off) or iso(inf) or iso((it.get("jiten") or {}).get("date"))
            q = "official" if iso(off) else "inferred" if iso(inf) else "jiten" if d else None
            cov = it.get("cover_file") or (it.get("cover_files") or [None])[0]
            if cov: cov = f"covers/{g.get('cover_dir','')}/{cov}"
            e = ent.get(it["id"], {})
            jp = (it.get("jp_reference") or {}).get("jp_sample")
            cur = db.execute("""INSERT INTO cds(series_id,ext_id,title_jp,title_en,release_date,date_quality,kind,tokuten_of,group_name,season,
              volumes,bundle_entity,cover_path,cover_candidates,link,source,notes,flags) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (dl, "dl:" + it["id"], jp, it["title"], d, q, it["type"], it.get("tokuten_of"), g["group"], sea["season"], it.get("volumes"),
               e.get("entity_id"), cov, json.dumps(it.get("cover_candidates")) if it.get("cover_candidates") else None,
               it.get("link"), "dl_catalog.json", it.get("note"), "" if cov else "no_cover"))
            cid = cur.lastrowid; n_dl += 1
            db.execute("INSERT INTO user_cds(cd_id,have_audio) VALUES(?,?)", (cid, int(bool(it["have_audio"]))))
            for t in it.get("translation_refs", []):
                db.execute("INSERT INTO tracks(cd_id,title_en,title_jp,cv,audio_url,post_url) VALUES(?,?,?,?,?,?)",
                           (cid, t.get("track"), t.get("jp"), t.get("cv"), t.get("audio"), t.get("post"))); n_tr += 1

# ---- Spotify catalogues (data/JSONS/spotify/<franchise>.csv, checks in spotify_import.py)
n_sp = 0
for key, (main, recheck) in sp.franchise_files(rej_dir).items():
    cfg = sp.FRANCHISES[key]
    rc_ids = {r["album_id"] for r in sp.load(recheck)} if recheck else None
    sx = series(cfg["series"], cfg["series_en"], None, "Spotify release", cfg["tag"])
    for a in sp.albums(sp.load(main), key, rc_ids):
        ext = f"spotify:{a['album_id']}"
        if "not_this_franchise" in a["flags"]:
            report.append((ext, a["title"], a["flags"], ["Left out: not a " + cfg["series_en"] + " release"])); continue
        flags = [f for f in a["flags"] if f != "same_title"]
        jp = sp.is_japanese(a["title"])
        cur = db.execute("""INSERT INTO cds(series_id,ext_id,title_jp,title_en,release_date,date_quality,kind,official_series,source,source_url,
            notes,flags,cd_type,cast_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (sx, ext, a["title"] if jp else None, None if jp else a["title"], a["release_date"], "spotify" if a["release_date"] else None,
             a["kind"], cfg["series"], "open.spotify.com", a["url"], "\n".join(a["notes"]) or None, ",".join(a["flags"]), a["cd_type"],
             json.dumps(a["cast"], ensure_ascii=False) if a["cast"] else None))
        db.execute("INSERT INTO user_cds(cd_id,status) VALUES(?,NULL)", (cur.lastrowid,))
        for t in a["tracks"]:
            db.execute("INSERT INTO tracks(cd_id,title_jp,cv,duration_s) VALUES(?,?,?,?)",
                       (cur.lastrowid, t["title"], t["artists"], int(t["duration_s"]) if (t["duration_s"] or "").isdigit() else None))
        if flags: report.append((ext, a["title"], flags, a["notes"]))
        n_sp += 1
db.commit()
# JSON snapshot (portable, committed to git)
cols = [r[1] for r in db.execute("PRAGMA table_info(cds)")]
snap = {"series": [dict(zip(["id","name_jp","name_en","publisher","type_tag","category"], r)) for r in db.execute("SELECT * FROM series")],
        "cds": [dict(zip(cols, r)) for r in db.execute("SELECT * FROM cds")],
        "tracks": [dict(zip(["id","cd_id","title_en","title_jp","cv","audio_url","post_url","duration_s"], r)) for r in db.execute("SELECT * FROM tracks")],
        "user_cds": [dict(zip(["cd_id","status","have_audio","notes"], r)) for r in db.execute("SELECT * FROM user_cds")]}
json.dump(snap, open(os.path.join(out, "cds.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)

# report: what the checks found, for a person to look over
counts, kinds = {}, {}
for _, _, fl, _ in report:
    for f in fl: counts[f] = counts.get(f, 0) + 1
for (k,) in db.execute("SELECT cd_type FROM cds WHERE ext_id NOT LIKE 'dl:%'"): kinds[k] = kinds.get(k, 0) + 1
matched = db.execute("SELECT count(*) FROM cds WHERE ext_id LIKE 'rejet:%' AND hibiki_url IS NOT NULL").fetchone()[0]
with open(os.path.join(out, "import_report.md"), "w", encoding="utf-8") as f:
    f.write(f"# Import check\n\nRejet rows: {n_rej} from the scrape, {n_gap} added from HIBIKIFORUM.  \n"
            f"Matched on HIBIKIFORUM (same date and details): {matched}" + ("" if hib else " (no hibiki.json given)") + "  \n"
            f"Spotify releases: {n_sp}\n\n"
            "Types: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda x: -x[1])) + "\n\n"
            "Flags: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none") + "\n\n")
    for ext, title, fl, notes in report:
        f.write(f"- `{ext}` {title} - **{', '.join(fl)}**" + (f"  \n  {' / '.join(notes)}" if notes else "") + "\n")
print(f"series={len(sid)} rejet_cds={n_rej} hibiki_gap_cds={n_gap} dl_cds={n_dl} tracks={n_tr} hibiki_matches={matched} spotify_cds={n_sp}")
print("flags:", counts)
