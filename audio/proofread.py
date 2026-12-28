"""Japanese subtitle proofreading: a local LLM fixes clear transcription errors in a track's current
Japanese .srt — usually Whisper's homophone kanji, names and places — without changing cue timing or
count. The proofread version is saved as a new Japanese run and the old keeper is kept in variants,
so Compare SRTs can show both and the old run can be promoted back.

Jobs run one at a time. This is an explicit action (Transcription tab / track menu), not part of
translation; English is never read or changed.
"""
import json
import os
import re
import threading
import time
import uuid

from scanning import archives
from audio import transcribe
from audio import translate
from audio import vocab

CHUNK_CUES = 40             # cues per request; enough local context, small enough for the prompt
CHUNK_CHARS = 3000          # also cut after this much cue text, so long lines don't overflow the context
CONTEXT = 4                 # read-only lines shown before and after each chunk
MAX_TOKENS = 4096
_jobs = {}
_lock = threading.Lock()
_run_lock = threading.Lock()

SYSTEM_PROMPT = (
    "You proofread machine-transcribed Japanese subtitles of a drama CD. Whisper mishears kanji that "
    "sound alike, splits words, and invents readings. Fix only clear transcription errors, using the "
    "CD facts and glossary as the authority. The glossary is Japanese=English; the Japanese side can "
    "itself contain the same misheard kanji, so use the English meaning to identify the intended "
    "word. Before proofreading, audit every glossary entry whose Japanese term appears in these lines: "
    "if the two sides genuinely conflict and a word with the same reading fits the English meaning, "
    "the Japanese side is the mis-transcription and that word should be corrected in the transcript. "
    "Example: an English gloss meaning 'merchant' with a Japanese side using 証人 ('witness') means "
    "the intended word is 商人. Do not translate, rephrase, add or remove punctuation, change line "
    "breaks, merge or split cues, or change timing. Return the same lines in the same order; leave a "
    "line exactly as given when there is no clear error. Reply with one JSON object only: "
    "{\"lines\": [...]}."
)


def _join(value):
    """A CD field that may be a string, list or dict → readable text for the prompt."""
    if not value:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return "; ".join(f"{k}: {v}" for k, v in value.items() if v)
    if isinstance(value, (list, tuple)):
        parts = []
        for item in value:
            if isinstance(item, dict):
                bits = [str(item.get(k)) for k in ("character", "name", "name_jp", "title") if item.get(k)]
                parts.append(" / ".join(dict.fromkeys(bits)))
            else:
                parts.append(str(item))
        return "; ".join(p for p in parts if p)
    return str(value)


def _entry(cd, track):
    """The CD facts sent with every proofreading request, capped so the transcript still fits."""
    parts = []
    title = " / ".join(str(cd.get(k)) for k in ("title", "title_jp") if cd.get(k))
    if title:
        parts.append("Drama CD: " + title)
    series = " / ".join(str(cd.get(k)) for k in ("series", "series_jp") if cd.get(k))
    if series:
        parts.append("Series: " + series)
    cast = _join(cd.get("voice_actors"))
    if cast:
        parts.append("Cast (character / voice actor): " + cast)
    if cd.get("characters"):
        parts.append("Characters: " + _join(cd.get("characters")))
    if cd.get("synopsis"):
        parts.append("Synopsis: " + str(cd["synopsis"]))
    if cd.get("tracks"):
        parts.append("Tracks: " + _join(cd["tracks"]))
    if cd.get("genres"):
        parts.append("Genres: " + _join(cd["genres"]))
    if cd.get("original_work"):
        parts.append("Based on: " + _join(cd.get("original_work")))
    if cd.get("whisper_prompt"):
        parts.append("Name and pronoun hints: " + str(cd["whisper_prompt"]))
    if track.get("path"):
        parts.append("Track: " + os.path.basename(str(track["path"])))
    text = "\n".join(parts)
    return text[:2600]


def _glossary(cd):
    return vocab.for_cd(cd)[0]


def _chunks(cues):
    """(start, end) slices: about CHUNK_CUES cues and at most CHUNK_CHARS of line text per request."""
    at = 0
    total = len(cues)
    while at < total:
        end, size = at, 0
        while end < total and end - at < CHUNK_CUES:
            n = len(cues[end].get("text") or "")
            if end > at and size + n > CHUNK_CHARS:
                break
            size += n
            end += 1
        yield at, end
        at = end


def _user_prompt(cd, track, lines, before, after):
    parts = ["CD and track facts:", _entry(cd, track), "", "Glossary (Japanese=English):",
             _glossary(cd) or "(none)"]
    if before:
        parts += ["", "Read-only lines before (do not return):", json.dumps(before, ensure_ascii=False)]
    parts += ["", "Lines to proofread:", json.dumps(lines, ensure_ascii=False)]
    if after:
        parts += ["", "Read-only lines after (do not return):", json.dumps(after, ensure_ascii=False)]
    parts += ["", f"Proofread only the {len(lines)} lines above. Reply with one JSON object: "
                  f"{{\"lines\": [ ... ]}} — exactly {len(lines)} strings in the same order; unchanged "
                  "lines exactly as given."]
    return "\n".join(parts)


def _parse(reply, n):
    """The model's lines array, or None when it isn't exactly n strings."""
    text = (reply or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I | re.S).strip()
    data = None
    for pattern in (r"\{.*\}", r"\[.*\]"):
        try:
            data = json.loads(text)
            break
        except ValueError:
            pass
        match = re.search(pattern, text, re.S)
        if match:
            try:
                data = json.loads(match.group(0))
                break
            except ValueError:
                pass
    if isinstance(data, dict):
        data = data.get("lines")
    if not isinstance(data, list) or len(data) != n or not all(isinstance(x, str) for x in data):
        return None
    return [x.strip() for x in data]


def _ask(cd, track, lines, before, after, opts, repair=False):
    user = _user_prompt(cd, track, lines, before, after)
    if repair:
        user += "\n\nYour previous reply was not valid JSON with exactly the requested number of strings. " \
                "Reply with only the JSON object now."
    base = translate.clean_base(opts.get("base_url"))
    if not opts.get("model"):
        raise translate.TranslateError("Pick a model for the local LLM first.")
    return translate._chat(base, opts.get("model"), user, max_tokens=MAX_TOKENS, system=SYSTEM_PROMPT,
                           reasoning="none")


def proofread_cues(cues, cd, track, opts, on_progress=lambda f: None, should_stop=lambda: False):
    """Proofread cue texts in chunks; timing and count are never changed. Returns
    {cues, changed, edits, skipped_chunks, retries}. A chunk the model can't answer is left
    unchanged. `edits` is the before/after of every changed cue, for the results panel."""
    out = [dict(c) for c in cues]
    edits = []
    changed = skipped = retries = 0
    total = len(cues)
    for at, end in _chunks(cues):
        if should_stop():
            raise InterruptedError
        target = [c.get("text") or "" for c in cues[at:end]]
        before = [c.get("text") or "" for c in cues[max(0, at - CONTEXT):at]]
        after = [c.get("text") or "" for c in cues[end:end + CONTEXT]]
        got = None
        for attempt in range(2):
            reply = _ask(cd, track, target, before, after, opts, repair=attempt == 1)
            got = _parse(reply, len(target))
            bad_empty = got is not None and any(not new.strip() and old.strip() for old, new in zip(target, got))
            if got is not None and not bad_empty:
                break
            got = None
            if attempt == 0:
                retries += 1
        if got is None:
            skipped += 1
        else:
            for i, (old, new) in enumerate(zip(target, got)):
                if new == old:
                    continue
                out[at + i]["text"] = new
                edits.append({"line": at + i + 1, "start": cues[at + i].get("start"),
                              "end": cues[at + i].get("end"), "before": old, "after": new})
                changed += 1
        on_progress(end / total if total else 1.0)
    return {"cues": out, "changed": changed, "edits": edits, "skipped_chunks": skipped, "retries": retries}


def _stamp():
    return time.strftime("%Y-%m-%d %H-%M-%S")


def _label(model):
    return f"proofread ({transcribe._safe_run_label(model or 'unknown')}) {_stamp()}"


def _has_english(audio_dir, track_rel):
    try:
        return any(v.get("kind") == "en" for v in transcribe.variants(audio_dir, track_rel))
    except Exception:
        return False


def proofread_track(cd, audio_dir, track, opts, on_progress=lambda f: None, should_stop=lambda: False):
    """Proofread one track's current Japanese .srt and save a new run only when something changed."""
    audio = os.path.join(archives.effective(audio_dir), track["path"])
    source = transcribe._keeper_path(audio, audio_dir)
    if not source:
        raise ValueError("This track needs a standard Japanese .srt subtitle.")
    cues = transcribe.read_subtitles(source)
    if not cues:
        raise ValueError("That subtitle has no lines.")
    got = proofread_cues(cues, cd, track, opts, on_progress, should_stop)
    if should_stop():
        raise InterruptedError
    new, changed = got["cues"], got["changed"]
    label = run = None
    if changed:
        label = _label(opts.get("model"))
        run = transcribe.save_run(audio_dir, track["path"], "jp", label, [source],
                                  text=transcribe.to_srt(new))
    english = _has_english(audio_dir, track["path"])
    return {"changes": changed, "lines": len(cues), "skipped_chunks": got["skipped_chunks"],
            "retries": got["retries"], "run": run, "label": label,
            "english": english, "english_stale": bool(changed and english), "edits": got["edits"]}


def active_job(cd_id=None):
    return next((j for j in _jobs.values() if j["state"] in ("queued", "running")
                 and (cd_id is None or j["cd_id"] == cd_id)), None)


def latest_job(cd_id):
    return next((j for j in reversed(list(_jobs.values())) if j["cd_id"] == cd_id), None)


def get_job(job_id):
    return _jobs.get(job_id)


def start(cd, opts, paths_=None):
    """Proofread the given tracks (relative paths), or every eligible track. The current Japanese .srt
    keeper is the only source; a new timestamped run becomes the keeper and the old one is kept."""
    audio_dir = archives.folder(cd.get("audio_dir"), unpack=True)
    translate.clean_base(opts.get("base_url"))
    if not opts.get("model"):
        raise ValueError("Pick a model for the local LLM first.")
    from audio import subtrans
    with _lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD's Japanese subtitles are already being proofread.")
    if transcribe.active_job(cd["id"]):
        raise RuntimeError("This CD is being transcribed — wait for that to finish before proofreading.")
    if subtrans.active_job(cd["id"]):
        raise RuntimeError("This CD's subtitles are being translated — wait for that to finish before proofreading.")
    wanted = set(paths_) if paths_ is not None else None
    eligible, skipped = [], []
    for track in transcribe.scan(audio_dir):
        if track.get("alt_mix"):
            continue
        if wanted is not None and track["path"] not in wanted:
            continue
        if not track.get("transcript"):
            if wanted is not None:
                skipped.append({"path": track["path"], "reason": "no Japanese subtitle"})
            continue
        audio = os.path.join(audio_dir, track["path"])
        if not transcribe._keeper_path(audio, audio_dir):
            if wanted is not None:
                skipped.append({"path": track["path"], "reason": "needs a standard Japanese .srt"})
            continue
        eligible.append(track)
    if not eligible:
        why = ""
        if skipped:
            why = " (" + "; ".join(f"{s['path']}: {s['reason']}" for s in skipped[:3]) + ")"
        raise ValueError("No track has a Japanese .srt to proofread" + why + ".")
    with _lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD's Japanese subtitles are already being proofread.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "proofread", "cd_id": cd["id"], "title": cd["title"],
               "state": "queued", "total": len(eligible), "done": 0, "track": None, "track_progress": 0,
               "results": [], "error": None, "cancel": False, "started": time.time(),
               "model": opts.get("model"), "skipped": skipped}
        _jobs[job["id"]] = job

    def run():
        with _run_lock:
            if job["cancel"]:
                job.update(state="cancelled", track=None, track_progress=0)
                return
            job["state"] = "running"
            try:
                for track in eligible:
                    if job["cancel"]:
                        break
                    job.update(track=track["path"], track_progress=0)
                    try:
                        res = proofread_track(cd, audio_dir, track, opts,
                                              lambda f: job.update(track_progress=round(f, 3)),
                                              lambda: job["cancel"])
                        job["results"].append({"path": track["path"], "ok": True, **res})
                    except InterruptedError:
                        break
                    except translate.TranslateError as e:     # server down: the rest would fail the same way
                        job["results"].append({"path": track["path"], "ok": False, "error": str(e)})
                        job.update(state="error", error=str(e))
                        return
                    except Exception as e:                    # keep going; report per track
                        job["results"].append({"path": track["path"], "ok": False, "error": str(e)})
                    job["done"] += 1
                job["state"] = "cancelled" if job["cancel"] else "done"
            except Exception as e:
                job.update(state="error", error=f"{type(e).__name__}: {e}")
            finally:
                job.update(track=None, track_progress=0)

    threading.Thread(target=run, daemon=True).start()
    return job
