"""A built-up vocabulary for the English subtitle translator.

Every CD can carry two bits of text that go to the local LLM with each batch of lines:

  glossary    one ``日本語=English`` rule per line: character and voice-actor names, places, series terms
  tone_notes  who speaks, how they talk to the listener, the mood and theme of the work

An LLM mines both from the CD's metadata (cast, synopsis, tags, track titles) and then from its transcripts,
a few windows of the script at a time, and the translator keeps learning names from what it has just translated.
Mined lines are only ever *added*: what the user typed stays, comes first and wins when two rules share a term.
A global glossary (data/glossary.json) applies to every CD ahead of the CD's own.
A CD holding a game tokuten linked to VNDB first gets the game's characters from VNDB, with no LLM: their
Japanese spellings, romaji names, genders and voice actors, so the model starts out knowing who is who.
"""
import json
import os
import re
import threading
import time
import uuid

from core import db
from audio import transcribe
from audio import translate
from meta import tokuten
from meta import vndb

GLOBAL_PATH = os.path.join(db.DATA_DIR, "glossary.json")
WINDOW = 5000           # characters of script per mining request: what a small local model reads well
MAX_WINDOWS = 6         # spread evenly over the whole CD when it has more script than this
MAX_RULES = 150         # glossary lines kept per CD
MAX_TONE = 12           # tone / theme lines kept per CD
MAX_CAST = 25           # VNDB character lines kept on top of those
FEEDBACK_CHARS = 3000   # translated pairs shown to the model when learning names from a finished track
_jobs = {}
_lock = threading.Lock()

SPEAKER_TAG = re.compile(r"^\s*\[[^\]\n]{1,40}\]\s*:?\s*")
NAME_HINT = re.compile(r"[ァ-ヴー]{3,}|[一-鿿]{1,4}(?:さん|くん|君|ちゃん|様|先輩|先生|殿)|(?:さん|くん|ちゃん)")

MINE_SYSTEM = (
    "You prepare reference notes for a translator who turns a Japanese drama CD's dialogue into English subtitles. "
    "Reply with one JSON object and nothing else.")
RULES_HOW = (
    "\"glossary\": a string of rules, one per line, exactly '日本語=English'. Only terms that recur and need ONE fixed "
    "translation: character names (kanji or kana → romaji reading), voice-actor names, places, organisations, series and "
    "invented terms, and set forms of address used between characters. A name whose reading you cannot tell from the "
    "text is skipped, never guessed. No ordinary vocabulary and no whole sentences.\n")
TONE_HOW = (
    "\"tone\": a string of short lines, one fact each: who the speaking characters are and how each talks (rough, polite, "
    "teasing, formal), their relationship to the listener ('you'), the listener's role, and the mood and theme of the work. "
    "Say only what the text supports; invent nothing.\n")


# ------------------------------------------------------------ storage
def get_global():
    try:
        with open(GLOBAL_PATH, encoding="utf-8") as f:
            return str(json.load(f).get("glossary") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def set_global(text):
    text = clean_text(text)
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(GLOBAL_PATH, "w", encoding="utf-8") as f:
        json.dump({"glossary": text}, f, ensure_ascii=False, indent=2)
    return text


def clean_text(text):
    return "\n".join(l.strip() for l in str(text or "").replace("\r", "").split("\n") if l.strip())


# ------------------------------------------------------------ rules
def _split_rule(line):
    left, sep, right = line.replace("＝", "=").partition("=")
    return (left.strip(), right.strip()) if sep else (None, None)


def valid_rules(text):
    """Mined text → clean '日本語=English' lines: a Japanese left side, an English right side, nothing chatty."""
    out = []
    if isinstance(text, list):
        text = "\n".join(str(x or "") for x in text)
    for line in str(text or "").splitlines():
        left, right = _split_rule(line.strip().lstrip("-•* "))
        if left and right and translate.JP.search(left) and len(left) <= 40 and len(right) <= 80:
            out.append(f"{left}={right}")
    return "\n".join(out)


def merge(*parts, limit=None):
    """Combine blocks of lines, earlier blocks first. Rules dedupe by their Japanese term (the first one wins,
    so a user's rule is never contradicted by a mined one); other lines dedupe as a whole."""
    seen, lines = set(), []
    for part in parts:
        for line in str(part or "").splitlines():
            line = line.strip()
            if not line:
                continue
            left, right = _split_rule(line)
            key = ("rule", left.lower()) if left and right else ("line", line.lower())
            if key not in seen:
                seen.add(key)
                lines.append(line)
    return "\n".join(lines[:limit] if limit else lines)


def for_cd(cd):
    """(glossary, tone) to send with this CD's translation: global rules first, then the CD's own."""
    return merge(get_global(), cd.get("glossary"), limit=MAX_RULES + 60), clean_text(cd.get("tone_notes"))


def relevant(glossary, texts):
    """Only the rules whose Japanese term occurs in these lines (plus any free-text lines): keeps the prompt short."""
    blob = "\n".join(texts)
    keep = []
    for line in glossary.splitlines():
        left, right = _split_rule(line)
        if not (left and right) or left in blob:
            keep.append(line)
    return "\n".join(keep)


# ------------------------------------------------------------ VNDB characters (game tokuten)
ROLES = {"main": "protagonist", "primary": "main character", "side": "side character", "appears": "minor character"}
GENERIC = {"protagonist", "heroine", "hero", "main character"}


def _western(name, original):
    """VNDB romanises family name first, matching the Japanese; English subtitles want the given name first."""
    parts, jp = name.split(), original.split()
    return " ".join(reversed(parts)) if len(parts) == 2 and len(jp) == 2 else name


def _name_rules(name, original):
    """'佐久間 海斗' + 'Sakuma Kaito' → the full name and each half, as glossary rules."""
    if not (name and original and translate.JP.search(original)):
        return []
    rules = [f"{original.replace(' ', '').replace('　', '')}={_western(name, original)}"]
    jp, en = original.replace("　", " ").split(), name.split()
    if len(jp) == 2 and len(en) == 2:
        rules += [f"{j}={e}" for j, e in zip(jp, en) if len(j) > 1]   # 響, 翼… are words too
    return rules


def cast_notes(characters):
    """VNDB characters → (glossary rules, tone lines): spellings of characters and voice actors, and who is who."""
    rules, lines = [], []
    for c in characters:
        if c["name"].lower() in GENERIC:
            name_rules = []
        else:
            name_rules = _name_rules(c["name"], c["original"])
        rules += name_rules
        for va in c["voices"]:
            rules += _name_rules(va["name"], va["original"])
        who = _western(c["name"], c["original"]) + (f" ({c['original'].replace(' ', '')})" if c["original"] else "")
        bits = [b for b in (c["gender"], ROLES.get(c["role"], "")) if b]
        if c["voices"]:
            bits.append("CV " + ", ".join(_western(v["name"], v["original"]) for v in c["voices"]))
        lines.append(f"{who}: {', '.join(bits)}" if bits else who)
    return "\n".join(rules), "\n".join(lines[:MAX_CAST])


def _vndb_cast(cd_id):
    """(rules, tone lines) for the VNDB games this CD's tokuten belong to; ('', '') when it has none."""
    rules, lines = [], []
    for vid in tokuten.vndb_ids_for_cd(cd_id):
        r, t = cast_notes(vndb.characters(vid))
        rules.append(r)
        lines.append(t)
    return merge(*rules), merge(*lines, limit=MAX_CAST)


# ------------------------------------------------------------ what the model is shown
def _meta_block(cd):
    cast = []
    for va in cd.get("voice_actors") or []:
        who = va["name"] + (f" ({va['name_jp']})" if va.get("name_jp") else "")
        if va.get("credited_as"):
            who += f", credited as {va['credited_as']}"
        cast.append(f"{who} — {va['character']}" if va.get("character") else who)
    rows = [("Title", cd.get("title")), ("Japanese title", cd.get("title_jp")), ("English title", cd.get("title_en")),
            ("Series", " / ".join(x for x in (cd.get("series_jp"), cd.get("series")) if x)),
            ("Type", cd.get("cd_type")), ("Based on", " ".join(x for x in (cd.get("original_work"), cd.get("original_author")) if x)),
            ("Scenario", cd.get("scenario")), ("Characters", cd.get("characters")),
            ("Cast", "; ".join(cast)), ("Genres", ", ".join(cd.get("genres") or [])),
            ("Tags", ", ".join((cd.get("tags") or [])[:25])),
            ("Tracks", " | ".join(str(t.get("title") or "") for t in (cd.get("tracks") or [])[:40] if isinstance(t, dict))),
            ("Synopsis", (cd.get("synopsis") or "")[:3000])]
    return "\n".join(f"{k}: {v}" for k, v in rows if v and str(v).strip())


def _script(cd):
    """The CD's transcripts as plain lines under their track names, or "" when there are none."""
    parts = []
    try:
        tracks = transcribe.scan(cd["audio_dir"]) if cd.get("audio_dir") else []
    except (OSError, FileNotFoundError):
        tracks = []
    for t in tracks:
        if not t["transcript"] or t["alt_mix"]:
            continue
        path = transcribe.resolve(cd["audio_dir"], t["transcript"])
        if not path:
            continue
        try:
            segs = transcribe.read_subtitles(path)
        except (OSError, ValueError):
            continue
        lines = [SPEAKER_TAG.sub("", re.sub(r"\s*\n\s*", " ", s["text"]).strip(), count=1) for s in segs]
        lines = [l for l in lines if l]
        if lines:
            parts.append(f"【{t['name']}】\n" + "\n".join(lines))
    return "\n".join(parts)


def _windows(script):
    """Cut the script at line ends into WINDOW-sized pieces; keep MAX_WINDOWS of them, evenly spread."""
    pieces, cur = [], ""
    for line in script.split("\n"):
        if cur and len(cur) + len(line) > WINDOW:
            pieces.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        pieces.append(cur)
    if len(pieces) > MAX_WINDOWS:
        step = (len(pieces) - 1) / (MAX_WINDOWS - 1)
        pieces = [pieces[round(i * step)] for i in range(MAX_WINDOWS)]
    return pieces


def _ask(base, model, prompt):
    """One mining request → {"glossary": rules, "tone": lines}; a reply that isn't JSON yields nothing."""
    reply = translate._chat(base, model, prompt, max_tokens=1500, system=MINE_SYSTEM)
    m = re.search(r"\{.*\}", reply, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    tone = data.get("tone")
    tone = "\n".join(str(x) for x in tone) if isinstance(tone, list) else str(tone or "")
    return {"glossary": valid_rules(data.get("glossary")), "tone": clean_text(tone)}


def _prompt(cd, known, tone, script=None):
    shown = ("Rules already collected (do not repeat them):\n" + known + "\n\n") if known else ""
    heard = ("Tone notes so far (add only what is new):\n" + tone + "\n\n") if tone else ""
    if script is None:
        return (f"Here is the catalogue entry for a Japanese drama CD.\n\n{_meta_block(cd)}\n\n"
                "Write the translator's notes as a JSON object with two keys:\n" + RULES_HOW + TONE_HOW)
    return (f"Catalogue entry:\n{_meta_block(cd)}\n\n{shown}{heard}"
            f"Here is part of the script (one subtitle per line):\n{script}\n\n"
            "Using the script and the catalogue entry, list NEW terms and notes as a JSON object with two keys:\n"
            + RULES_HOW + TONE_HOW + "Use empty strings when there is nothing new.")


# ------------------------------------------------------------ mining job
def get_job(job_id):
    return _jobs.get(job_id)


def active_job(cd_id=None):
    return next((j for j in _jobs.values() if j["state"] in ("queued", "running")
                 and (cd_id is None or j["cd_id"] == cd_id)), None)


def latest_job(cd_id):
    return next((j for j in reversed(list(_jobs.values())) if j["cd_id"] == cd_id), None)


def _save(cd_id, glossary, tone, tone_limit=MAX_TONE):
    """Fold mined lines into the CD's saved text, re-reading it first so edits made while mining aren't lost."""
    fresh = db.get_cd(cd_id) or {}
    have_g, have_t = clean_text(fresh.get("glossary")), clean_text(fresh.get("tone_notes"))
    new_g = merge(have_g, glossary, limit=MAX_RULES)
    new_t = merge(have_t, tone, limit=max(tone_limit, len(have_t.splitlines())))
    if new_g != have_g or new_t != have_t:
        db.update_cd(cd_id, {"glossary": new_g, "tone_notes": new_t})
    return (len(new_g.splitlines()) - len(have_g.splitlines()), len(new_t.splitlines()) - len(have_t.splitlines()))


def _plan(cd, opts):
    """Check a mining run can go ahead; returns what it will read."""
    base = translate.clean_base(opts.get("base_url"))
    model = opts.get("model")
    if not model:
        raise ValueError("Pick a model for the local LLM first.")
    script = _script(cd)
    windows = _windows(script) if script else []
    has_meta = bool(_meta_block(cd).strip())
    has_vndb = bool(tokuten.vndb_ids_for_cd(cd["id"]))
    if not has_meta and not windows and not has_vndb:
        raise ValueError("This CD has no catalogue details or transcripts to learn from yet.")
    return {"base": base, "model": model, "windows": windows, "has_meta": has_meta, "has_vndb": has_vndb,
            "steps": int(has_vndb) + int(has_meta) + len(windows)}


def _mine(cd, plan, job, step=None):
    """Run the mining steps, adding to job's phase / glossary_added / tone_added / vndb_error and stopping
    when job["cancel"] is set. step() is called after each step. Raises TranslateError if the LLM is down."""
    step = step or (lambda: None)
    base, model, windows = plan["base"], plan["model"], plan["windows"]
    known_g, known_t = merge(get_global(), cd.get("glossary")), clean_text(cd.get("tone_notes"))
    if plan["has_vndb"] and not job["cancel"]:
        job["phase"] = "Reading the game's characters on VNDB…"
        try:
            got_g, got_t = _vndb_cast(cd["id"])
            known_g, known_t = merge(known_g, got_g), merge(known_t, got_t)
            g, t = _save(cd["id"], got_g, got_t, tone_limit=MAX_TONE + MAX_CAST)
            job["glossary_added"] += g
            job["tone_added"] += t
        except vndb.VndbError as e:
            job["vndb_error"] = str(e)      # the LLM steps still run without it
        step()
    todo = ([("the catalogue entry", None)] if plan["has_meta"] else []) + [
        (f"script part {i + 1} of {len(windows)}", w) for i, w in enumerate(windows)]
    for label, text in todo:
        if job["cancel"]:
            break
        job["phase"] = f"Reading {label}…"
        got = _ask(base, model, _prompt(cd, known_g, known_t, text))
        known_g, known_t = merge(known_g, got["glossary"]), merge(known_t, got["tone"])
        g, t = _save(cd["id"], got["glossary"], got["tone"])
        job["glossary_added"] += g
        job["tone_added"] += t
        step()


def mine_now(cd, opts, job):
    """Mine glossary + tone inside another job (Translate selection does this before translating), in this
    thread. Returns False, with job["vocab_error"] set, when there was nothing to read or the LLM failed."""
    job.setdefault("glossary_added", 0)
    job.setdefault("tone_added", 0)
    job.setdefault("vndb_error", None)
    try:
        _mine(cd, _plan(cd, opts), job)
        return True
    except (ValueError, translate.TranslateError, OSError) as e:
        job["vocab_error"] = str(e)
        return False
    finally:
        job["phase"] = None


def start(cd, opts):
    """Mine this CD's metadata, then its transcripts, for glossary rules and tone notes (local LLM only)."""
    plan = _plan(cd, opts)
    with _lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD's vocabulary is already being built.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "vocab", "cd_id": cd["id"], "title": cd["title"], "state": "queued",
               "total": plan["steps"], "done": 0, "phase": None, "glossary_added": 0, "tone_added": 0, "error": None,
               "vndb_error": None, "cancel": False, "started": time.time()}
        _jobs[job["id"]] = job

    def run():
        job["state"] = "running"
        try:
            _mine(cd, plan, job, lambda: job.update(done=job["done"] + 1))
            job["state"] = "cancelled" if job["cancel"] else "done"
        except (translate.TranslateError, OSError) as e:
            job.update(state="error", error=str(e))
        except Exception as e:
            job.update(state="error", error=f"{type(e).__name__}: {e}")
        finally:
            job.update(phase=None, finished=time.time())

    threading.Thread(target=run, daemon=True).start()
    return job


# ------------------------------------------------------------ learning from finished translations
def learn(cd_id, pairs, base_url, model):
    """Names the translator has just used, from [(japanese, english)] lines → merged into the CD's glossary.
    Best effort: a model that rambles or a server that hiccups just means nothing is learned this time."""
    hinted = [p for p in pairs if NAME_HINT.search(p[0])]
    chosen, used = [], 0
    for ja, en in hinted:
        if used + len(ja) + len(en) > FEEDBACK_CHARS:
            break
        chosen.append({"ja": ja, "en": en})
        used += len(ja) + len(en)
    if not chosen:
        return 0
    prompt = ("Below are Japanese→English subtitle pairs from a drama CD you have just translated.\n"
              "Extract ONLY proper-noun mappings the English actually used: character names, places, organisations, "
              "invented terms. No ordinary words.\n"
              "Reply with a JSON object {\"glossary\": \"日本語=English\\n…\"}, rules taken verbatim from the pairs, "
              "or {\"glossary\": \"\"}.\n\nPAIRS:\n" + json.dumps(chosen, ensure_ascii=False))
    try:
        got = _ask(translate.clean_base(base_url), model, prompt)
        return _save(cd_id, got["glossary"], "")[0]
    except (translate.TranslateError, OSError, ValueError):
        return 0
