# Otome Lite for iPhone: the web version (design)

Status: built 2026-11-25. Builds on `docs/specs/2026-11-05-mobile-lite-design.md` and
`docs/specs/2026-11-06-mobile-offline-albums-design.md`. **[my call]** marks what Claude decided.

## Intent

Friends with iPhones use Otome Lite with their own library on their own PC, and listen to their
own audio offline. No App Store: the owner can't pay Apple's $99 a year or build on a Mac. So the
iPhone version is the Android app's own screens (`mobile/web/`), run in Safari from the PC and added
to the Home Screen.

## Goals

- Pair with the PC's 6-digit code; the library comes from the PC and stays on the iPhone.
- Player: stream at home; save chosen CDs (Phone copy or Original) with read-along lines and play
  them with no PC and no internet.
- Listening progress (and Continue listening removals, quick edits, Wishlist adds) are kept on the
  iPhone and sync back to the PC at home, by themselves when the app opens, or with **Resync**.
- **Resync** (Connect screen) sends everything, brings the library and lists back, re-copies saved
  tracks that went missing, and updates read-along lines changed on the PC.
- Purchase search at home: the second-hand search, the Wishlist and Shopping list with price
  checks, all done by the PC (Safari won't let a page read shop sites).

## Non-goals (for now)

- The Add tab (live source search), the Diary, Anki mining, price alerts, Mercari.
- Saved CDs in the Files app: they live inside the app (IndexedDB).
- Shopping while away from home (would need Tailscale or similar).

## The constraint that shaped it

A home-screen web app only opens offline through a service worker, and Safari only allows one on
https. Phones reach the PC over plain http on home Wi-Fi. Chosen: the PC makes its own certificate
authority and an https listener; each iPhone installs the authority once (free, about two minutes).
The alternative, at-home only, missed the point of offline listening.

## How it's built

- Nobody types pip: when Pair mobile turns on without the `cryptography` package, the app installs it
  in the background with its own Python (`--user` if the main folder isn't writable), then opens the
  https address; the Phone page shows progress or the pip error **[my call]**.
- `core/mobile_tls.py`: a local authority (10 years) and a server certificate (397 days, Apple's
  limit) for the PC's addresses and its `<hostname>.local` name; made again from the same authority
  when an address changes (checked every 10 minutes) or it nears its end. Kept in `data/mobile_tls/`.
- `app.py`: with Pair mobile on, an https twin of the phone listener on port 8780 **[my call: a fixed
  port, because a web app's saved data belongs to the exact address it came from]**. New routes:
  `/mobile/web/*` (the screens), `/mobile/iphone` (set-up steps), `/mobile/ca.crt`, `/mobile/where`,
  and `/mobile/shop/*` (paired only) for the shopping calls.
- The app is opened at `https://<hostname>.local:8780/mobile/web/` **[my call]**, not an IP address,
  so a router handing the PC a new address doesn't strand the saved CDs.
- `mobile/web/web.js` stands in for the Android bridge (`window.Py`): the same calls as
  `phone/api.py`, answered from IndexedDB and, at home, the PC. It does nothing inside the Android
  app. `app.js` hides what iPhones don't have (`WEB`).
- `mobile/web/sw.js` keeps the app's own files (network first at home, so updates arrive by
  themselves; the copy when away).
- Ogg/Opus plays on iOS 18.4+; older iPhones get AAC `.m4a` phone copies (`?as=aac`, made by FFmpeg
  on the PC) **[my call]**. Originals Safari can't play come as phone copies.

## Checked

Tests in `tests/test_mobile_web.py` (certificate, https round trip with a trusting client, set-up
page, shopping calls). In the desktop browser at phone size: pairing, Resync, saving a track, then
with the PC app stopped the app still opened, played the saved track with read-along, recorded
the listen, and on reconnecting the listen reached the PC. **Not yet checked on a real iPhone.**
