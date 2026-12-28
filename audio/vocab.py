"""A built-up vocabulary for the English subtitle translator.

Every CD can carry two bits of text that go to the local LLM with each batch of lines:

  glossary    one ``日本語=English`` rule per line: character and voice-actor names, places, series terms
  tone_notes  voice notes: one line per speaker, how they sound and the Japanese that shows it

The notes are instructions the translator follows, not a description of the work: a dedicated translation model
keeps a speaker's register when it is told "俺 for himself, あんた for you, 〜ぜ endings, never polite", and ignores
"the mood is eerie and romantic" completely. An LLM mines both from the CD's metadata (cast, synopsis, tags,
track titles) and then from its transcripts,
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
from core import romaji
from audio import transcribe
from audio import translate
from meta import tokuten
from meta import vndb

GLOBAL_PATH = os.path.join(db.DATA_DIR, "glossary.json")
WINDOW = 5000           # characters of script per mining request: what a small local model reads well
MAX_WINDOWS = 6         # spread evenly over the whole CD when it has more script than this
MAX_RULES = 150         # glossary lines kept per CD
MAX_TONE = 12           # voice-note lines kept per CD (one per speaker, plus listener / narrator)
MAX_CAST = 25           # VNDB character lines kept on top of those
FEEDBACK_CHARS = 3000   # translated pairs shown to the model when learning names from a finished track
_jobs = {}
_lock = threading.Lock()

SPEAKER_TAG = re.compile(r"^\s*\[[^\]\n]{1,40}\]\s*:?\s*")
NAME_HINT = re.compile(r"[ァ-ヴー]{3,}|[一-鿿]{1,4}(?:さん|くん|君|ちゃん|様|先輩|先生|殿)|(?:さん|くん|ちゃん)")

MINE_SYSTEM = (
    "You prepare reference notes for a translator who turns a Japanese drama CD's dialogue into English subtitles. "
    "In a glossary rule '日本語=English' the right side is the English a subtitle would say — the meaning of the "
    "word, never its sound spelled out in Latin letters (神隠し=spirited away, not 神隠し=Kamikakushi). "
    "Reply with one JSON object and nothing else.")
# What a run starts from: the catalogue entry names the whole work, a script extract only holds part of one scene,
# so each asks for a different set of rules.
RULES_HOW = (
    "\"glossary\": a string of rules, one per line, exactly '日本語=English'. The English side is what an English "
    "subtitle would say — a translation, or a person's name in romaji:\n"
    "1. every character in the entry, by the Japanese spelling used for them, with their name in romaji "
    "(鴉天狗 ヒフミ=Karasu Tengu Hifumi);\n"
    "2. every voice actor named in the catalogue entry, in romaji;\n"
    "3. the series name, the product line and each track title, as an English release would print it "
    "(幽幻ロマンチカ=Yuugen Romantica, 超密着！取り憑かれCD=Super Close! Possessed CD);\n"
    "4. places, schools, organisations and invented or in-world terms that will come back in later scenes, "
    "translated into English (神隠し=spirited away, 七不思議=Seven Mysteries).\n"
    "Never answer a term with its sound in Latin letters: 神隠し=Kamikakushi, 授業=Jugyou and ふりーとーく=Furitooku "
    "translate nothing, and a subtitle reader cannot use them. Romaji belongs on people's names and the work's own "
    "title; when you cannot translate a term, leave it out rather than spell it. "
    "Aim for 10 to 30 rules from a catalogue entry; fewer when the text really is short. Rules are names and fixed "
    "terms only: no ordinary nouns (天狗, 学校, 夜, 悲鳴) unless one is the proper name of something in this work, and "
    "no whole sentences. The cast in the catalogue entry are voice actors, not characters: never describe a voice "
    "actor as someone who speaks in the story.\n")
SCRIPT_RULES = (
    "\"glossary\": a string of rules, one per line, exactly '日本語=English'. The English side is what an English "
    "subtitle would say — never the word's sound in Latin letters (神隠し=spirited away, not Kamikakushi). Only what "
    "a translator must render the same way every time, and only from this extract: the people who speak or are "
    "named in it (their name in romaji), the places, schools and organisations it names, and invented or in-world "
    "terms that will come back in later scenes, translated. Not track titles, not the product line and not the "
    "series name — those are already collected — and never ordinary vocabulary such as 天狗, 学校, 悲鳴, スマホ, even "
    "when the story repeats it. Expect one or two rules from a script part, and none at all when the part holds "
    "only ordinary dialogue. The script is machine-transcribed, so a term that looks like a misheard word is left "
    "out rather than mined, and a reading you cannot tell from the text is skipped, never guessed. At most 8 new "
    "rules; the catalogue entry already covers the rest.\n")

TONE_HOW = (
    "\"tone\": voice notes the translator must follow — one line per speaker, at most 8 lines, never a paragraph or a "
    "description of the work. Each line names the speaker and tells the translator how they sound, quoting the "
    "Japanese that shows it (the translator is told never to copy that Japanese into the line): the pronoun they use "
    "for themselves (俺, 僕, 私), what they call the listener (あんた, お前, 君, あなた), their sentence endings "
    "(〜ぜ, 〜ねえ, 〜だろ, です／ます), their laugh or interjection, and what they never do (never polite, never "
    "sincere). Write the name as the glossary spells it, then the romaji: ヒフミ (Hifumi): ...\n"
    "One finished line: ヒフミ (Hifumi): arrogant, teasing crow tengu — 俺 for himself, あんた／人間 for you, "
    "〜ぜ／〜ねえ endings, laughs ふっふ; never sincere, never polite. Lines that describe the work instead of a "
    "voice are thrown away, so never send one: 'The narrator speaks formally to the audience', 'The senior "
    "student speaks suspiciously', 'The voice actor portraying the protagonist speaks in a normal tone', "
    "'Mood/Theme: romantic and mysterious'.\n"
    "Add one line for the listener when the work speaks to them — Listener: who 'you' is and how they are addressed — "
    "and one for a narrator who tells the story rather than a character speaking: Narrator: neutral third person, "
    "past tense, no 'I' or 'you'.\n"
    "Say only what the text shows, leave the notes empty when nobody speaks, and never write about the mood, genre, "
    "theme or audience of the work.\n")
# A catalogue entry names the cast but never quotes them, and a model asked anyway invents a voice from the title
# (sugoi gave ヒフミ 君 / 〜だよ / わはは when he says あんた / 〜ぜ / ふっふ). The script step is where voices come from.
TONE_HOW_META = (
    "\"tone\": \"\" — a catalogue entry holds no dialogue, so it shows nothing about how anyone talks. Write an empty "
    "string here; the script step writes the voice notes.\n")
# A model sometimes echoes the format line back, or answers with the key names.
NOT_A_RULE = {"日本語", "英語", "用語", "語彙", "glossary", "english", "japanese", "term", "terms"}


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
        if not (left and right) or not translate.JP.search(left):
            continue
        if left.lower() in NOT_A_RULE or right.lower() in NOT_A_RULE or left.lower() == right.lower():
            continue                    # an echoed header ("日本語=English") or a rule that translates nothing
        if len(left) <= 40 and len(right) <= 80:
            out.append(f"{left}={right}")
    return "\n".join(out)


def tone_lines(text):
    """Tone notes as separate lines: a model that answers with one long paragraph is split at sentence ends."""
    text = clean_text(text)
    if text.count("\n") or len(text) < 160:
        return text
    parts = [p.strip() for p in re.split(r"(?<=[.!?。！？])\s*", text) if p.strip()]
    return "\n".join(parts)


# A voice note is one speaker and what the translator must copy: "ヒフミ (Hifumi): 俺 … あんた … 〜ぜ". Asked for
# voices, a model often answers with the work instead — one line per track title from the catalogue entry, or the
# mood, the audience, a description of who someone is — and a note like "The narrator speaks formally to the
# audience" gives the translator nothing to follow. Those lines are dropped rather than saved. A heading with a
# colon is still a description ("Mood/Theme: …", "Listener's role: …"), so the known headings are refused by name.
TONE_HEADINGS = {
    "mood", "theme", "themes", "mood/theme", "mood and theme", "setting", "settings", "story", "plot", "synopsis",
    "audience", "characters", "character", "speaker", "speakers", "speaking characters", "cast",
    "speech style", "style", "tone", "note", "notes", "summary", "relationship", "relationships",
    "relationship to listener", "listener's role", "listeners role", "role", "genre", "genres", "dialogue",
    "context", "background", "atmosphere", "about", "analysis", "quote", "quotes", "evidence", "language",
    "address",
}
TONE_SPEAKERS = {"listener", "narrator"}       # these may stand alone; anyone else must quote their Japanese
TONE_NOT_A_SPEAKER = {"the", "a", "an", "this", "it", "they", "their", "there", "these", "those", "we"}


def valid_tone(text):
    """Mined tone text → the lines shaped like a voice note, and the ones thrown away.

    Kept: "ヒフミ (Hifumi): arrogant, teasing crow tengu — 俺 for himself, あんた for you, 〜ぜ endings".
    Dropped: "The narrator speaks formally to the audience", "Mood/Theme: dramatic", "Listener's role: …",
    "The voice actor portraying the protagonist speaks in a normal tone" — all true of the work, none of the voice.
    A speaker must quote some Japanese unless it is Listener or Narrator, so a guess cannot pass for evidence."""
    kept, dropped = [], []
    for line in tone_lines(text).splitlines():
        line = line.strip().lstrip("-•*·–— \t").strip()
        if not line:
            continue
        m = re.match(r"^([^:：]{1,40})[:：]\s*(\S.*)$", line)
        who = rest = ""
        if m:
            who, rest = m.group(1).strip().strip("*_ \t"), m.group(2).strip()
        key = re.sub(r"\s+", " ", who.lower().replace("’", "'").strip("()\"' "))
        if (not m or key in TONE_HEADINGS or key.endswith(("'s role", "s role"))
                or key.split(" ")[0] in TONE_NOT_A_SPEAKER
                or not (translate.JP.search(rest) or key in TONE_SPEAKERS or translate.JP.search(who))):
            dropped.append(line)
            continue
        kept.append(f"{who}: {rest}")
    return "\n".join(kept), dropped


def recurring(rules, text, minimum=2, keep=""):
    """Keep only the rules whose Japanese term comes back in this text. A word seen once is usually a passing
    noun — or the transcript's mishearing of one — and a glossary rule for it would be carried into every later
    translation, so window mining tests the whole CD's script, not just the window the rules came from. `keep` is
    the names the catalogue already spells: a name needs no second sighting to be worth a rule."""
    protected = _flat(keep)
    out = []
    for line in str(rules or "").splitlines():
        left, _ = _split_rule(line)
        if left and (text.count(left) >= minimum or (protected and _flat(left) in protected)):
            out.append(line)
    return "\n".join(out)


def _sound(text):
    """'Oohashi Ken'ichirou' / 'Oohashi Kenichirou' → one comparable shape, for spotting a rule that spells a sound."""
    return re.sub(r"[^a-z]", "", str(text or "").lower())


def _flat(text):
    """'鴉天狗 ヒフミ' / '鴉天狗ヒフミ' → the same string, so a name from the title still matches as a rule."""
    return re.sub(r"[\s　]+", "", str(text or ""))


def names_of(cd):
    """The Japanese spellings this CD itself gives for people and for the work: romaji is the right English for them
    (ヒフミ=Hifumi, 幽幻ロマンチカ=Yuugen Romantica). Deliberately not the track titles: those are translated."""
    parts = [cd.get(k) for k in ("title_jp", "title", "series_jp", "characters")]
    for va in cd.get("voice_actors") or []:
        parts += [va.get("name_jp"), va.get("name"), va.get("character")]
    return " ".join(str(p) for p in parts if p)


def sound_only(rules, cd):
    """Mined rules → (kept, dropped). A rule whose English side is only the Japanese side's reading
    (神隠し=Kamikakushi, 授業=Jugyou) translates nothing: the translator takes the rule literally and writes a
    romaji word into English dialogue, where no rule at all would have given "spirited away". Kept only where a
    romaji answer is the right one — the people and the work's own title this CD names. Without the word splitter
    (📖 Learning → Setup) there are no readings, and nothing is dropped."""
    names, keep, dropped = _flat(names_of(cd)), [], []
    for line in str(rules or "").splitlines():
        left, right = _split_rule(line)
        try:
            reading = romaji.title(left) if left else None
        except Exception:       # noqa: BLE001 - a reading aid must never break a mining run
            reading = None
        if reading and _sound(right) == _sound(reading) and _flat(left) not in names:
            dropped.append(line)
        else:
            keep.append(line)
    return "\n".join(keep), dropped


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
        r, t = cast_notes(vndb.info(vid)["characters"])
        rules.append(r)
        lines.append(t)
    return merge(*rules), merge(*lines, limit=MAX_CAST)


def _vndb_story(cd_id):
    """The VNDB description (spoilers removed) and tags of this CD's tokuten games, as one block; '' when none."""
    out = []
    for vid in tokuten.vndb_ids_for_cd(cd_id):
        try:
            s = vndb.info(vid)["story"]
        except vndb.VndbError:
            continue
        name = " / ".join(x for x in (s.get("title_jp"), s.get("title")) if x)
        text = (s.get("description") or "")[:2500]
        tags = ", ".join(s.get("tags") or [])
        if text or tags:
            out.append(f"Game: {name}\n" + (f"Story: {text}\n" if text else "") + (f"Game tags: {tags}" if tags else ""))
    return "\n\n".join(out)


STORY_CHARS = 700


def _ids(cd, vndb_id=None):
    """The VNDB games to use: the one typed in, else the ones this CD's tokuten are linked to."""
    if vndb_id and str(vndb_id).strip():
        vid = vndb.parse_id(vndb_id)
        if not vid:
            raise ValueError("That isn't a VNDB game id (like v1234) or vndb.org link.")
        return [vid]
    ids = tokuten.vndb_ids_for_cd(cd["id"])
    if not ids:
        raise ValueError("This CD has no VNDB game linked: type a VNDB id or link (like v1234) and try again.")
    return ids


def vndb_view(cd, vndb_id=None):
    """What is saved from VNDB for this CD's game(s), for the page to show (no network): {ids, games, linked}."""
    linked = bool(tokuten.vndb_ids_for_cd(cd["id"]))
    try:
        ids = _ids(cd, vndb_id)
    except ValueError:
        return {"ids": [], "games": [], "linked": linked}
    games = []
    for vid in ids:
        got = vndb.cached(vid)
        games.append({"vndb_id": vid, "pulled": bool(got), "story": (got or {}).get("story") or {},
                      "characters": (got or {}).get("characters") or []})
    return {"ids": ids, "games": games, "linked": linked}


def pull_vndb(cd, vndb_id=None):
    """The "Pull from VNDB" button: re-read the game's story and characters from VNDB (refreshing the disk cache),
    save the character spellings / genders / voice actors to the CD's glossary and the story to its voice notes.
    No LLM. Returns what was added; raises ValueError when the CD has no VNDB game, VndbError when VNDB fails."""
    ids = _ids(cd, vndb_id)
    rules, lines, stories, count = [], [], [], 0
    for vid in ids:
        data = vndb.info(vid, refresh=True)
        r, t = cast_notes(data["characters"])
        rules.append(r)
        lines.append(t)
        count += len(data["characters"])
        s = data["story"]
        body = re.sub(r"\s+", " ", s.get("description") or "").strip()
        if body:
            name = s.get("title_jp") or s.get("title") or vid
            stories.append(f"Story of the game {name}: {body[:STORY_CHARS]}")
    g, t = _save(cd["id"], merge(*rules), merge(*stories, *lines), tone_limit=MAX_TONE + MAX_CAST + len(stories))
    return {"glossary_added": g, "tone_added": t, "characters": count, "story": bool(stories)}


KATAKANA_NAME = re.compile(r"^[ァ-ヴー・＝=\su30FB　 ]+$")


def _given(name, original):
    """The name a character is called by: katakana names are already given-name first, kanji ones family first."""
    parts = name.split()
    if len(parts) < 2:
        return name or "Character"
    return parts[0].split("-")[0] if KATAKANA_NAME.match(original or "") else " ".join(parts[1:])


def primer(cd, vndb_id=None):
    """A plain-text primer on the CD's VNDB game, to paste into any translator or chat model:
    the story, then one 'X is called Y. Given is male.' line per character. Uses the cached VNDB data."""
    ids = _ids(cd, vndb_id)
    blocks = []
    for vid in ids:
        data = vndb.info(vid)
        desc = (data["story"].get("description") or "").strip()
        rows = [f"{c['original'] or c['name']} is called {c['name']}. {_given(c['name'], c['original'])} is {c['gender'] or 'unknown'}."
                for c in data["characters"] if c["name"] and c["name"].lower() not in GENERIC]
        blocks.append((f"Here is the story description:\n{desc}\n\n" if desc else "")
                      + "Here are characters in the story:\n" + "\n".join(rows))
    return "\n\n".join(blocks)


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
    text = "\n".join(f"{k}: {v}" for k, v in rows if v and str(v).strip())
    game = _vndb_story(cd["id"]) if cd.get("id") else ""
    return text + ("\n\nThis is a bonus drama for a game. About the game (from VNDB):\n" + game if game else "")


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
        # video cards and credits are not dialogue; a name mined from one would be Whisper's invention
        lines = [l for l in lines if l and not transcribe.is_junk_line(l)]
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


def _parse_reply(reply):
    """A mining reply → {"glossary": rules, "tone": lines}; anything that isn't a JSON object yields nothing."""
    m = re.search(r"\{.*\}", reply or "", re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    tone = data.get("tone")
    tone = "\n".join(str(x) for x in tone) if isinstance(tone, list) else str(tone or "")
    tone = tone_lines(tone)
    rules = valid_rules(data.get("glossary"))
    if not rules and "=" in tone:       # some models answer with the rules under "tone" and an empty glossary
        rules = valid_rules(tone)
        tone = clean_text("\n".join(l for l in tone.splitlines() if not _split_rule(l)[0]))
    return {"glossary": rules, "tone": tone}


def _ask(base, model, prompt):
    """One mining request → {"glossary": rules, "tone": lines}."""
    # A thinking model spends part of this budget on its reasoning before the JSON, so leave room for both: a
    # 14B answering the catalogue entry takes about 1,900 tokens, and a reply cut off has no JSON in it at all.
    return _parse_reply(translate._chat(base, model, prompt, max_tokens=3200, system=MINE_SYSTEM))


def _prompt(cd, known, tone, script=None):
    shown = ("Rules already collected (do not repeat them):\n" + known + "\n\n") if known else ""
    heard = ("Voice notes so far (add only what is new):\n" + tone + "\n\n") if tone else ""
    if script is None:
        return (f"Here is the catalogue entry for a Japanese drama CD.\n\n{_meta_block(cd)}\n\n"
                "Write the translator's notes as a JSON object with two keys:\n" + RULES_HOW + TONE_HOW_META)
    return (f"Catalogue entry:\n{_meta_block(cd)}\n\n{shown}{heard}"
            f"Here is part of the script (one subtitle per line):\n{script}\n\n"
            "Using the script and the catalogue entry, list NEW terms and notes as a JSON object with two keys:\n"
            + SCRIPT_RULES + TONE_HOW + "Use empty strings when there is nothing new.")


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
    return {"base": base, "model": model, "script": script, "windows": windows, "has_meta": has_meta,
            "has_vndb": has_vndb, "steps": int(has_vndb) + int(has_meta) + len(windows)}


def _mine(cd, plan, job, step=None):
    """Run the mining steps, adding to job's phase / glossary_added / tone_added / vndb_error and stopping
    when job["cancel"] is set. step() is called after each step. Raises TranslateError if the LLM is down."""
    step = step or (lambda: None)
    base, model, windows = plan["base"], plan["model"], plan["windows"]
    job.setdefault("glossary_skipped", 0)
    job.setdefault("skipped_rules", [])
    job.setdefault("tone_skipped", 0)
    job.setdefault("skipped_notes", [])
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
        if text is not None:        # a script extract: only terms that come back in the CD are worth a rule
            got["glossary"] = recurring(got["glossary"], plan["script"], keep=names_of(cd))
            got["tone"], notes_dropped = valid_tone(got["tone"])
        else:
            # A catalogue entry holds no dialogue, so anything it says about voices is invented from the track
            # titles — "The senior student speaks suspiciously", one line per track. The prompt asks for none;
            # this makes sure of it rather than trusting the model.
            got["tone"], notes_dropped = "", [l for l in tone_lines(got["tone"]).splitlines() if l.strip()]
        job["tone_skipped"] += len(notes_dropped)
        job["skipped_notes"] += notes_dropped[:3]
        # A rule that only spells the word's sound (神隠し=Kamikakushi) would put romaji in the English dialogue.
        got["glossary"], spelled = sound_only(got["glossary"], cd)
        job["glossary_skipped"] += len(spelled)
        job["skipped_rules"] += spelled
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
    job.setdefault("tone_skipped", 0)
    job.setdefault("skipped_notes", [])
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
    """Mine this CD's metadata, then its transcripts, for glossary rules and voice notes (local LLM only)."""
    plan = _plan(cd, opts)
    with _lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD's vocabulary is already being built.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "vocab", "cd_id": cd["id"], "title": cd["title"], "state": "queued",
               "total": plan["steps"], "done": 0, "phase": None, "glossary_added": 0, "tone_added": 0, "error": None,
               "glossary_skipped": 0, "skipped_rules": [], "tone_skipped": 0, "skipped_notes": [],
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
    hinted = [p for p in pairs if NAME_HINT.search(p[0]) and not transcribe.is_junk_line(p[0])]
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
