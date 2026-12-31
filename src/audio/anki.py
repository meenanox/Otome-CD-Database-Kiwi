"""Anki mining: put a drama CD line on the card Yomitan just made, through AnkiConnect.

How it's used: in the Player, hover a word with Yomitan (Shift) and add it (Alt+E). Yomitan makes the Lapis
note with the word, reading, definitions and pitch, and leaves the sentence audio, picture and misc info empty.
mine() then finds that note (a recently edited note whose sentence is one of this track's lines) and fills in:

  SentenceAudio  [sound:otome_<cd>_tr03_<ms>.mp3]: the line, cut from the track with FFmpeg
  Picture        <img src="otome_cover_<cd>.jpg">: the CD's cover (uploaded once per CD)
  MiscInfo       CD title · track · time, and the English line when the track has one
  tags           CD::<title>  Track03  OtomeAudioWeb (OtomeAudioApp when the phone mines)

and moves its cards to the CD deck (MiningGroups::OTOME-AUDIO by default). Settings live in data/anki.json.
"""
import base64
import html
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from audio import optional_tools as tools
from core import db

SETTINGS_PATH = os.path.join(db.DATA_DIR, "anki.json")
DEFAULTS = {
    "url": "http://127.0.0.1:8765",
    "deck": "MiningGroups::OTOME-AUDIO",
    "model": "Lapis",
    "pad_before": 0.25,         # seconds of audio kept before / after the line
    "pad_after": 0.4,
    "auto": True,               # the Player checks for a new card every few seconds while a track is open
    "field_sentence": "Sentence",
    "field_audio": "SentenceAudio",
    "field_picture": "Picture",
    "field_misc": "MiscInfo",
    "yomitan_url": "http://127.0.0.1:19633",    # the Yomitan API (hold-to-mine): Yomitan renders the word's fields
    "card_format": "WORD",                      # which of Yomitan's card formats the word picker copies
    "engine": "auto",           # word picker: "auto" (Yomitan's API when it answers, else built-in), "builtin", "yomitan"
}
FIELD_KEYS = ("field_sentence", "field_audio", "field_picture", "field_misc")
SOURCES = {"web": "OtomeAudioWeb", "app": "OtomeAudioApp"}
DONE_TAGS = tuple(SOURCES.values())
PRESTUDY_TAG = "OtomeCD::PRESTUDY::"    # with the CD's title: made by Learning → Pre-study, not mined
RECENT = {True: 180, False: 1800}       # auto / button: how many seconds back a note may have been edited
MIN_MATCH = 3                           # characters: shorter sentences ("はい") would match too much


class AnkiError(Exception):
    pass


# ---------------------------------------------------------------- settings

def get_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return s


def save_settings(data):
    s = get_settings()
    for k, v in (data or {}).items():
        if k not in DEFAULTS:
            continue
        if k in ("pad_before", "pad_after"):
            try:
                v = max(0.0, min(3.0, float(v)))
            except (TypeError, ValueError):
                raise ValueError("Padding must be a number of seconds")
        elif k == "auto":
            v = bool(v)
        elif k == "engine":
            if v not in ("auto", "builtin", "yomitan"):
                raise ValueError("Unknown dictionary choice")
        else:
            v = str(v or "").strip()
            if not v:
                raise ValueError(f"{k.replace('field_', '').replace('_', ' ').capitalize()} can't be empty")
            if k in ("url", "yomitan_url") and not re.match(r"https?://", v):
                v = "http://" + v
        s[k] = v
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2, ensure_ascii=False)
    return s


# ---------------------------------------------------------------- AnkiConnect

def call(action, settings=None, **params):
    url = (settings or get_settings())["url"]
    body = json.dumps({"action": action, "version": 6, "params": params}).encode("utf-8")
    req = urllib.request.Request(url, body, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            out = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError:
        out = None          # something that isn't AnkiConnect (it answers 200 even for errors)
    except (urllib.error.URLError, OSError):
        raise AnkiError(f"Anki isn't answering at {url}. Open Anki (with the AnkiConnect add-on) and try again.")
    except ValueError:
        out = None
    if not isinstance(out, dict) or "result" not in out or "error" not in out:
        raise AnkiError(f"Something other than AnkiConnect is answering at {url}. "
                        "Check the address in the Anki settings (AnkiConnect normally uses port 8765).")
    if out["error"]:
        raise AnkiError(f"AnkiConnect: {out['error']}")
    return out["result"]


def yomitan(path, body, settings=None):
    """One call to the Yomitan API (yomidevs/yomitan-api), which Yomitan runs while the browser is open."""
    url = (settings or get_settings())["yomitan_url"].rstrip("/") + "/" + path
    req = urllib.request.Request(url, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as e:
        raise AnkiError(f"Yomitan API: {e.code} {e.reason} for {path}")
    except (urllib.error.URLError, OSError):
        raise AnkiError("Yomitan isn't answering. Open Firefox with Yomitan, and turn on Yomitan's settings → "
                        "General → Enable Yomitan API (it needs the yomitan-api helper installed once).")
    except ValueError:
        raise AnkiError(f"Yomitan API sent something that isn't JSON for {path}.")


def status_or_raise():
    """Raise AnkiError when AnkiConnect isn't answering."""
    call("version")


def status():
    """What the Anki panel shows: connected?, the deck and note type, missing fields, FFmpeg."""
    s = get_settings()
    out = {"settings": s, "ffmpeg": bool(tools.find("ffmpeg")), "connected": False, "error": None,
           "decks": [], "models": [], "deck_ok": False, "model_ok": False, "missing_fields": []}
    try:
        out["version"] = call("version", s)
        out["decks"] = sorted(call("deckNames", s))
        out["models"] = sorted(call("modelNames", s))
        out["connected"] = True
    except AnkiError as e:
        out["error"] = str(e)
        return out
    try:
        out["yomitan"] = yomitan("yomitanVersion", {}, s)
    except AnkiError as e:
        out["yomitan_error"] = str(e)
    out["deck_ok"] = s["deck"] in out["decks"]
    out["model_ok"] = s["model"] in out["models"]
    if out["model_ok"]:
        have = set(call("modelFieldNames", s, modelName=s["model"]))
        out["missing_fields"] = [s[k] for k in FIELD_KEYS if s[k] not in have]
    return out


# ---------------------------------------------------------------- matching a note to a line

_PUNCT = re.compile(r"[\s　、。，．,.!?！？…‥・「」『』【】（）()\[\]〈〉《》\"'“”‘’♪☆★～〜:：;；/／-]+")


def plain(text):
    """A field's text without HTML: <br> becomes a line break, tags go, entities are decoded."""
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def norm(text):
    return _PUNCT.sub("", plain(text))


def _sentence_keys(sentence):
    """The sentence and, for a GSM-style "Speaker<br>line", the line alone."""
    keys = [norm(sentence)]
    parts = [p for p in plain(sentence).split("\n") if p.strip()]
    if len(parts) > 1:
        keys.append(norm(parts[-1]))
    return [k for k in keys if len(k) >= MIN_MATCH]


def match_line(sentence, segments, t=None):
    """Index of the line in segments that this note's sentence came from, or None.

    Yomitan cuts a sentence at 。！？…, so the sentence is often part of a line; a line that's part of a longer
    sentence counts too. Several matches: the one nearest the playhead (t)."""
    keys = _sentence_keys(sentence)
    if not keys:
        return None
    hits = []
    for i, seg in enumerate(segments):
        line = norm(seg.get("text"))
        if len(line) < MIN_MATCH:
            continue
        if any(k in line or (line in k and len(line) * 2 >= len(k)) for k in keys):
            hits.append(i)
    if not hits:
        return None
    if t is None:
        return hits[0]
    return min(hits, key=lambda i: abs((segments[i].get("start") or 0) - t))


def find_note(segments, settings, t=None, auto=False, note_id=None):
    """(note, line index) for the newest recently edited note whose sentence is one of these lines."""
    if note_id:
        notes = call("notesInfo", settings, notes=[int(note_id)])
    else:
        query = f'"note:{settings["model"]}" edited:1 ' + " ".join(f"-tag:{t_}" for t_ in DONE_TAGS)
        ids = sorted(call("findNotes", settings, query=query), reverse=True)[:40]
        notes = call("notesInfo", settings, notes=ids) if ids else []
        cutoff = time.time() - RECENT[auto]
        notes = [n for n in notes if not n.get("mod") or n["mod"] >= cutoff]
        notes.sort(key=lambda n: (n.get("mod") or 0, n.get("noteId") or 0), reverse=True)
    field = settings["field_sentence"]
    for n in notes:
        sentence = ((n.get("fields") or {}).get(field) or {}).get("value", "")
        i = match_line(sentence, segments, t)
        if i is not None:
            return n, i
    return None, None


# ---------------------------------------------------------------- media

def _run_ffmpeg(args):
    ffmpeg = tools.find("ffmpeg")
    if not ffmpeg:
        raise AnkiError("FFmpeg isn't installed, and it's needed to cut the line's audio "
                        "(Maintenance → Tools & catalogs).")
    r = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y"] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise AnkiError(f"FFmpeg failed: {r.stderr.strip()[-300:]}")


def clip(path, start, end, settings):
    """MP3 bytes of path from start to end (seconds), with the padding around it."""
    a = max(0.0, float(start) - settings["pad_before"])
    b = float(end if end is not None else start + 4) + settings["pad_after"]
    fd, out = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        _run_ffmpeg(["-ss", f"{a:.3f}", "-t", f"{max(0.3, b - a):.3f}", "-i", path, "-vn", "-map_metadata", "-1",
                     "-c:a", "libmp3lame", "-q:a", "4", out])
        with open(out, "rb") as f:
            data = f.read()
    finally:
        os.remove(out)
    if not data:
        raise AnkiError("FFmpeg made an empty clip — is the line's time past the end of the track?")
    return data


def cover_bytes(cd):
    """The CD cover as a JPEG at most 800 px wide (the original file if FFmpeg can't shrink it), or None."""
    name = cd.get("cover_path")
    full = name and os.path.join(db.COVERS_DIR, os.path.basename(name))
    if not full or not os.path.isfile(full):
        return None
    fd, out = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        _run_ffmpeg(["-i", full, "-vf", "scale='min(800,iw)':-2", "-frames:v", "1", "-q:v", "3", out])
        with open(out, "rb") as f:
            data = f.read()
        if data:
            return data
    except AnkiError:
        pass
    finally:
        os.remove(out)
    with open(full, "rb") as f:
        return f.read()


def store(name, data, settings):
    return call("storeMediaFile", settings, filename=name, data=base64.b64encode(data).decode("ascii"))


# ---------------------------------------------------------------- tags and misc info

def tag_safe(text):
    """One Anki tag: no spaces (they split tags) and none of the characters Lapis can't put in a class name."""
    text = re.sub(r"[\"'<>&`{}]", "", text or "")
    text = re.sub(r"\s+", "_", text.strip())
    return re.sub(r"_+", "_", text).strip("_:") or "Untitled"


def track_number(track_path, index=None):
    """The number a track's file starts with ("03 Prologue.mp3" → 3), else its place in the CD."""
    name = os.path.basename(track_path or "")
    m = re.match(r"(\d{1,3})(?!\d)", name) or re.search(r"(?i)\b(?:tr|track)[\s._-]*(\d{1,3})(?!\d)", name)
    if m:
        return int(m.group(1))
    return index if index else None


def tags_for(cd, track_no, source="web"):
    tags = ["CD::" + tag_safe(cd.get("title"))]
    if track_no:
        tags.append(f"Track{int(track_no):02d}")
    tags.append(SOURCES.get(source, SOURCES["web"]))
    return tags


def clock(sec):
    sec = int(sec or 0)
    return f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def misc_info(cd, track_path, track_no, start, english=None):
    track = os.path.splitext(os.path.basename(track_path or ""))[0]
    where = " · ".join(x for x in (f"Track {int(track_no):02d}" if track_no else "", track, clock(start)) if x)
    out = f"{html.escape(cd.get('title') or '')}<br>{html.escape(where)}"
    if english:
        out += f"<br>EN: {html.escape(english)}"
    return out


def english_for(segments, en, i):
    """The English cue for Japanese line i: same position when the files pair up, else by start time."""
    if not en:
        return None
    if len(en) == len(segments):
        return en[i].get("text")
    start = segments[i].get("start")
    if start is None:
        return None
    best = [e for e in en if e.get("start") is not None and e["start"] <= start + 0.05]
    return best[-1]["text"] if best else None


# ---------------------------------------------------------------- mining

def _line_fields(cd, audio_path, track_path, segments, en, i, track_index, source, s, media=None):
    """What every mined card gets from the CD: the line's clip, the cover, the source line and the tags.
    The clip and cover go to Anki right away, or into media ({name: bytes}) when it's given (the phone)."""
    put = (lambda name, data: media.__setitem__(name, data)) if media is not None else         (lambda name, data: store(name, data, s))
    seg = segments[i]
    if seg.get("start") is None:
        raise AnkiError("That line has no time in the subtitles, so its audio can't be cut.")
    no = track_number(track_path, track_index)
    audio_name = f"otome_{cd['id']}_tr{no or 0:02d}_{int(round(seg['start'] * 1000))}.mp3"
    put(audio_name, clip(audio_path, seg["start"], seg.get("end"), s))
    fields = {s["field_audio"]: f"[sound:{audio_name}]",
              s["field_misc"]: misc_info(cd, track_path, no, seg["start"], english_for(segments, en, i))}
    cover = cover_bytes(cd)
    if cover:
        cover_name = f"otome_cover_{cd['id']}.jpg"
        put(cover_name, cover)
        fields[s["field_picture"]] = f'<img src="{cover_name}">'
    return fields, tags_for(cd, no, source), {"line": seg.get("text"), "line_index": i, "start": seg["start"],
                                              "audio": audio_name, "picture": bool(cover)}


def _to_deck(cards, s):
    if not (s["deck"] and cards):
        return None
    call("createDeck", s, deck=s["deck"])        # no-op when it exists
    call("changeDeck", s, cards=cards, deck=s["deck"])
    return s["deck"]


def mine(cd, audio_path, track_path, segments, en=None, t=None, track_index=None, source="web",
         auto=False, note_id=None):
    """Fill in the newest card Yomitan made from a line of this track. Returns {"matched": False} when auto
    finds nothing new."""
    s = get_settings()
    if not segments:
        raise AnkiError("This track has no Japanese subtitles to match the card against.")
    note, i = find_note(segments, s, t, auto, note_id)
    if note is None:
        if auto:
            return {"matched": False}
        raise AnkiError("No new card matches a line of this track. Hold a word in the subtitles to make one, "
                        "or add it with Yomitan (Shift-hover, Alt+E) and press Mine.")
    have = set((note.get("fields") or {}).keys())
    missing = [s[k] for k in ("field_audio", "field_picture", "field_misc") if s[k] not in have]
    if missing:
        raise AnkiError(f"The card's note type ({note.get('modelName')}) has no {', '.join(missing)} field. "
                        "Pick the right field names in the Anki settings.")
    fields, tags, info = _line_fields(cd, audio_path, track_path, segments, en, i, track_index, source, s)
    call("updateNoteFields", s, note={"id": note["noteId"], "fields": fields})
    call("addTags", s, notes=[note["noteId"]], tags=" ".join(tags))
    deck = _to_deck(note.get("cards"), s)
    expr = plain(((note.get("fields") or {}).get("Expression") or {}).get("value", ""))
    return {"matched": True, "note_id": note["noteId"], "expression": expr, "tags": tags, "deck": deck, **info}


# ---------------------------------------------------------------- word picker: the app makes the whole card

_MARKER = re.compile(r"\{([^{}]+)\}")


def card_format(s):
    """Yomitan's card format for words (by name, else the first term format): deck, model, field templates."""
    formats = yomitan("ankiCardFormats", {}, s) or []
    if not isinstance(formats, list) or not all(isinstance(f, dict) for f in formats):
        raise AnkiError("Something other than Yomitan is answering at its address. Check it in the Anki settings.")
    terms = [f for f in formats if f.get("type", "term") == "term"]
    want = (s.get("card_format") or "").strip().lower()
    fmt = next((f for f in terms if (f.get("name") or "").lower() == want), terms[0] if terms else None)
    if not fmt:
        raise AnkiError("Yomitan has no Anki card format for words. Set one up in Yomitan's Anki settings.")
    return fmt


def render(template, values):
    return _MARKER.sub(lambda m: values.get(m.group(1), "") or "", template or "")


def _sentence(line, start, end):
    return html.escape(line[:start]) + f"<b>{html.escape(line[start:end])}</b>" + html.escape(line[end:])


def _yomitan_fields(line, start, end, s, media=None):
    """The card through the Yomitan API: your own WORD format, dictionaries, pitch and word audio."""
    text = line[start:end]
    fmt = card_format(s)
    templates = {k: (v or {}).get("value", "") for k, v in (fmt.get("fields") or {}).items()}
    markers = sorted({m for v in templates.values() for m in _MARKER.findall(v)} | {"expression", "cloze-body"})
    res = yomitan("ankiFields", {"text": text, "type": "term", "markers": markers, "maxEntries": 1,
                                 "includeMedia": True}, s) or {}
    entries = res.get("fields") or []
    if not entries:
        raise AnkiError(f"Yomitan found no word in 「{text}」.")
    entry = entries[0]
    body = entry.get("cloze-body") or ""
    if body and line[start:].startswith(body):      # Yomitan's match (押し通らせて) can run past the picked word
        end = start + len(body)
    values = dict(entry)
    # Yomitan only saw the word, so the sentence parts come from the whole line
    values.update({"cloze-prefix": html.escape(line[:start]), "cloze-body": html.escape(line[start:end]),
                   "cloze-suffix": html.escape(line[end:]), "sentence": html.escape(line),
                   "sentence-furigana": "", "popup-selection-text": ""})
    fields = {k: render(v, values) for k, v in templates.items()}
    for m in (res.get("audioMedia") or []) + (res.get("dictionaryMedia") or []):
        if m.get("ankiFilename") and m.get("content"):
            if media is not None:
                media[m["ankiFilename"]] = base64.b64decode(m["content"])
            else:
                call("storeMediaFile", s, filename=m["ankiFilename"], data=m["content"])
    return fields, fmt.get("model") or s["model"], plain(entry.get("expression") or text), end


def _dict_fields(line, start, end, s, headword=None):
    """The card from the built-in dictionaries (Jitendex + JPDB), with Lapis' field names. No word audio: that
    comes with Yomitan's API, which fetches it the way Yomitan always does.
    headword (spelling, reading, meanings) is the word as Jiten found it (pre-study): it's looked up as written,
    so the card keeps that spelling (こっち, not 此方), and Jiten's meanings fill in when the dictionary has none."""
    from audio import dictionary
    if not dictionary.installed("jitendex"):
        raise AnkiError("Install the dictionaries first: 📖 Learning → Setup → Dictionaries & mining.")
    if headword:
        word, reading, meanings = (list(headword) + [None, None])[:3]
        e = dictionary.entry_by_word(word, reading)
        if not e:
            reading = reading or word
            gloss = "<ol>" + "".join(f"<li>{html.escape(m)}</li>" for m in (meanings or [])) + "</ol>"
            fields = {"Expression": word, "ExpressionFurigana": dictionary.furigana_plain(word, reading),
                      "ExpressionReading": reading, "MainDefinition": gloss, "Glossary": gloss,
                      "SelectionText": "", "SentenceFurigana": ""}
            return fields, s["model"], word, end
        freq = dictionary.frequency(e["expr"], e["reading"])
        freq = "" if freq is None else str(freq)
        return ({"Expression": e["expr"], "ExpressionFurigana": dictionary.furigana_plain(e["expr"], e["reading"]),
                 "ExpressionReading": e["reading"], "MainDefinition": dictionary.glossary_html(e, with_tags=False),
                 "Glossary": dictionary.glossary_html(e), "Frequency": freq, "FreqSort": freq,
                 "SelectionText": "", "SentenceFurigana": ""}, s["model"], e["expr"], end)
    m = dictionary.entry_for(line, start, end)
    if not m:
        raise AnkiError(f"「{line[start:end]}」 isn't in the dictionary.")
    e = m["entry"]
    if m["start"] == start:
        end = max(end, m["end"])
    freq = "" if m["freq"] is None else str(m["freq"])
    fields = {"Expression": e["expr"], "ExpressionFurigana": dictionary.furigana_plain(e["expr"], e["reading"]),
              "ExpressionReading": e["reading"], "MainDefinition": dictionary.glossary_html(e, with_tags=False),
              "Glossary": dictionary.glossary_html(e), "Frequency": freq, "FreqSort": freq,
              "SelectionText": "", "SentenceFurigana": ""}
    return fields, s["model"], e["expr"], end


def can_make_or_raise():
    """Raise AnkiError when no card could be made at all: no FFmpeg to cut the audio, or nothing to look words up in."""
    if not tools.find("ffmpeg"):
        raise AnkiError("FFmpeg isn't installed, and it's needed to cut the line's audio (Maintenance → Tools & catalogs).")
    from audio import dictionary
    s = get_settings()
    engine = s.get("engine", "auto")
    if engine != "yomitan" and dictionary.installed("jitendex"):
        return
    try:
        if engine == "builtin":
            raise AnkiError("the built-in dictionary isn't installed")
        card_format(s)
    except AnkiError:
        if engine == "yomitan":
            raise
        raise AnkiError("Making cards needs a dictionary. Install one in 📖 Learning → Setup → Dictionaries & mining"
                        + ("." if engine == "builtin" else ", or open the browser with Yomitan's API on."))


def build_pick(cd, audio_path, track_path, segments, line_index, start, end, en=None, track_index=None,
               source="web", engine=None, media=None, headword=None):
    """The word picker's card for the word at line[start:end], looked up with Yomitan when its API is on (your
    own card format and pitch), else with the built-in dictionaries, with this line's audio and cover.
    Returns {fields, model, expression, tags, deck, info}; with media given, the files are collected there
    instead of sent to Anki (the phone adds them to AnkiDroid itself)."""
    s = get_settings()
    try:
        i, start, end = int(line_index), int(start), int(end)
        line = segments[i]["text"]
    except (TypeError, ValueError, IndexError, KeyError):
        raise AnkiError("That line isn't in this track's subtitles any more — reload the track.")
    if not (0 <= start < end <= len(line)):
        raise AnkiError("Pick a word in the line first.")
    engine = engine or s.get("engine", "auto")
    fields = None
    if engine in ("auto", "yomitan"):
        try:
            fields, model, expr, end = _yomitan_fields(line, start, end, s, media)
        except AnkiError:
            if engine == "yomitan":
                raise
    if fields is None:
        fields, model, expr, end = _dict_fields(line, start, end, s, headword)
    fields[s["field_sentence"]] = _sentence(line, start, end)
    line_fields, tags, info = _line_fields(cd, audio_path, track_path, segments, en, i, track_index, source, s,
                                           media)
    fields.update(line_fields)
    return {"fields": fields, "model": model, "expression": expr, "tags": tags, "deck": s["deck"], "info": info,
            "line_keys": [s[k] for k in FIELD_KEYS]}


def mine_pick(cd, audio_path, track_path, segments, line_index, start, end, en=None, track_index=None,
              source="web", engine=None):
    """The word picker on the PC: build_pick's card, added through AnkiConnect."""
    s = get_settings()
    card = build_pick(cd, audio_path, track_path, segments, line_index, start, end, en, track_index, source, engine)
    fields, model, expr = card["fields"], card["model"], card["expression"]
    have = call("modelFieldNames", s, modelName=model) or []
    fields = {k: v for k, v in fields.items() if k in have}
    first = have[0] if have else None
    if first and not fields.get(first):
        fields[first] = expr
    return _add_or_update(fields, model, expr, card["tags"], first, card["info"], s)


def _add_or_update(fields, model, expr, tags, first, info, s):
    note = {"deckName": s["deck"], "modelName": model, "fields": fields, "tags": tags,
            "options": {"allowDuplicate": False, "duplicateScope": "collection"}}
    call("createDeck", s, deck=s["deck"])
    try:
        nid, updated = call("addNote", s, note=note), False
    except AnkiError as e:
        if "duplicate" not in str(e).lower():
            raise
        # already in Anki (like Yomitan's "overwrite"): the existing card gets this line instead
        value = plain(fields.get(first, expr)).replace('"', '\\"')
        ids = call("findNotes", s, query=f'"note:{model}" "{first}:{value}"') if first else []
        if not ids:
            raise
        nid, updated = ids[0], True
        line_keys = (s["field_sentence"], s["field_audio"], s["field_picture"], s["field_misc"])
        call("updateNoteFields", s, note={"id": nid, "fields": {k: v for k, v in fields.items() if k in line_keys}})
        call("addTags", s, notes=[nid], tags=" ".join(tags))
        _to_deck(call("findCards", s, query=f"nid:{nid}"), s)
    return {"matched": True, "note_id": nid, "expression": expr, "updated": updated, "tags": tags,
            "deck": s["deck"], **info}


# ---------------------------------------------------------------- words mined before the Diary kept a log

def past_mining(dry_run=False):
    """Put the cards already in Anki into the Diary's learning log: those the app filled in before the log began
    (10 November 2026). Only reads Anki. A card belongs to the CD of its CD:: tag and to the day it was made, which is
    what its number says. A word the log already has for that CD is left alone, so pressing twice adds nothing."""
    from core import diary
    s = get_settings()
    ids = sorted(call("findNotes", s, query="(" + " OR ".join(f"tag:{t}" for t in DONE_TAGS) + ")") or [])
    by_tag = {}
    with db._lock:
        con = diary._con()
        for r in con.execute("SELECT id, title, title_jp, title_romaji FROM cds"):
            for title in filter(None, (r["title"], r["title_jp"], r["title_romaji"])):     # the title may have changed since
                by_tag.setdefault(tag_safe(title).casefold(), set()).add(r["id"])
        logged = {r[0] for r in con.execute("SELECT ext_id FROM learning_log WHERE ext_id IS NOT NULL")}
        words = {(r[0], r[1]) for r in con.execute("SELECT cd_id, word FROM learning_log WHERE kind = 'mined'")}
    new, known, unknown = [], 0, 0
    for i in range(0, len(ids), 500):
        for n in call("notesInfo", s, notes=ids[i:i + 500]) or []:
            tags = (n or {}).get("tags") or []
            if not n or any(t.startswith(PRESTUDY_TAG) for t in tags):
                continue                                    # a pre-study card isn't a word met while listening
            cds = set().union(*(by_tag.get(t[4:].casefold(), ()) for t in tags if t.startswith("CD::")))
            fields = sorted((n.get("fields") or {}).items(), key=lambda f: f[1].get("order") or 0)
            word = plain(dict(fields).get("Expression", fields[0][1] if fields else {}).get("value", "")).strip()
            if len(cds) != 1 or not word:                   # no such CD any more, or two with one name
                unknown += 1
                continue
            cd = cds.pop()
            if f"anki-{n['noteId']}" in logged or (cd, word) in words:
                known += 1
                continue
            words.add((cd, word))
            new.append((cd, word, n["noteId"]))
    if not dry_run:
        with db.transaction():
            for cd, word, nid in new:
                at = datetime.fromtimestamp(nid / 1000, timezone.utc).isoformat(timespec="seconds")
                diary.log_learning("mined", cd, None, word, {"note_id": nid, "past": True}, ext_id=f"anki-{nid}", at=at)
    return {"words": len(new), "cds": len({cd for cd, _, _ in new}), "known": known, "unknown": unknown}
