"""The prompt Whisper gets before it transcribes a CD: the names it should spell right.

Whisper copies the spelling and style of the text it is shown before each 30 s window, so a short line of
the CD's own names (in kanji / katakana exactly as written on the cover), the forms of address and the
pronouns its characters use make it write 龍司 instead of りゅうじ and お嬢様 instead of おじょうさま.
It is not an instruction: Whisper doesn't read prompts as orders, only as "the text so far", so the draft
reads like a small, punctuated catalogue note. The same template suits every CD; only the names change.

"Search metadata" looks in everything the library knows about the CD:

  title          UNDER:DOLL 02.シオン, Corpse†Heart 1st Night リジィ CV.木村良平 — the name after the volume number
  cast           voice actors' characters and the actors' Japanese names (free talks say them out loud)
  characters     profile blurbs: 片桐　龍司（かたぎり　りゅうじ）, ウィリアム・エドワーズ（William Edwards）
  synopsis       names with an honorific (龍司くん), recurring katakana words, how the listener is called (貴女, お嬢様)
  glossary       the translator's 日本語=English rules (mined or typed)
  VNDB           a game tokuten's characters and their voice actors
  track titles   recurring katakana words

The result is ordered by how sure we are, then cut to what fits Whisper's prompt window.
"""
import re
from collections import Counter

MAX_CHARS = 180         # shown in the editor; the decoder trims by tokens again (see transcribe.fit_prompt)
MAX_NAMES = 16

KANJI = "一-鿿々〆ヵヶ"
KATA = "ァ-ヴー・＝="
KANA_ONLY = re.compile(r"^[ぁ-ゖァ-ヺー・\s]+$")      # a name written without kanji can't be a kanji homophone
JP_NAME = f"[{KANJI}{KATA}]"
# 片桐　龍司（かたぎり　りゅうじ）   レミ・バリエ（Rémi Barrier）
WITH_READING = re.compile(rf"({JP_NAME}{{1,14}}(?:[ 　]{JP_NAME}{{1,8}})?)[ 　]*[（(]([ぁ-んa-zA-ZÀ-ÿ 　・]+)[）)]")
CV = re.compile(rf"({JP_NAME}{{1,12}})[ 　]*[（(]?\s*(?:CV|ＣＶ|cv)\s*[.．:：]?\s*([{KANJI}ぁ-んァ-ヴー 　]{{2,10}})")
HONORIFIC = re.compile(rf"(?<![おご{KANJI}ァ-ヴー])([{KANJI}]{{1,4}}|[ァ-ヴー]{{2,8}})(さん|くん|君|ちゃん|様|さま|先輩|先生|殿|兄さん|姉さん)")
KATA_WORD = re.compile(r"[ァ-ヴ][ァ-ヴー]{2,}")
# the bit of a title after its volume number: "02.シオン", "1st Night リジィ", "Vol.3 ～ 真琴", "第2巻 蓮"
TITLE_NAME = re.compile(rf"(?:\d+\s*[.．:：\-)]|\d+(?:st|nd|rd|th)\s+\w+|vol\.?\s*\d+|第\s*\d+\s*[巻話弾夜章]|#\d+)"
                        rf"\s*[～~\-–「『【]?\s*({JP_NAME}{{1,10}})", re.I)

# how a drama CD's characters say "I" / "you" and call the listener; kept when the metadata uses them
PRONOUNS = ("俺", "オレ", "僕", "ボク", "私", "俺様", "オレサマ", "お前", "おまえ", "君", "キミ", "あなた", "貴女", "貴方",
            "あんた", "てめえ", "お嬢様", "ご主人様", "主様", "姫", "先輩", "先生")
DEFAULT_PRONOUNS = ("俺", "僕", "お前", "君", "あなた")
# katakana that is ordinary vocabulary, not a name worth biasing towards
COMMON_KATA = {"ドラマ", "シチュエーション", "キャラクター", "キャラクターソング", "ソング", "トラック", "ボイス", "ダミーヘッド",
               "バイノーラル", "フリートーク", "キャスト", "トーク", "ミュージカル", "ストーリー", "シリーズ", "オリジナル",
               "パート", "ボーナス", "エンディング", "オープニング", "プロローグ", "エピローグ", "スペシャル", "メッセージ",
               "コメント", "ジャケット", "イラスト", "ヒロイン", "アニメイト", "ステラワース", "グッズ", "セット", "ポスター",
               "ブロマイド", "ショップ", "サイン", "イベント", "ゲーム", "アプリ", "シナリオ", "ネタバレ", "マイク", "ライブ",
               "ボーナストラック", "シーン", "タイトル", "ヘッドホン", "イヤホン", "ステレオ", "リスナー"}
TERM_SOURCES = {"recurring"}
GENERIC_READINGS = {"あなた", "きみ", "おまえ", "わたし"}
GENERIC_NAMES = {"主人公", "ヒロイン", "あなた", "貴女", "貴方", "彼女", "彼", "少女", "少年", "先生", "先輩"}


def _clean(s):
    return re.sub(r"[ 　]+", " ", str(s or "")).strip()


def _jp(s):
    return bool(re.search(rf"[{KANJI}ぁ-んァ-ヴ]", s or ""))


class _Names:
    """Collects names with where they came from, first source wins the ordering."""

    def __init__(self):
        self.items, self.sources = [], {}

    def add(self, name, source, split=True):
        name = _clean(name).strip("・=＝ ")
        if not name or not _jp(name) or name in GENERIC_NAMES or name in COMMON_KATA or len(name) > 16:
            return
        whole = name.replace(" ", "")
        if whole not in self.sources:
            self.items.append(whole)
            self.sources[whole] = source
        # 片桐 龍司 / ウィリアム・エドワーズ: the given name alone is how characters call each other
        parts = re.split(r"[ ・=＝]", name)
        if split and len(parts) == 2:
            for p in parts:
                if len(p) > 1 and p not in self.sources and p not in COMMON_KATA:
                    self.items.append(p)
                    self.sources[p] = source


def title_names(title):
    """Character names a title carries: 'UNDER:DOLL 02.シオン' → シオン, '… リジィ CV.木村良平' → リジィ, 木村良平."""
    out = []
    t = _clean(title)
    for m in CV.finditer(t):
        out.append(("title", m.group(1)))
        out.append(("title-cv", _clean(m.group(2))))
    no_cv = CV.sub(r"\1", t)
    for m in TITLE_NAME.finditer(no_cv):
        out.append(("title", m.group(1)))
    return out


def story_terms(text):
    """Recurring katakana words of a game's story (VNDB description): its invented terms and places."""
    kata = Counter(KATA_WORD.findall(str(text or "")))
    return [w for w, n in kata.most_common() if n >= 2 and w not in COMMON_KATA][:8]


def gather(cd, vndb_cast=None, vndb_terms=None):
    """Every name / term found for this CD: [(term, source)], most certain first."""
    names = _Names()
    for title in (cd.get("title_jp"), cd.get("title")):
        for src, n in title_names(title):
            names.add(n, src, split=src != "title-cv")
    for va in cd.get("voice_actors") or []:
        if va.get("character"):
            names.add(va["character"], "cast")
    blurb = str(cd.get("characters") or "")
    for m in WITH_READING.finditer(blurb):
        if _clean(m.group(2)) not in GENERIC_READINGS:      # 担当編集（あなた） is a role, not a reading
            names.add(m.group(1), "characters")
    for m in CV.finditer(blurb):
        names.add(m.group(1), "characters")
    for line in blurb.splitlines():           # a profile that starts with a bare name line: 月岡　ハルキ
        line = _clean(line)
        if line and re.fullmatch(rf"{JP_NAME}{{1,8}}(?: {JP_NAME}{{1,8}})?", line):
            names.add(line, "characters")
    # A mined glossary rule is the app's own guess at the script, so showing it to Whisper as a prompt teaches the
    # model its own mistake: with 急行車 (the mishearing of 旧校舎) in the prompt, large-v2 wrote it six times in one
    # track, and without it, none. A kana-only term can't be that kind of trap — a kanji homophone can — so a kanji
    # term joins the prompt only once the catalogue itself spells it.
    catalogue = " ".join(str(x or "") for x in (
        cd.get("title"), cd.get("title_jp"), cd.get("title_en"), cd.get("series"), cd.get("series_jp"),
        cd.get("characters"), cd.get("synopsis"), cd.get("original_work"),
        *(t.get("title") for t in (cd.get("tracks") or []) if isinstance(t, dict))))
    for rule in (cd.get("glossary") or "").splitlines():
        left = rule.replace("＝", "=").partition("=")[0].strip()
        if "=" in rule.replace("＝", "=") and _jp(left) and len(left) <= 12:
            if KANA_ONLY.match(left) or left in catalogue:
                names.add(left, "glossary")
    for n in vndb_cast or []:
        names.add(n, "VNDB")
    for w in vndb_terms or []:
        names.add(w, "recurring")
    text = "\n".join(str(x or "") for x in (blurb, cd.get("synopsis")))
    for m in HONORIFIC.finditer(text):
        if m.group(1) not in GENERIC_NAMES:
            names.add(m.group(1), "synopsis")
    tracks = " ".join(str(t.get("title") or "") for t in (cd.get("tracks") or []) if isinstance(t, dict))
    kata = Counter(KATA_WORD.findall(text + " " + tracks + " " + str(cd.get("series_jp") or "")))
    for w, n in kata.most_common():
        if n >= 2 and w not in COMMON_KATA:
            names.add(w, "recurring")
    for va in cd.get("voice_actors") or []:          # actors last: only free talks say them
        if va.get("name_jp"):
            names.add(va["name_jp"], "voice actor", split=False)
    return [(n, names.sources[n]) for n in names.items]


def pronouns(cd):
    """The pronouns / forms of address the metadata uses, in the CD's own spelling; a common set when it has none."""
    text = "\n".join(str(cd.get(k) or "") for k in ("title", "title_jp", "characters", "synopsis", "tone_notes"))
    found = [p for p in PRONOUNS if p in text]
    # profiles mostly say how the listener is called; the speakers' own 俺 / 僕 are filled in from the common set
    return found + [p for p in DEFAULT_PRONOUNS if p not in found][:max(0, 6 - len(found))]


def _work(cd):
    """The work's name without the volume / character part: 'UNDER:DOLL 02.シオン' → 'UNDER:DOLL'."""
    for k in ("series_jp", "title_jp", "title"):
        v = _clean(cd.get(k))
        if not v:
            continue
        cut = TITLE_NAME.search(v)
        v = _clean(v[:cut.start()] if cut and cut.start() > 1 else CV.sub(r"\1", v)).rstrip(" -–～~")
        if v:
            return v[:40]
    return ""


def compose(work, names, words, terms=(), limit=MAX_CHARS):
    """The prompt text itself, one template for every CD:

        ドラマCD『UNDER:DOLL』。登場人物：シオン、片桐龍司、龍司。用語：パティシエ。呼び方：俺、お前、お嬢様。

    Names, then terms, are added until the line is full, so the surest ones always make it in."""
    head = f"ドラマCD『{work}』。" if work else "ドラマCDの会話。"
    tail = f"呼び方：{'、'.join(words)}。" if words else ""

    def text(ns, ts):
        return (head + (f"登場人物：{'、'.join(ns)}。" if ns else "") + (f"用語：{'、'.join(ts)}。" if ts else "") + tail)

    picked, picked_terms = [], []
    for n in names:
        if len(picked) >= MAX_NAMES or len(text(picked + [n], [])) > limit:
            break
        picked.append(n)
    for t in terms:
        if len(text(picked, picked_terms + [t])) > limit:
            break
        picked_terms.append(t)
    out = text(picked, picked_terms)
    return out if len(out) <= limit else text(picked, picked_terms)[:limit]


def draft(cd, vndb_cast=None, vndb_terms=None):
    """{prompt, names: [{name, source}], pronouns, thin} — `thin` when the metadata named nobody."""
    found = gather(cd, vndb_cast, vndb_terms)
    words = pronouns(cd)
    return {"prompt": compose(_work(cd), [n for n, src in found if src not in TERM_SOURCES], words,
                              [n for n, src in found if src in TERM_SOURCES]),
            "names": [{"name": n, "source": s} for n, s in found],
            "pronouns": words, "thin": not found}
