# Jiten learning integration — design

Date: 2026-11-09. Status: approved and built (audio/jiten.py, static/learning.js).

## Why

The user studies Japanese with drama CDs. The app already transcribes tracks (`.ja.srt`) and mines
single words into Anki (Lapis cards with the line's audio). What it can't tell is **how hard a CD is
for this user**, or help them **learn a CD's words before listening**. Jiten (jiten.moe) knows which
words a user knows and parses Japanese text into dictionary words, so it can supply both.

A throwaway trial on 2026-11-09 (Azusa, DIABOLIK LOVERS MORE, BLOOD Vol.04) proved the pieces work:
one `/api/reader/parse` call per batch of lines returns each line's words with the user's known state
and frequency rank. A 40-card pre-study deck was built with the app's own card builder and accepted
for review.

## Goals

0. **A 📖 Learning section** in a reordered top nav, holding everything about studying, with
   Learning mode moved into it from the Player.
1. **Jiten connection**: an API key field anyone can fill in, a Test button, and the key kept locally.
2. **Difficulty ratings** for every disc and track that has a Japanese transcript, measured against
   the user's Jiten known words, on the PC and the phone.
3. **Pre-study decks**: from a disc (or one track), build Anki cards for the common words the user
   doesn't know yet, in the same card format as normal mining, with the actor's line as audio.

## Non-goals (for now)

- Pushing words into a Jiten study deck, or reviewing in Jiten's SRS. (The API supports it; later.)
- Making pre-study decks *on the phone*. The phone shows ratings; decks are made on the PC.
- "Text only until I've listened" pre-study cards. Cards include the line's audio.
- Retagging existing mining cards (`CD::…`) under an `OtomeCD::` root.

## Anti-goals

- **Never update, move or retag a note the user already has** while making a pre-study deck. (The
  word picker's add-or-update path does this; pre-study must not, or deleting a pre-study deck would
  delete real cards.) Duplicates are skipped and listed.
- The API key is never written to git, logs, error messages or the phone sync.
- Nothing is sent to Jiten unless a key is set; without a key the whole feature stays hidden.
- Rating the library must not block the UI or hammer Jiten's rate limit.

## Decided with the user

- **Top nav order**, in three groups with small dividers between them:
  **💿 Collection · 🎤 Voice · Diary** | **Player · 📖 Learning · 🎮 Tokuten · Transcription** |
  **🛍️ Shopping · Maintenance**. Library is renamed Collection (same view); 🛒 becomes 🛍️.
- **🎤 Voice and Diary are blank tabs for now**: they open an empty page. What goes in them is
  decided later, in their own designs. Diary's intended purpose (from the user): a calendar-based
  diary for writing reviews after listening to a track or CD, feedback, and personal notes.
- **Learning mode moves into 📖 Learning.** The Player keeps Listen and Read along only.
- **Badge shows all four**: word coverage (bar), line comprehension, new-word count, and a label
  (Easy / Comfortable / Stretch / Hard). Layout as in the web and mobile mockups of 2026-11-09:
  pill on the cover + bar + one stats line on library cards; four columns per track row in the CD
  view; stat tiles on the phone's disc screen; "Easiest for me" sort and label filter chips.
- **Discs without a transcript** show "Transcribe to rate" (no badge).
- **Card format = the existing mining format**: `anki.build_pick` (Yomitan WORD format when its
  API answers, else built-in Jitendex/JPDB with Lapis field names), SentenceAudio clip, cover
  Picture, MiscInfo, plus the existing `CD::<title>`, `TrackNN` and `OtomeAudioWeb` tags.
- **Pre-study tag**: `OtomeCD::PRESTUDY::{CDNAME}` (CD title through `anki.tag_safe`).
- **Anki is where cards are reviewed**; Jiten is where the app reads what the user knows.

## Proposed by Claude (the user can override)

- **Known** = Young, Mature, Due, Mastered, Redundant. **Blacklisted** words are left out of all
  counts. New and Suspended count as unknown.
- **Label from line comprehension**: Easy ≥ 80%, Comfortable 60–80%, Stretch 40–60%, Hard < 40%.
  Thresholds live in one place so they can be tuned.
- **Common** = Jiten frequency rank ≤ 25,000. "New words" on a badge shows the total and how many
  are common.
- **Pre-study deck**: its own setting, default `MiningGroups::OTOME-PRESTUDY` (beside the mining
  deck), so a disc's pre-study cards can be deleted without touching mined cards.
- **Fixing the trial's problems**:
  1. *Stale Jiten known list* → a "Send my Anki words to Jiten" button (Jiten's
     `import-from-anki`), with a confirm that says it changes the user's Jiten account.
  2. *Headword drift* (こっち → 此方, よくなる → 良い) → keep Jiten's spelling and reading for
     Expression; the dictionary entry is only used if it agrees, else Jiten's own meanings fill it.
  3. *Too-short lines* → a line must have at least 6 characters of text; prefer lines with one
     unknown word, then 8–40 characters.
  4. *Card order* → real track number (`anki.track_number`), then line order.
  5. *Noise* → skip names, interjections, particles, suffixes, prefixes, auxiliaries and copulas.
- **Preview before creating**: the dialog lists the chosen words (word, reading, meaning, line,
  track) with ticks; the user can untick before pressing Create. Defaults: up to 40 cards, common
  words only, whole disc or one track.

## How it works

### 📖 Learning section (proposed by Claude)
Sub-tabs, styled like Maintenance's:
1. **Learn**: Learning mode as it is today (whole transcript, every word clickable, word picker,
   mining), with a CD and track picker beside it. It plays through the same audio element as the
   Player, so switching tabs never stops playback. The Player gets a "📖 Learn this track" button
   that opens Learn at the same CD, track and time.
2. **Difficulty**: the library ranked by rating (easiest first, label filter), "Rate my library"
   with its progress, and when known words last synced.
3. **Pre-study**: pick a disc or track, preview, create the deck.
4. **Setup**: Jiten key and Test, the Anki settings (moved from the Player toolbar's Anki button),
   and Dictionaries & mining (moved from Maintenance → Tools & catalogs). The old spots link here.

The phone keeps its Learning chip in its own Player for now; a phone 📖 tab is later.

### Settings (`data/jiten.json`, new module `audio/jiten.py`)
API key, pre-study deck name, thresholds. The key field shows only the last 4 characters once saved.
Test calls `/api/api-key/info`. The UI goes in the same place as the Anki panel / Dictionaries &
mining settings. Requests send `X-Api-Key`.

### Ratings
- **Parse once, refresh cheaply.** Each transcript is parsed with `/api/reader/parse` (batches of
  ~100 lines) and the per-line word keys are cached in the database, keyed by the transcript file's
  path + modified time + Jiten's parser version (`/api/reader/version`). Refreshing known states
  later uses `/api/reader/lookup-vocabulary` with word IDs only, so transcripts aren't re-sent.
- **Per track**: word coverage (counting repeats), line comprehension, unique unknown words,
  unknown common words, label. **Per disc**: the same, summed over the disc's story tracks
  (format copies and no-SE mixes count once, as in listening history).
- **When it runs**: a background job, with a progress line and backoff on 429. Started by a
  "Rate my library" button, after a transcription finishes, and once a day on start-up to refresh
  known states.
- **Phone**: ratings ride along in the existing `/mobile/index` sync; the phone never calls Jiten.

### Pre-study decks
From the CD view's track header ("Pre-study…") or a track row: the app picks words from the cached
parse, chooses a line for each, shows the preview, then builds each card with the app's card
builder and adds it with `allowDuplicate: false`. Already-in-Anki words (any Lapis note with the
same Expression) are skipped before any media is uploaded. The result toast says how many cards were
made and lists the skipped words.

## Left to the builder

Table and column names, the exact settings-screen placement, how the daily refresh is scheduled,
the dialog's styling, how `build_pick` takes Jiten's headword, and the tests.

## Build order

0. Nav reorder, Collection rename, blank 🎤 Voice and Diary tabs, the 📖 Learning section with
   Learning mode moved into it and Setup gathering the Anki and dictionary settings.
1. Jiten settings + key + Test (in Learning → Setup).
2. Rating job, cache and PC badges (library cards, CD view track rows, sort and filter).
3. Pre-study dialog and deck building.
4. Phone badges via `/mobile/index`.
5. "Send my Anki words to Jiten".
