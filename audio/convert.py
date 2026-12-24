"""Convert audio to save space: WAV -> FLAC (lossless), or WAV/FLAC/AIFF -> Opus or MP3 (lossy).

Every file is written to a .part file first, checked, and only then given its real name:
  - lossless (FLAC): the decoded audio must match the WAV sample for sample (MD5 of the PCM)
  - lossy (Opus/MP3): it must decode without errors, be as long as the source, have the same
    channels, not be silent when the source isn't, and follow the source's loudness over time
    (catches a wrong, garbled or cut-off track)
  - tags (title, artist, album, track) and embedded cover art are copied and checked

Originals: kept where they are, moved to a "<folder> (converted originals)" folder beside the one
being converted (same layout, so they can be put back by hand), moved there and then packed into
"<folder> (converted originals).zip", or - only when asked, and only for lossless conversions,
where the new file is proven identical - deleted once the new file has passed its check. Every
run writes a log (one JSON line per file) to data/convert_logs.

Transcripts are matched by file name without the extension, so 01.wav -> 01.flac keeps them.
"""
import array
import base64
import json
import math
import os
import shutil
import subprocess
import threading
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor

from audio import optional_tools as tools
from core import db

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG_DIR = os.path.join(db.DATA_DIR, "convert_logs")      # the running library's own, not always data/
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MODES = {
    "flac": {"label": "WAV → FLAC (lossless)", "sources": {".wav"}},
    "lossy": {"label": "WAV / FLAC / AIFF → Opus or MP3 (lossy)", "sources": {".wav", ".flac", ".aiff", ".aif"}},
}
PRESETS = {
    "flac": {"label": "FLAC", "ext": ".flac", "fmt": "flac", "lossless": True,
             "args": ["-c:a", "flac", "-compression_level", "8"]},
    "opus96": {"label": "Opus 96 kbps · speech, drama CDs", "ext": ".opus", "fmt": "opus", "kbps": 96,
               "args": ["-c:a", "libopus", "-b:a", "96k", "-vbr", "on"]},
    "opus128": {"label": "Opus 128 kbps · speech and songs", "ext": ".opus", "fmt": "opus", "kbps": 128,
                "args": ["-c:a", "libopus", "-b:a", "128k", "-vbr", "on"]},
    "opus160": {"label": "Opus 160 kbps · music, OST", "ext": ".opus", "fmt": "opus", "kbps": 160,
                "args": ["-c:a", "libopus", "-b:a", "160k", "-vbr", "on"]},
    "mp3v2": {"label": "MP3 V2 (~190 kbps) · plays anywhere", "ext": ".mp3", "fmt": "mp3", "kbps": 190,
              "args": ["-c:a", "libmp3lame", "-q:a", "2"]},
    "mp3v0": {"label": "MP3 V0 (~245 kbps) · plays anywhere", "ext": ".mp3", "fmt": "mp3", "kbps": 245,
              "args": ["-c:a", "libmp3lame", "-q:a", "0"]},
    "mp3320": {"label": "MP3 320 kbps CBR · old players", "ext": ".mp3", "fmt": "mp3", "kbps": 320,
               "args": ["-c:a", "libmp3lame", "-b:a", "320k"]},
}
LOSSY_PRESETS = [k for k, p in PRESETS.items() if not p.get("lossless")]
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
TAG_KEYS = ("title", "artist", "album", "track")
FLAC_PCM = {"pcm_u8", "pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be", "pcm_s32le", "pcm_s32be"}
FLOAT_PCM = {"pcm_f16le", "pcm_f24le", "pcm_f32le", "pcm_f32be", "pcm_f64le", "pcm_f64be"}
# float WAV -> 24-bit FLAC: when no more than this share of samples is over full scale they're clipped
# (a few stray peaks can't be heard); with more, the whole file is turned down just enough instead
CLIP_SHARE = 1e-5

# checks, tuned on speech and music: envelope blocks are 20 ms of a 1 kHz mono decode
ENV_RATE, ENV_BLOCK = 1000, 20
DURATION_TOLERANCE = 0.2        # seconds
MIN_CORRELATION = 0.9
SILENT_RMS = 30                 # 16-bit RMS of a block; about -60 dBFS

ORIGINALS = ("move", "keep", "zip", "delete")

_jobs = {}


class ConvertError(Exception):
    def __init__(self, msg, fix=None):
        super().__init__(msg)
        self.fix = fix          # how the file could still go into FLAC, when asked (see fix_for)


def fix_for(codec):
    """A WAV that FLAC can't hold as it is, but can when the user asks: "float24" (float samples,
    saved as 24-bit, which holds all the detail a float recording has), "decode" (u-law, A-law,
    ADPCM...: the decoded audio goes in sample for sample, though the FLAC may be bigger), or None."""
    if codec in FLOAT_PCM:
        return "float24"
    if codec and codec.startswith(("pcm_", "adpcm_")) and codec not in FLAC_PCM:
        return "decode"
    return None


# ---------------------------------------------------------------- planning

def originals_dir(root):
    """Where moved originals go: beside the folder being converted, never inside it (the Player and
    Scan folder would otherwise list them as tracks)."""
    root = os.path.abspath(root)
    parent, name = os.path.split(root.rstrip("\\/"))
    if not name:                    # a drive root: there's nothing beside it
        return os.path.join(root, "_converted originals")
    return os.path.join(parent, name + " (converted originals)")


def _check_options(root, mode, preset, target, out_dir):
    if mode not in MODES:
        raise ConvertError("Choose a conversion.")
    if mode == "flac":
        preset, target = "flac", "replace"
    if preset not in PRESETS or (mode == "lossy" and preset not in LOSSY_PRESETS):
        raise ConvertError("Choose an output format.")
    if not root or not os.path.isdir(root):
        raise ConvertError(f"Folder not found: {root or '(none chosen)'}")
    root = os.path.abspath(root)
    if target not in ("replace", "export"):
        raise ConvertError("Choose whether to replace the files or export copies.")
    if target == "export":
        if not out_dir:
            raise ConvertError("Choose a folder for the copies.")
        out_dir = os.path.abspath(out_dir)
        if os.path.normcase(out_dir) == os.path.normcase(root):
            raise ConvertError("The copies need a different folder from the originals.")
    return root, mode, preset, target, out_dir if target == "export" else None


def _check_originals(originals, preset, target="replace"):
    if originals not in ORIGINALS:
        raise ConvertError("Choose what happens to the originals.")
    if originals == "delete" and target == "replace" and not PRESETS[preset].get("lossless"):
        raise ConvertError("Originals are only deleted after a lossless conversion (WAV → FLAC), where the new "
                           "file is checked bit for bit. Move or zip them instead.")


def _inside(path, folder):
    if not folder:
        return False
    p, f = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder))
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)


def _length(path):
    try:
        import mutagen
        f = mutagen.File(path)
        return float(f.info.length) if f and f.info else None
    except Exception:
        return None


def plan(root, mode, preset="flac", target="replace", out_dir=None):
    """What a run would do: [{src, dst, size, est, skip}] plus totals. Reads headers only."""
    root, mode, preset, target, out_dir = _check_options(root, mode, preset, target, out_dir)
    p = PRESETS[preset]
    sources, quarantine = MODES[mode]["sources"], originals_dir(root)
    items = []
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not _inside(os.path.join(dirpath, d), quarantine)
                         and not _inside(os.path.join(dirpath, d), out_dir))
        for fn in sorted(files):
            ext = os.path.splitext(fn)[1].lower()
            if ext not in sources or fn.endswith(".part"):
                continue
            src = os.path.join(dirpath, fn)
            rel = os.path.relpath(src, root)
            stem = os.path.splitext(rel)[0]
            dst = os.path.join(out_dir or root, stem + p["ext"])
            if ext == p["ext"] and target == "replace":
                continue                # FLAC -> FLAC is never asked for
            size = os.path.getsize(src)
            skip = None
            if os.path.exists(dst):
                skip = "already converted" if target == "export" else f"a {p['ext']} file with that name is already there"
            if p.get("lossless"):
                est = int(size * 0.6)   # speech-heavy WAVs usually shrink a bit more than this
            else:
                length = _length(src)
                est = int(length * p["kbps"] * 125) if length else int(size * 0.12)
            items.append({"src": src, "rel": rel, "dst": dst, "size": size, "est": est, "skip": skip})
    todo = [i for i in items if not i["skip"]]
    by_ext = {}
    for i in todo:
        e = os.path.splitext(i["src"])[1].lower()
        by_ext.setdefault(e, {"files": 0, "bytes": 0})
        by_ext[e]["files"] += 1
        by_ext[e]["bytes"] += i["size"]
    return {"root": root, "mode": mode, "preset": preset, "target": target, "out_dir": out_dir,
            "originals_dir": quarantine if target == "replace" else None, "items": items,
            "files": len(todo), "skipped": len(items) - len(todo), "by_ext": by_ext,
            "bytes_in": sum(i["size"] for i in todo), "bytes_est": sum(i["est"] for i in todo)}


# ---------------------------------------------------------------- ffmpeg helpers

def _ffmpeg():
    ff = tools.find("ffmpeg")
    if not ff:
        raise ConvertError("FFmpeg isn't installed (Maintenance → Tools & catalogs).")
    probe = os.path.join(os.path.dirname(ff), "ffprobe" + os.path.splitext(ff)[1])
    if not os.path.isfile(probe):
        probe = shutil.which("ffprobe")
    if not probe:
        raise ConvertError("ffprobe.exe isn't next to ffmpeg.exe — install the full FFmpeg build "
                           "(Maintenance → Tools & catalogs).")
    return ff, probe


def _run(cmd, timeout=3600, text=True):
    r = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                       **({"text": True, "encoding": "utf-8", "errors": "replace"} if text else {}))
    return r


def probe(path, ffprobe):
    """First audio stream: codec, sample_rate, channels, duration, tags (lower-case keys), has_art."""
    r = _run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path], timeout=120)
    if r.returncode:
        raise ConvertError(f"FFmpeg can't read it: {r.stderr.strip()[-200:] or 'unknown error'}")
    d = json.loads(r.stdout or "{}")
    streams = d.get("streams") or []
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not a:
        raise ConvertError("No audio stream in the file.")
    tags = {}
    for t in ((d.get("format") or {}).get("tags") or {}, a.get("tags") or {}):
        tags.update({k.lower(): v for k, v in t.items()})
    dur = a.get("duration") or (d.get("format") or {}).get("duration")
    return {"codec": a.get("codec_name"), "sample_rate": int(a.get("sample_rate") or 0),
            "channels": int(a.get("channels") or 0), "duration": float(dur) if dur else None,
            "bits": int(a.get("bits_per_raw_sample") or a.get("bits_per_sample") or 0), "tags": tags,
            "has_art": any(s.get("codec_type") == "video" for s in streams)}


def pcm_md5(path, ffmpeg, fmt="pcm_s32le", af=None):
    """MD5 of the decoded audio as 32-bit PCM, so 16/24-bit WAV and FLAC compare like for like.
    fmt="pcm_s24le" (and af, the filter the FLAC was made with) checks a float WAV's 24-bit FLAC."""
    r = _run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", path, "-map", "0:a:0"]
             + (["-af", af] if af else []) + ["-c:a", fmt, "-f", "md5", "-"])
    if r.returncode or r.stderr.strip():
        raise ConvertError(f"decode error: {r.stderr.strip()[-200:]}")
    return r.stdout.strip().removeprefix("MD5=")


def float_peaks(path, ffmpeg):
    """A float WAV's samples over full scale: (how many, share of all samples, loudest in dBFS)."""
    proc = subprocess.Popen([ffmpeg, "-nostdin", "-v", "error", "-i", path, "-map", "0:a:0", "-c:a", "pcm_f32le",
                             "-f", "f32le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            creationflags=NO_WINDOW)
    over = total = 0
    peak = 0.0
    rest = b""
    try:
        while True:
            chunk = proc.stdout.read(1 << 22)
            if not chunk:
                break
            chunk = rest + chunk
            cut = len(chunk) // 4 * 4
            rest = chunk[cut:]
            a = array.array("f")
            a.frombytes(chunk[:cut])
            total += len(a)
            hi, lo = max(a, default=0.0), min(a, default=0.0)
            peak = max(peak, hi, -lo)
            if hi >= 1.0 or lo <= -1.0:         # only then look at every sample
                over += sum(1 for x in a if x >= 1.0 or x <= -1.0)
    finally:
        proc.stdout.close()
        if proc.wait():
            raise ConvertError("FFmpeg couldn't read the float audio")
    return over, over / total if total else 0.0, 20 * math.log10(peak) if peak else -math.inf


def envelope(path, ffmpeg):
    """Loudness over time (RMS per 20 ms of a 1 kHz mono decode). Decoding the whole file also
    proves it plays through; its length is the true decoded duration."""
    r = _run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", path, "-map", "0:a:0", "-ac", "1",
              "-ar", str(ENV_RATE), "-f", "s16le", "-"], text=False)
    err = r.stderr.decode("utf-8", "replace").strip()
    if r.returncode or err:
        raise ConvertError(f"decode error: {err[-200:]}")
    pcm = array.array("h")
    pcm.frombytes(r.stdout[:len(r.stdout) // 2 * 2])
    env = [math.sqrt(sum(x * x for x in pcm[i:i + ENV_BLOCK]) / ENV_BLOCK)
           for i in range(0, len(pcm) - ENV_BLOCK + 1, ENV_BLOCK)]
    return env, len(pcm) / ENV_RATE


def correlation(a, b, max_lag=5):
    """Best Pearson correlation of two envelopes within a few blocks' shift (encoder delay)."""
    best = -1.0
    for lag in range(-max_lag, max_lag + 1):
        x, y = (a[lag:], b) if lag >= 0 else (a, b[-lag:])
        n = min(len(x), len(y))
        if n < 10:
            continue
        x, y = x[:n], y[:n]
        mx, my = sum(x) / n, sum(y) / n
        sxy = sum((p - mx) * (q - my) for p, q in zip(x, y))
        sxx = sum((p - mx) ** 2 for p in x)
        syy = sum((q - my) ** 2 for q in y)
        if sxx and syy:
            best = max(best, sxy / math.sqrt(sxx * syy))
    return best


# ---------------------------------------------------------------- cover art (FFmpeg can't put it in Opus)

def _pictures(path):
    """Embedded pictures as mutagen.flac.Picture objects (from FLAC, or ID3 in WAV/AIFF)."""
    try:
        import mutagen
        from mutagen.flac import Picture
        f = mutagen.File(path)
    except Exception:
        return []
    if f is None:
        return []
    if getattr(f, "pictures", None):
        return list(f.pictures)
    out = []
    for frame in (f.tags.getall("APIC") if f.tags is not None and hasattr(f.tags, "getall") else []):
        p = Picture()
        p.data, p.mime, p.type, p.desc = frame.data, frame.mime or "image/jpeg", int(frame.type), frame.desc or ""
        out.append(p)
    return out


def _add_opus_art(src, dst):
    pics = _pictures(src)
    if not pics:
        return False
    from mutagen.oggopus import OggOpus
    f = OggOpus(dst)
    f["metadata_block_picture"] = [base64.b64encode(p.write()).decode("ascii") for p in pics]
    f.save()
    return True


# ---------------------------------------------------------------- tags FFmpeg garbles
# A WAV can carry its tags twice: a RIFF INFO chunk (no stated encoding; Japanese ones are
# Shift-JIS) and an ID3 chunk (Unicode). FFmpeg copies the INFO bytes into the new file as if
# they were UTF-8, so they come out as mojibake. After encoding, any tag that came out garbled
# is written again from the good copy.

INFO_KEYS = {b"INAM": "title", b"IART": "artist", b"IPRD": "album", b"ICMT": "comment", b"ICRD": "date",
             b"IGNR": "genre", b"ITRK": "track", b"IPRT": "track", b"ICOP": "copyright"}


def riff_info(path):
    """The RIFF LIST/INFO tags of a WAV, decoded as UTF-8 or else Shift-JIS ({ffprobe key: text})."""
    out = {}
    try:
        with open(path, "rb") as fh:
            head = fh.read(12)
            if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
                return out
            while True:
                ch = fh.read(8)
                if len(ch) < 8:
                    break
                cid, size = ch[:4], int.from_bytes(ch[4:], "little")
                if cid == b"LIST" and size >= 4 and size < 1 << 20:
                    body = fh.read(size)
                    if body[:4] == b"INFO":
                        i = 4
                        while i + 8 <= len(body):
                            sid, n = body[i:i + 4], int.from_bytes(body[i + 4:i + 8], "little")
                            raw = body[i + 8:i + 8 + n].split(b"\0")[0].strip()
                            if sid in INFO_KEYS and raw:
                                out[INFO_KEYS[sid]] = _read_text(raw)[0].strip()
                            i += 8 + n + (n & 1)
                    fh.seek(size & 1, 1)
                else:
                    fh.seek(size + (size & 1), 1)
    except OSError:
        pass
    return out


def _good_tags(src, info):
    """The source's tags as text that isn't garbled: ffprobe's (the ID3 copy wins), else the INFO copy."""
    good = {k: v.strip() for k, v in info["tags"].items() if isinstance(v, str) and v.strip() and "�" not in v}
    if src.lower().endswith((".wav", ".wave")):
        for k, v in riff_info(src).items():
            if k not in good and v and "�" not in v:
                good[k] = v
    return good


def repair_tags(path, fmt, good, ffprobe):
    """Rewrite tags of the new file that came out garbled (or as other text than the source's title,
    artist or album). Returns the keys rewritten."""
    got = probe(path, ffprobe)["tags"]
    bad = {k: v for k, v in good.items() if k in got and (got[k] or "").strip() != v
           and ("�" in (got[k] or "") or k in ("title", "artist", "album"))}
    for k in ("title", "artist", "album"):         # FFmpeg dropped it: put it back too
        if k in good and not (got.get(k) or "").strip():
            bad[k] = good[k]
    if not bad:
        return []
    names = {"track": "tracknumber", "album_artist": "albumartist", "disc": "discnumber"}
    try:
        if fmt == "mp3":
            from mutagen.easyid3 import EasyID3
            f = EasyID3(path)
            valid = set(EasyID3.valid_keys)
        elif fmt == "opus":
            from mutagen.oggopus import OggOpus
            f, valid = OggOpus(path), None
        else:
            from mutagen.flac import FLAC
            f, valid = FLAC(path), None
        done = []
        for k, v in bad.items():
            key = names.get(k, k)
            if valid is not None and key not in valid:
                continue
            f[key] = [v]
            done.append(k)
        if done:
            f.save()
        return done
    except Exception:
        return []


# ---------------------------------------------------------------- one file

def _skip_reason(codec):
    if codec in FLOAT_PCM:
        bits = "".join(c for c in codec if c.isdigit())
        return f"{bits}-bit float WAV, which FLAC can't hold as it is"
    return f"{codec} audio can't go into FLAC unchanged"


def _encode_args(preset, info, fix=False):
    p = PRESETS[preset]
    args = list(p["args"])
    if p["fmt"] == "flac":
        how = fix_for(info["codec"]) if fix else None
        if info["codec"] not in FLAC_PCM and not how:
            raise ConvertError("skipped: " + _skip_reason(info["codec"]), fix=fix_for(info["codec"]))
        if how == "float24":
            args += (["-af", info["af"]] if info.get("af") else []) + ["-sample_fmt", "s32", "-bits_per_raw_sample", "24"]
        elif info["bits"] > 24:
            args += ["-strict", "experimental"]
    elif p["fmt"] == "opus":
        args += ["-ar", "48000"]        # Opus always runs at 48 kHz
    elif p["fmt"] == "mp3" and info["sample_rate"] > 48000:
        args += ["-ar", "44100" if info["sample_rate"] % 44100 == 0 else "48000"]
    art = info["has_art"] and p["fmt"] in ("flac", "mp3")
    maps = ["-map", "0:a:0"] + (["-map", "0:v:0", "-c:v", "copy", "-disposition:v", "attached_pic"] if art else [])
    meta = ["-map_metadata", "0"] + (["-id3v2_version", "3"] if p["fmt"] == "mp3" else [])
    return maps + args + meta


def verify(src, dst, preset, src_info, ffmpeg, ffprobe):
    """Raises ConvertError if dst isn't a good copy of src; returns (checks, warnings).
    A float WAV made into 24-bit FLAC (src_info["float24"]) must match the WAV rounded to 24-bit."""
    p = PRESETS[preset]
    out = probe(dst, ffprobe)
    checks, warnings = {}, []
    if out["channels"] != src_info["channels"]:
        raise ConvertError(f"channels changed ({src_info['channels']} → {out['channels']})")
    if p.get("lossless"):
        if out["sample_rate"] != src_info["sample_rate"]:
            raise ConvertError("sample rate changed")
        if src_info.get("float24"):
            if pcm_md5(src, ffmpeg, "pcm_s24le", src_info.get("af")) != pcm_md5(dst, ffmpeg, "pcm_s24le"):
                raise ConvertError("the decoded audio doesn't match the original rounded to 24-bit")
            checks["exact_24bit"] = True
        else:
            if pcm_md5(src, ffmpeg) != pcm_md5(dst, ffmpeg):
                raise ConvertError("the decoded audio doesn't match the original")
            checks["bit_exact"] = True
    else:
        a, da = envelope(src, ffmpeg)
        b, db = envelope(dst, ffmpeg)
        checks["decodes"] = True
        if abs(da - db) > DURATION_TOLERANCE:
            raise ConvertError(f"length changed ({da:.2f} s → {db:.2f} s)")
        checks["duration"] = round(db, 2)
        loud_a, loud_b = max(a, default=0), max(b, default=0)
        if loud_a >= SILENT_RMS:
            if loud_b < SILENT_RMS:
                raise ConvertError("the copy is silent")
            c = correlation(a, b)
            if c < MIN_CORRELATION:
                raise ConvertError(f"the copy doesn't follow the original (match {c:.2f})")
            checks["match"] = round(c, 3)
    for k in TAG_KEYS:
        want = (src_info["tags"].get(k) or "").strip()
        got = (out["tags"].get(k) or "").strip()
        if want and got != want:
            warnings.append(f"tag {k} not copied" if not got else f"tag {k} changed: {want} → {got}")
    if src_info["has_art"] and not out["has_art"] and p["fmt"] != "opus":
        warnings.append("cover art not copied")
    return checks, warnings


def _free_name(path):
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


def convert_file(item, preset, target, originals, root, ffmpeg, ffprobe, fix=False):
    """Convert, check, then rename into place. Returns a result dict; never leaves a .part behind.
    fix: also put WAVs FLAC can't hold as they are into FLAC (see fix_for); otherwise they're skipped
    with res["fix"] saying how they could be."""
    src, dst = item["src"], item["dst"]
    res = {"src": src, "dst": dst, "bytes_in": item["size"], "bytes_out": 0, "warnings": []}
    p = PRESETS[preset]
    part = dst + ".part"
    try:
        info = probe(src, ffprobe)
        if fix and p["fmt"] == "flac" and fix_for(info["codec"]) == "float24":
            info["float24"] = True
            over, share, peak = float_peaks(src, ffmpeg)
            if over and share <= CLIP_SHARE:
                res["warnings"].append(f"{over} sample{'s' if over != 1 else ''} over full scale (up to "
                                       f"+{peak:.2f} dB) clipped in 24-bit")
            elif over:
                down = math.ceil(peak * 100) / 100 + 0.01
                info["af"] = f"volume=-{down:.2f}dB:precision=float"
                res["warnings"].append(f"turned down {down:.2f} dB: {over} samples were over full scale")
        cmd = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", src] + _encode_args(preset, info, fix) + ["-f", p["fmt"], part]
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        r = _run(cmd)
        if r.returncode or not os.path.exists(part):
            raise ConvertError(f"FFmpeg failed: {r.stderr.strip()[-300:] or 'no output'}")
        art = p["fmt"] == "opus" and info["has_art"] and _add_opus_art(src, part)
        good = _good_tags(src, info)
        fixed = repair_tags(part, p["fmt"], good, ffprobe)
        if fixed:
            res["tags_repaired"] = fixed
        info["tags"] = {**info["tags"], **good}
        res["checks"], warnings = verify(src, part, preset, info, ffmpeg, ffprobe)
        res["warnings"] += warnings
        if p["fmt"] == "opus" and info["has_art"] and not art:
            res["warnings"].append("cover art not copied")
        st = os.stat(src)
        os.utime(part, (st.st_atime, st.st_mtime))
        if os.path.exists(dst):
            raise ConvertError(f"{os.path.basename(dst)} appeared while converting")
        os.replace(part, dst)
        res["bytes_out"] = os.path.getsize(dst)
        if fix and res["bytes_out"] >= item["size"]:
            res["warnings"].append("the FLAC is no smaller than the WAV")
        if target == "replace" and originals == "delete" and not res["checks"].get("bit_exact"):
            if not fix:                                 # never without the sample-for-sample check
                raise ConvertError("not checked bit for bit, so the original stays")
            originals = "move"
            res["warnings"].append("24-bit from float isn't bit for bit, so the WAV was moved aside, not deleted")
        if target == "replace" and originals == "delete":
            os.remove(src)
            res["original"] = "deleted"
        elif target == "replace" and originals in ("move", "zip"):
            moved = _free_name(os.path.join(originals_dir(root), os.path.relpath(src, root)))
            os.makedirs(os.path.dirname(moved), exist_ok=True)
            shutil.move(src, moved)
            res["original"] = moved
        res["status"] = "converted"
    except ConvertError as e:
        msg = str(e)
        res["status"], res["reason"] = ("skipped", msg[len("skipped: "):]) if msg.startswith("skipped: ") else ("failed", msg)
        if e.fix:
            res["fix"] = e.fix
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        res["status"], res["reason"] = "failed", str(e)
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
    return res


# ---------------------------------------------------------------- folder files: CUE sheets and covers

def _read_text(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace"), "utf-8-sig"
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1"), "latin-1"


def rewrite_cues(folder, renamed, root, originals):
    """Point CUE sheets in folder at the new files ({old name lower: new name}). The old sheet is
    moved with the originals (or kept as .cue.bak when originals stay). Returns files changed."""
    changed = []
    for fn in os.listdir(folder):
        if not fn.lower().endswith(".cue"):
            continue
        path = os.path.join(folder, fn)
        try:
            raw = open(path, "rb").read()
        except OSError:
            continue
        text, enc = _read_text(raw)
        lines, hit = [], False
        for line in text.splitlines(keepends=True):
            s = line.strip()
            if s.upper().startswith("FILE "):
                q = s.find('"'), s.rfind('"')
                name = s[q[0] + 1:q[1]] if q[0] >= 0 and q[1] > q[0] else s.split()[1]
                new = renamed.get(os.path.basename(name).lower())
                if new:
                    line = line.replace(os.path.basename(name), new, 1)
                    hit = True
            lines.append(line)
        if not hit:
            continue
        if originals in ("move", "zip"):
            keep = _free_name(os.path.join(originals_dir(root), os.path.relpath(path, root)))
            os.makedirs(os.path.dirname(keep), exist_ok=True)
            shutil.copy2(path, keep)
        else:
            shutil.copy2(path, _free_name(path + ".bak"))
        with open(path, "wb") as f:
            f.write("".join(lines).encode("utf-8-sig" if enc == "utf-8-sig" else enc, "replace"))
        changed.append(path)
    return changed


def copy_images(src_dir, dst_dir):
    """Folder art (cover.jpg, scans) goes with exported copies so they show a cover too."""
    n = 0
    for fn in os.listdir(src_dir):
        if os.path.splitext(fn)[1].lower() in IMAGE_EXTS and os.path.isfile(os.path.join(src_dir, fn)):
            dst = os.path.join(dst_dir, fn)
            if not os.path.exists(dst):
                os.makedirs(dst_dir, exist_ok=True)
                shutil.copy2(os.path.join(src_dir, fn), dst)
                n += 1
    return n


def zip_originals(root):
    """Pack "<root> (converted originals)" into a .zip beside it, check the zip (every file listed
    with its size, every CRC), and only then remove the folder. Returns the zip's path, or None when
    there is nothing to pack. The zip is written as .part first, so a half-written one never counts."""
    folder = originals_dir(root)
    files = []
    for dirpath, dirs, names in os.walk(folder):
        dirs.sort()
        files += [os.path.join(dirpath, n) for n in sorted(names)]
    if not files:
        return None
    dst = _free_name(folder + ".zip")
    part = dst + ".part"
    want = {os.path.relpath(f, folder).replace(os.sep, "/"): os.path.getsize(f) for f in files}
    try:
        # WAVs barely shrink in a zip; the fastest level gets nearly all there is to get
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED, compresslevel=1, strict_timestamps=False) as z:
            for f in files:
                z.write(f, os.path.relpath(f, folder).replace(os.sep, "/"))
        with zipfile.ZipFile(part) as z:
            if {i.filename: i.file_size for i in z.infolist()} != want:
                raise ConvertError("the zip doesn't hold every original")
            bad = z.testzip()
            if bad:
                raise ConvertError(f"{bad} didn't survive zipping")
        os.replace(part, dst)
    finally:
        if os.path.exists(part):
            try:
                os.remove(part)
            except OSError:
                pass
    shutil.rmtree(folder)
    return dst


# ---------------------------------------------------------------- background job

def active_job():
    return next((j for j in _jobs.values() if j["state"] == "running"), None)


def get_job(job_id):
    return _jobs.get(job_id)


def latest_job():
    return next(reversed(_jobs.values()), None) if _jobs else None


def workers():
    return max(1, min(4, (os.cpu_count() or 2) // 2))


def start(root, mode, preset="flac", target="replace", out_dir=None, originals="move"):
    if active_job():
        raise ConvertError("A conversion is already running — wait for it or stop it first.")
    ffmpeg, ffprobe = _ffmpeg()
    pl = plan(root, mode, preset, target, out_dir)
    _check_originals(originals, pl["preset"], pl["target"])
    todo = [i | {"root": pl["root"]} for i in pl["items"] if not i["skip"]]
    job = _new_job(pl, originals, todo, [i for i in pl["items"] if i["skip"]])
    _launch(job, todo, originals, ffmpeg, ffprobe)
    return job


def _new_job(pl, originals, todo, skipped, **extra):
    os.makedirs(LOG_DIR, exist_ok=True)
    job = {"id": uuid.uuid4().hex[:12], "kind": "convert", "state": "running", "root": pl["root"],
           "mode": pl["mode"], "preset": pl["preset"], "target": pl["target"], "out_dir": pl["out_dir"],
           "originals": originals, "originals_dir": pl["originals_dir"] if originals == "move" else None, "zips": [],
           "total": len(todo), "done": 0, "converted": 0, "failed": 0, "skipped": len(skipped),
           "bytes_in": 0, "bytes_out": 0, "current": "", "cancel": False, "started": time.time(),
           "problems": [{k: i.get(k) for k in ("src", "rel")} | {"status": "skipped", "reason": i["skip"]}
                        for i in skipped][:200],
           "recent": [], "cues": 0, "images": 0,
           "log": os.path.join(LOG_DIR, time.strftime("%Y%m%d-%H%M%S") + f"-{pl['preset']}.jsonl")} | extra
    _jobs[job["id"]] = job
    return job


def _launch(job, todo, originals, ffmpeg, ffprobe, on_converted=None):
    """Run todo (plan items, each with its "root") in the background. on_converted(item, res) is
    called for each file that was converted and checked, e.g. to update the library."""
    lock = threading.Lock()
    renamed = {}                    # folder -> (root, {old name lower: new name}), for CUE sheets

    def one(item):
        if job["cancel"]:
            return
        job["current"] = item["rel"]
        res = convert_file(item, job["preset"], job["target"], originals, item["root"], ffmpeg, ffprobe,
                           fix=job.get("fix", False))
        with lock:
            job["done"] += 1
            if res["status"] == "converted":
                job["converted"] += 1
                job["bytes_in"] += res["bytes_in"]
                job["bytes_out"] += res["bytes_out"]
                if job["target"] == "replace":
                    renamed.setdefault(os.path.dirname(item["src"]), (item["root"], {}))[1][
                        os.path.basename(item["src"]).lower()] = os.path.basename(res["dst"])
                if on_converted:
                    try:
                        on_converted(item, res)
                    except Exception as e:      # the file itself is fine; note it and carry on
                        res["warnings"].append(f"library not updated: {e}")
            else:
                job["failed" if res["status"] == "failed" else "skipped"] += 1
            if res["status"] != "converted" or res["warnings"]:
                if len(job["problems"]) < 500:
                    job["problems"].append({k: res.get(k) for k in ("src", "status", "reason", "warnings", "fix")}
                                           | ({"item": item} if res.get("fix") else {}))
            job["recent"] = (job["recent"] + [os.path.basename(res["dst"])])[-8:]
            with open(job["log"], "a", encoding="utf-8") as f:
                f.write(json.dumps(res, ensure_ascii=False) + "\n")

    def run():
        try:
            with ThreadPoolExecutor(max_workers=workers()) as pool:
                list(pool.map(one, todo))
            for folder, (root, names) in renamed.items():
                job["cues"] += len(rewrite_cues(folder, names, root, originals))
            if originals == "zip" and job["target"] == "replace":
                # after the files, and after a Stop too: whatever was moved aside gets packed
                for root in sorted({root for root, _ in renamed.values()}):
                    job["current"] = f"Zipping the originals of {os.path.basename(root)}…"
                    try:
                        z = zip_originals(root)
                        if z:
                            job["zips"].append(z)
                    except (ConvertError, OSError, ValueError, zipfile.BadZipFile) as e:
                        job["problems"].append({"src": originals_dir(root), "status": "warning",
                                                "reason": f"couldn't zip the originals, so they're still in this folder: {e}"})
            if job["target"] == "export":
                for folder in sorted({os.path.dirname(i["src"]) for i in todo}):
                    rel = os.path.relpath(folder, job["root"])
                    if os.path.isdir(os.path.join(job["out_dir"], rel)):
                        job["images"] += copy_images(folder, os.path.join(job["out_dir"], rel))
            job["state"] = "cancelled" if job["cancel"] else "done"
        except Exception as e:      # shown in the page; every finished file is already in the log
            job["state"], job["error"] = "error", str(e)
        job["current"] = ""
        job["finished"] = time.time()

    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- the imported library

def library_folder(cd):
    """The CD's audio folder on this PC, or None (not linked, gone, or still an archive)."""
    for k in ("audio_dir", "local_path"):
        f = cd.get(k)
        if f and os.path.isdir(f):
            return os.path.abspath(f)
    return None


def scan_library(cds):
    """Imported CDs whose folders still hold WAVs, biggest first: [{cd_id, title, cover_path, folder,
    files, bytes, est, blocked}]. blocked: WAVs that already have a .flac of the same name. A folder
    linked to several CDs is listed once; one inside another listed folder is left to the outer one."""
    out, seen = [], set()
    for cd in cds:
        folder = library_folder(cd)
        if not folder or os.path.normcase(folder) in seen:
            continue
        seen.add(os.path.normcase(folder))
        try:
            pl = plan(folder, "flac")
        except (ConvertError, OSError):
            continue
        if not pl["items"]:
            continue
        out.append({"cd_id": cd["id"], "title": cd.get("title") or os.path.basename(folder),
                    "cover_path": cd.get("cover_path"), "folder": folder, "files": pl["files"],
                    "bytes": pl["bytes_in"], "est": pl["bytes_est"], "blocked": pl["skipped"],
                    "sample": [i["rel"] for i in pl["items"][:12]], "originals_dir": pl["originals_dir"]})
    roots = [os.path.normcase(r["folder"]) for r in out]
    nested = {r for r in roots if any(r != o and _inside(r, o) for o in roots)}
    out = [r for r in out if os.path.normcase(r["folder"]) not in nested]
    out.sort(key=lambda r: -r["bytes"])
    return out


def library_targets(cds, cd_ids):
    """The chosen CDs (one card, a Ctrl+click selection, or all of them) as start_library wants them:
    [{id, title, folder}] for the ids in cd_ids only, leaving out CDs with no folder on this PC."""
    ids = {int(i) for i in cd_ids or []}
    out = []
    for cd in cds:
        folder = library_folder(cd) if cd["id"] in ids else None
        if folder:
            out.append({"id": cd["id"], "title": cd["title"], "folder": folder})
    return out


def start_library(cds, originals="move", on_converted=None):
    """WAV -> FLAC for several imported CDs in one job. Each file is converted, checked bit for bit,
    then replaces its WAV. originals: "move" (to "<CD folder> (converted originals)"), "zip" (that
    folder packed into a .zip beside the CD), "delete" (the WAV goes once its FLAC matched), "keep".
    cds: [{id, title, folder}]; on_converted(cd_id, old rel path, new rel path) after each good file."""
    if active_job():
        raise ConvertError("A conversion is already running — wait for it or stop it first.")
    _check_originals(originals, "flac")
    if not cds:
        raise ConvertError("Choose at least one CD.")
    ffmpeg, ffprobe = _ffmpeg()
    todo, skipped = [], []
    for cd in cds:
        pl = plan(cd["folder"], "flac")
        for i in pl["items"]:
            i = i | {"root": pl["root"], "cd_id": cd.get("id"),
                     "rel": os.path.join(os.path.basename(pl["root"]), i["rel"])}
            (skipped if i["skip"] else todo).append(i)
    if not todo:
        raise ConvertError("No WAVs left to convert in " + ("that CD." if len(cds) == 1 else "those CDs."))
    one_cd = len(cds) == 1
    pl = {"root": cds[0]["folder"] if one_cd else "", "mode": "flac", "preset": "flac", "target": "replace",
          "out_dir": None, "originals_dir": originals_dir(cds[0]["folder"]) if one_cd else None}
    job = _new_job(pl, originals, todo, skipped, cds=[c.get("id") for c in cds], library=True,
                   originals_beside=originals == "move" and not one_cd)
    _launch(job, todo, originals, ffmpeg, ffprobe, _library_hook(on_converted))
    return job


def _library_hook(on_converted):
    def converted(item, res):
        if on_converted and item.get("cd_id") is not None:
            on_converted(item["cd_id"], os.path.relpath(item["src"], item["root"]),
                         os.path.relpath(res["dst"], item["root"]))
    return converted


def start_fix(job_id, on_converted=None):
    """Convert anyway the WAVs a finished FLAC job skipped because FLAC can't hold them as they are
    (float, u-law, ADPCM...), with the same folder, target and originals. on_converted: as for
    start_library, used when the job was a library one."""
    if active_job():
        raise ConvertError("A conversion is already running — wait for it or stop it first.")
    old = get_job(job_id)
    if not old:
        raise ConvertError("That conversion is gone (the app was restarted) — run it again.")
    items = [p["item"] for p in old["problems"] if p.get("fix") and p.get("item")]
    todo = [i for i in items if os.path.isfile(i["src"]) and not os.path.exists(i["dst"])]
    if not todo:
        raise ConvertError("Those files are gone or already converted.")
    ffmpeg, ffprobe = _ffmpeg()
    pl = {k: old[k] for k in ("root", "mode", "preset", "target", "out_dir")}
    pl["originals_dir"] = old.get("originals_dir") or (originals_dir(old["root"]) if old["root"] else None)
    job = _new_job(pl, old["originals"], todo, [], fix=True, library=old.get("library", False),
                   cds=old.get("cds"), originals_beside=old.get("originals_beside", False),
                   log=os.path.join(LOG_DIR, time.strftime("%Y%m%d-%H%M%S") + f"-{pl['preset']}-anyway.jsonl"))
    _launch(job, todo, old["originals"], ffmpeg, ffprobe, _library_hook(on_converted) if old.get("library") else None)
    return job


def summary(pl, limit=40):
    """plan() trimmed for the page."""
    out = {k: v for k, v in pl.items() if k != "items"}
    out["sample"] = [{"rel": i["rel"], "size": i["size"], "est": i["est"], "skip": i["skip"]} for i in pl["items"][:limit]]
    return out


def options():
    try:
        _ffmpeg()
        ready, why = True, None
    except ConvertError as e:
        ready, why = False, str(e)
    return {"modes": {k: v["label"] for k, v in MODES.items()},
            "presets": {k: PRESETS[k]["label"] for k in LOSSY_PRESETS}, "ready": ready, "why": why,
            "job": active_job() or latest_job(), "workers": workers()}
