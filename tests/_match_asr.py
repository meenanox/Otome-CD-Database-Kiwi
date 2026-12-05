"""How much of the hand-corrected reference does a transcript actually reproduce, by sequence alignment
rather than line prefixes (Subtitle Edit re-segments every line, so prefixes are useless).

    python tests/_match_asr.py "file1.srt" "file2.srt" ...
"""
import difflib
import pathlib
import re
import sys

REF = pathlib.Path(r"D:\CLAUDE PROJECTS\discord bot\otome-study-bot\subs\01 壱、旧校舎の神隠し.jp.srt")
TERMS = ("旧校舎", "急行車", "急降車", "降車", "天狗の塚", "天狗の束", "よそへ", "よそえ", "振りほどける",
         "売りほどける", "廊下", "ロープ", "罰が当たる", "バチが当たる")
TIME = re.compile(r"(\d+):(\d+):(\d+),(\d+)\s*-->\s*(\d+):(\d+):(\d+),(\d+)")


def cues(path):
    out = []
    for block in re.split(r"\n\s*\n", pathlib.Path(path).read_text(encoding="utf-8-sig").replace("\r", "").strip()):
        lines = [l for l in block.splitlines() if l.strip()]
        if len(lines) >= 3 and TIME.search(lines[1]):
            out.append(" ".join(lines[2:]))
    return out


def plain(text):
    return re.sub(r"[\s、。，「」『』…!?！？・]", "", text)


def main():
    ref = plain("".join(cues(REF)))
    print(f"reference: {len(ref)} chars\n")
    for path in sys.argv[1:]:
        cs = cues(path)
        text = plain("".join(cs))
        sm = difflib.SequenceMatcher(None, ref, text, autojunk=False)
        matched = sum(b.size for b in sm.get_matching_blocks())
        print(f"### {pathlib.Path(path).name}")
        print(f"  {len(cs)} cues, {len(text)} chars, {matched / len(ref) * 100:.0f}% of the reference matched")
        counts = {t: text.count(t) for t in TERMS if text.count(t)}
        print(f"  terms: {counts}")
        # a cue that starts or ends in the middle of a word: split without punctuation on either side
        cut = 0
        for a, b in zip(cs, cs[1:]):
            if not re.search(r"[、。…!?！？」』]$", a.strip()) and re.match(r"[ぁ-ゖァ-ヺ]", b.strip()):
                cut += 1
        print(f"  cues cut mid-phrase from the next line: {cut}")
        print()


if __name__ == "__main__":
    main()
