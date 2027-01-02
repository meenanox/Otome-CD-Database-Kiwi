"""Main Collection's "Keep files zipped (readable by the app)" mode.

The archive stays where it is. Its covers, subtitles and track list are available without a full
unpack; only the track being used gets a temporary, byte-for-byte copy. Generated subtitles go to
the app's transcript store, not into the disposable view."""
import io
import os
import sys
import tempfile
import time
import wave
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

d = tempfile.mkdtemp()
from core import db

db.DATA_DIR, db.COVERS_DIR = d, os.path.join(d, "covers")
db.DB_PATH = os.path.join(d, "c.db")
os.makedirs(db.COVERS_DIR)

from core import collection
from scanning import archives
from audio import transcribe
from PIL import Image


def wav_bytes():
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x01\x02" * 800)
    return buf.getvalue()


def jpg_bytes():
    buf = io.BytesIO()
    Image.effect_noise((500, 500), 80).convert("RGB").save(buf, "JPEG")
    return buf.getvalue()


AUDIO = wav_bytes()
SUBS = "1\n00:00:00,000 --> 00:00:01,000\nこんにちは\n".encode("utf-8")
JPG = jpg_bytes()
root = os.path.join(d, "Audio Drama")
os.makedirs(root)
archive = os.path.join(root, "RJ01234567 ドラマCD.zip")
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("RJ01234567 ドラマCD/01 Track.wav", AUDIO)
    z.writestr("RJ01234567 ドラマCD/01 Track.srt", SUBS)
    z.writestr("RJ01234567 ドラマCD/cover.jpg", JPG)

collection.save_settings(directories=[root])
collection.set_options(archive_mode="keep")
job = collection.start_scan()
while job["state"] == "running":
    time.sleep(0.05)
assert job["state"] == "done" and not job["errors"], job
assert job["kept"] == 1 and job["unpacked"] == 0 and job["deleted"] == 0, job
assert os.path.isfile(archive), "keep mode must leave the archive where it is"
assert not os.path.isdir(os.path.join(root, "RJ01234567 ドラマCD")), "keep mode must not unpack beside the archive"

c = next(c for c in db.list_cds() if os.path.normcase(c["audio_dir"]) == os.path.normcase(archive))
assert c["catalog_no"] == "RJ01234567" and c["cover_path"], c
view = archives.effective(archive)
assert archives.is_keep_view(view)
assert os.path.basename(view).startswith("RJ01234567 ドラマCD-")
audio_view = os.path.join(view, "RJ01234567 ドラマCD", "01 Track.wav")
assert os.path.isfile(audio_view) and os.path.getsize(audio_view) == len(AUDIO)
assert open(audio_view, "rb").read(4) != b"RIFF", "the view must not hold the audio's bytes"
assert open(os.path.join(view, "RJ01234567 ドラマCD", "cover.jpg"), "rb").read() == JPG

# Listing reads the archive without unpacking a track.
tracks = transcribe.scan(archive)
assert [t["name"] for t in tracks] == ["01 Track.wav"], tracks
assert tracks[0]["path"] == os.path.join("RJ01234567 ドラマCD", "01 Track.wav")
assert tracks[0]["transcript"] and not os.path.isdir(archives._temp_dir())

# The resolved real file is extracted on demand, alone, and is byte-for-byte the original.
resolved = transcribe.resolve(archive, tracks[0]["path"])
real = archives.real(resolved)
assert real != resolved and real.startswith(archives._temp_dir())
assert open(real, "rb").read() == AUDIO
assert os.path.isfile(archive)
assert not os.path.exists(os.path.join(archives.ARCHIVES_DIR, archives._key(archive)))

# A generated transcript goes to the app store; the disposable view is never written to.
new = "1\n00:00:00,000 --> 00:00:00,500\n新しい字幕\n"
target = transcribe.save_run(archive, tracks[0]["path"], "jp", "test-model",
                             transcribe._transcript_paths(resolved, archive), text=new)
assert target.startswith(transcribe.TRANSCRIPTS_DIR), target
assert target not in view and os.path.dirname(target) not in view
assert open(os.path.join(view, "RJ01234567 ドラマCD", "01 Track.srt"), "rb").read() == SUBS
tracks = transcribe.scan(archive)
assert tracks[0]["transcript"].startswith(transcribe.STORE_TAG + os.sep), tracks

# Deleting the temporary result and rebuilding the view never removes the archive.
archives.cleanup()
assert os.path.isfile(archive) and not os.path.isdir(view)
view = archives.effective(archive)
assert os.path.isfile(os.path.join(view, "RJ01234567 ドラマCD", "01 Track.wav"))
assert transcribe.scan(archive)[0]["transcript"].startswith(transcribe.STORE_TAG + os.sep)
print("ok")
