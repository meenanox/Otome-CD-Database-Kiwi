# きくLog

A self-hosted database for audio dramas and voice works of every audience. Runs locally in your
browser, stores everything on your PC, and imports releases from online
repositories: rukoji.com, TEAM Entertainment (team-e.co.jp), the closed otomex.net
catalogue, REJET's works list, HIBIKIFORUM (from your own
scraped JSON file) and DLsite's audio floors (Girls, がるまに, がるまに BL and Maniax).

## Install

There are two ways to run the app. Both use the same app and the same `data\` library folder.
The Downloads, file names and catalogue instructions are on the
[README](../README.md) and the [Releases](https://github.com/meenanox/Otome-CD-Database-Kiwi/releases)
page.

### Option 1 — Zip install (Python + browser)

1. Install Python 3.10+ (tick **Add python.exe to PATH**).
2. Double-click **tools\run.bat**. The first run installs the Python requirements.
   (Manual: `pip install -r src\requirements.txt` then `python app.py`.)
3. Your browser opens at `http://127.0.0.1:8779/`. If that port is busy
   (e.g. another program uses 8779), the next free port is picked and printed.

Options: `python app.py --port 8770 --no-browser`

### Option 2 — Windows .exe install (no browser, no Python install)

The standalone Windows app is the same library in its own window. The person using it runs one
installer — no Python, Node or browser setup — and gets Start Menu/Desktop shortcuts, the rose
title bar and all the same tabs and tools. A new library defaults to
`Documents\Otome CD Collection`; an existing `data\` folder (like this checkout's) can be chosen
on first launch. App updates and uninstalls do not touch the library.

Releases are on the repository's GitHub Releases page as
`Otome-CD-Collection-Setup-<version>.exe`. The app is currently unsigned, so Windows may show
its unknown-publisher/SmartScreen warning. Building it, the data layout, optional-tool rules
and release steps are in `desktop\README.md` in the repository. `tools\run.bat` and
`tools\update.bat` above still work exactly as before.

### Offline catalogues for either install

The public offline catalogues are the separate `Otome-CD-Catalogs-<date>.zip` asset on GitHub
Releases. A new library created by the .exe receives the installer's catalogue seed
automatically (it can be a subset of the full set); the Zip install does not include prebuilt
catalogues. If you use an existing folder with the .exe, or want the full set, download the
Catalogs zip and copy its
`Otome CD Collection\data` folder into your **library folder** (the folder that contains `data\`,
not `%LOCALAPPDATA%\Programs\otome-cd-collection`). Merge folders and replace files, then
restart the app. The catalogues land at `data\catalogs\catalogs.db`; your
`data\collection.db` is not touched.

### "The publisher could not be verified" when starting

If double-clicking **tools\run.bat** brings up a Windows box saying *The publisher could not be
verified. Are you sure that you want to run this software?* with **Publisher: Unknown
Publisher**, Windows is treating the file as downloaded — it does that to anything unpacked
from a zip or saved by a browser, and it has nothing to do with this app's code. While the
mark is there, Windows asks every single time.

**tools\run.bat now clears that mark itself**, so pressing **Run** once is the end of it. To clear it
by hand instead: right-click `tools\run.bat` → **Properties** → tick **Unblock** → **OK** (PowerShell:
`Unblock-File .\tools\run.bat`). **tools\make-shortcut.bat** clears it too when it rebuilds the desktop icon.

### The shortcut shows a blank page instead of the rabbit

Windows will not draw a shortcut icon whose file sits inside the tools folder: `tools\rabbit.ico` is a
valid icon, **Change Icon** accepts it and the shortcut stores the path correctly, but
Explorer still falls back to the blank "unknown file" page with the shortcut arrow. The same
bytes anywhere else draw normally — including a folder with the same name on `C:` — so it is
the path, not the icon, and clearing the icon cache does not help.

So that is why **tools\make-shortcut.bat** copies `tools\rabbit.ico` to
`%LOCALAPPDATA%\Otome CD Collection\rabbit.ico` and points both shortcuts at that copy. Keep
editing `tools\rabbit.ico` as the source of truth, then run **tools\make-shortcut.bat** again to
reinstall it. (If you ever point a shortcut back at the copy in this folder by hand with
**Change Icon**, it will go blank again.)

## Updating

Close the app and double-click **tools\update.bat** (or `python update.py`; `--check` only
says whether there's a new version and what changed). It downloads the latest version
from GitHub and copies it over this folder. **Your library is never touched**: everything
under `data\` (including JSONS, LOGS and addons) is skipped, as are `tools\dist\`, `.git\`
and your local `.claude\` files. Files the new version no longer has are removed.
A git checkout is updated with `git pull --ff-only` instead.

The GitHub repository is **public**, so the update needs no account or token. A token is
optional: GitHub allows 60 anonymous requests an hour, so if you update a lot — or see
"request limit was reached" — save a token from any GitHub account in
`data\github_token.txt` (or set `OTOME_GITHUB_TOKEN`) to raise it to 5,000. If the GitHub
CLI is installed and signed in, its token is used automatically. A token that is expired or
wrong is now ignored instead of blocking the update.

### Restarting after an update (⏻ Restart app)

The app reads its Python once, at start-up, so new code only takes effect after a restart. The whole app
is restarted from the page instead of closing the window: **⏻ Restart app** in the **⋯** menu, and in
**Maintenance → Health**, where it appears with a note when a `.py` file on disk is newer than the copy
that is running. The server stops, starts itself again in the same console window, and the tab reloads
by itself when the new process answers (about a second). Anything still running — a scan, an import, a
transcription — stops, and the page warns before it does.

`tools\run.bat` drives the restart: it sets `OTOME_SUPERVISED=1` and starts the app again whenever it exits
with code 75 (the "restart me" code), which keeps everything in one window with no extra prompts. Started
some other way (`python app.py` in a console) the app replaces its own process with `os.execv` instead.

## Adding CDs (+ Add CD)

| Tab | What it does |
| --- | --- |
| **By series** | Search a series name across all sources (or pick one), choose the series, and see every release. Each one is compared with your library first. |
| **From a link** | Paste a release link (rukoji `/posts/...`, TEAM `team-e.co.jp/kdsd-00881/`) for one CD, or a series link (rukoji `/tag/...`, TEAM `/titlelist/...`) for the whole series. |
| **Scan folder** | Point it at a folder of rips on your PC. Every release inside is matched with your library and the local catalogs, and what you add is marked **owned** and linked to its folder. Files are only read, never imported or changed. |
| **Manual entry** | Type a CD in by hand (cover upload or URL, voice actors, tracklist). |
| **Sources** | Which repositories are connected. The local catalogs and optional tools are under **Maintenance → Tools & catalogs**. |

Every release in a preview gets a status:

- **New** — not in your library; selected by default.
- **In library** — already there and identical; unselected.
- **Updates available** — matched (by source entry, catalogue number or title) but
  some fields differ. Click it to see the differences. Importing updates the
  source fields only; **owned, formats, rating and notes are never overwritten.**

Inside a CD, **Compare with source** re-checks that CD against its rukoji entry.

**Rescan folder for files** (the CD's `⋯` menu) looks in the linked audio folder for files added since the
import — a new bonus voice file, an extra track — and adds them to the tracklist. It also reads the CD's
source page (DLsite etc.) and uses its titles where a file matches, but a file the page doesn't list is
still added (marked **file** in the tracklist). Nothing is ever removed or reordered.

**Maintenance → Check rukoji for updates** asks rukoji for every release posted or edited since
the last check (the first check goes 30 days back; pick any date to look further). The usual
preview opens, grouped: new CDs in a series you already have and edits to CDs you imported are
ticked; brand-new series are listed but left unticked. Notices, guides and monthly release lists
are left out. The checkpoint (`data/rukoji_updates.json`) only moves forward once you import, so
closing the preview shows the same releases next time. Code: `src/core/rukoji_updates.py`.

## Wishlist (price watcher)

The **🛒 Shopping** menu has two lists; **🛍️ Library wishlist** (switch at its top) watches the prices of CDs you want to buy. In a CD's detail panel press
**🛍️ Add to wishlist**; any DLsite, STELLA PLAYER, SKiT Dolce, BOOTH, animate, Gamers,
Stellaworth, DiGiket, Gyutto or FANZA link the CD already has is picked up as a store to watch, and you can
paste more links per CD (the same CD on two stores shows the cheaper in-stock one).

- Each item shows the best price now, the sale percentage and end date, stock, and when it was last checked.
  The tab re-checks anything older than 12 hours when you open it; **Refresh prices** checks everything.
- Tags: **−30%** on sale, **ends in N days**, **★ lowest I've seen** (that store's price has moved and is at its
  lowest of your checks), and **≤ your ¥…** when it is at or under the price you said you'd pay.
- Price history is what this app has seen on its own checks, so it fills in over time. Prices and sales appear
  only in this tab, never in the library.
- **Bought it** marks the CD owned and takes it off the list. Code: `pricewatch.py`, `src/static/wishlist.js`.

## Shopping

The **🛒 Shopping list** (first switch in the Shopping menu) is a price-watched list that doesn't need a CD in your library. Paste DLsite links or
RJ / BJ codes (several at once, one per line) and each becomes an item with its title, cover, current price,
sale percentage and end date, and stock. STELLA PLAYER, SKiT Dolce, BOOTH, animate, Gamers,
Stellaworth, DiGiket, Gyutto and FANZA links work too.

- Open an item for its **price history** (a step chart plus every change this app has seen), the lowest price
  seen, the last sale, a "buy at or under ¥…" target and a note.
- Items older than 12 hours are re-checked when you open the tab; **Refresh prices** checks all of them.
- History comes from this app's own checks, so it grows as you refresh. Code: `shopping.py`, `src/static/shopping.js`
  (page readers shared with the Wishlist in `pricewatch.py`).

## Second-hand search

The **🔎 Second-hand** switch in the Shopping menu looks for one item on resale sites (for tokuten and rarer CDs).
It runs **only when you press Search**, or **🔎 Find second-hand** inside an open Wishlist or Shopping item. Opening
the tab, or anything in the background, never searches.

- Reads Surugaya, Book-Off, Yahoo Auctions and Rakuten search pages. Mercari only renders results in a browser,
  so it (and any site that refuses a request, as Rakuten sometimes does) gets an **open search** link instead.
  To read Mercari too, run `src\bats\install\install-mercari-browser.bat` once (a background Chromium, about 150 MB).
- Each listing shows price, postage where the site shows it, condition, auction bids and end time, and a match
  score: other volumes, other series, lots, goods and "may not be the CD" are flagged and tucked under
  **Show weaker matches**. The **cheapest clean match** is called out on top.
- Typing `cv.name` after a title is fine: the name only improves the match score, it isn't searched.
- A reading is reused for 3 hours (**Search again** forces a fresh one).
- Results are a snapshot kept in their own table. They never write to the price history or the lists' prices.
  Code: `src/core/secondhand.py`, `src/static/secondhand.js`.

## Scan folder to add

**+ Add CD → Scan folder**, then **Browse…** (or paste a path) and **Scan**. Nothing
on disk is copied, moved or changed.

Sub-folders that are parts of one work stay with it, in this scan and in Main
Collection: with-SE / without-SE versions (SEあり, 本編SE無し, noSE, 効果音なし),
main story and bonus folders (本編, 特典, DL特典, おまけ, キャストトーク), formats
(MP3版, wav, flac), discs, and folders holding only images or text (イラスト, スチル,
台本, 作品について). The track list comes from the main story with SE. Libraries
scanned before this can be fixed with **Maintenance → Fix works split into
sub-folders**. The rules are in `src/scanning/folderparts.py`.

How the folder tree is read:

```
Corpse Hearts\                     series folder: its name picks the series
  AUDIO\                           generic names (AUDIO, MP3, FLAC…) are skipped
    1stNight NIGHT PRINCE リジィ\   release: a folder with audio in it
      Sample Voice\                extras inside a release stay part of it
    特典CD「…」.wav                  a loose file is a release of its own
  Covers\vol1.jpg                  volN.jpg anywhere in the series folder = that volume's cover
BRIDE of PRINCE\Vol.02\Disc 1\ Disc 2\   disc folders belong to their release
```

- **Series.** The nearest folder above a release whose name fits a series in your
  library or a local catalog. It ignores symbols, a plural "s", list numbers
  (`01 Criminale!`) and dates (`[2019.09.25] …`), and also finds a Japanese series
  name inside a longer folder name (`1st Season 新撰組 黙秘録 勿忘草` → 勿忘草). It
  looks up to two folders above the one you scanned, so scanning `Corpse Hearts\AUDIO`
  still knows the series. Each folder has a series dropdown if the guess is wrong.
- **Releases** are then matched inside that series only, by:
  - volume (`Vol.2`, `2nd Night`, `第二巻`, `#02`, `Ch.1`, `Vol.Ⅲ`)
  - character or voice actor name (`リジィ`, `CV.木村良平`)
  - catalogue number (`KDSD-00881`)
  - title, from the folder name or the album tag

  A sub-series folder (`Dance with Devils -Charming Book-`, `MOTTO LIP ON MY PRINCE`,
  `Criminale! F`) has to match the CD's title too. Without a series folder, a release is
  looked up by catalogue number and title across everything.
- **Statuses:**
  - **Add as owned** / **Mark owned:** sure matches, ticked.
  - **Check match:** a likely CD that you confirm by ticking it, or with **Accept
    suggestions** for the whole folder.
  - **No match:** use **Search…** to look it up, or **➕ New entry from the files**,
    for store bonuses no catalog lists.
  - Bonus, PV, sample and song folders are only matched by title or catalogue number.
- **Compare ▾** puts your files next to the matched CD: volume, catalogue no., track
  count, length, release date, format, track titles and cover. Embedded tags need
  `mutagen` (installed by tools\run.bat). Without it the scan still works from folder and
  file names.
- **Adding** marks every CD **owned**, saves its folder (rescans show it as
  **Linked**, and the CD gets a **📁 Open folder** button), and ticks **CD** for
  lossless rips (WAV/FLAC) or **WEB RIP** for MP3/AAC. A missing cover comes from the
  folder. Nothing is ever marked not-owned, even when a folder disappears.

## The Player tab

Any CD with a linked audio folder (from **Scan folder**, or linked on the
Transcription tab) plays in the **Player** tab; ▶ on a Library card opens it there.
- Pick the CD at the top left; its tracks are listed under the cover. Click one to
  play it, with its transcript following along.
- **Read along** shows the whole transcript and keeps the current line centred
  (**Follow**); click a line to jump to it. **Listen** shows one large line at a time
  with the next one underneath.
- **日本語 / JP + EN / English** appears once a track has English subtitles.
- **A− / A+** text size, **⛶ Full screen**, speed (0.75×–2×) and volume.
- Keys: **Space** play/pause, **← / →** 5 s (with Shift 15 s), **[ / ]** previous/next
  line, **N / P** next/previous track, **F** full screen.
- A small player follows you to the other tabs while a track is loaded.
- The app remembers the CD, track and spot you were on, and opens there next time.
- **Transcripts** are the track's `.srt`, `.vtt`, `.lrc`, `.ass` or script `.txt`
  (the same name, beside it or in a folder under it), read in UTF-8, UTF-16 or
  Shift-JIS. Make missing ones on the **Transcription** tab.
- **Formats:** MP3, M4A/AAC/M4B, WAV, FLAC and OGG/Opus play directly. APE, WMA,
  WavPack, TTA and DSF (and anything else the browser refuses) play once
  [FFmpeg](#optional-tools) is installed: the first play converts the track to FLAC
  (MP3 for WMA), kept in `data\cache\converted`; your files aren't changed. Archives
  are unpacked the first time the CD is opened.
- **Files whose name lies about them:** some rips are an `.mp3` that is really an
  AAC-in-MP4 file with an MP3 tag glued on the front. The app looks past the tag and
  plays / transcribes the real audio instead of failing (a genuinely damaged file says
  so in plain words).

## Listening history

The Player (on the PC and on the phone) keeps a log of what you listen to, and every CD gets a status:
**Unheard**, **In progress** or **Finished**.

- A CD is **Finished** once every *story* track in its audio folder has been played. Cast talks, cast comments,
  free talks and after talks (キャストトーク, フリートーク, コメント…) are logged but not needed. Copies of a track
  (WAV + MP3, with and without SE) count as one track.
- A track counts as played when you've heard about 90% of it, or played into its last 30 seconds having heard
  most of it. Only time actually played counts: seeking forward over a part isn't hearing it. A track can be
  finished over several sittings.
- **Library:** a ring with "3/7" on In-progress covers and a ✓ on Finished ones; a **Listened** filter; sorts
  **Recently listened** / **Least recently listened**; and a **Continue listening** row on top that opens the
  Player where you stopped.
- **In a CD:** where it stands ("Finished 30 Oct 2026 · listened 3 times · last 4 days ago") and a menu to
  **Mark finished**, **Mark unheard** (starts it afresh; the log is kept) or go back to **Auto**. In the Player,
  heard tracks get a ✓, partly heard ones a small bar, cast talks an "extra" label.
- **CDs you heard before:** select them and press **✓ Mark finished** in the selection bar.
- **Phone:** what you play on Otome Lite (streamed or downloaded) is sent with its next sync, and the phone's
  library shows the PC's status. The spot you stopped at is shared too: the Player opens on the newest one.
- History is stored in the library database (`listens`, `listen_state`), kept by **Backup**, moved along when
  duplicates are merged, and removed with a deleted CD. Code: `src/core/listening.py`.

## Optional tools

Some features use extra programs when they're installed. Nothing needs them. Their
status is under **Maintenance → Tools & catalogs**.

| Tool | Adds |
| --- | --- |
| **FFmpeg** | Playing APE, WMA, WavPack, TTA and DSF files (and OGG in older Safari), and **Maintenance → Convert audio**. |
| **7-Zip** | Unpacking `.7z` and `.rar` CDs (`.zip` needs nothing), and password-protected zips from **Zip and Export**. Free. |
| **WinRAR** | The same for `.rar`, if you already use it instead of 7-Zip (trial software). |

To install one, click **Install…** there, or double-click **src\bats\install\install_tools.bat** in the
app folder. It opens in its own window and:
- lists each tool and whether it's installed
- asks before installing anything, using **winget** (Windows' own package manager),
  which shows the package's licence terms for you to accept
- tells you where it put the tool

Restart the app afterwards. Without winget, it prints a download link instead. You
can also put the program (e.g. `ffmpeg.exe`) in a `tools\bin` folder inside the app
folder by hand. The app also finds tools on your PATH and in winget's own folders.

Adding a tool later means adding one entry to `TOOLS` in `src/audio/optional_tools.py`.

## Browsing

- Search matches title, Japanese title, VA (romaji or Japanese), character, label,
  series, catalogue number, scenario writer, illustrator, other staff, notes.
- Filters: label, series, voice actor, type, audience (All-Ages / Adult), length,
  tag, owned and more.
- Sort by title, release, series order, recently added, rating, length. Group by
  series, label, voice actor, year, type or audience. Grid or list view.
- Type and audience are fixed lists, and a runtime is a real length ("64:12",
  "64 min", "63:52 / 62:00" for two discs). Whatever a source or an older library
  calls them is translated when it is saved (`src/core/facts.py`): "Bonus CD" is
  Tokuten, "BLCD" is Drama CD with the tag BL, "R-18" is Adult. Words that fit
  nowhere become a tag.
- A release date can be a day (2019-05-22), a month (2019-05) or a year (2019).
  A date, rating or series order that can't be true isn't saved: the form says
  why, and an import leaves only that field out (`src/core/fields.py`).
- **Edit details** has one voice per line, "Name / 日本語名 as Character". Only
  what you change is saved, and an import won't overwrite it.
- In a CD: toggle **In my collection**, mark **CD** / **WEB RIP**, rate, add notes,
  click a tag to filter by it, or a series, label, writer, illustrator or voice
  actor to open their page in **Browse**. **Translate** machine-translates the
  Japanese title, tracklist and story (cached after the first time). The ⚙
  next to it picks how: a web service (Auto, Google, MyMemory, or DeepL with
  your own free API key) or a **local LLM** — LM Studio, Ollama, KoboldCpp,
  Jan, text-generation-webui or any OpenAI-compatible server. Start the
  server, pick a model from the list, press Translate.

### Browse

**Library → Browse** shows the library by **Voices**, **Characters**, **Series**,
**Labels** or **Staff** (writers, illustrators, authors, directors, producers,
music): one card per name, with how much of it you've heard. Search and sort them,
and count only the CDs you own or the whole library.

- A name's page lists its works, with links to the series, labels, staff and
  cast around it. Works you don't own are faded.
- A series' page lists its CDs in order, season by season, gaps included.
- A character belongs to a series: the same name in two series is two characters.
  A character's page shows who voices them and on which CDs.
- **Show in Collection** filters the Collection by that name. Staff and characters
  have no filter of their own there, so it searches for the name.
- **Join spellings…** on a name's page makes one name of several ("Rejet" and
  "REJET", アヤト and 逆巻アヤト). Tick the others and choose the spelling to keep:
  every CD gets it, and so do later imports. **Take apart** puts the old spellings
  back at any time, except on CDs you changed yourself since then.
- When names look alike, the list says so. **Check them** shows them in groups:
  **Join**, or **Not the same** if they shouldn't be suggested again. Nothing is
  joined without you. Code: `src/meta/names.py`.
- Two names in one scenario or illustrator field are two people when `、` is
  between them. Other marks (`/`, `・`, a comma) are left alone, as they can be
  part of a name.

## Audio and transcripts (Whisper)

Every CD can be linked to the folder holding its audio files (**Audio &
transcripts** at the bottom of a CD: *Choose folder…* or paste a path). The
app then lists every audio file in it, including subfolders, plays them, and
transcribes Japanese speech into Japanese subtitles with
[faster-whisper](https://github.com/SYSTRAN/faster-whisper).

- **Setup (optional):** Whisper isn't part of the normal install — tools\run.bat
  never installs it or downloads a model. Double-click **`src\bats\install\install-whisper.bat`**:
  it installs faster-whisper (~1 GB), then asks about each model (answer `y`
  for the ones you want; the default is no). Restart tools\run.bat afterwards. Run
  it again any time to add another model, or name them directly:
  `src\bats\install\install-whisper.bat kotoba-v2 large-v2`. An NVIDIA GPU is used
  automatically; without one it runs (slowly) on the CPU.
- **Models** (pick an installed one in the CD view; it's remembered):

  | Model | Download | Notes |
  | --- | --- | --- |
  | Whisper large-v2 | ~3 GB | Most reliable on whispered / breathy drama CD speech. Default. |
  | Whisper large-v3 | ~3 GB | Newer, but makes up more lines on quiet passages. |
  | kotoba-whisper v2.2 | ~1.5 GB | [kotoba-tech](https://huggingface.co/kotoba-tech/kotoba-whisper-v2.2)'s Japanese-trained distillation of large-v3, about 6x faster. Uses their recommended 15 s windows. Has no faster-whisper build, so the installer downloads the official weights and converts them (one-time; installs transformers + torch) into `data/models/`. |

  Models come from Hugging Face and live in its cache
  (`%USERPROFILE%\.cache\huggingface\hub`); delete a model's folder there to
  remove it. The app never downloads one itself — models that aren't
  installed show as *(not installed)* and can't be picked.
- **Transcribe N without transcript** does only the tracks that have no
  subtitle file yet. A track counts as transcribed when a `.srt`, `.vtt`,
  `.lrc`, `.ass` or script `.txt` with the same name exists anywhere in the
  folder (`01 Track.srt`, `01 Track.wav.vtt`, `Script Track.wav.txt`).
  **Transcribe** / **Redo** on a row does a single track.
- **From the Library**, press **Select** (or Ctrl/Shift+click), choose CDs and press **Transcribe
  selected**: their tracks without a subtitle file are made as usual. If any of
  the chosen CDs already have subtitles, it asks first — **Re-transcribe all**
  redoes every track of those CDs with the current model and settings (the run
  each track had is kept under Variants when the model changed; with the same
  model it is replaced), **Only the unfinished** just fills the gaps.
- **Options** (timing and decoding):
  - *Skip silence (VAD filter)* — removes pauses, breathing and music first;
    fewer made-up lines and less timestamp drift.
  - *Word-level timestamps* — aligns each word so lines start and end on the
    speech; word timings are saved as `.words.json` in `data\transcripts`.
  - *Condition on previous text* — uses earlier lines as context; smoother,
    but errors snowball on long tracks. Off by default.
  - *Beam size* (1–10, default 5) — lower it if output repeats itself.
  - *Batch size* — 8–16 decodes several chunks at once on a GPU (needs VAD).
  - *Hint names from this CD* — gives Whisper the Japanese title, series and
    character names so it spells them right.
  - *Check for invented lines* — catches Whisper writing text over silence:
    YouTube-style credits, copies of the prompt, and lines it was barely sure
    of. Credits and prompt copies are removed; a whispered line is kept and
    marked unsure in Compare SRTs, so a quiet passage shows up as a line to
    check instead of a gap in the subtitles.
  - *Prefer the no-SFX mix* — when a track exists with and without sound
    effects (`SEなし`, `no SE`, `no SFX` in the file or folder name), only
    the preferred copy is transcribed.
  - *Save .srt next to the audio* — otherwise (or if the folder is read-only)
    transcripts go to `data\transcripts`.
- Click ▶ to play a track; its transcript scrolls along and clicking a line
  jumps there. Only one transcription runs at a time; others wait their turn,
  and a badge in the header shows progress.

## Search for metadata (selected CDs)

Press **Select** (or Shift+click a CD) to start a selection, then **Select unmatched** adds every CD
shown that isn't linked to a source yet: manual entries, rows from your import
file and CDs made by *Scan folder to add*. **🔎 Search for metadata** looks each
selected CD up in the local catalogs and, if ticked, every online source,
and ranks the hits the way *Scan folder to add* ranks folders: catalogue no.,
title, series volume, character and voice actor names. A sub-series in the
title (Dance with Devils *-Charming Book-*) rules out the other sub-series.

The review list shows the best match next to each CD, what it would fill in,
and a menu with the other matches. **Match** rows that add something are ticked;
**Possible match** rows aren't. Where your CD already has a value and the
match has a different one (title, release date, label, tracklist, cast, cover…),
**N fields differ** opens both versions side by side: yours is selected, so
nothing you entered changes unless you pick the found version (or **Use all
found**). Picking one ticks the row. **Apply** fills fields that are empty
(notes, ownership and anything you didn't switch stay as they are), adds
missing tags, Japanese VA names, characters and the cover, and links the CD to
the matched entry. A CD with no source becomes that site's entry, so
**Compare with source** works for it afterwards. With *Also fill gaps from other
sites' entries for the same CD*, every site listing the same CD (same catalogue
no., or same title and volume) fills what the picked one lacks: e.g. the
catalogue no. from SKiT Dolce and the illustrator from otomex. Entries another
library CD already uses are left out; use **Scan for duplicates** for those.

## Where data lives

```
data/collection.db            your library: all CDs, voice actors, tags
data/covers/                  downloaded / uploaded cover images
data/catalogs/catalogs.db     the offline catalogs (every source's CDs, permanent)
data/archive/                 raw pages downloaded while building catalogs
data/transcripts/             transcripts that couldn't be saved next to the audio
data/JSONS/                   scraped catalogs and raw JSON files
data/LOGS/                    scrape, build and desktop logs
data/addons/python/           optional Python packages installed by the desktop app
data/*.json                   settings (Anki, Jiten, backup, mobile, uploads…)
```
Back up the first two and you've backed up your library; back up `catalogs.db`
and `archive/` too to keep the offline catalogs without ever re-downloading.

## How the rukoji importer works

rukoji.com is WordPress, so the importer uses its JSON API
(`/wp-json/wp/v2/tags`, `/posts?tags=<series id>`) rather than scraping pages.
Series, label, VA, scenario and illustrator come from rukoji's tags (VA tag
descriptions give the Japanese names), the audience and the BL tag
from its categories, and the CD Info / tracklist / bonuses / links / story are
parsed from each entry by `src/importers/rukoji.py`.

## How the TEAM Entertainment importer works

team-e.co.jp has no data feed, so `src/importers/team_e.py` reads the HTML:
`/titlelist/` for the series list, `/titlelist/<series>/` for its discography,
and each release page for date, cover, catalogue number, characters + voice
actors (`バルト（CV.小野友樹）`, romaji from the artist link), staff, story,
store bonuses and tracklist. Pages are fetched one at a time with a short pause,
so a series takes a few seconds. Music-only releases on a series page (theme
song albums etc.) are shown but left unticked.

Voice actors are matched across sources by their Japanese name, so
"Kimura Ryohei" (TEAM) and "Kimura Ryouhei" (rukoji) become one person.

Searching works off the site's own search page (`/?s=…`), which lists the same
`.cd_box_inner` items the series pages use: title, release date, price, thumbnail,
the `役名（CV：声優）` line and the format icons. Every hit becomes a candidate, and
the catalogue number is the page's URL (`/xfcd-0110/` → XFCD-0110), so a hit can be
matched to a CD before its page is opened. An all-source search is not allowed to
open product pages, so it stops at those hits; the page is read the moment the
record is saved (import, or **Apply** in Search for metadata), filling in story,
tracklist, staff and bonuses. Searching TEAM on its own reads the first few pages
straight away.

## How the DLsite importer works

Two sources, searched live: **DLsite Girls** (`/girls/`, doujin voice works,
`RJ…`) and **DLsite がるまに** (`/girls-drama/`, commercial drama / situation
CDs as downloads, `BJ…`). `src/importers/dlsite.py` uses the same JSON calls the
site's own pages make: `/fsr/ajax/` for search and series (only audio works,
so manga and games never show up), `/product/info/ajax` for series (title id,
volume), age rating and BL flag, then each work page for date, circle/brand,
voice actors, scenario, illustrator, genres, cover, story and tracklist.
Tracklists come from DLsite's own track block when there is one, otherwise
from the description text (`Track1(08:14)`, `◆トラックリスト` sections), so a
few works whose tracklist is only an image come in without one.

Paste a work link (`…/work/=/product_id/RJ….html`) or a series link
(`…/fsr/=/title_id/TITLE…/`) under **From a link**. English editions are
separate series on DLsite and are marked "(English edition)".

## How the ステラプレイヤー importer works

stellaplayer.jp (Stellaworth's download store) is an empty page shell that
loads everything from a public GraphQL API (`https://api.stellaplayer.jp/graphql`,
no login), so `src/importers/stellaplayer.py` asks it directly, the way the
rukoji importer uses WordPress's API. One call returns every field, cast
included (voice actors, scenario and illustrator are tagged separately by the
site), so search, links and series are quick. "Adult" comes from the
description (18歳以上推奨 …), because the site's own adult flag is never set.
Track lengths aren't published.

The site has no series pages, so without a local catalog the first series
import reads the whole list once (~15 s) to find each series' works.

To save the whole store (~2,300 works, 23 requests, ~13 MB) as raw JSON and
turn it into an offline catalog:

    cd src
    python -m importers.stellaplayer             → ..\data\JSONS\stellaplayer_all_cds.json
    python -m importers.stellaplayer --fresh     start over instead of resuming
    python tools\build_catalog.py stellaplayer         that file → data/catalogs/catalogs.db

`tools\build_catalog.py stellaplayer` (or **Build** in the app) only converts the
file — it downloads first when the file is missing or unfinished, or on
"start over". Once built, search, links and series come from the catalog
with no connection; a product newer than the catalog is still found by its
link. Re-running the dump updates the file, and the catalog picks it up on the
next search.

## Local catalogs (otomex, REJET, otome18x wiki)

These sources are scraped **once** into a permanent database on your PC,
`data/catalogs/catalogs.db`, and from then on searched and imported **without
any connection** (only covers are downloaded, when you import a CD). A catalog
is a search database only — building or loading one never adds anything to
your library; a CD from it is added only when you import it (By series, From a
link) or Scan folder matches it to your files. These
sources never fall back to the website: a CD that isn't in the catalog says so.
Saving only adds or updates CDs — nothing is ever deleted, so a stopped, failed
or "start over" build never loses what was already saved.

| Catalog | What's read | Kept |
| --- | --- | --- |
| otomex.net | archived list pages 乙女向け / BL / 女性向け, series pages, gaps, then every CD page | all ~3,100 CDs, with tracks, story, cast |
| 女性向けシチュエーションCD Wiki (wikiwiki.jp/otome18x) | the page list, then every CD and シリーズ page's wiki source (voice actor, staff, label and genre pages are skipped) | 18+ women's situation CDs: staff (P / D / scenario / illustration), cast with characters, runtime, track list, shop bonuses, genres, story and character profiles, and the DLsite / pokedora / FANZA / Amazon ids each CD is sold under. The wiki has no covers; the cover link comes from the CD's DLsite or Amazon listing |
| REJET | offline only, never the web (no rejet.jp, no Wayback Machine): a friend's **REJET DRAMA CD TRACKER** — her scrape of every rejet.jp/works series, kept as `data\JSONS\rejet_works_catalog.json` (titles, dates, prices, blurbs, official sites, cover links) — plus her search scrape in `data\JSONS\rejet_unshared_catalog.json` for the few CDs the tracker lacks. Refresh the tracker with `tools
ejet_works_import.py <catalog_data.js or drama_cd_collection_tracker.html>`, then rebuild | CD and 配信 releases — games, DVDs, books skipped (no track listings). Cover links point at rejet.jp, so they stay blank while it is down; search for those by hand |

pokedora is switched off for now (its Wayback copy can't be scraped reliably yet); the
importer is kept in `src/importers/pokedora.py` to switch back on later.

**Maintenance → Tools & catalogs** shows, for each catalog, how many CDs it holds and what share of
them have cast, synopsis, tracks, series, label and a cover link stored.

Build them with **src\bats\metadata\build_catalog.bat** (all of them; or `src\bats\metadata\build_catalog.bat otomex`
for one) or **Maintenance → Tools & catalogs → Build all catalogs**. Builds save after every
page: stop any time and run again to resume. Rough times: REJET seconds,
otomex several hours (every CD page is read). The Wayback
Machine blocks for a while when asked too often (HTTP 429); builds wait it out
and the console shows each wait and each CD as it is saved.

The otome18x wiki answers only about 5 page reads a minute (then HTTP 429,
"アクセス確認中", for a while), so its build reads one page every 10 s and takes
most of a day for its ~5,000 CD and series pages. Pages whose name matches a CD in
your library are read first, so your own CDs are covered within the first minutes;
stop it whenever you like and run it again later to carry on. Build it on its own
with `src\bats\metadata\build_catalog.bat otome18x`.

**Matching by store id.** A CD's DLsite code, pokedora product id (new store and old
r.pokedora), FANZA id or Amazon ASIN — read from its links, source and catalogue
no. — is matched against the same ids in every catalog, so Search for metadata
and Scan folder find the wiki's entry for a CD you bought on pokedora even when the
titles are written differently. Nothing contacts pokedora for this, so it works
without the VPN.

Covers aren't downloaded while building — only when you import a CD. Missing or
placeholder covers ("no image" pictures, or the same picture showing up for
several different CDs) are left blank so you can add your own with
**Change cover**.

### HIBIKIFORUM from a scraped file

Put `hibikiforum_all_cds.json` in the `data\JSONS` folder (shape `{"source", "scraped_at", "cds": [...]}`)
in the app folder or in `data\catalogs\`. The app converts it automatically
into the offline catalog database the first time you search, and again whenever
you drop in a newer file. Tags: BLCD → BL, Situation CD → Otome, R-18 → Adult;
series are rebuilt from the wiki's Prev CD / Next CD links. Only the
`_all_cds` file is needed — `hibikiforum_cds.json` is a subset of it.

### Your own import file (otome-cd-import.zip)

The snapshot from `otome-cd-import.zip` (`data\cds.json`, also accepted in
`data\imports\`) shows up as the **My import file** source: a searchable
reference catalog of its Rejet works and DIABOLIK LOVERS items. Nothing enters
your library until you import it. Store-bonus discs are typed **Bonus CD**,
CDs you marked wanted get a **Wanted** tag, owned ones switch on
"In my collection" when imported, and "have audio" is ignored. Covers are used
only if the image exists under the app folder (`covers\…`). `tools\build_db.py`
from the zip only rebuilds that snapshot and never touches `collection.db`.

Rebuild the snapshot (after changing anything in `raw\`) with:

```
python tools\build_db.py raw raw\dl_catalog.json data data\catalogs\catalogs.db
```

It also writes `data\import_report.md`, which lists every row a check flagged.
The scraped data isn't trusted as-is:

- **Rejet scrape** (`raw\rejet_unshared_catalog.json`, checks in
  `tools\rejet_validate.py`): a CD found under several series searches appears
  once, in its official series, and its owned / wanted status becomes *unclear*
  when the listings disagree or it was found under another series. Singles,
  albums, OSTs and BEST discs are typed **Music**. "Tokutens only" series keep
  their Wanted mark, but their rows are regular releases, not Bonus CDs. Each row
  is compared with HIBIKIFORUM: matching pages add their link, type and cast (when
  the cast agrees), a different date is noted (the official date is kept), and
  series the scrape found empty are filled from it.
- **Spotify catalogues** (`raw\spotify\hypmic.csv`, `paralive.csv`, optional
  `*_recheck.csv`; checks in `tools\spotify_import.py`): one CD per Spotify
  release, tagged **All-Ages**. Releases with a Drama Track / Voice Drama part
  are typed Drama CD, the rest Music. Every release is checked for being part of
  the franchise, a complete tracklist, a single plausible release date, and
  presence in the recheck (missing ones are kept with a note).

## otomex.net through the Wayback Machine

otomex.net (closed) listed ~2,000 drama CDs from 2011–2015. `src/importers/otomex.py`
reads the archived pages from web.archive.org:

- **By series** searches otomex's series index (all sources are searched together).
- **From a link** accepts `otomex.net/cd/1050`, `otomex.net/cd/series/176`, or the
  same pages as `web.archive.org/web/…` links.
- The whole archive lives in the otomex **local catalog** (see above) and is
  only searched: a CD enters your library when you import it, or when Scan
  folder matches it to rips on your PC.

Each CD is categorised with otomex's own genre: 乙女向け → **Otome**,
BL → **BL**, 女性向け → **Women's**, plus **Adult** when the page marks it
18歳以上推奨. Its ジャンル line decides **Situation CD** vs **Drama CD** and is kept
as the description. Series, maker (→ label), illustrator, cast with characters,
release date and the Amazon cover come along too.

### When the same CD is on more than one site

A CD is matched across sites by catalogue number or Japanese title. If it's
already in your library from another site, an import only **fills in missing
details** (shown as "Adds details") and adds the other site's page as a link —
titles, voice actor spellings and other existing data are kept.

## Archives instead of folders

A CD's audio can be a `.zip`, `.7z` or `.rar` (also `.cbz/.cb7/.cbr/.tar/.gz`)
instead of a folder: **Choose archive…** in the CD's drawer, paste the archive's
path, or let Main Collection / Scan folder to add link an archive it found. The
archive is unpacked once into `data\archives\` the first time you open, play or
transcribe that CD (your file is never changed), then works like a folder.
Password-protected archives ask for the password. `.zip` needs nothing extra;
`.7z` / `.rar` need 7-Zip or WinRAR: install one under **Maintenance → Tools & catalogs**
(or run `src\bats\install\install-archive-tools.bat`).
Maintenance > Health lists unpacked copies no CD uses any more, to free space.

## Zip and Export

In a CD's detail panel, **🗜 Zip and Export…** (shown when the CD has a folder or archive linked) makes a `.zip`
of that folder's contents, e.g. `Corpse†Heart 3rd Night クー CV.豊永利行` → `CHCD-0003.zip`.

- **Folder to zip**: the CD's linked folder, or **Choose another folder…**. A CD linked to an archive zips its
  unpacked copy. The folder or archive is only read: **nothing is moved, changed or deleted.**
- **Name**: catalogue number, title + date (`Title (2019-05-22)`), your tag + title (`[tag] Title`), or a custom
  name. Characters Windows doesn't allow in file names become full-width (`／ ： ？`). A name that's taken gets
  ` (2)`, ` (3)` … — an existing zip is never overwritten.
- **Password** (optional, needs 7-Zip): **AES-256** (strong; opens in 7-Zip, WinRAR, Bandizip, macOS — not Windows
  Explorer) or **ZipCrypto** (opens in Windows Explorer, but weak). Zip passwords must be plain ASCII (letters,
  digits, spaces, keyboard symbols). The password is never saved.
- **Save in**: beside the folder by default, or any folder outside it.
- **Split for upload** (optional): when the finished zip is over **1.5 GB**, it is split into raw parts
  `name.zip.001`, `name.zip.002` … of at most 1.5 GB each, for upload hosts with a size limit. The full zip
  is not kept; all parts are needed to extract it (7-Zip opens the `.001` and reads the rest, or join them
  first). A zip of 1.5 GB or less stays a single file.
- The zip is written as `<name>.zip.tmp`, every file is checked (sizes, CRC, and the password with 7-Zip), and
  only then renamed. Stopping or an error leaves nothing behind. Code: `src/core/zip_export.py`, `src/static/zipexport.js`.
- **⬆ Upload** (once the zip is made, and in **📝 Create post…** opened from there): sends the zip to **Gofile**,
  **Send.now**, **Buzzheavier**, **1fichier**, **Pixeldrain** or **Vikingfile**, each into a new folder named after
  the CD (editable). Pixeldrain makes a *list* with that name instead of a folder (its filesystem folders need a paid
  plan) and Vikingfile makes the folder from the upload's path (it has no folder link to hand back); both still give
  the file's own link. The first finished link fills the post's Download link; **Use in post** swaps in another.
  A split zip's parts all go into that same folder, and all their links fill the post (one per line).
  Uploads stream from disk with progress and **Stop**, and keep going if the dialog is closed. Only zips the app made
  can be uploaded. A failed or stopped upload has **Retry**, which sends the same files to the same host and folder
  again. The keys (a pixeldrain API key, a vikingfile account hash — the code it signs you in with) go in
  **Maintenance → Tools & catalogs → Upload hosts** and are kept in `data/uploads.json` (only their last 4 characters
  are ever shown; never sent to the phone). Code: `src/core/uploads.py`, `src/static/uploads.js`.

## Shop and database sources

BOOTH, animate, Gamers, Stellaworth, Chil-Chil, DiGiket, Gyutto, FANZA,
Lovecul, CAnDY BIBInBA and HVDB are connected as sources (parsers in `importers\shops\`,
ported from dramacd-browser; wrapped in `importers\shop_sources.py`). Paste a
product link into **From a link**, or search them in **+ Add CD** and **Search
for metadata**. A search reads the full product page for the first 4 hits. Shop
bonuses (特典) land in Bonuses — only the ones you can listen to, so a shop that
also lists posters, bromides, badges or booklets contributes just its drama CDs
and voice tracks. Chil-Chil entries are tagged BL, and HVDB gives English titles
and romaji CV names for DLsite RJ codes.

A search from **+ Add CD** across *all* sources asks the shops for names only (a
page fetch per hit would make it crawl). Importing one of those hits reads its
product page first, so a CD added that way still gets its story, cast, tracklist
and release date. **Compare with source** re-reads the page in full and offers
what the CD is missing.

Stellaworth product text is one blob with labelled blocks — 【Story】, ■トラックリスト,
■スタッフ, 【キャスト】 — and those are split into Story, the tracklist, Scenario /
Illustrator / other credits, and the cast with its character names ("真田一虎（CV：寺島拓篤）",
"石川五右衛門：CV.八代拓", "・役名：声優" and plain name lists). The title comes from the
商品名 row, without the shop's 【CD】 prefix.

Lovecul (らぶカル, lovecul.dmm.co.jp) is DMM's women's doujin store. A search
looks at voice works on both its TL / otome floor and its BL floor (BL works
are tagged BL), and Lovecul-only bonus tracks go to Bonuses. Unlike FANZA it
answers from outside Japan.

FANZA and CAnDY BIBInBA take item links only. Some shops (FANZA, and at times
Chil-Chil, Gamers, animate, Gyutto) refuse requests from outside Japan or from
scripts; the rest still work and that site is reported in one word —
"unreachable" — instead of an HTTP status code and the URL it was fetching.
Melonbooks was switched off on 2026-12-10 for that reason: its WAF answered 403
to every request from here, so it never returned a single result.

## Adding another source

Subclass `Source` in `src/importers/base.py`, implement `search`, `series_releases`
and/or `fetch_url` returning records in the documented shape, and register it in
`src/importers/__init__.py`. The comparison and import pipeline (`src/core/library.py`) works
for every source automatically.

## Troubleshooting

- **"Couldn't reach rukoji.com"** — check your connection; the site may be down.
- **"Couldn't reach Send.now: Remote end closed connection without response"** — Send.now's upload node dropped
  the connection. The app retries Send.now's API calls and each upload part; if it still happens, try again or
  upload to another host.
- **Wayback Machine slow or refusing** — archive.org rate-limits busy clients; the
  importer waits and retries. If it keeps failing, try again later.
- **Covers missing** — the import still succeeds; use *Change cover* (hover the
  cover in the CD view) to upload one.
- **Parser tests** — run any of `tests/test_*.py` (rukoji, TEAM, otomex, otomex catalog,
  pokedora, REJET)
  check the parsers against saved sample pages. If a site changes its layout,
  these are the files to update.

## Japanese proofreading (local LLM)

Before translating, an LLM can check the Japanese subtitle itself for transcription
errors. In the Transcription tab, tick tracks and press **Proofread**, or use
**✎ Proofread Japanese** in a track's **⋯** menu. The local LLM selected in the
Translate options reads the current Japanese `.srt` together with the CD's details
(title, cast, characters, synopsis, track list, name hints) and its glossary. The
glossary's English side is useful here: it can show that a Japanese homophone
(for example `証人` where the intended word is `商人`) is a mis-transcription.

The pass fixes only clear transcription errors — wrong kanji, misheard names and
places, split words. It does not translate, reword, add or remove punctuation, or
change timing, cue count or cue order. A track with no change is not saved. A
changed track gets a new Japanese run with a timestamped `proofread (model) …`
label, the previous run stays in **Compare / switch subtitles**, and the English
made from the old Japanese is flagged for re-translation. Only standard Japanese `.srt` tracks
are eligible. Code: `src/audio/proofread.py`; the local LLM runs with thinking off for
this pass. After a run, the **Last proofreading finished** panel lists every changed
line with its **Before** and **After** text; that list is for the current app session,
while the runs themselves stay in Compare.

## English subtitles (web service or local LLM)

**🌐 English subs** in the Player (or **🌐 Subtitle Translation → Translate…** on the
Transcription tab) translates each transcribed track cue by cue into
`track.en.srt` beside the audio; the Player then shows the English under the
Japanese, or instead of it. Timings are never touched: every English cue keeps the
start and end of the Japanese cue it came from. The CD's glossary and tone notes
are sent with every request (see **Glossary & tone**); recent dialogue lines
provide the scene context (the whole-track summary is not sent).

Cues that Whisper cut in the middle of a sentence are trimmed to fit: a long line
is broken into at most two lines of about 42 characters (breaks at punctuation
first), and never loses a word. Lines that read as the narrator rather than a
character — a run of speechless lines with no quotes or question marks — are
marked as narration in the request, so the model doesn't give them a character's
"I" or "you". With a **local LLM** the model box preselects one that suits
dialogue: `hy-mt` translation models first, then a bilingual chat model; any model
the server offers can be picked instead. Code: `src/audio/subtrans.py`,
`src/audio/translate.py`.

### Glossary & voice notes

Two boxes under the Translate options hold what the translator is told about this
CD, and both are mined for you by **✦ Mine details + script** (local LLM):

- **Glossary** — one `日本語=English` per line. The English side is what an English
  subtitle would say, so it is the *meaning* of the term: `神隠し=spirited away`,
  `七不思議=Seven Mysteries`, `旧校舎=old school building`. Romaji belongs on
  people's names and the work's own title only (`ヒフミ=Hifumi`,
  `幽幻ロマンチカ=Yuugen Romantica`). A rule that only spells the word's sound
  (`神隠し=Kamikakushi`, `授業=Jugyou`) translates nothing, and the translator
  obeys a rule literally — so mining drops those and says how many it dropped
  next to the button. Typed rules are never touched.
- **Voice notes** — one line per speaker, written as an instruction rather than a
  description: the pronoun they use for themselves, what they call the listener,
  their sentence endings, their laugh, and what they must never sound like. Mined
  lines look like
  `ヒフミ (Hifumi): arrogant, teasing crow tengu — 俺 for himself, あんた／人間 for you, 〜ぜ／〜ねえ endings, laughs ふっふ; never sincere`. Add a `Listener:` line when the
  work speaks to "you", and a `Narrator:` line when someone narrates. A
  `Story of the game …` line (from **Pull from VNDB**) is passed as background
  instead.

  This shape is measured, not stylistic: a dedicated translation model
  (`hy-mt2-7b`) keeps a speaker's bluntness when the note spells out the Japanese
  markers, and ignores prose about mood, genre or theme completely — "the series
  name suggests a blend of eerie and romantic tones" changed nothing, while
  "calls her 人間, never sincere" changed the line. Words like *warm*, *slow-burn*
  or *melancholy* are for you, not for the model. The Japanese in a note is there
  to be read, not said: it is sent with "never copy their Japanese, their laughs
  or their wording into the output", because without that the model wrote おほほ,
  ふっふ and 人間 straight into the English lines.

Mining reads the CD's catalogue entry first (names, series, the work's terms) and
then its transcripts, a few minutes of dialogue at a time, keeping only terms that
come back in the script. The catalogue entry is never asked about voices — it quotes
nobody, and a model asked anyway invents them (`sugoi` gave ヒフミ 君 / 〜だよ /
わはは where the script has あんた / 〜ぜ / ふっふ); voice notes come from the
transcripts. `qwen3-14b` mines most thoroughly (a couple of minutes);
`sugoi-14b-ultra` is a few seconds and more selective. The glossary is also
editable by hand, and **Learn names as it translates** adds the spellings a
finished translation actually used. Code: `src/audio/vocab.py`,
`api/cds/<id>/vocab/mine`.

## Track summaries (local LLM)
On the Transcription tab, open **🌐 Subtitle Translation → Translate…** (or press **🌐 English subs**
in the Player), choose **Local LLM** and press
**Summarize**: the model reads each transcribed track and writes a short English
summary (what happens, who is in it, the mood, nicknames and terms) as
`track.summary.json` next to the audio (or under `data\transcripts\`). Each track
also sees the two before it, so the story carries over. The listener is assumed
to be a woman, the heroine: lines said to "you" are said to her, and the summary
adds her situation and how the characters treat her (CDs typed or tagged BL are
left out of this). The summary shows above
the subtitles for the track you're on, and a **Summary** pill marks summarised
tracks. Subtitle translation is not given the whole-track summary; it uses the
surrounding dialogue lines for context. Based on dramacd-browser's track summarizer.

## Tokuten tab

A collection of **game tokuten**: the 特典ドラマ drama CDs that come with a game's
pre-order or limited edition. **+ Add game tokuten** opens *Search for game*: type
a title (or a VNDB link / id) and pick the game. Its cover, developer, release
date and official page come from VNDB, and each release's notes are scanned for
bonus lines (特典, drama CD, limited edition…) offered as one-click suggestions
for the tokuten's title. Then fill in the drama's title, the edition and any
exclusive store, and mark it **Have** or **Want**. Games not on VNDB can be typed
in by hand. Entries are grouped by game; **+ Tokuten** on a game adds another.

Adding a tokuten shows it: its game's card opens and the list scrolls to it. The
"All / Have / Want" filter and the search box are remembered between visits, so
if one of them would hide the new entry the filter is cleared (the message says
so). Adding something that is already on the list — same game, title, store,
edition and folder — opens the existing entry instead of adding a second copy.

If the audio is a CD in your library (typed "Tokuten (特典)", or with 特典 /
tokuten in its title), link it from the row and **▶ Play** opens it in the Player.

Store and DLsite / situation-CD bonuses are not on this tab: they stay on each
CD's own page under **Bonuses**, with an **Obtained** checkbox per item.

## Extras tab

Each CD's page has an **Extras** tab for the non-audio things a purchase came
with: booklet and short-story PDFs, bromide and wallpaper images, video, the odd
`.docx`, and any other file in the CD's own folder. It reads the whole folder, so a
file at the root and one inside a 特典 / おまけ sub-folder both show; `.txt` files,
subtitles, `desktop.ini` / `Thumbs.db`, archive markers and the cover the app
already shows are left out. Images get thumbnails and open in a full-screen
viewer (← / → between files, click to zoom); PDFs open in the browser's own PDF
viewer (paging, zoom, search, print); video plays inline; `.docx`, `.zip` and
other files open with one click. Audio whose name or folder says it is a tokuten
(**500DL**, **ボーナス**, **お負け**, **おまけ**, **オマケ**, **特典** …) is
listed under **Voice tokuten** with a player, and a track that exists as both
`.mp3` and `.wav` appears once.

It needs no setup and writes nothing: the tab reads the folder when a CD opens
and keeps the result until you press **Refresh**, so clicking stars or tags
doesn't re-read the disk. A CD whose audio is a single file, one whose folder is
missing, and an archive that hasn't been unpacked yet each say so plainly. Code:
`src/scanning/misc_tokuten.py` and `src/static/misc.js`.

## Maintenance tab

The **Maintenance** tab (beside Library / Player / Transcription) has these pages:

- **Health & fixes** — counts duplicate catalogue numbers, missing/unused cover files, audio folders that no longer exist, unused voice actors/tags, orphan transcript folders and garbled (mojibake) text. Cover cleanup, title tidy-up, mojibake repair, orphan-transcript removal and **Fix works split into sub-folders** (one CD per work instead of one per SE version / bonus / image folder; ratings, notes and tags kept) show a preview and wait for **Apply**. *Mojibake repair* covers text read with the wrong code page — UTF-8 seen as Shift-JIS (`縺ゅ＞…`), UTF-8 seen as Latin-1 (`ã‚ã„…`) and the Windows-zip kind, Shift-JIS or UTF-8 seen as cp437 (`é╠…`, `πÇÉ…`) — in titles, shop text and track titles. *Fix track names* repairs the same garbling in file, folder and CD-folder names on disk, and the library follows the renamed folder.
- **Check all folders for subtitles** (on Health & fixes) looks in every CD's linked audio folder again for subtitle files added outside the app (for example by another player) and updates the Needs SRT / Has SRT list in Transcription. The same check for one CD is under its folder menu (`⋯` → **Check for subtitles**).
- **Fix series** (on Health & fixes) gathers three kinds of series fixes into one preview with a tick box per item:
  - *Missing series*: the same CD on another site, its folder, DLsite's own series for an RJ / BJ code, a series in your
    library (or with 2+ CDs in a catalog) that the title starts with, or other CDs without a series that share the title
    (Enemy Coupling Vol. 01 + vol. 03).
  - *One series, several spellings*: 『やさしい楽園』 / やさしい楽園, 渇愛軍人 / 渇愛軍人 特典トラック付. Pick the spelling to keep.
  - *Volume order*: Vol.2, Act.01, 第5日目… read from titles for CDs in a series with no order yet (not for franchises of
    25+ CDs such as DIABOLIK LOVERS, whose sub-lines each have their own Vol.1).

Only ticked items are written, and a series or order a CD already has is never overwritten. Code: `src/meta/series_fill.py`.
- **CV names** — voice actors that are probably one person under different romanizations: **Check them** opens the same window as in Browse, and **Joined spellings** lists what was joined, with **Take apart**. **Fill missing romanizations** reuses ones already in the library for the same Japanese name; **Pin canon spelling** locks a Japanese name to one romanization.
- **Deleted CDs** — CDs deleted with *Don't bring these back* (a tick box in the delete dialog). Import previews leave them unticked ("Deleted before") and Main Collection rescans skip their folders. **Allow again** removes the block.
- **Convert audio** — makes audio smaller (needs FFmpeg). Pick a folder, then:
  - **WAV → FLAC**: lossless. Each FLAC is decoded and compared with its WAV sample for sample before it's kept.
    32-bit float WAVs are skipped (FLAC can't hold them unchanged). CUE sheets are pointed at the new files.
  - **WAV / FLAC / AIFF → Opus or MP3**: lossy, with presets (Opus 96/128/160 kbps, MP3 V2/V0/320). Either
    **export copies** to another folder with the same layout (the library isn't touched; folder covers are copied too)
    or **replace the originals**. Each copy must decode without errors, be as long as the original (±0.2 s), have the
    same channels, not be silent, and follow the original's loudness over time (catches a wrong or garbled track).
    MP3s get ID3v2.3 tags so Japanese titles show in Windows Explorer; cover art goes into Opus too.

  Tags and embedded cover art are copied and checked. Files are written as `.part` and renamed only once they pass.
  Replaced originals are never deleted: they're moved to `<folder> (converted originals)` beside the folder, with the
  same layout, or left where they are. **Preview** shows sizes before anything runs; every run writes one JSON line
  per file to `data\convert_logs`. Transcripts keep working (they're matched by file name without the extension).
  Code: `src/audio/convert.py`.
- **Backup** — automatic backups to another drive (or, if you confirm it, the same one), plus export/import of the whole library as one JSON file.
  - Once a day (the first run of the day, or past midnight while the app is open) and right before bulk fixes
    (Fix series, metadata Apply, merges, title tidy-up, mojibake repair, Fix works split, joining spellings, Edit selected /
    deleting CDs, a JSON import with Replace), a snapshot goes to `Documents\Otome CD backups` on C:
    (change it there; a folder on the app's own drive is refused). Each snapshot holds `collection.db` (copied
    with SQLite's backup API, safe while the app runs, and including listening history, wishlist and tokuten),
    the `data\*.json` settings files and a manifest. Covers, tokuten covers and transcripts go to shared
    mirror folders beside the snapshots: only new files are copied, nothing is deleted from them.
  - Kept: the last 7 days, one a week for 4 weeks, and the last 10 made before a bulk fix. Only folders the app
    made are ever pruned.
  - If the drive isn't connected the backup is skipped (never moved to D:) and the page says so, as it does when
    the last good backup is more than 3 days old.
  - **Restore** on any row first backs up how things are now, then puts the library back without a restart.
    Code: `src/core/backup.py`.

## Folder layout

The root holds six folders and the Python entry points:

- `app.py` — starts the browser app; `update.py` — updates it (plus `conftest.py`, which keeps `pytest` inside `tests\`).
- `src\` — the application: Python packages, `static\`, `mobile\`, and `bats\` installers/scrapers.
- `data\` — your library, settings, catalogs, logs, JSON files and installed add-ons. The only folder you need to back up.
- `desktop\` — the Electron Windows app and its build scripts.
- `tools\` — launchers (`run.bat`, `update.bat`, `make-shortcut.bat`), scrape/build scripts, runtime tools (`bin\`), build staging (`build\`) and releases (`dist\`). Old releases can be deleted safely.
- `tests\` — the test suite.
- `docs\` — this guide, design notes, plans, session notes and screenshots.

`src\bats\install\` holds optional tools (FFmpeg, Whisper…), `src\bats\scrape\` the otomex/pokedora scrapers, `src\bats\metadata\` the catalog builder, and `src\bats\tests\` the test runner. `.claude\` holds local Claude Code skills and launch settings.

## Code layout

- `app.py` — web server entry point (`tools\run.bat`)
- `src/core/` — database, library, catalogs, collection, activity, genre tags, VA names
- `src/scanning/` — folder scanner, folder parts, duplicates, maintenance, archives
- `src/meta/` — metadata, bulk metadata, cover search, VNDB, tokuten
- `src/audio/` — player, transcribe/translate/proofread/subtitles/summaries/vocab, optional tools
- `src/importers/` — one module per metadata source; `src/static/` — browser UI; `src/mobile/` — Android app and iPhone screens
- `tools/` — scrape/build/release scripts; `tests/` — pytest suite; `docs/` — guides and specs

Modules import each other as `from core import db` (the app and tools put `src\` on `sys.path`). When running a module directly, run it from `src\` (for example `cd src` then `python -m audio.transcribe`) or put `src\` on `PYTHONPATH`.
