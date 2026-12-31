# Otome CD Collection — standalone Windows app (design)

Date: 2026-12-31
Status: approved; implemented (see desktop/README.md for build and release steps)

## Intent

Give Otome CD Collection a standalone Windows program for the owner and for
people with little PC experience. One download, double-click, and the app
opens in its own window with the same layout and every existing feature. No
Python, Node, Git or browser has to be installed or understood.

The app is still the same local Python server and the same UI. This work
replaces the browser with a desktop window and packages the program for people
who cannot run `run.bat` or `python app.py`.

## Goals

- One Windows installer (x64, Windows 10/11) and one launcher: **Otome CD
  Collection.exe**.
- Same UI, layout, themes, catalogue and server behaviour as the browser
  version. The UI itself is not redesigned.
- Every existing capability keeps working: library and imports, scanning,
  playback, subtitles/Whisper, Anki/Yomitan lookup, Jiten, shopping, phone
  pairing, backups, downloads, uploads, the web address on the LAN and the
  Restart button.
- The library (`data/`, `JSONS/`, `LOGS/`, optional tools) lives in a
  **library folder** that is kept outside the program files and is never
  included in or replaced by an app update. Uninstalling keeps it unless the
  owner explicitly deletes it. (A fresh library defaults to
  `Documents\Otome CD Collection`, not beside the exe: the NSIS uninstaller
  removes the install folder recursively.)
- A person can install, open and update the app without a console window,
  a Python prompt or a browser tab.
- The existing browser way (`run.bat`, `update.bat`, `python app.py`) keeps
  working, including against the same library.

## Non-goals

- macOS or Linux packages.
- Rewriting the UI as native widgets, changing navigation or changing any
  feature's behaviour.
- Cloud sync, accounts, a store listing, automatic publication, or packaging
  the owner's personal library.
- Replacing Airtable/Anki/Jiten/Yomitan services or the phone app.
- Removing the browser mode.

## Constraints and known facts

- The current app is a standard-library Python HTTP server on `127.0.0.1`
  (default 8779, choosing a free port if it is busy), serving `static/`. The
  only browser call at startup is `webbrowser.open(url)` in `app.py`.
- Portable paths are spread across the code: `core/db.py` computes `ROOT`
  from its file location and uses it for `data`, `JSONS` and other folders.
  `OTOME_DATA_DIR` and `OTOME_JSON_DIR` already exist but do not cover every
  writable path. Packaged code must not live in the library folder.
- Some optional tools install themselves through `.bat` files that call
  `python`/`pip` (`install_tools.bat`, `install-whisper.bat`,
  `install-mercari-browser.bat`). A packaged app cannot rely on a system
  Python for these; they must use a bundled interpreter or they become lost
  features. Mercari also needs Playwright's Chromium; Whisper models are large
  downloads.
- Yomitan's API helper on `127.0.0.1:19633` belongs to a browser extension and
  remains an external, optional integration, exactly as today. The built-in
  dictionaries fall back without it.
- The repository is updated from `main` by `update.py`/`update.bat`; the
  desktop app cannot update itself that way and needs its own released
  installer.
- The current shareable browser zip is built by `tools/package_release.py`. It
  carries committed app code plus the **shared** offline catalog seed:
  `data/catalogs/catalogs.db` filtered to the shared sources (by default
  rejet, stellaplayer and pokedora), `data/catalogs/pokedora.json`, the
  pokedora/stellaplayer raw scrapes and the pokedora covers (`--all` adds
  otomex/hibiki). Those files mostly are not in git. A fresh desktop install
  must have the same start, and its installer must not include the owner's own
  library.
- An unsigned installer will show Windows SmartScreen ("unknown publisher")
  on other people's PCs. That is a distribution problem, not a code problem;
  a code-signing certificate costs money and requires an identity check.
- Unrelated UI edits exist in the working tree. They must be preserved.

## Approaches considered

1. **WebView2 window + existing Python server, frozen with PyInstaller.**
   Light, but the frozen interpreter cannot install optional Python tools, and
   Windows' WebView2 availability becomes one more prerequisite. Rejected for
   this audience.
2. **Electron window + bundled Python backend (chosen).** Electron supplies a
   self-contained Chromium window; a portable Python distribution supplies the
   unchanged backend and can still pip-install optional add-ons. Electron's
   own packaging produces a familiar per-user installer. This is the most
   predictable "download and run" result, at the cost of download size and
   more moving parts to build.
3. **Qt WebEngine inside Python.** All Python, but bundles Chromium too, adds
   licence obligations and a more brittle installer for no user-visible gain.

The window frame was chosen separately from mockups: **B, the slim
rose-to-cream title bar** with the rabbit mark, app name and a small "Local"
chip. It is implemented as its own 34px strip, not by altering the app's page.

## How it works

### Processes

- **Electron main process**: the only launcher. Owns the single-instance lock,
  the splash, the main window, the title-bar strip, the backend process,
  filesystem dialogs, external links, downloads, update checks and shutdown.
- **Renderer**: the existing UI loaded from the local server. It is not
  modified except for a small preload bridge that only reports things Electron
  needs (for example the selected theme).
- **Python backend**: the existing `app.py` and all its code, started as a
  child process by Electron on a loopback port. It remains the owner of the
  database, jobs, phone/LAN listeners and every API.

Electron does not reimplement app logic. The browser version remains the
reference behaviour.

### Start-up and shutdown

1. Launch the exe. If an instance is already running, focus its window and
   quit the new one.
2. Show a small borderless splash (rabbit, app name, short progress message)
   while the backend starts.
3. Electron starts the bundled Python on a free loopback port. The backend
   writes a small ready record (URL/port/PID) that Electron reads; it then
   health-checks the server over HTTP. A fixed marker on stdout may be used
   internally, but the ready record is the contract.
4. Load the app URL into the content view below the title bar. The splash
   closes only after the page has painted.
5. On close, stop the backend cleanly. Before closing, ask the server whether
   jobs are running; if so, show a confirmation naming the work, since closing
   stops it (as the existing Restart warning says). No tray icon in v1.
6. The existing **Restart app** keeps its mechanics: `run.bat` sets
   `OTOME_SUPERVISED=1`; Electron sets the same variable, the backend exits
   with code 75, and Electron starts a new backend, waits for ready and
   reloads the window. Other unexpected backend exits show a friendly
   "the server stopped" page with Retry, Open logs and Quit - never a silent
   blank window.

Window size and position are remembered per user (restored if still on a
connected display); minimum size is set so the navigation layout does not
break.

### Window and frame

- Electron `BrowserWindow` with hidden native title bar and a Windows
  title-bar overlay for minimise/maximise/close. This preserves native Snap,
  drag, double-click-to-maximise and accessibility.
- A separate 34px local title-bar view sits above the app content: rose to
  cream gradient, rabbit icon, **Otome CD Collection**, a "Local" chip, and a
  small menu button. The menu has Check for updates, Open library folder,
  About and Quit. The native window controls occupy the right-hand end and
  are not covered by the strip.
- The title bar follows the selected app theme (Classic, Ocean, Plum, Sepia,
  New Year) through a tiny bridge; it keeps the rose/cream palette for
  Classic and when no theme is reported.
- The app content is not injected into or restyled by Electron. This keeps
  the existing UI and its future changes intact.

### Browser-dependent behaviour

- **File and folder pickers, drag and drop**: handled natively by the embedded
  Chromium. No replacement dialog is needed.
- **Downloads** (backup JSON, certificate, exports, zip links): a save
  dialog is shown with the suggested filename; the chosen path is saved
  through Electron's download handling. A visible completion/failure notice
  is required, and the download shelf/indicator must not be mistaken for a
  separate browser.
- **External links** (`target=_blank` to any non-local site): open in the
  user's normal browser and never inside the app window. Internal links stay
  in the app.
- **Pair mobile** opens its `/mobile` page in a second app window with the
  same frame. The `about:blank` popup it creates before navigating must be
  allowed and then restricted to the local origin. Pairing, the LAN listener
  and HTTPS for iPhone are unchanged server behaviour.
- **Audio/video playback** uses Electron's Chromium codecs. Formats the app
  currently plays must be checked; unsupported formats still go through the
  existing FFmpeg conversion.
- **Clipboard, text context menu, keyboard shortcuts** are enabled for the
  local origin. The browser's own right-click menu does not exist in Electron,
  so inputs get cut/copy/paste/select-all.
- The **phone APK** currently offered by the pairing page is shipped with the
  app so that download still works.
- `window.open` and navigation are restricted to the local server;
  `shell.openExternal` is used only for explicit external http(s) links.

### Library folder and data safety

Introduce a single **library folder** concept, replacing the implicit
"everything is relative to the repo" assumption for writable files:

- Program files live in the installed app folder (or in the repo during
  development) and are read-only as far as the user's data is concerned.
- The library folder contains `data/` (database, covers, dictionaries,
  models, caches), `JSONS/` (including files the user adds), `LOGS/`, and
  user-installed tools. It may also be the existing repo root, so the owner's
  current `data/` is used in place.
- The server learns its paths from environment variables set by Electron. In
  browser mode the defaults remain exactly as today (repo root), and
  `OTOME_DATA_DIR` / `OTOME_JSON_DIR` keep their current meaning. Shipped
  read-only assets (static files, default JSON baselines, mobile APK,
  installed Python) come from the program folder; mutable paths come from the
  library folder.
- On first run after installation, a small welcome choice asks whether to
  **start a new empty library** (the default, at
  `Documents\Otome CD Collection`)
  or **use an existing library folder** (a folder picker). The choice is
  stored per user. This is how the owner points the public app at the existing
  repo folder without a special build, and how someone with a library on
  another drive uses it. Nothing is copied or moved.
- The title-bar menu has **Library folder...**, showing the current location
  with Open folder / Use another folder / Cancel. Changing it points the
  server at another library after a restart; it never moves or deletes files.
  The menu's Open library folder opens the current one.
- The installer ships the same **shared catalog seed** as
  `tools/package_release.py` (shared sources, raw scrapes and covers, filtered
  so no personal library, tokens, logs or import snapshots are included). On
  a brand-new library only, the first launch copies that seed into the
  library's `data/` and `JSONS/`; a library that already exists is never
  seeded over, merged into or changed by an app update. Later updates replace
  the program files (including the seed for future fresh installs) and do not
  write into the library.
- Updates replace only program files; uninstall leaves the library folder.
- The Python tests covering paths and data safety point at a temporary library
  folder, never at a real one.

The exact function names for the split are the builder's call. The rule is:
writable user content must never resolve into the installed program files.

### Optional tools and the bundled Python

The app ships a full, portable CPython distribution rather than a frozen
server, including Tcl/Tk for the existing folder dialogs. Everything in
`requirements.txt` is preinstalled: requests, BeautifulSoup, Pillow, mutagen,
playwright and cryptography. So scanning, cover fingerprints, the Mercari
module and iPhone HTTPS work on an offline fresh install, and the packaged
server must never pip-install one of these at runtime. The current silent
`cryptography` install for Pair mobile therefore never runs in the packaged
app; if a required package is somehow missing, the error names it instead.

Optional add-ons (Whisper's faster-whisper/CUDA runtime, Playwright's Chromium,
FFmpeg, 7-Zip) install on request into a writable add-on folder inside the
library or through the system's tool installer, exactly as today. That folder
is on the backend's module path. The intended installs are the existing
explicit buttons/consoles, not silent background downloads.

- FFmpeg, 7-Zip and WinRAR keep their detection and install flow; the UI's
  install action uses the bundled Python/Windows mechanisms instead of
  assuming a system Python.
- Whisper keeps its pip install (faster-whisper and the CUDA runtime) and its
  model downloads, using the bundled Python and displaying its existing
  installer/progress window. Models remain in the library's data folder.
- Mercari keeps Playwright and installs its Chromium through the bundled
  Python; the first-use message when it is missing is unchanged.
- Nothing optional is downloaded or installed silently. The existing
  deliberate "install these tools" flow is kept.

If a tool cannot be installed through the bundled interpreter, the app says
so with the same manual instructions as today; that counts as a regression
and must be fixed before release.

### Updates, installer and distribution

- The app checks for a newer **GitHub release** of the desktop installer
  (the public repository already exists) after start-up and at most once a
  day. If one exists, it shows release notes and offers Update now / Later.
  Update now downloads with a progress view, then runs the new installer; the
  phone/background work warning applies before closing. The library is
  untouched. No update is forced while jobs are running.
- The desktop download is one installer, **Otome CD Collection Setup.exe**.
  It installs per-user (no administrator prompt) under the user's programs
  folder, creates Start Menu and Desktop shortcuts and an uninstaller, and
  offers to launch the app. It does not require a separate Python or browser
  download. The browser version stays available from the repository; users do
  not need both.
- Builds are reproducible from a documented command using Node and a pinned
  Electron version that supports Windows 10/11 x64. `electron-builder` (NSIS)
  assembles the installer; the portable Python and its packages are staged by
  the build. Artefacts and checksums go to GitHub Releases.
- Code signing is not assumed. Until a certificate is obtained, the app and
  installer are unsigned and Windows may show the unknown-publisher warning;
  installation guidance must show how to continue safely. Signing can be
  added to the same build without changing the app; this is an open decision
  for the owner.

### What must be checked before calling it done

Automated where practical, plus a manual pass on a clean Windows user account
with no Python installed:

- fresh install, launch, first-run empty library; launch again focuses the
  existing window; uninstall keeps the library;
- existing owner library opened in place, both from the desktop app and from
  `run.bat`, with no files moved;
- every menu/tab loads, a CD can be added, edited, played, scanned and backed
  up; audio in each format the browser version plays;
- folder and file pickers, drag and drop, backup JSON download, zip download
  and the phone APK download; external links leave the app; Pair mobile opens
  its window and a phone can connect;
- Restart from the app menu, unexpected backend death, close with a job
  running, and the update prompt/download/install path;
- optional tools: FFmpeg, 7-Zip, Whisper and Mercari found/installed through
  the bundled Python, with clear missing-tool messages when offline;
- an update or reinstall changes no file under the library folder;
- browser mode regression (`run.bat` and tests) and no changes to unrelated
  working-tree edits.

## Open decision for the owner

- Code signing: ship unsigned with the SmartScreen warning for now, or budget
  for a certificate before distributing to other people? The build and design
  are the same either way; only the release signing configuration and the
  installation guidance differ.

## Left to the builder

Exact dependencies and pinned versions, the ready-record format, the file
split for program vs library paths, the NSIS settings, the updater library or
custom release downloader, and the tests. None of these may change the feature
contract above without coming back to this document.
