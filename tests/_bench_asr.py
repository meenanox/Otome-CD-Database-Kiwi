"""Does a different Whisper model hear this track better? Re-transcribes one real track with each cached model,
using this app's own settings and Whisper prompt, then counts the mishearings we know about by hand.

    python tests/_bench_asr.py large-v2 large-v3 kotoba-whisper-v2.0-faster
"""
from __future__ import annotations

import os
import pathlib
import re
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from core import db                       # noqa: E402
from audio import transcribe              # noqa: E402
from audio import whisper_prompt          # noqa: E402

CD_ID = 1590
TRACK = "01 壱、旧校舎の神隠し.mp3"
# what the ASR got wrong on this track, from the hand-corrected subtitle file
WRONG = {"急行車": "旧校舎", "休校舎": "旧校舎", "天狗の束": "天狗の塚", "よそえ": "よそへ",
         "売りほどける": "振りほどける", "西裏": "西の"}
REFERENCE = pathlib.Path(r"D:\CLAUDE PROJECTS\discord bot\otome-study-bot\subs"
                         r"\01 壱、旧校舎の神隠し.jp.srt")


def reference_lines():
    out = []
    for block in re.split(r"\n\s*\n", REFERENCE.read_text(encoding="utf-8").strip()):
        lines = [l for l in block.splitlines() if l.strip()]
        if len(lines) >= 3:
            out.append(" ".join(lines[2:]))
    return out


def run(model_id, audio, hot, cond=False):
    from faster_whisper import WhisperModel
    settings = transcribe.get_settings()
    device = "cuda" if settings["device"] != "cpu" else "cpu"
    t0 = time.time()
    model = WhisperModel(model_id, device=device, compute_type="float16" if device == "cuda" else "int8",
                         local_files_only=True)
    # the app decodes with its own PyAV loader (faster-whisper's passes an argument newer PyAV dropped)
    pcm = transcribe.load_audio(audio)
    segs, _info = model.transcribe(
        pcm, language="ja", task="transcribe", beam_size=settings["beam_size"],
        vad_filter=settings["vad_filter"], condition_on_previous_text=cond,
        hotwords=transcribe.fit_prompt(model, hot) if hot else None,
        **({"chunk_length": 15} if "kotoba" in model_id else {}))
    lines = [s.text.strip() for s in segs]
    return lines, time.time() - t0


def main():
    models = sys.argv[1:] or ["large-v2", "large-v3", "kotoba-whisper-v2.0-faster"]
    cd = db.get_cd(CD_ID)
    audio = os.path.join(cd["audio_dir"], TRACK)
    if not os.path.isfile(audio):
        raise SystemExit(f"missing audio: {audio}")
    hot = transcribe.prompt_for(cd)
    if os.environ.get("ASR_PROMPT") == "clean":
        # what the prompt should say for this CD: the correct names, none of the mined mistakes
        hot = ("ドラマCD『幽幻ロマンチカ』。登場人物：ヒフミ、鴉天狗、大橋賢一郎、七不思議、旧校舎の神隠し。"
               "呼び方：貴女、俺、僕、お前、君、あなた。")
    if os.environ.get("ASR_PROMPT") == "off":
        hot = None                                  # "Hint names from this CD" unticked
    cond = os.environ.get("ASR_COT") == "1"         # "Condition on previous text" ticked
    print(f"audio: {TRACK}\nwhisper prompt: {hot!r}\ncondition on previous text: {cond}\n")
    ref = reference_lines()
    print(f"hand-corrected reference: {len(ref)} lines\n")
    for model_id in models:
        try:
            lines, secs = run(model_id, audio, hot, cond)
        except Exception as e:                     # noqa: BLE001 - a benchmark reports, never raises
            print(f"### {model_id}: FAILED {type(e).__name__}: {e}\n")
            continue
        text = "\n".join(lines)
        hits = {bad: (text.count(bad), text.count(good)) for bad, good in WRONG.items()}
        print(f"### {model_id}  ({secs:.1f}s, {len(lines)} lines)")
        print("   wrong → right (count in this transcript):")
        for bad, (n_bad, n_good) in hits.items():
            print(f"   {bad:<8} {n_bad:>2}×   {WRONG[bad]:<10} {n_good:>2}×")
        joined = "".join(text)
        print(f"   chars: {len(joined)}  (reference: {len(''.join(ref))})")
        print()


if __name__ == "__main__":
    main()
