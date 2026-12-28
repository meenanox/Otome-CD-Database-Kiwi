# Phone PC commands — design

Date: 2026-12-28. Applies to **Otome Lite** (`mobile/web/` screens, `phone/` bridge) and the
PC endpoints it calls. On the PC, transcription and translation jobs already queue up and run
without a browser open.

## Intent

While at home, use the phone to set the PC working on a CD — transcribe its missing Japanese
subtitles or translate it to English — without walking over to the PC. The phone is a remote
control and progress view; the PC still does the work.

## Goals

- A **PC** tab in the phone app (Android and the iPhone web version) that lists the PC's
  transcription and translation tasks, live and recently finished, with Stop for live jobs.
- Start **Transcribe** for a chosen CD (all tracks with no Japanese subtitles), or **Translate**
  for a chosen CD (all tracks with no English; missing Japanese is transcribed first, then the
  CD's glossary/voice notes are mined, then it translates).
- Start from the PC tab (pick a CD) and from a CD's own page (two buttons). Only CDs that the
  PC has linked to an audio folder can be picked.
- Tasks keep running on the PC if the phone disconnects or the app is closed.
- Commands work only when the PC is reachable (the existing `Home` connection); outside the
  home network the tab says so and offers the Connect screen.
- Translation started from the phone uses the engine/model most recently used on the PC.
  Whisper uses the PC's saved transcription settings.

## Non-goals

- No re-transcription or re-translation through the phone (no `force`/`Redo`); both tasks fill
  only what is missing. Use the PC for a redo.
- No choosing whisper models, LLM models, tracks, prompts, or mining options on the phone.
- No editing of subtitles, viewing transcripts, or Anki work from this section.
- No background notifications when a task finishes; progress shows while the app is open.
- No general shell/"run any app action" command runner. Only transcribe and translate for now;
  the task list and endpoint are shaped so more PC actions can be added later.
- No change to the PC desktop UI beyond remembering the last translation settings.

## Approaches considered

1. **A PC tab that starts the existing PC jobs through a small task service on the PC** (chosen).
   The PC owns the queue, settings and job state; the phone adds thin calls. This matches how
   the rest of the phone works at home (library covers, streams and shop checks all go through
   the PC) and means closing the phone cannot interrupt a job.
2. **Let the phone enqueue commands and let the PC poll for them.** Adds a command inbox, a
   second queue and a pairing-state question (what if the PC is off) for no benefit: the phone
   is online with the PC when it issues the command.
3. **Copy the PC's transcription/translation logic to the phone.** Heavy (Whisper, LLM requests)
   and would make the phone's battery and storage do the work the PC is already set up for.

## Design

### PC-side task service

New `core/mobile_tasks.py` (PC only; never bundled to the phone):

- `status()` — one list of the PC's transcription and translation jobs: live jobs first, then
  the most recent finished ones (capped), each with task type, CD, state, done/total, current
  track, progress, phase, error and counts. Also `translate.ready/label` from the remembered
  settings and whether the PC's Whisper model is installed.
- `candidates()` — CDs with an audio folder linked on the PC: id, title, series, catalogue
  number. The phone's picker filters this list; only these can be started.
- `start(cd_id, "transcribe"|"translate")` — calls `transcribe.start(cd)` (missing subtitles) or
  `subtrans.start(cd, …, force=False, learn=True, mine=True, transcribe_first=True)` using the
  remembered translation settings.
- `cancel(job_id)` — sets the existing job's cancel flag.
- `remember_translate(engine, opts)` / `translate_settings()` — stores the engine/options of
  the last PC translation in `data/mobile_translate.json`. The PC's metadata and subtitle
  translate handlers call this after a successful start, so "the last settings used on the PC"
  is current without a new UI. The phone is only told a ready flag and a display label; API
  keys never travel back to the phone.

`audio/subtrans.py` gains a small `jobs(limit=12)` matching `transcribe.jobs()`.

`app.py`: after the paired-device check, `/mobile/tasks` (GET), `/mobile/tasks/cds` (GET),
`/mobile/tasks/start` (POST) and `/mobile/tasks/cancel` (POST), alongside the other phone
calls. All require the paired token, so the phone cannot reach them from another device
without pairing.

### Phone bridge

- Android: `phone/api.py` adds `pc_tasks`, `pc_task_cds`, `pc_task_start` and `pc_task_cancel`,
  which forward to the PC through `phone/pc.py` (passing the PC's CD id).
- iPhone: `mobile/web/web.js` adds matching proxies that call the same `/mobile/tasks*` paths
  with the phone's token.
- No local database changes: jobs and settings stay on the PC.

### Screens (`mobile/web/app.js`, `index.html`, `app.css`)

- A sixth tab in the Android rail (fourth in the iPhone web version, which hides Add and
  Diary): **PC**, with the heading "PC command". Tabs may shrink from 64 px to fit six at
  360 px.
- The PC tab:
  - Not paired / offline: an explanation and a button that opens the existing Connect screen.
  - Online: a one-line note that jobs keep running on the PC; two start buttons
    **Transcribe a CD…** / **Translate a CD…**; **Running now** and **Recent** task lists. A
    live row shows its progress, phase and a Stop button. Translate is disabled with a hint
    until the PC has a remembered translation setup (translate something on the PC once).
  - Starting opens an in-tab CD picker: a local search field (title/series/catalogue number),
    rows of the PC's CDs with audio, and a back row. Tapping a CD starts the job and returns to
    the task list. A small cap on rendered rows keeps a large library light; typing narrows it.
  - The task list refreshes every few seconds while the tab is open and online, and only when
    the app is visible; it stops refreshing while the picker is open.
- CD detail (phone Library) gains **Transcribe on PC** and **Translate on PC** when the CD is
  on the PC, the PC is home, and it has an audio folder. The buttons call the same endpoints;
  a toast points to the PC tab for progress.
- Browser Back closes the picker before leaving the tab.

## Testing

- Unit tests for `core/mobile_tasks.py`: job-list ordering/fields; starting transcribe and
  translate dispatches with the right arguments and remembered settings; refusing a CD without
  audio; translation not ready; cancel of live vs finished jobs; remembered settings do not
  leak API keys via status.
- Phone-side tests for the new `phone/api.py` calls using a fake PC; a web.js syntax check /
  existing mobile tests.
- Mobile suite green (`tests/test_mobile*.py`), plus a browser smoke test with stub data for
  the PC tab (offline empty state, start picker, task rows and Stop).
- Bump the app version and build the signed release APK, as with the previous phone changes.
