"""Romaji readings of Japanese titles for the library's JP / EN switch (no translation, only the sounds).

運命のツガイを逃さない → "Unmei no Tsugai wo Nogasanai". fugashi + UniDic Lite (the word splitter from
📖 Learning → Setup) gives each word's reading; without it there is no romaji and the Japanese is shown.
Spelling follows the cast names: Hepburn with long vowels written out (Kentarou, Shuuchaku), は/へ/を as
particles → wa / e / wo. Readings of names and rare kanji can be wrong: it's a reading aid, not a source.
"""
import functools
import re
import unicodedata

_K = dict(zip("あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわゐゑをん"
              "がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽゔ",
              "a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho "
              "ma mi mu me mo ya yu yo ra ri ru re ro wa i e wo n ga gi gu ge go za ji zu ze zo da ji zu de do "
              "ba bi bu be bo pa pi pu pe po vu".split()))
_SMALL = {"ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o", "ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ゎ": "wa"}
_PAIRS = {"ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo", "てぃ": "ti", "でぃ": "di", "とぅ": "tu", "どぅ": "du",
          "うぃ": "wi", "うぇ": "we", "うぉ": "wo", "ゔぁ": "va", "ゔぃ": "vi", "ゔぇ": "ve", "ゔぉ": "vo",
          "しぇ": "she", "じぇ": "je", "ちぇ": "che", "つぁ": "tsa", "つぃ": "tsi", "つぇ": "tse", "つぉ": "tso",
          "いぇ": "ye", "くぁ": "kwa", "ぐぁ": "gwa", "てゅ": "tyu", "でゅ": "dyu", "ふゅ": "fyu"}
_PARTICLE = {"は": "wa", "へ": "e", "を": "wo"}
_PUNCT = {"『": " \"", "』": "\" ", "「": " \"", "」": "\" ", "【": " [", "】": "] ", "〈": " <", "〉": "> ",
          "《": " <<", "》": ">> ", "〜": "~", "～": "~", "・": " ", "、": ", ", "。": ". ", "×": " x ", "♡": "♡",
          "…": "...", "‥": "..", "♪": "♪", "☆": "☆", "★": "★", "　": " "}
JAPANESE = re.compile(r"[぀-ヿ㐀-鿿]")
_GLUE = ("助動詞", "接尾辞")         # stick to the word before: 逃さ+ない → nogasanai, 獣+じみ+た → kemonojimita


def kana(text):
    """Kana (hiragana or katakana) → lower-case romaji, or None when something isn't kana."""
    s = "".join(chr(ord(c) - 0x60) if "ァ" <= c <= "ヶ" else c for c in text)
    out, i = "", 0
    while i < len(s):
        c, nxt = s[i], s[i + 1:i + 2]
        if s[i:i + 2] in _PAIRS:
            out += _PAIRS[s[i:i + 2]]
            i += 2
            continue
        if c == "っ":
            r = _PAIRS.get(s[i + 1:i + 3]) or _K.get(nxt, "")
            out += ("t" if r.startswith("ch") else r[:1]) if r else TSU if not nxt else ""
        elif nxt in ("ゃ", "ゅ", "ょ") and c in _K and c not in "あいうえおやゆよわん":
            base = _K[c]
            out += (base[:-1] if base in ("shi", "chi", "ji") else base[:-1] + "y") + _SMALL[nxt][1]
            i += 1
        elif c == "ー":
            out += out[-1:] if out and out[-1] in "aiueo" else ""
        elif c == "ん":
            out += "n'" if nxt and (_K.get(nxt, "x")[0] in "aiueoy") else "n"
        elif c in _K:
            out += _K[c]
        elif c in _SMALL:
            out += _SMALL[c]
        else:
            return None
        i += 1
    return out


_tagger = {}


def _tag(text):
    if "t" not in _tagger:
        try:
            import fugashi
            _tagger["t"] = fugashi.Tagger()
        except Exception:       # not installed (📖 Learning → Setup adds it), or no dictionary
            _tagger["t"] = None
    return _tagger["t"](text) if _tagger["t"] else None


_OPEN = {"『": "“", "「": "“", "【": "[", "〈": "<", "《": "<<", "（": "(", "(": "(", "［": "[", "[": "["}
_CLOSE = {"』": "”", "」": "”", "】": "]", "〉": ">", "》": ">>", "）": ")", ")": ")", "］": "]", "]": "]",
          "、": ",", "。": ".", "！": "!", "!": "!", "？": "?", "?": "?", "…": "...", "‥": "..", "：": ":", ":": ":"}
_HONORIFIC = ("ちゃん", "くん", "君", "さん", "様", "さま", "たん")
KANA = re.compile(r"[ぁ-ゖァ-ヺ]")
TSU = ""      # a word-final っ, doubled into the next sound when they join (待っ+て → matte)



def _words(text, parts, chinese_ok):
    """Add text's words to parts ([romaji, kind, space before]; kind w word, p particle, o/c bracket, x other).
    False when it looks like Chinese."""
    double = False
    for w in _tag(text):
        f, surf = w.feature, w.surface
        pos = getattr(f, "pos1", "") or ""
        space = bool(w.white_space)
        if surf in ("っ", "ッ"):
            double = True
            continue
        if surf in _OPEN or surf in _CLOSE:
            parts.append([_OPEN.get(surf) or _CLOSE[surf], "o" if surf in _OPEN else "c", space])
            continue
        if not JAPANESE.search(surf) or pos in ("補助記号", "空白"):
            r = unicodedata.normalize("NFKC", "".join("~" if ch in "〜～" else "x" if ch == "×" else " " if ch in "・･　" else ch
                                                      for ch in surf))
            parts.append([r.strip() or " ", "x", space or not r.strip()])      # ・ becomes a plain space
            continue
        reading = getattr(f, "kana", None) or (None if re.search(r"[㐀-鿿]", surf) else surf)
        r = _PARTICLE[surf] if pos == "助詞" and surf in _PARTICLE else kana(reading) if reading else None
        if r is None:
            if not chinese_ok:
                return False    # Chinese, most likely: 诈骗师的陷阱
            r = surf
        if double and r and r[0] not in "aiueo":
            r = ("t" if r.startswith("ch") else r[0]) + r
        glue = pos in _GLUE or pos == "記号" or double or (pos == "助詞" and getattr(f, "pos2", "") == "接続助詞" and surf in ("て", "で"))
        double = False
        if glue and parts and parts[-1][1] == "w" and not space:
            prev = parts[-1][0]
            if prev.endswith(TSU):
                prev = prev[:-1] + ("t" if r.startswith("ch") else r[:1])
            parts[-1][0] = prev + (("-" + r) if surf in _HONORIFIC else r)
        else:
            parts.append([r[:1].upper() + r[1:] if pos != "助詞" else r, "p" if pos == "助詞" else "w", space])
    return True


@functools.lru_cache(maxsize=8192)
def title(text, names=()):
    """Japanese title → romaji reading. names: ((Japanese, romaji), …) spelled as given wherever they appear
    (the CD's cast: 鈴木達央 → Suzuki Tatsuhisa, which the dictionary alone would misread). None when there's
    nothing Japanese in it, the splitter is missing, or it looks like Chinese."""
    if not text or not JAPANESE.search(text) or _tag("") is None:
        return None
    names = {jp: en for jp, en in names if jp and en and len(jp) > 1}
    pieces = re.split("(" + "|".join(map(re.escape, sorted(names, key=len, reverse=True))) + ")", text) if names else [text]
    parts, chinese_ok = [], bool(KANA.search(text))
    for n, piece in enumerate(pieces):
        if n % 2:
            parts.append([names[piece], "w", False])
        elif piece and not _words(piece, parts, chinese_ok):
            return None
    out = ""
    for i, (r, kind, space) in enumerate(parts):
        prev = parts[i - 1] if i else None
        if prev is None or prev[1] == "o" or kind == "c" or r[:1] in ",.!?:":
            gap = ""
        elif prev[1] == "x" and kind == "x":
            gap = " " if space else ""      # Latin text keeps its own spacing: Vol.3, CV.
        else:
            gap = " "
        out += gap + r
    return re.sub(r"\s+", " ", out.replace(TSU, "")).strip() or None
