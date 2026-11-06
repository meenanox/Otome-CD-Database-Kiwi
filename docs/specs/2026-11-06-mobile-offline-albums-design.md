# Mobile Lite — offline albums (design)

Status: draft for approval, 2026-11-06. Builds on `docs/specs/2026-11-05-mobile-lite-design.md`
(branch `mobile-build`). **[my call]** marks what Claude proposed and the owner hasn't confirmed.

## Intent

Listen to chosen CDs on the phone with no PC and no internet. At home you pick CDs, or ticked
tracks from a CD, and the PC copies those audio files and their existing subtitles onto the
phone. Only what you pick is copied, never the whole collection.

## Goals

- Pick a whole CD or individual tracks to keep on the phone.
- Each download offers **Phone copy** (Opus 96 kbps, small) or **Original** (the files exactly
  as they are on the PC).
- Subtitles that already exist for a track come with it: the Japanese transcript, the English
  translation, and any other `<track>.<lang>.srt`-style files the PC's Player already matches.
- Files are saved on the phone's shared storage in **Download/OtomePlayer**, visible in the Files
  app as Downloads › OtomePlayer, one folder per CD.
- The Player plays downloaded tracks from the phone, with read-along from the downloaded
  subtitles, at home or away.

## Non-goals

- Syncing or mirroring the whole collection, or "all CDs in a series" in one tap.
- Downloading away from home: copying needs the paired PC on home Wi-Fi.
- Making new subtitles (transcription stays on the PC).
- Editing or converting anything in the PC's own folders.

## Anti-goals

- A download must never change the PC's originals; phone copies are made in a cache.
- Never fill the phone silently: sizes are shown before downloading, and there's a total.

## Decisions

### Choosing what and how (decided)

- From the CD view (at home) or the Player: **Download to phone** opens a sheet with the
  tracks (all ticked), the size of each choice, and **Phone copy** / **Original**.
- The last choice is the default next time **[my call]**.
- Formats the phone can't play (APE, WMA, …) always come down as phone copies, and the
  sheet says so **[my call]**.
- Copies of a track in another format (the Player's `format_of`) aren't offered; the best copy
  is, as on the PC **[my call]**.

### Where files go

- `Download/OtomePlayer/<CD title>/<original file name>` with the subtitle files beside their
  track under their own names, so they still pair in other players **[my call on the layout]**.
  CD titles are cleaned for file names; two CDs with the same title get " (2)".
- Written through Android's Downloads store (MediaStore, Android 10+), so no storage permission
  prompt **[my call]**. Android 8–9 (the app's minimum is 8) uses the legacy shared-storage
  permission, asked on first download.
- Known limit: after the app is uninstalled and reinstalled, Android doesn't let the new install
  read files the old one wrote. The files stay in Downloads; the app shows such CDs as not
  downloaded, and downloading again rewrites them **[my call: accepted trade-off]**.

### Phone copies

- Made on the PC at download time with FFmpeg, using the desktop's Opus 96 kbps preset
  (`audio/convert.py` `PRESETS["opus96"]`), into a cache under `data/cache/` (never beside the
  originals), and reused if asked for again **[my call]**.
- If FFmpeg isn't installed on the PC, only **Original** is offered, with a line saying how to
  add it on the PC (Maintenance › Tools & catalogs).
- Tags and cover art follow where FFmpeg keeps them; checking is the builder's call (the
  desktop's full verification is not required for a cache copy).

### Downloading

- Home only, one track at a time, each to a temporary file that's renamed when complete.
  Progress shows on the sheet and as "Preparing 3 of 12… / Copying 4 of 12…" **[my call]**.
- Leaving Wi-Fi or closing the app pauses it; finished tracks stay, and the rest resume the
  next time the phone is home **[my call]**.
- The phone keeps its own record of what's downloaded (CD, track path on the PC, local file,
  subtitle files, size, format), so the Player knows without asking the PC.

### Playing

- Downloaded CDs and tracks get a ⤓ mark. The Player plays the phone's file first, even at
  home, and otherwise streams as today **[my call]**.
- Away from home, the Player lists downloaded CDs only, with a **Downloaded** filter at home too.
- Read-along reads the downloaded subtitle files on the phone.

### Removing and space

- **Remove from phone** on a CD (or per track) deletes its files and folder **[my call]**.
- The Player shows the total space downloads use **[my call]**.

## Pieces (for the builder)

- PC (`core/mobile_sync.py`, `app.py`, only with `--mobile`): download plan for a CD (tracks,
  subtitle files, sizes for both choices, whether FFmpeg is there); serve one file (original,
  phone copy, or subtitle) through the existing media key, with Range support; make phone copies.
- Phone Python: a downloads table, the queue that fetches files (resume, temp names), the
  record of local files, offline track lists and subtitles for the Player.
- Android: writing into Download/OtomePlayer through MediaStore (and the legacy path), deleting,
  and letting the WebView play those files.
- Screens: the download sheet, progress, ⤓ marks, the Downloaded filter, Remove, space used.
- Tests on the PC for the plan, file serving and phone copies; an emulator end-to-end with the
  demo PC (`mobile/dev/demo_pc.py`).

## Left to the builder

- Exact API shapes, the downloads table, file-name cleaning rules, retry timing.
