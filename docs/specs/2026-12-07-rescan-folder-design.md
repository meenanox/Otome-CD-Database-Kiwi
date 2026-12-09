# Rescan a CD's folder for files — design

2026-12-07 · status: approved and built · small change

## Why

The Player and the Transcription tab read a CD's audio folder live, so a bonus voice file added to the
folder later plays immediately. The CD's **tracklist** (`cds.tracks`) is metadata from the import and never
changed, so the new file stayed invisible on the card, in translations and in exports — and the source page
(DLsite) was never consulted about it.

Wanted: a **Rescan folder for files** entry in the card's `⋯` menu that adds such files to the tracklist,
compares them with the CD's own source page, and never refuses a file the page doesn't list.

## Behaviour

- Shown only when the CD has an audio folder/archive linked. Archives are unpacked on demand, as everywhere.
- Reads the folder recursively and lists audio files; alternate-format twins (WAV vs MP3) count once.
- If the CD has a source URL, fetches that page and uses its tracklist as the official side. A page that
  can't be read (offline, dead site) is reported but never stops the folder side.
- The merge is **append-only**: existing entries are never removed, reordered or renamed, so
  `translations.tracks` (aligned by index) stays aligned.
- A file matches a track by normalized title (`01 出会い.mp3` ≈ `第1話 出会い`), or by its number alone when
  the file name has no title of its own (`05.mp3`). A bonus file numbered `01` with its own title is not
  track 1 and is added.
- Unmatched files are appended as `{no, title: file name without extension, duration: m:ss if the header can
  be read, from_folder: true}`; the card shows a small **file** badge on them.
- Tracks the page lists but the stored tracklist lacks are appended too (the page may have been updated).

## API and code

- `POST /api/cds/<id>/rescan` → `{cd, added_files, added_page, already, files, page_ok, page_error, total}`.
- `core/rescan.py`: `rescan(cd)`, `_page_tracks` (the only network step, easy to stub), `_merge_page`,
  `_merge_files`, `_match`.
- `static/app.js`: the menu item, `rescanFolder()` and the badge in the tracklist.

## Not doing

Removing a track because its file disappeared; rewriting titles, cover or cast; noticing non-audio files.
The source page is only read for its tracklist, not applied as a full metadata update.
