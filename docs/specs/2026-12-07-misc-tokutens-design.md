# Misc Tokutens: a non-audio tokuten viewer on the CD page

2026-12-07 · status: proposed (awaiting approval)

## Intent

A purchase — a DLsite work, a game's limited edition, a shop-exclusive CD — often comes with
more than audio: a booklet PDF, a short-story PDF, bromide and wallpaper images, the odd
`.docx`, sometimes a video. They already sit in the same folder as the CD's audio, mixed in
with the tracks, but the app has nowhere to look at them. This adds a **Misc Tokutens** tab
to the CD page that finds those files and lets you browse them in the app: image thumbnails
in a lightbox, PDFs in the browser's own PDF viewer, video inline, and anything the browser
can't show opened with one click.

It is for the collector's own library, on the desktop app, and it stays out of the way: it
reads the CD's folder, writes nothing, and needs no setup. Voice tokuten tracks (500DL
rewards, ボーナス, お負け …) are listed there too, playable, because they are tokuten that
the normal tracklist doesn't single out.

## Goals

- Show every non-audio, non-`.txt` file in the CD's folder, wherever it sits (root or a
  特典 / おまけ sub-folder).
- Make images and PDF booklets pleasant to browse without leaving the app.
- Recognise voice tokuten audio by name/folder and make it playable.
- Be honest about a folder that is missing, is a single file, or is still packed in an
  archive.

## Non-goals

- No editing, renaming, moving, uploading or deleting files.
- No writing to the library database, no new table, no migration.
- No adding files from folders outside the CD's own folder.
- No iPhone / Android version of this tab.
- No PDF page thumbnails or page-flip reader (would need a PDF library; see Decisions).

## Anti-goals

- A tab that costs a noticeable pause when a CD opens.
- Listing `cover.jpg`, `desktop.ini`, `Thumbs.db`, subtitles or `.unpacked-from` markers as
  "tokuten".
- A viewer that needs a plugin, a second server or a native window to work.

## What exists today

- The CD page is the detail drawer (`static/app.js`, `openDetail` / `renderDetailBody`).
  With the default "tabs" layout its bar is Details · Story and cast · Tags · Notes and
  diary · Tracks and audio.
- Its **Bonuses** section lists the store/item names from metadata with an "Obtained" tick.
  It knows nothing about files on disk.
- `/media/<cd_id>?path=` streams audio and video from `audio_dir`, with Range support and a
  tight path check (`transcribe.resolve`). It refuses other file types.
- `scanning/archives.py` already maps an archive-backed CD to its extracted folder.
- 823 of 1559 CDs have at least one candidate file; 424 have exactly one, and ~260 of those
  are just the cover. A folder walk of the whole sampled library took about 0.1 s, so one
  folder per CD open is free.

## Approaches considered

1. **A section inside Tracks and audio** (live scan, same viewer). Least structural change,
   but the tab is already the longest one and the section would be below the tracklist and
   the audio transcripts — easy to miss, and cramped for a thumbnail grid.
2. **Its own tab, "Misc Tokutens", after Tracks and audio** (chosen). Gives the gallery the
   full width of the drawer, is where you'd look for "the other extras", and keeps the
   existing tabs untouched. A fixed sixth tab (always present, with an empty state) avoids
   the tab bar appearing and disappearing as you move between CDs.
3. **A stored per-CD list** (scan once, keep records, add/hide/rename). Full control and
   works for files outside the folder, but needs a table, an editing UI and a staleness
   story; the rule you gave — everything non-audio/non-text in the folder — makes the live
   scan do the job with none of that.

## The rule: what is a Misc Tokuten

Walk the CD's `audio_dir` (for an archive-backed CD, its extracted folder), not the parent
and not `local_path` (in this library they are the same path on all 1559 CDs). Skip
symlinked folders. For each file:

| Outcome | Rule |
|---|---|
| **Voice tokuten** (audio) | extension in `audio.player.AUDIO` **and** its file name or a folder below the CD root matches `VOICE` |
| **Booklet** | `.pdf` |
| **Document** | `.docx .doc .rtf .odt .epub .pages` — listed, opened externally |
| **Image** | `.jpg .jpeg .png .webp .gif .bmp .avif` |
| **Video** | `.mp4 .webm .mov .m4v .mkv` |
| **Archive** | `.zip .rar .7z .cbz .cbr .cb7` — listed, opened externally |
| **Other** | any other file that survives the exclusions |
| **Not listed** | audio without a marker, `.txt` (explicitly), subtitles (`.srt .vtt .lrc .ass .ssa`), `.ini .db .json .log .bak .tmp .part .crdownload`, `Thumbs.db`, `desktop.ini`, `.DS_Store`, `.unpacked-from`, dot-files, cover art |

`VOICE` (case-insensitive, tested against each path component below the root and the file
name): `\d+\s*DL`, `DL達成`, `ダウンロード特典`, `ボーナス`, `bonus`, `おまけ`, `お負け`,
`オマケ`, `omake`, `特典`, `購入`, `全巻`, `店舗`, `ア特典`, `Atokuten`. The root folder's
own name is not tested, so a CD whose folder happens to contain 特典 doesn't become all
voice tokuten.

**Cover art** is skipped when the name is `cover`, `folder`, `front`, `jacket`, `package`,
`obi`, `表紙`, `ジャケット` or `パッケージ`, optionally followed by a small number, with an
image extension — at any depth. This is what removes the ~260 single-cover CDs; the drawer
already shows the cover.

A root-level image that is **byte-identical** to the CD's stored cover is also skipped
(`data/covers/<cover_path>` is a plain copy of the original, so compare size, then SHA-1 only
when the sizes match; the cover hash is cached by path+mtime). This catches covers with
invented names (`25c3d1b492845734a870261f56b85942.jpg`, `RJ01048003_img_main.webp`) that the
name rule would miss; ~80 CDs in this library are in that group. Images inside a 特典
sub-folder are not compared, so a booklet page that happens to repeat the cover stays.

**Duplicates:** the same voice tokuten in `.mp3` and `.wav` (or `.flac`) is one row; keep
the smallest browser-safe copy (`mp3 > m4a > flac > wav > other`), matching on the file name
without its extension within the same folder.

**Scope and caps:** at most 300 items; beyond that, report the first 300 and say the folder
is bigger. Depth is unlimited but symlinked folders are not followed.

**Order:** booklets, documents, then images, then video, then archives/other, then voice
tokuten. Within a group, relative path, case-insensitive natural order.

## The tab

Label **Misc Tokutens**, sixth in the bar, always present. In the Classic layout the same
content appears as a section after **Bonuses** (container `#miscBox`).

```
Details   Story and cast   Tags (10)   Notes and diary   Tracks and audio   Misc Tokutens
──────────────────────────────────────────────────────────────────────────────────────
BOOKLETS & DOCUMENTS
[PDF] Honeyjam_Cast Comment (JP).pdf                 1.2 MB · root
[PDF] Honeyjam_Special 4 Panel Comic (JP).pdf        3.4 MB · root
IMAGES
┌────────┐ ┌────────┐ ┌────────┐ ┌────────┐
│  img   │ │  img   │ │  img   │ │  img   │
└────────┘ └────────┘ └────────┘ └────────┘
VOICE TOKUTEN
▶ 500DL達成記念「…」  特典/               mp3
```

- Header line: `8 files · 3 booklets · 4 images · 1 voice tokuten`, plus **Open folder** and
  **Refresh**.
- A row/tile shows the file name, its folder inside the CD (only when not the root), and a
  size. PDF tiles carry a `PDF` badge; video and archive tiles a `▶` / `ZIP` badge.
- Images use a cached 480 px thumbnail, `object-fit: contain` on a panel-coloured tile so
  the whole page is visible.
- Voice rows use a native `<audio controls preload="none">` per row (the drawer is wide
  enough; 1–6 rows is typical), plus a small `MP3`/`WAV` tag for the copy shown. No duration
  is listed: it would need mutagen per file, and the native player shows it as soon as the
  row is played.
- Empty and edge states: missing folder, single-file CD, archive not yet unpacked, nothing
  but audio, and "the folder isn't there any more" each get one plain sentence and, where it
  helps, the **Open folder** button.

## The viewer

One overlay, reused for every viewable item (images + PDFs + video, in display order):

- header: file name, `3 of 12`, `↗` (open in a new tab), `×`
- body: `<img>` (click toggles fit/100 %), `<iframe>` with the browser's PDF viewer, or
  `<video controls autoplay playsinline>`
- footer: `←` / `→`, disabled at the ends; keyboard `Esc`, `←`, `→`
- clicking the backdrop closes it; focus returns to the tile that opened it.

PDFs are served with `application/pdf` and no attachment header, so Edge/Chrome/Firefox
render them directly: paging, zoom, search, print. A note under the header says so once
("PDFs open in your browser's viewer"). No PDF library, no server-side rendering.

## Server

New module `scanning/misc_tokuten.py` (filesystem only, no DB):

- `root(cd)` → `(folder, state)`, state ∈ `ok · no-folder · missing · single-file ·
  archive-locked`; uses `archives.effective` for archive-backed CDs. When the extract
  folder holds exactly one folder and no files (7-Zip's wrapper), `folder` is that inner
  folder and paths are relative to it, so no row repeats the wrapper name; containment is
  still checked against the whole extract folder.
- `listing(cd)` → the JSON below; walks the folder, classifies, dedupes, sorts, caps.
- `resolve(cd, rel)` → a real path inside the root or `None` (`os.path.realpath` +
  `commonpath`, so symlinks and `..` cannot escape).
- `thumb(full, width)` → a cached WebP under `data/misc_thumbs/`, keyed by
  `sha1(path|mtime|width)`, `Pillow`, never upscaled; `None` if it can't be read.
- `mime(path)` → fixed table for audio/video (reuse `audio.player.mime`), `application/pdf`
  for PDF, `image/*` by extension, `mimetypes` otherwise.
- `inline_ok(full)` → true only for an allow-listed type: image (no SVG), PDF, audio or
  video. Everything else is `misc-open`-only or attachment-download-only.

Endpoints (all local-only, like every non-`/mobile` route):

```
GET  /api/cds/<id>/misc-tokuten
     {root, state, items:[{path,name,dir,kind,size,view}],
      counts:{files,booklets,documents,images,videos,other,voice}, truncated}

GET  /misc/<id>?path=<rel>                -> inline, only for image/pdf/audio/video; Range support
GET  /misc/<id>?path=<rel>&download=1     -> any file, application/octet-stream + Content-Disposition: attachment
GET  /misc-thumb/<id>?path=<rel>&w=480    -> cached WebP thumbnail
POST /api/cds/<id>/misc-open {path}       -> open one file with the OS default app
POST /api/cds/<id>/misc-folder {}         -> open the scanned folder in Explorer
```

`view` is true for image/pdf/video. The client builds the URLs itself from `path`
(`encodeURIComponent`). Inline responses carry `X-Content-Type-Options: nosniff`; a type
outside the allow-list is a 404 rather than being rendered, so an `.html` or `.svg` dropped
in a CD folder can never run on the app's own origin (where the API trusts same-origin
calls). `misc-open` and `misc-folder` refuse a path outside the root and report a missing
file/folder as 404; `misc-open` also refuses executables and scripts (`.exe`, `.bat`, `.ps1`,
`.js`, `.lnk`, …) so a stray program in a download folder can't be launched by a click. The
pane's **Open folder** button uses `misc-folder`, not the existing `open-folder`, so an
archive CD opens its extracted folder rather than selecting the `.zip`.

## Client

- `static/app.js`: add `["misc", "Misc Tokutens"]` to the tab definitions, `"misc"` to the
  allowed `state.detailTab` list, and a sixth pane `<div class="d-pane" data-pane="misc">
  <div id="miscBox"></div></div>`; in the classic branch, `<div id="miscBox"></div>` after
  `bonuses`.
- New `static/misc.js`, loaded after `app.js` (like `diary.js`): listens for
  `otome:detail`, renders `#miscBox`, owns the overlay, and ignores a response whose CD has
  since changed. It keeps the last listing per CD in memory for the session and draws from
  that cache when a star click, tag toggle or note save re-renders the body, so interactions
  never trigger a folder walk; **Refresh** bypasses the cache.
- `static/index.html`: add the script tag.
- `static/app.css`: `.mt-*` tile/grid/row styles and the viewer overlay (`z-index: 55`, above
  the player bar at 50 and below toasts at 60), using the existing `--card`, `--line`,
  `--panel`, `--rose*` variables and radii; no literal colours.

## Edge cases

- **Single-file CD** (`audio_dir` is an audio file, 7 in this library): no folder to look
  in → `single-file` state, no items.
- **Archive CD**: if already extracted, scan the extracted folder (descending a single
  wrapper folder so names read cleanly); otherwise `archive-locked`, with the hint that
  playing or transcribing it once unpacks it.
- **Missing folder**: `missing`, with Open folder disabled.
- **Huge folder**: cap at 300 and say so (two CDs exceed 60 items here; one has 156).
- **Unusual names**: `#`, `?`, `%` and Japanese names are passed via `encodeURIComponent`
  and decoded with `parse_qs`; no path is ever concatenated into a URL by hand.
- **Pillow failure / no thumbnail**: the tile falls back to a type badge.
- **Missing file between listing and click**: the viewer shows "That file isn't there any
  more", and Refresh re-lists.

## Testing

- `tests/test_misc_tokuten.py`: classification (pdf/image/video/doc/archive/other), `.txt`
  and subtitle/junk exclusion, cover-name exclusion **and cover byte-identity**, voice markers
  (`500DL`, `ボーナス`, `お負け`, `おまけ`, a 特典 sub-folder), root-name not counting, dedupe
  mp3+wav, 300 cap, `single-file`/`missing` states, archive-wrapper descent, and `resolve`
  refusing `../` and symlinks.
- Thumbnail test with a tiny generated PNG; skip if Pillow is unavailable.
- HTTP tests in the `test_player.py` style: listing JSON, `/misc/<id>` content type and
  Range, inline refusal of a `.html`/`.svg` (404) and attachment download, `/misc-thumb`
  200/404, `/misc-open` path refusal and executable refusal, `/misc-folder` on a missing
  folder.
- Manual: the four real CDs used while designing (Honeyjam 00 with PDFs + bromides,
  a 特典 folder, a single-file CD, an archive CD) plus one CD with no extras.

## Decisions I made (for you to check)

1. **Fixed sixth tab, always shown.** With ~36 % of CDs having a real item after cover
   exclusion, hiding it would make the tab bar shift constantly; an empty state is calmer.
   No count in the label (it would flicker while loading); the pane header carries counts.
2. **Cover art is excluded**, by name and, for root-level images, by byte-identity with the
   stored cover. The drawer already shows the cover; without this, ~260 CDs would show a tab
   containing only `cover.jpg`, and ~80 more would show a differently named copy of it.
3. **PDFs use the browser's viewer.** No PyMuPDF/pypdf dependency, no page thumbnails, no
   page-flip UI. It is one click to a real, searchable PDF.
4. **Voice tokuten stay in this tab, not in Bonuses.** Bonuses are metadata ticks; the
   voice list is what is actually on disk and unnamed store bonuses (500DL) never appear in
   the metadata.
5. **Only the CD's own folder.** No "add another folder" button; if your game booklets live
   outside the CD folder, that is the one case this design doesn't cover.
6. **Files outside the allow-list still show** as "Other" (open externally) rather than
   being silently hidden, per "read all non-.txt".
7. **`/misc` serves only browser-safe types inline.** Images (no SVG), PDF, audio and video;
   anything else is attachment-only or opened with `misc-open`. A stray `.html`/`.svg` in a
   CD folder must not get the app's own origin, where an inline page could call the API.
   `misc-open` likewise refuses executables and scripts.
8. **No duration labels** on voice rows; mutagen is optional and the native player shows the
   time when played.
9. **The listing is cached per CD for the session**, because the drawer re-renders on every
   star click, tag change and note save; Refresh re-lists.
