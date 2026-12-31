# Standalone desktop app — implementation plan

Design: `docs/superpowers/specs/2026-12-31-desktop-app-design.md`

The browser app stays the reference. Work in small steps, leaving `run.bat`
working after every step. Never point tests at the real `data/` folder.

## 1. Library folder split in the backend

Files: `core/db.py`, `core/library.py`, `core/mobile_sync.py`,
`audio/optional_tools.py`, `app.py`, importers that use `db.ROOT` for mutable
files, new `tests/test_library_root.py`.

- Add `db.LIBRARY_DIR` from `OTOME_LIBRARY_DIR` (else `ROOT`), and derive
  `DATA_DIR`, `JSON_DIR` and the writable tools folder from it, keeping the
  existing `OTOME_DATA_DIR` / `OTOME_JSON_DIR` overrides and browser defaults.
- Keep shipped/read-only assets under `ROOT` (or an explicit program-dir
  constant).
- Replace mutable uses of `db.ROOT`: library cover lookup, mobile APK release
  lookup, tools/bin, and any importer fallback that should read the user's
  JSONS. Files the app writes (DB, covers, JSONS imports, models, caches)
  must land under `LIBRARY_DIR`.
- Add an add-on module path (`OTOME_PYDEPS`) consumed at interpreter start
  through `sitecustomize`, so optional packages work in the bundled runtime.
- Test: with a temp library and the repo unchanged, DB/covers/JSON write
  under the temp library; browser defaults still equal the repo paths.

## 2. Desktop start-up contract

Files: `app.py`, new `tests/test_desktop_startup.py`.

- Add `--ready-file PATH`: after the server has bound and initial data is
  ready, atomically write JSON `{url, port, pid, library}`; Electron polls it
  and then health-checks the HTTP endpoint.
- Electron sets `OTOME_SUPERVISED=1`; the existing exit-75 restart contract is
  reused unchanged.
- Confirm the existing `--no-browser` flag is the only browser suppression
  needed. Never open the system browser from desktop mode.
- Test the ready-file contents and that the browser path still opens nothing
  when `--no-browser` is given.

## 3. Optional tools through the bundled Python

Files: `bats/install/*.bat`, `audio/optional_tools.py`,
`tests/test_optional_tools.py` (extend), new tests for the bat selection.

- Teach the installers to use `OTOME_PYTHON` when set, otherwise `python`
  exactly as now.
- When `OTOME_PYDEPS` is set, pip-add-on installs target that folder; the
  backend and module launches see it through `sitecustomize`.
- Keep the explicit console/install flow and messages; no background installs.
- FFmpeg/7-Zip/WinRAR keep detection and winget/manual guidance; Whisper keeps
  its requirements and model flow; Mercari keeps Playwright + Chromium.
- Tests: the batch files pick the bundled interpreter; require base packages
  are not installed at runtime; missing-package errors name the package.

## 4. Electron shell

New files under `desktop/`: `package.json`, `main.js`, `preload-app.js`,
`preload-titlebar.js`, `titlebar.html`, `splash.html`, `error.html`,
`styles.css`, `assets/rabbit.ico`, and small modules for config, backend
supervision and window creation.

- Single-instance lock; second launch focuses the existing window.
- First run: choose "Start a new library" or "Use an existing folder".
  Config lives in Electron userData, never in the library. Packaged default
  is `<install folder>\Library`; `--library-dir` and `OTOME_LIBRARY_DIR`
  allow setup/tests. Browser dev mode can use the repo folder.
- Splash → start bundled/host Python → wait for ready file → load app URL
  below a 34px title-bar view. Kill and restart the backend on exit code 75.
  Unexpected exits show an error page with Retry, Open logs and Quit.
- Window: hidden native title bar, Windows overlay controls, separate local
  title-bar page with the chosen rose/cream frame, rabbit, name, "Local"
  chip, menu (updates, library folder, open library folder, about, quit),
  theme bridge. Restore bounds; minimum size.
- Browser behaviour: same-origin popups (Pair mobile) open a second shell
  window via a small desktop bridge in `static/app.js`; external links use
  the system browser; navigation locked to the local origin; downloads get a
  Save As dialog and visible result; text context menus and shortcuts;
  audio/file pickers/drag-drop tested.
- Close asks before stopping running jobs. Switching libraries requires a
  restart warning and never moves files.

## 5. Bundled Python and build staging

New: `desktop/scripts/prepare-python.py`,
`desktop/scripts/stage-backend.py`, `desktop/build.ps1` (or .cmd).

- Stage a full portable CPython (including Tcl/Tk and pip) into
  `desktop/runtime`, install `requirements.txt` into it, and verify
  `python.exe -c "import requests, bs4, PIL, mutagen, cryptography, tkinter"`.
- Stage backend program files in `build/backend` by whitelist, never copying
  `data/`, `LOGS/`, personal JSONS, secrets or the owner's library.
- Build the shared catalog seed from `tools/package_release.py` semantics
  into `build/seed` (fresh-install only). Include the phone APK, mobile web
  assets and any committed shipped JSONS. Never the owner's import snapshot.
- Electron-builder: NSIS per-user installer under
  `dist/desktop/Otome CD Collection Setup.exe`, desktop + Start Menu
  shortcuts, uninstaller, icon, `extraResources` for backend/runtime/seed.
  `npm run start` runs the shell against the repo for development.
- Document the build requirements and commands.

## 6. Updates and release

- `electron-updater` GitHub provider for the existing public repo; check
  after launch and at most daily, prompt with notes, download with progress,
  then quit/install. No forced update while jobs run. Library untouched.
- Publish instructions for a GitHub release with the installer, blockmap and
  latest.yml; unsigned first; signing can be added via builder env/config.
- Keep `run.bat` and `update.bat` unaffected.

## 7. Verification

Automated: new backend tests, Electron main smoke test (shell launches,
title-bar page, content origin, backend ready/restart), existing Python test
selection.

Manual checklist on the built installer, ideally a clean Windows account:
install, first-run choices, all tabs, play audio, add/scan/edit, download
backup, external link, Pair mobile + phone connection, Restart, close with a
job, update prompt path, optional-tool detection/install, library unchanged
after update/uninstall, browser mode still runs.

## Checkpoints

1. Backend path split and start-up contract green in browser mode.
2. Electron shell runs in development with the real library.
3. Optional tools and packaging stage verified.
4. Installer built and smoke-tested; docs updated.
5. Update path and release instructions verified as far as a local build
   allows; remaining manual checks listed for the owner.
