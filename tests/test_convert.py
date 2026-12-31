"""Maintenance > Convert audio: WAV -> FLAC and lossless -> Opus/MP3, with the checks that prove
the new files are good copies. Uses tiny files FFmpeg generates; skipped when FFmpeg isn't installed."""
import hashlib
import json
import os
import subprocess
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from audio import convert

try:
    FFMPEG, FFPROBE = convert._ffmpeg()
except convert.ConvertError:
    FFMPEG = FFPROBE = None
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="FFmpeg isn't installed")

JP = {"title": "第1話 はじめまして", "artist": "緑川光", "album": "テストCD", "track": "1"}


def make(path, src="sine=frequency=440:duration=3", ar=44100, codec=None, tags=JP, art=False, extra=()):
    """A test file: a tone (or any lavfi source), optional tags and cover."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cmd = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", src]
    if art:
        cover = os.path.join(os.path.dirname(path), "_art.jpg")
        subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=64x64", "-frames:v", "1", cover],
                       check=True)
        cmd += ["-i", cover, "-map", "0", "-map", "1", "-c:v", "mjpeg", "-disposition:v", "attached_pic"]
    cmd += ["-ac", "2", "-ar", str(ar)] + (["-c:a", codec] if codec else []) + list(extra)
    for k, v in (tags or {}).items():
        cmd += ["-metadata", f"{k}={v}"]
    subprocess.run(cmd + [str(path)], check=True)
    return str(path)


@pytest.fixture(autouse=True)
def _logs_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(convert, "LOG_DIR", str(tmp_path / "_logs"))


def speechy(seconds=4):
    """A tone that switches on and off, so the loudness check has something to follow."""
    return f"sine=frequency=330:duration={seconds},volume='if(lt(mod(t,1),0.5),1,0.05)':eval=frame"


def run_job(**kw):
    job = convert.start(**kw)
    for _ in range(600):
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("conversion didn't finish")


def tree_hash(folder):
    h = hashlib.sha1()
    for d, _, files in sorted(os.walk(folder)):
        for f in sorted(files):
            p = os.path.join(d, f)
            h.update(p.encode() + open(p, "rb").read())
    return h.hexdigest()


# ---------------------------------------------------------------- planning (no FFmpeg needed)

def test_originals_go_beside_the_folder_not_inside(tmp_path):
    root = tmp_path / "Drama CDs"
    assert convert.originals_dir(str(root)) == str(tmp_path / "Drama CDs (converted originals)")


def test_plan_lists_wavs_and_skips_ones_already_converted(tmp_path):
    (tmp_path / "CD1").mkdir()
    for n in ("01.wav", "02.wav", "notes.txt", "03.mp3"):
        (tmp_path / "CD1" / n).write_bytes(b"x" * 1000)
    (tmp_path / "CD1" / "02.flac").write_bytes(b"x")
    pl = convert.plan(str(tmp_path), "flac")
    assert [i["rel"] for i in pl["items"]] == [os.path.join("CD1", "01.wav"), os.path.join("CD1", "02.wav")]
    assert pl["files"] == 1 and pl["skipped"] == 1 and pl["by_ext"] == {".wav": {"files": 1, "bytes": 1000}}


def test_plan_export_mirrors_layout_and_ignores_the_output_folder(tmp_path):
    (tmp_path / "lib" / "A").mkdir(parents=True)
    (tmp_path / "lib" / "A" / "01.flac").write_bytes(b"x")
    (tmp_path / "lib" / "out").mkdir()
    (tmp_path / "lib" / "out" / "old.wav").write_bytes(b"x")
    pl = convert.plan(str(tmp_path / "lib"), "lossy", "opus96", "export", str(tmp_path / "lib" / "out"))
    assert [i["dst"] for i in pl["items"]] == [str(tmp_path / "lib" / "out" / "A" / "01.opus")]


def test_plan_refuses_bad_options(tmp_path):
    for args in ((str(tmp_path / "nope"), "flac"), (str(tmp_path), "zip"),
                 (str(tmp_path), "lossy", "flac"), (str(tmp_path), "lossy", "opus96", "export", None),
                 (str(tmp_path), "lossy", "opus96", "export", str(tmp_path))):
        with pytest.raises(convert.ConvertError):
            convert.plan(*args)


def test_correlation_tells_matching_loudness_from_different_content():
    a = [abs((i % 50) - 25) for i in range(500)]
    assert convert.correlation(a, a[2:]) > 0.99            # same audio, slightly shifted
    assert convert.correlation(a, [((i * 7919) % 31) for i in range(500)]) < 0.5


def test_cue_sheet_is_pointed_at_the_new_file_in_its_own_encoding(tmp_path):
    cue = tmp_path / "CD.cue"
    cue.write_bytes('TITLE "テスト"\nFILE "CD.wav" WAVE\n  TRACK 01 AUDIO\n'.encode("cp932"))
    root = str(tmp_path)
    assert convert.rewrite_cues(root, {"cd.wav": "CD.flac"}, root, "keep") == [str(cue)]
    assert cue.read_bytes().decode("cp932") == 'TITLE "テスト"\nFILE "CD.flac" WAVE\n  TRACK 01 AUDIO\n'
    assert (tmp_path / "CD.cue.bak").read_bytes().decode("cp932").count("CD.wav") == 1


# ---------------------------------------------------------------- WAV -> FLAC

@needs_ffmpeg
def test_wav_to_flac_is_bit_exact_keeps_tags_and_moves_the_original(tmp_path):
    root = tmp_path / "lib"
    make(root / "CD1" / "01 はじめまして.wav", speechy())
    make(root / "CD1" / "02 24bit.wav", codec="pcm_s24le", ar=96000)
    (root / "CD1" / "CD1.cue").write_bytes('FILE "01 はじめまして.wav" WAVE\r\n'.encode("utf-8"))
    job = run_job(root=str(root), mode="flac")
    assert job["state"] == "done" and job["converted"] == 2 and job["failed"] == 0, job["problems"]
    flac = root / "CD1" / "01 はじめまして.flac"
    assert flac.read_bytes()[:4] == b"fLaC" and not (root / "CD1" / "01 はじめまして.wav").exists()
    moved = tmp_path / "lib (converted originals)" / "CD1" / "01 はじめまして.wav"
    assert moved.exists() and convert.pcm_md5(str(moved), FFMPEG) == convert.pcm_md5(str(flac), FFMPEG)
    info = convert.probe(str(flac), FFPROBE)
    assert {k: info["tags"].get(k) for k in JP} == JP
    assert convert.probe(str(root / "CD1" / "02 24bit.flac"), FFPROBE)["sample_rate"] == 96000
    assert (root / "CD1" / "CD1.cue").read_bytes() == 'FILE "01 はじめまして.flac" WAVE\r\n'.encode("utf-8")   # no BOM added, line ends kept
    assert job["cues"] == 1 and not list(root.rglob("*.part"))
    log = [json.loads(line) for line in open(job["log"], encoding="utf-8")]
    assert {r["status"] for r in log} == {"converted"} and all(r["checks"]["bit_exact"] for r in log)


@needs_ffmpeg
def test_flac_keep_originals_and_rerun_does_nothing(tmp_path):
    make(tmp_path / "01.wav")
    assert run_job(root=str(tmp_path), mode="flac", originals="keep")["converted"] == 1
    assert (tmp_path / "01.wav").exists() and (tmp_path / "01.flac").exists()
    again = run_job(root=str(tmp_path), mode="flac", originals="keep")
    assert again["converted"] == 0 and again["skipped"] == 1


def test_zip_originals_packs_checks_then_removes_the_folder(tmp_path):
    root = tmp_path / "CD"
    kept = tmp_path / "CD (converted originals)"
    (kept / "Disc 2").mkdir(parents=True)
    (kept / "01.wav").write_bytes(b"a" * 5000)
    (kept / "Disc 2" / "01.wav").write_bytes(b"b" * 3000)
    z = convert.zip_originals(str(root))
    assert z == str(tmp_path / "CD (converted originals).zip") and not kept.exists()
    import zipfile
    with zipfile.ZipFile(z) as f:
        assert {i.filename: i.file_size for i in f.infolist()} == {"01.wav": 5000, "Disc 2/01.wav": 3000}
        assert f.read("Disc 2/01.wav") == b"b" * 3000
    assert not list(tmp_path.glob("*.part"))
    assert convert.zip_originals(str(root)) is None            # nothing left to pack


def test_zip_originals_never_overwrites_an_older_zip(tmp_path):
    (tmp_path / "CD (converted originals)").mkdir()
    (tmp_path / "CD (converted originals)" / "02.wav").write_bytes(b"x")
    (tmp_path / "CD (converted originals).zip").write_bytes(b"older")
    assert convert.zip_originals(str(tmp_path / "CD")) == str(tmp_path / "CD (converted originals) (2).zip")
    assert (tmp_path / "CD (converted originals).zip").read_bytes() == b"older"


def test_delete_originals_is_refused_for_lossy_and_unknown_choices(tmp_path):
    (tmp_path / "01.wav").write_bytes(b"x")
    with pytest.raises(convert.ConvertError, match="lossless"):
        convert._check_originals("delete", "opus96", "replace")
    with pytest.raises(convert.ConvertError):
        convert._check_originals("shred", "flac")
    convert._check_originals("delete", "opus96", "export")      # export never touches originals
    for o in convert.ORIGINALS:
        convert._check_originals(o, "flac")
    if FFMPEG:
        with pytest.raises(convert.ConvertError, match="lossless"):
            convert.start(str(tmp_path), "lossy", "opus96", "replace", originals="delete")
        assert (tmp_path / "01.wav").exists()


@needs_ffmpeg
def test_flac_zip_originals(tmp_path):
    root = tmp_path / "lib"
    make(root / "CD1" / "01.wav", speechy())
    make(root / "02.wav")
    (root / "CD1" / "CD1.cue").write_bytes(b'FILE "01.wav" WAVE\r\n')
    job = run_job(root=str(root), mode="flac", originals="zip")
    assert job["state"] == "done" and job["converted"] == 2 and not job["failed"], job["problems"]
    assert job["zips"] == [str(tmp_path / "lib (converted originals).zip")]
    assert not (tmp_path / "lib (converted originals)").exists() and not list(root.rglob("*.wav"))
    import zipfile
    with zipfile.ZipFile(job["zips"][0]) as z:
        assert sorted(z.namelist()) == ["02.wav", "CD1/01.wav", "CD1/CD1.cue"]   # the old CUE sheet too
        out = tmp_path / "unzipped"
        z.extract("CD1/01.wav", out)
    assert convert.pcm_md5(str(out / "CD1" / "01.wav"), FFMPEG) == convert.pcm_md5(str(root / "CD1" / "01.flac"), FFMPEG)


@needs_ffmpeg
def test_flac_delete_originals_only_after_the_bit_exact_check(tmp_path, monkeypatch):
    make(tmp_path / "01.wav", speechy())
    make(tmp_path / "02.wav")
    real = convert.pcm_md5
    # 02's FLAC "doesn't match": its WAV must survive
    monkeypatch.setattr(convert, "pcm_md5", lambda p, ff: "bad" if p.endswith("02.flac.part") else real(p, ff))
    job = run_job(root=str(tmp_path), mode="flac", originals="delete")
    assert job["converted"] == 1 and job["failed"] == 1
    assert (tmp_path / "01.flac").exists() and not (tmp_path / "01.wav").exists()
    assert (tmp_path / "02.wav").exists() and not (tmp_path / "02.flac").exists()
    assert not (tmp_path.parent / (tmp_path.name + " (converted originals)")).exists()
    log = {os.path.basename(r["src"]): r for r in map(json.loads, open(job["log"], encoding="utf-8"))}
    assert log["01.wav"]["original"] == "deleted" and log["01.wav"]["checks"]["bit_exact"]


@needs_ffmpeg
def test_float_wav_is_skipped_not_converted(tmp_path):
    make(tmp_path / "float.wav", codec="pcm_f32le")
    job = run_job(root=str(tmp_path), mode="flac")
    assert job["skipped"] == 1 and job["converted"] == 0 and (tmp_path / "float.wav").exists()
    assert "float" in job["problems"][0]["reason"] and not (tmp_path / "float.flac").exists()
    assert job["problems"][0]["fix"] == "float24"


def wait(job):
    for _ in range(600):
        if job["state"] != "running":
            return job
        time.sleep(0.1)
    raise AssertionError("conversion didn't finish")


@needs_ffmpeg
def test_convert_anyway_puts_float_wav_into_24_bit_flac(tmp_path):
    make(tmp_path / "float.wav", speechy(), codec="pcm_f32le")
    make(tmp_path / "mulaw.wav", codec="pcm_mulaw")
    first = run_job(root=str(tmp_path), mode="flac", originals="delete")
    assert first["skipped"] == 2 and {p["fix"] for p in first["problems"]} == {"float24", "decode"}
    job = wait(convert.start_fix(first["id"]))
    assert job["converted"] == 2 and job["failed"] == 0
    log = {os.path.basename(r["src"]): r for r in map(json.loads, open(job["log"], encoding="utf-8"))}
    assert log["float.wav"]["checks"]["exact_24bit"] and not log["float.wav"]["checks"].get("bit_exact")
    assert log["mulaw.wav"]["checks"]["bit_exact"] and log["mulaw.wav"]["original"] == "deleted"
    # float isn't bit for bit, so "delete" moves that WAV aside instead
    assert (tmp_path.parent / (tmp_path.name + " (converted originals)") / "float.wav").exists()
    assert convert.probe(str(tmp_path / "float.flac"), FFPROBE)["bits"] == 24
    with pytest.raises(convert.ConvertError):
        convert.start_fix(first["id"])          # nothing left to do


@needs_ffmpeg
def test_float_wav_over_full_scale_is_clipped_or_turned_down(tmp_path):
    # a 5 s tone at half scale with one stray sample at +1.5, and one that's loud the whole way
    make(tmp_path / "stray.wav", "aevalsrc=if(eq(n\\,1000)\\,1.5\\,0.5*sin(2*PI*440*t)):d=5", codec="pcm_f32le")
    make(tmp_path / "loud.wav", "aevalsrc=1.4*sin(2*PI*440*t)|1.4*sin(2*PI*440*t):d=2", codec="pcm_f32le")
    first = run_job(root=str(tmp_path), mode="flac", originals="keep")
    job = wait(convert.start_fix(first["id"]))
    assert job["converted"] == 2
    log = {os.path.basename(r["src"]): r for r in map(json.loads, open(job["log"], encoding="utf-8"))}
    assert any("clipped" in w for w in log["stray.wav"]["warnings"])
    assert any("turned down" in w for w in log["loud.wav"]["warnings"])
    over, _, peak = convert.float_peaks(str(tmp_path / "loud.flac"), FFMPEG)
    assert over == 0 and peak > -0.1         # turned down just enough


def add_shift_jis_info(path, tags):
    """Append a RIFF LIST/INFO chunk in Shift-JIS, like Japanese Windows rippers write."""
    ids = {"title": b"INAM", "artist": b"IART", "album": b"IPRD", "genre": b"IGNR"}
    body = b"INFO"
    for k, v in tags.items():
        raw = v.encode("cp932") + b"\0"
        body += ids[k] + len(raw).to_bytes(4, "little") + raw + (b"\0" if len(raw) & 1 else b"")
    data = bytearray(open(path, "rb").read())
    data += b"LIST" + len(body).to_bytes(4, "little") + body
    data[4:8] = (len(data) - 8).to_bytes(4, "little")
    open(path, "wb").write(bytes(data))


@needs_ffmpeg
@pytest.mark.parametrize("mode,preset,ext", [("flac", "flac", ".flac"), ("lossy", "mp3320", ".mp3"),
                                             ("lossy", "opus96", ".opus")])
def test_shift_jis_info_tags_dont_come_out_as_mojibake(tmp_path, mode, preset, ext):
    from mutagen.wave import WAVE
    from mutagen.id3 import TIT2, TPE1, TALB
    root = tmp_path / "lib"
    src = make(root / "01.wav", speechy(), tags=None)
    w = WAVE(src)
    w.add_tags()
    w.tags.add(TIT2(encoding=1, text=JP["title"]))
    w.tags.add(TPE1(encoding=1, text="木村良平"))
    w.tags.add(TALB(encoding=1, text="アンデッドミュージカルCD「Corpse Heart」"))
    w.save()
    add_shift_jis_info(src, {"title": JP["title"], "artist": "木村良平",
                             "album": "アンデッドミュージカルCD「Corpse Heart」", "genre": "ドラマ"})
    kw = {"preset": preset, "target": "export", "out_dir": str(tmp_path / "out")} if mode == "lossy" else {}
    job = run_job(root=str(root), mode=mode, originals="keep", **kw)
    assert job["converted"] == 1, job["problems"]
    rec = json.loads(open(job["log"], encoding="utf-8").readline())
    assert not [w for w in rec["warnings"] if w.startswith("tag")], rec["warnings"]
    out = rec["dst"]
    assert out.endswith(ext)
    tags = convert.probe(out, FFPROBE)["tags"]
    assert tags["artist"] == "木村良平" and tags["album"] == "アンデッドミュージカルCD「Corpse Heart」"
    assert tags["title"] == JP["title"]
    assert not any("�" in str(v) for v in tags.values()), tags


@needs_ffmpeg
def test_broken_wav_fails_and_is_left_alone(tmp_path):
    good = make(tmp_path / "x.wav")
    open(tmp_path / "broken.wav", "wb").write(open(good, "rb").read()[:60])   # header and almost nothing else
    os.remove(good)
    job = run_job(root=str(tmp_path), mode="flac")
    assert job["converted"] == 0 and job["failed"] + job["skipped"] == 1
    assert (tmp_path / "broken.wav").exists() and not list(tmp_path.glob("*.flac*"))


# ---------------------------------------------------------------- lossless -> lossy

@needs_ffmpeg
@pytest.mark.parametrize("preset,ext", [("opus96", ".opus"), ("mp3v2", ".mp3")])
def test_export_copies_leave_the_library_untouched(tmp_path, preset, ext):
    lib, out = tmp_path / "lib", tmp_path / "phone"
    make(lib / "CD" / "01.flac", speechy(), art=True)
    os.remove(lib / "CD" / "_art.jpg")
    make(lib / "CD" / "02.wav", speechy(3))
    (lib / "CD" / "cover.jpg").write_bytes(b"\xff\xd8 jpeg")
    before = tree_hash(lib)
    job = run_job(root=str(lib), mode="lossy", preset=preset, target="export", out_dir=str(out))
    assert job["state"] == "done" and job["converted"] == 2, job["problems"]
    assert tree_hash(lib) == before
    assert (out / "CD" / "cover.jpg").exists() and job["images"] == 1
    copy = out / "CD" / ("01" + ext)
    info = convert.probe(str(copy), FFPROBE)
    assert {k: info["tags"].get(k) for k in JP} == JP and info["has_art"] or ext == ".opus"
    if ext == ".opus":
        from mutagen.oggopus import OggOpus
        assert OggOpus(str(copy)).get("metadata_block_picture")
    else:
        from mutagen.id3 import ID3
        tags = ID3(str(copy))
        assert tags.version[:2] == (2, 3) and str(tags["TIT2"]) == JP["title"] and tags.getall("APIC")
    log = [json.loads(line) for line in open(job["log"], encoding="utf-8")]
    assert all(r["checks"]["match"] > 0.9 and abs(r["checks"]["duration"] - (4 if "01" in r["src"] else 3)) < 0.1
               for r in log)
    again = run_job(root=str(lib), mode="lossy", preset=preset, target="export", out_dir=str(out))
    assert again["converted"] == 0 and again["skipped"] == 2


@needs_ffmpeg
def test_hi_res_flac_goes_to_48k_opus_with_the_right_length(tmp_path):
    make(tmp_path / "lib" / "hr.flac", speechy(3), ar=96000, extra=["-sample_fmt", "s32"])
    job = run_job(root=str(tmp_path / "lib"), mode="lossy", preset="opus128", target="export", out_dir=str(tmp_path / "o"))
    assert job["converted"] == 1, job["problems"]
    info = convert.probe(str(tmp_path / "o" / "hr.opus"), FFPROBE)
    assert info["sample_rate"] == 48000 and abs(info["duration"] - 3) < 0.1


@needs_ffmpeg
def test_lossy_replace_moves_the_flac_away(tmp_path):
    make(tmp_path / "lib" / "01.flac", speechy())
    job = run_job(root=str(tmp_path / "lib"), mode="lossy", preset="opus96", target="replace")
    assert job["converted"] == 1
    assert (tmp_path / "lib" / "01.opus").exists() and not (tmp_path / "lib" / "01.flac").exists()
    assert (tmp_path / "lib (converted originals)" / "01.flac").exists()


# ---------------------------------------------------------------- the checks catch bad copies

@needs_ffmpeg
def test_verify_catches_cut_silent_and_wrong_copies(tmp_path):
    src = make(tmp_path / "src.wav", speechy(4))
    info = convert.probe(src, FFPROBE)
    cases = {"length changed": make(tmp_path / "cut.opus", speechy(2), codec="libopus", ar=48000),
             "silent": make(tmp_path / "quiet.opus", "anullsrc=d=4", codec="libopus", ar=48000),
             "doesn't follow": make(tmp_path / "other.opus",
                                    "sine=frequency=330:duration=4,volume='if(lt(mod(t+0.5,1),0.5),1,0.05)':eval=frame",
                                    codec="libopus", ar=48000)}
    for why, bad in cases.items():
        with pytest.raises(convert.ConvertError, match=why):
            convert.verify(src, bad, "opus96", info, FFMPEG, FFPROBE)
    good = make(tmp_path / "good.opus", speechy(4), codec="libopus", ar=48000)
    checks, _ = convert.verify(src, good, "opus96", info, FFMPEG, FFPROBE)
    assert checks["match"] > 0.9
    other = make(tmp_path / "other.flac", "sine=frequency=441:duration=4")
    with pytest.raises(convert.ConvertError, match="doesn't match"):
        convert.verify(src, other, "flac", info, FFMPEG, FFPROBE)
