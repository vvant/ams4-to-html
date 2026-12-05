"""Parse AutoPlay Media Studio 4.x project files (.am4) into a plain dict.

An .am4 is ANSI-encoded XML (the code page of the Windows machine that saved it)
with no XML declaration. Layout, as found in real 2003-2008 projects:

    <AutoPlayMediaStudioDocument>
      <AMS40Version/> <ProjectInfo> <BuildSettings>
      <Page>  Name, WindowTitle, Background, Event*, Object*
        <Object> Type, Name, Visible*, ToolTip, Cursor, Coordinates, Hotkey, Event*,
                 then one type-specific block (Text, FLASH, MEDIA_PLAYER, Box...)

Object types seen: 1 Text, 2 Hotspot, 4 TextBox, 5 Flash, 7 MediaPlayer.
Anything else is kept with its raw properties so the runtime can show a placeholder.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

OBJECT_TYPES = {
    "1": "text",
    "2": "hotspot",
    "3": "image",
    "4": "textbox",
    "5": "flash",
    "6": "video",
    "7": "media",
    "8": "web",
}

# Action parameters that name a file the runtime must load or open.
FILE_PARAMS = {"MP3File", "Document", "FileName", "MovieFile", "Filename", "AltImage"}

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _text(el, path, default=""):
    v = el.findtext(path) if el is not None else None
    return v if v is not None else default


def _int(el, path, default=0):
    try:
        return int(_text(el, path, str(default)).strip() or default)
    except ValueError:
        return default


def signed32(v: int) -> int:
    return v - (1 << 32) if v >= (1 << 31) else v


def colorref(v) -> str:
    """Windows COLORREF (0x00BBGGRR) -> CSS #rrggbb."""
    v = int(v) & 0xFFFFFF
    return "#%02x%02x%02x" % (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)


def font_px(height_raw) -> float:
    """LOGFONT lfHeight -> CSS px. Negative = character (em) height; positive = cell height."""
    h = signed32(int(height_raw or 0))
    if h < 0:
        return float(-h)
    if h > 0:
        return round(h / 1.15, 1)
    return 13.0


def _flat(el, prefix=""):
    out = {}
    for c in el:
        key = prefix + c.tag
        if len(c):
            out.update(_flat(c, key + "/"))
        else:
            out[key] = (c.text or "")
    return out


def _actions(event_el):
    acts = []
    for a in event_el.findall("Action"):
        params = {}
        for c in a:
            if c.tag in ("Type", "Function", "DTIndentLevel", "Enabled", "ErrorHandling"):
                continue
            params[c.tag] = c.text or ""
        acts.append({
            "name": a.get("name") or "",
            "type": _int(a, "Type"),
            "indent": _int(a, "DTIndentLevel"),
            "enabled": _text(a, "Enabled", "1") != "0",
            "params": params,
        })
    return acts


def _events(el):
    ev = {}
    for e in el.findall("Event"):
        acts = _actions(e)
        if acts:
            ev[_text(e, "Name")] = acts
    return ev


def _font(t):
    return {
        "family": _text(t, "FontName", "Arial"),
        "style": _text(t, "StyleName"),
        "px": font_px(_text(t, "Height", "0")),
        "weight": _int(t, "Weight", 400),
        "italic": _text(t, "Italic") == "1",
        "underline": _text(t, "Underline") == "1",
        "strike": _text(t, "StrikeOut") == "1",
        "antialias": (_text(t, "AntiAlias") or _text(t, "Antialias") or "1") != "0",
    }


def _object(o):
    t = _text(o, "Type")
    kind = OBJECT_TYPES.get(t, "unknown")
    co = o.find("Coordinates")
    obj = {
        "kind": kind,
        "typeId": t,
        "name": _text(o, "Name"),
        "rect": [_int(co, "Left"), _int(co, "Top"), _int(co, "Right"), _int(co, "Bottom")],
        "visible": _text(o, "VisibleAtRunTime", "1") != "0",
        "tooltip": _text(o, "ToolTip"),
        "cursor": _int(o, "Cursor"),
        "hotkey": [_int(o, "Hotkey/VirtualKey"), _int(o, "Hotkey/Modifiers")],
        "events": _events(o),
    }
    if kind == "text":
        tx = o.find("Text")
        obj.update({
            "text": _text(tx, "Body"),
            "colors": [colorref(_int(tx, k)) for k in ("NormalColor", "HighlightColor", "MouseDownColor")],
            "font": _font(tx),
            "align": _int(tx, "Alignment"),
            "vcenter": _text(tx, "VerticalCenter") == "1",
            "sounds": {"over": _text(tx, "MouseOverSound"), "click": _text(tx, "MouseClickSound")},
        })
    elif kind == "hotspot":
        obj.update({
            "pane": {"over": _text(o, "ShowMouseOverPane") == "1", "down": _text(o, "ShowMouseDownPane") == "1"},
            "sounds": {"over": _text(o, "MouseOverSound"), "click": _text(o, "MouseClickSound")},
        })
    elif kind == "textbox":
        tx, box = o.find("Text"), o.find("Box")
        obj.update({
            "text": _text(tx, "Body"),
            "file": _text(tx, "Filename") if _text(tx, "Source") == "0" else "",
            "color": colorref(_int(tx, "TextColor")),
            "background": colorref(_int(tx, "BackgroundColor")),
            "font": _font(tx),
            "align": _int(tx, "Alignment"),
            "border": _text(box, "HasBorder") == "1",
            "sunken": _text(box, "SunkenBorder") == "1",
            "vscroll": _text(box, "VerticalScrollbar") == "1",
            "hscroll": _text(box, "HorizontalScrollbar") == "1",
        })
    elif kind == "flash":
        f = o.find("FLASH")
        obj.update({
            "file": _text(f, "Filename"),
            "scaleMode": _int(f, "ScaleMode"),
            "quality": _int(f, "Quality"),
            "background": colorref(_int(f, "BGColor")) if _text(f, "OverrideBGColor") == "1" else None,
            "autoplay": _text(f, "AutoStart", "1") == "1",
            "loop": _text(f, "Loop", "1") == "1",
        })
    elif kind == "media":
        m = o.find("MEDIA_PLAYER")
        obj.update({
            "file": _text(m, "MovieFile"),
            "autoplay": _text(m, "AutoStart") == "1",
            "controls": _text(m, "ShowControls") == "1",
            "trackbar": _text(m, "ShowTrackBar") == "1",
            "clickToPlay": _text(m, "AllowClickToPlay") == "1",
            "background": colorref(_int(m, "BackColor")),
        })
    else:
        obj["raw"] = _flat(o)
    return obj


def _background(bg):
    return {
        "type": _int(bg, "Type"),
        "top": colorref(_int(bg, "TopColor")),
        "bottom": colorref(_int(bg, "BottomColor")),
        "image": _text(bg, "NormalImage/Filename"),
        "imageOver": _text(bg, "MouseOverImage/Filename"),
        "imageDown": _text(bg, "MouseDownImage/Filename"),
        "parent": _text(bg, "ParentPage"),
    }


def parse(data: bytes, encoding: str = "cp1250") -> dict:
    root = ET.fromstring(_CTRL.sub("", data.decode(encoding, errors="replace")))
    if root.tag != "AutoPlayMediaStudioDocument":
        raise ValueError("not an AutoPlay Media Studio document: <%s>" % root.tag)
    pi, bs = root.find("ProjectInfo"), root.find("BuildSettings")
    pages = []
    for pg in root.findall("Page"):
        pages.append({
            "name": _text(pg, "Name"),
            "title": _text(pg, "WindowTitle"),
            "background": _background(pg.find("Background")),
            "events": _events(pg),
            "objects": [_object(o) for o in pg.findall("Object")],
        })
    return {
        "format": "am4",
        "version": _text(root, "AMS40Version"),
        "edition": _text(root, "AMS40Type"),
        "startPage": _text(pi, "StartupPage", "%PageFirst%"),
        "window": {
            "width": _int(pi, "WindowStyles/Width", 640),
            "height": _int(pi, "WindowStyles/Height", 480),
            "titleBar": _text(pi, "WindowStyles/ShowTitleBar") == "1",
            "fullScreen": _text(pi, "WindowStyles/FullScreen") == "1",
        },
        "splash": {
            "show": _text(pi, "SplashScreen/DisplayAtStartup") == "1",
            "image": _text(pi, "SplashScreen/Filename"),
            "ms": _int(pi, "SplashScreen/Duration", 3000),
        },
        "credits": {
            "show": _text(pi, "CreditsScreen/DisplayAtShutdown") == "1",
            "image": _text(pi, "CreditsScreen/Filename"),
            "ms": _int(pi, "CreditsScreen/Duration", 3000),
        },
        "events": _events(pi) if pi is not None else {},
        "build": {
            "exe": _text(bs, "ExecutableFilename"),
            "dataDir": _text(bs, "DataDir"),
            "distribution": _text(pi, "DistributionFolderPath"),
        },
        "pages": pages,
    }


def load(path: str, encoding: str = "cp1250") -> dict:
    with open(path, "rb") as f:
        return parse(f.read(), encoding)
