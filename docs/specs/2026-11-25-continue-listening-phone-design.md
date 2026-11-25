# Continue listening on the phone (design)

Status: draft for approval, 2026-11-25. Builds on `docs/specs/2026-11-05-mobile-lite-design.md`.
**[my call]** marks what Claude proposed and the owner accepted without changing.

## Intent

Get back into a CD you're partway through in one tap, on the phone. The desktop Library already
has a Continue listening row (`static/app.js`, `listening.continue_listening()`); the phone doesn't.
This brings that row to the phone and adds a way to take a CD off it, on both.

It fits the phone's line ("look things up, shop, listen") inside an existing screen: no new tab,
no new settings.

## Goals

- A **Continue listening** row at the top of the phone's Library tab: every CD whose listening
  status is *In progress*, most recently played first (from any device).
- Each item: cover, title, and where you stopped ("Track 4 · 12:30").
- Tap: plays from the saved spot (track and second), streaming from the PC or from a downloaded
  copy, whichever the phone has.
- A CD stays in the row **until it's finished or you remove it**. Nothing drops off with time.
- CDs you can't play right now (away from home and not downloaded) **still show**, with a small
  "At home" mark and a faded cover [my call]. Tapping one opens its CD page with the hint
  "Plays when you're home, or download it to the phone next time you're home" [my call].
- **Remove from Continue listening**: long-press a cover on the phone [my call]; a small ✕ on hover
  on the PC [my call]. Removing on one side removes it on the other through the normal sync.
- Removing doesn't change the CD's status or its saved spot. Playing it again puts it back in the
  row [my call].
- The saved spot is shared: stop on the PC, the phone picks up there, and the other way round.

## Non-goals

- Changing how status (Unheard / In progress / Finished) is worked out.
- Automatic expiry of old in-progress CDs.
- A separate "recently played" or history screen.
- Continue listening anywhere other than the Library tab.

## Anti-goals

- A second library: the row stays one line tall however many CDs it holds (it scrolls sideways)
  [my call].
- A play button that fails silently away from home.

## Approaches considered

- **A. Sync the listening state to the phone; the phone builds the row itself. Chosen.** Works the
  same at home and away, and phone listening updates the row at once.
- B. Ask the PC for its list at home and keep the last answer. Rejected: away, the row goes stale
  (a CD started on the train wouldn't appear until home).
- C. A phone-only row from phone listening. Rejected: breaks the shared saved spot.

## How it is built

What already exists: the PC's `listen_state` table (`core/listening.py`) holds per CD `status`,
`last_at`, `resume_track`, `resume_t`, `resume_at`. `mobile_sync.index()` already sends each CD's
summary (status, last_at, resume) to the phone, which stores it in `listen_index`. The phone also
records its own plays in `listens_out` with `resume_t` until the PC acknowledges them.

New:

1. **PC: a "removed from row" flag.** A new column on `listen_state` (e.g. `cont_hidden`, default 0)
   with the time it was set, included in `_summary_row`. Cleared whenever a new listen for that CD
   is logged (so playing it again brings it back). `continue_listening()` skips hidden CDs and
   loses its limit of 8.
2. **PC Library row:** shows every in-progress CD in one sideways-scrolling line; a ✕ on hover
   calls a new endpoint that sets the flag.
3. **Phone → PC:** a new outbox kind, `cont_hide`, carrying the PC id and when it was removed.
   The PC applies it only if no listen for that CD is newer than the removal.
4. **Phone row:** built from `listen_index`, with the phone's own unsent listens in `listens_out`
   laid on top so a CD started or moved on the phone shows straight away. A CD hidden on the phone
   but not yet synced stays hidden locally.
5. **Phone tap:** at home or downloaded → start the Player at `resume.track` / `resume.t`.
   Otherwise → open the CD page with the hint above.

## Left to the builder

- Exact column and endpoint names, and the long-press timing (match the Player's hold-a-line).
- The "Track 4 · 12:30" wording when the track has a name instead of a number.
- Whether the row hides while a search or a Library filter is on (proposed: hides) [my call].
- Tests alongside `tests/test_mobile*.py` and the listening tests: hide → sync → PC hidden;
  hide then play → back in the row; away + not downloaded → "At home".
