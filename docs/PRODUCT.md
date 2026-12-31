# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Collectors of otome, situation and BL drama CDs and other Japanese voice works, intended for public release (today used by its author). They run it on their own PC and manage a personal library, often alongside forum communities where they archive and share releases.

## Product Purpose
Otome CD Collection is a self-hosted database that runs locally in the browser and stores everything on the user's PC. It covers four jobs:
- **Catalogue and ownership:** import releases from online repositories, then track owned status, formats, ratings and notes.
- **Archiving and posting:** scan folders of rips, tag and convert audio, prepare forum posts and zips, upload to file hosts.
- **Japanese learning:** transcription, translation, Anki mining and Jiten difficulty ratings (the Learning tab).
- **Shopping and wishlist:** price watching, secondhand and tokuten tracking.

Success is a complete, accurate personal library that never loses the user's own data.

## Positioning
A local, private, source-aware catalogue built around drama-CD collecting workflows: it matches releases across rukoji, TEAM Entertainment, otomex, REJET, HIBIKI and DLsite Girls / がるまに, and connects collecting to archiving and language study in one tool.

## Operating Context
- Runs on Windows as a desktop app, or via `tools\run.bat` (Python 3.10+) served at 127.0.0.1 in the browser; updates use the desktop updater or `tools\update.bat` from the public GitHub repository.
- An Android "Lite" companion app (`src\mobile\`) with its own web UI syncs with the PC app and can mine to AnkiDroid.
- Content is Japanese-heavy: titles in kanji, romaji and English, voice-actor pen names, catalogue numbers, covers.
- Library data lives under `data\` (database, covers, transcripts, JSONS, LOGS, settings) and is never touched by updates.

## Capabilities and Constraints
- Imports are previewed first; each release is New, In library or Updates available. Importing never overwrites owned, formats, rating or notes.
- Scanning folders only reads files; it never imports or changes them.
- Existing Anki notes are never modified.
- Terminology: CD, series, release, owned, tokuten, wishlist, source.
- Undecided: public distribution, licensing and onboarding for non-technical users.

## Product Principles
- The user's library and files are theirs: local-first, non-destructive, preview before change.
- Show where each fact came from (source, match status, differences).
- One tool across collecting, archiving, learning and shopping, without separate apps.
- Japanese text and names are first-class content.

## Evidence on Hand
README.md documents features and update flow. No testimonials, user numbers or public pricing exist and none should be invented.
