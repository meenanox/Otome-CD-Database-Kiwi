"""Japanese → English translation: free web services or a local LLM.

Web engines need nothing set up (Google, MyMemory) or a free API key (DeepL).
The local engine talks to any OpenAI-compatible server — LM Studio, Ollama,
KoboldCpp, Jan, text-generation-webui — so the user just picks a model.
"""
import html
import json
import re
import time

import requests

JP = re.compile(r"[぀-ヿ㐀-鿿]")

WEB_ENGINES = {
    "auto": "Auto (Google, then MyMemory)",
    "google": "Google Translate",
    "mymemory": "MyMemory",
    "deepl": "DeepL",
}
# Servers people usually run locally, with their default OpenAI-compatible address.
LLM_PRESETS = [
    {"key": "lmstudio", "name": "LM Studio", "url": "http://127.0.0.1:1234/v1"},
    {"key": "ollama", "name": "Ollama", "url": "http://127.0.0.1:11434/v1"},
    {"key": "koboldcpp", "name": "KoboldCpp", "url": "http://127.0.0.1:5001/v1"},
    {"key": "jan", "name": "Jan", "url": "http://127.0.0.1:1337/v1"},
    {"key": "textgen", "name": "text-generation-webui", "url": "http://127.0.0.1:5000/v1"},
]
LLM_TIMEOUT = 300
# A local server swaps its model when another program asks it for a different one; the request in flight
# is then aborted (LM Studio answers 400 "terminated" and the next one a bare 500 page). Waiting a moment
# and asking again lets the model finish loading instead of failing the whole translation/proofreading.
LLM_RETRY_DELAYS = (1.5, 3.0)
LLM_RETRY_STATUS = {408, 429, 500, 502, 503, 504}

SYSTEM_PROMPT = (
    "You translate Japanese drama CD metadata (titles, track names, story blurbs) into natural English. "
    "Keep character names in romaji, keep honorifics like -kun/-san, and keep any numbering. "
    "Reply with the translation only — no notes, quotes or explanations.")
SUBTITLE_PROMPT = (
    "You translate Japanese drama CD dialogue subtitles into natural, speakable English. "
    "Each string is one subtitle line, in order; the lines belong to one scene, so use the neighbouring lines to "
    "resolve who is speaking and what is left unsaid. Keep the speaker's tone, keep honorifics like -kun/-san, "
    "keep character names in romaji, and keep breaths, laughs and sound cues short, e.g. (laughs). Everything that "
    "is not a name is written in English, not spelled out in Latin letters: 神隠し is “spirited away”, never "
    "“kamikakushi”. "
    "Never merge, split, skip or add lines. A line cut off in the Japanese must stay cut off in English: carry the "
    "sentence on into the next line instead of rounding it off a line early. Some lines are a narrator telling the "
    "story rather than a character speaking — keep those in neutral third-person narration, without adding “I”, "
    "“you” or an interjection. Keep the English short enough to read in its cue (about 42 characters a line, two "
    "lines at most). Reply with the translation only — no notes or explanations.")

# Lines the transcript reads as narration rather than speech are named in the prompt, so the model doesn't give a
# storyteller's line a character's voice — the usual failure when a subtitle is a sentence fragment.
NARRATION_PROMPT = (
    "Line {lines} of this batch {is_are} the narrator telling the story, not a character speaking: use neutral "
    "third-person narration in the past tense, with no “I”, “we” or “you” and no interjections. This only changes "
    "the voice of {those} lines — each is still translated on its own and keeps its place in the array. If the lines "
    "around it make it clear a character really is speaking, keep that character's voice instead.")

# Models worth preselecting for subtitles: a dedicated JP→EN translation model reads fragmented ASR cues most
# faithfully and fastest, then a bilingual chat model; a general chat model that re-words lines freely tends to fold
# one cue into the next. Only a starting suggestion — any model the server offers can be picked.
GOOD_MODELS = ("hy-mt", "qwen", "gemma", "mistral", "llama")


class TranslateError(Exception):
    pass


def needs_translation(text):
    return bool(text) and bool(JP.search(text))


def translate(texts, engine="google", **opts):
    """Translate a list of strings; strings with no Japanese come back unchanged."""
    todo = [i for i, t in enumerate(texts) if needs_translation(t)]
    out = list(texts)
    if not todo:
        return out
    if opts.get("narration"):        # 1-based line numbers; drop the lines that aren't sent, and renumber
        keep = {old: new + 1 for new, old in enumerate(todo)}
        opts["narration"] = [keep[i - 1] for i in opts["narration"] if i - 1 in keep]
    fn = {"auto": _auto, "google": _google, "mymemory": _mymemory, "deepl": _deepl, "llm": _llm}.get(engine)
    if not fn:
        raise TranslateError(f"Unknown translation engine “{engine}”.")
    try:
        done = fn([texts[i] for i in todo], **opts)
    except requests.RequestException as e:
        raise TranslateError(f"{engine_name(engine, opts)} unavailable: {e}")
    for i, t in zip(todo, done):
        out[i] = t
    return out


def suggest_model(models):
    """The model to preselect from a server's list: the best known one, else the first it offers."""
    for hint in GOOD_MODELS:
        for m in models or []:
            if hint in (m or "").lower():
                return m
    return (models or [""])[0]


def engine_name(engine, opts=None):
    if engine == "llm":
        return f"Local LLM ({(opts or {}).get('model') or 'model'})"
    return WEB_ENGINES.get(engine, engine)


# ------------------------------------------------------------ web services
def _google(texts, **_):
    try:
        out = []
        for t in texts:
            r = requests.get("https://translate.googleapis.com/translate_a/single",
                             params={"client": "gtx", "sl": "ja", "tl": "en", "dt": "t", "q": t}, timeout=20)
            r.raise_for_status()
            out.append("".join(seg[0] for seg in r.json()[0] if seg and seg[0]))
        return out
    except (requests.RequestException, ValueError, IndexError, TypeError):
        # that endpoint rate-limits busy IPs (429); the browser-extension one usually still answers
        return _google_dict(texts)


def _google_dict(texts):
    out, batch, size = [], [], 0
    for t in texts + [None]:
        if batch and (t is None or size + len(t) > 1500):
            r = requests.get("https://clients5.google.com/translate_a/t",
                             params={"client": "dict-chrome-ex", "sl": "ja", "tl": "en", "q": batch}, timeout=20)
            r.raise_for_status()
            got = r.json()
            got = [g[0] if isinstance(g, list) else g for g in (got if isinstance(got, list) else [got])]
            if len(got) != len(batch):
                raise TranslateError("Google Translate sent back an unexpected answer.")
            # this endpoint lower-cases the start of each line
            out += [g[:1].upper() + g[1:] for g in got]
            batch, size = [], 0
        if t is not None:
            batch.append(t)
            size += len(t)
    return out


def _auto(texts, **_):
    errors = []
    for fn in (_google, _mymemory):
        try:
            return fn(texts)
        except (requests.RequestException, TranslateError) as e:
            errors.append(str(e))
    raise TranslateError("No web translator answered: " + " / ".join(errors))


def _chunks(text, size=450):
    """MyMemory takes at most 500 bytes a request: split on sentence ends."""
    parts, cur = [], ""
    for piece in re.split(r"(?<=[。！？!?\n])", text):
        while len(piece) > size:
            parts.append(piece[:size])
            piece = piece[size:]
        if len(cur) + len(piece) > size and cur:
            parts.append(cur)
            cur = ""
        cur += piece
    if cur:
        parts.append(cur)
    return parts


def _mymemory(texts, **_):
    out = []
    for t in texts:
        pieces = []
        for chunk in _chunks(t):
            r = requests.get("https://api.mymemory.translated.net/get",
                             params={"q": chunk, "langpair": "ja|en"}, timeout=20)
            r.raise_for_status()
            data = r.json()
            text = (data.get("responseData") or {}).get("translatedText") or ""
            if str(data.get("responseStatus")) != "200" or "MYMEMORY WARNING" in text:
                raise TranslateError(f"MyMemory refused: {data.get('responseDetails') or text or 'daily limit reached'}")
            pieces.append(text)
        out.append(" ".join(pieces).strip())
    return out


def _deepl(texts, api_key=None, **_):
    key = (api_key or "").strip()
    if not key:
        raise TranslateError("DeepL needs an API key — a free one is at deepl.com/pro-api.")
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    r = requests.post(f"https://{host}/v2/translate", headers={"Authorization": f"DeepL-Auth-Key {key}"},
                      json={"text": texts, "source_lang": "JA", "target_lang": "EN-US"}, timeout=30)
    if r.status_code == 403:
        raise TranslateError("DeepL rejected the API key.")
    if r.status_code == 456:
        raise TranslateError("DeepL's monthly character limit is used up.")
    r.raise_for_status()
    return [t["text"] for t in r.json()["translations"]]


# ------------------------------------------------------------ local LLM
def clean_base(url):
    url = (url or "").strip().rstrip("/")
    if not re.match(r"^https?://", url, re.I):
        raise TranslateError("The LLM server address must start with http:// or https://")
    if not url.endswith("/v1"):
        url += "/v1"
    return url


def list_models(base_url, timeout=5):
    """Models the server offers (OpenAI /v1/models; also understands Ollama's /api/tags)."""
    base = clean_base(base_url)
    try:
        r = requests.get(base + "/models", timeout=timeout)
        r.raise_for_status()
        models = [m["id"] for m in r.json().get("data", []) if m.get("id")]
    except (requests.RequestException, ValueError, KeyError) as e:
        try:
            r = requests.get(base[:-3] + "/api/tags", timeout=timeout)
            r.raise_for_status()
            models = [m["name"] for m in r.json().get("models", [])]
        except (requests.RequestException, ValueError, KeyError):
            raise TranslateError(f"No LLM server answering at {base} ({type(e).__name__}).")
    # embedding and speech-to-text models can't chat
    return [m for m in models if not re.search(r"embed|whisper", m, re.I)]


def detect_servers():
    found = []
    for p in LLM_PRESETS:
        try:
            found.append({**p, "models": list_models(p["url"], timeout=1.5)})
        except TranslateError:
            pass
    return found


def _strip_reasoning(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    return text.strip().strip('"“”').strip()


def _error_text(r):
    """The server's own explanation, even when it is an HTML error page (LM Studio answers a request
    for a model it just unloaded with a bare 500 page) or an OpenAI-style JSON error/string."""
    text = ""
    try:
        data = r.json()
    except ValueError:
        data = None
    if isinstance(data, dict):
        msg = data.get("error") or data.get("detail") or data.get("message")
        if isinstance(msg, dict):
            msg = msg.get("message") or msg.get("type") or msg.get("detail")
        if msg:
            text = str(msg)
    if not text:
        text = r.text or ""
        found = re.search(r"<pre[^>]*>(.*?)</pre>", text, re.I | re.S)
        text = html.unescape(re.sub(r"<[^>]+>", " ", found.group(1) if found else text))
    return re.sub(r"\s+", " ", text).strip()[:300]


def _transient(status, msg):
    """A failure another request a moment later can heal: the model was still loading, being swapped,
    or the server is briefly busy. Real request errors (bad parameters, missing model) are not retried."""
    low = (msg or "").lower()
    return status in LLM_RETRY_STATUS or "terminated" in low or "model is unloaded" in low


def _chat(base, model, user, max_tokens=2048, system=SYSTEM_PROMPT, reasoning=None):
    payload = {
        "model": model, "temperature": 0.2, "max_tokens": max_tokens, "stream": False,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if reasoning:
        payload["reasoning_effort"] = reasoning
    for attempt in range(len(LLM_RETRY_DELAYS) + 1):
        r = requests.post(base + "/chat/completions", timeout=LLM_TIMEOUT, json=payload)
        msg = _error_text(r) if r.status_code >= 400 else ""
        if (reasoning and r.status_code in (400, 422) and "reasoning_effort" in payload
                and not _transient(r.status_code, msg)):
            # Servers differ on this field; one that doesn't know it should still be able to translate. Retry once
            # without it instead of turning a supported model into an error. A 400/422 hasn't started generating.
            # A cut-off generation ("terminated") is different: the field was fine, the model is being swapped.
            payload.pop("reasoning_effort", None)
            r = requests.post(base + "/chat/completions", timeout=LLM_TIMEOUT, json=payload)
            msg = _error_text(r) if r.status_code >= 400 else ""
        if r.status_code < 400:
            return _strip_reasoning(r.json()["choices"][0]["message"]["content"])
        if attempt < len(LLM_RETRY_DELAYS) and _transient(r.status_code, msg):
            time.sleep(LLM_RETRY_DELAYS[attempt])
            continue
        if r.status_code >= 500:
            raise TranslateError(f"The LLM server said: HTTP {r.status_code}" + (f" — {msg}" if msg else "")
                                 + ". The model may still be loading, or another program may have made the "
                                   "server unload it.")
        raise TranslateError(f"The LLM server said: {msg or r.status_code}")


def _parse_list(reply, n):
    m = re.search(r"\[.*\]", reply, re.S)
    if not m:
        return None
    try:
        items = json.loads(m.group(0))
    except ValueError:
        return None
    if len(items) != n or not all(isinstance(x, str) for x in items):
        return None
    return [x.strip() for x in items]


def _brief(glossary, tone, texts):
    """The CD's vocabulary as prompt text: the rules whose Japanese term is in these lines, then the voice notes.
    Voice notes are instructions (how each speaker sounds), so they go under a heading that tells the model to keep
    every voice the same; the few lines that are background about the work rather than about a voice are kept apart."""
    blob = "\n".join(texts)
    rules = []
    for line in (glossary or "").splitlines():
        left, sep, right = line.replace("＝", "=").partition("=")
        if line.strip() and (not sep or left.strip() in blob):
            rules.append(line.strip())
    parts = []
    if rules:
        parts.append("Glossary: always translate these terms exactly as given.\n" + "\n".join(rules))
    voice, background = [], []
    for line in (tone or "").splitlines():
        line = line.strip()
        if line:
            story = line.lower().startswith(("story of the game", "game:", "game tags:"))
            (background if story else voice).append(line)
    if voice:
        parts.append("Voice notes — how each person talks. Keep every speaker's voice the same in every line, and "
                     "follow the Japanese markers given here (never output these notes):\n" + "\n".join(voice)
                     + "\nThese notes describe how each person speaks; they are not lines to translate. Never copy "
                       "their Japanese, their laughs or their wording into the output.")
    if background:
        parts.append("Background of the work, for context only (never output it):\n" + "\n".join(background))
    return "\n\n".join(parts)


def _ranges(nums):
    """[3, 4, 5, 8] → "3–5, 8"."""
    nums = sorted(set(int(n) for n in nums))
    runs, start = [], None
    for n in nums + [None]:
        if start is None:
            start, prev = n, n
        elif n is not None and n == prev + 1:
            prev = n
        else:
            runs.append(str(start) if start == prev else f"{start}–{prev}")
            start = prev = n
    return ", ".join(r for r in runs)


def _llm(texts, base_url=None, model=None, style=None, context=None, glossary=None, tone=None, narration=None,
         reasoning=None, **_):
    """style="subtitles" switches to the dialogue prompt; context is the lines just before texts (not translated).
    glossary ("日本語=English" lines) and tone (voice notes: how each speaker talks) are the CD's vocabulary, added to
    the system prompt.
    narration lists the 1-based lines of this batch that read as the narrator, not a character speaking."""
    base = clean_base(base_url)
    if not model:
        raise TranslateError("Pick a model for the local LLM first.")
    # A thinking model otherwise spends most of its reply budget on hidden reasoning and can return no translation
    # at all (the 2048-token cap is easy to hit). Dialogue lines don't need it; other callers keep the model default.
    if reasoning is None and style == "subtitles":
        reasoning = "none"
    system = SUBTITLE_PROMPT if style == "subtitles" else SYSTEM_PROMPT
    if narration:
        system += "\n\n" + NARRATION_PROMPT.format(lines=_ranges(narration),
                                                   is_are="is" if len(narration) == 1 else "are",
                                                   those="that line" if len(narration) == 1 else "those lines")
    brief = _brief(glossary, tone, list(texts) + list(context or []))
    if brief:
        system += "\n\n" + brief
    ctx = ("Earlier lines, for context only (do not translate them):\n"
           + json.dumps(context, ensure_ascii=False) + "\n\n") if context else ""
    short = [t for t in texts if len(t) <= 200]
    done = {}
    # Titles and track names go in one request; small models sometimes miscount, so fall back to one at a time.
    if len(short) > 1:
        ask = ("Translate each string in this JSON array into English. "
               "Reply with only a JSON array of the same length, in the same order.")
        if style == "subtitles":
            ask += (" Item 3 is the translation of line 3 and nothing else: never fold two lines into one, and never "
                    "move part of a line into its neighbour, even when a line is unfinished.")
        reply = _chat(base, model, ctx + ask + "\n" + json.dumps(short, ensure_ascii=False), system=system,
                      reasoning=reasoning)
        items = _parse_list(reply, len(short))
        if items:
            done = dict(zip(short, items))
    out = []
    for t in texts:
        if t not in done:
            done[t] = _chat(base, model, ctx + "Translate into English:\n" + t, system=system, reasoning=reasoning)
        out.append(done[t])
    return out
