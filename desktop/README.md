# Otome CD Collection — Windows desktop app

This folder builds the standalone Windows version: one installer, one window, and the same
local Python server and UI as `tools\run.bat`. No Python, Node or browser has to be installed on the
machine that runs it.

## For people using the app

1. Download **Otome-CD-Collection-Setup-<version>.exe** from the repository's GitHub Releases
   page and run it. It installs for the current Windows user (no administrator prompt), makes
   Start Menu and Desktop shortcuts, and can launch the app when it finishes.
2. On the first launch choose **Start a new library** (it will live in
   `Documents\Otome CD Collection`) or **Use an existing folder** to keep using a library that
   already exists (for example, a checkout of this repository). For a new library, the welcome tour
   can also import a backup from the original Python app or Otome CD Shelf (the HTML app), showing
   where to export it, or start blank.
3. Everything else works as in the browser version: library, scanning, player, Learning,
   Shopping, Tokuten, Maintenance, phone pairing, downloads, Restart and optional tools.

The app is currently **unsigned**, so Windows SmartScreen may say "Windows protected your PC"
or show an unknown publisher. Release builds can be signed later; until then choose
**More info → Run anyway**. The installer is per-user and does not need administrator rights.

### Where things are kept

- The **library folder** contains `data\` (the database, covers, transcripts, `JSONS\`, `LOGS\`,
  settings and optional add-ons), and any tools installed there. A new library defaults to
  `Documents\Otome CD Collection`. Your own install can point at an existing folder instead.
- The machine-wide settings (which library folder, window position) live in Electron's user
  data folder, not in the library.
- Program files live under `%LOCALAPPDATA%\Programs\otome-cd-collection`.
- App updates replace program files only. The library is never part of the installer and is not
  written to by an update. Uninstalling leaves the library in Documents and leaves user settings
  in place.
- **Library folder...** in the title-bar menu shows the current location, opens it, or switches
  to another folder after a restart. Switching never moves or deletes files.
- Use either the desktop app or `tools\run.bat` against a given library folder at one time. Running
  both at once is possible, but they compete for the same SQLite database.
- Automatic backups keep the app's existing rule: the backup folder should be on a different
  drive from the library. A new library in `Documents\Otome CD Collection` will therefore show
  the Backup warning on a single-drive PC until another drive is chosen (or the same-drive
  option is accepted on the Backup page). This is the browser app's existing backup policy, not
  a file-permission error.

### Offline catalogues

A library created with **Start a new library** gets the catalogue seed bundled in the
installer automatically. An existing folder chosen with **Use an existing folder...** is never
seeded over.

To add or refresh the full public catalogues, close the app, download the separate
`Otome-CD-Catalogs-<date>.zip` from the same GitHub Release, and copy its
`Otome CD Collection\data` folder into the **library folder** — for the default library that is
`Documents\Otome CD Collection`. Merge folders and replace files. The catalogues go under
`data\catalogs\catalogs.db`; your `data\collection.db` is not replaced.

Do not extract them into `%LOCALAPPDATA%\Programs\otome-cd-collection`. That is the program
folder, which app updates and uninstalls replace; the library is kept separately.

### Updates

The app checks the repository's public GitHub Releases shortly after launching (at most once a
day) and offers **Update now / Later**. **Check for updates...** is also in the title-bar menu.
An update downloads the new installer, asks before closing work, and installs; the library
stays untouched. The installer, `.blockmap` and `latest.yml` assets must all be attached to the
GitHub release.

### Optional tools

FFmpeg, 7-Zip, Whisper, the Mercari browser and the dictionaries are installed on request from
the app, exactly as before. The desktop app uses its bundled Python and pip for these; optional
Python packages go into the library's `data\addons\python` folder. These installs still use the
internet when needed. Nothing is installed silently.

The Yomitan API is still a browser-extension helper on `127.0.0.1:19633`; it is optional and the
built-in dictionaries fall back when it is absent. Mercari keeps using Playwright's Chromium.

## Building the installer

Requirements on the build machine:

- Windows x64
- Python 3.10+ with Tkinter (the standard python.org install has it)
- Node.js and npm
- Internet access for the first `npm install` and for Electron / electron-builder downloads

From the repository root:

```powershell
cd desktop
npm install
cd ..
powershell -ExecutionPolicy Bypass -File desktop\build.ps1
```

The script:

1. `scripts\prepare-python.py` copies a portable CPython (standard library, DLLs, Tcl/Tk) into
   `desktop\runtime` and installs `src\requirements.txt` and pip into it. Nothing from the build
   machine's user site-packages is copied. Use `--python-home <dir>` to choose a different
   Python installation.
2. `scripts\stage-backend.py` copies only program files into `tools\build\backend` (the
   `src\` packages, launcher and requirements). It never copies personal `data\`, logs, JSON files,
   tokens or the owner's library; the phone APK named by `tools\dist\mobile\latest.json` is included.
3. `scripts\build-seed.py` builds the shared offline catalog seed in `tools\build\seed` using the same
   sources, filters and cover set as `tools\package_release.py` (rejet, stellaplayer, pokedora
   by default; `--all` adds otomex and HIBIKIFORUM). The installer carries this seed; a brand-new
   library copies it on first launch, and existing libraries are never seeded over.
4. `npm --prefix desktop run dist` creates
   `tools\dist\desktop\Otome-CD-Collection-Setup-<version>.exe` (NSIS, per-user, x64) plus blockmap
   and `latest.yml`.

Build caches (`tools\cache\npm`, `tools\cache\electron`, `tools\cache\electron-builder`,
`tools\cache\pip`) and `desktop\runtime`, `tools\build\`, `tools\dist\` are git-ignored. The build
script points NSIS's temporary files at `tools\tmp\nsis`; NSIS otherwise fails when TEMP points at some redirected folders
(`error creating mmap`).

### Development run

```powershell
cd desktop
npm install
npm start
```

`npm start` runs against the repo and its existing `data\` library. To test without touching a
real library, pass `--library-dir <temporary folder> --backend-port <unused port>` and set
`OTOME_DESKTOP_USERDATA` to a temporary folder. `--no-sandbox` is only needed in unusual
development environments where Chromium's sandbox cannot start; release users do not pass it.

Useful layout:

- `main.js` — Electron lifecycle, window, title bar, downloads, links, updates, library chooser.
- `lib\backend.js` — starts and supervises the existing Python server on loopback.
- `lib\config.js` — per-user settings and default folders.
- `lib\theme.js` — native window-control colours for the app's themes.
- `preload-app.js` / `preload-titlebar.js` — the small, explicit renderer bridges.
- `titlebar.html`, `splash.html`, `error.html`, `styles.css` — the desktop chrome.

### Releasing

1. Bump `version` in `desktop\package.json`.
2. Build with `desktop\build.ps1`.
3. Create a GitHub Release tagged `v<version>` and attach the installer, its `.blockmap`, and
   `latest.yml` from `tools\dist\desktop`.
4. The installed app's updater reads `app-update.yml` (generated by electron-builder) and that
   GitHub release.

Code signing can be added to the electron-builder configuration later without changing the app
code; configuration for an existing certificate must stay out of the repository.

### Current limits

- Windows 10/11 x64 only.
- Unsigned builds trigger the SmartScreen warning described above.
- The installer is large (about 290 MB) because it carries Chromium, Python, the shared
  offline catalogs/covers and the Android Lite APK for phone pairing.
- Theme/layout preferences are stored separately in the desktop app and in your browser
  profile; the library data itself is shared.
