"""Dictionaries for mining (optional; Maintenance → Tools & catalogs → Dictionaries & mining).

Three installs, each on its own:
  jitendex   Jitendex for Yomitan: English definitions, the same dictionary Yomitan uses
  jpdb       JPDB v2.2 frequency (kana): how common a word is, for the Frequency fields
  splitter   fugashi + UniDic Lite (pip): splits a line into words and gives each one's dictionary form,
             so 引っ越して is looked up as 引っ越す

The two dictionaries are Yomitan zips; they're read into data/dictionaries/dict.db (SQLite), so a lookup is a query.
line(text) splits a subtitle line into words and finds each word's best dictionary entry; the Player's word picker
shows that, and anki.mine_dict() makes the card from it.
"""
import html
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
import zlib

import requests

from core import db

DICT_DIR = os.path.join(db.DATA_DIR, "dictionaries")
DB_PATH = os.path.join(DICT_DIR, "dict.db")

PACKS = {
    "jitendex": {
        "name": "Jitendex",
        "kind": "terms",
        "url": "https://github.com/stephenmk/stephenmk.github.io/releases/latest/download/jitendex-yomitan.zip",
        "size": "37 MB download",
        "about": "English definitions for each word (the dictionary Yomitan uses). Needed to make cards here.",
        "home": "https://jitendex.org",
    },
    "jpdb": {
        "name": "JPDB frequency",
        "kind": "freq",
        "url": "https://github.com/Kuuuube/yomitan-dictionaries/raw/main/dictionaries/"
               "JPDB_v2.2_Frequency_Kana_2024-10-13.zip",
        "size": "6 MB download",
        "about": "How common each word is (JPDB v2.2), for the cards' Frequency fields and to show it while picking.",
        "home": "https://github.com/Kuuuube/yomitan-dictionaries#jpdb-v22-frequency",
    },
    "splitter": {
        "name": "Word splitter",
        "kind": "pip",
        "packages": ["fugashi", "unidic-lite"],
        "size": "about 50 MB (Python packages)",
        "about": "Splits a subtitle line into words and finds each one's dictionary form (fugashi + UniDic Lite). "
                 "Without it the word picker offers single characters.",
        "home": "https://github.com/polm/fugashi",
    },
}
_jobs = {}
_lock = threading.Lock()
_import_lock = threading.Lock()     # one dictionary is written at a time
_local = threading.local()


# ---------------------------------------------------------------- database

def _db():
    con = getattr(_local, "con", None)
    if con is None or getattr(_local, "path", None) != DB_PATH:
        os.makedirs(DICT_DIR, exist_ok=True)
        con = sqlite3.connect(DB_PATH, timeout=30)
        con.execute("PRAGMA journal_mode=WAL")     # lookups and status keep working while a dictionary installs
        con.executescript("""
            CREATE TABLE IF NOT EXISTS meta (pack TEXT PRIMARY KEY, title TEXT, revision TEXT, count INTEGER,
                                             installed REAL);
            CREATE TABLE IF NOT EXISTS terms (pack TEXT, expr TEXT, reading TEXT, deftags TEXT, rules TEXT,
                                              score INTEGER, glossary BLOB, seq INTEGER, tags TEXT);
            CREATE INDEX IF NOT EXISTS terms_expr ON terms (expr);
            CREATE INDEX IF NOT EXISTS terms_reading ON terms (reading);
            CREATE TABLE IF NOT EXISTS freq (pack TEXT, term TEXT, reading TEXT, value INTEGER, kana INTEGER);
            CREATE INDEX IF NOT EXISTS freq_term ON freq (term);
            CREATE TABLE IF NOT EXISTS tags (pack TEXT, name TEXT, category TEXT, notes TEXT);
        """)
        _local.con, _local.path = con, DB_PATH
    return con


def installed(pack):
    if pack == "splitter":
        return all(importlib.util.find_spec(m) for m in ("fugashi", "unidic_lite"))
    if not os.path.exists(DB_PATH):
        return False
    return _db().execute("SELECT 1 FROM meta WHERE pack=?", (pack,)).fetchone() is not None


def status():
    out = []
    meta = {}
    if os.path.exists(DB_PATH):
        meta = {r[0]: r for r in _db().execute("SELECT pack, title, revision, count, installed FROM meta")}
    for key, p in PACKS.items():
        m = meta.get(key)
        job = active_job(key)
        out.append({"key": key, "name": p["name"], "about": p["about"], "size": p["size"], "home": p["home"],
                    "installed": installed(key), "title": m[1] if m else None, "revision": m[2] if m else None,
                    "count": m[3] if m else None, "job": job})
    return {"packs": out, "ready": installed("jitendex")}


# ---------------------------------------------------------------- install / remove

def active_job(pack=None):
    with _lock:
        for j in _jobs.values():
            if j["state"] == "running" and (pack is None or j["pack"] == pack):
                return dict(j)
        last = [j for j in _jobs.values() if j["pack"] == pack] if pack else []
    return dict(last[-1]) if last and time.time() - last[-1]["ended"] < 120 else None


def start_install(pack):
    if pack not in PACKS:
        raise ValueError(f"Unknown dictionary: {pack}")
    if active_job(pack) and active_job(pack)["state"] == "running":
        raise RuntimeError(f"{PACKS[pack]['name']} is already being installed.")
    job = {"id": uuid.uuid4().hex[:10], "pack": pack, "state": "running", "step": "Starting…", "pct": 0,
           "error": None, "ended": 0}
    with _lock:
        _jobs[job["id"]] = job
    threading.Thread(target=_run_install, args=(job,), daemon=True).start()
    return dict(job)


def _run_install(job):
    p = PACKS[job["pack"]]
    try:
        if p["kind"] == "pip":
            job["step"] = "Installing " + " and ".join(p["packages"]) + " with pip…"
            r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check"] + p["packages"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode:
                raise RuntimeError("pip couldn't install it: " + (r.stderr or r.stdout).strip()[-400:])
            importlib.invalidate_caches()
            _tagger.clear()
        else:
            path = _download(p["url"], job)
            try:
                job["step"], job["pct"] = "Waiting for the other dictionary to finish…", 0
                with _import_lock:
                    job["step"] = "Reading the dictionary…"
                    import_zip(job["pack"], path, p["kind"], job)
            finally:
                os.remove(path)
        job["state"], job["step"], job["pct"] = "done", "Installed", 100
    except Exception as e:      # shown in Maintenance; the job never takes the app down
        job["state"], job["error"] = "error", str(e)
    finally:
        job["ended"] = time.time()


def _download(url, job):
    job["step"] = "Downloading…"
    fd, path = tempfile.mkstemp(suffix=".zip", dir=None)
    os.close(fd)
    try:
        with requests.get(url, stream=True, timeout=60, headers={"User-Agent": "OtomeCD/1.0"}) as r:
            r.raise_for_status()
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            with open(path, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
                    done += len(chunk)
                    job["pct"] = int(done * 100 / total) if total else 0
                    job["step"] = f"Downloading… {done / 1e6:.1f} MB" + (f" of {total / 1e6:.1f}" if total else "")
    except Exception:
        os.remove(path)
        raise
    return path


def import_zip(pack, path, kind, job=None):
    """Read a Yomitan dictionary zip (term banks or a frequency meta bank) into dict.db, replacing that pack."""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        index = json.loads(z.read("index.json")) if "index.json" in names else {}
        banks = sorted((n for n in names if re.fullmatch(r"(term|term_meta|tag)_bank_\d+\.json", n)),
                       key=lambda n: int(re.search(r"(\d+)\.json", n).group(1)))
        if not any(n.startswith("term_meta" if kind == "freq" else "term_bank") for n in banks):
            raise RuntimeError("That zip isn't a Yomitan " + ("frequency" if kind == "freq" else "term") + " dictionary.")
        con = _db()
        with con:
            for table in ("terms", "freq", "tags", "meta"):
                con.execute(f"DELETE FROM {table} WHERE pack=?", (pack,))
            count = 0
            for k, name in enumerate(banks):
                rows = json.loads(z.read(name))
                if name.startswith("tag_bank"):
                    con.executemany("INSERT INTO tags VALUES (?,?,?,?)",
                                    [(pack, r[0], r[1], r[3]) for r in rows if len(r) >= 4])
                elif name.startswith("term_bank") and kind == "terms":
                    con.executemany("INSERT INTO terms VALUES (?,?,?,?,?,?,?,?,?)", [
                        (pack, r[0], r[1] or r[0], r[2] or "", r[3] or "", r[4] or 0,
                         _pack_gloss(r[5]), r[6] if len(r) > 6 else 0,
                         r[7] if len(r) > 7 else "") for r in rows])
                    count += len(rows)
                elif name.startswith("term_meta") and kind == "freq":
                    con.executemany("INSERT INTO freq VALUES (?,?,?,?,?)", list(_freq_rows(pack, rows)))
                    count += len(rows)
                if job:
                    job["pct"] = int((k + 1) * 100 / len(banks))
                    job["step"] = f"Reading the dictionary… {count:,} entries"
            con.execute("INSERT INTO meta VALUES (?,?,?,?,?)",
                        (pack, index.get("title") or PACKS.get(pack, {}).get("name", pack),
                         index.get("revision") or "", count, time.time()))
    return count


def _pack_gloss(glossary):
    return zlib.compress(json.dumps(glossary, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 6)


def _unpack_gloss(blob):
    return json.loads(zlib.decompress(blob).decode("utf-8") if isinstance(blob, bytes) else blob)


def _freq_rows(pack, rows):
    for r in rows:
        if len(r) < 3 or r[1] != "freq":
            continue
        data = r[2]
        reading = None
        if isinstance(data, dict) and "frequency" in data:
            reading, data = data.get("reading"), data["frequency"]
        if isinstance(data, dict):
            value, shown = data.get("value"), str(data.get("displayValue") or "")
        else:
            value, shown = data, ""
        if isinstance(value, (int, float)):
            yield pack, r[0], reading, int(value), 1 if "㋕" in shown else 0


def remove(pack):
    if pack == "splitter":
        raise ValueError("Remove the word splitter with: pip uninstall fugashi unidic-lite")
    if pack not in PACKS:
        raise ValueError(f"Unknown dictionary: {pack}")
    con = _db()
    with con:
        for table in ("terms", "freq", "tags", "meta"):
            con.execute(f"DELETE FROM {table} WHERE pack=?", (pack,))
    con.execute("VACUUM")
    return status()


# ---------------------------------------------------------------- kana

def hira(text):
    return "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text or "")


_KANJI = re.compile(r"[㐀-鿿豈-﫿々〆ヵヶ]")


def furigana_plain(expr, reading):
    """Anki furigana: 引っ越す + ひっこす → "引[ひ]っ 越[こ]す" (a space before each kanji group after the first)."""
    if not reading or not _KANJI.search(expr or "") or hira(expr) == hira(reading):
        return expr or reading or ""
    parts = re.findall(r"[㐀-鿿豈-﫿々〆ヵヶ]+|[^㐀-鿿豈-﫿々〆ヵヶ]+", expr)
    pattern = "".join("(.+?)" if _KANJI.match(p) else "(" + re.escape(hira(p)) + ")" for p in parts)
    m = re.fullmatch(pattern, hira(reading))
    if not m:
        return f"{expr}[{reading}]"
    out = []
    for p, r in zip(parts, m.groups()):
        if _KANJI.match(p):
            out.append((" " if out else "") + f"{p}[{r}]")
        else:
            out.append(p)
    return "".join(out)


# ---------------------------------------------------------------- glossary HTML (as Yomitan renders it)

def _style(st):
    if not isinstance(st, dict):
        return ""
    return "; ".join(f"{re.sub(r'([A-Z])', lambda m: '-' + m.group(1).lower(), k)}: {v}" for k, v in st.items())


def render_sc(node):
    """Yomitan structured content → HTML with data-sc-* attributes (what Lapis' styling expects)."""
    if node is None:
        return ""
    if isinstance(node, str):
        return html.escape(node)
    if isinstance(node, list):
        return "".join(render_sc(n) for n in node)
    if not isinstance(node, dict):
        return ""
    if node.get("type") == "structured-content":
        return render_sc(node.get("content"))
    if node.get("type") == "text":
        return html.escape(node.get("text") or "")
    tag = node.get("tag")
    if tag in ("img", "image") or not tag:
        return ""
    if tag == "br":
        return "<br>"
    if tag == "a":
        tag = "span"        # internal "?query=" links lead nowhere on a card
    attrs = []
    for k, v in (node.get("data") or {}).items():
        attrs.append(f' data-sc-{html.escape(str(k))}="{html.escape(str(v))}"')
    for k in ("title", "lang"):
        if node.get(k):
            attrs.append(f' {k}="{html.escape(str(node[k]))}"')
    for k, a in (("colSpan", "colspan"), ("rowSpan", "rowspan")):
        if node.get(k):
            attrs.append(f' {a}="{int(node[k])}"')
    if node.get("style"):
        attrs.append(f' style="{html.escape(_style(node["style"]))}"')
    return f"<{tag}{''.join(attrs)}>{render_sc(node.get('content'))}</{tag}>"


def glossary_html(entry, with_tags=True):
    """One entry's definitions as Yomitan's {glossary} (with_tags) or {glossary-plain}."""
    parts = []
    for g in entry["glossary"]:
        if isinstance(g, str):
            parts.append(html.escape(g))
        elif isinstance(g, dict) and g.get("type") in ("structured-content", "text"):
            parts.append(render_sc(g))
    body = "<br>".join(parts)
    if with_tags:
        tags = ", ".join(t for t in [*(entry.get("deftags") or "").split(), entry["dict"]] if t)
        inner = f'<li data-dictionary="{html.escape(entry["dict"])}"><i>({html.escape(tags)})</i> <span>{body}</span></li>'
    else:
        inner = f'<li data-dictionary="{html.escape(entry["dict"])}"><span>{body}</span></li>'
    return f'<div style="text-align: left;" class="yomitan-glossary"><ol>{inner}</ol></div>'


def _texts(node, out):
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, list):
        for n in node:
            _texts(n, out)
    elif isinstance(node, dict):
        if node.get("type") == "text":
            out.append(node.get("text") or "")
        if node.get("tag") != "rt":     # ruby readings would double the text
            _texts(node.get("content"), out)


def short_glosses(entry, limit=4):
    """A few plain glosses for the word picker ("last week", "the week before")."""
    found = []

    def walk(n):
        if len(found) >= limit:
            return
        if isinstance(n, list):
            for x in n:
                walk(x)
        elif isinstance(n, dict):
            if (n.get("data") or {}).get("content") == "glossary":
                items = n.get("content") or []
                for li in items if isinstance(items, list) else [items]:
                    t = []
                    _texts(li.get("content") if isinstance(li, dict) else li, t)
                    if "".join(t).strip():
                        found.append("".join(t).strip())
                return
            if (n.get("data") or {}).get("content") in ("extra-info", "forms", "attribution"):
                return
            walk(n.get("content"))
    for g in entry["glossary"]:
        if isinstance(g, str):
            found.append(g)
        else:
            walk(g)
    return found[:limit]


# ---------------------------------------------------------------- lookup

def _entries(con, word):
    rows = con.execute("SELECT t.pack, t.expr, t.reading, t.deftags, t.rules, t.score, t.glossary, t.tags, m.title "
                       "FROM terms t JOIN meta m ON m.pack=t.pack WHERE t.expr=? OR t.reading=? "
                       "ORDER BY t.score DESC LIMIT 30", (word, word)).fetchall()
    return [{"pack": r[0], "expr": r[1], "reading": r[2], "deftags": r[3], "rules": r[4], "score": r[5],
             "glossary": _unpack_gloss(r[6]), "tags": r[7], "dict": r[8]} for r in rows]


def frequency(expr, reading=None):
    """JPDB rank of the word as written (kana-writing ranks left out), or None."""
    if not os.path.exists(DB_PATH):
        return None
    rows = _db().execute("SELECT reading, value, kana FROM freq WHERE term=?", (expr,)).fetchall()
    good = [v for r, v, k in rows if not k and (reading is None or r is None or hira(r) == hira(reading))]
    if not good and _KANJI.search(expr or "") is None:
        good = [v for r, v, k in rows]
    return min(good) if good else None


def best_entry(candidates, reading_hint=None, lemma=None):
    """Pick the entry for this spot: the word the splitter named (its lemma, e.g. 内 for うち), the reading it
    heard, an exact spelling, then the dictionary's own priority."""
    def rank(e):
        return (bool(lemma) and e["expr"] == lemma,
                bool(reading_hint) and hira(e["reading"]) == hira(reading_hint),
                e["_by"] == "expr", e["score"])
    return max(candidates, key=rank) if candidates else None


# the splitter (fugashi + UniDic Lite), loaded once
_tagger = {}


def _get_tagger():
    if "t" not in _tagger:
        import fugashi
        _tagger["t"] = fugashi.Tagger()
    return _tagger["t"]


_PUNCT = re.compile(r"^[\s　、。，．,.!?！？…‥・「」『』【】（）()\[\]〈〉《》\"'“”‘’♪☆★～〜:：;；/／ー-]+$")
_FUNCTION = ("助詞", "助動詞", "補助記号", "記号", "空白")


def tokens(text):
    """[{start, end, text, base, reading, pos}] — words from the splitter, else one per character."""
    out = []
    if installed("splitter"):
        pos = 0
        for w in _get_tagger()(text):
            s = w.surface
            at = text.find(s, pos)
            if at < 0:
                continue
            f = w.feature
            base = getattr(f, "orthBase", None) or ""
            lemma = (getattr(f, "lemma", None) or "").split("-")[0]
            if not base or base == "*":
                base = lemma or s
            kana = getattr(f, "kanaBase", None) or getattr(f, "kana", None) or ""
            out.append({"start": at, "end": at + len(s), "text": s, "base": base, "lemma": lemma,
                        "reading": hira(kana) if kana and kana != "*" else "", "pos": f.pos1 or "",
                        "pos2": getattr(f, "pos2", "") or ""})
            pos = at + len(s)
        return out
    return [{"start": i, "end": i + 1, "text": c, "base": c, "lemma": c, "reading": "", "pos": "", "pos2": ""}
            for i, c in enumerate(text) if not c.isspace()]


def lookup_at(text, toks, i):
    """The dictionary entry for the word starting at token i: the longest run of tokens (up to 5) that's in
    the dictionary, written as in the line or with its last word in dictionary form. Returns a match or None."""
    con = _db()
    best = None
    ends = list(range(min(len(toks), i + 6) - 1, i - 1, -1))
    if toks[i]["pos"] in ("動詞", "形容詞"):     # a verb is itself first: 来+た is 来る, not 北 (きた)
        ends = [i] + ends[:-1]
    for j in ends:
        run = text[toks[i]["start"]:toks[j]["end"]]
        head = text[toks[i]["start"]:toks[j]["start"]]
        bases = [head + b for b in (toks[j]["base"], toks[j]["lemma"]) if b]
        # verbs and adjectives by their dictionary form first (引っ越し+て is 引っ越す, not the noun 引っ越し)
        inflects = toks[j]["pos"] in ("動詞", "形容詞", "助動詞")
        forms = []
        for f in (bases + [run]) if inflects else ([run] + bases):
            if f not in forms:
                forms.append(f)
        for form in forms:
            found = _entries(con, form)
            if found:
                for e in found:
                    e["_by"] = "expr" if e["expr"] == form else "reading"
                one = i == j
                best = (j, best_entry(found, toks[i]["reading"] if one else None,
                                      toks[i]["lemma"] if one else None), form)
                break
        if best:
            break
    if not best:
        return None
    j, e, form = best
    # the bold part of the sentence takes the endings along: 押し通ら+せ+て
    k = j
    while k + 1 < len(toks) and toks[j]["pos"] in ("動詞", "形容詞", "助動詞") and (
            toks[k + 1]["pos"] == "助動詞" or (toks[k + 1]["pos"] == "助詞" and toks[k + 1]["pos2"] == "接続助詞")):
        k += 1
    return {"start": toks[i]["start"], "end": toks[k]["end"], "expr": e["expr"], "reading": e["reading"],
            "gloss": short_glosses(e), "freq": frequency(e["expr"], e["reading"]), "tags": e["deftags"],
            "entry": e}


def line(text):
    """The word picker's data for one subtitle line: its words, each with its dictionary match."""
    have_dict, have_split = installed("jitendex"), installed("splitter")
    toks = tokens(text or "")
    out = []
    for i, t in enumerate(toks):
        kind = "punct" if _PUNCT.match(t["text"]) else "function" if t["pos"] in _FUNCTION else "word"
        m = lookup_at(text, toks, i) if have_dict and kind != "punct" else None
        if m:
            m = {k: v for k, v in m.items() if k != "entry"}
        out.append({"start": t["start"], "end": t["end"], "text": t["text"], "kind": kind, "match": m})
    return {"text": text, "tokens": out, "dictionary": have_dict, "splitter": have_split,
            "frequency": installed("jpdb")}


def entry_by_word(word, reading=None):
    """The entry for a word as written (with its reading to tell homographs apart), or None."""
    if not word or not installed("jitendex"):
        return None
    found = _entries(_db(), word)
    for e in found:
        e["_by"] = "expr" if e["expr"] == word else "reading"
    found = [e for e in found if e["_by"] == "expr"] or ([e for e in found if hira(e["reading"]) == hira(word)])
    return best_entry(found, reading) if found else None


def entry_for(text, start, end):
    """The dictionary entry the picker showed for text[start:end] (re-found, so the card matches the preview)."""
    toks = tokens(text)
    i = next((n for n, t in enumerate(toks) if t["start"] == start), None)
    if i is None:       # a span the splitter doesn't start a word at: look the text up as it is
        toks = [{"start": start, "end": end, "text": text[start:end], "base": text[start:end],
                 "lemma": text[start:end], "reading": "", "pos": "", "pos2": ""}]
        i = 0
    m = lookup_at(text, toks, i)
    return m
