# Otome CD Collection — Mobile Lite (Android) design

Status: draft for approval, 2026-11-05. Marked **[my call]** = proposed by Claude, not yet confirmed by the owner.

## Intent

A phone companion to the desktop app. At home it is a touch-friendly front end to your
PC library; away from home it still lets you shop, search for series, and add CDs and
notes, and everything you did away syncs to the PC when you're back on the same Wi-Fi.
It is the **lite** version and is built first; a "full" mobile version may follow later
(not defined yet).

Why: on a phone you mostly look things up, shop, and listen. Folder management, bulk
work and transcription belong at the desk.

## Goals

- Android app, works on ordinary phones and foldables (Oppo Find N-class: cover screen
  2616×1140, inner screen 2248×2480).
- At home (same Wi-Fi as the PC): library browsing and search, CD view with quick edits
  (owned, rating, notes, formats), add from a link, Wishlist / Shopping / Second-hand,
  Player streaming from the PC with read-along transcripts.
- Away (any internet connection, PC not needed): Shopping list, Wishlist, price checks,
  Second-hand search, **Search for a series** and adding CDs to the library, adding notes,
  adding by DLsite RJ/BJ code.
- Sync back to the PC when home again, with the PC as the master copy.

## Non-goals (lite)

- Transcription / Whisper, translation, summaries, vocab mining.
- Scan folder, Main Collection, duplicate scans, archive unpacking, format conversion,
  ZIP export, bulk metadata search, tokuten, Maintenance.
- Searching the local catalogs away from home (otomex, REJET, otome18x, HIBIKIFORUM,
  My Import, pokedora). Anything that needs scraped or saved data stays PC-only.
- The full library away from home. Away, the phone only holds a small index for
  "already in library" checks plus your pending additions.
- iPhone (Android only for now).

## Anti-goals

- Two copies of the site readers drifting apart. Site readers live once, in Python.
- Making the user set up a VPN / Tailscale to use the app.
- Losing price history or edits during sync.

## Approaches considered

1. Installable web app over Tailscale — least new work, but every user needs Tailscale,
   and a PC that's on for anything live. Rejected: setup burden.
2. Android app with an offline copy, PC does all the fetching — no live shopping away.
   Rejected: shopping away was a requirement.
3. Phone does its own fetching:
   - **A. Embed the existing Python readers in the app (Chaquopy).** **Chosen** — one
     set of readers, a fix on the PC fixes the phone. Cost: bigger app (~30–50 MB),
     Android only.
   - B. Rewrite readers in JavaScript. Rejected: 7 import sources + 11 stores maintained twice.

## Layout and look (decided)

- Adapts by **screen width**, not by device:
  - Under ~600 dp **[my call on the exact number]**: single column, bottom menu bar,
    tapping a CD opens it full-screen with a back arrow.
  - 600 dp and wider (unfolded, tablets): side rail on the left, two panes
    (cover grid + open CD; shopping list + price history).
  - Folding/unfolding keeps your place: an open CD stays open across the switch **[my call]**.
  - Hinge-aware layout (Viewport Segments) is a later extra **[my call]**.
- Menu: four tabs — Library, Shop, Add, Player **[my call on the set]**, in the
  **jelly glass** style (translucent, slanted highlight; selected tab fills rose→lilac).
  Dark mode gets a deeper plum tint behind the glass **[my call]**.
- Everything else stays flat and plain, in the desktop app's rose palette
  (`static/app.css` tokens). Owned / Wishlist / Play buttons and status pills are plain.
- Reference mockup: the folded/unfolded clickable mockup shown in the brainstorming session.

## How it is built

### App shape [my call]

- Android app (Kotlin shell) hosting the UI in a **WebView**, so the UI is HTML/CSS/JS
  like `static/`. Reason: same skills and styling as the desktop app; Compose would mean
  a second UI toolkit.
- **Chaquopy** embeds Python 3 plus `requests`, `beautifulsoup4` (and `Pillow` only if needed).
  The app ships a copy of the project's `importers/`, `core/pricewatch.py`,
  `core/shopping.py`, `core/secondhand.py`, `core/genre_tags.py`, `core/store_ids.py`,
  `core/db.py` (plus whatever small helpers they import), packaged at build time from
  this repo so there is one source.
- A JS↔Python bridge in the WebView exposes the same calls the desktop front end makes
  to `app.py`'s API, so phone screens call one interface whether they're answered by the
  PC (home) or by on-phone Python (away).
- Mercari: read through a hidden WebView on the phone instead of Playwright **[my call]**.

### Phone-side data

- A phone-local SQLite using `core/db.py`'s schema, holding:
  - **Library index**: title, series, catalogue no., store codes (RJ/BJ etc.), owned —
    no covers, files or tracklists. Refreshed on each home sync. Used for "already in
    library" statuses away.
  - Wishlist, Shopping list and their price history.
  - **Outbox**: CDs added, notes and quick edits made away, waiting to sync.
  - Built in M2 as `mobile/android/app/src/main/python/phone/store.py`: index copies live in
    the ordinary `cds` table (so `db.find_existing` and the Wishlist work unchanged), mapped
    to PC ids in `pc_ids`; `pending()` / `ack()` / `load_index()` are the sync data side.
- Which sources are offered away is decided in one place: the phone's own
  `importers/__init__.py` (`mobile/android/app/src/stub/`) registers the "live online, needs
  no scraped data" sources (rukoji, TEAM, DLsite Girls/がるまに, STELLA PLAYER, SKiT Dolce,
  shop readers) and names the rest in `PC_ONLY`. `tests/test_mobile.py` fails if a PC source
  is in neither. (Built in M1 instead of a per-class flag, so no PC source file changes.)
- The phone points the shared code at its own storage with `OTOME_DATA_DIR` /
  `OTOME_JSON_DIR` (read by `core/db.py`; unset on the PC). Files the phone ships are
  listed in `mobile/shared_python.txt` and copied by `mobile/build_shared_python.py`.

### Connecting to the PC at home [my call]

- `python app.py --mobile` listens on the LAN (a normal start still binds `127.0.0.1`
  only). Requests from other devices can reach only `/mobile/...`; everything else is 403.
- Pairing (changed in M5 from a QR code, which would have needed a camera permission and a
  barcode library on the phone **[my call]**): the PC's Phone page (`/mobile`, this PC only)
  and console show a 6-digit code, good for 15 minutes, one phone, 5 wrong tries. The phone
  sends it once and gets its own long-lived key (`X-Otome-Token`); the PC keeps only a hash
  (`data/mobile.json`). The page also lists paired phones (unpair) and CDs waiting for review.
- The phone finds the PC by a UDP broadcast (`OTOME-LITE?` on port 8766, answered with the
  PC's name and port), or by the address the Phone page shows.
- The phone checks for the PC whenever it's on Wi-Fi; a status icon in the top bar shows
  connected / away.
- Android 17 (the app targets SDK 37) blocks apps from the home network unless the user
  allows "Nearby devices" (`ACCESS_LOCAL_NETWORK`). The app asks the first time you tap
  Connect or Find my PC, never on its own at start-up.
- Covers and audio load in the phone's `<img>`/`<audio>`, which can't send the pairing key,
  so the PC hands out a media key (12 h, in memory) that opens only covers and playable audio:
  `/mobile/m/<key>/cover/<id>` and `/mobile/m/<key>/audio/<id>?path=…` (M6).
- Built in M5 as `core/mobile_sync.py` and `app.py`'s `mobile()` handler; the review list
  lives on the Phone page because `static/` stays untouched on this branch. Putting it in
  the desktop app itself is a desktop change for when the branch is merged.

### Sync rules [my call]

- The PC is the master. When home, the phone sends its outbox; the PC runs its normal
  preview logic (New / In library / Updates available) on CDs added away. **Nothing goes
  into the library until reviewed** (decided). The review opens on the phone when it
  connects, and the same pending list waits on the PC until handled from either side
  **[my call on where]**. Notes, quick edits and wishlist/shopping changes apply without
  review **[my call]**.
- Price history from both sides is merged (append, de-duplicate by store + timestamp).
- Wishlist / Shopping items added on either side appear on both.
- Same field edited on both sides: most recent edit wins.
- "Bought it" away is queued and marks the CD owned on sync.
- Then the phone refreshes its library index from the PC.

### Player

- Home only: streams tracks and transcripts from the PC (`audio/player.py` endpoints).
  Away, the Player tab says it needs home Wi-Fi.

## Desktop stays unchanged (decided)

- All mobile work lives on the `mobile-build` branch; `main` (and so `update.py` users)
  sees nothing until it is merged on purpose.
- Phone UI lives in `mobile/web/`, the Android project in `mobile/android/`. `static/`
  is never edited for mobile.
- PC-side additions (LAN listening, pairing QR, sync endpoints) only switch on with an
  explicit option (`python app.py --mobile` or a setting). A normal start binds
  `127.0.0.1` and looks and behaves exactly as before.
- Shared Python (`importers/`, `core/`) may only change in ways that leave desktop
  behaviour identical; `tests/` must pass before every commit that touches them.
- A test fails if a commit on `mobile-build` changes anything under `static/`.

## Known risks

- Some Japanese stores may refuse non-Japanese IPs on mobile data abroad (as pokedora
  did); show a clear "store refused" message rather than failing silently.
- Readers that import PC-only modules: e.g. `importers/dlsite.py` uses `core/db.py`
  (`db.norm`) and `genre_tags.learn` (writes to the DB). The phone has its own DB so this
  should work, but each reader must be checked so none pulls in scanning, audio or
  catalog modules.
- WebView + Chaquopy app size and first-launch Python start-up time.

## Distribution [my call]

- APK attached to a GitHub release of this (private) repo; installed by sideloading.
  The app checks for a newer release, like `update.py` does on the PC.

## Left to the builder

- Exact API shape of the bridge, sync payload format, outbox schema.
- Packaging script that copies the Python modules into the Android project.
- Icon, splash, empty states, error copy.
