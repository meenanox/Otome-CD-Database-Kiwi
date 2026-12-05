# Multiple subtitle variants per track, attributed to their model — design

2026-12-04. Approved before building.

## Intent

One track can only hold one Japanese `.srt` and one English `.en.srt` today, and nothing records which
model produced either. The user wants to keep every run, see which model made each, compare JP against JP
and EN against EN (not only JP against EN), and choose which one the app uses — "compare or overwrite".

## Why

Transcription quality varies a lot between large-v2, large-v3 and kotoba on whispered drama-CD speech, and
re-running is cheap now that models install from the tab. Without kept runs, comparing means re-transcribing
and losing the previous result; without attribution, a kept run is anonymous.

## Goals

- Every transcription run is kept as a variant, named after its model, without losing earlier runs.
- Every translation run is kept the same way, and records which JP variant it was translated from.
- One variant per track is the **keeper** (★): the file the rest of the app uses. Newest run becomes keeper
  until the user stars another.
- The track menu lists the variants (model, date, keeper) with **Use**, **Delete** and **Compare**.
- Compare SRTs can pair any two variants: JP↔JP, EN↔EN, JP↔EN.
- Deleting a CD's audio folder or a variant never corrupts the rest.

## Non-goals

- No three-way or N-way diff, no cross-CD comparison.
- No per-track model selection UI beyond the existing CD-wide setting.
- No variant management on the phone (the phone keeps receiving the keeper).
- No automatic re-translation when the keeper changes; it is flagged, not started.
- Not changing what a "transcript" means for Jiten, mining, Anki, summaries or ZIP export.

## Constraints

- `scan()` must keep returning exactly one `transcript` and one `translation` per track: everything reads them.
- Model names contain dots (`Qwen3.5-9B`) and hyphens, so the filename format must survive `splitext`.
- Files live inside the CD folder when "save next to the audio" is on, which may be on another drive.
- `.srt` written beside audio is picked up by other players: the keeper must keep the plain name.

## Approaches

**A. Keeper keeps the plain name; variants live in the app's transcript store (chosen).**
`01 Track.srt` / `01 Track.en.srt` stay the keeper. Every other run is copied to
`data/transcripts/<key>/<rel>/variants/01 Track@kotoba-v2.srt`. Promoting copies a variant over the keeper
and demotes the old keeper. No consumer changes.

**B. Everything beside the audio, keeper recorded in a sidecar.** Portable with the CD folder, but `scan()`
must group variants and the genre of "transcribed?" question multiplies. Rejected: risk concentrated exactly
where everything reads.

**C. A `subtitle_variants` table in `collection.db`.** Easy to query, but a second source of truth next to
files that already get scanned, renamed and moved. Rejected: drift.

## Design

**Naming and parsing** (`audio/transcribe.py`)

- Variant file: `<stem>@<model>.srt` (JP) and `<stem>.en@<model>.srt` (EN). The `@` splits from the right,
  so `Qwen3.5-9B` can't be confused with the extension; the language tag sits on the left of it.
- A file without `@` is never a variant, so a hand-dropped `.srt` still behaves as it does now.
- The keeper is whatever occupies the plain name — no sidecar needed to find it.

**Index** (`variants/index.json` next to the variant files)

Only for facts the filename can't carry: when each run was made, and for EN, which JP variant it came from.
Shaped as `{"<stem>": {"primary": {"model", "at"}, "variants": [{"file", "model", "kind", "at", "source"}]}}`.
A missing or unreadable index degrades to filenames plus mtimes; it is never required to read a subtitle.

**Writing**

- A transcription of a track: demote the current keeper to `@<its model>.srt` (when a keeper exists), write
  the new run as the keeper, then record `primary = this model`. So newest wins until the user stars another.
- A translation: same procedure against the `.en.srt`, plus `source` = the JP variant it was translated from
  (its model), taken from the track's current keeper at the time.
- All writes go through one helper that writes a `.part` file and `os.replace`s it, as `subtrans` already does.

**Reading**

`variants(audio_dir, track_rel)` returns the keeper plus every variant, newest first:
`[{file, model, kind: "jp"|"en", at, primary, source, stale}]`. `stale` is true for an EN variant whose
`source` model is no longer the JP keeper. `scan()` is untouched: it still sets `transcript` / `translation`
from the plain names, so Jiten, mining, Anki, summaries, phone sync and ZIP export behave identically.

**Promotion / deletion**

- `promote_variant(audio_dir, track_rel, file)`: demotes the keeper, copies the chosen variant into the plain
  name, sets `primary`, rewrites the index. Refuses while a job for that CD is running.
- `delete_variant(...)`: removes the file and its index entry; refuses to delete the keeper (the UI offers
  "Use" first, or deleting it via the existing transcript delete flow).

**API** (`app.py`)

- `GET /api/cds/<id>/variants?path=<track>` → `{"variants": [...]}`.
- `POST /api/cds/<id>/variants/promote {path, file}` and `.../variants/delete {path, file}`.
- Compare keeps loading through the existing transcript endpoint, now called with a variant's path: `resolve()`
  already maps paths inside the store, and variants live there.

**Frontend** (`static/audio.js`)

- The track's ⋯ menu gains **Subtitles…** listing JP and EN variants: model, date, ★ on the keeper,
  `Use` / `Delete` / `Compare` per row. A stale EN variant reads "from kotoba-v2 · JP keeper is now large-v2".
- Compare SRTs gains two selectors (left / right) over that track's variants, defaulting to the keeper JP
  against the keeper EN — the current behaviour — with JP↔JP and EN↔EN selectable. Pairing stays time-based
  (`pairCues`), so runs with different segmentation show unmatched lines rather than a false clean diff.
- After Use/Delete, the panel refreshes the track's status so "has SRT" never disagrees with the keeper.

## Tests

- Round trip in a temp folder: transcribe (stubbed writer) twice with two models → two variants, second is
  keeper, first demoted, index agrees.
- Promote: keeper changes, old keeper becomes a variant, nothing is lost.
- A model name with a dot (`Qwen3.5-9B`) parses back exactly.
- A plain `01 Track.srt` with no `@` is never listed as a variant; a hand-dropped `.srt` doesn't become one.
- `scan()` still reports one `transcript` per track when variants exist, and ignores `variants/`.
- Missing/corrupt index → files still list, mtime order, no exception.
- EN variant records its source; changing the JP keeper marks it stale.

## Left to the builder

- Whether the variants list is its own dialog or a section in the existing ⋯ menu.
- Exact index key (stem vs. track path) and how to keep it tidy when tracks are renamed.
- Whether "Delete keeper" is offered at all, or only promotion.

## As built (2026-12-04)

- **Layout:** `data/transcripts/<key>/<rel>/variants/<stem>/<model>.srt` and `<model>.en.srt`, with `index.json`
  beside them (`{"primary_jp": {…}, "primary_en": {…}, "runs": {<file>: {at, source}}}`). The model name is the
  whole filename, so one kept run per model: re-running a model replaces its own kept file, and demoting a
  keeper made by the same model is skipped rather than duplicating it.
- **No separate dialog:** the Compare SRTs dialog gained the two source pickers (JP / EN, each listing every
  kept run with its model, date and `★ keeper`) plus **★ Use** and **✕** on the run on screen. The track menu
  entry is now "⇆ Compare / switch subtitles".
- **Deleting a transcript takes its kept runs** (Recycle Bin, same call), because without the keeper the runs
  would be unreachable: Compare needs `t.transcript`.
- **API as built:** `GET /api/cds/<id>/variants?path=`, `POST /api/cds/<id>/variants/promote` and
  `POST /api/cds/<id>/variants/delete`, all refusing while that CD has a job running.
- **Two bugs the build exposed, both fixed:**
  - *kotoba-whisper cannot do word timestamps.* A distilled model has no alignment heads, and asking
    faster-whisper for them is an access violation (`0xC0000005`) that kills the server mid-job, not an
    exception. `MODELS["kotoba-v2"]["words"] = False` now gates `_wants_words()`, the words sidecar and the
    Options checkbox.
  - *A drafted hotwords line could end the decode after the first window.* On a 3:10 track kotoba returned a
    single cue at 7.6 s and reported success. `_stopped_early()` now detects a decode that ends far short of
    the audio, retries with the bare names and then with no prompt, and records a warning if it still stops
    short. Verified on the real track: 1 cue → 45.

