"""Audio folder scanning, subtitle reading and .srt writing (no model needed)."""
import os, sys, tempfile, time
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


def test_install_refuses_unknown_and_double():
    real = transcribe._is_downloaded
    transcribe._is_downloaded = lambda repo: False
    transcribe._INSTALL.update({"key": None, "state": "idle"})
    try:
        try:
            transcribe.install("tiny")
            assert False, "an unknown model key was accepted"
        except ValueError:
            pass
        transcribe._INSTALL.update({"key": "large-v3", "state": "downloading"})
        try:
            transcribe.install("large-v2")
            assert False, "a second install was accepted while one was running"
        except RuntimeError:
            pass
    finally:
        transcribe._is_downloaded = real
        transcribe._INSTALL.update({"key": None, "state": "idle"})


def test_install_reaches_done():
    # no network here: the download and the size look-up are stubbed, so what's tested is the state machine
    real = (transcribe._is_downloaded, transcribe.download, transcribe._remote_size)
    transcribe._is_downloaded = lambda repo: False
    transcribe.download = lambda key: None
    transcribe._remote_size = lambda repo, patterns=None: 0
    transcribe._INSTALL.update({"key": None, "state": "idle", "done": 0, "total": 0, "error": ""})
    try:
        transcribe.install("large-v3")
        for _ in range(300):                       # the worker thread, started by install()
            if transcribe.install_view()["state"] not in transcribe.LIVE_INSTALL:
                break
            time.sleep(0.01)
        view = transcribe.install_view()
        assert view["state"] == "done" and view["key"] == "large-v3" and not view["error"], view
        assert transcribe.status()["install"]["state"] == "done"
    finally:
        transcribe._is_downloaded, transcribe.download, transcribe._remote_size = real
        transcribe._INSTALL.update({"key": None, "state": "idle"})


def test_stopped_early():
    class Info:
        duration = 100.0
    assert transcribe._stopped_early([{"end": 7.0}], Info())          # one line of a 100 s track
    assert not transcribe._stopped_early([{"end": 95.0}], Info())     # a normal ending
    assert not transcribe._stopped_early([], Info())                  # nothing decoded: not "truncated", just empty
    assert not transcribe._stopped_early([{"end": 7.0}], None)


def test_a_cut_short_decode_is_retried_without_the_prompt():
    """A prompt the model swallows ends the decode after the first window; the run must not keep that one line."""
    real = (transcribe._decode, transcribe.load_audio, transcribe.save_run, transcribe._recheck, transcribe.fit_prompt,
            transcribe._get_model)
    calls, saved = [], {}

    class Info:
        duration = 190.0

    def fake_decode(model, audio, settings, hot, on_progress, should_stop):
        calls.append(hot)
        if hot:                       # only the first window comes back
            return [{"start": 0.0, "end": 7.6, "text": "ひとつ"}], Info()
        return [{"start": 0.0, "end": 180.0, "text": "ぜんぶ"}], Info()

    transcribe._decode = fake_decode
    transcribe._get_model = lambda key, *a, **k: ("fake-model", "cpu")
    transcribe.load_audio = lambda p: [0.0] * 16000
    transcribe._recheck = lambda model, audio, settings, segs, sources, stop: segs
    transcribe.fit_prompt = lambda model, text: text or None
    transcribe.save_run = lambda audio_dir, rel, kind, model, candidates, text=None, src=None: saved.setdefault("text", text) or "x.srt"
    try:
        res = transcribe.transcribe_file({"id": 1, "title": "x"}, os.path.join(AUDIO, "01 憑かれた男.mp3"), AUDIO,
                                         dict(transcribe.get_settings(), model="large-v2"), prompt="長いプロンプト")
    finally:
        (transcribe._decode, transcribe.load_audio, transcribe.save_run, transcribe._recheck, transcribe.fit_prompt,
         transcribe._get_model) = real
    assert len(calls) >= 2 and calls[-1] is None, calls      # ended on the no-prompt attempt
    assert "ぜんぶ" in saved["text"] and res["warning"] is None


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


def test_overview_rescans_for_subtitles_added_outside_the_app(tmp_path):
    folder = tmp_path / "cd"
    folder.mkdir()
    (folder / "01.mp3").write_bytes(b"x")
    cds = [{"id": 1, "audio_dir": str(folder)}]
    before = transcribe.overview(cds)[1]
    assert (before["tracks"], before["done"], before["missing"]) == (1, 0, 1)
    (folder / "01.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nおはよう\n", encoding="utf-8")
    after = transcribe.overview(cds)[1]
    assert (after["tracks"], after["done"], after["missing"]) == (1, 1, 0)


if __name__ == "__main__":
    test_scan(); test_subtitles_and_paths(); test_settings(); test_unload_if_idle(); test_model_not_installed()
    test_install_refuses_unknown_and_double(); test_install_reaches_done(); test_overview_and_jobs()
    test_stopped_early(); test_a_cut_short_decode_is_retried_without_the_prompt()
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


def test_shift_jis_and_ass_subtitles():
    p = os.path.join(d, "sjis.srt")
    with open(p, "wb") as f:
        f.write("1\n00:00:01,000 --> 00:00:02,000\nおはよう\n".encode("cp932"))
    assert transcribe.read_subtitles(p)[0]["text"] == "おはよう"
    a = os.path.join(d, "fan.ass")
    with open(a, "w", encoding="utf-8") as f:
        f.write("[Script Info]\nTitle: x\n\n[Events]\n"
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                r"Dialogue: 0,0:00:03.50,0:00:05.00,Default,,0,0,0,,{\i1}二行目{\i0}" "\n"
                r"Dialogue: 0,0:00:01.00,0:00:02.00,Default,ネス,0,0,0,,一行目, です\N改行" "\n")
    assert transcribe.read_subtitles(a) == [
        {"start": 1.0, "end": 2.0, "text": "一行目, です\n改行"},
        {"start": 3.5, "end": 5.0, "text": "二行目"}]


def test_newer_stored_transcript_wins(tmp_path):
    import time
    folder = tmp_path / "cd"
    folder.mkdir()
    (folder / "01.mp3").write_bytes(b"x")
    (folder / "01.srt").write_text("old", encoding="utf-8")
    stored = transcribe._transcript_paths(str(folder / "01.mp3"), str(folder))[1]
    os.makedirs(os.path.dirname(stored), exist_ok=True)
    with open(stored, "w", encoding="utf-8") as f:
        f.write("new")
    later = time.time() + 5
    os.utime(stored, (later, later))
    t = transcribe.scan(str(folder))[0]
    assert transcribe.resolve(str(folder), t["transcript"]) == os.path.abspath(stored)


def test_failed_model_load_forgets_the_old_one(monkeypatch):
    import types, faster_whisper, ctranslate2

    class Boom:
        def __init__(self, *a, **kw):
            raise RuntimeError("out of memory")
    monkeypatch.setattr(faster_whisper, "WhisperModel", Boom)
    monkeypatch.setattr(ctranslate2, "get_cuda_device_count", lambda: 0)
    transcribe._model, transcribe._model_key = types.SimpleNamespace(), ("large-v2", "cpu", 1)
    try:
        transcribe._get_model("large-v3", "cpu")
    except RuntimeError:
        pass
    assert transcribe._model_key is None
    try:
        transcribe._get_model("large-v2", "cpu")     # retried, not handed back as None
    except RuntimeError:
        pass
    assert transcribe._model is None and transcribe._model_key is None


def test_same_track_in_two_formats_is_transcribed_once(tmp_path, monkeypatch):
    folder = tmp_path / "cd"
    for rel in ["Disc1/WAV/01 Track.wav", "Disc1/MP3 320kbps/01 Track.mp3",     # format folders
                "Disc1/02 Talk.wav", "Disc1/02 Talk.mp3",                         # side by side
                "Disc1/03 Free.mp3", "Disc2/MP3/01 Track.mp3"]:                    # no twin / another disc
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(b"x")
    j = os.path.join
    tracks = {t["path"]: t for t in transcribe.scan(str(folder))}
    # the lossless copy is the one transcribed, the other follows it
    assert not tracks[j("Disc1", "WAV", "01 Track.wav")]["alt_mix"]
    assert tracks[j("Disc1", "MP3 320kbps", "01 Track.mp3")]["format_of"] == j("Disc1", "WAV", "01 Track.wav")
    assert tracks[j("Disc1", "02 Talk.mp3")]["alt_mix"] and not tracks[j("Disc1", "02 Talk.wav")]["alt_mix"]
    assert not tracks[j("Disc1", "03 Free.mp3")]["alt_mix"] and not tracks[j("Disc2", "MP3", "01 Track.mp3")]["alt_mix"]
    assert transcribe.overview([{"id": 1, "audio_dir": str(folder)}])[1]["tracks"] == 4
    # a transcript made from the MP3 earlier counts as done for the WAV too
    (folder / "Disc1" / "02 Talk.mp3.srt").write_text("", encoding="utf-8")
    (folder / "Disc1" / "02 Talk.srt").unlink(missing_ok=True)
    tracks = {t["path"]: t for t in transcribe.scan(str(folder))}
    assert tracks[j("Disc1", "02 Talk.wav")]["transcript"]      # .srt next to both copies counts for both
    # picking both copies by hand still queues one
    monkeypatch.setattr(transcribe, "is_installed", lambda k: True)
    monkeypatch.setattr(transcribe.threading, "Thread", lambda **kw: type("T", (), {"start": lambda s: None})())
    job = transcribe.start({"id": 99, "title": "x", "audio_dir": str(folder)},
                           paths=[j("Disc1", "WAV", "01 Track.wav"), j("Disc1", "MP3 320kbps", "01 Track.mp3")])
    assert job["total"] == 1
    # an explicit re-transcribe is saved as "redo": resuming it must not skip the track for its old transcript
    import json
    with open(transcribe.JOBS_PATH, encoding="utf-8") as f:
        assert json.load(f)[job["id"]]["force"] is True
    transcribe._jobs.clear()


def test_force_requeues_a_transcribed_track(tmp_path, monkeypatch):
    folder = tmp_path / "cd"
    (folder / "Disc1").mkdir(parents=True)
    for rel in ["Disc1/01 Track.mp3", "Disc1/02 Talk.mp3"]:
        (folder / rel).write_bytes(b"x")
    (folder / "Disc1" / "01 Track.srt").write_text("", encoding="utf-8")        # already subtitled
    monkeypatch.setattr(transcribe, "is_installed", lambda k: True)
    monkeypatch.setattr(transcribe.threading, "Thread", lambda **kw: type("T", (), {"start": lambda s: None})())
    cd = {"id": 98, "title": "x", "audio_dir": str(folder)}
    # without force: only the track with no subtitles is queued
    job = transcribe.start(cd)
    assert job["total"] == 1 and job["_remaining"] == [os.path.join("Disc1", "02 Talk.mp3")]
    transcribe._jobs.clear()
    # force (the Library's "Re-transcribe all"): every track again, subtitled or not
    job = transcribe.start(cd, force=True)
    assert job["total"] == 2
    assert sorted(job["_remaining"]) == [os.path.join("Disc1", "01 Track.mp3"), os.path.join("Disc1", "02 Talk.mp3")]
    # an interrupted forced run resumes every remaining track, including one that already had a transcript
    import json
    with open(transcribe.JOBS_PATH, encoding="utf-8") as f:
        saved = json.load(f)
    assert saved[job["id"]].get("force") is True
    calls = []
    def fake_start(cd_, paths=None, overrides=None, prompt=None, force=False):
        calls.append((list(paths or []), force))
        return {"id": "resumed", "cd_id": cd_["id"]}
    real_start, real_get_cd = transcribe.start, transcribe.db.get_cd
    try:
        transcribe.start, transcribe.db.get_cd = fake_start, lambda cd_id: cd
        transcribe.resume_interrupted()
    finally:
        transcribe.start, transcribe.db.get_cd = real_start, real_get_cd
    assert any(os.path.join("Disc1", "01 Track.mp3") in paths and force for paths, force in calls), calls
    transcribe._jobs.clear()


def test_format_folder_names():
    f = transcribe._format_free_folder
    assert f(os.path.join("Disc1", "WAV")) == f(os.path.join("Disc1", "[MP3 320k]")) == f("Disc1") == "disc1"
    assert f(os.path.join("CD2", "FLAC 24bit 96kHz")) == "cd2"
    assert f("Bonus Track") == "bonus track" and f("SEなし") == "seなし"
    # the format tacked onto the folder name
    assert f("Sleepless Night Sheep09_mp3") == f("Sleepless Night Sheep09_wav") == "sleepless night sheep09"
    assert f("Disc 1 (FLAC)") == f("[WAV] Disc 1") == "disc 1"
    assert f("Sheep09") != f("Sheep10_mp3")


def test_format_copies_in_suffixed_folders(tmp_path):
    folder = tmp_path / "cd"
    for sub, ext in (("Sheep09_mp3", ".mp3"), ("Sheep09_wav", ".wav")):
        (folder / sub).mkdir(parents=True)
        for n in ("SNS09_tr01_静かさ", "SNS09_tr02_温かさ"):
            (folder / sub / (n + ext)).write_bytes(b"x")
    tracks = transcribe.scan(str(folder))
    wanted = [t["name"] for t in tracks if not t["alt_mix"]]
    assert sorted(wanted) == ["SNS09_tr01_静かさ.wav", "SNS09_tr02_温かさ.wav"]


def test_track_lengths(tmp_path):
    import wave
    folder = tmp_path / "cd"
    folder.mkdir()
    with wave.open(str(folder / "01.wav"), "wb") as w:          # 2.5 s of silence
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\0\0" * 20000)
    (folder / "02.mp3").write_bytes(b"not audio")
    tracks = {t["path"]: t for t in transcribe.add_lengths(str(folder), transcribe.scan(str(folder)))}
    assert tracks["01.wav"]["duration"] == 2.5 and tracks["02.mp3"]["duration"] is None


def test_delete_transcript(tmp_path):
    folder = tmp_path / "cd"
    folder.mkdir()
    for n in ("01.mp3", "01.srt", "01.srt.bak", "01.en.srt", "02.mp3"):
        (folder / n).write_text("1\n00:00:01,000 --> 00:00:02,000\nあ\n", encoding="utf-8")
    stored = transcribe._transcript_paths(str(folder / "01.mp3"), str(folder))[1]
    os.makedirs(os.path.dirname(stored), exist_ok=True)
    open(stored, "w").close()
    open(os.path.splitext(stored)[0] + ".words.json", "w").close()
    gone = transcribe.delete_transcript(str(folder), "01.mp3")
    assert sorted(gone) == ["01.srt", "01.srt", "01.srt.bak", "01.words.json"]
    assert sorted(os.listdir(folder)) == ["01.en.srt", "01.mp3", "02.mp3"]       # the translation stays
    assert not os.path.exists(stored)
    t = {x["path"]: x for x in transcribe.scan(str(folder))}["01.mp3"]
    assert t["transcript"] is None and t["translation"] == "01.en.srt"
    for bad in ("02.mp3", "../x.mp3"):
        try:
            transcribe.delete_transcript(str(folder), bad)
            assert False, bad
        except (ValueError, FileNotFoundError):
            pass


def test_prompt_echo():
    srcs = [transcribe._norm("(非)日常系CD「オオカミ君ち。」VOL.4 ソナタ CV.KENN★特典付")]
    assert transcribe._is_echo("VOL.4 ソナタ CV.KENN★特典付き", srcs)
    assert transcribe._is_echo("VOL.4 ソナタ CV.KENN★", srcs)
    assert not transcribe._is_echo("最高に良い思いをさせてあげるからさ。", srcs)
    assert not transcribe._is_echo("ソナタ、待って", srcs)


def test_suspect_lines():
    srcs = [transcribe._norm("ドラマCD『オオカミ君ち。』。登場人物：ソナタ。")]
    words = lambda p: [{"w": "あ", "s": 0, "e": 1, "p": p}]
    assert transcribe._suspect({"text": "ご視聴ありがとうございました", "words": words(0.9)}, srcs) == "junk"
    assert transcribe._suspect({"text": "字幕作成：誰か", "words": words(0.9)}, srcs) == "junk"
    assert transcribe._suspect({"text": "♪～", "words": words(0.9)}, srcs) == "junk"
    assert transcribe._suspect({"text": "どうして？", "words": words(0.05)}, srcs) == "doubt"
    assert transcribe._suspect({"text": "ああもう", "words": words(0.36)}, srcs) is None
    assert transcribe._suspect({"text": "ありがとう、ソナタ", "words": words(0.9)}, srcs) is None
    assert transcribe._suspect({"text": "どうして？", "words": words(0.05)}, srcs, guards=False) is None


def test_a_youtube_end_card_is_junk_not_dialogue():
    """Whisper was trained on YouTube: on a quiet gap it writes the video's end card as a subtitle."""
    words = lambda p: [{"w": "あ", "s": 0, "e": 1, "p": p}]
    for text in ("【はじめしゃちょーエンディング】", "【チャンネル登録よろしくお願いします】",
                 "【ご視聴ありがとうございました】"):
        assert transcribe.is_junk_line(text)
        assert transcribe._suspect({"text": text, "words": words(0.9)}, []) == "junk"
    # a drama's own caption and a character saying the word are not video credits
    for text in ("【オープニング】", "【電話の切り替え音】", "エンディングはまだある"):
        assert not transcribe.is_junk_line(text)
    assert transcribe._suspect({"text": "【はじめしゃちょーエンディング】", "words": words(0.9)}, [],
                               guards=False) is None


def test_a_quiet_line_is_marked_not_thrown_away():
    """The class the old silence guard deleted: whispered, alone between two pauses."""
    words = lambda p: [{"w": "あ", "s": 0, "e": 1, "p": p}]
    segs = [{"start": 0.0, "end": 5.0, "text": "前の台詞", "words": words(0.9)},
            {"start": 13.0, "end": 20.0, "text": "何キョロキョロしてんだ", "words": words(0.1)},   # 8 s before, 3 s after
            {"start": 23.0, "end": 26.0, "text": "そっちを見たって", "words": words(0.9)},
            {"start": 27.0, "end": 30.0, "text": "つぎの台詞", "words": words(0.1)},             # no pause around it
            {"start": 31.0, "end": 34.0, "text": "また台詞", "words": words(0.9)}]
    flags = {f["text"]: f for f in transcribe._flags(segs)}
    assert flags["何キョロキョロしてんだ"]["why"] == "quiet" and flags["何キョロキョロしてんだ"]["p"] == 0.1
    assert flags["つぎの台詞"]["why"] == "doubt"
    assert "前の台詞" not in flags and "そっちを見たって" not in flags


def test_the_decoder_is_never_told_to_skip_a_line():
    """hallucination_silence_threshold drops a segment before the app can see it."""
    class Seg:
        start, end, text, words = 5.0, 7.0, "こんばんは", None

    class Model:
        def transcribe(self, audio, **kw):
            self.kw = kw
            return iter([Seg()]), type("Info", (), {"duration": 10.0})()

    m = Model()
    settings = dict(transcribe.DEFAULTS, batch_size=0, vad_filter=False, word_timestamps=False)
    segs, _ = transcribe._decode(m, b"\0" * 16000, settings, None, lambda f: None, lambda: False)
    assert "hallucination_silence_threshold" not in m.kw
    assert [s["text"] for s in segs] == ["こんばんは"]


def test_a_line_the_second_pass_cannot_hear_is_kept_not_deleted():
    class Model:
        def transcribe(self, audio, **kw):
            return iter([]), None            # hears nothing at all

    words = lambda p: [{"w": "あ", "s": 0, "e": 1, "p": p}]
    speech = {"start": 20.0, "end": 27.0, "text": "何キョロキョロしてんだ", "words": words(0.05)}
    credit = {"start": 40.0, "end": 42.0, "text": "ご視聴ありがとうございました", "words": words(0.9)}
    settings = dict(transcribe.DEFAULTS, batch_size=0, vad_filter=False, word_timestamps=True, guards=True)
    kept = transcribe._recheck(Model(), b"\0" * 16000 * 60, settings, [speech, credit], [], lambda: False)
    assert [s["text"] for s in kept] == ["何キョロキョロしてんだ"], kept
