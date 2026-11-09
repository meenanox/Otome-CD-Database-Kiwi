# Diary — design

Date: 2026-11-09. Status: approved by the user 2026-11-09, not built yet.

## Why

The app knows what the user owns, what they have listened to (listening history) and, with the 📖 Learning
tab, how hard a CD is and which words they mined. What it can't hold is **what the user thought**: a review
after a CD, a note on a track that stood out, how a relisten felt years later. Each CD has one `rating` and
one `notes` box, which can't keep a dated history or a session that covered several CDs.

The **Diary** tab (placeholder added by the nav reorder on `claude/jiten-learning-integration-ea066b`) is
a calendar of the user's listening where they can log sessions and write reviews when they choose to.

## Goals

- An interactive **calendar** (Month / Week switch) that shows, without the user doing anything, what they
  listened to each day (PC and phone) and what they learned (words mined, pre-study decks).
- **Log sessions** added by hand with **+** on any day, today or in the past. A session holds CDs, tracks and
  learning items dragged in from that day's activity (or searched from the library), each with optional
  stars and notes, plus notes for the session as a whole.
- **Historic logging**: reviews and listens from before the app tracked plays can be logged on their real date.
- Diary stars are **linked to the CD's rating**, and each CD's detail panel shows its diary entries.
- Works on the **phone** too, and syncs both ways with the PC.
- An **R18 blur switch** at the top of the Diary.
- Diary data is **never lost**: it's in the library database, so daily backups cover it.

## Non-goals (for now)

- Entries about things outside the library's audio: games, events, concerts, general personal notes.
  The user's words: *"Just keep diary to CDs and audio related things for now, and audio related learning."*
- A timeline/journal reading view, stats, streaks, year-in-review. (The data allows them later.)
- Rich text, images or attachments in notes. Plain text.
- Making pre-study decks from the Diary (that stays in 📖 Learning).

## Anti-goals

- **No prompts.** Nothing ever asks the user to review after a track or CD. Logging is always their choice.
- Writing about a CD must never fake a listen: a logged listen only exists when the user ticks it.
- Changing a CD's rating later must never rewrite the stars of old diary entries.
- Phone sync must never duplicate, resurrect deleted or silently lose diary sessions.
- Deleting or merging a CD must never delete what the user wrote about it.

## Decided with the user

- **Calendar-first.** Click **+** on a day to add a **log session**, drag a listened track/CD into it, and
  write notes yourself.
- **Listens show on the calendar automatically**; logging is only manual, never prompted.
- **Learning ties in**: new words etc. from the 📖 Learning tab show on the calendar and can go in a session.
- **Ratings link back**: stars given in a diary entry become the CD's rating and show in both places.
- **Historic entries**: sessions and listens can be logged on past dates, and a logged listen can be edited
  later (untick, change date, change which tracks).
- **Old stars stay as they were**: changing a CD's rating in its detail panel only changes the current rating;
  diary entries keep the stars given at the time ("someone's opinion could change after reflection").
- **Phone writes too**, and diary data syncs across devices.
- **Scope**: CDs and other audio in the library, plus audio-related learning.
- **R18**: an on/off toggle at the top of the Diary.
- **Views**: a toggle between Week and Month.
- **Storage approach A** (own tables in the library database), chosen over one file per day (B: needs its own
  backup and sync code, slow per-CD lookups) and appending to the CD's notes field (C: no sessions, history
  or learning items).
- **UI** as in the draft shown in the conversation (described below), accepted as drawn.

## How it works

### Data (library DB, `core/db.py` schema; new module `core/diary.py`, Claude's call on the name)

```
diary_sessions (
  uid         TEXT PRIMARY KEY,     -- random id made on whichever device created it
  day         TEXT NOT NULL,        -- local date 'YYYY-MM-DD' the session belongs to
  time        TEXT,                 -- optional 'HH:MM' (defaults to now when made today, empty for past days)
  notes       TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL,        -- newest edit wins between devices
  deleted     INTEGER NOT NULL DEFAULT 0,   -- tombstone, so a delete syncs instead of the row coming back
  device      TEXT NOT NULL         -- 'pc' or the phone's device id that created it
)
diary_items (
  uid         TEXT PRIMARY KEY,
  session_uid TEXT NOT NULL,
  pos         INTEGER NOT NULL,     -- order inside the session
  kind        TEXT NOT NULL,        -- 'cd' | 'track' | 'words' | 'prestudy'
  cd_id       INTEGER,              -- NULL only if the CD was deleted (see below)
  track       TEXT,                 -- path relative to audio_dir, as listening history uses it
  title       TEXT,                 -- snapshot of the CD/track title when added, kept if the CD goes away
  stars       INTEGER,              -- 1..5 or NULL; the stars *at that time*
  notes       TEXT NOT NULL DEFAULT '',
  data        TEXT NOT NULL DEFAULT '{}', -- learning items: words list / deck name and count
  listened    INTEGER NOT NULL DEFAULT 0, -- "Count as listened" ticked
  updated_at  TEXT NOT NULL,
  deleted     INTEGER NOT NULL DEFAULT 0
)
learning_log (                      -- new: dated learning activity, recorded from now on
  id          INTEGER PRIMARY KEY,
  at          TEXT NOT NULL,
  kind        TEXT NOT NULL,        -- 'mined' | 'prestudy'
  cd_id       INTEGER,
  track       TEXT,
  word        TEXT,                 -- mined: the headword (+ reading in data)
  data        TEXT NOT NULL DEFAULT '{}',  -- prestudy: deck, card count; mined: Anki note id, line
  device      TEXT NOT NULL,
  ext_id      TEXT,
  UNIQUE (device, ext_id)
)
```

Claude's calls on the data:
- **Ids are text uids**, not integers, because sessions are created on two devices and merged.
- **Items sync with their session**: an edit to any item bumps the session's `updated_at`, and the whole
  session (with its items) is the unit that wins or loses. That keeps "newest edit wins" simple and a
  session never ends up half from one device and half from the other.
- **The calendar is computed, not stored**: a day's covers come from `listens` (by `started_at` local date),
  finished-that-day from the moment a CD's last story track was played (or a Mark finished listen), learning
  from `learning_log`, log marks from `diary_sessions`.

### Linked rating (Claude's rules, from the user's decisions)

- Giving stars to a `cd` item sets the CD's `rating` **if that session is the CD's latest-dated rated entry**.
  Logging an old 2023 review after a 2025 one does not overwrite today's rating.
- Changing the rating in the CD detail panel (PC or phone) only changes `cds.rating`. Diary rows are untouched.
- Stars on a `track` item are the track's own and don't touch the CD rating.
- The CD detail panel shows the history: "★3 2023-04-02 → ★5 2026-11-07 · now ★5".

### Count as listened (historic listens)

- Each `cd`/`track` item has a **Count as listened** tick. It's unticked by default, except when the item was
  dragged from that day's own listens (those are already real listens, so the tick shows checked and locked,
  meaning "this is a real play", not a second listen).
- Ticking it writes rows into `listens` with `device = 'diary'` and `ext_id = item uid (+ track)`, dated on
  the session's day, marked `played = 1`. For a `cd` item: one row per story track (same rule as the bulk
  Mark finished). For a `track` item: that track only.
- **Editable**: unticking deletes those rows; changing the session's day moves them; the item can be narrowed to
  chosen tracks. Listening status, "listened N times", and the calendar update to match.
- `(device, ext_id)` keeps it idempotent, so syncing or re-saving never doubles a listen.

### Learning log

- Recorded from now on: every word mined through the word picker / Anki mining path (`audio/anki.py`), on PC
  or phone, and every pre-study deck made (📖 Learning).
- On the calendar a day shows a 📖 mark; in the day panel, chips like "12 words mined · ○○" and
  "Pre-study deck · ○○ (40 cards)", which can be dragged into a session (the item keeps the word list).
- **Backfill (Claude's proposal):** a one-off "Import past mining from Anki" button (in Learning → Setup or
  Maintenance) that asks AnkiConnect for the app's mined notes and their added dates, using the CD tags the
  card builder already writes. Only works while Anki is open; skipped if it can't map a note to a CD.

### Phone sync

- The phone keeps the same three tables in its local store
  (`mobile/android/app/src/main/python/phone/store.py`). Sessions made or edited on the phone go into
  `pending()` as `diary` (whole sessions with items) and `learning`; `mobile_sync.apply()` upserts sessions
  where the incoming `updated_at` is newer and inserts learning rows with `INSERT OR IGNORE`.
- The PC's sync answer gains the diary: every session changed since the phone's last sync (including tombstones),
  plus learning log rows, so the phone shows the PC's entries. Covers come from the existing cover path.
- Phone-side "Count as listened" sends nothing extra: the PC writes the listen rows when it applies the session,
  so there's one writer for `device = 'diary'` rows.
- Older phone versions simply don't send or show the diary.

### Deleting and merging CDs (Claude's calls)

- Deleting a CD **keeps** its diary items: `cd_id` becomes NULL, the item shows its `title` snapshot with
  "no longer in library". The diary-made listens go with the CD as listening history already does.
- Merging duplicates moves diary items (and their listens) to the kept CD, like notes and rating today.

### Backup

- The three tables live in `collection.db`, so the daily/pre-action snapshots (`core/backup.py`) include them
  with no extra work. The manual JSON export/import (Maintenance → Backup) must add them too.
- Tests should check a diary round trip through both.

## Where it shows (as in the approved draft)

**Diary tab (PC)**
- **Header**: ‹ month/week title › · Today · **Month | Week** switch · **Blur R18** switch. Both switches
  remembered per device (browser storage on the PC, the phone's own storage on the phone).
- **Calendar (left)**: weeks start on Monday (Claude's call). Each day: date, small icons for "has a log" and
  "words mined", and up to 2 cover thumbnails (Month) or all of them (Week, taller cells) with "+N" for the rest.
  A ✓ badge on a cover = finished that day. Clicking a day selects it.
- **Day panel (right)**: the selected day.
  - *Listened this day*: CDs with their played tracks underneath (progress "3/7" or ✓), then learning chips.
    Every chip is draggable into a session.
  - *Sessions*: one card per session (time, items, notes). Each item: cover, title, stars, notes,
    Count as listened. A drop zone "Drop a CD, track or words here" and a library search box to add anything
    (that's how past listens are logged). Delete session / remove item with an undo toast.
  - **+ Log session** adds an empty session to the day.

**Phone (Otome Lite)**
- Same header and switches. The calendar fills the width; tapping a day opens the day panel as a page below
  it. Instead of drag, each listened chip has a **+** that adds it to a session (picking which session if
  there are several).
- A Diary entry point in the phone's tab bar (placement is the builder's call, following the phone's tabs).

**CD detail panel (PC and phone)**
- A **Diary** section: entries for this CD (date · stars · first line of notes), click to jump to that day,
  the rating history line, and "+ Log" to start a session today with this CD in it.

**R18 blur**
- R18 = the **Adult** system tag. When on: covers blurred (reuse the Tokuten `.nsfw` blur), title shown as
  "R18 CD · label", and the item's notes and learning words blurred. Tap/click reveals that one item.
  Default **off**. Untagged R18 CDs aren't caught (they can be tagged in bulk in the Library).

## Left to the builder

- Endpoint shapes, `core/diary.py` layout, how the calendar query is cached for a month.
- Drag-and-drop details (HTML5 drag on the PC; tap-to-add on the phone), keyboard access for the + buttons.
- Visual styling following the app's themes, light and dark; the draft's layout is the guide, not pixel spec.
- Where exactly the mining hook records `learning_log` rows (PC word picker, phone mining, pre-study build).
- Tests: newest-edit-wins and tombstones in sync, Count as listened idempotency and editing, linked rating
  rule (latest-dated entry only), CD delete/merge keeping entries, backup and JSON export round trips.

## Build order (Claude's proposal)

1. Tables, `core/diary.py`, PC endpoints, JSON export/import.
2. PC Diary tab: calendar (Month/Week), day panel, sessions, R18 blur.
3. Count as listened + linked rating + CD detail Diary section.
4. Learning log recording (+ the Anki backfill button).
5. Phone: store tables, sync both ways, phone Diary UI.
