"""Kept subtitle runs: the keeper, the runs it replaces, promotion, deletion, and the model on each.

No model is loaded here — save_run() takes the finished .srt text, which is exactly what a transcription
writes, so these tests cover the storage rules without touching Whisper.
"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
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


def test_an_archive_cd_is_keyed_by_its_unpacked_folder():
    import zipfile
    from core import collection
    from scanning import archives
    collection.set_options(archive_mode="unzip")
    zip_path = os.path.join(d, "Archive CD.zip")
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("01 Track.mp3", b"x")
    extracted = archives.extract(zip_path)
    # transcription writes through the unpacked folder; the API passes the CD's raw audio_dir (the .zip)
    assert transcribe._dir_key(zip_path) == transcribe._dir_key(extracted)
    audio = os.path.join(extracted, "01 Track.mp3")
    transcribe.save_run(extracted, "01 Track.mp3", "jp", "large-v2",
                        transcribe._transcript_paths(audio, extracted), text=srt("録"))
    rows = transcribe.variants(zip_path, "01 Track.mp3")
    assert rows and rows[0]["primary"] and rows[0]["model"] == "large-v2"


def test_deleting_the_japanese_transcript_keeps_the_english_runs():
    import json
    name = "07 Keep EN.mp3"
    open(os.path.join(AUDIO, name), "wb").close()
    p = transcribe._transcript_paths(os.path.join(AUDIO, name), AUDIO)
    transcribe.save_run(AUDIO, name, "jp", "large-v2", p, text=srt("一"))
    transcribe.save_run(AUDIO, name, "jp", "kotoba-v2", p, text=srt("二"))
    pe = transcribe._transcript_paths(os.path.join(AUDIO, name), AUDIO, transcribe.TRANSLATION_EXT)
    transcribe.save_run(AUDIO, name, "en", "google", pe, text=srt("one"))
    transcribe.save_run(AUDIO, name, "en", "qwen", pe, text=srt("two"))
    vdir = transcribe._vdir(AUDIO, name)
    assert {"large-v2.srt", "google.en.srt", transcribe.INDEX_NAME} <= set(os.listdir(vdir))
    gone = transcribe.delete_transcript(AUDIO, name)
    assert not os.path.exists(os.path.join(AUDIO, "07 Keep EN.srt"))
    assert os.path.exists(os.path.join(AUDIO, "07 Keep EN.en.srt"))      # the translation is kept
    assert set(os.listdir(vdir)) == {"google.en.srt", transcribe.INDEX_NAME}
    assert "google.en.srt" not in gone and transcribe.INDEX_NAME not in gone
    with open(os.path.join(vdir, transcribe.INDEX_NAME), encoding="utf-8") as f:
        index = json.load(f)
    assert "primary_jp" not in index and all(n.endswith(".en.srt") for n in index["runs"])
    assert {v["model"] for v in transcribe.variants(AUDIO, name)} == {"google", "qwen"}


def test_when_both_copies_exist_the_newer_one_is_the_keeper():
    import json
    name = "08 Both.mp3"
    open(os.path.join(AUDIO, name), "wb").close()
    beside = os.path.join(AUDIO, "08 Both.srt")
    store = os.path.join(transcribe.TRANSCRIPTS_DIR, transcribe._dir_key(AUDIO), "08 Both.srt")
    os.makedirs(os.path.dirname(store), exist_ok=True)
    for path, text, when in ((beside, "old", 1_600_000_000), (store, "new", 1_700_000_000)):
        with open(path, "w", encoding="utf-8") as f:
            f.write(srt(text))
        os.utime(path, (when, when))
    vdir = transcribe._vdir(AUDIO, name)
    os.makedirs(vdir, exist_ok=True)
    with open(os.path.join(vdir, transcribe.INDEX_NAME), "w", encoding="utf-8") as f:
        json.dump({"primary_jp": {"model": "old-model", "at": "2026-01-01T00:00:00"}, "runs": {}}, f)
    rows = transcribe.variants(AUDIO, name)
    assert rows[0]["primary"] and "app data" in rows[0]["file"]      # scan() reads the newer store copy
    assert "app data" in next(t for t in transcribe.scan(AUDIO) if t["path"] == name)["transcript"]
    transcribe.save_run(AUDIO, name, "jp", "large-v2",
                        transcribe._transcript_paths(os.path.join(AUDIO, name), AUDIO), text=srt("fresh"))
    kept = os.path.join(vdir, "old-model.srt")
    assert "new" in read(kept) and "old" not in read(kept)          # demoted is the copy everything reads


def test_kept_runs_are_listed_newest_first():
    import json
    name = "09 Sort.mp3"
    open(os.path.join(AUDIO, name), "wb").close()
    vdir = transcribe._vdir(AUDIO, name)
    os.makedirs(vdir, exist_ok=True)
    for model in ("old", "new"):
        with open(os.path.join(vdir, model + ".srt"), "w", encoding="utf-8") as f:
            f.write(srt(model))
    with open(os.path.join(AUDIO, "09 Sort.srt"), "w", encoding="utf-8") as f:
        f.write(srt("keeper"))
    with open(os.path.join(vdir, transcribe.INDEX_NAME), "w", encoding="utf-8") as f:
        json.dump({"primary_jp": {"model": "keeper", "at": "2026-06-01T00:00:00"},
                   "runs": {"old.srt": {"at": "2026-01-01T00:00:00"},
                            "new.srt": {"at": "2026-12-01T00:00:00"}}}, f)
    assert [v["model"] for v in transcribe.variants(AUDIO, name)] == ["keeper", "new", "old"]


def test_variant_paths_cannot_escape_the_cd_and_the_index_is_not_a_run():
    outside = os.path.join(d, "OUTSIDE")
    os.makedirs(outside, exist_ok=True)
    secret = os.path.join(outside, "secret.mp3")
    open(secret, "wb").close()
    for call in (lambda: transcribe.variants(AUDIO, secret),
                 lambda: transcribe.promote_variant(AUDIO, secret, "large-v2.srt"),
                 lambda: transcribe.delete_variant(AUDIO, secret, "large-v2.srt"),
                 lambda: transcribe.variants(AUDIO, os.path.join("..", "OUTSIDE", "secret.mp3"))):
        try:
            call()
            assert False, "a track path escaped the CD's audio folder"
        except ValueError:
            pass
    for call in (lambda: transcribe.promote_variant(AUDIO, TRACK, transcribe.INDEX_NAME),
                 lambda: transcribe.delete_variant(AUDIO, TRACK, transcribe.INDEX_NAME)):
        try:
            call()
            assert False, "index.json was treated as a subtitle run"
        except FileNotFoundError:
            pass
    assert read(keeper()).lstrip().startswith("1\n")        # still a subtitle, never the JSON index


def test_model_ids_with_slashes_are_safe_run_labels():
    name = "10 Slash.mp3"
    open(os.path.join(AUDIO, name), "wb").close()
    p = transcribe._transcript_paths(os.path.join(AUDIO, name), AUDIO)
    transcribe.save_run(AUDIO, name, "jp", "qwen/qwen3-14b", p, text=srt("一"))
    assert primary(transcribe.variants(AUDIO, name))["model"] == "qwen-qwen3-14b"
    transcribe.save_run(AUDIO, name, "jp", "elsewhere", p, text=srt("二"))
    assert os.path.isfile(os.path.join(transcribe._vdir(AUDIO, name), "qwen-qwen3-14b.srt"))


if __name__ == "__main__":
    for fn in (test_a_run_becomes_the_keeper_and_the_one_it_replaces_is_kept, test_promote_swaps_the_keeper_and_keeps_both,
               test_model_names_with_dots_survive_the_filename, test_english_remembers_its_source_and_goes_stale_when_japanese_changes,
               test_delete_removes_a_kept_run_and_never_the_keeper, test_a_hand_dropped_subtitle_is_the_keeper_with_no_model,
               test_a_same_model_rerun_does_not_duplicate_a_kept_run, test_a_broken_index_still_lists_the_files,
               test_an_archive_cd_is_keyed_by_its_unpacked_folder, test_deleting_the_japanese_transcript_keeps_the_english_runs,
               test_when_both_copies_exist_the_newer_one_is_the_keeper, test_kept_runs_are_listed_newest_first,
               test_variant_paths_cannot_escape_the_cd_and_the_index_is_not_a_run,
               test_model_ids_with_slashes_are_safe_run_labels):
        fn()
    print("ok")
