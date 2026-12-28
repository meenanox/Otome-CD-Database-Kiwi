# Japanese subtitle proofreading with the local LLM

## Intent

Whisper's Japanese subtitles contain mishearings: a kanji with the same sound, a name or place
spelled wrong, a word split in the wrong place. One wrong kanji can then derail the English
translation. On Red Bell, the Japanese line had `証人ギルド` while the glossary's English side said
"merchant Guild"; the translator's result was an "onlookers/witness guild" that made no sense.

We want an explicit **Proofread Japanese** action that reads the track's current Japanese subtitle,
asks the local LLM to fix only clear transcription errors using the CD's own facts and glossary,
and saves the corrected Japanese as a new run. The old run is kept so the user can inspect and
revert. This is a separate step, not something that silently happens during translation.

## Goals

- Find and fix clear Japanese transcription errors before translating.
- Preserve timing, cue count, cue order, and line structure. Only the text changes.
- Save the result as a new Japanese run; keep the previous run available in Compare SRTs.
- Make the change inspectable: the user can compare old and new, promote either, or revert.
- Use the local LLM already selected in Translate options. No new model setting.
- Make it safe to use on hand-edited subtitles because the user explicitly chooses to run it.

## Non-goals

- English proofreading. That is a later feature.
- Automatically running proofreading inside Translate in this version.
- Rewriting style, restructuring sentences, merging/splitting cues, or translating anything.
- Re-decoding the audio or running Whisper again. This works from the current text.
- Changing the glossary. The proofreader may use the glossary's English meanings, but it does not
  edit glossary lines.
- Automatically re-translating the English. Existing English runs become stale; the user decides
  when to redo them.
- Proofreading formats the run system does not manage. In v1 only a standard Japanese `.srt`
  keeper is eligible; `.vtt`, `.lrc`, `.ass`/`.ssa`, plain `.txt`, and language-tagged files such
  as `.ja.srt` are skipped with a clear message.

## Anti-goals (what would make this a failure)

- Changing a cue's start, end, or position.
- Losing the original Whisper run.
- Silently accepting a reply whose line count differs from the input.
- Saving a "proofread" run that changed nothing, creating noise and falsely making English stale.
- Calling a web translation service. Proofreading is local-LLM only.
- Blocking or racing transcription or translation on the same CD.

## Constraints

- The app's Japanese subtitles are stored like other runs: a keeper plus variants under
  `data/transcripts/<key>/…/variants/`. `transcribe.save_run` promotes a new keeper and demotes the
  old one. It does not keep two runs under the same label, so each successful proofread needs a
  unique label.
- LM Studio model IDs can contain a slash (`qwen/qwen3-14b`), which is not safe in a run label /
  filename. The proofreading run must use a distinct, path-safe label. While doing this, the
  builder should also make subtitle-translation run labels path-safe, because choosing a Qwen model
  for translation currently stores a slash-containing run name and breaks its history.
- Changing the Japanese keeper changes `primary_jp.model` in the track's index. The variants code
  already marks English runs made from the old Japanese as `stale` when the run has a recorded
  Japanese source. Imported/old English with no recorded source is not marked by that rule.
- Existing local LLM calls go through `audio.translate._chat`; it supports `reasoning_effort` and
  returns content with the thinking markup stripped. Use that rather than a second HTTP client.

## Approaches considered

### 1. Run inside Translate (automatic)
A checkbox in Translate options proofreads each track, then translates it. Best for set-and-forget,
but it rewrites hand-edited Japanese, makes a proofreading mistake flow straight into the English,
and adds a second LLM stage to a job that already has many moving parts.

### 2. Separate Proofread Japanese action (chosen)
A button on the Transcription tab and in a track's menu. It produces a new Japanese run, and the
user can inspect it in Compare/Switch before translating. It is safe on existing hand-edited
subtitles, because nothing happens unless the user presses it.

### 3. Flag-only review
The LLM returns suspected lines and the user accepts them in Compare SRTs. The safest, but it
needs a new accept/reject UI and makes the user repeat the work one line at a time. It can be a
future refinement once the proofreader's quality is known.

**Decision:** approach 2. The user explicitly chose a separate action after seeing the tradeoffs.

## Design

### Where the action appears

- **Transcription tab, selected-tracks bar:** add a **Proofread** button beside Transcribe and
  Translate. It acts on the ticked tracks that have a Japanese subtitle. The button uses the local
  LLM/server currently selected in Translate options.
- **Track ⋯ menu:** add **Proofread Japanese**. It acts on that one track.
- The action is available only when at least one target track has a Japanese transcript and the
  Translate options are using a local LLM with a model selected. With Web selected, pressing it
  explains that proofreading needs the local LLM.
- No Library-wide batch action in this version. The selected-tracks button covers a CD's tracks.

While a proofreading job is running for the CD, show the same kind of progress/Stop line used by
transcription or translation (`Proofreading <track> · n/m`), and disable starting another
proofreading, transcription, or translation for that CD. Add `pjob` to `/api/cds/<id>/audio` so a
page reload can resume showing a running job.

### What the proofreader reads

For each target track:

- The track's current **Japanese keeper** (not an older variant the user happens to be viewing).
- The CD's catalogue facts: title/title_jp, series, voice actors and character names, characters,
  synopsis, track list, genres/original work where present, and the saved Whisper prompt/name hints.
  These are the authority for names and places.
- The current combined glossary (global + CD), **both sides**. The English side is the semantic
  target; this is what lets the proofreader notice that a line's `証人` (witness) should be `商人`
  because the intended term is "merchant". The Japanese side of a glossary line can itself be wrong
  when it was mined from the bad transcript, so it is a hint, not absolute authority.
- No English subtitle. The current English may be the thing that went wrong; it should not be used
  to decide the Japanese source.
- Not the audio, and not tone notes. Tone notes describe how someone speaks, not how to spell a
  word or a name.
- Only a track whose current Japanese keeper is a standard `.srt`. Other transcript formats are not
  proofread in v1, because the existing keep/variant machinery cannot demote and restore them
  safely.

### Prompt and chunking

System rules (minimal-edit proofreader, adapted from `tests/_bench_proofread.py`):

- You are proofreading a machine-transcribed Japanese drama CD subtitle.
- Fix only clear transcription errors: homophone/wrong kanji, misheard names and places, split
  words, and terms contradicted by the catalogue/glossary.
- Use the CD metadata and glossary's English meanings to choose the intended word. If the
  meaning is not clear, leave the line unchanged.
- Before proofreading, audit glossary entries whose Japanese term appears in the lines: if the
  Japanese and English sides genuinely conflict and a homophone fits the English meaning, the
  Japanese side is the mis-transcription. Give the model a concrete example
  (`証人`/witness vs `商人`/merchant); in the real-model test the generic instruction alone was not
  enough, while the example caught the Red Bell line.
- Do not translate, rephrase, add/remove/merge/split lines, or change punctuation. Return each
  line as-is when no clear error exists.
- Return a JSON object `{"lines": [ ... ]}` with exactly one string per input line, in the same
  order. No prose, names, or markdown in the output.

Send requests in chunks so a long track fits the local model:

- Chunk the target cues into roughly 40 cues / at most about 3,000 characters of line text,
  whichever comes first.
- Include up to 4 cues before and 4 cues after as read-only context, clearly marked as not to be
  returned. This lets a pronoun or a name carry across the boundary without asking the model to
  edit the neighbours.
- Include the metadata and full glossary once per request, then the context before, target lines,
  and context after, with a short statement of which array is to be returned.
- Reasoning is off for this pass, matching subtitle translation; hidden thinking is not worth the
  time on a straightforward text correction. Use `max_tokens` around 4,096.
- Use a single retry if the reply is not a clean `lines` array of the right length or contains an
  empty replacement for a non-empty input line. If the retry also fails, leave that chunk unchanged
  and record it as skipped; continue with the rest of the track.

This is the same "minimal edit, same count" idea as the existing bench, made robust for long tracks
and chunked requests.

### Saving the result

- Build new cues with the same start/end values and only the text replaced from the model output.
- If at least one line changed, save a new Japanese run as the keeper with a unique, path-safe
  label such as `proofread (<model>) <date time>` (exact display format left to the builder). Every
  proofread pass gets its own label, so a second pass with the same model does not replace the
  first proofread run; the old keeper is demoted into variants and Compare SRTs can show all of
  them. The changing label also means English made from an older Japanese keeper is correctly
  marked stale on every successful proofread. If no line changed, save nothing and report "no
  changes".
- A proofread run is a normal Japanese run: the player, translation, mining and variants continue
  to use the current keeper. Its label should make it obvious that it is proofread rather than raw
  Whisper.
- If the track already has English, changing the Japanese keeper will mark tracked English stale
  through the existing provenance rule. The proofreading job result always warns when English
  exists (tracked or not), because it was made from the old Japanese and should be checked or
  re-translated. Neither the English file nor the translation job is changed automatically.
- Do not edit the glossary or any English file.

### Job, API and guards

- New module `audio/proofread.py`, following the pattern of `audio/summarize.py` /
  `audio/subtrans.py`: a job record with `state`, `total`, `done`, `track`, `results`, `error`,
  `cancel`; a lock so proofreads run one at a time; `active_job`, `latest_job`, `get_job`, `start`.
- The job works through the given track paths in order. Tracks without a Japanese transcript are
  reported/skipped; if none qualify, `start` raises a clear error.
- `POST /api/cds/<id>/proofread` takes `{base_url, model, paths}` and returns the job.
- `POST /api/proofread/<job>/cancel` sets cancel. `GET /api/jobs/<id>` dispatches to
  `proofread.get_job`. `/api/cds/<id>/audio` returns a `pjob` field.
- Refuse to start proofreading when that CD already has a transcription or subtitle-translation
  job running. Conversely, `transcribe.start` and `subtrans.start` must refuse while that CD has a
  proofreading job, so neither process can race the keeper that is about to change. The same-CD
  guard is enforced on the server, not just by disabled buttons.
- For a chunk that remains unusable after the retry, the rest of the track should still be saved
  when at least one line changed. Report the skipped chunk in the job result. If the LLM server is
  down, fail the job with the server error as translation does.

### Feedback and inspection

- The job result reports per track: lines changed/total and whether any English exists / is stale.
- On completion, show a short toast ("Proofreading: N lines changed in M tracks") and refresh the
  track data. A "Compare" path already exists in the track menu; the changed count can point to it.
- Compare SRTs already lists runs by label and lets the user promote an older run. No new compare
  UI is needed for the first version.
- The old Japanese run remains available after the new keeper replaces it, so "undo" is promoting
  the old run back.

## Testing

- Unit tests (using a fake reply / monkeypatched `_chat`, no real LLM):
  - a happy path where text is replaced but start/end, count and order are unchanged;
  - a bad reply: wrong count, malformed JSON, empty replacement → chunk left unchanged, retry
    counted; partial track still saves if another chunk changed;
  - metadata and glossary both reach the prompt, and the glossary's English side is present;
  - no changes → no new run; changes → new run becomes keeper and old run remains in variants;
  - proofreading the same track twice with the same model creates two proofread runs (the previous
    proofread run is kept) and makes English from the first pass stale;
  - English made from the old Japanese is marked stale after proofreading; English with no
    recorded source still produces a warning;
  - a track with no Japanese is skipped; no-eligible-tracks error;
  - non-`.srt` Japanese transcripts are skipped in v1;
  - same-CD active-job guards (proofread vs translation/transcription);
  - path-safe proofread run label for a model id containing `/`.
- Manual/round-trip check with a real local model on a known-bad transcript (the existing
  `tests/_bench_proofread.py` has a known wrong/right term list) to ensure the prompt actually
  fixes homophone kanji without rewriting good lines. This is not a CI test.
- Use `PYTHONUTF8=1 python tests/_run_tests.py …` as the project's test runner.

## What is left to the builder

- Exact wording/format of the metadata block and the context-before / target / context-after
  envelopes; keep the rules above and keep line counts explicit.
- The precise run-label format (must be unique per pass, readable in Compare, and path-safe; include
  a date/time or another per-run stamp).
- The exact chunk cut-off implementation; keep the ~40-cue / ~3,000-character target and the
  read-only context.
- Whether to share any prompt helpers with the existing `tests/_bench_proofread.py`; the bench
  itself can remain a standalone experiment.
- UI styling and the precise toast/status text.

## Future

- English subtitle proofreading as the next separate action.
- An option to run proofreading inside Translate once the separate pass is trusted.
- A separate proofreading model setting, if switching the Translate model every time becomes
  annoying.
- Suggesting glossary corrections when proofreading finds a glossary line that contradicts the
  Japanese source.
- Supporting `.vtt`, `.lrc`, `.ass` and language-tagged Japanese transcripts, once the keep/variant
  machinery can demote and restore them.
