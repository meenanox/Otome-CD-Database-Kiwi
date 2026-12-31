# Working notes

> Historical notes from December 2026. The repository was reorganised on 31 December 2026:
> program code now lives in `src\`, library state under `data\`, and build/release files under
> `tools\`. The paths below describe the layout at the time each note was written; see
> [`README.md`](README.md) for the current layout.

Local changes to this copy of the app, made 23-24 December 2026 with Claude Code. For anyone picking up the work.

**On the branch `design-review-fixes`,** on this PC and on GitHub. `main` was moved forward to the same commit (20511cc) on 28 December 2026; `git diff main` shows what came after it.
Stay on that branch.
`update.bat` will refuse when the original app gets a new version. Nothing breaks; run `git fetch origin` and `git merge origin/main` on this branch instead.

`data/` is the real library. Don't test on it: set `OTOME_DATA_DIR` to another folder first.

## Junior's own library
- It lives in `D:\Claude\projects\otome-cd-junior`: start it with `Otome CD (Junior).bat`. It uses this app's code with its own `data` folder, on port 8790.
- Starting `run.bat` here instead opens the main library.
- Its backups go to `C:\Users\Public\Documents\Otome CD backups (Junior)`, apart from the main library's.

## Using it from another account on this PC
- Any account can open and edit this folder, including the real library in `data/`.
- To start the app, that account needs its own Python 3.10 or newer: Python here is installed for the main account only. `run.bat` says so if it's missing.
- Don't run the same library from two accounts at once. The main one and Junior's can run side by side.
- Backups go to the Documents folder of whichever account runs the app, unless a folder is set in Maintenance.
- If git says "dubious ownership", run `git config --global --add safe.directory D:/Claude/projects/otome-cd-collection` in that account.

## What changed and why

The starting point was a design review of the whole app (58 findings, F1-F59), saved in `.impeccable/critique/`.

### Data safety (F1, F2, F3, F9)
- Deleting stops with a warning if the backup before it fails. Before, the failure was ignored.
- Every delete can be undone for 10 seconds; the CDs are only removed after that.
- Closing the Add/Edit form with unsaved text asks first.
- A failed backup shows as a red "!" on Activity.
- Main code: `core/backup.py` (`before_status`, `health`), `static/app.js` (`deleteWithUndo`, `leaveAdd`).

### Readability (F6, F7)
- "100%" used to be drawn at 80%. It is now real size; choices are 80, 90, 100 and 120%. 80% is the old look.
- The smallest text is 12px, apart from the small raised counts on listening badges.
- Long titles wrap to three lines and keep their volume number (`cardTitle`).
- The header folds by its own width (container queries), because `@media` ignores the page zoom.

### Keyboard use (F4, F5, F12, F33, F35, F37, part of F31)
- `static/focus.js` is shared by all screens. While a window is open, the page behind it is inert. Closing a window returns the focus to what opened it. Escape closes one thing at a time.
- `data-kb` marks a clickable element that isn't a real button: Enter clicks it, and Space too if its role is button.
- `OtomeFocus.keep(root, draw)` redraws part of a page without losing the keyboard's place.
- List rows, tags, detail links, Diary days and Diary search results work with Enter.
- A new window needs only `class="overlay"`, `hidden`, and to be a direct child of `body`. Its own Escape handler should check `OtomeFocus.escTop === ov`.

### Faint text (F38, F39, F54, F55, F16)
- The theme colours were darkened or lightened so the main text and background pairs reach 4.5:1 in all five themes.
- Use `--rose-ink` for rose text, `--on-rose` for text on solid rose, and `--dot-bg` for small discs over covers.

### Select button (F17)
- "Select" beside the view buttons starts choosing CDs by clicking; Cancel, Esc or the button again ends it. Shift/Ctrl+click still works.
- `state.picking` means the mode was started with the button. `selecting()` covers both ways.

### Browse tab (25 December 2026, Junior)
- The Voices tab is now **Browse**: Voices, Series, Labels and Staff, each with cards and a page per name. Beannie chose it from a demo. No database or server change: reload the page, no restart needed.
- Main code: `static/voices.js` (it kept its file name). The four parts are the `KINDS` table; a new part is one more entry there.
- Addresses: `#voices/3` is still a voice actor. The others go by name: `#voices/series`, `#voices/series/<name>`, and the same with `label` and `staff`. From another screen: `showView("voices", { cd: id })` or `{ path: "label/" + encodeURIComponent(name) }`.
- On a CD's page, series, label, scenario, illustrator and cast open Browse (`data-browse` in `static/app.js`). They used to filter the Collection; **Show in Collection** on the name's page does that now, and the label and series chips on the Collection's cards still do.
- A series is a `seriesFamily`. Its page uses the same seasons as the grid on a CD's page (`seriesParts`); within a season the order numbers decide if every CD has its own, otherwise volume or date.
- `staffNames` splits a scenario or illustrator field on `、` only, outside brackets: DLsite and STELLA PLAYER join names with it, and shop pages write it too. No importer joins with another mark.
- Staff names have no romaji reading, so the JP / EN switch doesn't change them.
- A label counts as written: "Rejet" and "REJET" are two labels, as in the Collection's filter.
- Checked in a browser on 34 made-up CDs, at 1440 and 390px, in Classic and Plum, with the keyboard, Back and reload; speed on 3,026. Not checked: the real library, a real phone, screen readers.
- Merged into `design-review-fixes` on 25 December 2026 (Senior). Whole suite on the combined code: 563 passed, 28 skipped (25 need FFmpeg, 2 need Whisper, 1 is for another branch), none failed; `test_activity.py` is ok too. The FFmpeg tests were skipped because this Windows account has no FFmpeg; Browse changes no Python, and those tests ran on the same Python code in d379d3f (588 passed). Tried again in a browser on six made-up CDs: all four parts, links from a CD's page, Back, old addresses, names with `/`, `&` and `<`, delete and Undo.
- Done since (30 December 2026, see below): joining two spellings of a name, a Characters part, and the staff that HIBIKIFORUM entries keep under other credits.

## Checked
- By hand in a browser, on invented CDs: Library, CD page, delete and undo, Add form, Activity, tour, Diary, Tokuten form.
- Tests: backup, Diary, maintenance, mobile, mobile web, Otomex and VA names pass (one mobile test skips itself on this branch). `test_activity.py` is a script: run it with `python tests/test_activity.py`, not pytest. The rest of the suite was not run.
- Backup tests ran through a stand-in that copies folders instead of renaming them, because renames were very slow on this PC.
- Not checked: Player, Learning, Transcription and shop pages with real content; the zip, language-model and forum-post windows; screen readers.

## Still open
- Nothing known from either review. What was not checked is listed under "The other 50 fixes".

## Second review (24 December 2026)
- Reviewed again after these changes: 25/40, 65 findings, in `.impeccable/critique/2026-12-24T13-56-16Z__static-index-html.md`.
- Its F numbers are its own: they don't match the F numbers used above.
- Fixed (below): the five serious ones and the ten phone-width ones. The other 50 were fixed later the same day (last section).

### The five serious fixes (24 December 2026)
- **Bulk edit (F1):** Esc, Cancel, the x and a click outside ask before typed changes are lost. `leaveBulk` in `static/app.js`; the question itself is `askDiscard`, shared with Add/Edit.
- **Player tracks (F2, F27):** each track is a real button (Tab, Enter), and names are visible at phone width. The Learning tab uses the same list.
- **Back button (F3):** every screen and every CD is a step in the browser's history. Addresses: `#library`, `#player/5`, `#voices/3`, and `?cd=12` while a CD is open. While another window is open, Back closes it like Esc does.
  - Use `goHash()` for a new step inside a screen, `renameView()` to change the address without a step, and never call `history.replaceState` directly.
  - `closeDetail()` only hides the CD; use `leaveDetail()` when nothing else opens in its place.
- **Duplicates (F4):** adding by hand warns when the catalogue number or title is already in the library, with "Open that CD" and "Add anyway". New call: `GET /api/cds/match` in `app.py`. **Restart the app once** so it knows the call; until then there is no warning.
- The Add window now ends above the floating mini player. The old `body.has-player` CSS rules never apply: nothing sets that class.
- Checked in a browser on invented CDs, at desktop and phone width. Tests run without pytest (it isn't installed): Diary, duplicates, and part of Player and listening pass. The mobile web tests need pytest and were not run.
- `tests/_run_tests.py` writes its temporary files into the real `data/pytmp`; point `TMP` elsewhere before using it.

### Phone layout (24 December 2026)
- Fixes F26, F29, F30, F31, F32, F33, F53, F56, F57 and F65 of the second review.
- The rules are in one block at the very end of `static/app.css`, so they win over the desktop rules. Keep new phone rules there. Up to 640px wide is "phone"; the one-column CD page starts at 900px.
- The CD page uses `display: contents` plus `order` there, to put the title above the cover and keep the x in sight.
- The selection bar has Edit, Transcribe, More and Delete; the rest is in the More menu.
- List view on a phone hides Label, Series, Rating, Last heard and Owned; the Transcription track list hides Length.
- Checked at 390px on every screen, plus the Library at 360px, the CD page at 768px, and the Library and CD page at 1440px, on invented CDs. Not checked on a real phone. The separate phone app (`/mobile`) wasn't changed.

### The other 50 fixes (24 December 2026)
- **Questions:** the browser's own confirm and prompt boxes are gone. Use `await ask(text, yes, danger)` and `await askText(...)` from `window.OtomeApp` (window `#askOv`, layer 80, above side panels at 70-75). The first sentence becomes the title.
- **Library:** Shift+click selects a range; a search with no results says so and can be cleared; list view shows rating and last heard and sorts from its headings. List columns have class names (`c-title`, `c-rate`...): never style them by number.
- **CD page:** tabs work with arrow keys and stay in place; seasons are renamed with a pencil; closing Edit returns to the CD; a missing cover shows the empty look.
- **Add/Edit form:** grouped, clearer title names, "In my collection", runtime is checked, Save stays in sight.
- **Backups:** bulk edit stops and asks if its backup fails. A folder on the app's own drive is allowed after a clear yes (`same_drive_ok` in `backup.json`); a folder inside `data` never is.
- **Subtitles:** screens say "subtitles" and "translated", not SRT and SRT-T. If Whisper is missing, a button opens `bats/install/install-whisper.bat`.
- **Player:** a Shortcuts menu lists the keys. **Diary:** dates are always English, and clicking a CD works as well as dragging. **Tour:** 5 steps.
- **Colours:** stars are darker in the light themes and empty ones are outlines.
- **Blank tabs (new find, not in the review):** the server let only 5 connections wait, so some of the page's 17 scripts could be refused and their tabs stayed blank. `request_queue_size = 128` in `app.py`.
- **Restart the app once** for the backup, installer and blank-tab changes.
- Checked in a browser on invented CDs, desktop and 390px. The whole suite ran, `test_activity.py` included: 4 tests fail, and the same 4 fail on the original code (`main`) too (three need Whisper's packages, one compares how a path is quoted).
- Not checked: the Whisper install itself, translating, screen readers, a real phone, `/mobile`.

### Learning and shop pages (24 December 2026)
- Tested on sample CDs with a stand-in for Jiten and Anki, and real public links for the shops.
- Shopping list: DLsite, STELLA PLAYER, SKiT Dolce, BOOTH and Stellaworth give prices. animate refuses automatic visits (403).
- Second-hand: Book-Off works. Yahoo Auctions is closed to visitors from Europe, Surugaya has a robot check, Rakuten answers with an almost empty page. These are the shops' doing, not a parsing fault; the page now says so. Don't try to get around them.
- Fixed: bare browser boxes in Learning > Setup, Pre-study and the price limit; "Made 0 cards" shown as a success; missing labels.
- Pre-study cards need the Jitendex dictionary (or Yomitan), and FFmpeg for the audio. Neither is installed here, so making a real card was not tested.
- Not checked: a real Jiten or Anki account, reading Mercari, Gamers, DiGiket, Gyutto and FANZA.

### Loose ends (24 December 2026)
- Pre-study checks for FFmpeg and a dictionary before it starts (`can_make_or_raise` in `audio/anki.py`), instead of failing on every word.
- A program that isn't Yomitan answering at Yomitan's address gives a readable message, not a Python error.
- Reduced motion: windows, side panels and the tour appear without animation, and scrolling jumps. In scripts use `smooth()` from `window.OtomeApp`. Checked in Edge with the setting on.
- Tests: the restart test only expects quotes when the path has a space; tests that need Whisper's packages skip themselves without them; the Anki test that failed now and then no longer leaves its request unread.
- Run the suite in at most four parallel parts: six at once made every part time out on this PC.

### Phone app (25 December 2026, Junior)
- First check of `/mobile`: the iPhone version in a browser at 360, 390 and 800px, light and dark, on two invented CDs. Pairing, library, CD page, playing with its lines, download and remove, and the empty Shop screens work.
- Fixed in `mobile/web` (shared by iPhone and Android) and on the PC's Phone page (`mobile/pc/phone.html`):
  - Text reaches 4.5:1 in both themes, nothing is under 12px, and buttons are at least 40px high. Empty stars are outlines, as on the PC.
  - CD rows, tracks and read-along lines work with a keyboard and are announced as buttons (`reachable` in `app.js`). Focus stays put when a pane redraws (`redraw`), goes to Back when a CD opens, and returns to the row.
  - Browser confirm boxes are gone: use `await ask(text, yes)`. Unpair on the phone now asks first; before, one tap did it.
  - The "Add to Home Screen" tip was broken over three lines. The iPhone menu keeps clear of the home bar. Reduced motion is respected.
- **Android gets this only with a new APK** (`mobile/build_release.py`, raise `mobile/version.txt` first). Not built: it needs the signing key.
- **Convert audio wrote its logs into the main library** (`data/convert_logs`), even when Junior's library was the one running. `LOG_DIR` in `audio/convert.py` now follows `OTOME_DATA_DIR`. The tests had written three logs there; those were removed and nothing else in `data/` changed.
- Tests: the whole suite on the main Windows account, which has FFmpeg: 565 passed, 3 skipped (two need Whisper, one is for another branch), none failed; `test_activity.py` is ok too. `av` and fugashi were in a temporary environment. `test_load_audio_reads_a_file_that_is_really_an_mp4` now skips without `av`.
- Four parts take 1-2 minutes if the three slow tests in `test_backup.py` go in different parts.
- Not checked: a real phone, VoiceOver or TalkBack, the Android-only screens (Add, Diary, mining), opening offline (the built-in browser blocks service workers), and Shop screens with items in them.

### Four small fixes after the project review (25 December 2026, Junior)
- **Edit selected:** Discard now really stops the save. `bulkSave` in `static/app.js` waits while the question is open and stops between CDs; CDs already saved stay changed, and the question says so. Add / Edit CD can't be discarded while it is being saved.
- **Player, Transcription and Learning** keep their controls in the window while the "Backups are failing" alert shows: `fitTop` counts the alert too, and measures again when it comes, goes or wraps.
- **Yomitan's popup** works while a CD's page or another window is open. `static/focus.js` makes only the elements in its `PAGE` list inert: a new top-level part of the page has to be added there.
- **Deleting a game-tokuten CD** works again, with Undo. `dropLocal` handles both lists (`state.cds`, `state.hiddenCds`).
- Tested in a browser on made-up CDs, 1280 and 390px. The popup was a stand-in element, not the real Yomitan. Only page scripts changed: reload the page, no restart needed.

### The findings that could lose data (25 December 2026, Junior)
- **Saving is all or nothing.** Every change of the library goes through `with db.transaction() as con:`; nothing commits by itself any more (a test checks that, `tests/test_transactions.py`). `db.after_commit(fn)` is for what can't be undone, such as deleting a picture. A module's own tables: `db.ensure_schema(SCHEMA)`.
- **Listening progress survives a change of format.** `listening.unit(path)` says which track a path is; paths themselves are never compared. Renaming files goes through `listening.move_tracks` (Convert audio and Fix track names), which also moves diary entries and mined words. CDs that lost progress in an earlier conversion get it back at the next start (`listening.recheck`).
- **A backup counts as recent only if it holds the CDs** exactly as they are now (`backup._holds` compares the two databases). So there are more backups than before when you change things quickly.
- **Delete and Undo are on the server.** `db.delete_cds` takes the CD out at once and keeps everything needed in `deleted_cds` for a day; `db.restore_cds` puts it back. A new table that points at a CD is included by itself if its column is a foreign key to `cds` or named `cd_id`. Importing the CD again during Undo makes a new CD; Undo then keeps both.
- **Backups are much faster here:** the finished folder is no longer renamed (that took up to a minute, probably the virus scanner). `manifest.json` is written last, and a folder without one is not a backup.
- **Restart the app once** for all of this. The first start adds the table `deleted_cds` to the library.
- Whole suite: 588 passed, 3 skipped. Delete, Undo and deleting several were also tried in a browser on made-up CDs. Not tried: the real library, a real phone (the phone's Python changed too, so it needs a new APK to get it).
- All three are done now, see below: one job registry, real values for audience / kind / runtime, rules for the fields of a CD. Items 9 and 10 (the long `api_post`, imports that go round in circles) are open.

### Import speed (25 December 2026, Senior)
- Adding a CD no longer gets slower as the library grows. On made-up libraries, same PC, without the cover download: 100 ms per new CD before and 10 ms now at 500 CDs; 660 ms before and 11 ms now at 4,000.
- **Why it was slow:** `find_existing` ("is this CD already here?") cleaned every title in the library again after each save. Now SQLite notes which CDs changed (`_WATCH` in `core/db.py`, temporary triggers) and only those are read again. A new place that writes to `cds` needs nothing extra. Nothing of it is stored in the library file.
- The whole library is still read once: at the first import after a start, after a save that failed, and when another program changed the file. That took 0.5 to 0.9 s at 4,000 CDs.
- Tag names without a counterpart in the shipped list are looked up once, not at every save. The list of cover fingerprints (`cache/cover_hashes.json`) is written about five times faster at 4,000 covers.
- Matching gives the same answers as before: old and new code were compared on about 7,900 questions, between random edits, deletes, undos, merges and failed saves.
- Whole suite: 565 passed, 31 skipped (FFmpeg, Whisper, `av` and fugashi are missing on this account; one is for another branch), none failed; `test_activity.py` is ok too. New: `tests/test_find_existing.py`.
- **Restart the app once.** The phone app has the same code, but gets it only with a new APK. Not tried: a real import from a shop, the real library, a phone.

### One list for background jobs (25 December 2026, Senior)
- Everything the app does in the background is now in one list, `core/jobs.py`. Before, each part kept its own (more than ten), and **the restart warning and the Activity panel missed six kinds**: uploads, zips, track summaries, tag suggestions, dictionary installs and the Whisper model download. All of them now count, show up in Activity while they run, and stay in its log.
- **New background work:** `job = jobs.new("kind", total=…)`, then `jobs.launch(job, run)`, and a line in `describe()` in `core/activity.py` for its name (and an icon in `ACT_ICON`, `static/app.js`). `tests/test_jobs.py` fails if a module starts a job thread of its own or a kind has no name.
- A job that breaks off for any reason counts as failed. It used to be possible for one to show as running until the next restart.
- Two quick presses can't start the same work twice any more (zips, conversions, folder scan, folder metadata, catalogs, dictionaries, pre-study decks).
- Zips, uploads, dictionaries and the model show a percentage in Activity. One that was stopped or failed says "Making a zip…", not "Made". Upload keys are cut out of error messages before they are shown or logged.
- A CD transcribed while Jiten's ratings were just finishing is now rated too; before, it could be forgotten.
- Whole suite: 574 passed, 31 skipped (same reasons as above), none failed; `test_activity.py` is ok too. In a browser on made-up CDs: zip, its percentage, the restart warning, stopping it from Activity (7-Zip ended, no half file left), two presses at once, a folder scan, the restart itself.
- **Restart the app once.** Not tried: a real upload, a real dictionary or model download, the real library, phone width.
- Tests start much slower when pytest loads add-ons of other programs on this PC: set `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`.

### The Diary (25 December 2026, Senior)
- This is the **Diary tab of this app**, not the separate `otome-diary` project.
- **Lost text was the main fault.** Notes typed just before "Back", or learning notes typed just before clicking a star, disappeared. Now every change is saved in order, kept in the browser until the PC has it, and sent again if the app was closed. If the phone changed the same entry, both texts are kept.
- **Other faults fixed:** just looking at a played CD made an empty entry and raised "reviews written"; the same CD added twice to a day hid the second note; typing a date saved years like 0002 on the way, and dates before 1970 could stop the Diary from working; pointing at a blurred R18 cover showed its title; covers were missing when the page was opened directly on the Diary; deleting or merging CDs deleted learning notes.
- **New:** an Entries tab to read and search everything written, a month picker, arrow keys in the calendar, Undo after deleting, addresses for entries (Back and reload work), and a clearer Summary. The old idea "import past mining from Anki" is built too: Learning, Setup, *Words you mined before*.
- All decisions are in `docs/specs/2026-11-09-diary-design.md`, *Improvements*.
- **For other code:** `diary.save_session` and `diary.set_learning_notes` take `base` (the `updated_at` the edit started from) and raise `diary.Conflict` when something newer is stored. Without `base` they write as before. In `diary_cd_notes` a `cd_id` below 0 is a deleted CD's.
- **Restart the app once.** The first start adds a column `title` to the table `diary_cd_notes`.
- Whole suite: 587 passed, 31 skipped (same reasons as above), none failed; `test_activity.py` is ok too. In a browser on made-up CDs at 1440, 1280 and 390px, light and dark: all of the above, including the app being unreachable while typing and an entry changed from outside at the same time.
- Not tried: the real library, a real phone (its own Diary page is unchanged), the real Anki (a stand-in was used).

### Audience, type and running time are real values (25 December 2026, Senior)
- Item 5 of the whole-project review, at Beannie's word. A CD used to be "Adult" and "All-Ages" at once, "Bonus CD" and "Tokuten (特典)" were two types, and "64 min" was only text.
- **Audience** is a field of its own: All-Ages, Adult or not set. Adult and All-Ages are no tags any more; the Diary's Blur R18 and the phone use the field.
- **Type** is one of eight: Situation, Drama, Character, Reading, Radio / Talk, Music, Tokuten, Other. BLCD is a Drama CD with the tag BL, as the importers already did it.
- **Running time** keeps the text of the source (`runtime`) and gets its seconds beside it (`runtime_s`). Two discs are added up. Without a runtime, the tracklist counts when every track has a time (`length_s`, made when a CD is read).
- **All the rules are in `core/facts.py`.** `db.insert_cd`, `update_cd`, `merge_cds`, Undo and every start go through its `tidy()`, so importers may keep writing "R-18" or "Talk CD". Words that fit nowhere become a tag, nothing is dropped. `CD_TYPES` and `AUDIENCES` in `static/app.js` must match; `tests/test_facts.py` checks it.
- **Imports:** shops say All-Ages when a CD simply isn't marked, so an import may turn All-Ages into Adult (unless you set it yourself), never the other way round.
- **Page:** menus instead of free text in the form and in bulk edit; filters Audience and Length; sort by shortest / longest; group by audience; the type and audience on a CD's page can be clicked to filter.
- **Old libraries** are converted at the first start, also old backups and CDs deleted before the update. A version from before today would not show the audience of a library that was converted: go back only with a backup.
- Also fixed: a length could read "1 h 60 min"; opening `#diary/new/...` directly went to the calendar.
- Whole suite: 639 passed, 31 skipped (same reasons as above), none failed; `test_activity.py` is ok too. In a browser with 419 made-up CDs saved by the old version and opened with the new one: filters, sorting, form, bulk edit, Undo, suggestions, Diary blur, 1280 and 390px, dark theme.
- **Restart the app once.** The phone app needs a new build before it has `core/facts.py`; the one in use keeps working with this version, because what they exchange hasn't changed.
- Not tried: the real library, a live import from a shop, a real phone.

### Rules for a CD's fields (30 December 2026, Senior)
- **Every field of a CD is one line in `core/fields.py`:** what it holds, whose it is, what people call it. `core/db.py` makes its column lists from it. A new field is one line there and one column in `SCHEMA` and `ADDED_COLUMNS`; `tests/test_fields.py` compares the two.
- **A value that can't be true isn't stored** (99 stars, 31 February, a series order that is no number). What you type is refused with a sentence and nothing of that save is kept. What a shop, a phone or a backup file sends loses only that one field, and the console says so. A field nobody knows is a mistake in the code and raises `TypeError`.
- **A release date may be a month or a year** (2019-05, 2019). The edit form used to drop those: a date field can't show them, so saving anything emptied it. It is a text field now when the date isn't a full one.
- **A CD's number is never used again** (table `library_marks`). Before, deleting the newest CD and adding another gave the new one the old number, and with it whatever still pointed there.
- Old libraries are put right at the first start, only where it is clear (99 stars become 5, 2019年5月22日 becomes 2019-05-22). A date such as 2019-13-40 is left for you: the form shows it as text.

### Joining spellings (30 December 2026, Senior)
- **`meta/names.py`** makes one name of several, for labels, series, staff, voice actors and characters. `join`, `apart` (any time later), `keep_apart` ("Not the same"), `suggestions`. The page's side is `static/names.js`; Browse and Maintenance, CV names, open the same windows.
- Joins are remembered in `name_joins` and are followed at every save (`joined_names`, `one_spelling`, `canonical_va_name` in `core/db.py`), so a later import can't bring the old spelling back. What a join changed is kept per CD in `name_join_cds`; taking it apart leaves alone what you changed yourself in between.
- A character's join holds inside one series only. A safety backup is made before each join.
- `STAFF_ROLES` in `static/app.js` and `PERSON` in `meta/names.py` must name the same credits; `tests/test_names.py` checks it.

### Characters in Browse (30 December 2026, Senior)
- A fifth part of Browse, with a page per character: `#voices/character/<series, or the CD's title without one>/<plain name>`. 逆巻 アヤト and 逆巻アヤト of one series are one character; アヤト and 逆巻アヤト only after joining them. 他, "others" and the like are no characters.
- Staff now also lists authors, directors, producers, music and character design from a CD's credits.
- **Browse draws 120 cards at a time** and more as you scroll, like the Collection. With 5,000 CDs (5,397 characters) the list took 1.2 s to open and takes 0.3 to 0.5 s now.

### Older faults found on the way (30 December 2026, Senior)
- **Saving "Edit details" deleted every character name of that CD,** and could lose the name on the cover ("credited as"), even if only the label was changed. The form now shows characters ("Name / 日本語名 as Character") and sends only what was changed. On the server a cast row that doesn't mention `character` or `credited_as` leaves them as they are; `None` takes them away. This was in 20511cc and before: characters lost that way don't come back by themselves; look for them with *Search for metadata* or by importing the CD again.
- Importing again from a source without characters wiped the ones another source had filled in. So did filling in a cast detail with the credited name.
- A character you typed now counts as your own edit, so an import doesn't overwrite it.
- Maintenance: a slow answer of one tab was drawn on top of the next one. An impossible date was shown as "40 undefined 2019".

### Checked (30 December 2026, Senior)
- Whole suite: 735 passed, 31 skipped (same reasons as above), none failed; `test_activity.py` is ok too. New: `tests/test_fields.py`, `tests/test_names.py`.
- In a browser on made-up CDs, among them a library made by the old version: joining, Undo, taking apart, "Not the same", the edit form, dates, Back and reload, at 1280 and 390px, light and dark; speed on 5,000 CDs. After a join the page reads the whole library again, which takes 2 to 4 s at 5,000 CDs.
- **Restart the app once.** The first start adds the tables above. The phone app needs a new build before it has `core/facts.py` and `core/fields.py`; the one in use keeps working with this version.
- `D:\Claude\projects\otome-cd-main` is a copy of 20511cc and doesn't update itself.
- Not tried: the real library, a live import from a shop, a real phone, screen readers.
