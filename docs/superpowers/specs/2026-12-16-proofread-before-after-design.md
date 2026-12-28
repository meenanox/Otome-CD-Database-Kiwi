# Proofreading before/after view

## Intent

Proofreading reports "4 of 120 lines changed", which tells the user that something improved but not
what. They asked to see the actual old and new text in the proofreading results they already look at
after a run, instead of hunting for it in Compare.

## Goals

- Under each track with changes in the "Last proofreading finished" panel, show its changed cues:
  cue time, the text before, and the text after.
- Show only lines that actually changed. Unchanged lines and lines in a failed chunk are not listed.
- Keep the list read-only. The runs, the keeper, and the stale-English behaviour do not change.

## Non-goals

- Keeping the list after the app restarts. The runs remain in Compare as they do today.
- Word-level highlighting, editing the list, per-line playback, or a new Compare mode.
- Showing diffs for runs completed before this feature exists.
- Explaining why the model made a change.

## Approaches

1. **Capture the changed cues while proofreading and return them with the job result (chosen).**
   The job already carries per-track results and the panel already renders them. This is exact and
   immediate, with no new storage or API. The cost is that the list lives with the in-memory job, so
   it is gone after a restart.
2. Persist a diff file alongside each proofread run and load it from Compare. This survives restarts
   and works retroactively, but adds storage and an API for a view the user did not ask for.
3. Add an "old Japanese run vs new Japanese run" mode to Compare, diffing on the fly. It also
   survives restarts, but makes an already busy JP/EN dialog more complex.

The user asked for the before/after list in the proofreading results panel, so approach 1 is the
direct fit. No new compare UI is needed.

## Design

- `proofread_cues` starts recording one entry per changed cue alongside the existing count:
  line number, start and end time, before text, after text. `proofread_track` passes the list
  through in its result. A chunk that fails validation contributes no entries, because its lines
  stay unchanged.
- In the "Last proofreading finished" panel, a successful track with changes gets an expanded
  **Before / after** list directly under its summary line. It can be collapsed, and its height is
  capped with scrolling so a long list does not push the rest of the page away. If there are no
  changes, the panel stays as it is today.
- Each entry shows the cue start time and two labelled lines: **Before** (old text, muted red) and
  **After** (new text, green). Multi-line cue text is kept as it is in the subtitle.
- The existing "N of M lines changed", skipped-chunk note, and "English now stale" text stay in the
  summary. The list is additive.
- The list is read-only; the existing controls in Compare are still how the user promotes, deletes,
  or edits runs.

## Verification

- Extend `tests/test_proofread.py` to assert that a changed cue appears with the exact before and
  after text and timing, and that unchanged cues and failed chunks do not appear.
- Check that an unchanged proofreading run adds no list and looks as it does today.
- Syntax-check the JavaScript and exercise the panel in a temporary app instance with a completed
  job. The real subtitle files are not modified for verification.
