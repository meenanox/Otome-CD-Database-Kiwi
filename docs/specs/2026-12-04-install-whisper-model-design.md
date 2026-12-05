# Install a Whisper model from the Transcription tab — design

2026-12-04. Short design (small change). Approved before building.

## Intent

The Transcription tab already lists every Whisper model in a **Model** dropdown, but the ones that aren't on
disk are dead entries: `kotoba-whisper v2.2 (not installed)` is greyed out, and the only way to get it is to
quit to a terminal and run `install-whisper.bat`. The user asked for the model to be installable **from the app**
— "i simply want the model available here on my cd project, please allow an install model option".

## Why

Transcription is where the choice is made, so the install belongs there. Leaving the app for a command prompt
also hides the only feedback a 1.5–3 GB download can give.

## Goals

- Pick a not-installed model in the Model dropdown and press **Download** right there.
- See it downloading (bytes and percent), and have the model selected automatically when it finishes.
- Say what went wrong when a download fails (no network, Hugging Face unreachable, disk full).
- Keep the CLI (`python -m audio.transcribe kotoba-v2`) working for anyone who prefers it.

## Non-goals

- Not installing faster-whisper itself, CUDA or ffmpeg (that stays the .bat's job; the app can't repair a
  broken Python environment).
- No removal/uninstall button, no model download queue, no automatic retry.
- Not touching the mobile app.

## Constraints

- The server runs on the user's machine, unsandboxed, so pip and Hugging Face are reachable — but the app must
  never download during a transcription job (a GPU-timing/copy-heavy operation) without the user asking.
- `kotoba-v2` has no faster-whisper build: installing it pip-installs `transformers` and converts the weights to
  CTranslate2, which takes longer than a plain download and must spend minutes inside `_convert`.
- Tests must never touch the network.

## Approaches

**A. Download from the Model dropdown (chosen).** Not-installed models become selectable; picking one shows an
inline `⚠ … isn't installed · [Download 1.5 GB]` row, which starts a background install and reports progress in
the same bar. Smallest surface, exactly where the problem appears.

**B. A "Models" section in ⚙ Options.** All three listed with Install/Remove. More room, but buries the action
two clicks from the dropdown and invites scope (remove, sizes, versions).

**C. Shell out to `install-whisper.bat`.** Cheap, but opens a console window, gives the browser no progress, and
needs a keypress. Rejected: it doesn't feel like the app did it.

## Design

**Backend** — `audio/transcribe.py`

- `install(key)`: validates the key against `MODELS`, refuses when an install is already live, returns at once,
  and runs the download on a daemon thread. Unknown key → `ValueError`; busy → `RuntimeError`.
- Module state `_INSTALL = {key, state, phase, done, total, error}` under `_install_lock`; states are
  `idle | downloading | converting | done | error`.
- A sampler thread adds up the bytes on disk every ~0.6 s across the install's target folders (the Hugging Face
  cache for the repo, `data/models/<…>.partial` and the finished folder when converting) and stores `done`;
  `total` comes from `HfApi().model_info(..., files_metadata=True)` once, at the start. `total == 0` just means the
  UI shows megabytes rather than a percentage.
- `download()` and `_convert()` call `_phase("Downloading…" / "Converting to CTranslate2…")` when an install is
  live, so the UI can say which half is running.
- `status()["install"] = install_view()` — a plain dict copy.
- The "isn't installed" message in `start()` mentions the new Download button first, and the .bat second.

**API** — `app.py`: `POST /api/whisper/install {key}` → `{"install": …, "status": …}`; `ValueError`/`RuntimeError`
become `ApiError` (HTTP 400) like the neighbouring settings route.

**Frontend** — `static/audio.js`, `renderTxBar()`

- Not-installed options are no longer `disabled` (still disabled while a transcription job is running).
- When the selected model isn't downloaded: a warning row with `[Download <size>]` (`data-winstall`). When an
  install for it is live: `Downloading 420 / 1,442 MB · 29%` plus a thin progress bar, or the conversion phase.
- A failed install shows its error in place of the row, and the button comes back.
- A watcher polls `/api/whisper` every second while an install is live; on `done` it refreshes the status, saves
  the model as the setting, and toasts; on `error` it stops and shows the message.
- `views.transcribe.show()` already refetches `/api/whisper`, so the panel can no longer go stale after an
  install started elsewhere (that staleness is what the user's screenshot showed).

**Copy** — `static/tour.js` step 3 says a model that isn't installed offers Download in the dropdown.

**Tests** — `tests/test_transcribe.py`

- New: unknown key raises `ValueError`; a second install while one is live raises `RuntimeError`; a stubbed
  `download()` that flips `_is_downloaded` ends in `state == "done"` and `status()["install"]["state"] == "done"`.
- The existing "not installed refuses to start" test keeps asserting the .bat hint, which the message still
  carries for CLI users.

## Left to the builder

- Exact wording/placement of the progress row (the bar is a flex row; it may need a full-width child).
- Whether to reuse `_show_progress`'s console bar or keep the sampler separate (kept separate: that one prints).
- Sample interval and whether to show percent at all when `total` is unknown.
