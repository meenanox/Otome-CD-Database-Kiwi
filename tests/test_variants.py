"""Kept subtitle runs: the keeper, the runs it replaces, promotion, deletion, and the model on each.

No model is loaded here — save_run() takes the finished .srt text, which is exactly what a transcription
writes, so these tests cover the storage rules without touching Whisper.
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR = d
from audio import transcribe
transcribe.TRANSCRIPTS_DIR = os.path.join(d, "transcripts")

AUDIO = os.path.join(d, "CD")
os.makedirs(AUDIO, exist_ok=True)
TRACK = "01 Track.mp3"
open(os.path.join(AUDIO, TRACK), "wb").close()


def srt(text):
    return "1\n00:00:01,000 --> 00:00:02,000\n%s\n" % text


def paths(ext=".srt"):
    return transcribe._transcript_paths(os.path.join(AUDIO, TRACK), AUDIO, ext)


def keeper():
    return os.path.join(AUDIO, "01 Track.srt")


def keeper_en():
    return os.path.join(AUDIO, "01 Track.en.srt")


def kept(name):
    return os.path.join(transcribe._vdir(AUDIO, TRACK), name)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def primary(rows, kind="jp"):
    return [v for v in rows if v["primary"] and v["kind"] == kind][0]


def test_a_run_becomes_the_keeper_and_the_one_it_replaces_is_kept():
    transcribe.save_run(AUDIO, TRACK, "jp", "large-v2", paths(), text=srt("こんにちは"))
    assert "こんにちは" in read(keeper())
    transcribe.save_run(AUDIO, TRACK, "jp", "kotoba-v2", paths(), text=srt("おはよう"))
    assert "おはよう" in read(keeper())                      # newest is the keeper
    assert "こんにちは" in read(kept("large-v2.srt"))        # and the run it replaced is not lost
    assert primary(transcribe.variants(AUDIO, TRACK))["model"] == "kotoba-v2"


def test_promote_swaps_the_keeper_and_keeps_both():
    transcribe.promote_variant(AUDIO, TRACK, "large-v2.srt")
    assert "こんにちは" in read(keeper())
    assert "おはよう" in read(kept("kotoba-v2.srt"))
    assert primary(transcribe.variants(AUDIO, TRACK))["model"] == "large-v2"


def test_model_names_with_dots_survive_the_filename():
    transcribe.save_run(AUDIO, TRACK, "jp", "Qwen3.5-9B", paths(), text=srt("テスト"))
    assert "テスト" in read(keeper())
    assert primary(transcribe.variants(AUDIO, TRACK))["model"] == "Qwen3.5-9B"
    transcribe.promote_variant(AUDIO, TRACK, "kotoba-v2.srt")          # demotes it under its dotted name
    assert os.path.isfile(kept("Qwen3.5-9B.srt"))
    assert "Qwen3.5-9B" in [v["model"] for v in transcribe.variants(AUDIO, TRACK)]


def test_english_remembers_its_source_and_goes_stale_when_japanese_changes():
    transcribe.save_run(AUDIO, TRACK, "en", "google", paths(transcribe.TRANSLATION_EXT), text=srt("Hello"))
    assert "Hello" in read(keeper_en())
    en = primary(transcribe.variants(AUDIO, TRACK), "en")
    assert en["source"] == primary(transcribe.variants(AUDIO, TRACK))["model"]
    transcribe.promote_variant(AUDIO, TRACK, "large-v2.srt")           # a different Japanese keeper
    assert primary(transcribe.variants(AUDIO, TRACK), "en")["stale"] is True


def test_delete_removes_a_kept_run_and_never_the_keeper():
    transcribe.delete_variant(AUDIO, TRACK, "large-v2.srt")
    assert not os.path.exists(kept("large-v2.srt"))
    assert os.path.isfile(keeper())
    try:
        transcribe.delete_variant(AUDIO, TRACK, "01 Track.srt")
        assert False, "the keeper was deleted through the variant door"
    except FileNotFoundError:
        pass


def test_a_hand_dropped_subtitle_is_the_keeper_with_no_model():
    name = "02 Plain.mp3"
    open(os.path.join(AUDIO, name), "wb").close()
    with open(os.path.join(AUDIO, "02 Plain.srt"), "w", encoding="utf-8") as f:
        f.write(srt("やあ"))
    got = transcribe.variants(AUDIO, name)
    assert len(got) == 1 and got[0]["primary"] and got[0]["model"] is None


def test_a_same_model_rerun_does_not_duplicate_a_kept_run():
    name = "03 Dup.mp3"
    open(os.path.join(AUDIO, name), "wb").close()
    p = transcribe._transcript_paths(os.path.join(AUDIO, name), AUDIO)
    transcribe.save_run(AUDIO, name, "jp", "large-v2", p, text=srt("一"))
    transcribe.save_run(AUDIO, name, "jp", "large-v2", p, text=srt("二"))
    assert "二" in read(os.path.join(AUDIO, "03 Dup.srt"))
    rows = transcribe.variants(AUDIO, name)
    assert sum(1 for v in rows if v["model"] == "large-v2") == 1, rows
    assert "large-v2.srt" not in os.listdir(transcribe._vdir(AUDIO, name))   # the keeper already is that run


def test_a_broken_index_still_lists_the_files():
    import json
    with open(os.path.join(transcribe._vdir(AUDIO, TRACK), transcribe.INDEX_NAME), "w", encoding="utf-8") as f:
        f.write("{not json at all")
    rows = transcribe.variants(AUDIO, TRACK)
    assert any(v["primary"] for v in rows) and any(not v["primary"] for v in rows)
    assert all(v["file"] for v in rows)
    json.dumps(rows)                                     # everything stays JSON-serialisable for the API


if __name__ == "__main__":
    for fn in (test_a_run_becomes_the_keeper_and_the_one_it_replaces_is_kept, test_promote_swaps_the_keeper_and_keeps_both,
               test_model_names_with_dots_survive_the_filename, test_english_remembers_its_source_and_goes_stale_when_japanese_changes,
               test_delete_removes_a_kept_run_and_never_the_keeper, test_a_hand_dropped_subtitle_is_the_keeper_with_no_model,
               test_a_same_model_rerun_does_not_duplicate_a_kept_run, test_a_broken_index_still_lists_the_files):
        fn()
    print("ok")
