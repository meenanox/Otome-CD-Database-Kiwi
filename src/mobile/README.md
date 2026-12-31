# Otome Lite (Android)

The phone companion to the Otome CD Collection. Away from home it searches the live sources,
adds CDs, keeps your Wishlist and Shopping list with prices, and finds second-hand copies. At
home it syncs with the PC, shows your library and plays your audio with read-along transcripts.
Design: `docs/specs/2026-11-05-mobile-lite-design.md`.

## On the PC

In the app, open **Maintenance** and press **📱 Pair mobile**. That switches the phone's calls on
and opens the **Phone page** (`http://127.0.0.1:8779/mobile`, this PC only) with the pairing code,
paired phones and CDs added on a phone that wait for review. It stays on at later starts until
**Turn off phone access** on the Phone page. (`python app.py --mobile` still turns it on at start.)

Other devices on your network can then reach only the phone's calls; everything else stays on
this PC. Windows may ask whether Python may use the network: allow **private networks** only.

## Install on a phone

1. Copy `dist/mobile/OtomeLite-<version>.apk` to the phone (or let it update from the PC, below)
   and open it. Android asks once to allow installs from that app (Files, Chrome...).
2. Open Otome Lite, tap **Connect** (top right), then **Find my PC**, or type the address the
   Phone page shows. Type the 6-digit code. Android asks to allow **Nearby devices**: that is
   what lets the app reach your PC on Wi-Fi.
3. The pill turns green (**Home**) and the library arrives. From then on it syncs by itself.

## iPhone and iPad (no App Store)

iPhones run the same screens in Safari, served by the PC (`mobile/web/web.js` stands in for the
Android app's Python). With Pair mobile on, open `http://<PC address>:8779/mobile/iphone` in Safari
on the iPhone (the Phone page shows the address) and follow the steps: install this PC's certificate
once, open the app, add it to the Home Screen, connect with the code. Saved CDs then play with no PC
and no internet; listening syncs back at home, or with **Resync** on the Connect screen. The PC needs
the `cryptography` Python package for this; the app installs it by itself the first time Pair mobile
is on (the Phone page shows if that failed, and why). No Add tab, Diary or Anki mining on iPhone.
Design: `docs/specs/2026-11-25-iphone-web-version-design.md`.

## PC commands (Transcribe / Translate)

At home (the pill says **Home**) with the PC on, the **PC** tab starts jobs on the PC. The phone is
only the remote: the jobs keep running if you close the app or leave the Wi-Fi.

- **Transcribe a CD…** fills in the Japanese subtitles of tracks that have none, with the PC's
  saved Whisper settings.
- **Translate a CD…** fills in the English subtitles, transcribing any missing Japanese first and
  mining the CD's glossary / voice notes on the way. It uses the engine and model of the **last
  translation you ran on the PC**, so translate something on the PC once after updating.
- Both are also on a CD's page in the phone Library (**Transcribe on PC** / **Translate on PC**).
- They only fill what is missing; use the PC for a redo. Running and recent jobs show on the PC
  tab, with **Stop** for a live job and nothing running while the PC is off.
Design: `docs/specs/2026-12-28-mobile-pc-command-design.md`.

## Anki mining (AnkiDroid)

In the Player, **hold a subtitle line**: it opens as words. Tap one (hold another to join it), then
**⛏ Mine**. The PC splits the line and looks the word up with its own dictionaries and Anki settings
(Maintenance › Tools & catalogs › Dictionaries & mining, and the Player's Anki panel there: deck,
Lapis fields, padding). It cuts the clip and hands the finished card to the phone, which adds it to
**AnkiDroid** through AnkiDroid's own API. Cards are tagged `OtomeAudioApp` instead of `OtomeAudioWeb`. The first mine asks
to let Otome Lite add cards to AnkiDroid. AnkiDroid needs the same note type (Lapis): sync it with
your Anki once. Away from home a held line is **saved for home** and waits on the Player tab.

## Build a release

```
python mobile/build_release.py
```

Bump `mobile/version.txt` first: phones only offer an update to a higher version. The APK and
`latest.json` land in `dist/mobile/`. A paired phone sees **Update to …** on its Connect screen
while Pair mobile is on; it downloads in the phone's browser and installs over the old
version, keeping the library and lists.

`--publish` also attaches the APK to a GitHub release (needs the `gh` CLI, signed in).

**The signing key** is in `%USERPROFILE%\.otome-lite\` (`otome-lite-release.jks` plus
`keystore.properties` with its password), never in the repo. Back that folder up somewhere safe:
an update only installs over the app when it's signed with the same key. If the key is lost,
phones have to uninstall and reinstall, losing anything not yet synced.

## Develop

- Debug build: `cd mobile/android` then `gradlew assembleDebug` (Android Studio's Java:
  `C:\Program Files\Android\Android Studio\jbr`). Debug and release builds are signed with
  different keys, so switching between them on one phone needs an uninstall.
- Try the phone without your real library: `python mobile/dev/demo_pc.py` runs the PC side on a
  throwaway demo library (`.claude/launch.json`: `otome-mobile-demo`). An emulator reaches it at
  `10.0.2.2:8773`.
- The Python the phone runs is the repo's own, listed in `mobile/shared_python.txt` and copied
  in at build time. Phone-only Python is in `mobile/android/app/src/main/python/phone/`, the
  screens in `mobile/web/`. `tests/test_mobile*.py` cover both sides.
- Logs: `adb logcat -s OtomeLite python.stderr` shows each call the screens make and any errors.
