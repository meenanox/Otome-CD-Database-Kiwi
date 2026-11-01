"""English subtitles for a CD's tracks: each track's transcript (.srt/.vtt/.lrc) is translated cue by cue
with the same engines as the Translate section — a local LLM server or a web service — and written as
``<track>.en.srt`` beside the audio (or under data/transcripts/ when that folder can't be written to).
The Player tab shows it next to the Japanese lines, or instead of them.

Timing is never touched: every English cue keeps the start/end of the Japanese cue it came from.
Jobs queue up and run one at a time, like transcription.
"""
from scanning import archives
from audio import summarize
import os
import re
import threading
import time
import uuid

from core import db
from audio import transcribe
from audio import translate
from audio import vocab

CHUNK = 20          # cues per request: small enough for a local model to keep count, big enough to share context
CONTEXT = 4         # cues before a chunk shown to the model so pronouns and omitted subjects carry over
FALLBACK_LENGTH = 4.0   # seconds a last .lrc line is shown when the file gives no end
_jobs = {}
_lock = threading.Lock()
_run_lock = threading.Lock()


SPEAKER_TAG = re.compile(r"^\s*\[[^\]\n]{1,40}\]\s*:?\s*")     # "[SPEAKER_00]:" from diarized transcripts


def _line(seg):
    """One line of text for the translator: speaker tag dropped, line breaks joined."""
    text = re.sub(r"\s*\n\s*", " ", seg["text"]).strip()
    return SPEAKER_TAG.sub("", text, count=1) or text


def timed_cues(segments):
    """Segments with a start time, each with an end (.lrc has none; plain-text scripts have no times at all)."""
    cues = []
    for s in segments:
        if s.get("start") is None:
            raise ValueError("that transcript is a plain script with no timing, so it can't follow the audio")
        end = s["end"] if s.get("end") is not None else s["start"] + FALLBACK_LENGTH
        cues.append({"start": s["start"], "end": max(end, s["start"]), "text": s["text"]})
    return cues


def translate_cues(cues, engine, opts, on_progress=lambda f: None, should_stop=lambda: False):
    """Cues → English cues with the same timing. A line the translator leaves empty keeps its original text."""
    lines = [_line(c) for c in cues]
    out = []
    for at in range(0, len(lines), CHUNK):
        if should_stop():
            raise InterruptedError
        chunk = lines[at:at + CHUNK]
        got = translate.translate(chunk, engine, style="subtitles",
                                  context=lines[max(0, at - CONTEXT):at] or None, **opts)
        out += [(g or "").strip() or orig for g, orig in zip(got, chunk)]
        on_progress(len(out) / len(lines))
    return [{"start": c["start"], "end": c["end"], "text": t} for c, t in zip(cues, out)]


def translate_track(audio_dir, track, engine, opts, on_progress=lambda f: None, should_stop=lambda: False,
                    on_pairs=lambda pairs: None):
    """Translate one scanned track's transcript and write its .en.srt. on_pairs gets [(japanese, english)] once done."""
    source = track["transcript"] and transcribe.resolve(audio_dir, track["transcript"])
    if not source:
        raise ValueError("no transcript to translate")
    cues = timed_cues(transcribe.read_subtitles(source))
    if not cues:
        raise ValueError("the transcript has no lines")
    english = translate_cues(cues, engine, opts, on_progress, should_stop)
    on_pairs([(_line(c), e["text"]) for c, e in zip(cues, english)])
    srt = transcribe.to_srt(english)
    audio = os.path.join(audio_dir, track["path"])
    for target in transcribe._transcript_paths(audio, audio_dir, transcribe.TRANSLATION_EXT):
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            tmp = target + ".part"
            with open(tmp, "w", encoding="utf-8") as f:     # never leave half a file for the player to find
                f.write(srt)
            os.replace(tmp, target)
            return {"cues": len(cues), "file": target}
        except OSError:
            continue
    raise OSError("Couldn't write the English subtitles anywhere")


def active_job(cd_id=None):
    return next((j for j in _jobs.values() if j["state"] in ("queued", "running")
                 and (cd_id is None or j["cd_id"] == cd_id)), None)


def latest_job(cd_id):
    return next((j for j in reversed(list(_jobs.values())) if j["cd_id"] == cd_id), None)


def get_job(job_id):
    return _jobs.get(job_id)


def start(cd, engine, opts, paths=None, force=False, learn=True):
    """Translate the given tracks (relative paths), or every track that has a transcript but no English yet.
    With a local LLM, `learn` has it note the names it used after each track, for the CD's glossary."""
    learn = learn and engine == "llm"
    if engine == "llm":
        translate.clean_base(opts.get("base_url"))
        if not opts.get("model"):
            raise ValueError("Pick a model for the local LLM first.")
    audio_dir = archives.folder(cd["audio_dir"], unpack=True)
    tracks = {t["path"]: t for t in transcribe.scan(audio_dir) if t["transcript"] and not t["alt_mix"]}
    if paths is not None:
        tracks = {p: t for p, t in tracks.items() if p in set(paths)}
    todo = [p for p, t in tracks.items() if force or not t["translation"]]
    if not todo:
        if not tracks:
            raise ValueError("There's no transcript to translate yet — transcribe the track first." if paths is None
                             else "That track has no transcript to translate.")
        raise ValueError("Every track with a transcript already has English subtitles — tick “Redo” to translate again.")
    with _lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD's subtitles are already being translated.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "subtrans", "cd_id": cd["id"], "title": cd["title"],
               "state": "queued", "engine": translate.engine_name(engine, opts), "total": len(todo), "done": 0,
               "track": None, "track_progress": 0, "results": [], "error": None, "cancel": False,
               "started": time.time()}
        _jobs[job["id"]] = job

    def run():
        with _run_lock:
            if job["cancel"]:
                job["state"] = "cancelled"
                return
            job["state"] = "running"
            try:
                for rel in todo:
                    if job["cancel"]:
                        break
                    job.update(track=rel, track_progress=0)
                    track_opts = dict(opts)
                    if engine == "llm":      # re-read every track, so names learned from the last one are used on this one
                        track_opts["glossary"], track_opts["tone"] = vocab.for_cd(db.get_cd(cd["id"]) or cd)
                        summ = summarize.read(audio_dir, rel)      # what happens in this track, if summarised
                        if summ:
                            track_opts["tone"] = "\n".join(x for x in (track_opts["tone"], "What happens in this track: "
                                                                       + summ["summary"]) if x)
                    learned = []
                    try:
                        res = translate_track(audio_dir, tracks[rel], engine, track_opts,
                                              lambda f: job.update(track_progress=round(f, 3)),
                                              lambda: job["cancel"], learned.extend)
                        if learn and learned:
                            res["learned"] = vocab.learn(cd["id"], learned, opts.get("base_url"), opts.get("model"))
                        job["results"].append({"path": rel, "ok": True, **res})
                    except InterruptedError:
                        break
                    except translate.TranslateError as e:     # the server is down: the rest would fail the same way
                        job["results"].append({"path": rel, "ok": False, "error": str(e)})
                        job.update(state="error", error=str(e))
                        return
                    except (ValueError, OSError) as e:
                        job["results"].append({"path": rel, "ok": False, "error": str(e)})
                    job["done"] += 1
                job["state"] = "cancelled" if job["cancel"] else "done"
            except Exception as e:
                job.update(state="error", error=f"{type(e).__name__}: {e}")
            finally:
                job.update(track=None, finished=time.time())

    threading.Thread(target=run, daemon=True).start()
    return job
