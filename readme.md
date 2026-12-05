# ams4-to-html

Rebuild CD-ROM menus made with **Indigo Rose AutoPlay Media Studio 4.0** (2002–2003, used on many 2003–2008 Enhanced CDs and press kits) as self-contained offline HTML. Double-click `index.html`; no server, no Windows, no plug-ins.

**What it reads:** the editable project (`.am4`, ANSI XML), plus the files the CD carried: images, MP3/WAV, MPG/AVI video, Word documents, folders of photos and Flash.

**What it reproduces:**
- pages and page backgrounds;
- text with normal, hover and pressed colours, and the project's fonts;
- hotspots with hover and press panes, plus hover and click sounds;
- scrolling text boxes, Windows Media Player objects and Flash (through Ruffle);
- actions: Jump, Open (documents, pictures, video, whole folders), Load, Play, Pause, Stop and Set Repeat for background MP3 and players, Set Full Screen, Get Property, Message Box with IF / ELSE / END IF, Minimize, Exit;
- hotkeys, tooltips, and the splash and credits screens.

**What it converts:**
- MPG/AVI/WMV to H.264 MP4 (ffmpeg);
- BMP to PNG;
- DOC/RTF to HTML (macOS `textutil`), keeping the original for download.

**What it reports:** every reference is resolved case-insensitively, including old absolute paths and sibling extensions (an archived `.webp` for a `.bmp`), and the result goes into `build-report.md`.

## Use

```sh
python3 -m autoplay_to_html build my-cd.json          # see build.py for the config keys
python3 -m autoplay_to_html dump project.am4          # the parsed project as JSON
python3 -m unittest discover -s tests
node tests/e2e.mjs <built-folder> <screenshot-folder> # headless-Chromium click-through
```

Needs Python 3.10+, Pillow (BMP only), ffmpeg (video only), and macOS `textutil` (Word only). The runtime has no dependencies; Flash needs a Ruffle build (`flash_runtime`).

The browser test needs Node 18+ and Playwright's bare headless Chromium: `npx playwright install chromium-headless-shell` (or pass a `chrome-headless-shell` path as the third argument).

## Format notes

- `.am4` has no XML declaration and uses the Windows ANSI code page of the authoring PC (cp1250 for Central European; set `encoding`).
- **Colours** are `COLORREF` (`0x00BBGGRR`). **Font heights** are `LOGFONT` `lfHeight`: negative means the em size in pixels.
- **Object types:** 1 Text, 2 Hotspot, 4 TextBox, 5 Flash, 7 MediaPlayer.
- **Built CD:** `Data/MenuN.bah` is a PNG of the Nth distinct page background; `MenuN.bal` is the same at 256 colours. `<exe>.apm` is a password-protected zip holding `ams_xml_temp.xml` (the project) and `ams_xml_pl.xml`.

Status: working draft. Tested on six real 2005–2007 projects.

## Licence

Public domain (The Unlicense). See `license`.
