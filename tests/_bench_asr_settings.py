"""Which transcription setting drops lines? Runs the same track through the app's decoding options and reports how
much of the hand-corrected reference each one reproduces.

    python tests/_bench_asr_settings.py
"""
import pathlib
import re
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from core import db                       # noqa: E402
from audio import transcribe              # noqa: E402

CD_ID, TRACK = 1590, "01 壱、旧校舎の神隠し.mp3"
REF = pathlib.Path(r"D:\CLAUDE PROJECTS\discord bot\otome-study-bot\subs\01 壱、旧校舎の神隠し.jp.srt")

CASES = [
    ("vad off, no batch, no guards", dict(vad_filter=False, batch=0, guards=False)),
    ("vad on,  no batch, no guards", dict(vad_filter=True,  batch=0, guards=False)),
    ("vad on,  batch 8,  no guards", dict(vad_filter=True,  batch=8, guards=False)),
    ("vad on,  no batch, guards",    dict(vad_filter=True,  batch=0, guards=True)),
    ("vad off, no batch, guards",    dict(vad_filter=False, batch=0, guards=True)),
]


def ref_text():
    out = []
    for block in re.split(r"\n\s*\n", REF.read_text(encoding="utf-8").strip()):
        lines = [l for l in block.splitlines() if l.strip()]
        if len(lines) >= 3:
            out.append(" ".join(lines[2:]))
    return re.sub(r"[\s、。，「」『』…!?！？]", "", "".join(out))


def covered(ref, text):
    """Share of the reference's characters that a transcript actually contains, via 4-gram overlap."""
    got = set(text[i:i + 4] for i in range(len(text) - 3))
    hits = sum(1 for i in range(len(ref) - 3) if ref[i:i + 4] in got)
    return hits / max(len(ref) - 3, 1)


def main():
    from faster_whisper import WhisperModel, BatchedInferencePipeline
    cd = db.get_cd(CD_ID)
    pcm = transcribe.load_audio(str(pathlib.Path(cd["audio_dir"]) / TRACK))
    st = transcribe.get_settings()
    model = WhisperModel("large-v2", device="cuda", compute_type="float16", local_files_only=True)
    hot = transcribe.fit_prompt(model, transcribe.prompt_for(cd))
    ref = ref_text()
    print(f"reference: {len(ref)} chars\n")
    for label, c in CASES:
        t0 = time.time()
        kw = dict(language="ja", task="transcribe", beam_size=5, condition_on_previous_text=False,
                  vad_filter=c["vad_filter"], hotwords=hot, word_timestamps=c["guards"])
        if c["guards"]:
            kw["hallucination_silence_threshold"] = 2.0
        try:
            if c["batch"] and c["vad_filter"]:
                gen, _ = BatchedInferencePipeline(model=model).transcribe(
                    pcm, batch_size=c["batch"], without_timestamps=False, **kw)
            else:
                gen, _ = model.transcribe(pcm, **kw)
            lines = [s.text.strip() for s in gen if s.text.strip()]
        except Exception as e:                    # noqa: BLE001 - a benchmark reports, never raises
            print(f"{label:<32} FAILED {type(e).__name__}: {e}")
            continue
        text = re.sub(r"[\s、。，「」『』…!?！？]", "", "".join(lines))
        print(f"{label:<32} {len(lines):>3} lines  {len(text):>5} chars  "
              f"covers {covered(ref, text) * 100:>4.0f}% of the reference   ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
