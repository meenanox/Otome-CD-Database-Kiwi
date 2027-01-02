# New-user import setup in the tutorial

Date: 2027-01-02. Status: implemented.

## Why

A new user reaches the first-run tour before they know where the backup tools live. They may already
have a collection in the original **Python Otome-CD app** (the Python + browser version of this
app) or in **Otome CD Shelf** (the single-file HTML app). The tour should let them choose how to
start, explain how to get the file from the other app, and import it there and then — or begin
blank.

## Approaches considered

1. **A setup step at the start of the first-run tour, reusing Maintenance's importer** (chosen).
   The choice, instructions and file picker stay in one place, no new transfer format is needed,
   and both existing backup types keep their current parsing, matching and cover rules.
2. **A separate full-screen wizard before the app or tour.** More prominent, but duplicates the
   tour's modal layer and makes "begin blank" a blocking step for everyone.
3. **A link to Maintenance → Backup.** The least UI, but it leaves users to work out the other
   app's export steps and is not a guided start.

## What happens

The first-run main tour opens with **"Welcome! Bring your CDs with you"** and three choices:

- **Import from Python Otome-CD app** — explains the export path: **Maintenance → Backup → Move
  the library (JSON) → Export JSON**, then choose the `otome-cd-backup-….json` file here.
- **Import from HTML app** — explains the Shelf path: **⚙ → Backup**, then choose the downloaded
  `.json` file here.
- **Begin blank** — skips the setup and continues straight into the normal tour.

Choosing either import shows its instructions, a **Choose backup file…** button and a Back button.
The chosen file uses the existing `/api/maintenance/import` endpoint with `replace: false`; existing
CDs are kept and matches are skipped. A successful import refreshes the library, confirms the count
and offers **Continue the tour**. A bad file or rejected import leaves the setup open with the error
inline. The Python export does not carry covers or audio files; the HTML backup's embedded covers do
come along. Audio is never copied or changed by either import.

The setup appears only when the main tour has not been completed or replayed before. Its choice is
remembered separately (`otome.setupDone`), so choosing blank or finishing an import and closing the
app does not ask the setup question again; the normal tour can still start on the next launch until
the tour itself is completed (`otome.tourDone`). Replaying the tour from the menu does not re-run
setup.

## Files

- `src/static/tour.js` — first-run setup step, instructions, file handling and success/error states.
- `src/static/app.css` — wide setup card, choice cards and instruction panel.
- Browser checks in the tutorial: both import paths, blank, Back, keyboard arrows, invalid JSON and
  continuing to the next tour step.
