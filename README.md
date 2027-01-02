# Otome CD Collection

> **Which version do you want?**
>
> - **[きくLog (KikuLog)](https://github.com/meenanox/Otome-CD-Database-Kiwi/tree/Gen-Kiku-Branch)** —
>   general audience + otome: audio dramas and voice works for every audience (otome, BL,
>   male-targeted and general).
> - **Otome CD Collection (this `main` branch)** — otome only: the original app, documented below.

A local, private catalogue for otome, situation and BL drama CDs. Everything is stored on your
own PC in a folder you choose. It covers collecting, archiving and listening, Japanese
transcripts and study, shopping, and the Android companion app.

## Choose how to install

Both versions run the same app and use the same `data\` library folder. You can switch between
them later. Pick the one you want from the [latest release](https://github.com/meenanox/Otome-CD-Database-Kiwi/releases/latest):

| | **Zip install** (Python + browser) | **.exe install** (Windows desktop app) |
| --- | --- | --- |
| Download | [Otome-CD-Collection-2026.12.31.zip](https://github.com/meenanox/Otome-CD-Database-Kiwi/releases/download/v2026.12.31/Otome-CD-Collection-2026.12.31.zip) | [Otome-CD-Collection-Setup-0.1.1.exe](https://github.com/meenanox/Otome-CD-Database-Kiwi/releases/download/v2026.12.31/Otome-CD-Collection-Setup-0.1.1.exe) |
| You need | Python 3.10 or newer, and a browser | Windows 10 or 11, 64-bit. No Python needed. |
| How it opens | You run `tools\run.bat`; the app opens in your browser | You run the installer, then launch it from the Start Menu or Desktop |
| Start it | Unzip, then double-click `tools\run.bat` | Double-click the downloaded `.exe` |
| Best if | You want the original Python version and full control of its files | You want a one-click desktop app |

The `.exe` is currently unsigned, so Windows may show an unknown-publisher or SmartScreen
warning. Choose **More info → Run anyway**. It installs for the current Windows user and does
not need administrator rights.

### Option 1 — Zip install (Python + browser)

1. Download **Otome-CD-Collection-2026.12.31.zip** and unzip it somewhere you can write. It
   unpacks into a folder called **`Otome CD Collection`**.
2. Install [Python 3.10 or newer](https://www.python.org/downloads/) and tick **Add python.exe to
   PATH** during setup.
3. Open the unzipped folder and double-click **`tools\run.bat`**. On the first run it installs its
   Python requirements. Your browser then opens the app at `http://127.0.0.1:8779/`.
4. Your library lives in the **`data\`** folder inside that folder. `tools\update.bat` updates the
   app and keeps it.

Manual start, if you prefer:

```text
pip install -r src\requirements.txt
python app.py
```

### Option 2 — Windows .exe install

1. Download **Otome-CD-Collection-Setup-0.1.1.exe** and run it. It installs the program under
   `%LOCALAPPDATA%\Programs\otome-cd-collection` and creates Start Menu and Desktop shortcuts.
2. On the first launch, choose **Start a new library** or **Use an existing folder…**.
   A new library defaults to `Documents\Otome CD Collection`. An existing library can be the
   folder of a checkout or a previous Zip install. If you start a new library, its welcome tour
   offers to import your collection from the original Python app or Otome CD Shelf (the HTML app),
   with the export steps, or to begin blank.
3. A new library created here automatically receives the installer's bundled catalogue seed
   (REJET and StellaPlayer in this release). Nothing is copied over an existing library; the
   Catalogs zip below adds the full public set.
4. The app checks GitHub Releases for updates. Installing an update replaces program files only;
   it does not touch your library.

The `.exe` carries its own Python, so the Whisper, FFmpeg and other optional tools are installed
on request from inside the app.

## Offline catalogues

The offline catalogues are a search database for releases: they let the app find and import CDs
without going to each site, and let **Scan folder** match your files. They are not your library;
your collection is still in `data\collection.db`.

Download the optional **Otome-CD-Catalogs-2026.12.31.zip** from the same release:
[Otome-CD-Catalogs-2026.12.31.zip](https://github.com/meenanox/Otome-CD-Database-Kiwi/releases/download/v2026.12.31/Otome-CD-Catalogs-2026.12.31.zip).
It contains the public offline catalogues, their covers, the voice-actor name directory and the
REJET lists. It never contains your library, wishlist or other personal data.

- **Zip install:** the app zip does not include prebuilt catalogues. Download the Catalogs zip if
  you want offline search.
- **.exe install:** a new library gets the installer's catalogue seed, which can be a subset of
  the full set. If you chose **Use an existing folder…**, nothing is seeded into it. Install the
  Catalogs zip to get the full public set in either case.

### Where to put the catalogues

Close the app before extracting.

1. Find your **library folder**:
   - **Zip install:** the folder that contains `app.py` and `data\` (the unzipped
     `Otome CD Collection` folder).
   - **.exe install:** the folder you chose as the library. If you accepted the default, it is
     `C:\Users\<you>\Documents\Otome CD Collection`. The title-bar **Library folder…** menu
     shows the current one.
2. Open the Catalogs zip. Inside it is `Otome CD Collection\data\...`.
3. Copy that **`data`** folder over the `data` folder in your **library folder**, merging folders
   and saying Yes to replacing files. The important result is
   `<your library>\data\catalogs\catalogs.db`, with the covers under
   `<your library>\data\scrape_covers\`.

Do **not** extract the Catalogues zip into the program folder
`%LOCALAPPDATA%\Programs\otome-cd-collection`: that folder belongs to the .exe installer and is
replaced on updates and uninstall. Your library folder is the one that contains `data\`.

Restart the app and open **Maintenance → Tools & catalogs** to see the catalogue counts.

## More

- [Full guide](docs/README.md) — every tab, source, setting and maintenance tool.
- [Desktop app notes](https://github.com/meenanox/Otome-CD-Database-Kiwi/blob/main/desktop/README.md) —
  library locations, building and releasing the .exe.
- [All releases](https://github.com/meenanox/Otome-CD-Database-Kiwi/releases) — Zip installs,
  Catalogs zips, the Windows installer and release notes.
- [Report an issue](https://github.com/meenanox/Otome-CD-Database-Kiwi/issues).
