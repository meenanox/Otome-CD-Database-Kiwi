"""Can a local LLM proofread Whisper's mishearings? Transcribes the track again, then has a model fix the lines
with the CD's own metadata in front of it, and counts the known mistakes before and after.

    python tests/_bench_proofread.py qwen/qwen3-14b
"""
from __future__ import annotations

import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
import requests  # noqa: E402

from core import db                       # noqa: E402
from audio import transcribe              # noqa: E402

CD_ID, TRACK = 1590, "01 壱、旧校舎の神隠し.mp3"
BASE = "http://127.0.0.1:1234/v1"
WRONG = ("急行車", "天狗の束", "よそえ", "売りほどける", "西裏", "休校舎")
RIGHT = ("旧校舎", "天狗の塚", "よそへ", "振りほどける", "西の")

SYSTEM = ("You proofread machine-transcribed Japanese subtitles of a drama CD. Whisper mishears kanji that sound "
          "alike, splits words and invents readings. Fix only clear mishearings, using the catalogue entry as the "
          "authority on names and places. Change nothing else: no rewording, no punctuation changes, no merging or "
          "splitting of lines. Reply with one JSON object: {\"lines\": [...]} — the same number of strings, in order.")


def main():
    model = sys.argv[1] if len(sys.argv) > 1 else "qwen/qwen3-14b"
    cd = db.get_cd(CD_ID)
    pcm = transcribe.load_audio(os.path.join(cd["audio_dir"], TRACK))
    from faster_whisper import WhisperModel
    whisper = WhisperModel("large-v2", device="cuda", compute_type="float16", local_files_only=True)
    hot = transcribe.fit_prompt(whisper, transcribe.prompt_for(cd))
    segs, _ = whisper.transcribe(pcm, language="ja", task="transcribe", beam_size=5, vad_filter=True,
                                 condition_on_previous_text=False, hotwords=hot)
    lines = [s.text.strip() for s in segs]
    before = {w: sum(l.count(w) for l in lines) for w in WRONG}

    entry = ("Title: 超密着！取り憑かれCD 「幽幻ロマンチカ」 第壱の謎 鴉天狗 ヒフミ\n"
             "Series: 幽幻ロマンチカ\nCast: Oohashi Kenichirou (大橋賢一郎)\n"
             "Tracks: 旧校舎の神隠し | ある日の授業 | 取り憑かれデート | 星降る折りがみ | とり壊しは突然に | 永遠を誓う\n"
             "Synopsis: これは貴女と六人の物の怪の、七不思議を解き明かす、恋の物語。超密着！取り憑かれCD\n"
             "Characters: ヒフミ（鴉天狗）")
    r = requests.post(BASE + "/chat/completions", timeout=1800, json={
        "model": model, "temperature": 0.1, "max_tokens": 4000, "stream": False,
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": f"Catalogue entry:\n{entry}\n\nLines:\n"
                                                 + json.dumps(lines, ensure_ascii=False)}]})
    data = r.json()
    reply = data["choices"][0]["message"].get("content") or ""
    start, stop = reply.find("["), reply.rfind("]")
    try:
        fixed = json.loads(reply[start:stop + 1]) if start >= 0 else []
    except ValueError:
        fixed = []
    after = {w: sum(l.count(w) for l in fixed) for w in WRONG}
    print(f"model: {model}   lines in: {len(lines)}  lines out: {len(fixed)}")
    print(f"usage: {data.get('usage')}")
    print(f"{'term':<10}{'before':>7}{'after':>7}")
    for w in WRONG:
        print(f"{w:<10}{before[w]:>7}{after[w]:>7}")
    print("\ncorrections the model made:")
    for a, b in zip(lines, fixed):
        if a != b:
            print(f"  {a}\n→ {b}")
    print("\ncorrect terms now present:", {w: sum(l.count(w) for l in fixed) for w in RIGHT})


if __name__ == "__main__":
    main()
