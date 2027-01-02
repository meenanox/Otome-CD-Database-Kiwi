# Archives in Main Collection — design

Date: 2027-01-02. Status: implemented.

## Why

Main Collection used two independent ticks, **Include archives** and **Delete the archive once it has
unpacked**. The first unpacked every `.zip` / `.7z` / `.rar` beside itself; it never read a file while
it was still zipped. That was easy to misread as “keep the archive packed”. The two ticks are replaced
by one choice with two clear outcomes, and the “keep zipped” outcome is now real.

## The two choices

1. **Keep files zipped (readable by the app)** (default). The archive stays where it is, and each
   archive is its own CD entry. Covers, subtitles and text are read from the archive; listings and
   playback do not need a full unpack. When a track is played or transcribed, just that track is
   copied losslessly to `data/archive-temp/` and removed after it is no longer one of the two most
   recently used temporary tracks. No re-encoding happens, so audio quality is unchanged.
2. **Unzip files and delete zip**. The archive is unpacked into a folder beside it, the folder is
   imported, and the original archive goes to the Recycle Bin only after unpacking succeeds. If a
   folder of that name already exists it is never touched and its archive is left alone.

Password-protected archives are skipped in both choices and reported with the other scan results.
Archives are never modified while being read. An explicit Zip and Export still needs a full unpack;
it does that in the app's existing archive cache rather than exporting placeholder files.

## Storage and reading

- `data/archive-views/<archive key>/` is a rebuildable view of a kept archive. Files needed for
  covers, subtitles and text are copied out (at most 32 MB each). Audio and other large files are
  placeholders of the right apparent size, not the audio bytes. `.keep-view` records the source and
  the member list.
- `data/archive-temp/<archive key>/<member>` holds at most two temporary tracks. `archives.real()`
  turns a path in a view into the materialized file only when the file is actually needed.
  `archives.cleanup()` clears both folders at start-up and exit.
- Generated subtitles and translations are written to `data/transcripts/<hash>/`, never into the
  disposable view. A stored run wins over a subtitle shipped inside the archive.
- `archive_mode` in `data/collection.json` stores `"keep"` or `"unzip"`. The old ticks are migrated:
  unpack+delete means `"unzip"`; any other old combination means `"keep"`, so an update never starts
  deleting archives. The setting is shared by the Windows app and the Python launch.

## Scope

- Main Collection scans `.zip` / `.7z` / `.rar` in both modes.
- Kept archives work for track listing, playback and seeking, packaged subtitles, transcription,
  proofreading, summaries, Jiten/Anki mining, phone streaming/downloads and covers through the shared
  archive path helpers.
- Track durations for kept archives are not pre-read (that would unpack every track); they arrive
  when the player opens a track. A generated transcript's directory key is the rebuildable view key,
  which stays stable while the archive itself is unchanged.
- Packing existing folders into library zips (“Zip my library”) is not part of this change.

## Verification

- `tests/test_keep_archives.py`: scan in keep mode, no side-by-side folder, no full archive cache,
  stubbed audio view, byte-identical on-demand extraction, subtitles saved in the app store, and
  cleanup rebuilding the view without touching the archive.
- `tests/test_unpack.py`: unzip+delete, Recycle Bin result, password skip, existing folder safety.
- `tests/test_archives.py`: unzip-mode archive linking/list/seek path compatibility.
