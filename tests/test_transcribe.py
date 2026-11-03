"""Audio folder scanning, subtitle reading and .srt writing (no model needed)."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import db
d = tempfile.mkdtemp()
db.DATA_DIR = d
from audio import transcribe
transcribe.TRANSCRIPTS_DIR = d + "/transcripts"
transcribe.SETTINGS_PATH = d + "/whisper.json"

AUDIO = os.path.join(d, "濡羽の家")


def touch(rel, text=""):
    p = os.path.join(AUDIO, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


touch("01 憑かれた男.mp3")
touch("02 Birthday.wav")
touch("Script/02 Birthday.wav.txt", "台本")
touch("03 Vow.flac")
touch("03 Vow.flac.vtt", "WEBVTT\n\n00:00:01.500 --> 00:00:03.000\n<v A>おはよう\n\n01:02.250 --> 01:04.000\nまたね\n")
touch("SEなし/01 憑かれた男.mp3")
touch("cover.jpg")


def test_scan():
    tracks = {t["path"]: t for t in transcribe.scan(AUDIO)}
    assert set(tracks) == {"01 憑かれた男.mp3", "02 Birthday.wav", "03 Vow.flac", os.path.join("SEなし", "01 憑かれた男.mp3")}
    assert tracks["01 憑かれた男.mp3"]["transcript"] is None
    assert tracks["02 Birthday.wav"]["transcript"] == os.path.join("Script", "02 Birthday.wav.txt")
    assert tracks["03 Vow.flac"]["transcript"] == "03 Vow.flac.vtt"
    touch("01 憑かれた男.srt", "")   # root copy transcribed; the SE-less one is not
    tracks = {t["path"]: t for t in transcribe.scan(AUDIO)}
    assert tracks["01 憑かれた男.mp3"]["transcript"] and not tracks[os.path.join("SEなし", "01 憑かれた男.mp3")]["transcript"]
    os.remove(os.path.join(AUDIO, "01 憑かれた男.srt"))
    # the SE-less copy is the one skipped unless the no-SFX mix is preferred
    assert not tracks["01 憑かれた男.mp3"]["alt_mix"] and tracks[os.path.join("SEなし", "01 憑かれた男.mp3")]["alt_mix"]
    transcribe.save_settings({"prefer_nosfx": True})
    tracks = {t["path"]: t for t in transcribe.scan(AUDIO)}
    assert tracks["01 憑かれた男.mp3"]["alt_mix"] and not tracks[os.path.join("SEなし", "01 憑かれた男.mp3")]["alt_mix"]
    transcribe.save_settings({"prefer_nosfx": False})


def test_subtitles_and_paths():
    segs = transcribe.read_subtitles(os.path.join(AUDIO, "03 Vow.flac.vtt"))
    assert segs == [{"start": 1.5, "end": 3.0, "text": "おはよう"}, {"start": 62.25, "end": 64.0, "text": "またね"}]
    srt = transcribe.to_srt(segs)
    assert "00:01:02,250 --> 00:01:04,000\nまたね" in srt
    p = os.path.join(AUDIO, "out.srt")
    with open(p, "w", encoding="utf-8") as f:
        f.write(srt)
    assert transcribe.read_subtitles(p) == segs
    assert transcribe.resolve(AUDIO, "03 Vow.flac") and not transcribe.resolve(AUDIO, "../whisper.json")


def test_settings():
    s = transcribe.save_settings({"model": "kotoba-v2", "beam_size": 40, "batch_size": -2, "vad_filter": 0, "junk": 1})
    assert (s["model"], s["beam_size"], s["batch_size"], s["vad_filter"]) == ("kotoba-v2", 10, 0, False) and "junk" not in s
    try:
        transcribe.save_settings({"model": "tiny"})
        assert False
    except ValueError:
        pass
    assert transcribe.save_settings({"device": "cpu", "free_gpu": 0})["device"] == "cpu"
    assert transcribe.get_settings()["free_gpu"] is False
    try:
        transcribe.save_settings({"device": "tpu"})
        assert False
    except ValueError:
        pass
    transcribe.save_settings({"device": "auto", "free_gpu": True})


def test_unload_if_idle():
    class Fake:
        unloaded = False
        class model:
            @staticmethod
            def unload_model():
                Fake.unloaded = True
    transcribe._jobs.clear()
    transcribe._jobs["r"] = {"id": "r", "state": "running", "cd_id": 9}
    transcribe._model, transcribe._model_key = Fake, ("large-v2", "cuda")
    transcribe._unload_if_idle()                # another job still needs it
    assert transcribe._model is Fake and not Fake.unloaded
    transcribe._jobs["r"]["state"] = "done"
    transcribe._unload_if_idle()
    assert transcribe._model is None and transcribe._model_key is None and Fake.unloaded
    transcribe._jobs.clear()


def test_model_not_installed():
    # the app never downloads a model; one that isn't on disk refuses to start
    real = transcribe._is_downloaded
    transcribe._is_downloaded = lambda repo: False
    try:
        transcribe.start({"id": 1, "title": "x", "audio_dir": AUDIO}, overrides={"model": "large-v3"})
        assert False
    except ValueError as e:
        assert "install-whisper.bat" in str(e)
    finally:
        transcribe._is_downloaded = real
    assert transcribe._install_menu(["tiny"]) == 2


def test_overview_and_jobs():
    cds = [{"id": 1, "audio_dir": AUDIO}, {"id": 2, "audio_dir": None}, {"id": 3, "audio_dir": AUDIO + "-gone"}]
    ov = transcribe.overview(cds)
    assert set(ov) == {1, 3}
    assert ov[1]["tracks"] == ov[1]["done"] + ov[1]["missing"] and ov[1]["error"] is None
    assert ov[3]["error"] == "Folder not found"
    transcribe._jobs.clear()
    transcribe._jobs.update({"a": {"id": "a", "state": "done"}, "b": {"id": "b", "state": "running"}, "c": {"id": "c", "state": "queued"}})
    assert [j["id"] for j in transcribe.jobs()] == ["b", "c", "a"]    # live first, then recent
    transcribe._jobs.clear()


if __name__ == "__main__":
    test_scan(); test_subtitles_and_paths(); test_settings(); test_unload_if_idle(); test_model_not_installed(); test_overview_and_jobs()
    print("ok")


def test_subtitle_languages():
    f = transcribe._sub_lang
    assert f("01 Track", "01 Track.srt") == "JP" and f("01 Track", "01 Track.wav.srt") == "JP"
    assert f("01 Track", "01 Track.en.srt") == "EN" and f("01 Track", "01 Track.English.srt") == "EN"
    assert f("01 Track", "01 Track.zh-CN.vtt") == "ZH" and f("01 Track", "01 Track.chs.ass") == "ZH"
    assert f("01 Track", "01 Track 2.srt") is None and f("01 Track", "01 Tracks.srt") is None
    touch("04 Lang.mp3")
    touch("04 Lang.srt", "1\n00:00:01,000 --> 00:00:02,000\nはい\n")
    touch("04 Lang.zh.srt", "1\n00:00:01,000 --> 00:00:02,000\n是\n")
    t = next(t for t in transcribe.scan(AUDIO) if t["name"] == "04 Lang.mp3")
    assert t["langs"] == ["JP", "ZH"]
    assert transcribe.overview([{"id": 9, "audio_dir": AUDIO}])[9]["translated"] == 1
