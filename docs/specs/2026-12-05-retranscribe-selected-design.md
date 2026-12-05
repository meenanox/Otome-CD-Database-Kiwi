# Re-transcribe from the Library's selection bar — design

2026-12-05 · status: approved and built · small change

## Why

"I changed the Whisper model; select these CDs and transcribe them again" doesn't work today.
`transcribeSelected()` posts an empty body, `transcribe.start()` only queues tracks with no `.srt`,
and a finished CD comes back *"Every track already has a transcript"*, which the toast reports as
`N already subtitled`. The only way to redo one is per CD in the Transcription tab (a track's
`⋯` → Re-transcribe).

Wanted: from the selection bar, "Transcribe selected" should offer to re-transcribe CDs that already
have subtitles — a popup saying *"Re-transcribe with current settings?"* — before anything is queued.

## What it looks like

A small confirm dialog, like the Delete dialog (`#delOv`), raised **before anything is queued** and
only when at least one selected CD has a transcript:

```
 ┌──────────────────────────────────────────────────────────────┐
 │ Re-transcribe with the current settings?                     │
 │                                                              │
 │ 2 of the 3 selected CDs already have subtitles (14 tracks).  │
 │ 1 CD has none yet.                                           │
 │                                                              │
 │ Re-transcribing replaces the .srt files those CDs have now.  │
 │ With a different model, the run they have is kept under      │
 │ Variants; with the same model it is replaced.                │
 │                                                              │
 │              [Cancel]   [Only the unfinished]   [Re-transcribe all] │
 └──────────────────────────────────────────────────────────────┘
```

- "Re-transcribe all" is the primary button; focus starts on Cancel, so Enter doesn't overwrite by accident.
- Esc or a backdrop click = Cancel.
- Skips are named in the dialog's small print: `1 CD has no audio folder`, `1 CD is already transcribing`.

When no selected CD has a transcript, there is no dialog: the run goes straight to today's
gap-filling, exactly as now.

## Behaviour

| Selected CDs | Dialog | "Only the unfinished" | "Re-transcribe all" | Cancel |
|---|---|---|---|---|
| none transcribed | no | fill gaps (today) | — | — |
| some / all transcribed | yes | fill gaps (today) | every track of every selected CD is queued and re-written | nothing |

- **Only the unfinished** = today's call: `POST /api/cds/<id>/transcribe {}`; the server queues tracks
  without a `.srt` and answers "already has a transcript" for the finished ones (counted in the toast).
- **Re-transcribe all** = `POST /api/cds/<id>/transcribe {"force": true}` for every selected CD with an
  audio folder. Every track that isn't an alternate mix/format copy is queued again, existing or not.
  Writing a run over an existing keeper already does the right thing: the same model replaces it, a
  different model demotes the current run into the variants store first (`_demote`), so the old
  subtitles stay available in the track's `⋯` → Variants.

## Server change

- `transcribe.start(cd, paths=None, overrides=None, prompt=None, force=False)`: with `force` and no
  `paths`, `todo = [t["path"] for t in tracks if not t["alt_mix"]]` — the gap-filling line without the
  `not t["transcript"]` test. With `paths`, unchanged (naming a track already re-runs it).
- `/api/cds/<id>/transcribe` passes `force=bool(data.get("force"))`.
- Nothing changes for resuming: `job["_remaining"]` holds paths, so an interrupted forced run resumes
  by paths and stays forced.

## Client change (`static/app.js`, `static/index.html`)

- `transcribeSelected(mode)` with `mode` in `"" | "all"`: split the selection using `state.overview`
  (loaded at startup, refreshed whenever a transcription job finishes) into *no audio folder*, *no
  transcript yet*, *has a transcript*, *already transcribing* (a live job for that CD, if `pollJobs`
  has seen one), and *folder missing* (`overview.error`).
- The library-wide overview scan can still be running when the button is pressed (it reads every
  linked folder): any selected CD with no entry yet is asked for on its own, from the same endpoint
  with `?ids=…`, and merged into `state.overview` before the question is decided. That keeps the
  dialog right from the first second after the app starts, at the cost of scanning only those CDs.
- Dialog markup next to `#delOv` in `index.html` (`class="overlay"` + `section.modal.confirm`), state and
  handlers in `app.js`, styles reused. No new CSS unless the three buttons need a variant.
- The settings are *not* named in the dialog (no `/api/whisper` call on click: it probes the GPU and
  the dialog must open instantly); "the current settings" means what is saved in the Transcription tab,
  which is what `start()` reads anyway.
- Result toast keeps today's shape: `Queued N CDs · M re-transcribed · K already subtitled · J with no
  audio folder · E failed (<first error>)`.

## Non-goals

- No new select mode, card menu, or change to how a selection is started.
- The Transcription tab's own "Transcribe missing in N CDs" keeps its exact behaviour (same pre-flight
  could adopt the dialog later; not now).
- No history for same-model re-runs: the variant store names files after the model, so a redo with the
  same model replaces the keeper. Changing that is a separate change to the variants naming.

## Edge cases

- CD already transcribing: the server refuses it; counted as skipped in the toast, not a failure.
- CD with no audio folder: never queued; named in the dialog and the toast.
- Folder gone since the last scan: still queued (the server raises); counted as failed.
- Partially transcribed CD: "Re-transcribe all" redoes all its tracks, "Only the unfinished" does the rest.
- A stale overview only makes the dialog's numbers off; the chosen mode is what runs — `force` never
  consults the overview.

## Test

- `tests/test_transcribe.py`: a track with a `.srt` is queued by `start(..., force=True)` and skipped
  without `force` (same stubs as `test_same_track_in_two_formats_is_transcribed_once`: `is_installed`,
  a `Thread` that doesn't start).
- Manual: select 3 CDs of which 2 are done → dialog → "Only the unfinished" queues 1 → repeat with
  "Re-transcribe all": queues 3, and a changed model leaves the previous run under Variants.
