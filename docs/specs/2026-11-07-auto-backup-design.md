# Automatic backups — design

Date: 2026-11-07. Status: approved and built (core/backup.py).

## Why

Maintenance → Backup only runs when the user remembers to press it, and saves CDs as JSON without
covers, listening history settings or the app's other state files. Years of ratings, notes, hand edits,
tags and now listening history live in one `data/collection.db` on the D: drive. A bad bulk apply, a
corrupted file or a dead disk would lose them.

## Goals

- A backup made automatically, at least daily, without the user doing anything.
- Kept on a **different drive** from the app, so a failing D: doesn't take the backups with it.
- A safety copy right before bulk actions that rewrite many CDs.
- Restore from Maintenance in a couple of clicks, and a restore can itself be undone.

## Non-goals

- Cloud or off-site backup (the user can point the folder at a synced folder if they want).
- Backing up the audio files themselves, `data/catalogs/` (rebuildable) or caches.

## Decided with the user

- **Where:** drive **C:** (the user's choice over E:). Default folder `%USERPROFILE%\Documents\Otome CD backups`
  (Claude's call on the exact folder), changeable in Maintenance.
- **What:** the library database plus the small JSON state files; covers copied only when new (proposed by
  Claude, not objected to).
- **When:** daily on the first run of the day, plus right before risky bulk actions.
- **Keep:** last 7 daily + 4 weekly.
- **Restore:** a list in Maintenance with Restore; restoring saves the current state first.

## Approach

One sensible way, so no alternatives were weighed: a snapshot folder per backup with a consistent copy of
the database made with SQLite's online backup API (safe while the app is running, unlike copying the file),
plus a shared mirror for covers and transcripts that only ever adds new files.

```
Otome CD backups\
  2026-11-07_0912 daily\          one snapshot
    collection.db                 SQLite backup API copy (includes listens, wishlist, shopping, tokuten…)
    *.json                        data/*.json state files (mobile.json, rukoji_updates.json, whisper.json…)
    manifest.json                 when, why (daily / before Fix series / before restore), CD count, owned,
                                  app version, sizes
  2026-11-07_1015 before-fix-series\
  covers\                         mirror of data/covers: new files copied, nothing ever deleted
  transcripts\                    mirror of data/transcripts (Claude's call: Whisper output costs hours to redo)
```

- **Daily:** on start-up (in the background, a few seconds after the server is up) if the newest daily
  snapshot is older than today; and once a day if the app stays open past midnight.
- **Before bulk actions:** Fix series apply, Search for metadata apply, duplicate merges, title tidy-up,
  mojibake repair, Fix works split into sub-folders, CV name merges, backup import with Replace. Kept: the
  last 10 of these, separately from the daily/weekly ones. Skipped if one was made in the last 10 minutes
  (applying twice in a row shouldn't make two).
- **Keep:** 7 most recent daily; the newest snapshot of each of the last 4 ISO weeks; 10 pre-action;
  restores' own "before restore" snapshots count as pre-action. Pruning only deletes snapshot folders it
  made (named by the pattern above, with a manifest), never anything else in the folder.
- **Drive missing / folder not writable:** no fallback to D:. The day's backup is skipped, the Activity
  panel records why, and Maintenance shows a warning with the last good backup's date. A start-up toast if
  the last good backup is more than 3 days old.
- **Restore:** Maintenance → Backups lists snapshots (date, reason, CD count, size). Restore first takes a
  "before restore" snapshot, then copies the snapshot's database into the live one with the backup API (no
  restart needed) and puts back its JSON files; covers/transcripts missing from `data/` are copied back from
  the mirror. The page reloads the library afterwards.
- **Settings** (`data/backup.json`): folder, on/off, last result. Maintenance shows: folder (Change… / Open),
  last backup, next due, Back up now.
- The existing manual JSON export/import stays as it is.

## Left to the builder

- Module layout (`core/backup.py` suggested), endpoint shapes, Activity entries.
- Exact hook points for the pre-action snapshots.
- Tests: retention pruning, skipped-when-missing, restore round trip, never deleting foreign folders.
