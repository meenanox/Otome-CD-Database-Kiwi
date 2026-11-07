# Listening history — design

Date: 2026-11-07. Status: approved and built (core/listening.py).

## Why

The app knows what the user *owns* but not what they have *heard*. With thousands of owned CDs,
the user wants to see what is still unheard, pick up CDs they are partway through, and filter the
Library by listening status. A lot of listening happens on the phone (Otome Lite), so phone
listens must count too.

## Goals

- Record every track play on the PC Player and the phone Player.
- Give every CD a listening status: **Unheard / In progress / Finished**, worked out automatically.
- Show it in the Library (card mark, filter, sorts, Continue listening row) and in the CD detail
  (track ticks, listening line, override menu).
- Let the user clear the backlog of CDs heard before this feature existed (bulk Mark finished).
- Keep the resume spot in the database instead of browser storage, shared between PC and phone.

## Non-goals (for now)

- A stats page, a history timeline view, play counts as a sort. The log is designed so these
  can be built later without new data.
- Listening in other programs (foobar, Windows media player). Only the app's own Players record.

## Anti-goals

- Status must never be lost when the browser's storage is cleared.
- Cast talks and similar extras must never keep a CD from being Finished.
- Phone sync must never overwrite or double up PC history.

## Decided with the user

- **Finished** = every *story* track has been played. Cast talk / cast comment / free talk and
  similar extras are excluded.
- **Phone listens sync** to the PC through the existing outbox.
- **Storage: a play log** (approach A), chosen over per-track ticks (B) and a status-only field (C)
  because it keeps a timeline (last listened, relistens, future stats) at little extra cost, and
  rows from two devices merge without conflicts.
- **UI placement** as listed under *Where it shows*, approved as proposed.

## Rules (proposed by Claude, accepted by the user)

- **Extras** are tracks whose file or folder name matches the cast-talk part of the existing
  pattern in `scanning/folderparts.py` (キャストトーク, キャストコメント, フリートーク, アフタートーク,
  おまけトーク, cast talk/comment, free talk, after talk) plus コメント / "comment" in a track name.
  Extras are still logged when played; they just don't count toward Finished.
  Reuse or factor out that regex rather than writing a second list.
- **特典 / おまけ / bonus tracks count as story** unless they are cast talks (they are often real drama).
- **Copies are one track.** Format copies (`format_of` from `transcribe.scan`) and with/without-SE
  mixes (`alt_mix` / `nosfx`) count as the same track: hearing any copy ticks it.
- **A track counts as played** when the listener *heard* about 90% of it, or reached the last
  30 seconds having heard most of the rest. "Heard" means time actually played; seeking forward
  over a part does not count as hearing it.
- **"Every track"** means the audio files in the CD's linked folder as the Player lists them, not
  the library's typed tracklist.
- **Status:** Unheard = no story track played and no override; In progress = at least one story
  track played but not all; Finished = all story tracks played. A manual override
  (*Auto / Mark finished / Mark unheard*) wins over the computed status.
- **CDs with no linked audio folder** can't be played in the app, so their status only comes from
  the override (Claude's call).
- **Mark finished** also writes a listen dated today, so "last listened" and relisten counts make sense.
- **Relistens:** once a CD is Finished, it stays Finished. Playing it again adds rows (a second
  full pass counts as a second listen in "listened N times").

## Data

New tables in the library DB (`core/db.py` schema):

```
listens (
  id          INTEGER PRIMARY KEY,
  cd_id       INTEGER NOT NULL,
  track       TEXT NOT NULL,      -- path relative to the CD's audio_dir, as the Player uses it
  heard_s     REAL NOT NULL,      -- seconds actually played in this session
  length_s    REAL,               -- track length when known
  played      INTEGER NOT NULL,   -- 1 = met the "counts as played" rule
  started_at  TEXT NOT NULL,
  ended_at    TEXT,
  device      TEXT NOT NULL,      -- 'pc' or the phone's device id
  ext_id      TEXT,               -- the phone's own row id; UNIQUE(device, ext_id) makes sync idempotent
  UNIQUE (device, ext_id)
)
listen_state (                    -- one row per CD
  cd_id       INTEGER PRIMARY KEY,
  override    TEXT,               -- NULL = auto, 'finished', 'unheard'
  resume_track TEXT,
  resume_t    REAL,
  resume_at   TEXT                -- newest resume wins between devices
)
```

Status, "N/M story tracks heard", last listened and listen count are computed from these.
It is the builder's call whether to cache a computed status column for fast Library filtering;
the track list per CD comes from the folder scan, so a cache refreshed when a listen is written
(and when Library loads) is likely needed.

A **session** is one continuous stretch on one track: it starts on play and ends on track change,
pause longer than a few minutes, CD change, or page close. The PC Player sends it to the server
at the end of a session and every ~30 s while playing (upsert by session), so a crash or closed
tab loses at most a few seconds.

Deleting a CD deletes its listens and listen state. Backup/restore (Maintenance → Backup) includes both tables.

## Phone

- The phone Player records sessions the same way into its local store, keyed by PC CD id + track
  path (works for streamed and offline-album tracks).
- `store.pending()` adds `listens` and `resume` to the payload; `mobile_sync.apply()` inserts
  listens with `INSERT OR IGNORE` on `(device, ext_id)`, and takes the resume spot if newer.
- The index the PC returns gains each CD's status and progress so the phone shows the same marks.
- The phone must be updated before its listens sync; older phone versions simply send none.

## Where it shows

**Library**
- Card mark: nothing for Unheard, a progress ring + "3/7" for In progress, ✓ for Finished.
- Filter **Listened: Any / Unheard / In progress / Finished**, beside Owned.
- Sorts: **Recently listened**, **Least recently listened**.
- **Continue listening** row at the top: In-progress CDs, most recent first, up to ~8; click opens
  the Player at the resume spot. Hidden when empty.
- Multi-select bar: **Mark finished** (and Mark unheard / Auto, builder's call on wording).

**CD detail / Player**
- Track rows: ✓ heard, partial bar if started, "extra" label on cast talks.
- Listening line: "Finished 2026-10-30 · listened 3 times · last 4 days ago".
- Status menu: *Auto / Mark finished / Mark unheard*.
- Resume comes from `listen_state` instead of localStorage (the old localStorage value is read
  once as a fallback so the current spot isn't lost on upgrade).

## Left to the builder

- Exact thresholds (90% / last 30 s / pause timeout) — tune if they feel wrong in use.
- API shape of the new endpoints, and the status cache.
- Visual details of the ring, ticks and Continue listening row (follow the existing card styles,
  light and dark).
- README section and a short Maintenance/Health note if useful.
- Tests: status rules (extras, copies, seeking), sync idempotency, override precedence.
