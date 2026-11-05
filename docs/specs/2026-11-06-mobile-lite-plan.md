# Mobile Lite — build plan

Builds `docs/specs/2026-11-05-mobile-lite-design.md` (approved 2026-11-06) on the
`mobile-build` branch. Each milestone ends with something testable; the first is a
throwaway-sized proof before anything else is built on it.

## M0 — Proof APK (go / no-go)

- New Android project in `mobile/android/` (Kotlin, one WebView screen) with Chaquopy.
- Bundle Python + `requests` + `beautifulsoup4` and a copy of `importers/rukoji.py`
  and what it imports.
- One button: search rukoji for a series and show the results in the WebView.
- Check on the emulator (with a foldable profile) and on a real phone: it works,
  APK size, cold-start time.
- **Gate:** if Chaquopy can't run the readers acceptably, stop and revisit the design.

## M1 — Shared-code packaging and guards

- Script that copies the needed Python modules from the repo into the Android project
  at build time (never edited there by hand).
- Audit every reader that runs away (rukoji, TEAM, DLsite ×2, STELLA PLAYER, SKiT Dolce,
  shop readers) and `core/pricewatch.py`, `core/shopping.py`, `core/secondhand.py` for
  imports of PC-only modules; fix behaviour-neutrally (e.g. `importers/dlsite.py` → `core/db.py`).
- Per-source "works away" flag.
- Guard test: fail if `static/` differs from `main`. Full `tests/` run.

## M2 — Phone data layer

- Phone-local SQLite on `core/db.py`'s schema.
- Library index table, outbox table, wishlist/shopping + price history.

## M3 — Mobile UI shell

- `mobile/web/`: fold-adaptive layout (bottom bar < 600 dp, rail + two panes ≥ 600 dp,
  place kept across fold changes), jelly-glass menu, plain everything else, dark mode.
- JS ↔ Python bridge with one call interface for "answered by phone" and "answered by PC".

## M4 — Away features

- Search for a series (live sources only) → preview with "already in library" from the
  index → add to outbox.
- Add by link / DLsite RJ/BJ code; notes and quick edits → outbox.
- Shopping list, Wishlist, price checks, Second-hand search (Mercari via hidden WebView).

## M5 — PC side (`--mobile` only)

- `app.py --mobile`: listen on the LAN, pairing page with QR code + token, token check
  on every phone request. Normal start unchanged.
- Sync endpoints: receive outbox, merge price history, send library index.
- Pending-review queue on the PC.

## M6 — Home features

- Library browsing, CD view and quick edits served by the PC.
- Player streaming tracks + transcripts from the PC.

## M7 — Sync and review

- Auto-detect the PC on Wi-Fi; status icon.
- Review screen for CDs added away (New / In library / Updates); same queue on the PC.
- Conflict rule: latest edit wins; "Bought it" applied on sync.

## M8 — Release

- Signing key created and backed up outside the repo.
- Build script producing a signed APK; GitHub release; in-app update check.
