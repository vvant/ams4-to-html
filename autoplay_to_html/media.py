"""Turn CD-era media into files a modern browser opens from disk.

    BMP              -> PNG (lossless)
    MPG/AVI/WMV/...  -> MP4 (H.264 + AAC, square pixels, deinterlaced when needed)
    WMA              -> MP3
    DOC/RTF/DOCX     -> HTML (macOS textutil), original kept for download
    everything else  -> copied (or linked in place with mode="link")

Conversions are cached: an output newer than its source is reused.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys

VIDEO_CONVERT = {".mpg", ".mpeg", ".avi", ".wmv", ".asf", ".m1v", ".mov", ".vob", ".dat"}
AUDIO_CONVERT = {".wma"}
DOC_CONVERT = {".doc", ".rtf", ".docx", ".wri"}
IMAGE_EXT = {".bmp", ".png", ".webp", ".jpg", ".jpeg", ".gif"}
SUBDIR = {"image": "images", "audio": "audio", "video": "video", "doc": "docs",
          "flash": "flash", "font": "fonts", "file": "files"}


def kind_of(path: str) -> str:
    e = os.path.splitext(path)[1].lower()
    if e in IMAGE_EXT:
        return "image"
    if e in {".mp3", ".wav", ".ogg", ".m4a", ".wma", ".mid", ".midi"}:
        return "audio"
    if e in VIDEO_CONVERT | {".mp4", ".webm"}:
        return "video"
    if e in DOC_CONVERT | {".pdf", ".txt", ".htm", ".html"}:
        return "doc"
    if e == ".swf":
        return "flash"
    if e in {".ttf", ".otf", ".woff", ".woff2"}:
        return "font"
    return "file"


def _safe(name: str) -> str:
    stem, ext = os.path.splitext(name)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-") or "file"
    return stem + ext.lower()


def _fresh(out: str, src: str) -> bool:
    return os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(src) and os.path.getsize(out) > 0


def _url(rel: str) -> str:
    from urllib.parse import quote
    return quote(rel.replace(os.sep, "/"))


class Assets:
    def __init__(self, outdir: str, mode: str = "copy", log=print, video_crf: int = 18, link_base: str | None = None):
        self.outdir = os.path.abspath(outdir)
        self.link_base = os.path.abspath(link_base) if link_base else self.outdir
        self.mode = mode
        self.log = log
        self.crf = video_crf
        self.map: dict[tuple, dict] = {}
        self.used_names: set[str] = set()
        self.records: list[dict] = []

    # ---- helpers -------------------------------------------------------
    def _target(self, kind: str, name: str) -> str:
        sub = SUBDIR[kind]
        base = _safe(name)
        cand, n = base, 2
        while os.path.join(sub, cand).lower() in self.used_names:
            stem, ext = os.path.splitext(base)
            cand, n = "%s-%d%s" % (stem, n, ext), n + 1
        self.used_names.add(os.path.join(sub, cand).lower())
        return os.path.join(sub, cand)

    def _place(self, src: str, rel: str) -> str:
        """Copy (or link in place) an unchanged file; returns URL."""
        if self.mode == "link":
            return _url(os.path.relpath(src, self.link_base))
        out = os.path.join(self.outdir, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if not _fresh(out, src) or os.path.getsize(out) != os.path.getsize(src):
            shutil.copy2(src, out)
        return _url(rel)

    def _run(self, cmd):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("%s failed: %s" % (cmd[0], r.stderr[-800:]))
        return r.stdout

    # ---- converters ----------------------------------------------------
    def _bmp_to_png(self, src, out):
        try:
            from PIL import Image
            with Image.open(src) as im:
                im.save(out, "PNG", optimize=True)
        except ImportError:
            self._run(["sips", "-s", "format", "png", src, "--out", out])

    def _probe(self, src):
        try:
            j = json.loads(self._run(["ffprobe", "-v", "error", "-print_format", "json",
                                      "-show_streams", "-show_format", src]))
        except Exception:
            return {}
        return j

    def _video(self, src, out):
        info = self._probe(src)
        vs = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
        has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
        vf = []
        if vs and vs.get("field_order") not in (None, "progressive", "unknown"):
            vf.append("bwdif=mode=send_frame")
        vf.append("scale='trunc(iw*sar/2)*2':'trunc(ih/2)*2',setsar=1")
        cmd = ["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", src, "-map", "0:v:0?", "-map", "0:a:0?",
               "-vf", ",".join(vf), "-c:v", "libx264", "-preset", "medium", "-crf", str(self.crf),
               "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        cmd += ["-c:a", "aac", "-b:a", "192k"] if has_audio else ["-an"]
        tmp = out + ".part.mp4"
        self._run(cmd + [tmp])
        os.replace(tmp, out)
        dur = float(info.get("format", {}).get("duration", 0) or 0)
        return {"duration": round(dur, 1), "source_codec": vs.get("codec_name") if vs else None,
                "source_size": "%sx%s" % (vs.get("width"), vs.get("height")) if vs else None}

    def _doc(self, src, out):
        if sys.platform != "darwin" or not shutil.which("textutil"):
            raise RuntimeError("document conversion needs macOS textutil")
        # -stdout: textutil's own file writing fails inside some sandboxes
        r = subprocess.run(["textutil", "-convert", "html", "-encoding", "UTF-8", "-stdout", src],
                           capture_output=True)
        if r.returncode != 0 or not r.stdout:
            raise RuntimeError("textutil failed: %s" % r.stderr.decode("utf-8", "replace")[-400:])
        with open(out, "wb") as f:
            f.write(r.stdout)

    # ---- public --------------------------------------------------------
    def add(self, src: str, kind: str | None = None) -> dict:
        """Register a source file; returns {'url', 'kind', 'original'?}."""
        src = os.path.abspath(src)
        kind = kind or kind_of(src)
        key = (src, kind)
        if key in self.map:
            return self.map[key]
        ext = os.path.splitext(src)[1].lower()
        name = os.path.basename(src)
        rec = {"source": src, "kind": kind}
        try:
            if kind == "image" and ext == ".bmp":
                rel = self._target("image", os.path.splitext(name)[0] + ".png")
                out = os.path.join(self.outdir, rel)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if not _fresh(out, src):
                    self._bmp_to_png(src, out)
                res = {"url": _url(rel)}
                rec["action"] = "bmp->png"
            elif kind == "video" and ext in VIDEO_CONVERT:
                rel = self._target("video", os.path.splitext(name)[0] + ".mp4")
                out = os.path.join(self.outdir, rel)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if not _fresh(out, src):
                    self.log("  converting video %s" % name)
                    rec.update(self._video(src, out))
                res = {"url": _url(rel)}
                rec["action"] = "video->mp4"
            elif kind == "audio" and ext in AUDIO_CONVERT:
                rel = self._target("audio", os.path.splitext(name)[0] + ".mp3")
                out = os.path.join(self.outdir, rel)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if not _fresh(out, src):
                    self._run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", src, "-b:a", "192k", out])
                res = {"url": _url(rel)}
                rec["action"] = "wma->mp3"
            elif kind == "doc" and ext in DOC_CONVERT:
                rel = self._target("doc", os.path.splitext(name)[0] + ".html")
                out = os.path.join(self.outdir, rel)
                os.makedirs(os.path.dirname(out), exist_ok=True)
                if not _fresh(out, src):
                    self._doc(src, out)
                orig = self._place(src, self._target("doc", name))
                res = {"url": _url(rel), "original": orig}
                rec["action"] = "doc->html"
            else:
                res = {"url": self._place(src, self._target(kind, name))}
                rec["action"] = "link" if self.mode == "link" else "copy"
        except Exception as e:  # keep building; report it
            self.log("  ! %s: %s" % (name, e))
            rec["action"], rec["error"] = "failed", str(e)
            res = {"url": None, "error": str(e)}
        res["kind"] = kind
        res["name"] = name
        rec["url"] = res.get("url")
        self.records.append(rec)
        self.map[key] = res
        return res
