"""Helpers for the Player tab's audio (served from /media) and for reading subtitle files.

mime() gives each audio/video file a fixed Content-Type (Windows' registry types vary);
decode() reads subtitle text in UTF-8, UTF-16 or Shift-JIS (older Japanese subs).
"""
import mimetypes
import os

AUDIO = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".m4b": "audio/mp4", ".aac": "audio/aac",
         ".ogg": "audio/ogg", ".oga": "audio/ogg", ".opus": "audio/ogg; codecs=opus", ".wav": "audio/wav",
         ".flac": "audio/flac", ".webm": "audio/webm", ".wma": "audio/x-ms-wma", ".ape": "audio/x-ape",
         ".aiff": "audio/aiff", ".aif": "audio/aiff", ".wv": "audio/x-wavpack", ".tta": "audio/x-tta",
         ".dsf": "audio/x-dsf", ".alac": "audio/mp4"}
VIDEO = {".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
         ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".wmv": "video/x-ms-wmv"}


def decode(raw):
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", "replace")
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def mime(path):
    ext = os.path.splitext(path)[1].lower()
    return VIDEO.get(ext) or AUDIO.get(ext, "").split(";")[0] or mimetypes.guess_type(path)[0] or "application/octet-stream"
