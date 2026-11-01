"""Track summaries: a local LLM reads each track's Japanese transcript and writes a
short English summary — what happens, who is in it, the mood, and any terms worth
knowing — as ``<track>.summary.json`` beside the audio (or under data/transcripts/
when that folder can't be written to).

The Player shows the summary for the track you're on, and subtitle translation
passes it to the model as context, so lines are translated knowing the scene
(idea from dramacd-browser's track summarizer). Each track also sees the last two
tracks' summaries, so the story carries over. Jobs run one at a time.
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

EXT = ".summary.json"
MAX_CHARS = 14000       # transcript text sent per track; long tracks are cut evenly from start and end
SYSTEM = ("You summarise Japanese drama CD tracks in English for a listener who doesn't speak Japanese. "
          "Be faithful to the transcript, keep character names in romaji, don't invent events. Reply with JSON only.")
_jobs = {}
_lock = threading.Lock()
_run_lock = threading.Lock()


def paths(audio_dir, rel):
    return transcribe._transcript_paths(os.path.join(audio_dir, rel), audio_dir, EXT)


def read(audio_dir, rel):
    """The saved summary for a track, or None."""
    for p in paths(archives.effective(audio_dir), rel):
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, dict) and data.get("summary") else None
            except (OSError, ValueError):
                return None
    return None


def _text(segments):
    lines = [re.sub(r"\s+", " ", s.get("text") or "").strip() for s in segments]
    text = "\n".join(l for l in lines if l)
    if len(text) > MAX_CHARS:
        half = MAX_CHARS // 2
        text = text[:half] + "\n…\n" + text[-half:]
    return text


LISTENER = ("Assume the listener is a woman — the heroine. Lines addressed to “you” (お前, 君, あなた…) are spoken "
            "to her; in the summary call her “the listener” and use she/her.")


def female_listener(cd):
    """Otome, situation and drama CDs are heard by a heroine; BL CDs aren't."""
    return not any("BL" in (s or "") for s in [cd.get("cd_type"), *(cd.get("tags") or [])])


def build_prompt(cd, rel, text, previous):
    cast = "; ".join(f"{v.get('character')} (CV {v['name']})" if v.get("character") else v["name"]
                     for v in cd.get("voice_actors") or [] if v.get("name"))
    parts = [f"Drama CD: {cd.get('title')}" + (f" / {cd['title_jp']}" if cd.get("title_jp") else "")]
    if cast:
        parts.append(f"Cast: {cast}")
    if cd.get("synopsis"):
        parts.append(f"Story: {cd['synopsis'][:1200]}")
    if previous:
        parts.append("Earlier tracks:\n" + "\n".join(f"- {p['track']}: {p['summary']}" for p in previous[-2:]))
    heroine = female_listener(cd)
    if heroine:
        parts.append(LISTENER)
    parts.append(f"Track: {rel}\nTranscript (Japanese, one subtitle per line):\n{text}")
    parts.append('Return JSON: {"summary": "2-4 sentences in English: what happens in this track", '
                 '"characters": ["who speaks or is spoken to"], "mood": "a few words", '
                 + ('"listener": "her situation and how the characters treat her", ' if heroine else "")
                 + '"terms": {"Japanese word or nickname": "what it means here"}}')
    return "\n\n".join(parts)


def parse(reply):
    """The model's JSON, or its plain text as the summary when it ignored the format."""
    reply = translate._strip_reasoning(reply)
    m = re.search(r"\{.*\}", reply or "", re.S)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict) and str(data.get("summary") or "").strip():
                terms = data.get("terms") if isinstance(data.get("terms"), dict) else {}
                chars = data.get("characters") if isinstance(data.get("characters"), list) else []
                return {"summary": str(data["summary"]).strip(), "characters": [str(c) for c in chars if c],
                        "mood": str(data.get("mood") or "").strip(),
                        "listener": str(data.get("listener") or "").strip(),
                        "terms": {str(k): str(v) for k, v in terms.items() if k and v}}
        except ValueError:
            pass
    text = re.sub(r"```\w*|```", "", reply or "").strip()
    if not text:
        raise ValueError("the model gave an empty answer")
    return {"summary": text[:1200], "characters": [], "mood": "", "listener": "", "terms": {}}


def summarize_track(cd, audio_dir, track, opts, previous):
    source = track["transcript"] and transcribe.resolve(audio_dir, track["transcript"])
    if not source:
        raise ValueError("no transcript")
    text = _text(transcribe.read_subtitles(source))
    if not text:
        raise ValueError("the transcript has no lines")
    reply = translate._chat(translate.clean_base(opts.get("base_url")), opts.get("model"),
                            build_prompt(cd, track["path"], text, previous), max_tokens=900, system=SYSTEM)
    data = dict(parse(reply), track=track["path"], model=opts.get("model"), made=time.strftime("%Y-%m-%d"))
    for target in paths(audio_dir, track["path"]):
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target + ".part", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(target + ".part", target)
            return data
        except OSError:
            continue
    raise OSError("Couldn't save the summary anywhere")


def active_job(cd_id=None):
    return next((j for j in _jobs.values() if j["state"] in ("queued", "running")
                 and (cd_id is None or j["cd_id"] == cd_id)), None)


def latest_job(cd_id):
    return next((j for j in reversed(list(_jobs.values())) if j["cd_id"] == cd_id), None)


def get_job(job_id):
    return _jobs.get(job_id)


def start(cd, opts, paths_=None, force=False):
    """Summarise the given tracks (relative paths), or every transcribed track without a summary."""
    translate.clean_base(opts.get("base_url"))
    if not opts.get("model"):
        raise ValueError("Pick a model for the local LLM first.")
    audio_dir = archives.folder(cd["audio_dir"], unpack=True)
    tracks = [t for t in transcribe.scan(audio_dir) if t["transcript"] and not t["alt_mix"]]
    if not tracks:
        raise ValueError("There's no transcript to summarise yet — transcribe the tracks first.")
    wanted = [t for t in tracks if (paths_ is None or t["path"] in set(paths_)) and (force or not read(audio_dir, t["path"]))]
    if not wanted:
        raise ValueError("Every transcribed track already has a summary — tick “Redo” to write them again.")
    with _lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD's tracks are already being summarised.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "summarize", "cd_id": cd["id"], "title": cd["title"],
               "state": "queued", "total": len(wanted), "done": 0, "track": None, "results": [], "error": None,
               "cancel": False, "started": time.time()}
        _jobs[job["id"]] = job

    def run():
        with _run_lock:
            if job["cancel"]:
                job["state"] = "cancelled"
                return
            job["state"] = "running"
            try:
                for t in wanted:
                    if job["cancel"]:
                        break
                    job["track"] = t["path"]
                    # the tracks before this one, in order, for continuity
                    before = [read(audio_dir, x["path"]) for x in tracks[:tracks.index(t)]]
                    previous = [{"track": b["track"], "summary": b["summary"]} for b in before if b][-2:]
                    try:
                        data = summarize_track(cd, audio_dir, t, opts, previous)
                        job["results"].append({"path": t["path"], "ok": True, "summary": data["summary"]})
                    except translate.TranslateError as e:     # server down: the rest would fail the same way
                        job["results"].append({"path": t["path"], "ok": False, "error": str(e)})
                        job.update(state="error", error=str(e))
                        return
                    except Exception as e:  # keep going; report per track
                        job["results"].append({"path": t["path"], "ok": False, "error": str(e)})
                    job["done"] += 1
                job["state"] = "cancelled" if job["cancel"] else "done"
            except Exception as e:  # pragma: no cover
                job.update(state="error", error=str(e))
            finally:
                job["track"] = None

    threading.Thread(target=run, daemon=True).start()
    return job
