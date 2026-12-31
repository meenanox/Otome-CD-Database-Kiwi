"""What a file really holds, when its name says otherwise.

Some rips and download managers produce an ``.mp3`` that is really another container with an
ID3v2 tag glued to the front — most often an AAC-in-MP4 file (``ftyp``) renamed and tagged.
Every decoder then believes the extension, reads the payload as MPEG frames and gives up with an
FFmpeg error such as ``avcodec_send_packet(): Invalid data found when processing input``, which
says nothing about the real problem.

``unwrap`` looks past the tag and hands back a temporary copy of the container that is really
there, so the audio can still be read; the caller deletes it when it is done.
"""
import contextlib
import os
import shutil
import tempfile

# (offset the signature sits at, bytes, extension to give the temporary copy)
SIGNATURES = [
    (4, b"ftyp", ".mp4"), (4, b"styp", ".mp4"), (4, b"moof", ".mp4"),      # MP4 / fragmented MP4 (DASH)
    (0, b"OggS", ".ogg"),
    (0, b"fLaC", ".flac"),
    (0, b"RIFF", ".wav"),
    (0, b"FORM", ".aiff"),
    (0, b"\x1aE\xdf\xa3", ".mka"),                                          # Matroska / WebM
    (0, b"MAC ", ".ape"),
    (0, b"wvpk", ".wv"),
    (0, b"TTA1", ".tta"),
    (0, b"DSD ", ".dsf"),
]


def id3_end(head):
    """Where an ID3v2 tag at the start of a file ends, or None when there isn't one."""
    if len(head) < 10 or head[:3] != b"ID3":
        return None
    size = head[6:10]
    if any(b & 0x80 for b in size):          # not a syncsafe integer, so not a tag to trust
        return None
    end = 10 + ((size[0] << 21) | (size[1] << 14) | (size[2] << 7) | size[3])
    if head[5] & 0x10:                        # an ID3v2.4 footer follows the tag
        end += 10
    return end


def payload(path):
    """(offset, extension) of a real audio container hidden behind an ID3 tag, or None."""
    try:
        with open(path, "rb") as f:
            end = id3_end(f.read(10))
            if not end:
                return None
            f.seek(end)
            head = f.read(12)
    except OSError:
        return None
    for at, magic, ext in SIGNATURES:
        if head[at:at + len(magic)] == magic:
            return end, ext
    return None


@contextlib.contextmanager
def unwrap(path):
    """Yield a path to the audio: ``path`` itself, or a temporary copy of the container its ID3
    tag was hiding. The copy is removed when the block ends."""
    found = payload(path)
    if not found:
        yield path
        return
    offset, ext = found
    fd, tmp = tempfile.mkstemp(prefix="wrapped-", suffix=ext)
    try:
        with open(path, "rb") as src, os.fdopen(fd, "wb") as dst:
            src.seek(offset)
            shutil.copyfileobj(src, dst, 1 << 20)
        yield tmp
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
