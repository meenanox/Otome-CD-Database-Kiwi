"""Names written in several ways: Rejet and REJET, 剣が君 and Ken ga Kimi, 山田太郎（青空） and 山田太郎, アヤト and 逆巻アヤト.

join() writes them one way on every CD, and a CD saved with another of the spellings later, by an import too, gets the
one you kept (core/db.py: joined_names, respelled, canonical_va_name). What a join changed is kept per CD, so apart() can
undo it any time later; a CD you changed yourself in between is left as it is. Browse has the buttons (static/names.js).

Kinds: label, series, staff (writers, illustrators and everyone else in the credits), voice, and character, whose scope is
the series: アヤト of one series has nothing to do with another's.
"""
import json
import re

from core import db, romaji

KINDS = ("voice", "character", "series", "label", "staff")
WHERE = {"label": ("label",), "series": ("series", "series_jp"), "staff": ("scenario", "illustrator", "original_author", "credits")}
# the credits that name a person, not a theme song or the work it's based on (STAFF_ROLES in static/app.js)
PERSON = re.compile(r"scenario|writer|シナリオ|脚本|character design|キャラクターデザイン|キャラデザ|illustrat|イラスト|原画|original author|原作"
                    r"|director|演出|監督|ディレクター|producer|プロデューサー|^(?:music|bgm|composer|音楽|作曲|劇伴)", re.I)
SAMPLE = 25
COMPANY = re.compile(r"株式会社|有限会社|合同会社|[(（][株有][)）]|\b(?:co\.?,?\s*ltd|inc|llc|ltd)\b\.?", re.I)


def _checked(kind, scope):
    if kind not in KINDS:
        raise ValueError(f"No such kind of name: {kind}")
    scope = str(scope or "").strip()
    if (kind == "character") != bool(scope):
        raise ValueError("Say which series the character is from." if kind == "character" else "Only a character belongs to a series.")
    return scope


def _spellings(kind, canonical, aliases):
    canonical = str(canonical or "").strip()
    if not canonical:
        raise ValueError("Choose the spelling to keep.")
    if kind in ("staff", "character") and any(len(db.split_names(str(n))) > 1 for n in (canonical, *aliases)):
        raise ValueError("One name at a time: “、” stands between two.")
    others = [a for a in dict.fromkeys(str(a or "").strip() for a in aliases) if a and a != canonical]
    if not others:
        raise ValueError("Choose at least one other spelling to join to it.")
    return canonical, others


# ---------------------------------------------------------------- what stands on the CDs

def _read(con, cd_id, fields):
    row = con.execute(f"SELECT {', '.join(fields)} FROM cds WHERE id = ?", (cd_id,)).fetchone()
    return _values(row, fields) if row else None


def _values(row, fields):
    return {f: db.json_list(row[f]) if f == "credits" else row[f] for f in fields}


def _write(con, cd_id, values):
    con.execute(f"UPDATE cds SET {', '.join(f'{f} = ?' for f in values)}, updated_at = ? WHERE id = ?",
                [*(json.dumps(v, ensure_ascii=False) if f == "credits" else v for f, v in values.items()), db.now(), cd_id])


def _cast(con, cd_id):
    return db._rows(con, """SELECT va.id AS va_id, va.name, va.name_jp, cva.character, cva.credited_as, cva.position
                            FROM cd_voice_actors cva JOIN voice_actors va ON va.id = cva.va_id
                            WHERE cva.cd_id = ? ORDER BY cva.position""", (cd_id,))


def _in_scope(con, scope):
    """[(id, title)] of the CDs of this series and its parts."""
    names = db.series_names(con, scope)
    return [(r["id"], r["title"]) for r in con.execute("SELECT id, title, series, series_jp FROM cds WHERE series IS NOT NULL ORDER BY id")
            if any(db.in_series(s, n) for n in names for s in (r["series"], r["series_jp"]) if s)]


def _changes(con, kind, scope, canonical, aliases):
    """[(cd id, title, before, after)]: the CDs with another spelling, and what becomes of them."""
    names, out = {a: canonical for a in aliases}, []
    if kind == "voice":
        marks, any_of = ",".join("?" * len(aliases)), {n.casefold() for n in (canonical, *aliases)}
        for cd_id, title in con.execute(f"""SELECT DISTINCT cds.id, cds.title FROM cds JOIN cd_voice_actors cva ON cva.cd_id = cds.id
                JOIN voice_actors va ON va.id = cva.va_id WHERE va.name IN ({marks}) ORDER BY cds.id""", aliases).fetchall():
            old = [v for v in _cast(con, cd_id) if v["name"].casefold() in any_of]
            before = [{k: v[k] for k in ("name", "name_jp", "character", "credited_as", "position")} for v in old]
            roles = [c for v in old for c in db.split_names(v["character"])]
            out.append((cd_id, title, before, {"name": canonical, "character": "、".join(dict.fromkeys(roles)) or None,
                                               "credited_as": next((v["credited_as"] for v in old if v["credited_as"]), None),
                                               "position": old[0]["position"]}))
    elif kind == "character":
        for cd_id, title in _in_scope(con, scope):
            old = {v["name"]: v["character"] for v in _cast(con, cd_id) if v["character"]}
            new = {va: db.respell_list(names, c) for va, c in old.items()}
            if new != old:
                out.append((cd_id, title, {va: c for va, c in old.items() if new[va] != c}, {va: c for va, c in new.items() if old[va] != c}))
    else:
        kept_jp = con.execute("""SELECT series_jp FROM cds WHERE series = ? AND series_jp IS NOT NULL
                                 GROUP BY series_jp ORDER BY COUNT(*) DESC""", (canonical,)).fetchone() if kind == "series" else None
        for row in con.execute(f"SELECT id, title, {', '.join(WHERE[kind])} FROM cds ORDER BY id").fetchall():
            cd_id, title, old = row["id"], row["title"], _values(row, WHERE[kind])
            new = {f: v for f, v in db.respelled(old, {(kind, ""): names}).items() if f in old}
            if new != old:
                if kept_jp:                         # one series, one Japanese name
                    new["series_jp"] = kept_jp[0]
                diff = [f for f in old if new[f] != old[f]]
                out.append((cd_id, title, {f: old[f] for f in diff}, {f: new[f] for f in diff}))
    return out


# ---------------------------------------------------------------- joining, and taking apart again

def _voice(con, name, name_jp=None):
    row = con.execute("SELECT id FROM voice_actors WHERE name = ?", (name,)).fetchone()
    return row[0] if row else con.execute("INSERT INTO voice_actors(name, name_jp) VALUES (?, ?)", (name, name_jp)).lastrowid


def _recast(con, cd_id, away, rows):
    """Take these voices off a CD's cast and put these rows there."""
    con.executemany("DELETE FROM cd_voice_actors WHERE cd_id = ? AND va_id = ?", [(cd_id, i) for i in away])
    for v in rows:
        con.execute("INSERT OR IGNORE INTO cd_voice_actors(cd_id, va_id, character, credited_as, position) VALUES (?,?,?,?,?)",
                    (cd_id, _voice(con, v["name"], v.get("name_jp")), v["character"], v["credited_as"], v["position"]))
    con.execute("UPDATE cds SET updated_at = ? WHERE id = ?", (db.now(), cd_id))


def _without_cds(con):
    con.execute("DELETE FROM voice_actors WHERE id NOT IN (SELECT va_id FROM cd_voice_actors)")


def join(kind, canonical, aliases, scope="", dry_run=False):
    """Write these spellings as `canonical` from now on, and on every CD that has them.
    {"id": the join, for apart(), "canonical", "cds": how many CDs changed, "preview": [{"cd_id", "title"}]}"""
    scope = _checked(kind, scope)
    canonical, aliases = _spellings(kind, canonical, aliases)
    with db.transaction() as con:
        changes = _changes(con, kind, scope, canonical, aliases)
        out = {"id": None, "canonical": canonical, "cds": len(changes), "preview": [{"cd_id": c[0], "title": c[1]} for c in changes[:SAMPLE]]}
        if dry_run:
            return out
        was = None
        if kind == "voice":
            was = _keep_voice(con, canonical, aliases)
        out["id"] = con.execute("INSERT INTO name_joins(kind, scope, canonical, aliases, was, joined_at) VALUES (?,?,?,?,?,?)",
                                (kind, scope, canonical, json.dumps(aliases, ensure_ascii=False), was, db.now())).lastrowid
        for cd_id, _, before, after in changes:
            if kind == "voice":
                away = {n.casefold() for n in (canonical, *aliases)}
                _recast(con, cd_id, [v["va_id"] for v in _cast(con, cd_id) if v["name"].casefold() in away], [after])
            elif kind == "character":
                _set_characters(con, cd_id, after)
            else:
                _write(con, cd_id, after)
            con.execute("INSERT INTO name_join_cds(join_id, cd_id, before, after) VALUES (?,?,?,?)",
                        (out["id"], cd_id, json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False)))
        _without_cds(con)
        return out


def _keep_voice(con, canonical, aliases):
    """The voice actor whose name stays, with a Japanese name if any of them has one. Returns what was there before."""
    rows = {r["name"].casefold(): r for r in con.execute(
        f"SELECT * FROM voice_actors WHERE name IN ({','.join('?' * (len(aliases) + 1))})", [canonical, *aliases])}
    had = rows.get(canonical.casefold())            # by either, when only the capitals differ
    kept = had or next(iter(rows.values()), None)   # a new spelling: one of them is renamed and keeps its number
    if not kept:
        return None
    jp = kept["name_jp"] or next((r["name_jp"] for r in rows.values() if r["name_jp"]), None)
    con.execute("UPDATE voice_actors SET name = ?, name_jp = ? WHERE id = ?", (canonical, jp, kept["id"]))
    if not had or (had["name"], had["name_jp"]) == (canonical, jp):
        return None
    return json.dumps({"name": had["name"], "name_jp": had["name_jp"], "became": jp}, ensure_ascii=False)


def _set_characters(con, cd_id, by_voice):
    for va, character in by_voice.items():
        con.execute("UPDATE cd_voice_actors SET character = ? WHERE cd_id = ? AND va_id = (SELECT id FROM voice_actors WHERE name = ?)",
                    (character, cd_id, va))
    con.execute("UPDATE cds SET updated_at = ? WHERE id = ?", (db.now(), cd_id))


def apart(join_id):
    """Undo a join: the CDs it changed get their own spelling back, unless you changed them since.
    {"canonical", "aliases", "cds", "kept": CDs left as they are}"""
    with db.transaction() as con:
        row = con.execute("SELECT * FROM name_joins WHERE id = ?", (join_id,)).fetchone()
        if not row:
            raise ValueError("Those names aren't joined any more.")
        kind, scope, back = row["kind"], row["scope"], 0
        cds = [(r["cd_id"], json.loads(r["before"]), json.loads(r["after"])) for r in con.execute(
            "SELECT * FROM name_join_cds WHERE join_id = ? ORDER BY cd_id", (join_id,))]
        con.execute("DELETE FROM name_joins WHERE id = ?", (join_id,))
        joined = db.joined_names(con)               # the ones that stay: a name kept here may have been joined to another since
        names = joined.get((kind, scope), {})
        if row["was"]:
            was = json.loads(row["was"])
            con.execute("UPDATE voice_actors SET name = ?, name_jp = ? WHERE name = ? AND name_jp IS ?",
                        (was["name"], was["name_jp"], row["canonical"], was["became"]))
        for cd_id, before, after in cds:
            if kind == "voice":
                here = {n.casefold() for n in (after["name"], db.one_spelling(names, after["name"]))}
                now = next((v for v in _cast(con, cd_id) if v["name"].casefold() in here), None)
                if now and all(now[k] == after[k] for k in ("character", "credited_as")):
                    _recast(con, cd_id, [now["va_id"]], [{**v, "name": db.one_spelling(names, v["name"])} for v in before])
                    back += 1
            elif kind == "character":
                now = {v["name"]: v["character"] for v in _cast(con, cd_id)}
                old = {va: db.respell_list(names, c) for va, c in before.items() if now.get(va) in (after[va], db.respell_list(names, after[va]))}
                if old:
                    _set_characters(con, cd_id, old)
                    back += 1
            else:
                fields = tuple(after)
                now, should = _read(con, cd_id, fields), db.respelled(after, joined)
                old = {f: v for f, v in db.respelled(before, joined).items() if f in fields and now[f] in (after[f], should[f])}
                if old:
                    _write(con, cd_id, old)
                    back += 1
        _without_cds(con)
        return {"canonical": row["canonical"], "aliases": json.loads(row["aliases"]), "cds": back, "kept": len(cds) - back}


def joins():
    """[{"id", "kind", "scope", "canonical", "aliases", "cds"}], the newest first."""
    with db._lock:
        return [{**dict(r), "aliases": json.loads(r["aliases"])} for r in db.db().execute(
            """SELECT j.id, j.kind, j.scope, j.canonical, j.aliases, COUNT(c.cd_id) AS cds
               FROM name_joins j LEFT JOIN name_join_cds c ON c.join_id = j.id GROUP BY j.id ORDER BY j.id DESC""")]


# ---------------------------------------------------------------- names that look alike

def keep_apart(kind, names, scope="", undo=False):
    """These names aren't the same: don't suggest joining them again."""
    scope = _checked(kind, scope)
    names = sorted({str(n).strip() for n in names or []} - {""})
    if len(names) < 2:
        raise ValueError("Which names?")
    pairs = [(kind, scope, a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    with db.transaction() as con:
        con.executemany("DELETE FROM names_apart WHERE kind = ? AND scope = ? AND a = ? AND b = ?" if undo else
                        "INSERT OR IGNORE INTO names_apart(kind, scope, a, b) VALUES (?,?,?,?)", pairs)
    return {"names": names}


def told_apart(kind, scope=""):
    with db._lock:
        return {frozenset(r) for r in db.db().execute("SELECT a, b FROM names_apart WHERE kind = ? AND scope = ?", (kind, scope))}


def groups(members, pairs, apart=()):
    """Members that belong together, two or more at a time. pairs: indexes of two that look alike."""
    up = list(range(len(members)))

    def top(i):
        while up[i] != i:
            i = up[i]
        return i
    for i, j in pairs:
        if members[i]["name"] != members[j]["name"] and frozenset((members[i]["name"], members[j]["name"])) not in apart:
            up[top(i)] = top(j)
    out = {}
    for i, m in enumerate(members):
        out.setdefault(top(i), []).append(m)
    found = [sorted(g, key=lambda m: (-m["uses"], m["name"])) for g in out.values() if len(g) > 1]
    return sorted(found, key=lambda g: (-sum(m["uses"] for m in g), g[0]["name"]))


def alike(keys):
    """Pairs of indexes that share a key. keys: per member, the keys it goes by."""
    seen, pairs = {}, []
    for i, own in enumerate(keys):
        for k in own:
            if k:
                pairs += [(j, i) for j in seen.get(k, ())]
                seen.setdefault(k, []).append(i)
    return pairs


def _counted(rows):
    """[{"name", "uses", "other"}] from (name, other) for every CD that has it."""
    out = {}
    for name, other in rows:
        m = out.setdefault(name, {"name": name, "uses": 0, "other": None})
        m["uses"] += 1
        m["other"] = m["other"] or other or None
    return list(out.values())


def suggestions(kind):
    """[{"scope", "members": [{"name", "uses", "other"}], "note"}]: names of this kind that are probably one."""
    con = db.db()
    with db._lock:
        if kind == "voice":
            from scanning import maintenance
            return [{"scope": "", "members": [{"name": m["name"], "uses": m["uses"], "other": m["name_jp"]} for m in g["members"]],
                     "note": "" if g["jp_consistent"] else "Different Japanese names. Check this is really one person."}
                    for g in maintenance.suggest_groups()]
        if kind == "character":
            return _alike_characters(con)
        if kind == "label":
            members = _counted((r[0], None) for r in con.execute("SELECT label FROM cds WHERE label != ''"))
            pairs = alike([(db.norm(COMPANY.sub(" ", m["name"])),) for m in members])
        elif kind == "staff":
            rows = con.execute("SELECT credits, scenario, illustrator, original_author FROM cds").fetchall()
            members = _counted((n, None) for r in rows for n in {n for t in (*r[1:], *_credited(r[0])) for n in db.split_names(t)})
            pairs = alike([(db.norm(re.sub(r"[(（][^)）]*[)）]\s*$", "", m["name"])),) for m in members])
        else:
            from meta.series_fill import GENERIC_SERIES, series_key
            members = _counted(con.execute("SELECT series, series_jp FROM cds WHERE series != ''"))
            own = [series_key(m["name"]) for m in members]
            jp = [series_key(m["other"]) for m in members]
            # by the Japanese name only for two that Browse doesn't already show as one: a part has its series' name there
            part = lambda i, j: db.in_series(members[i]["name"], members[j]["name"]) or db.in_series(members[j]["name"], members[i]["name"])
            pairs = [(i, j) for i, j in alike([{a, b} - GENERIC_SERIES for a, b in zip(own, jp)]) if own[i] == own[j] or not part(i, j)]
    return [{"scope": "", "members": g, "note": ""} for g in groups(members, pairs, told_apart(kind))]


def _credited(raw):
    return [c["name"] for c in db.json_list(raw) if isinstance(c, dict) and isinstance(c.get("name"), str) and PERSON.search(str(c.get("role")))]


def _romaji_words(name):
    """The words of a name in romaji, by the dictionary and by its kana alone: 逆巻アヤト is {ayato} for sure."""
    kana = " ".join(romaji.kana(k) or "" for k in re.findall(r"[ぁ-ゖァ-ヺー]{2,}", name))
    found = [set(db.romaji_key(t).split()) for t in (romaji.title(name), kana, "" if db.JAPANESE.search(name) else name) if t]
    return [w for w in found if w]


def _alike_characters(con):
    """Within a series: one voice whose roles are アヤト, 逆巻アヤト and Ayato. Only spaces apart isn't worth asking about:
    Browse shows those as one already."""
    by_series = {}
    for r in con.execute("""SELECT cds.series, cds.series_jp, cva.va_id, cva.character FROM cd_voice_actors cva JOIN cds ON cds.id = cva.cd_id
                            WHERE cva.character != '' AND cds.series != ''"""):
        by_series.setdefault(r["series"], []).append(r)
    out, families = [], {}
    for name, family in db.series_families(by_series).items():
        families.setdefault(family, []).extend(by_series[name])
    for family, rows in families.items():
        members = _counted((c, None) for r in rows for c in db.split_names(r["character"]))
        at, voices = {m["name"]: i for i, m in enumerate(members)}, {}
        for r in rows:
            for c in db.split_names(r["character"]):
                voices.setdefault(r["va_id"], set()).add(at[c])
        keys = [db.norm(m["name"]) for m in members]
        words = [_romaji_words(m["name"]) for m in members]
        part = lambda a, b: min(len(keys[a]), len(keys[b])) > 1 and (keys[a] in keys[b] or any(x <= y for x in words[a] for y in words[b]))
        pairs = alike([(k,) for k in keys])         # so they come along when a third one joins them
        for mine in voices.values():
            mine = sorted(mine)
            pairs += [(i, j) for n, i in enumerate(mine) for j in mine[n + 1:] if part(i, j) or part(j, i)]
        out += [{"scope": family, "members": g, "note": ""} for g in groups(members, pairs, told_apart("character", family))
                if len({db.norm(m["name"]) for m in g}) > 1]
    return out


def listing(kind):
    _checked(kind, "x" if kind == "character" else "")
    return {"groups": suggestions(kind), "joined": [j for j in joins() if j["kind"] == kind]}
