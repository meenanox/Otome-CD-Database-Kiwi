"""English subtitles for a CD's tracks: each track's transcript (.srt/.vtt/.lrc) is translated cue by cue
with the same engines as the Translate section — a local LLM server or a web service — and written as
``<track>.en.srt`` beside the audio (or under data/transcripts/ when that folder can't be written to).
The Player tab shows it next to the Japanese lines, or instead of them.

Timing is never touched: every English cue keeps the start/end of the Japanese cue it came from.
Jobs queue up and run one at a time, like transcription.
"""
from scanning import archives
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
LINE = 42           # characters one subtitle line shows at the player's default size
LINES = 2           # lines one cue may use
NARRATION_RUN = 3   # a run of this many speechless cue lines in a row reads as the storyteller narrating
_jobs = {}
_lock = threading.Lock()
_run_lock = threading.Lock()


SPEAKER_TAG = re.compile(r"^\s*\[[^\]\n]{1,40}\]\s*:?\s*")     # "[SPEAKER_00]:" from diarized transcripts
_QUOTED = re.compile(r"[「」『』]")
_SPOKEN_END = re.compile(r"(?:[ねよなかさぞぜわ]|です|ます|ました|でしょう|だろう|ください|ません)"
                         r"[。、…!?！？」』]*$")             # a line that ends the way speech does


def _line(seg):
    """One line of text for the translator: speaker tag dropped, line breaks joined."""
    text = re.sub(r"\s*\n\s*", " ", seg["text"]).strip()
    return SPEAKER_TAG.sub("", text, count=1) or text


def _narrates(seg):
    """True for a line that reads as the narrator telling the story, not a character speaking: no quotes, no
    question or exclamation, and it doesn't end the way a spoken line does."""
    text = (seg.get("text") or "").strip()
    if not text or SPEAKER_TAG.match(text) or _QUOTED.search(text) or re.search(r"[?!？！]", text):
        return False
    return text[-1] in "、。，…" and not _SPOKEN_END.search(text)


def narration_flags(cues):
    """Per cue: is it part of a run of narration? One storyteller line among dialogue is too weak a signal, so only
    runs of NARRATION_RUN or more are flagged."""
    flags = [_narrates(c) for c in cues]
    out = [False] * len(flags)
    i = 0
    while i < len(flags):
        j = i
        while j < len(flags) and flags[j]:
            j += 1
        if flags[i] and j - i >= NARRATION_RUN:
            out[i:j] = [True] * (j - i)
        i = max(j, i + 1)
    return out


def fit_lines(text, width=LINE, max_lines=LINES):
    """Break a translated cue into at most `max_lines` lines of about `width` characters, never dropping a word.
    A cue that already fits stays on one line; one too long for the lines allowed keeps the words and runs over.
    Among the ways to split it, a break after punctuation beats one inside a phrase, and running a little over the
    width beats cutting a name or a sentence in half."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text or len(text) <= width or max_lines < 2:
        return text
    words = text.split(" ")
    if len(words) == 1:
        return text
    best = None

    def walk(start, left, lines):
        nonlocal best
        if left == 1:
            lines = lines + [" ".join(words[start:])]
            over = sum(max(0, len(l) - width) for l in lines)
            # a break is clean after sentence or clause punctuation, tolerable after a comma, else cuts a phrase
            hard = sum(1 for l in lines[:-1] if not re.search(r"[.,!?…—:;)\]”’]$", l.rstrip()))
            soft = sum(1 for l in lines[:-1] if re.search(r",$", l.rstrip()))
            score = over * 3 + hard * 10 + soft * 3 + max(len(l) for l in lines) * 0.05
            if best is None or score < best[0]:
                best = (score, lines)
            return
        for end in range(start + 1, len(words) - left + 2):
            walk(end, left - 1, lines + [" ".join(words[start:end])])

    for parts in range(2, min(max_lines, len(words)) + 1):
        walk(0, parts, [])
    return "\n".join(best[1]) if best else text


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
    narrates = narration_flags(cues)
    out = []
    for at in range(0, len(lines), CHUNK):
        if should_stop():
            raise InterruptedError
        chunk = lines[at:at + CHUNK]
        # the narrator's lines, numbered within this request, so the model doesn't give them a character's voice
        narr = [i - at + 1 for i in range(at, at + len(chunk)) if narrates[i]]
        got = translate.translate(chunk, engine, style="subtitles",
                                  context=lines[max(0, at - CONTEXT):at] or None, narration=narr or None, **opts)
        for g, orig in zip(got, chunk):
            text = (g or "").strip()
            out.append(fit_lines(text) if text else orig)
        on_progress(len(out) / len(lines))
    return [{"start": c["start"], "end": c["end"], "text": t} for c, t in zip(cues, out)]


def _learning_pairs(audio_dir, track, cues, english):
    """(Japanese, English) pairs for learning names, leaving out the lines the transcription was unsure of."""
    unsure = {round(f["start"], 2) for f in transcribe.read_review(audio_dir, track["path"])}
    return [(_line(c), e["text"]) for c, e in zip(cues, english) if round(c["start"], 2) not in unsure]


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
    on_pairs(_learning_pairs(audio_dir, track, cues, english))
    srt = transcribe.to_srt(english)
    audio = os.path.join(audio_dir, track["path"])
    # the run becomes the keeper .en.srt; the translation it replaces is kept, and the index remembers which
    # Japanese variant this one came from, so promoting another JP can mark it stale
    target = transcribe.save_run(audio_dir, track["path"], "en", opts.get("model") or engine,
                                 transcribe._transcript_paths(audio, audio_dir, transcribe.TRANSLATION_EXT),
                                 text=srt)
    return {"cues": len(cues), "file": target}


def active_job(cd_id=None):
    return next((j for j in _jobs.values() if j["state"] in ("queued", "running")
                 and (cd_id is None or j["cd_id"] == cd_id)), None)


def latest_job(cd_id):
    return next((j for j in reversed(list(_jobs.values())) if j["cd_id"] == cd_id), None)


def get_job(job_id):
    return _jobs.get(job_id)


def jobs(limit=12):
    """Every queued/running job first, then the most recent finished ones."""
    live = [j for j in _jobs.values() if j["state"] in ("queued", "running")]
    done = [j for j in reversed(list(_jobs.values())) if j["state"] not in ("queued", "running")]
    return live + done[:limit]


def _wanted(audio_dir, paths):
    """The tracks to work on: the given relative paths, or every track that isn't the other mix of one."""
    tracks = [t for t in transcribe.scan(audio_dir) if not t["alt_mix"]]
    if paths is not None:
        tracks = [t for t in tracks if t["path"] in set(paths)]
    return tracks


def start(cd, engine, opts, paths=None, force=False, learn=True, mine=False, transcribe_first=False, mine_opts=None):
    """Translate the given tracks (relative paths), or every track that has a transcript but no English yet.
    With a local LLM, `learn` has it note the names it used after each track, for the CD's glossary, and `mine`
    first reads the CD's details and whole script for glossary + tone (once the job's turn comes, not when queued).
    `transcribe_first` makes Japanese subtitles for the tracks that have none, waits for them, then goes on.
    `mine_opts` ({base_url, model}) is a different LLM for the mining step; without it mining uses the translator's."""
    from audio import proofread
    if proofread.active_job(cd.get("id")):
        raise RuntimeError("This CD's Japanese subtitles are being proofread — wait for that to finish.")
    learn = learn and engine == "llm"
    mine = mine and engine == "llm"
    if engine == "llm":
        translate.clean_base(opts.get("base_url"))
        if not opts.get("model"):
            raise ValueError("Pick a model for the local LLM first.")
    if mine and mine_opts:
        translate.clean_base(mine_opts.get("base_url"))
        if not mine_opts.get("model"):
            raise ValueError("Pick a model for mining first.")
    audio_dir = archives.folder(cd["audio_dir"], unpack=True)
    wanted = _wanted(audio_dir, paths)
    # a WAV/MP3 copy of a track ("format_of") is subtitled through the original, not on its own
    need_tx = [t["path"] for t in wanted if not t["transcript"] and not t.get("format_of")] if transcribe_first else []
    tracks = {t["path"]: t for t in wanted if t["transcript"]}
    todo = [p for p, t in tracks.items() if force or not t["translation"]]
    if not todo and not need_tx:
        if transcribe_first and not wanted:
            raise ValueError("No audio tracks to transcribe in this CD's folder.")
        if not tracks:
            raise ValueError("There's no transcript to translate yet — transcribe the track first." if paths is None
                             else "That track has no transcript to translate.")
        raise ValueError("Every track with a transcript already has English subtitles — tick “Redo” to translate again.")
    with _lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD's subtitles are already being translated.")
        tx_job = None
        if need_tx:      # join a transcription already running for this CD, or start one for the missing tracks
            tx_job = transcribe.active_job(cd["id"]) or transcribe.start(cd, need_tx)
        job = {"id": uuid.uuid4().hex[:12], "kind": "subtrans", "cd_id": cd["id"], "title": cd["title"],
               "state": "queued", "engine": translate.engine_name(engine, opts), "total": len(todo) + len(need_tx),
               "done": 0, "track": None, "track_progress": 0, "results": [], "error": None, "cancel": False,
               "phase": None, "mine": mine, "glossary_added": 0, "tone_added": 0, "vocab_error": None,
               "tx_job": tx_job and tx_job["id"], "started": time.time()}
        _jobs[job["id"]] = job

    def wait_for_transcripts():
        """Wait (outside the run lock, so other CDs translate meanwhile) for Japanese subtitles, then re-plan."""
        nonlocal tracks, todo
        while tx_job["state"] in ("queued", "running"):
            if job["cancel"]:
                tx_job["cancel"] = True
                return
            job["phase"] = ("Transcription queued…" if tx_job["state"] == "queued" else
                            f"Transcribing track {min(tx_job['done'] + 1, tx_job['total'])}/{tx_job['total']} first "
                            f"· {round(100 * (tx_job.get('track_progress') or 0))}%")
            time.sleep(1)
        job["phase"] = None
        tracks = {t["path"]: t for t in _wanted(audio_dir, paths) if t["transcript"]}
        todo = [p for p, t in tracks.items() if force or not t["translation"]]
        job["total"] = len(todo)
        bad = [r for r in tx_job["results"] if not r["ok"]]
        if tx_job["state"] == "error" or bad:
            job["tx_error"] = tx_job.get("error") or f"{len(bad)} track{'' if len(bad) == 1 else 's'} couldn't be transcribed"

    def run():
        if tx_job:
            wait_for_transcripts()
            if not todo and not job["cancel"]:
                job.update(state="error" if job.get("tx_error") else "done", error=job.get("tx_error"),
                           finished=time.time())
                return
        with _run_lock:
            if job["cancel"]:
                job.update(state="cancelled", phase=None, finished=time.time())
                return
            job["state"] = "running"
            try:
                if mine:
                    vocab.mine_now(db.get_cd(cd["id"]) or cd, mine_opts or opts, job)     # failure isn't fatal: translate anyway
                for rel in todo:
                    if job["cancel"]:
                        break
                    job.update(track=rel, track_progress=0)
                    track_opts = dict(opts)
                    if engine == "llm":      # re-read every track, so names learned from the last one are used on this one
                        track_opts["glossary"], track_opts["tone"] = vocab.for_cd(db.get_cd(cd["id"]) or cd)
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
