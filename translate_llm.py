"""LLM translation of a CD's transcripts (Japanese .srt/.vtt/.lrc/.txt → English).

Each transcript is split into chunks, sent to a chat model together with the
CD's synopsis, character list, your glossary and the last few translated lines,
and written next to the transcript as ``<name>.en.srt`` (``.en.txt`` for
untimed scripts) with the original timings, so the player can show both.

Providers (Translation settings): any OpenAI-compatible endpoint (OpenRouter,
LM Studio, vLLM…), Anthropic Messages, Ollama's native API, or Gemini. Settings
live in data/llm.json, including the API key (keep that file private).

Ported and simplified from the dramacd-browser pipeline: same chunking, the same
tolerant reply parsing and index-alignment fallbacks, partial saves when a chunk
fails. Left out: review pass, glossary feedback and per-track context summaries.
"""
import json
import os
import re
import threading
import time
import uuid
from math import ceil

import requests

import db
import transcribe
from json_extract import loads_robust

SETTINGS_PATH = os.path.join(db.DATA_DIR, "llm.json")

PROVIDERS = {
    "openai": {"name": "OpenAI-compatible", "base_url": "https://openrouter.ai/api/v1"},
    "anthropic": {"name": "Anthropic", "base_url": "https://api.anthropic.com/v1"},
    "ollama": {"name": "Ollama (local)", "base_url": "http://127.0.0.1:11434"},
    "gemini": {"name": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta"},
}

DEFAULTS = {
    "provider": "openai",
    "base_url": "",          # blank = the provider's default
    "model": "",
    "api_key": "",
    "target_language": "English",
    "target_code": "en",     # file suffix: <track>.en.srt
    "max_tokens": 1000,      # per chunk (≈ characters / 4 of source text)
    "max_lines": 20,
    "max_retries": 2,
    "glossary": "",          # one rule per line, e.g. 小霧幸人=Kogiri Yukito
}

_jobs = {}
_queue_lock = threading.Lock()
_run_lock = threading.Lock()         # one translation job at a time


# ---------------------------------------------------------------- settings

def get_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if s["provider"] not in PROVIDERS:
        s["provider"] = DEFAULTS["provider"]
    return s


def public_settings():
    """Settings for the browser: the API key never leaves the server."""
    s = get_settings()
    s["has_api_key"] = bool(s.pop("api_key"))
    return s


def save_settings(data):
    s = get_settings()
    for k, v in data.items():
        if k not in DEFAULTS:
            continue
        if k == "provider":
            if v not in PROVIDERS:
                raise ValueError(f"Unknown provider: {v}")
        elif k == "api_key":
            if not v and not data.get("clear_api_key"):
                continue                      # blank box = keep the saved key
            v = str(v or "").strip()
        elif k == "max_tokens":
            v = max(200, min(4000, int(v)))
        elif k == "max_lines":
            v = max(1, min(100, int(v)))
        elif k == "max_retries":
            v = max(0, min(6, int(v)))
        elif k == "target_code":
            v = str(v).strip().lower()
            if not re.fullmatch(r"[a-z]{2,3}(-[a-z0-9]{2,8})?", v):
                raise ValueError("Language code must look like en, fr or zh-hans")
        else:
            v = str(v or "").strip()
        s[k] = v
    if data.get("clear_api_key") and "api_key" not in data:
        s["api_key"] = ""
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    return public_settings()


def _check_ready(s):
    if not s["model"]:
        raise ValueError("Choose a translation model first (Translation settings).")
    if s["provider"] == "openai" and not (s["base_url"] or s["api_key"]):
        raise ValueError("Add an API key, or a base URL for a local server, in Translation settings.")
    if s["provider"] in ("anthropic", "gemini") and not s["api_key"]:
        raise ValueError(f"{PROVIDERS[s['provider']]['name']} needs an API key (Translation settings).")


# ---------------------------------------------------------------- chat providers

TIMEOUT = (15, 300)    # connect, read: local models can be slow


def _root(s):
    return (s["base_url"] or PROVIDERS[s["provider"]]["base_url"]).strip().rstrip("/")


def _fail(label, r):
    raise RuntimeError(f"{label} API error: {r.status_code} {r.text[:300]}")


def _supports_temperature(model):
    """Newer Claude models reject sampling parameters with a 400."""
    m = (model or "").lower()
    if "fable" in m:
        return False
    return not any(f"opus-4-{n}" in m or f"opus4.{n}" in m for n in (7, 8, 9))


def _chat_openai(s, prompt):
    url = _root(s)
    if not url.endswith("/chat/completions"):
        url += "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if s["api_key"]:
        headers["Authorization"] = "Bearer " + s["api_key"]
    r = None
    # JSON mode first; some servers reject response_format, so retry without it
    for rf in ({"type": "json_object"}, None):
        body = {"model": s["model"], "temperature": 0.2, "messages": [{"role": "user", "content": prompt}]}
        if rf:
            body["response_format"] = rf
        r = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
        if r.status_code < 400:
            break
        low = r.text.lower()
        if any(k in low for k in ("context size", "context length", "context window", "too many tokens")):
            raise RuntimeError("Chunk too large for the model's context window - lower "
                               "'Max tokens per chunk' in Translation settings.")
    if r.status_code >= 400:
        _fail("openai", r)
    data = r.json()
    if isinstance(data.get("error"), dict) and data["error"].get("message"):
        raise RuntimeError("openai error: " + str(data["error"]["message"]))
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("openai returned no choices: " + str(data)[:300])
    content = (choices[0].get("message") or {}).get("content")
    if isinstance(content, list):
        content = "\n".join(str(p.get("text") or "") if isinstance(p, dict) else str(p) for p in content)
    content = str(content or "").strip()
    if not content:
        raise RuntimeError("openai returned empty content: " + str(choices[0])[:300])
    return content


def _chat_anthropic(s, prompt):
    url = _root(s)
    if not url.endswith("/messages"):
        url += "/messages"
    headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
    if s["api_key"]:
        headers["x-api-key"] = s["api_key"]
    body = {"model": s["model"], "max_tokens": 4096, "messages": [{"role": "user", "content": prompt}]}
    if _supports_temperature(s["model"]):
        body["temperature"] = 0.2
    r = requests.post(url, headers=headers, json=body, timeout=TIMEOUT)
    if r.status_code >= 400:
        _fail("anthropic", r)
    data = r.json()
    text = "\n".join(str(b.get("text") or "") for b in data.get("content") or [] if isinstance(b, dict)).strip()
    if not text:
        raise RuntimeError("anthropic returned empty content: " + str(data)[:300])
    return text


def _chat_ollama(s, prompt):
    url = _root(s)
    for suffix in ("/chat/completions", "/v1", "/api/chat"):
        if url.endswith(suffix):
            url = url[:-len(suffix)].rstrip("/")
    url += "/api/chat"
    body = {"model": s["model"], "stream": False, "think": False,
            "messages": [{"role": "user", "content": prompt}],
            # Ollama defaults to a 4k context and silently drops the START of the prompt
            "options": {"temperature": 0.2, "num_ctx": 16384}}
    r = requests.post(url, json=body, timeout=TIMEOUT)
    if r.status_code >= 400 and "think" in r.text.lower():
        body.pop("think")
        r = requests.post(url, json=body, timeout=TIMEOUT)
    if r.status_code >= 400:
        _fail("ollama", r)
    data = r.json()
    if data.get("error"):
        raise RuntimeError("ollama error: " + str(data["error"])[:300])
    text = str((data.get("message") or {}).get("content") or "").strip()
    if not text:
        raise RuntimeError("ollama returned empty content: " + str(data)[:300])
    return text


def _chat_gemini(s, prompt):
    url = f"{_root(s)}/models/{s['model']}:generateContent"
    r = requests.post(url, headers={"x-goog-api-key": s["api_key"]}, timeout=TIMEOUT, json={
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}})
    if r.status_code >= 400:
        _fail("gemini", r)
    cands = r.json().get("candidates") or []
    parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
    text = str(parts[0].get("text") or "").strip() if parts else ""
    if not text:
        raise RuntimeError("gemini returned no content")
    return text


_CHAT = {"openai": _chat_openai, "anthropic": _chat_anthropic, "ollama": _chat_ollama, "gemini": _chat_gemini}


def chat(settings, prompt):
    return _CHAT[settings["provider"]](settings, prompt)


def _retryable(exc):
    t = str(exc).lower()
    return any(m in t for m in (" 429", "rate limit", "quota", "no choices", "empty content", "timeout",
                                "timed out", "temporar", "overloaded", "connection", "500", "502", "503"))


# ---------------------------------------------------------------- chunking

def estimate_tokens(text):
    return max(1, ceil(len(text or "") / 4))


def build_chunks(segments, max_tokens, max_lines):
    """segments: [{"index", "text"}] → lists that stay under both limits."""
    chunks, cur, used = [], [], 0
    for seg in segments:
        n = estimate_tokens(seg["text"])
        if cur and (used + n > max_tokens or len(cur) >= max_lines):
            chunks.append(cur)
            cur, used = [], 0
        cur.append(seg)
        used += n
    if cur:
        chunks.append(cur)
    return chunks


# ---------------------------------------------------------------- prompt + reply parsing

def _is_bl(cd):
    tags = " ".join([str(cd.get("cd_type") or "")] + [str(t) for t in cd.get("tags") or []])
    return bool(re.search(r"\bBL\b", tags))


def cd_context(cd):
    """Synopsis + characters (with voice actors) for the prompt."""
    synopsis = str(cd.get("synopsis") or "").strip()[:1500]
    chars = []
    for va in cd.get("voice_actors") or []:
        if va.get("character"):
            chars.append(f"{va['character']} (CV {va.get('name_jp') or va.get('name') or '?'})")
    return synopsis, "; ".join(chars)


def build_prompt(cd, settings, chunk, prior):
    synopsis, characters = cd_context(cd)
    target = settings["target_language"]
    rules = (
        f"You are translating Japanese drama CD transcript segments to {target}.\n"
        "Preserve meaning, emotion and each speaker's voice; prefer natural, idiomatic phrasing over literal.\n\n"
        "CRITICAL REQUIREMENTS:\n"
        '1. Respond ONLY with a valid JSON array: [{"segment_index":N,"text":"..."}]\n'
        "2. Keep segment_index values exactly as given.\n"
        "3. Return exactly one translation per input segment.\n"
        "4. No markdown, no code blocks, no commentary.\n\n"
        "GUIDELINES:\n"
        "- Use the story, character notes and prior lines to resolve who is speaking and to whom.\n"
        "- Follow the glossary exactly for names and recurring terms.\n"
        "- Sound effects and breathing (e.g. 「はぁ」「んっ」) stay short; do not embellish.\n"
    )
    if not _is_bl(cd):
        rules += ("- The listener is usually the heroine. When masculine-coded slang is used "
                  "metaphorically about her arousal, do not translate it literally as a male anatomy "
                  "state; render the feeling (e.g. \"you're so turned on\"), and never add acts or "
                  "details that are not in the Japanese.\n")
    payload = [{"segment_index": s["index"], "text": s["text"]} for s in chunk]
    prior_payload = [{"segment_index": s["index"], "text": s["text"]} for s in prior[-4:]]
    return (rules + "\nCONTEXT:\n"
            f"Story: {synopsis or '(none)'}\n"
            f"Characters: {characters or '(none)'}\n"
            f"Glossary: {settings['glossary'] or '(none)'}\n"
            f"Prior translated lines (last 4): {json.dumps(prior_payload, ensure_ascii=False)}\n\n"
            f"SEGMENTS TO TRANSLATE:\n{json.dumps(payload, ensure_ascii=False)}\n\n"
            "Return the JSON array only:")


_LIST_KEYS = ("translated_segments", "translations", "segments", "results", "items", "data")
_TEXT_KEYS = ("text", "translation", "translated_text", "content", "output", "value")
_INDEX_KEYS = ("segment_index", "segmentIndex", "index", "id", "line", "line_number")


def _row_text(row):
    for k in _TEXT_KEYS:
        if row.get(k):
            return str(row[k]).strip()
    return ""


def _row_index(row):
    for k in _INDEX_KEYS:
        if k in row:
            return row[k]
    return None


def coerce_rows(parsed):
    """Models answer in many shapes: a list, {"segments": [...]}, {"1": "..."}.
    Normalise to a list of rows, or None."""
    if isinstance(parsed, list):
        return parsed
    if not isinstance(parsed, dict):
        return None
    pairs = []
    for k, v in parsed.items():
        try:
            idx = int(str(k).strip())
        except ValueError:
            continue
        text = _row_text(v) if isinstance(v, dict) else str(v or "").strip()
        if text:
            pairs.append({"segment_index": idx, "text": text})
    if pairs:
        return sorted(pairs, key=lambda r: r["segment_index"])
    for k in _LIST_KEYS:
        if isinstance(parsed.get(k), list):
            return parsed[k]
    if "segment_index" in parsed and _row_text(parsed):
        return [parsed]
    nested = parsed.get("output") or parsed.get("json")
    if isinstance(nested, str):
        try:
            return coerce_rows(loads_robust(nested))
        except ValueError:
            pass
    return None


_LINE_RE = re.compile(r"^\s*(?:#|\[)?(\d{1,6})(?:\]|\)|:|-|\.)\s*(.+?)\s*$")


def rows_from_lines(raw):
    rows = []
    for line in str(raw or "").splitlines():
        m = _LINE_RE.match(line)
        if m:
            rows.append({"segment_index": int(m.group(1)), "text": m.group(2).strip()})
    return rows or None


def parse_reply(raw):
    """Model reply → [{"index" (or None), "text"}]; raises if nothing usable."""
    try:
        rows = coerce_rows(loads_robust(raw))
    except ValueError:
        rows = None
    if not isinstance(rows, list):
        rows = rows_from_lines(raw)
    if not isinstance(rows, list):
        raise RuntimeError("Model did not return a JSON array: " + str(raw).replace("\n", " ")[:200])
    out = []
    for row in rows:
        if isinstance(row, str):
            if row.strip():
                out.append({"index": None, "text": row.strip()})
        elif isinstance(row, dict) and _row_text(row):
            try:
                idx = int(_row_index(row))
            except (TypeError, ValueError):
                idx = None
            out.append({"index": idx, "text": _row_text(row)})
    return out


def align(expected, rows):
    """Match reply rows to the segment indexes we asked for → ({index: text}, mode).
    Tries exact indexes, then a constant offset (model counted from 0), then
    positional matching, then fills gaps by order."""
    direct = {r["index"]: r["text"] for r in rows if r["index"] is not None}
    if all(i in direct for i in expected):
        return {i: direct[i] for i in expected}, "direct"
    indexed = sorted({r["index"] for r in rows if r["index"] is not None})
    exp = sorted(expected)
    if len(indexed) == len(exp):
        deltas = {e - o for e, o in zip(exp, indexed)}
        if len(deltas) == 1:
            d = deltas.pop()
            shifted = {r["index"] + d: r["text"] for r in rows if r["index"] is not None}
            if all(i in shifted for i in exp):
                return {i: shifted[i] for i in exp}, f"offset({d:+d})"
    if len(rows) == len(expected):
        return {i: r["text"] for i, r in zip(expected, rows)}, "positional"
    if direct:
        left = [i for i in expected if i not in direct]
        spare = [r for r in rows if r["index"] not in set(expected)]
        if len(spare) >= len(left):
            mixed = {i: direct[i] for i in expected if i in direct}
            mixed.update({i: r["text"] for i, r in zip(left, spare)})
            return mixed, "mixed"
    if len(rows) == 1:                       # one row holding every line
        lines = [l.strip() for l in rows[0]["text"].splitlines() if l.strip()]
        if len(lines) == len(expected):
            return dict(zip(expected, lines)), "split_lines"
    if len(rows) >= len(expected):
        return {i: r["text"] for i, r in zip(expected, rows)}, "ordered"
    # fewer rows than segments and no usable indexes: keep only the ones we can trust
    return {i: direct[i] for i in expected if i in direct}, "partial"


# ---------------------------------------------------------------- one transcript

def translate_segments(cd, segs, settings, on_progress=lambda f: None, should_stop=lambda: False):
    """segs: transcribe.read_subtitles output. Returns ({position: text}, failures).
    Raises InterruptedError(done_so_far) when should_stop() turns true."""
    todo = [{"index": i, "text": s["text"]} for i, s in enumerate(segs) if s["text"].strip()]
    chunks = build_chunks(todo, settings["max_tokens"], settings["max_lines"])
    done, prior, failures = {}, [], []
    for n, chunk in enumerate(chunks, 1):
        if should_stop():
            raise InterruptedError(done)
        expected = [s["index"] for s in chunk]
        prompt = build_prompt(cd, settings, chunk, prior)
        err, got = None, None
        for attempt in range(settings["max_retries"] + 1):
            try:
                rows = parse_reply(chat(settings, prompt))
                got, _mode = align(expected, rows)
                if not got:
                    raise RuntimeError("Model returned no usable segments")
                break
            except Exception as e:          # noqa: BLE001 - provider/parse errors are all retried alike
                err, got = e, None
                if attempt < settings["max_retries"] and _retryable(e):
                    time.sleep(1.0 * 2 ** attempt)
                    continue
                break
        if got:
            for i in expected:
                if i in got:
                    done[i] = got[i]
                    prior.append({"index": i, "text": got[i]})
        else:
            # one bad chunk (refusal, parse failure) shouldn't sink the whole track
            failures.append({"chunk": n, "error": str(err)})
        on_progress(n / len(chunks))
    return done, failures


# ---------------------------------------------------------------- files

def _store_root(audio_dir):
    return os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(audio_dir))


def _candidates(rel, code):
    stem = os.path.splitext(rel)[0]
    return [f"{stem}.{code}.srt", f"{stem}.{code}.txt"]


def find_translation(audio_dir, transcript_rel, code=None):
    """Relative path of an existing translation of this transcript, or None."""
    if not transcript_rel:
        return None
    code = code or get_settings()["target_code"]
    return next((c for c in _candidates(transcript_rel, code) if transcribe.resolve(audio_dir, c)), None)


def scan(audio_dir):
    """transcribe.scan plus a ``translation`` path on every track."""
    tracks = transcribe.scan(audio_dir)
    code = get_settings()["target_code"]
    for t in tracks:
        t["translation"] = find_translation(audio_dir, t["transcript"], code)
    return tracks


def _targets(audio_dir, full, ext, code):
    beside = os.path.splitext(full)[0] + f".{code}{ext}"
    store = _store_root(audio_dir)
    for root in (os.path.abspath(audio_dir), store):
        try:
            if os.path.commonpath([os.path.abspath(full), root]) == root:
                rel = os.path.relpath(full, root)
                return [beside, os.path.join(store, os.path.splitext(rel)[0] + f".{code}{ext}")]
        except ValueError:
            pass
    return [beside]


def write_translation(audio_dir, full, segs, done, code):
    """Write the translation next to the transcript (or into the app's store if
    that folder is read-only). Timed transcripts keep their timings; segments
    that failed are left out. An untimed script is only written when complete."""
    timed = all(s["start"] is not None for s in segs)
    if timed:
        out = []
        for i, s in enumerate(segs):
            if i in done:
                end = s["end"] if s["end"] is not None else s["start"] + 2.0
                out.append({"start": s["start"], "end": max(end, s["start"]), "text": done[i]})
        body, ext = transcribe.to_srt(out), ".srt"
    else:
        wanted = [i for i, s in enumerate(segs) if s["text"].strip()]
        if any(i not in done for i in wanted):
            raise OSError("Untimed script only partly translated; not saved")
        body, ext = "\n".join(done[i] for i in wanted) + "\n", ".txt"
    for target in _targets(audio_dir, full, ext, code):
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as f:
                f.write(body)
            return target
        except OSError:
            continue
    raise OSError("Couldn't write the translation anywhere")


def translated_lines(audio_dir, transcript_rel, translation_rel):
    """Translation text for each transcript line, aligned by timing (or position
    for untimed scripts). Missing lines are None."""
    src = transcribe.read_subtitles(transcribe.resolve(audio_dir, transcript_rel))
    tr = transcribe.read_subtitles(transcribe.resolve(audio_dir, translation_rel))
    if all(s["start"] is None for s in src):
        return [tr[i]["text"] if i < len(tr) else None for i in range(len(src))]
    by_start = {round(t["start"], 2): t["text"] for t in tr if t["start"] is not None}
    return [by_start.get(round(s["start"], 2)) if s["start"] is not None else None for s in src]


# ---------------------------------------------------------------- jobs

def active_job(cd_id=None):
    return next((j for j in _jobs.values() if j["state"] in ("queued", "running")
                 and (cd_id is None or j["cd_id"] == cd_id)), None)


def latest_job(cd_id):
    return next((j for j in reversed(list(_jobs.values())) if j["cd_id"] == cd_id), None)


def get_job(job_id):
    return _jobs.get(job_id)


def start(cd, paths=None, force=False):
    """Translate the given tracks (relative audio paths), or every track that has
    a transcript but no translation. Jobs run one at a time."""
    audio_dir = cd.get("audio_dir")
    settings = get_settings()
    _check_ready(settings)
    tracks = scan(audio_dir)
    if paths:
        wanted = set(paths)
        todo = [t for t in tracks if t["path"] in wanted and t["transcript"]]
    else:
        todo = [t for t in tracks if t["transcript"] and not t["alt_mix"] and (force or not t["translation"])]
    if not todo:
        raise ValueError("Nothing to translate: every track with a transcript already has a translation.")
    with _queue_lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD is already being translated.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "translate", "cd_id": cd["id"], "title": cd["title"],
               "state": "queued", "model": settings["model"], "total": len(todo), "done": 0, "track": None,
               "track_progress": 0, "results": [], "error": None, "cancel": False, "started": time.time()}
        _jobs[job["id"]] = job

    def run():
        with _run_lock:
            if job["cancel"]:
                job["state"] = "cancelled"
                return
            job["state"] = "running"
            try:
                for t in todo:
                    if job["cancel"]:
                        break
                    job.update(track=t["path"], track_progress=0)
                    full = transcribe.resolve(audio_dir, t["transcript"])
                    t0 = time.time()
                    stopped = False
                    try:
                        segs = transcribe.read_subtitles(full)
                        if not segs:
                            raise ValueError("The transcript is empty")
                        try:
                            done, failures = translate_segments(
                                cd, segs, settings, lambda f: job.update(track_progress=round(f, 3)),
                                lambda: job["cancel"])
                        except InterruptedError as ie:
                            done, failures, stopped = (ie.args[0] if ie.args else {}), [], True
                        if done:
                            target = write_translation(audio_dir, full, segs, done, settings["target_code"])
                            res = {"path": t["path"], "ok": not failures and not stopped, "segments": len(done),
                                   "seconds": round(time.time() - t0, 1), "translation": target}
                            if failures:
                                res["error"] = (f"{len(failures)} chunk(s) failed, partial translation saved - "
                                                f"first error: {failures[0]['error'][:200]}")
                            job["results"].append(res)
                        else:
                            job["results"].append({"path": t["path"], "ok": False, "error":
                                                   failures[0]["error"] if failures else "Stopped"})
                    except Exception as e:      # noqa: BLE001
                        job["results"].append({"path": t["path"], "ok": False, "error": f"{type(e).__name__}: {e}"})
                    if stopped:
                        break
                    job["done"] += 1
                job["state"] = "cancelled" if job["cancel"] else "done"
            except Exception as e:              # noqa: BLE001
                job.update(state="error", error=f"{type(e).__name__}: {e}")
            finally:
                job.update(track=None, finished=time.time())

    threading.Thread(target=run, daemon=True).start()
    return job
