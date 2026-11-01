"""Suggest tags for a CD from what we know about it: title, story, cast, character profiles, track
titles and, when the tracks have them, their summaries and transcripts (sampled through every track).

Two passes. The keyword pass needs no model: a DLsite genre or one of your own tags whose name
appears in the text is suggested with the words that matched. The local LLM pass (optional) reads
the same text, picks genres from DLsite's list, and may propose up to a few new tags when nothing
on the list fits. Every suggestion carries its evidence; nothing is saved until you accept it.
"""
import json
import re
import threading
import time
import uuid

from core import db
from core import genre_tags

# DLsite genres about the format or the product rather than the story, never suggested
SKIP = {"073", "296", "304", "309", "310", "327", "431", "450", "451", "452", "453", "507", "508", "509", "510",
        "512", "513", "515", "516", "517", "518", "640"}
# other ways stories write a genre's Japanese name
VARIANTS = {"222": ["幼馴染", "幼馴染み"], "028": ["年の差", "年齢差"], "420": ["逆ハー"]}
# Japanese genre names that are everyday words in a story blurb (生活, 燃える, 少年…), not a sign of the genre
NOISY_JP = {"生活", "燃え", "萌え", "感動", "少女", "少年", "青年", "天然", "道具", "動物", "学校", "学園", "料理", "電車",
            "回し", "命令", "着衣", "健全", "淡白", "戦士", "歴史", "血液", "異物", "暗示", "屈辱", "拡張", "露出", "屋外"}
KATAKANA = "ァ-ヺー"
MIN_EN = 6            # English genre names shorter than this match too much ordinary text ("Boy", "Suit")
MAX_NEW = 3
# Characters of each kind of text sent to the model. With the genre list (~4.7k tokens) and the reply
# this stays inside a 16k-token context, and a long story can't crowd out the transcripts.
BUDGET = {"title": 300, "story": 2000, "cast": 500, "characters": 1200, "tracks": 600, "notes": 400,
          "summaries": 1800, "transcript": 2800}
MAX_TOKENS = 4096       # reasoning models spend most of this thinking before the JSON
SNIPPET = 28
CONFIDENCE = ("high", "medium", "low")
SYSTEM = ("You tag Japanese drama CDs for a collector's library. Choose tags only when the text clearly supports them, "
          "and quote the words that do. Reply with JSON only.")
_jobs = {}
_lock = threading.Lock()


def _low(s):
    return (s or "").strip().casefold()


def reject_key(item):
    """What a turned-down suggestion is remembered by."""
    return item["key"] if item.get("key") else "name:" + _low(item.get("name") or item.get("name_en") or item.get("name_jp"))


def _sample(lines, budget):
    """Lines spread evenly through a track, about budget characters of them."""
    if sum(len(l) + 1 for l in lines) <= budget:
        return lines
    avg = max(1, sum(len(l) + 1 for l in lines) // len(lines))
    n = max(1, budget // avg)
    return [lines[i * len(lines) // n] for i in range(n)]


def _audio_text(cd):
    """(track summaries, transcript excerpts) from the CD's audio folder: every transcribed track gets
    a share of the transcript budget. ([], []) when there's no audio to read."""
    if not cd.get("audio_dir"):
        return [], []
    from audio import summarize, transcribe
    from scanning import archives
    try:
        tracks = [t for t in transcribe.scan(cd["audio_dir"]) if t["transcript"] and not t["alt_mix"]]
    except Exception:        # folder gone, or an archive not unpacked yet
        return [], []
    sums = [s for s in (summarize.read(cd["audio_dir"], t["path"]) for t in tracks) if s]
    sums = [f"{s.get('track')}: {s['summary']}" + (f" (mood: {s['mood']})" if s.get("mood") else "") for s in sums]
    excerpts, share = [], BUDGET["transcript"] // max(1, len(tracks))
    for t in tracks:
        try:
            src = transcribe.resolve(archives.effective(cd["audio_dir"]), t["transcript"])
            lines = [re.sub(r"\s+", " ", x["text"]).strip() for x in transcribe.read_subtitles(src) if (x.get("text") or "").strip()]
        except Exception:
            continue
        if lines:
            excerpts.append(f"({t['path']}) " + " / ".join(_sample(lines, share)))
    return sums, excerpts


def _cast(cd):
    return "\n".join(f"{v['character']} (CV {v['name']})" if v.get("character") else f"CV {v['name']}"
                     for v in cd.get("voice_actors") or [] if v.get("name"))


def context(cd):
    """The CD's text by field, for matching and for the prompt."""
    tracks = [t.get("title") for t in cd.get("tracks") or [] if t.get("title")]
    summaries, transcript = _audio_text(cd)
    fields = {"title": " / ".join(x for x in (cd.get("title"), cd.get("title_jp"), cd.get("title_en")) if x),
              "story": cd.get("synopsis") or "", "cast": _cast(cd), "characters": cd.get("characters") or "",
              "tracks": "\n".join(tracks), "notes": cd.get("tone_notes") or "", "summaries": "\n".join(summaries),
              "transcript": "\n".join(transcript)}
    return {k: v for k, v in fields.items() if v.strip()}


def usable(ctx):
    """Is there enough to go on? A title alone isn't."""
    return any(k not in ("title", "cast") for k in ctx)


def _snippet(text, start, end):
    a, b = max(0, start - SNIPPET), min(len(text), end + SNIPPET)
    return ("…" if a else "") + re.sub(r"\s+", " ", text[a:b]).strip() + ("…" if b < len(text) else "")


def _find(ctx, term, blocked=()):
    """(field, snippet) for the first place the term appears outside the blocked names (the series, the label), or None."""
    if not term:
        return None
    if term.isascii():
        if re.search(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", ctx.get("title", ""), re.I):
            return None     # part of the product's name ("Lovers" in DIABOLIK LOVERS), wherever it's written
        pat =re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.I)
    elif re.fullmatch(f"[{KATAKANA}]+", term):     # バイ isn't in バイト
        pat = re.compile(f"(?<![{KATAKANA}])" + re.escape(term) + f"(?![{KATAKANA}])")
    else:
        pat = re.compile(re.escape(term))
    for field, text in ctx.items():
        if field == "title" and term.isascii():     # English words in a romaji title are the product's name
            continue
        spans =[m.span() for b in blocked if b for m in re.finditer(re.escape(b), text, re.I)]
        for m in pat.finditer(text):
            if term.isascii() and len(term) > 3 and m.group(0).isupper():     # a name in capitals: LOVERS, FANTASY HOUSE
                continue
            if not any(a <= m.start() and m.end() <= b for a, b in spans):
                return field, _snippet(text, m.start(), m.end())
    return None


def _terms(gid, n):
    """The words a genre is found by: each part of its Japanese name ("ラブラブ/あまあま"), and a long enough English name."""
    jp = [p.strip() for p in re.split(r"[/／]", n.get("jp") or "") if len(p.strip()) >= 2 and p.strip() not in NOISY_JP]
    en = [p.strip() for p in re.split(r" / ", n.get("en") or "") if len(p.strip()) >= MIN_EN and p.strip().isascii()]
    return jp + [v for v in VARIANTS.get(gid, []) if v not in jp] + en


def keyword_pass(ctx, custom, blocked=()):
    """Genres and your own tags whose names appear in the text; words inside a blocked name
    ("Lovers" in DIABOLIK LOVERS) don't count, nor does the cast list (it's names)."""
    ctx = {k: v for k, v in ctx.items() if k != "cast"}
    out = []
    for gid, n in genre_tags.names().items():
        if gid in SKIP:
            continue
        for term in _terms(gid, n):
            hit = _find(ctx, term, blocked)
            if hit:
                out.append(dict(genre_tags.dlsite(gid, n.get("jp")), type="genre", confidence="high",
                                evidence=f"{hit[0]}: {hit[1]}", via="keyword"))
                break
    for t in custom:
        for term in {x for x in (t["name"], t.get("name_jp"), t.get("name_en")) if x and len(x) >= 2}:
            if term.isascii() and len(term) < 4:
                continue
            hit = _find(ctx, term, blocked)
            if hit:
                out.append({"type": "tag", "name": t["name"], "name_jp": t.get("name_jp"), "name_en": t.get("name_en"),
                            "confidence": "high", "evidence": f"{hit[0]}: {hit[1]}", "via": "keyword"})
                break
    return out


def examples(cd, cds, n=3):
    """Well-tagged CDs from the same series (then label), to show the model how this library tags."""
    def rank(c):
        return 0 if _low(c.get("series")) and _low(c.get("series")) == _low(cd.get("series")) else 1
    pool = [c for c in cds if c["id"] != cd["id"] and len(c.get("tag_items") or []) >= 4
            and ((_low(c.get("series")) and _low(c.get("series")) == _low(cd.get("series")))
                 or (_low(c.get("label")) and _low(c.get("label")) == _low(cd.get("label"))))]
    pool.sort(key=rank)
    return [{"title": c["title"], "tags": [t.get("name_en") or t["name"] for t in c["tag_items"]][:12]} for c in pool[:n]]


def build_prompt(cd, ctx, custom, shots):
    genres = "\n".join(f"{gid} {n.get('en') or ''}" + (f" / {n['jp']}" if n.get("jp") and n.get("jp") != n.get("en") else "")
                       for gid, n in sorted(genre_tags.names().items()) if gid not in SKIP)
    label = {"characters": "character profiles", "summaries": "track summaries",
             "transcript": "transcript excerpts (Japanese dialogue, lines sampled through each track)"}
    text = [f"[{label.get(f, f)}]\n{ctx[f][:n]}" for f, n in BUDGET.items() if f in ctx]
    have = [t.get("name_en") or t["name"] for t in cd.get("tag_items") or []]
    parts = ["DLsite genre list (id, English / Japanese):\n" + genres]
    if custom:
        parts.append("Tags this library already uses (reuse these names rather than inventing near-copies): "
                     + ", ".join(sorted({t["name"] for t in custom}, key=str.casefold)))
    if shots:
        parts.append("How similar CDs in this library are tagged:\n"
                     + "\n".join(f"- {s['title']}: {', '.join(s['tags'])}" for s in shots))
    parts.append("The CD:\n" + "\n\n".join(text))
    if have:
        parts.append("It already has: " + ", ".join(have) + " — don't repeat these.")
    parts.append(
        "Read all of it (story, cast, character profiles, track summaries, transcript excerpts) and pick the genres from the list that fit this CD — themes, relationships, personalities, setting, mood. "
        "Then, only if something important isn't covered by any listed genre, add up to "
        f"{MAX_NEW} short new tags (1-3 words). Don't tag character names, the series or the cast. "
        "Every tag needs evidence quoted from the text above; if the text says little, return few tags or none.\n"
        'Return JSON: {"genres": [{"id": "070", "confidence": "high|medium|low", "evidence": "short quote from the text"}], '
        '"new_tags": [{"name_en": "...", "name_jp": "... or empty", "confidence": "high|medium|low", "evidence": "short quote"}]}')
    return "\n\n".join(parts)


def _conf(v):
    v = _low(v)
    return v if v in CONFIDENCE else "medium"


def parse(reply):
    """The model's JSON as suggestion items; genres it named that aren't on the list are dropped."""
    from audio import translate
    reply = translate._strip_reasoning(reply)
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        # cut off or malformed: keep each complete {...} entry it did write
        parts = []
        for s in re.findall(r"\{[^{}]*\}", reply or ""):
            try:
                parts.append(json.loads(s))
            except ValueError:
                pass
        data = {"genres": [p for p in parts if "id" in p], "new_tags": [p for p in parts if "id" not in p]}
        if not parts:
            raise ValueError("the model didn't answer in JSON")
    known, out = genre_tags.names(), []
    for g in data.get("genres") or []:
        if not isinstance(g, dict):
            continue
        gid = re.sub(r"^dlsite:", "", str(g.get("id") or "").strip()).zfill(3)
        if gid not in known or gid in SKIP:
            continue
        out.append(dict(genre_tags.dlsite(gid, known[gid].get("jp")), type="genre", confidence=_conf(g.get("confidence")),
                        evidence=str(g.get("evidence") or "").strip()[:200], via="llm"))
    for t in data.get("new_tags") or []:
        if not isinstance(t, dict):
            continue
        en, jp = str(t.get("name_en") or "").strip()[:60], str(t.get("name_jp") or "").strip()[:60]
        if en or jp:
            out.append({"type": "new", "name": en or jp, "name_en": en or None, "name_jp": jp or None,
                        "confidence": _conf(t.get("confidence")), "evidence": str(t.get("evidence") or "").strip()[:200],
                        "via": "llm"})
    return out


def clean(cd, items, custom, rejected):
    """One list from both passes: new names that are really a genre or one of your tags become that, and
    anything the CD has, you turned down, or that just names the cast or series is dropped."""
    by_name = {}
    for t in custom:
        for n in (t["name"], t.get("name_jp"), t.get("name_en")):
            if n:
                by_name.setdefault(_low(n), t)
    have = set()
    for t in cd.get("tag_items") or []:
        have |= {t.get("key")} | {"name:" + _low(n) for n in (t["name"], t.get("name_jp"), t.get("name_en")) if n}
    noise = {_low(x) for x in [cd.get("series"), cd.get("series_jp"), cd.get("title"), cd.get("title_jp"), cd.get("label")]
             + [v.get(k) for v in cd.get("voice_actors") or [] for k in ("name", "name_jp", "character")] if x}
    rank = {c: i for i, c in enumerate(CONFIDENCE)}
    out, seen, new = [], set(), 0
    # keyword hits first: they're the surest, and their evidence is exact
    for it in sorted(items, key=lambda x: (x["via"] != "keyword", rank[x["confidence"]])):
        it = dict(it)
        if it["type"] == "new":
            names = [n for n in (it.get("name_en"), it.get("name_jp")) if n]
            if any(_low(n) in noise for n in names):
                continue
            mine = next((by_name[_low(n)] for n in names if _low(n) in by_name), None)
            genre = next((g for g in (genre_tags.from_name(n) for n in names) if g["key"].startswith("dlsite:")), None)
            if genre and genre["key"].split(":")[1] not in SKIP:
                it.update(genre, type="genre")
            elif mine:
                it.update(type="tag", name=mine["name"], name_jp=mine.get("name_jp"), name_en=mine.get("name_en"))
        if it["type"] != "genre":
            it.pop("key", None)
        k = reject_key(it)
        if k in seen or k in have or k.casefold() in rejected:
            continue
        if it["type"] == "new":
            if new >= MAX_NEW:
                continue
            new += 1
        seen.add(k)
        it["id"] = k
        out.append(it)
    return out


def get_job(job_id):
    return _jobs.get(job_id)


def start(cd, opts=None):
    """Suggest tags for a CD in the background; with no model picked only the keyword pass runs."""
    opts = opts or {}
    ctx = context(cd)
    if not usable(ctx):
        raise ValueError("There's nothing to read for this CD yet — add a story or track titles, or summarise its tracks.")
    custom = [t for t in db.list_tags() if t["kind"] == "custom"]
    job = {"id": uuid.uuid4().hex[:12], "kind": "tag_suggest", "cd_id": cd["id"], "title": cd["title"],
           "state": "running", "suggestions": [], "note": None, "error": None, "started": time.time(),
           "sources": sorted(ctx)}
    with _lock:
        _jobs[job["id"]] = job

    def run():
        try:
            items = keyword_pass(ctx, custom, [cd.get("series"), cd.get("series_jp"), cd.get("label")])
            if opts.get("model") and opts.get("base_url"):
                from audio import translate
                try:
                    reply = translate._chat(translate.clean_base(opts["base_url"]), opts["model"],
                                            build_prompt(cd, ctx, custom, examples(cd, db.list_cds())),
                                            max_tokens=MAX_TOKENS, system=SYSTEM)
                    items += parse(reply)
                except (translate.TranslateError, ValueError) as e:
                    job["note"] = f"The local LLM couldn't help ({e}) — these are keyword matches only."
                except Exception as e:      # requests timeouts and the like
                    job["note"] = f"The local LLM didn't answer ({type(e).__name__}) — these are keyword matches only."
            else:
                job["note"] = "No local LLM picked, so these are exact keyword matches only. Pick one under 🌐 ⚙ for more."
            job["suggestions"] = clean(cd, items, custom, db.tag_rejections(cd["id"]))
            job["state"] = "done"
        except Exception as e:  # pragma: no cover
            job.update(state="error", error=str(e))

    threading.Thread(target=run, daemon=True).start()
    return job
