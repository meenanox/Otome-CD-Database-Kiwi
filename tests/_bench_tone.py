"""Does a model keep the speaker's tone, and resolve the subject Japanese leaves out? Runs a set of real dialogue
cues through the app's own subtitle prompt and prints each one next to the hand-made reference translation.

    python tests/_bench_tone.py hy-mt2-7b qwen/qwen3-14b

The cues are all ヒフミ (a brash tengu: 俺 / あんた / 〜ぜ / 〜ねえ), except cue 45, which holds two speakers — the
heroine's polite 「どこにいるんでしょう?」 and his 「見えないのは当然だろう?」 — so a model that flattens the
register shows it there. Cue 31 and 57 leave the subject out entirely (who moved the mound; who can't shake whom).
"""
from __future__ import annotations

import pathlib
import re
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from core import db                       # noqa: E402
from audio import translate as T          # noqa: E402

BASE = "http://127.0.0.1:1234/v1"
SUBS = pathlib.Path(r"D:\CLAUDE PROJECTS\discord bot\otome-study-bot\subs")
JP_FILE = SUBS / "01 壱、旧校舎の神隠し.jp.srt"
EN_FILE = SUBS / "01 壱、旧校舎の神隠し.en.srt"
CD_ID = 1590

# 24 おほほ、いい悲鳴だな。 / 25 久しぶりだぜ… / 26 まさか女が… / 29 俺?この姿見てわからねぇか?
# 31 それをわざわざ移動したのは、あんたたち人間だろ? / 32 やっと気づいたな。俺が誰なのか。
# 36 あんたはどうされたい? / 39 どこに行く気だ?逃がすかよ。 / 42 逃げてみろよ。足がすくんで…
# 43 ふっふ。情けねえなあ。 / 45 どこにいるんでしょう? 見えないのは当然だろう? (two speakers)
# 47 取り憑かれた気分は? / 51 耳を塞いだってだーめ。 / 57 何してる、振りほどけるわけないだろ。
CUES = [24, 25, 26, 29, 31, 32, 36, 39, 42, 43, 45, 47, 51, 57]


def read(path):
    out = {}
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = [l for l in block.splitlines() if l.strip()]
        if len(lines) >= 3 and lines[0].isdigit():
            out[int(lines[0])] = " ".join(lines[2:])
    return out


def main():
    models = sys.argv[1:] or ["hy-mt2-7b"]
    jp, en = read(JP_FILE), read(EN_FILE)
    cd = db.get_cd(CD_ID)
    texts = [jp[i] for i in CUES]
    rules = len((cd.get("glossary") or "").splitlines())
    notes = len((cd.get("tone_notes") or "").splitlines())
    print(f"cues: {CUES}\nCD glossary: {rules} rules, tone notes: {notes} lines\n")
    for model in models:
        t0 = time.time()
        try:
            got = T.translate(texts, engine="llm", base_url=BASE, model=model, style="subtitles",
                              glossary=cd.get("glossary"), tone=cd.get("tone_notes"))
        except T.TranslateError as e:              # noqa: BLE001 - a benchmark reports, never raises
            print(f"### {model}: FAILED {e}\n")
            continue
        secs = time.time() - t0
        print(f"### {model}  ({secs:.1f}s for {len(CUES)} cues, {secs / len(CUES):.2f}s/cue)")
        for i, j, ref, g in zip(CUES, texts, (en[i] for i in CUES), got):
            print(f"  {i} JP : {j}")
            print(f"     REF: {ref}")
            print(f"     GOT: {g.strip()}")
        print()


if __name__ == "__main__":
    main()
