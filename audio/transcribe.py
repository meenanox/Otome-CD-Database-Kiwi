"""Japanese → Japanese transcription of a CD's audio with faster-whisper.

A CD gets an audio folder (``audio_dir``). Every audio file in it that has no
subtitle file yet (.srt / .vtt / .lrc / .ass, or a script .txt with the same
name, anywhere under the folder) can be transcribed. The result is written as
``<track>.srt`` next to the audio, or under data/transcripts/<cd id>/ if that
folder can't be written to.

Models: Whisper large-v2, large-v3 and kotoba-whisper v2.2 (a Japanese
distillation of large-v3, ~6x faster). None are installed by default: pick
them in install-whisper.bat (``python -m audio.transcribe``), which downloads them
from Hugging Face (~3 GB each for large, ~1.5 GB for kotoba). kotoba v2.2 has
no faster-whisper build, so the installer converts the official weights to
CTranslate2 into data/models/. The app only uses models that are already on disk.
"""
from audio import containers
from scanning import archives
from scanning.folderparts import VIDEO_EXTS, tracks_in
import json
import os
import re
import threading
import time
import uuid

from core import db

TRANSCRIPTS_DIR = os.path.join(db.DATA_DIR, "transcripts")
SETTINGS_PATH = os.path.join(db.DATA_DIR, "whisper.json")

AUDIO_EXTS = {".mp3", ".m4a", ".m4b", ".aac", ".flac", ".wav", ".ogg", ".opus", ".wma", ".aiff", ".aif",
              ".ape", ".wv", ".tta", ".dsf"}     # the last four play through FFmpeg (optional_tools.converted)
SUB_EXTS = {".srt", ".vtt", ".lrc", ".ass", ".ssa"}
TRANSLATION_EXT = ".en.srt"     # English subtitles made by subtrans.py, kept beside the Japanese ones
# the language part of "track.<lang>.srt" → the code shown on the tags (JP, EN, ZH …)
LANG_CODES = {"ja": "JP", "jp": "JP", "jpn": "JP", "japanese": "JP", "日本語": "JP",
              "en": "EN", "eng": "EN", "english": "EN",
              "zh": "ZH", "chi": "ZH", "zho": "ZH", "chs": "ZH", "cht": "ZH", "sc": "ZH", "tc": "ZH",
              "chinese": "ZH", "中文": "ZH", "简体": "ZH", "繁體": "ZH",
              "ko": "KO", "kor": "KO", "korean": "KO", "한국어": "KO"}

MODELS = {
    "large-v2": {"name": "Whisper large-v2", "repo": "large-v2", "size": "~3 GB",
                 "note": "Most reliable on whispered / breathy drama CD speech."},
    "large-v3": {"name": "Whisper large-v3", "repo": "large-v3", "size": "~3 GB",
                 "note": "Newer, but hallucinates more on quiet or breathy lines."},
    "kotoba-v2": {"name": "kotoba-whisper v2.2", "repo": os.path.join(db.DATA_DIR, "models", "kotoba-whisper-v2.2-ct2"),
                  "source": "kotoba-tech/kotoba-whisper-v2.2",   # transformers format; converted at install
                  "size": "~1.5 GB",
                  "note": "Japanese-trained distillation of large-v3, about 6x faster. No word timings.",
                  # a distilled model has 4 decoder layers and no alignment heads: asking faster-whisper for
                  # word timestamps crashes the process (access violation) instead of raising
                  "words": False,
                  # what kotoba-tech recommends for this model in faster-whisper
                  "chunk_length": 15},
}

DEFAULTS = {
    "model": "large-v2",
    "vad_filter": True,              # skip silence / music before decoding
    "beam_size": 5,
    "condition_on_previous_text": False,
    "word_timestamps": False,        # align every word; snaps line edges to speech
    "batch_size": 0,                 # >1 = batched decoding (needs VAD)
    "guards": True,                  # check inventable lines: credits / prompt echoes dropped, a barely-heard line kept and flagged
    "hotwords": True,                # show Whisper the CD's names / pronouns (its Whisper prompt) before each window
    "ask_prompt": True,              # review that prompt before each run ("Search metadata" drafts it)
    "prefer_nosfx": False,           # when SE-less copies exist, transcribe those
    "next_to_audio": True,           # write .srt beside the audio file
    "concurrency": 1,                # tracks decoded at the same time (1-5); raise on a strong GPU / many cores
    "device": "auto",                # "auto" = the NVIDIA GPU when there is one; "cpu" leaves the GPU to other apps
    "free_gpu": True,                # unload the model once no job is left, so LM Studio etc. get the VRAM back
}
MAX_CONCURRENCY = 5
DEVICES = ("auto", "cpu")

_jobs = {}
_queue_lock = threading.Lock()
JOBS_PATH = os.path.join(db.DATA_DIR, "transcribe_jobs.json")   # unfinished jobs, so a restart can pick them up
_persist_lock = threading.Lock()


class _Slots:
    """Caps simultaneous decodes across all jobs. The cap is re-read from the settings on every
    wake-up, so changing it takes effect for tracks still waiting, without a restart."""
    def __init__(self):
        self._cond = threading.Condition()
        self._busy = 0

    def acquire(self, should_stop=lambda: False):
        with self._cond:
            while self._busy >= get_settings()["concurrency"]:
                if should_stop():
                    return False
                self._cond.wait(1.0)
            self._busy += 1
            return True

    def release(self):
        with self._cond:
            self._busy -= 1
            self._cond.notify_all()


_slots = _Slots()


# ---------------------------------------------------------------- settings

def get_settings():
    s = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            s.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    if s["model"] not in MODELS:
        s["model"] = DEFAULTS["model"]
    if s["device"] not in DEVICES:
        s["device"] = DEFAULTS["device"]
    try:
        s["concurrency"] = max(1, min(MAX_CONCURRENCY, int(s["concurrency"])))
    except (TypeError, ValueError):
        s["concurrency"] = DEFAULTS["concurrency"]
    return s


def save_settings(data):
    s = get_settings()
    for k, v in data.items():
        if k not in DEFAULTS:
            continue
        if k == "model":
            if v not in MODELS:
                raise ValueError(f"Unknown model: {v}")
        elif k == "device":
            if v not in DEVICES:
                raise ValueError(f"Unknown device: {v}")
        elif k == "beam_size":
            v = max(1, min(10, int(v)))
        elif k == "batch_size":
            v = max(0, min(32, int(v)))
        elif k == "concurrency":
            v = max(1, min(MAX_CONCURRENCY, int(v)))
        else:
            v = bool(v)
        s[k] = v
    os.makedirs(db.DATA_DIR, exist_ok=True)
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    return s


# ---------------------------------------------------------------- environment

def _bootstrap_cuda():
    """Put the pip CUDA 12 DLLs (nvidia-cublas-cu12 / nvidia-cudnn-cu12) on the
    Windows DLL path before ctranslate2 loads; they aren't found otherwise.
    ctranslate2 loads cuBLAS lazily with a plain LoadLibrary, which only
    searches PATH, so add_dll_directory alone isn't enough."""
    os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    if not hasattr(os, "add_dll_directory"):
        return
    try:
        import glob
        import nvidia
        for root in nvidia.__path__:
            for d in glob.glob(os.path.join(root, "*", "bin")):
                _dll_dirs.append(os.add_dll_directory(d))   # handle must stay alive
                os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


_dll_dirs = []


_bootstrap_cuda()
# Windows without Developer Mode can't symlink; the HF cache still works, just warns.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def status():
    """What's installed: faster-whisper, GPU, which models are downloaded."""
    out = {"installed": False, "device": None, "error": None, "models": []}
    try:
        import ctranslate2
        import faster_whisper
        out["installed"] = True
        out["version"] = faster_whisper.__version__
        out["device"] = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    for key, m in MODELS.items():
        out["models"].append({"key": key, "name": m["name"], "size": m["size"], "note": m["note"],
                              "words": supports_words(key), "downloaded": _is_downloaded(m["repo"])})
    out["install"] = install_view()     # a model being fetched from the Transcription tab, if any
    return out


def _is_downloaded(repo):
    if os.path.isabs(repo):
        return os.path.isfile(os.path.join(repo, "model.bin"))
    if "/" not in repo:
        repo = "Systran/faster-whisper-" + repo
    try:
        from huggingface_hub import try_to_load_from_cache
        return isinstance(try_to_load_from_cache(repo, "model.bin"), str)
    except Exception:
        return False


def is_installed(key):
    return key in MODELS and _is_downloaded(MODELS[key]["repo"])


CACHE_FILES = ["config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*"]


def _remote_size(repo, patterns=None):
    """Bytes a download will write, for the progress bar; 0 when Hugging Face can't say."""
    try:
        import fnmatch
        import huggingface_hub
        files = huggingface_hub.HfApi().model_info(repo, files_metadata=True).siblings
        if patterns:
            files = [s for s in files if any(fnmatch.fnmatch(s.rfilename, p) for p in patterns)]
        return sum(s.size or 0 for s in files)
    except Exception:
        return 0


def _hf_repo(repo):
    """The Hugging Face repo a model key downloads from. faster-whisper's table turns "large-v2" into
    "Systran/faster-whisper-large-v2"; the cache folder is named after that full repo."""
    repo = str(repo or "")
    if not repo or os.path.isabs(repo) or "/" in repo:
        return repo
    try:
        from faster_whisper.utils import _MODELS
        return _MODELS.get(repo, repo)
    except Exception:
        return repo


def download(key):
    """Fetch a model into the Hugging Face cache (install-time only)."""
    m = MODELS[key]
    if "source" in m:
        return _convert(m["source"], m["repo"])
    # faster_whisper.utils.download_model, with a progress bar. Hugging Face shows none for these files
    # (only "Fetching 4 files"), and its Xet downloads write model.bin in one go at the end, so Xet is
    # turned off and the bar is drawn from the bytes the plain download has written so far.
    os.environ["HF_HUB_DISABLE_XET"] = "1"
    import warnings
    import huggingface_hub
    from huggingface_hub import constants
    from huggingface_hub.utils import disable_progress_bars
    constants.HF_HUB_DISABLE_XET = True
    disable_progress_bars()
    huggingface_hub.logging.set_verbosity_error()   # the "set a HF_TOKEN" warning: public models need none
    warnings.filterwarnings("ignore", module="huggingface_hub")     # "symlinks on Windows" warning
    repo = _hf_repo(m["repo"])
    patterns = CACHE_FILES
    total = _remote_size(repo, patterns)
    # files download into blobs/; without symlinks (most Windows PCs) they are then moved to snapshots/
    _phase("Downloading…")
    folder = os.path.join(constants.HF_HUB_CACHE, "models--" + repo.replace("/", "--"))
    done = threading.Event()
    thread = threading.Thread(target=_show_progress, args=(folder, total, done), daemon=True)
    thread.start()
    try:
        return huggingface_hub.snapshot_download(repo, allow_patterns=patterns)
    finally:
        done.set()
        thread.join()


def _show_progress(folder, total, done):
    """Print a one-line bar of the bytes under folder (symlinks not counted), until done is set."""
    import time
    start = time.monotonic()
    while True:
        finished = done.wait(1)
        have = 0
        for root, _, files in os.walk(folder):
            for f in files:
                path = os.path.join(root, f)
                try:
                    if not os.path.islink(path):
                        have += os.path.getsize(path)
                except OSError:
                    pass
        mb, secs = have / 1048576, max(time.monotonic() - start, 1)
        if total:
            pct = min(have / total, 1)
            line = f"  [{'#' * int(pct * 30):<30}] {pct:4.0%}  {mb:,.0f} / {total / 1048576:,.0f} MB  {mb / secs:.1f} MB/s"
        else:
            line = f"  {mb:,.0f} MB  {mb / secs:.1f} MB/s"
        print("\r" + line + " " * 4, end="", flush=True)
        if finished:
            print()
            return


def _convert(source, out_dir):
    """Download a transformers-format Whisper and convert it to CTranslate2."""
    import subprocess
    import sys
    # Only what's missing: asking pip for a package that's already installed makes its resolver walk that
    # package's whole dependency tree (minutes at best, ten and counting on a machine with CUDA torch).
    missing = []
    for mod in ("torch", "transformers"):
        try:
            __import__(mod)
        except ImportError:
            missing.append(mod)
    if missing:
        print(f"Installing the converter ({', '.join(missing)}, one-time)...", flush=True)
        subprocess.run([sys.executable, "-m", "pip", "install", *missing], check=True)
    os.makedirs(os.path.dirname(out_dir), exist_ok=True)
    tmp = out_dir + ".partial"
    _phase("Converting to CTranslate2…")
    subprocess.run([sys.executable, "-c", "from ctranslate2.converters.transformers import main; main()",
                    "--model", source, "--output_dir", tmp, "--quantization", "float16",
                    "--copy_files", "tokenizer.json", "preprocessor_config.json", "--force"], check=True)
    if os.path.isdir(out_dir):
        import shutil
        shutil.rmtree(out_dir)
    os.replace(tmp, out_dir)
    return out_dir


# ---------------------------------------------------------------- install from the app
# The app is otherwise a reader: a model that isn't on disk is refused by start(). This is the one place it
# fetches one, and only because the user pressed Download beside the Model list in the Transcription tab.
_INSTALL = {"key": None, "state": "idle", "phase": "", "done": 0, "total": 0, "error": ""}
_install_lock = threading.Lock()
LIVE_INSTALL = ("downloading", "converting")


def install_view():
    with _install_lock:
        return dict(_INSTALL)


def install(key):
    """Start downloading a model and return the state at once; the caller polls status()["install"].
    Unknown key → ValueError; an install already running → RuntimeError."""
    if key not in MODELS:
        raise ValueError("Unknown model")
    with _install_lock:
        if _INSTALL["state"] in LIVE_INSTALL:
            raise RuntimeError("A model is already being downloaded — wait for that one to finish.")
        if _is_downloaded(MODELS[key]["repo"]):
            return dict(_INSTALL)          # already on disk: nothing to do, and no thread to start
        _INSTALL.update({"key": key, "state": "downloading", "phase": "Preparing…", "done": 0,
                         "total": 0, "error": ""})
    threading.Thread(target=_install_worker, args=(key,), daemon=True).start()
    return install_view()


def _phase(text):
    """Progress text for the UI while an install runs. A no-op for the CLI, which has its own bar."""
    with _install_lock:
        if _INSTALL["state"] in LIVE_INSTALL:
            _INSTALL["phase"] = text


def _install_worker(key):
    m = MODELS[key]
    with _install_lock:
        if _INSTALL["key"] == key:
            _INSTALL["total"] = _remote_size(m.get("source") or _hf_repo(m["repo"]),
                                            None if m.get("source") else CACHE_FILES)
    stop = threading.Event()
    sampler = threading.Thread(target=_sample_install, args=(key, stop), daemon=True)
    sampler.start()
    try:
        download(key)
        state, err = "done", ""
    except Exception as e:
        state, err = "error", f"{type(e).__name__}: {e}"
    finally:
        stop.set()
        sampler.join()
    with _install_lock:
        _INSTALL.update({"state": state, "error": err, "phase": ""})
        if state == "done" and _INSTALL["total"]:
            _INSTALL["done"] = _INSTALL["total"]


def _install_dirs(m):
    """The Hugging Face folders a running install downloads into, for reading its progress off the disk.
    The converted copy under data/models isn't counted: its size has nothing to do with the download's."""
    from huggingface_hub import constants
    dirs = []
    repo = _hf_repo(m["repo"])
    if not os.path.isabs(repo):
        dirs.append(os.path.join(constants.HF_HUB_CACHE, "models--" + repo.replace("/", "--")))
    if m.get("source"):
        dirs.append(os.path.join(constants.HF_HUB_CACHE, "models--" + m["source"].replace("/", "--")))
    return [d for d in dirs if os.path.isdir(d)]


def _sample_install(key, stop):
    """Add up the bytes on disk until the download ends (the CLI's _show_progress prints; this one is for the UI)."""
    m = MODELS[key]
    while not stop.wait(0.6):
        have = 0
        for folder in _install_dirs(m):
            for root, _, files in os.walk(folder):
                for f in files:
                    path = os.path.join(root, f)
                    try:
                        if not os.path.islink(path):
                            have += os.path.getsize(path)
                    except OSError:
                        pass
        with _install_lock:
            if _INSTALL["state"] not in LIVE_INSTALL or _INSTALL["key"] != key:
                return
            _INSTALL["done"] = have


_model_lock = threading.Lock()
_model_key = None
_model = None


def _get_model(key, device_pref="auto", workers=1):
    """Load a model once and keep it on the GPU; a different model replaces it
    (two large models don't fit in VRAM together). device_pref "cpu" skips the GPU.
    workers: tracks it may decode at the same time; with 1 (faster-whisper's default),
    calls from several threads wait for each other, so "Concurrent tracks" needs this."""
    global _model_key, _model
    from faster_whisper import WhisperModel
    import ctranslate2
    gpu = device_pref != "cpu" and ctranslate2.get_cuda_device_count() > 0
    device, compute = ("cuda", "float16") if gpu else ("cpu", "int8")
    with _model_lock:
        if _model_key != (key, device, workers):
            _model, _model_key = None, None     # a failed load must not leave the old key pointing at nothing
            _model = WhisperModel(MODELS[key]["repo"], device=device, compute_type=compute,
                                  num_workers=workers, local_files_only=True)
            _model_key = (key, device, workers)
        return _model, device


def _unload_if_idle():
    """Drop the model when no transcription job is queued or running, giving its VRAM back
    to other GPU apps (LM Studio, games). The next job loads it again (a few seconds)."""
    global _model_key, _model
    with _queue_lock, _model_lock:
        if _model is None or active_job():
            return
        try:
            _model.model.unload_model()     # frees the CTranslate2 weights right away, not at GC
        except Exception:
            pass
        _model, _model_key = None, None
    import gc
    gc.collect()


# ---------------------------------------------------------------- tracks

def _base(name):
    """'01 Track.wav.vtt' / '01 Track.wav.txt' / '01 Track.srt' → '01 track'."""
    name = name.lower()
    while True:
        stem, ext = os.path.splitext(name)
        if ext in SUB_EXTS or ext in AUDIO_EXTS or ext in VIDEO_EXTS or ext == ".txt":
            name = stem
        else:
            return name.strip()


def _sub_lang(stem, sub_name):
    """The language code of a subtitle file that belongs to the audio file `stem` (name without extension):
    "JP" for a plain match (01.srt, 01.wav.srt — drama CDs are Japanese), the code from 01.en.srt / 01.zh-CN.vtt,
    or None when it's another track's subtitle."""
    base = sub_name.lower()
    while os.path.splitext(base)[1] in SUB_EXTS | AUDIO_EXTS | VIDEO_EXTS:
        base = os.path.splitext(base)[0]
    stem = stem.lower()
    if base == stem:
        return "JP"
    if not base.startswith(stem + "."):
        return None
    label = base[len(stem) + 1:].strip()
    key = label.split("-")[0].split("_")[0]
    if key in LANG_CODES:
        return LANG_CODES[key]
    return key.upper() if key.isalpha() and len(key) <= 3 else None


def _loose_key(name):
    """(track number, title) of a file name, ignoring how the number is written and repeated:
    '2. 02 Title.mp3', '02 Title.srt' and '2 - Title.srt' → (2, 'title'). None if there's nothing to go on."""
    m = re.match(r"^((?:\d+\s*[.\-_)]?\s*)*)(.*)$", _base(name))
    nums = re.findall(r"\d+", m.group(1))
    title = re.sub(r"\s+", " ", m.group(2)).strip(" .-_")
    if not nums and not title:
        return None
    return (int(nums[-1]) if nums else None, title)


def _loose_sub(folder, audio_name, audio_by_dir, all_subs):
    """The subtitle in folder whose loose key is the audio file's, when exactly one subtitle and one audio
    file there have that key (so two tracks can never share a subtitle)."""
    key = _loose_key(audio_name)
    if not key or sum(_loose_key(a) == key for a in audio_by_dir.get(folder, [])) != 1:
        return None
    hits = [fn for fn in all_subs.get(folder, []) if _loose_key(fn) == key]
    return hits[0] if len(hits) == 1 else None


def _is_nosfx(path):
    return bool(re.search(r"(no|non|without|w/o)[ _-]?(sfx|se)\b|se\s*(なし|無し)|seなし|効果音なし",
                          path, re.I))


def scan(audio_dir, settings=None):
    """Audio files under audio_dir and whether each already has a transcript."""
    settings = settings or get_settings()
    audio_dir = archives.folder(audio_dir)
    if not audio_dir or not os.path.isdir(audio_dir):
        raise FileNotFoundError(f"Folder not found: {audio_dir}")
    audio, subs, all_subs = [], {}, {}
    for root, dirs, files in os.walk(audio_dir):
        dirs.sort()
        tracks = set(tracks_in(root, files))
        for fn in sorted(files):
            ext = os.path.splitext(fn)[1].lower()
            full = os.path.join(root, fn)
            if fn in tracks:
                audio.append(full)
            elif ext in SUB_EXTS or ext == ".txt":
                subs.setdefault(_base(fn), []).append(full)
                if ext in SUB_EXTS:
                    all_subs.setdefault(root, []).append(fn)
    audio_by_dir = {}
    for path in audio:
        audio_by_dir.setdefault(os.path.dirname(path), []).append(os.path.basename(path))
    tracks = []
    for path in audio:
        rel = os.path.relpath(path, audio_dir)
        # a subtitle belongs to the track if it's in the track's folder or below it (Script\)
        here = os.path.dirname(path) + os.sep
        found = [p for p in subs.get(_base(os.path.basename(path)), []) if p.startswith(here)]
        # both exist after a re-transcribe with "Save next to the audio" switched off: the newer one wins
        keeper = _keeper_path(path, audio_dir)
        if keeper:
            transcript = _sub_rel(keeper, audio_dir)
        else:
            transcript = os.path.relpath(found[0], audio_dir) if found else None
        stem = os.path.splitext(os.path.basename(path))[0]
        if not transcript:
            # a Japanese subtitle under a language tag (01 Track.ja.srt / .jpn.vtt) is the transcript too
            ja = next((fn for fn in all_subs.get(os.path.dirname(path), []) if _sub_lang(stem, fn) == "JP"), None)
            if not ja:
                # or one named a little differently: "2. 02 Title.mp3" with "02 Title.srt"
                ja = _loose_sub(os.path.dirname(path), os.path.basename(path), audio_by_dir, all_subs)
            if ja:
                transcript = os.path.relpath(os.path.join(os.path.dirname(path), ja), audio_dir)
        en_beside, en_stored = _transcript_paths(path, audio_dir, TRANSLATION_EXT)
        translation = None
        if os.path.isfile(en_beside):
            translation = os.path.relpath(en_beside, audio_dir)
        elif os.path.isfile(en_stored):
            translation = _stored_rel(en_stored, audio_dir)
        # every language it has subtitles in: ours (JP, EN) plus any track.<lang>.srt beside it
        langs = {"JP"} if transcript else set()
        if translation:
            langs.add("EN")
        for fn in all_subs.get(os.path.dirname(path), []):
            code = _sub_lang(stem, fn)
            if code:
                langs.add(code)
        langs = sorted(langs, key=lambda c: (c != "JP", c != "EN", c))
        tracks.append({"path": rel, "name": os.path.basename(path), "folder": os.path.dirname(rel),
                       "nosfx": _is_nosfx(rel), "transcript": transcript, "translation": translation,
                       "langs": langs, "alt_mix": False})
    # When a track exists both with and without sound effects (in the file or
    # folder name), the copy we don't prefer is marked so "transcribe missing"
    # skips it.
    groups = {}
    for t in tracks:
        key = re.sub(r"(no|non|without)[ _-]?(sfx|se)\b|se\s*(なし|無し)|効果音なし|\W+", "", _base(t["name"]), flags=re.I)
        groups.setdefault(key, []).append(t)
    for group in groups.values():
        if len({t["nosfx"] for t in group}) == 2:
            for t in group:
                t["alt_mix"] = t["nosfx"] != settings["prefer_nosfx"]
    _mark_format_copies(tracks)
    return tracks


# lossless first: the best copy to hand Whisper when a disc comes as both WAV and MP3
FORMAT_RANK = [".wav", ".flac", ".aiff", ".aif", ".wv", ".ape", ".tta", ".dsf",
               ".m4a", ".m4b", ".aac", ".opus", ".ogg", ".mp3", ".wma", ".mp4", ".m4v"]
_FORMAT_WORD = (r"wav|wave|mp3|flac|alac|aac|m4a|ogg|opus|ape|wv|aiff?|lossless|lossy|hi-?res|cbr|vbr|v0|v2"
                r"|\d{2,3}\s*k(?:bps)?|\d{2}\s*bits?|\d{2,3}(?:\.\d)?\s*khz")
_FORMAT_DIR = re.compile(rf"[\W_]*(?:(?:{_FORMAT_WORD})[\W_]*)+", re.I)
# a format named at the end or start of a longer folder name: "Sheep09_mp3", "Disc 1 (FLAC)", "[WAV] Disc 1"
_FORMAT_TAIL = re.compile(rf"(?:[\W_]+(?:{_FORMAT_WORD}))+[\W_]*$", re.I)
_FORMAT_HEAD = re.compile(rf"^[\W_]*(?:(?:{_FORMAT_WORD})[\W_]+)+", re.I)


def _format_free_folder(folder):
    """'Disc1\\WAV' / 'Disc1\\MP3 320kbps' → 'disc1': drop folder names that only say which format is inside,
    and 'Sheep09_mp3' / 'Sheep09_wav' → 'sheep09': the format word tacked onto a folder name."""
    parts = []
    for p in folder.replace("/", os.sep).split(os.sep):
        if not p or _FORMAT_DIR.fullmatch(p):
            continue
        p = _FORMAT_HEAD.sub("", _FORMAT_TAIL.sub("", p)) or p
        parts.append(p.strip())
    return os.sep.join(parts).lower()


def _mark_format_copies(tracks):
    """The same track in two formats (01.wav + 01.mp3, side by side or in WAV\\ and MP3\\ folders): only one
    copy is transcribed. The rest are marked alt_mix (so "transcribe missing", vocab, summaries… skip them),
    say which copy they follow (format_of), and show that copy's transcript when they have none of their own."""
    groups = {}
    for t in tracks:
        key = (_format_free_folder(t["folder"]), _base(t["name"]), t["nosfx"])
        groups.setdefault(key, []).append(t)
    rank = lambda t: (not t["transcript"], t["alt_mix"],
                      FORMAT_RANK.index(os.path.splitext(t["name"])[1].lower())
                      if os.path.splitext(t["name"])[1].lower() in FORMAT_RANK else len(FORMAT_RANK), t["path"])
    for group in groups.values():
        if len({os.path.splitext(t["name"])[1].lower() for t in group}) < 2:
            continue
        keep = min(group, key=rank)
        for t in group:
            if t is keep:
                continue
            t["alt_mix"] = True
            t["format_of"] = keep["path"]
            if not t["transcript"] and keep["transcript"]:
                t["transcript"], t["langs"] = keep["transcript"], list(keep["langs"])
                if not t["translation"]:
                    t["translation"] = keep["translation"]


_lengths = {}       # (path, size, mtime) -> seconds, so the Transcription tab's refreshes don't reread headers


def track_length(path):
    """A track's length in seconds from its header (mutagen), or None when it can't be read."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime)
    if key not in _lengths:
        try:
            import mutagen
            f = mutagen.File(path)
            # `f is not None`, not `f`: a file without tags is falsy
            length = getattr(getattr(f, "info", None), "length", None) if f is not None else None
            _lengths[key] = round(float(length), 2) if length else None
        except Exception:
            _lengths[key] = None
    return _lengths[key]


def add_lengths(audio_dir, tracks):
    """Fill each scan() track's "duration" (seconds or None)."""
    base = archives.effective(audio_dir)
    for t in tracks:
        t["duration"] = track_length(os.path.join(base, t["path"]))
    return tracks


def _transcript_paths(audio_path, audio_dir, ext=".srt"):
    """Where our .srt (or, with ext=TRANSLATION_EXT, the English .en.srt) for this audio file lives:
    beside it, or in data/transcripts."""
    audio_dir = archives.effective(audio_dir)      # an archive-backed CD is read from its unpacked folder
    stem = os.path.splitext(os.path.basename(audio_path))[0]
    rel = os.path.relpath(os.path.dirname(audio_path), audio_dir)
    return [os.path.join(os.path.dirname(audio_path), stem + ext),
            os.path.join(TRANSCRIPTS_DIR, _dir_key(audio_dir), rel, stem + ext)]


def _dir_key(audio_dir):
    import hashlib
    # Key a CD by the folder its audio is really read from: transcriptions write to the unpacked folder of an
    # archive, so keying on the .zip here would put the variants under a folder no transcription ever writes to.
    audio_dir = archives.effective(audio_dir)
    return hashlib.sha1(os.path.normcase(os.path.abspath(audio_dir)).encode("utf-8")).hexdigest()[:12]


def _keeper_path(audio, audio_dir, ext=".srt"):
    """The file that is this track's keeper, or None. Both exist after a re-transcribe with "Save next to the
    audio" switched off; scan() reads the newer copy, so everything else has to agree on that one."""
    paths = [p for p in _transcript_paths(audio, audio_dir, ext) if os.path.isfile(p)]
    return max(paths, key=os.path.getmtime) if paths else None


def _track_rel(audio_dir, track_rel):
    """A track path that really is inside the CD's audio folder, as the relative path scan() uses.
    The variants API takes it from the browser, so an absolute path or '..' must not escape the folder."""
    base = os.path.abspath(archives.effective(audio_dir))
    full = os.path.abspath(os.path.join(base, str(track_rel or "")))
    try:
        inside = os.path.commonpath([full, base]) == base
    except ValueError:      # another drive
        inside = False
    if not inside or full == base:
        raise ValueError("That track isn't in this CD's audio folder.")
    return os.path.relpath(full, base)


STORE_TAG = "[app data]"      # a transcript path that starts with this folder name is in our store, not the CD's


def _stored_rel(path, audio_dir):
    """How scan() names a file in our store: "01.srt" alone would mean the one beside the audio."""
    return os.path.join(STORE_TAG, os.path.relpath(path, os.path.join(TRANSCRIPTS_DIR, _dir_key(audio_dir))))


def resolve(audio_dir, rel):
    """A path inside audio_dir (or our transcript store for it) — never outside."""
    audio_dir = archives.effective(audio_dir)
    base, store = os.path.abspath(audio_dir), os.path.abspath(os.path.join(TRANSCRIPTS_DIR, _dir_key(audio_dir)))
    roots = (base, store)
    head, _, rest = (rel or "").replace("/", os.sep).partition(os.sep)
    if head == STORE_TAG:
        roots, rel = (store,), rest
    for root in roots:
        full = os.path.abspath(os.path.join(root, rel))
        try:
            inside = os.path.commonpath([full, root]) == root
        except ValueError:      # another drive (path=E:\…): outside, not a server error
            inside = False
        if inside and os.path.isfile(full):
            return full
    return None


# ---------------------------------------------------------------- subtitle variants
# A track keeps one keeper — 01 Track.srt / 01 Track.en.srt — and that is what everything else reads (player,
# Jiten, mining, Anki, the phone, ZIP export). Every run is also kept in the store, under
# data/transcripts/<key>/<rel>/variants/<stem>/, named after the model that made it:
#     kotoba-v2.srt   large-v3.srt   kotoba-v2.en.srt   Qwen3.5-9B.en.srt
# Promoting a variant writes it over the keeper and demotes the keeper it replaces, so no run is ever lost.
# The filename is the model name in full, so a name with a dot in it survives untouched.
INDEX_NAME = "index.json"


def _vdir(audio_dir, track_rel):
    """The folder holding this track's kept runs (always in the store, never beside the audio)."""
    audio = os.path.join(archives.effective(audio_dir), track_rel)
    return os.path.join(TRANSCRIPTS_DIR, _dir_key(audio_dir), os.path.dirname(track_rel), "variants",
                        os.path.splitext(os.path.basename(audio))[0])


def _sub_rel(path, audio_dir):
    """A subtitle path as scan()/resolve() expect it: relative to the audio folder, or "[app data]/…"."""
    store = os.path.abspath(os.path.join(TRANSCRIPTS_DIR, _dir_key(audio_dir)))
    if os.path.abspath(path).startswith(store + os.sep):
        return _stored_rel(path, audio_dir)
    return os.path.relpath(path, archives.effective(audio_dir))


def _read_index(vdir):
    try:
        with open(os.path.join(vdir, INDEX_NAME), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_index(vdir, data):
    """Best effort: the index carries dates and the EN→JP link, never anything a subtitle needs to be read."""
    try:
        os.makedirs(vdir, exist_ok=True)
        tmp = os.path.join(vdir, INDEX_NAME + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, os.path.join(vdir, INDEX_NAME))
    except OSError:
        pass


def _variant_kind(name):
    return "en" if str(name).lower().endswith(".en.srt") else "jp"


def _variant_model(name):
    from_name = str(name)
    return from_name[:-len(".en.srt")] if _variant_kind(from_name) == "en" else from_name[:-len(".srt")]


def _safe_run_label(name):
    """A model label that is safe as a file name: LM Studio ids can contain '/', which would otherwise
    become a folder inside the variants directory instead of one kept run."""
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", str(name or "").strip())
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text[:120] or "unknown"


def _run_name(model, kind):
    """The name a run gets in the variants folder — the same name once the keeper is demoted."""
    model = _safe_run_label(model)
    return f"{model}.en.srt" if kind == "en" else f"{model}.srt"


def _atomic_write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, path)


def _atomic_copy(src, path):
    """Copy a kept run over the keeper as-is: bytes, so an older non-UTF-8 subtitle survives promotion too."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(src, "rb") as r, open(tmp, "wb") as w:
        w.write(r.read())
    os.replace(tmp, path)


def _stamp():
    import datetime
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def _mtime_iso(path):
    import datetime
    try:
        return datetime.datetime.fromtimestamp(os.path.getmtime(path)).replace(microsecond=0).isoformat()
    except OSError:
        return None


def _demote(audio_dir, track_rel, kind, incoming_model=None):
    """Keep the keeper that is about to be replaced: copy it into the variants folder under its model.
    A keeper made by the same model as the run replacing it is not kept — the two would share one file name."""
    import shutil
    ext = TRANSLATION_EXT if kind == "en" else ".srt"
    audio = os.path.join(archives.effective(audio_dir), track_rel)
    keeper = _keeper_path(audio, audio_dir, ext)
    if not keeper:
        return None
    vdir = _vdir(audio_dir, track_rel)
    index = _read_index(vdir)
    model = ((index.get("primary_en" if kind == "en" else "primary_jp") or {}).get("model")) or "unknown"
    if incoming_model and model == incoming_model:
        return None
    os.makedirs(vdir, exist_ok=True)
    name = _run_name(model, kind)
    dest = os.path.join(vdir, name)
    try:
        shutil.copy2(keeper, dest)
    except OSError:
        return None
    runs = index.setdefault("runs", {})
    if name not in runs:
        runs[name] = {"at": _mtime_iso(keeper)}
    _write_index(vdir, index)
    return dest


def save_run(audio_dir, track_rel, kind, model, candidates, text=None, src=None):
    """Save one run as the track's keeper, keeping the one it replaces. `candidates` are the keeper's possible
    paths, best first (beside the audio, then the store); the first writable one wins. Returns that path.
    Pass `text` for a fresh run, or `src` to promote a kept file byte for byte."""
    model = _safe_run_label(model)
    _demote(audio_dir, track_rel, kind, model)
    target = None
    for path in candidates:
        try:
            if src:
                _atomic_copy(src, path)
            else:
                _atomic_write(path, text)
            target = path
            break
        except OSError:
            continue
    if not target:
        raise OSError("Couldn't write the subtitles anywhere")
    vdir = _vdir(audio_dir, track_rel)
    index = _read_index(vdir)
    runs = index.setdefault("runs", {})
    entry = {"at": _stamp()}
    if kind == "en":
        entry["source"] = (index.get("primary_jp") or {}).get("model")
    runs[_run_name(model, kind)] = entry
    index["primary_en" if kind == "en" else "primary_jp"] = dict(entry, model=model)
    _write_index(vdir, index)
    return target


def variants(audio_dir, track_rel):
    """The keeper plus every kept run, newest first: {file, name, model, kind, at, primary, source, stale}.
    `file` is what resolve() accepts; `stale` marks an English run whose Japanese source is no longer the keeper."""
    track_rel = _track_rel(audio_dir, track_rel)
    base = archives.effective(audio_dir)
    audio = os.path.join(base, track_rel)
    vdir = _vdir(audio_dir, track_rel)
    index = _read_index(vdir)
    runs = index.get("runs") or {}
    keeper_jp = index.get("primary_jp") or {}
    out = []
    keepers = {}
    for kind, ext, key in (("jp", ".srt", "primary_jp"), ("en", TRANSLATION_EXT, "primary_en")):
        keeper = _keeper_path(audio, audio_dir, ext)
        if keeper:
            meta = index.get(key) or {}
            source = meta.get("source")
            keepers[kind] = meta.get("model")
            out.append({"file": _sub_rel(keeper, audio_dir), "name": os.path.basename(keeper),
                        "model": meta.get("model"), "kind": kind, "at": meta.get("at") or _mtime_iso(keeper),
                        "primary": True, "source": source,
                        "stale": bool(kind == "en" and source and keeper_jp.get("model") and source != keeper_jp["model"])})
    try:
        names = sorted(os.listdir(vdir))
    except OSError:
        names = []
    for name in names:
        full = os.path.join(vdir, name)
        if not name.lower().endswith(".srt") or not os.path.isfile(full):
            continue
        kind = _variant_kind(name)
        if keepers.get(kind) == _variant_model(name):
            continue          # this same model's earlier run: the keeper is it, and one file per model is kept
        meta = runs.get(name) or {}
        source = meta.get("source")
        out.append({"file": _sub_rel(full, audio_dir), "name": name, "model": _variant_model(name), "kind": kind,
                    "at": meta.get("at") or _mtime_iso(full), "primary": False, "source": source,
                    "stale": bool(kind == "en" and source and keeper_jp.get("model") and source != keeper_jp["model"])})
    # keeper first, then Japanese before English; within each group the newest run first (ISO dates sort as text)
    out.sort(key=lambda v: v.get("at") or "", reverse=True)
    out.sort(key=lambda v: (not v["primary"], v["kind"] != "jp"))
    return out


def _run_path(vdir, name):
    """(path, name) for one kept run in vdir. Only a subtitle run counts: index.json lives there too, and handing
    it to promote would copy JSON over the keeper (or delete would take the run history with it)."""
    name = os.path.basename(str(name or ""))
    if not name.lower().endswith(".srt") or name == INDEX_NAME:
        raise FileNotFoundError("That subtitle isn't kept for this track any more.")
    path = os.path.join(vdir, name)
    if not os.path.isfile(path):
        raise FileNotFoundError("That subtitle isn't kept for this track any more.")
    return path, name


def promote_variant(audio_dir, track_rel, name):
    """Make a kept run the keeper; the keeper it replaces is kept in turn. Returns the keeper path."""
    track_rel = _track_rel(audio_dir, track_rel)
    vdir = _vdir(audio_dir, track_rel)
    src, name = _run_path(vdir, name)
    kind, model = _variant_kind(src), _variant_model(name)
    audio = os.path.join(archives.effective(audio_dir), track_rel)
    candidates = _transcript_paths(audio, audio_dir, TRANSLATION_EXT if kind == "en" else ".srt")
    keeper = _keeper_path(audio, audio_dir, TRANSLATION_EXT if kind == "en" else ".srt")
    if keeper and os.path.abspath(keeper) == os.path.abspath(candidates[0]):
        candidates = [keeper]          # keep it where the keeper already lives, not somewhere new
    return save_run(audio_dir, track_rel, kind, model, candidates, src=src)


def delete_variant(audio_dir, track_rel, name):
    """Remove one kept run (never the keeper). Returns its file name."""
    track_rel = _track_rel(audio_dir, track_rel)
    vdir = _vdir(audio_dir, track_rel)
    path, name = _run_path(vdir, name)
    os.remove(path)
    index = _read_index(vdir)
    (index.get("runs") or {}).pop(name, None)
    _write_index(vdir, index)
    return name


# ---------------------------------------------------------------- subtitles

def _ts(sec, sep=","):
    ms = int(round(max(sec, 0) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02}{sep}{ms:03}"


def to_srt(segments):
    return "\n".join(f"{i}\n{_ts(s['start'])} --> {_ts(s['end'])}\n{s['text']}\n"
                     for i, s in enumerate(segments, 1))


def delete_transcript(audio_dir, track_rel):
    """Send a track's Japanese transcript to the Recycle Bin: our .srt beside the audio and in the store (else the
    older copy would show up instead), its word timings and its .srt.bak, or the subtitle file the track was
    matched to. The English translation is left alone. Returns the files removed."""
    base = archives.effective(audio_dir)
    audio = os.path.abspath(os.path.join(base, track_rel))
    if os.path.commonpath([audio, os.path.abspath(base)]) != os.path.abspath(base) or not os.path.isfile(audio):
        raise FileNotFoundError("That track isn't in the folder any more.")
    t = next((x for x in scan(audio_dir) if x["path"] == os.path.relpath(audio, base)), None)
    if t and t.get("format_of") and t["transcript"]:
        raise ValueError("This copy shows the transcript of another format of the same track; delete it there.")
    files = [p for p in _transcript_paths(audio, base) if os.path.isfile(p)]
    if not files and t and t["transcript"]:
        found = resolve(audio_dir, t["transcript"])      # a subtitle that came with the CD (01.ja.srt)
        if found:
            files.append(found)
    if not files:
        raise ValueError("This track has no transcript.")
    stored = _transcript_paths(audio, base)[1]
    files += [p for p in (*(f + ".bak" for f in files), os.path.splitext(stored)[0] + ".words.json",
                                         os.path.splitext(stored)[0] + ".review.json")
              if os.path.isfile(p)]
    # the kept Japanese runs go with it, or they'd be left behind with no keeper and no way to reach them.
    # The English runs and the index stay: the translation is kept, and it still says which Japanese run it
    # came from (the index would otherwise claim a primary_jp that no longer exists).
    vdir = _vdir(audio_dir, os.path.relpath(audio, base))
    if os.path.isdir(vdir):
        files += [os.path.join(vdir, n) for n in sorted(os.listdir(vdir))
                  if os.path.isfile(os.path.join(vdir, n)) and n.lower().endswith(".srt")
                  and not n.lower().endswith(TRANSLATION_EXT)]
        index = _read_index(vdir)
        runs = index.get("runs") or {}
        if index.get("primary_jp") or any(_variant_kind(n) == "jp" for n in runs):
            index.pop("primary_jp", None)
            index["runs"] = {n: v for n, v in runs.items() if _variant_kind(n) != "jp"}
            _write_index(vdir, index)
    from core.collection import _to_recycle_bin
    if not _to_recycle_bin(files):
        for p in files:                 # not Windows (or the Recycle Bin refused): delete outright
            if os.path.exists(p):
                os.remove(p)
    return [os.path.basename(p) for p in files]


def save_subtitles(path, segments):
    """Write hand-edited cues back to an .srt (Compare SRTs). The first edit keeps the original as .srt.bak;
    a cue left empty is dropped. Returns the cues as saved."""
    if os.path.splitext(path)[1].lower() != ".srt":
        raise ValueError("Only .srt subtitles can be edited here.")
    cues = []
    for s in segments or []:
        text = "\n".join(l.rstrip() for l in str(s.get("text") or "").replace("\r", "").strip().split("\n") if l.strip())
        try:
            start, end = float(s["start"]), float(s["end"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Every cue needs a start and end time.")
        if text:
            cues.append({"start": max(start, 0), "end": max(end, start), "text": text})
    if not cues:
        raise ValueError("That would leave the subtitle empty.")
    bak = path + ".bak"
    if not os.path.exists(bak):
        import shutil
        shutil.copy2(path, bak)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(to_srt(cues))
    os.replace(tmp, path)
    return cues


_TIME = r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})"


def read_subtitles(path):
    """Parse .srt / .vtt / .lrc / .ass into [{start, end, text}] (best effort)."""
    from audio.player import decode
    with open(path, "rb") as f:
        text = decode(f.read())         # UTF-8, UTF-16 or Shift-JIS (older Japanese subs)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".ass", ".ssa"):
        return _read_ass(text)

    def sec(m, off=0):
        h, mi, s, frac = m.group(1 + off), m.group(2 + off), m.group(3 + off), m.group(4 + off)
        return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(frac.ljust(3, "0")[:3]) / 1000

    out = []
    if ext == ".lrc":
        for line in text.splitlines():
            m = re.match(r"\[(\d+):(\d{2})[.:](\d{1,3})\](.*)", line)
            if m and m.group(4).strip():
                out.append({"start": int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3).ljust(3, "0")[:3]) / 1000,
                            "end": None, "text": m.group(4).strip()})
        for a, b in zip(out, out[1:]):
            a["end"] = b["start"]
        return out
    if ext not in (".srt", ".vtt"):
        return [{"start": None, "end": None, "text": l.strip()} for l in text.splitlines() if l.strip()]
    for block in re.split(r"\n\s*\n", text.replace("\r", "")):
        m = re.search(_TIME + r"\s*-->\s*" + _TIME, block)
        if not m:
            continue
        body = block[m.end():].strip()
        body = re.sub(r"<[^>]+>", "", body)
        if body:
            out.append({"start": sec(m), "end": sec(m, 4), "text": body})
    return out


def _read_ass(text):
    """ASS / SSA "Dialogue:" lines; the header, styles and {\\override} tags aren't text."""
    fields, out = None, []
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        key = key.strip().lower()
        if key == "format" and fields is None and "text" in rest.lower():
            fields = [f.strip().lower() for f in rest.split(",")]
        elif key == "dialogue":
            names = fields or ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]
            parts = rest.split(",", len(names) - 1)
            if len(parts) < len(names):
                continue
            row = dict(zip(names, parts))
            start, end = _ass_time(row.get("start")), _ass_time(row.get("end"))
            body = re.sub(r"\{[^}]*\}", "", row.get("text", "")).replace("\\N", "\n").replace("\\n", "\n").strip()
            if body and start is not None:
                out.append({"start": start, "end": end, "text": body})
    out.sort(key=lambda s: s["start"])
    return out


def _ass_time(t):
    m = re.fullmatch(r"\s*(\d+):(\d{2}):(\d{2})[.,](\d{1,3})\s*", t or "")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4).ljust(3, "0")) / 1000 \
        if m else None


# ---------------------------------------------------------------- decoding

def _hotwords(cd):
    # names only, never the raw shop title: Whisper echoes a hotword string like
    # 「…」VOL.4 ソナタ CV.KENN★特典付 back as a "line" over quiet dialogue
    from audio import whisper_prompt
    parts = [n for n, src in whisper_prompt.gather(cd) if src != "voice actor"]
    parts += [va.get("character") for va in cd.get("voice_actors") or []]
    parts += [line.replace("＝", "=").partition("=")[0] for line in (cd.get("glossary") or "").splitlines() if "=" in line]
    seen, out = set(), []
    for p in parts:
        p = (p or "").strip()
        if p and not p.isascii() and p not in seen:
            seen.add(p)
            out.append(p)
    # hotwords go into every 30 s window's 448-token prompt; keep them short
    return "、".join(out)[:128] or None


PROMPT_TOKENS = 120     # of the 223 a prompt may use: leaves the decoder room for a full 30 s window


def draft_prompt(cd, online=True):
    """Search the CD's metadata (and VNDB, for a game tokuten) for names → {prompt, names, pronouns, thin}."""
    from audio import whisper_prompt
    cast, terms = [], []
    if online:
        try:
            from meta import tokuten, vndb
            for vid in tokuten.vndb_ids_for_cd(cd["id"]):
                got = vndb.info(vid)
                for c in got["characters"]:
                    cast.append(c.get("original") or "")
                    cast += c.get("aliases") or []
                    cast += [v.get("original") or "" for v in c.get("voices") or []]
                terms += whisper_prompt.story_terms((got.get("story") or {}).get("description"))
        except Exception:
            pass                 # offline / no tokuten: the library's own metadata still drafts a prompt
    out = whisper_prompt.draft(cd, cast, terms)
    try:
        from meta import tokuten
        out["vndb"] = bool(tokuten.vndb_ids_for_cd(cd["id"]))
    except Exception:
        out["vndb"] = False
    return out


def prompt_for(cd, override=None):
    """The prompt a run uses: the one typed for this run, else the CD's saved one, else a fresh draft."""
    for p in (override, cd.get("whisper_prompt")):
        if p is not None and str(p).strip():
            return str(p).strip()
    # a game tokuten's VNDB cast and story: from the disk cache, or fetched once (a failed lookup just skips it)
    return draft_prompt(cd, online=True)["prompt"] or None


def fit_prompt(model, text, limit=PROMPT_TOKENS):
    """Cut the prompt at a 、/。 so it stays under `limit` tokens; an over-long one eats the decode budget."""
    if not text:
        return None
    tok = getattr(model, "hf_tokenizer", None)
    if tok is None:
        return text[:128]
    while text and len(tok.encode(" " + text).ids) > limit:
        cut = max(text.rfind("、", 0, len(text) - 1), text.rfind("。", 0, len(text) - 1))
        text = text[:cut] + "。" if cut > 0 else text[:len(text) * 3 // 4]
    return text or None


LINE_CHARS = 32         # a subtitle longer than this is split at its sentence ends
# a sentence end, or the space Whisper leaves between two unpunctuated Japanese sentences
SENTENCE_END = re.compile(r"(?<=[。？！?!…])(?![。？！?!…」』）)])\s*|(?<=[぀-ヿ一-鿿])[ 　]+(?=[぀-ヿ一-鿿「『])")


def split_long(segs, limit=LINE_CHARS):
    """Cut over-long lines at their sentence ends, so a punctuated run doesn't make 120-character subtitles.

    Sentences (and, for a sentence still too long, its clauses at 、) are joined back up to `limit` characters,
    so short replies stay together (見てろ。はっ、二度も…).
    Timing comes from the word timestamps when there are any, else is shared out by character count."""
    out = []
    for seg in segs:
        text = seg["text"]
        if len(text) <= limit:
            out.append(seg)
            continue
        parts = []
        for p in SENTENCE_END.split(text):
            if p and p.strip():
                # a sentence that is still too long on its own is cut at its commas too
                parts += [q for q in re.split(r"(?<=、)", p) if q] if len(p) > limit else [p]
        lines = []
        for p in parts:
            # sentences Whisper only parted with a space keep it when joined back up
            gap = "" if not lines or re.search(r"[。？！?!…、」』）)]$", lines[-1]) else " "
            if lines and len(lines[-1]) + len(gap) + len(p) <= limit:
                lines[-1] += gap + p
            else:
                lines.append(p)
        if len(lines) < 2:
            out.append(seg)
            continue
        words = seg.get("words") or []
        total, pos, start = len(text), 0, seg["start"]
        for i, line in enumerate(lines):
            pos += len(line)
            last = i == len(lines) - 1
            if last:
                end = seg["end"]
            elif words:
                # the end of the last word that finishes inside this line
                acc, end = 0, start
                for w in words:
                    acc += len(w["w"].strip())
                    if acc > len(re.sub(r"\s", "", text[:pos])):
                        break
                    end = w["e"]
            else:
                end = seg["start"] + (seg["end"] - seg["start"]) * pos / total
            end = max(round(end, 3), start)
            piece = {"start": start, "end": end, "text": line.strip()}
            if words:
                piece["words"] = [w for w in words if start <= w["s"] < end or (last and w["s"] >= start)]
            out.append(piece)
            start = end
    return out


def _norm(text):
    return re.sub(r"[^\w぀-ヿ一-鿿]", "", text).lower()


SILENCE_GAP = 2.0       # a pause this long (s) on both sides makes a doubtfully-heard line "quiet", so it is marked as such
DOUBT_P = 0.2           # a line whose words average below this is a hallucination (a prompt echo scores ~0.03)
REVIEW_P = 0.5          # …below this it is kept but marked for review (mumbled real lines score 0.35-0.5)
# what Whisper writes on quiet audio because it learned Japanese from YouTube subtitles
JUNK = re.compile(r"ご視聴(いただき|頂き)?(まして)?(ありがとう|有難う)|チャンネル登録|高評価|字幕(作成|提供|制作|：|:)|"
                  r"(提供|翻訳|作成)\s*[:：]|amara\.org|^[\s♪～〜・…\-()（）音楽]*$", re.I)
# A video's end card is a whole bracketed line with a channel's words in it: 【はじめしゃちょーエンディング】.
# A sound caption (【水の音】) or the drama's own 【オープニング】 has none of these, so it is left alone.
VIDEO_CARD = re.compile(r"^【[^】]*(?:はじめしゃちょー|ご視聴|チャンネル|高評価|概要欄|再生リスト)[^】]*】$", re.I)


def is_junk_line(text):
    """Non-speech that Whisper writes as a line: video credits, an end card, or a pure music note."""
    text = str(text or "").strip()
    return bool(JUNK.search(text) or VIDEO_CARD.match(text))


def supports_words(key):
    """Can this model align words? A distilled model (kotoba) can't: it has no alignment heads, and asking
    faster-whisper for word timestamps takes the whole process down with an access violation."""
    return bool(MODELS.get(key, {}).get("words", True))


def _wants_words(settings):
    """Word timings: asked for, or needed by the silence guard and the confidence check — never on a model
    that can't do them."""
    if not supports_words(settings.get("model")):
        return False
    return settings["word_timestamps"] or settings.get("guards", True)


def _seg(s, settings, offset=0.0):
    seg = {"start": round(offset + s.start, 3), "end": round(offset + s.end, 3), "text": s.text.strip()}
    if _wants_words(settings) and s.words:
        seg["words"] = [{"w": w.word, "s": round(offset + w.start, 3), "e": round(offset + w.end, 3),
                         "p": round(w.probability, 3)} for w in s.words]
    return seg


def _conf(seg):
    """Mean word probability of a line, or None without word timings."""
    ps = [w["p"] for w in seg.get("words") or [] if "p" in w]
    return sum(ps) / len(ps) if ps else None


def _decode(model, audio, settings, hotwords, on_progress, should_stop):
    from faster_whisper import BatchedInferencePipeline
    m = MODELS[settings["model"]]
    kw = dict(language="ja", task="transcribe", beam_size=settings["beam_size"],
              vad_filter=settings["vad_filter"], word_timestamps=_wants_words(settings),
              condition_on_previous_text=settings["condition_on_previous_text"], hotwords=hotwords)
    # no hallucination_silence_threshold: it skips a segment before we can see it, and a quiet line
    # flanked by pauses reads exactly like an invented one (measured: it deleted a real line at 5:07
    # of 幽幻ロマンチカ 01). The guards run over the decoded lines instead, where they can flag.
    if m.get("chunk_length"):
        kw["chunk_length"] = m["chunk_length"]
    if settings["batch_size"] > 1 and settings["vad_filter"]:
        # keep timestamp tokens, or each VAD chunk collapses into one 30 s line
        gen, info = BatchedInferencePipeline(model=model).transcribe(
            audio, batch_size=settings["batch_size"], without_timestamps=False, **kw)
    else:
        gen, info = model.transcribe(audio, **kw)
    segs = []
    for s in gen:
        if should_stop():
            raise InterruptedError
        text = s.text.strip()
        # Whisper loops on silence: drop a line identical to the one before it
        if text and not (segs and _norm(segs[-1]["text"]) == _norm(text)):
            segs.append(_seg(s, settings))
        if info.duration:
            on_progress(min(s.end / info.duration, 0.99))
    return segs, info


def _stopped_early(segs, info):
    """Did the decode end long before the audio did? A prompt the model swallows can do that, and the result
    looks like a finished transcript of one line. The last quarter is given up as outro music or silence."""
    if not segs or info is None or not getattr(info, "duration", None):
        return False
    gap = info.duration - segs[-1]["end"]
    return gap > max(30.0, info.duration * 0.25)


def _echo_sources(cd, prompts):
    srcs = [cd.get(k) for k in ("title_jp", "title", "series_jp")] + list(prompts)
    return [n for n in (_norm(s or "") for s in srcs) if n]


def _is_echo(text, sources):
    """A line that is mostly a copy of the prompt / hotwords / CD title: Whisper writing its prompt back
    (VOL.4 ソナタ CV.KENN★特典付き) instead of the speech under it."""
    from difflib import SequenceMatcher
    n = _norm(text)
    if len(n) < 5:
        return False
    for s in sources:
        m = SequenceMatcher(None, n, s, autojunk=False).find_longest_match(0, len(n), 0, len(s))
        if m.size >= 5 and m.size >= len(n) * 0.7:
            return True
    return False


def _suspect(seg, sources, guards=True):
    """Why a line looks invented: "echo" (copies the prompt / title), "junk" (YouTube credits), "doubt" (its
    words average under DOUBT_P), or None."""
    if _is_echo(seg["text"], sources):
        return "echo"
    if guards and is_junk_line(seg["text"]):
        return "junk"
    p = _conf(seg)
    if guards and p is not None and p < DOUBT_P:
        return "doubt"
    return None


def _keep(seg, why):
    """What survives when the second pass cannot hear a suspect line. A doubtful line is real dialogue
    the model was unsure of, so it stays (and gets marked); credits and prompt echoes are not speech."""
    return [seg] if why == "doubt" else []


def _flags(segs, gap=None):
    """Lines worth a second look: [{start, end, text, p, why}], for Compare SRTs and the review file.
    "quiet" is the class the old silence guard used to delete — a barely-heard line alone between two
    pauses. It is kept and marked now, so a loss like that shows up as a question instead of a gap."""
    gap = SILENCE_GAP if gap is None else gap
    out = []
    for i, seg in enumerate(segs):
        p = _conf(seg)
        if p is None or p >= REVIEW_P:
            continue
        before = seg["start"] - (segs[i - 1]["end"] if i else 0.0)
        after = (segs[i + 1]["start"] if i + 1 < len(segs) else seg["end"] + gap + 1) - seg["end"]
        out.append({"start": seg["start"], "end": seg["end"], "text": seg["text"], "p": round(p, 2),
                    "why": "quiet" if before > gap and after > gap else "doubt"})
    return out


def _recheck(model, audio, settings, segs, sources, should_stop):
    """Transcribe each suspect line's span again with no prompt, so the real dialogue replaces it.
    What still comes out as credits or near-zero confidence is dropped; a line the second pass cannot
    hear keeps its first text, because a whispered line is what a hallucination looks like too."""
    guards = settings.get("guards", True)
    if not any(_suspect(s, sources, guards) for s in segs):
        return segs
    sr, out = 16000, []
    for i, seg in enumerate(segs):
        why = _suspect(seg, sources, guards)
        if not why:
            out.append(seg)
            continue
        if should_stop():
            raise InterruptedError
        # pad up to the neighbours so a clipped word at either edge still decodes
        lo = max(seg["start"] - 0.3, segs[i - 1]["end"] if i else 0.0)
        hi = min(seg["end"] + 0.3, segs[i + 1]["start"] if i + 1 < len(segs) else len(audio) / sr)
        clip = audio[int(lo * sr):int(hi * sr)]
        if len(clip) < sr // 4:
            out.extend(_keep(seg, why))
            continue
        kw = dict(language="ja", task="transcribe", beam_size=settings["beam_size"], vad_filter=settings["vad_filter"],
                  word_timestamps=_wants_words(settings), condition_on_previous_text=False)
        gen, _ = model.transcribe(clip, **kw)
        got = []
        for s in gen:
            new = _seg(s, settings, lo)
            # no prompt this time, so a title that comes out again was really said (free talks do)
            if not new["text"] or re.search(r"★|特典付", new["text"]):
                continue
            if guards and (is_junk_line(new["text"]) or (_conf(new) is not None and _conf(new) < DOUBT_P)):
                continue
            got.append(new)
        out.extend(got or _keep(seg, why))
    return out


def _review_path(audio_path, audio_dir):
    stem = os.path.splitext(_transcript_paths(audio_path, audio_dir)[1])[0]
    return stem + ".review.json"


def read_review(audio_dir, track_rel):
    """The lines of a track's last transcription Whisper was unsure of: [{start, end, text, p}]."""
    base = archives.effective(audio_dir)
    try:
        with open(_review_path(os.path.join(base, track_rel), base), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def load_audio(path):
    """Decode any audio file to 16 kHz mono float32, as Whisper expects.

    Done here rather than by faster-whisper: its loader passes an argument
    newer PyAV versions dropped, and an open file handle sidesteps problems
    with Japanese file names. A file that hides another container behind an
    ID3 tag (see audio.containers) is decoded from that instead."""
    try:
        return _pcm(path)
    except ValueError as e:
        with containers.unwrap(path) as src:
            if src != path:
                try:
                    return _pcm(src)
                except ValueError:
                    pass
        raise ValueError(f"Couldn't decode the audio in {os.path.basename(path)}: the file is damaged, or it "
                         f"holds a format its name doesn't say.") from e


def _pcm(path):
    import av
    import numpy as np
    chunks = []
    resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
    with open(path, "rb") as f, av.open(f, mode="r") as container:
        stream = container.streams.audio[0]
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
        for out in resampler.resample(None):
            chunks.append(out.to_ndarray().reshape(-1))
    if not chunks:
        raise ValueError("No audio in this file")
    return np.concatenate(chunks).astype(np.float32) / 32768.0


def transcribe_file(cd, audio_path, audio_dir, settings, on_progress=lambda f: None, should_stop=lambda: False,
                    prompt=None):
    model, device = _get_model(settings["model"], settings["device"], settings["concurrency"])
    audio = load_audio(audio_path)
    # passed as hotwords, not initial_prompt: faster-whisper repeats hotwords before every 30 s window, while an
    # initial prompt only reaches the first one when condition_on_previous_text is off (the default here)
    hot = fit_prompt(model, prompt if prompt is not None else prompt_for(cd)) if settings["hotwords"] else None
    t0 = time.time()
    tries = [hot] + ([_hotwords(cd), None] if hot else [])
    cut_short = False
    segs = info = None
    for i, h in enumerate(tries):
        try:
            segs, info = _decode(model, audio, settings, h, on_progress, should_stop)
        except ValueError as e:
            # an over-long prompt can still eat the whole decode budget: fall back to the bare names, then none
            if i == len(tries) - 1 or "maximum decoding length" not in str(e).lower():
                raise
            continue
        if _stopped_early(segs, info):
            # A prompt the model swallows can end the decode after the first window (seen with kotoba-whisper
            # and a drafted hotwords line: one cue at 7.6 s of a 3-minute track). Try the next prompt, and if
            # even no prompt at all reads like this, say so instead of handing back a one-line transcript.
            cut_short = True
            continue
        cut_short = False
        break
    segs = _recheck(model, audio, settings, segs, _echo_sources(cd, [x for x in tries if x]), should_stop)
    segs = split_long(segs)
    # lines Whisper was unsure of, for Compare SRTs to mark ("quiet" = the barely-heard line the old
    # silence guard used to drop)
    review = _flags(segs)
    rpath = _review_path(audio_path, audio_dir)
    os.makedirs(os.path.dirname(rpath), exist_ok=True)
    with open(rpath, "w", encoding="utf-8") as f:
        json.dump(review, f, ensure_ascii=False)
    srt = to_srt(segs)
    targets = _transcript_paths(audio_path, audio_dir)
    if not settings["next_to_audio"]:
        targets = targets[1:]
    # the run becomes the keeper and the one it replaces is kept, so two models can be compared afterwards
    target = save_run(audio_dir, os.path.relpath(audio_path, audio_dir), "jp", settings["model"], targets, text=srt)
    if settings["word_timestamps"] and supports_words(settings["model"]):
        words = os.path.join(TRANSCRIPTS_DIR, _dir_key(audio_dir),
                             os.path.relpath(os.path.splitext(audio_path)[0], audio_dir) + ".words.json")
        os.makedirs(os.path.dirname(words), exist_ok=True)
        with open(words, "w", encoding="utf-8") as f:
            json.dump(segs, f, ensure_ascii=False)
    return {"segments": len(segs), "seconds": round(time.time() - t0, 1), "audio_seconds": round(info.duration, 1),
            "device": device, "transcript": target,
            "warning": ("Whisper stopped after %.0f s of %.0f s even with no prompt — the track may be cut "
                        "short, or mostly music." % (segs[-1]["end"], info.duration)) if cut_short else None}


# ---------------------------------------------------------------- jobs

def _persist(job_id, entry=None):
    """Save (entry) or forget (None) one unfinished job. Written atomically, so a crash mid-write
    can't corrupt the list."""
    with _persist_lock:
        try:
            with open(JOBS_PATH, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = {}
        if entry is None:
            if data.pop(job_id, None) is None:
                return
        else:
            data[job_id] = entry
        try:
            os.makedirs(db.DATA_DIR, exist_ok=True)
            tmp = JOBS_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, JOBS_PATH)
        except OSError:
            pass


def resume_interrupted():
    """Call once at start-up: re-queue every job that was queued or running when the app stopped.
    Tracks finished before the stop already have their transcript and are skipped; the track that
    was mid-decode starts again from its beginning (a partial decode can't be continued)."""
    try:
        with open(JOBS_PATH, encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return []
    resumed = []
    for old_id, e in saved.items():
        _persist(old_id, None)
        try:
            cd = db.get_cd(e["cd_id"])
            if not cd or not cd.get("audio_dir"):
                continue
            audio_dir = archives.folder(cd["audio_dir"], unpack=True)
            have = {t["path"] for t in scan(audio_dir, get_settings()) if t["transcript"]}
            # a forced run ("Re-transcribe all") must redo tracks that already had an old transcript, so it
            # resumes every remaining path; a gap-filling run skips the ones finished before the stop.
            remaining = list(e["remaining"]) if e.get("force") else [p for p in e["remaining"] if p not in have]
            if remaining:
                resumed.append(start(cd, remaining, e.get("settings"), e.get("prompt"), force=bool(e.get("force"))))
        except Exception as ex:
            print(f"  Couldn't resume transcription of {e.get('title')}: {ex}")
    return resumed


def active_job(cd_id=None):
    return next((j for j in _jobs.values() if j.get("state") in ("queued", "running")
                 and (cd_id is None or j.get("cd_id") == cd_id)), None)


def latest_job(cd_id):
    return next((j for j in reversed(list(_jobs.values())) if j.get("cd_id") == cd_id), None)


def get_job(job_id):
    return _jobs.get(job_id)


def jobs(limit=12):
    """Every queued/running job first, then the most recent finished ones."""
    live = [j for j in _jobs.values() if j["state"] in ("queued", "running")]
    done = [j for j in reversed(list(_jobs.values())) if j["state"] not in ("queued", "running")]
    return live + done[:limit]


def overview(cds):
    """Per-CD track / transcript counts for every CD with a linked audio folder."""
    out = {}
    settings = get_settings()
    for cd in cds:
        if not cd.get("audio_dir"):
            continue
        try:
            tracks = scan(cd["audio_dir"], settings)
        except FileNotFoundError:
            out[cd["id"]] = {"tracks": 0, "done": 0, "missing": 0, "translated": 0, "error": "Folder not found"}
            continue
        wanted = [t for t in tracks if not t["alt_mix"]]
        done = sum(1 for t in wanted if t["transcript"])
        translated = sum(1 for t in wanted if any(c != "JP" for c in t["langs"]))     # SRT-T: subtitles in another language
        out[cd["id"]] = {"tracks": len(wanted), "done": done, "missing": len(wanted) - done, "translated": translated,
                         "error": None}
    return out


def start(cd, paths=None, overrides=None, prompt=None, force=False):
    """Transcribe the given tracks (relative paths), or every track without a
    transcript. `force` queues every track again, transcript or not (the Library's
    "Re-transcribe all"). Up to `concurrency` tracks decode at once (default 1), across all jobs."""
    from audio import proofread
    if proofread.active_job(cd.get("id")):
        raise RuntimeError("This CD's Japanese subtitles are being proofread — wait for that to finish.")
    audio_dir = archives.folder(cd.get("audio_dir"), unpack=True)
    settings = get_settings()
    settings.update({k: v for k, v in (overrides or {}).items() if k in DEFAULTS})
    if settings["model"] not in MODELS:
        raise ValueError("Unknown model")
    if not is_installed(settings["model"]):
        raise ValueError(f"{MODELS[settings['model']]['name']} isn't installed. Press Download beside the "
                         "Model list in the Transcription tab, then try again "
                         "(or run install-whisper.bat in the bats\\install folder).")
    prompt = prompt_for(cd, prompt) if settings["hotwords"] else None
    tracks = scan(audio_dir, settings)
    if paths:
        wanted = set(paths)
        # picking both the WAV and the MP3 of a track still transcribes it once
        todo = [t["path"] for t in tracks if t["path"] in wanted and t.get("format_of") not in wanted]
    else:
        todo = [t["path"] for t in tracks if (force or not t["transcript"]) and not t["alt_mix"]]
    if not todo:
        raise ValueError("Those tracks aren't in the folder any more — reopen the CD." if paths
                         else "Every track already has a transcript.")
    with _queue_lock:
        if active_job(cd["id"]):
            raise RuntimeError("This CD is already being transcribed.")
        job = {"id": uuid.uuid4().hex[:12], "kind": "transcribe", "cd_id": cd["id"], "title": cd["title"],
               "state": "queued", "model": settings["model"], "total": len(todo), "done": 0, "track": None,
               "track_progress": 0, "results": [], "error": None, "cancel": False, "started": time.time(),
               "prompt": prompt}
        _jobs[job["id"]] = job
    job["_remaining"] = list(todo)

    def save():
        # "force" here means "redo even if a transcript exists": a forced all-tracks run, or an explicit
        # re-transcribe of chosen tracks (paths). Without it a resumed job would skip the very tracks it was
        # asked to redo, because they still have the old transcript.
        _persist(job["id"], {"cd_id": cd["id"], "title": cd["title"], "remaining": list(job["_remaining"]),
                             "settings": settings, "prompt": prompt, "force": bool(force or paths)})
    save()

    def run():
        # stays "queued" until a track gets a slot: with another CD decoding, the tab says it's waiting
        pending = list(reversed(todo))          # workers pop from the end, so tracks start in order
        active = {}                             # track -> progress, for the ones decoding right now
        lock = threading.Lock()

        def show():
            first = next(iter(active), None)
            job.update(track=first, track_progress=active.get(first, 0))

        def worker():
            while not job["cancel"]:
                with lock:
                    if not pending:
                        return
                    rel = pending.pop()
                if not _slots.acquire(lambda: job["cancel"]):
                    return
                try:
                    if job["cancel"]:
                        return
                    with lock:
                        job["state"] = "running"
                        active[rel] = 0
                        show()

                    def progress(f, rel=rel):
                        with lock:
                            active[rel] = round(f, 3)
                            show()
                    try:
                        res = transcribe_file(cd, os.path.join(audio_dir, rel), audio_dir, settings,
                                              on_progress=progress, should_stop=lambda: job["cancel"],
                                              prompt=prompt or "")
                        result = {"path": rel, "ok": True, **res}
                    except InterruptedError:
                        return
                    except Exception as e:
                        result = {"path": rel, "ok": False, "error": f"{type(e).__name__}: {e}"}
                    with lock:
                        job["results"].append(result)
                        job["done"] += 1
                        if rel in job["_remaining"]:
                            job["_remaining"].remove(rel)
                    save()
                finally:
                    with lock:
                        active.pop(rel, None)
                        show()
                    _slots.release()

        try:
            job["phase"] = f"Loading {MODELS[settings['model']]['name']}…"
            _get_model(settings["model"], settings["device"], settings["concurrency"])
            job["phase"] = None
            # as many workers as the cap allows at most; the shared slots keep the total across jobs in check
            threads = [threading.Thread(target=worker, daemon=True) for _ in range(min(MAX_CONCURRENCY, len(todo)))]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            job["state"] = "cancelled" if job["cancel"] else "done"
            if job["state"] == "done":
                from audio import jiten         # rate the new transcripts against the user's known words
                jiten.after_transcribe(cd["id"])
        except Exception as e:
            job.update(state="error", error=f"{type(e).__name__}: {e}")
        finally:
            job.update(track=None, phase=None, finished=time.time())
            _persist(job["id"], None)       # finished, failed or cancelled on purpose: nothing to resume
            if get_settings()["free_gpu"]:
                _unload_if_idle()

    threading.Thread(target=run, daemon=True).start()
    return job


# ---------------------------------------------------------------- install

def _install_menu(argv):
    """python -m audio.transcribe                  ask about each model (default: no)
    python -m audio.transcribe large-v2 kotoba-v2  download just these
    python -m audio.transcribe --list              show what's installed"""
    wanted = [a for a in argv if not a.startswith("-")]
    bad = [a for a in wanted if a not in MODELS]
    if bad:
        print("Unknown model(s):", ", ".join(bad), "- choose from", ", ".join(MODELS))
        return 2
    print("Whisper models (none are installed by default):")
    for key, m in MODELS.items():
        print(f"  {key:10} {m['name']:22} {m['size']:8} {'installed' if is_installed(key) else '-'}")
    if "--list" in argv:
        return 0
    if not wanted:
        print()
        for key, m in MODELS.items():
            if is_installed(key):
                continue
            try:
                ans = input(f"Download {m['name']} ({m['size']})? [y/N] ").strip().lower()
            except EOFError:
                ans = ""
            if ans in ("y", "yes"):
                wanted.append(key)
    if not wanted:
        print("Nothing to download. Run install-whisper.bat again any time to add a model.")
        return 0
    for key in wanted:
        if is_installed(key):
            print(f"{MODELS[key]['name']} is already installed.")
            continue
        print(f"Downloading {MODELS[key]['name']} ({MODELS[key]['size']})...", flush=True)
        try:
            download(key)
        except Exception as e:
            print(f"  failed: {type(e).__name__}: {e}")
            return 1
        print("  done.")
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(_install_menu(sys.argv[1:]))
