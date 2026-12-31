"""Sub-folders that are parts of one work, not works of their own.

Shared by Main Collection (collection.py) and Scan folder to add (scanner.py) so a
download like

    佐渡さんは…\\
      本編SE有り\\   本編SE無し\\   特典\\   えっちなスチル\\   台本\\

stays one CD. Covers SE / no-SE versions (SEあり, 本編SE無し, noSE, 効果音なし,
MP3版（SEあり）), main-story and bonus folders (本編, 特典, DL特典, おまけ, omake,
キャストトーク, フリートーク), audio formats (wav, mp3, flac, 24bit…), discs, and
image / text folders (イラスト, スチル, 台本, img, script). As before, a folder whose
name starts with a number and a separator ("01_本編", "20_リリース", "1.ユニ") also
counts as a part in Main Collection (not in Scan folder to add, where numbered folders
are usually the volumes of a series); a bare number or "Season 2" never does. A folder named
after a sibling plus a suffix ("ドウテイカレシ02" and "ドウテイカレシ02_Voice Box") is a part of
the same work too, unless the suffix reads as a volume ("Foo 2", "Foo_Vol.3", "Foo_後編").
"""
import os
import re

AUDIO_EXTS = {".mp3", ".flac", ".wav", ".m4a", ".m4b", ".aac", ".ogg", ".opus", ".wma", ".ape", ".aiff",
              ".aif", ".wv", ".tta", ".dsf", ".alac"}
# drama tracks sometimes come as video (a still image over the audio, e.g. ripped uploads)
VIDEO_EXTS = {".mp4", ".m4v"}
# videos that are extras, not the drama: PVs, trailers, samples, opening/ending movies
VIDEO_EXTRA = re.compile(r"(?i)(?<![a-z])(?:pv|mv|cm|trailer|teaser|sample|preview|promo(?:tion)?|op|ed|movie)(?![a-z])"
                         r"|特典映像|映像|試聴|予告")


def tracks_in(folder, names):
    """Which of the file names in one folder are tracks. Audio files when there are any; otherwise two or more
    .mp4/.m4v files (a disc ripped as video), unless the folder or the file names say they are PVs or trailers."""
    ext = lambda n: os.path.splitext(n)[1].lower()
    audio = [n for n in names if ext(n) in AUDIO_EXTS]
    if audio:
        return audio
    if VIDEO_EXTRA.search(os.path.basename(folder.rstrip("\\/"))):
        return []
    video = [n for n in names if ext(n) in VIDEO_EXTS and not VIDEO_EXTRA.search(os.path.splitext(n)[0])]
    return video if len(video) >= 2 else []

PART = re.compile(
    r"本編|本篇|本体|特典|おまけ|オマケ|omake|ボーナス|bonus|tokuten|extra|おまけトーク"
    r"|キャスト(?:トーク|コメント)|フリートーク|アフタートーク|cast\s*(?:talk|comment)|free\s*talk|after\s*talk"
    r"|カウントダウン|countdown|メッセージ|おやすみボイス"
    # SE / sound-effect versions: SEあり, 本編SE無し, noSE, non-SE, with SE, SE ver, 効果音なし, 水音なし, BGMなし
    r"|(?<![a-z])(?:no|non|with|without|w/?o?)?[\s_\-]*(?:se|sfx|bgm)(?![a-z])|ＳＥ|効果音|水音|環境音"
    # formats and discs
    r"|(?<![a-z])(?:mp3|wav|flac|aac|m4a|ogg|opus|alac|ape|dsd|hi-?res|lossless)(?![a-z])|ハイレゾ|\d+\s*bit|\d+\s*k(?:bps|hz)?\b"
    r"|(?<![a-z])(?:disc|disk|cd)[\s_.\-]*(?:\d+|[a-d])(?![a-z0-9])|音源|データ|版(?:$|[\s（(])"
    # images, text and leftovers
    r"|スチル|イラスト|illust|画像|(?<![a-z])(?:img|imgs|images?|cg|art|artworks?|scans?|booklet|wallpapers?|jacket|covers?)(?![a-z])"
    r"|壁紙|表紙|ジャケ|台本|シナリオ|script|scenario|テキスト|text|pdf|作品について|readme|__macosx|backup|original files",
    re.I)
NUMBERED = re.compile(r"^\d+[\s_.\-]")      # the rule Main Collection always had
SUFFIX_SEP = re.compile(r"[\s_.\-・~～]+")
VOLUME_SUFFIX = re.compile(r"^(?:\d|vol|v\d|no\.?\s*\d|#|第|season|part|case|disc|disk|cd(?![a-z])|前編|中編|後編|上巻|下巻|[上下]$"
                           r"|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]|(?:i{1,3}|iv|vi{0,3}|ix|x)(?![a-z])|[０-９])", re.I)


def is_part(name, numbered=True):
    """Does this sub-folder name read as a part of its parent's work? numbered=False leaves out the
    leading-number rule, for Scan folder to add, where "1 Criminale! X" is a volume of a series."""
    return bool((numbered and NUMBERED.search(name or "")) or PART.search(name or ""))


def extends(name, base):
    """Is name the base folder's name plus a separator and a non-volume suffix ("X_Voice Box" for "X")?"""
    if len(name) <= len(base) or not name.lower().startswith(base.lower()):
        return False
    m = SUFFIX_SEP.match(name, len(base))
    rest = name[m.end():] if m else ""
    return bool(rest) and not VOLUME_SUFFIX.match(rest)


def one_work(names, numbered=True):
    """Are these audio sub-folders all parts of one work: each a part, or one folder plus folders
    named after it ("X", "X_Voice Box", "特典")?"""
    others = [n for n in names if not is_part(n, numbered)]
    if not others:
        return True
    return any(all(o == base or extends(o, base) for o in others) and any(extends(n, base) for n in names)
               for base in others)


def has_audio(path, depth=0, limit=3):
    """Any audio file in this folder or a few levels below it."""
    try:
        with os.scandir(path) as it:
            ents = list(it)
    except OSError:
        return False
    if tracks_in(path, [e.name for e in ents if e.is_file()]):
        return True
    return depth < limit and any(has_audio(e.path, depth + 1, limit) for e in ents if e.is_dir(follow_symlinks=False))


def all_parts(dir_entries):
    """True when every sub-folder that holds audio is a part (folders with only images or text never count)."""
    audio_dirs = [d for d in dir_entries if has_audio(d.path)]
    return one_work([d.name for d in audio_dirs])
