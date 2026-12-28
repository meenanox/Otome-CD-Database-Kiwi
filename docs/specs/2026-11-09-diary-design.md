# Diary — design

Date: 2026-11-09. Status: approved 2026-11-09. Built 2026-11-10: PC (core/diary.py, static/diary.js) and phone, Otome Lite 0.1.13 (phone/diary.py, Diary tab; sessions sync both ways, the PC sends the last 400 days of plays and learning). Improved 2026-12-25 on the PC (see *Improvements* below).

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
- A **Summary review** sub-tab: a snapshot of the user's listening for a chosen **month or year**
  (added 2026-11-09, see *Summary review* below).

## Non-goals (for now)

- Entries about things outside the library's audio: games, events, concerts, general personal notes.
  The user's words: *"Just keep diary to CDs and audio related things for now, and audio related learning."*
- Streaks, tier lists, all-time or custom-range summaries. (The data allows them later. A reading view was on
  this list too; since 2026-12-25 there is one, the Entries tab.)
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
- **Summary review** (added after the first approval): a snapshot of the user's data over time, modelled on a
  year-in-review screenshot the user shared (headline numbers, month-by-month chart, best of the year,
  franchises, series, voices heard most). The user left the period choice to Claude with "Month and year make
  most sense", so it's **Month or Year**.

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

## Redesign (2026-11-10): one entry per CD, From–To, a diary page per CD

After using the first build the user asked for a different shape, shown with a reference screenshot of a
per-CD diary page. Decided with the user:

- **An entry is one CD over a From–To period** (chosen over day sessions holding several CDs). Stored as a
  session with one CD item and a new `end_day` column (NULL = one day). The calendar shows the entry's cover on
  every day from From to To. A synced copy without `end_day` (an older phone) keeps the one already stored.
- **Series search → mini-cards → drag onto the calendar.** The Calendar's side panel has a search box: matching
  series (click one to see all its CDs) and matching CDs, as small cover cards. Dragging a card onto a day starts
  that CD's entry there (or opens the existing one) and opens its diary page. Clicking a card adds it to the
  selected day.
- **Click a cover on a day → that CD's diary page**; click a day → its entries and plays in the side panel.
- **The diary page**, laid out like the user's screenshot:
  - *My diary*: listening status with Auto / Mark finished / Mark unheard, From and To dates, the favourite
    heart, stars, **Spice / Fluff / Angst / Comedy** enjoyment scales (1–5 each, stored in the item's
    `data.scales`), Count as listened (dated on To), notes, other entries for the CD, new entry (relisten),
    delete.
  - *📖 Learning* (in place of the screenshot's AI summary): words mined from the CD (learning log) and
    **learning notes**, kept per CD across its entries in a new `diary_cd_notes` table.
  - *Parts*: the tracklist, from the audio folder with ✓ for played tracks, else the catalogue tracklist.
- Claude's calls: clicking a cover that only has a play (no entry yet) starts an entry for it; moving From keeps
  the entry's length; the scales' icons are 🌶️ 🩷 💧 😆.
- The phone (Otome Lite 0.1.14) has the same model: entries per CD with From–To, a search for series and CDs (tap a
  card to add it to the chosen day), and the same page (My diary, Learning, Parts at home). Learning notes sync both ways.

## Improvements (2026-12-25, PC)

The user asked for the Diary to be improved without further questions, so everything here is Claude's call. Where
it differs from the text around it, this section is right.

- **Nothing written gets lost.** Every entry, and every CD's learning notes, is saved by its own small queue
  (*saving* in `static/diary.js`). Unsaved text also stays in the browser (`otome.diaryUnsaved`) and is sent when
  the page is opened again. A save says which copy it started from (`base`); if the entry was changed on the phone
  or in another window meanwhile, the server answers with that copy and the page joins the two texts.
- **Looking isn't writing.** Clicking a cover that was only played opens its page as a draft. It becomes an entry
  with the first word, star or other change.
- **One entry per CD and day**, unless "+ New entry (relisten)" is used. A second one is listed and marked.
- **Dates** count when the box is left or Enter is pressed, not at every digit. Typed dates before 1980 or more
  than a year ahead are refused; copies from a phone or a backup never are.
- **Deleting** asks only when something was written, then offers Undo for 10 seconds.
- **Calendar**: click the month's name to jump to any month (a dot = something there). Arrow keys, Home, End and
  Page Up / Page Down move between days.
- **Entries tab** (new): everything written, newest first, with a search over notes, titles, series and voices, and
  filters for what, rating and order. Learning notes are listed too.
- **Learning notes outlive their CD.** Deleting a CD keeps them (listed under Entries, where they can be deleted);
  merging duplicates joins both texts.
- **Addresses**: `#diary/entries`, `#diary/summary`, `#diary/entry/<uid>`, so Back, reload and links work.
- **Summary**: hours and finished CDs are two charts with their own scale. A month opens its days, a day opens
  the calendar; the numbers are also a table. New: comparison with the period before, *Most listened* by hours, and
  *The flavour of…* (Spice, Fluff, Angst, Comedy).
- **Import past mining from Anki** is built: Learning → Setup → *Words you mined before*. It only reads Anki, shows
  the count first, and adds nothing twice. Cards whose CD isn't in the library, or whose name two CDs share, are left
  out and counted.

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

## Summary review

The Diary gets two sub-tabs under the main tab bar: **Calendar** (everything above) and **Summary**
(Claude's call on the names; the user's screenshot also had "Tier lists", which is left out for now).

**Period picker (Claude's calls):** a **Month | Year** switch and ‹ period › arrows (or a dropdown of the years
and months that have data). It opens on the current month and remembers the last choice per device. Everything
below is computed for the chosen period on the fly from `listens`, `diary_*`, `learning_log` and the CDs' own
fields. Nothing new is stored.

**Headline numbers**
- **Finished**: CDs that became Finished during the period (their last story track played, a Mark finished, or a
  ticked Count as listened). A relisten finished again in the period counts too, shown as "31 finished
  (3 relistens)".
- **Started**: CDs whose first story track was ever played during the period.
- **Hours heard**: sum of `heard_s` for listens in the period. Diary-made listens (`device = 'diary'`) count
  toward finished/started but **not** hours, since no one timed them (Claude's call).
- **Average rating**: the mean of diary stars given during the period, on the app's 5-star scale, with
  "from N entries". If there are none, the mean current rating of the CDs finished in the period, labelled as such.
- **Reviews written**: diary items with notes or stars made in the period.
- **Words mined**: from `learning_log` (an addition over the screenshot, because Learning is part of the Diary).

**Charts and lists**
- **Over time**: bars for *CDs finished* and *hours heard*, by month for a Year and by day for a Month.
- **Best of {period}**: up to 10 CDs listened to in the period, ranked by the stars given in that period's
  diary entries, falling back to the CD's current rating, ties broken by hours heard. Cover, title, stars,
  rank badge. Click opens the CD.
- **Franchises** and **Series**: CDs listened to (any story track played) per `series`. Where a series name has
  "›" (e.g. "DIABOLIK LOVERS › …"), the part before it is the franchise; otherwise franchise = series. Bars with counts.
- **Voices you heard most**: cast of the CDs listened to, counted per CD, using the merged CV names
  (`va_aliases`). Click a name to open their 🎤 Voice page (or the Library filtered by them if that isn't built).
- **Learning** (small card): words mined, pre-study decks made, the CDs most words came from.
- Empty periods show a short "Nothing heard in {period}" line instead of empty charts.

**R18**: the same **Blur R18** switch sits at the top of both sub-tabs and blurs Adult covers and titles in
Best of and in the lists.

**Phone (Claude's call, open to change)**: Summary is **PC-only** at first. The phone doesn't hold the PC's full
play log, so a phone summary needs either the PC to send the computed summary in the sync answer or the full
log synced down. That can come later.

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
6. Summary review sub-tab (PC). It only reads existing data, so it could also be built right after step 1.
