"""Find the real file behind a reference written inside an AutoPlay project.

References come in three shapes:
    %SrcDir%\\videos\\clip.mpg      -> relative to the folder the CD ran from
    Images\\back.bmp                -> relative to the project's Resources folder
    E:\\Work0\\Project\\_mapa\\a.bmp   -> an absolute path on the author's old PC

Archived copies are often renamed or re-encoded (BMP kept as lossless WebP,
different letter case), so matching is case-insensitive, tries the trailing
path components one by one, and accepts sibling extensions of the same kind.
"""
from __future__ import annotations

import os
import re

IMAGE_EXT = [".bmp", ".png", ".webp", ".jpg", ".jpeg", ".gif"]
AUDIO_EXT = [".wav", ".mp3", ".ogg", ".m4a", ".wma"]
VIDEO_EXT = [".mpg", ".mpeg", ".mp4", ".avi", ".wmv", ".mov", ".m1v", ".asf"]
FAMILIES = [IMAGE_EXT, AUDIO_EXT, VIDEO_EXT]
SKIP_DIRS = {".git", "node_modules", "__MACOSX"}
PACKAGE_EXT = (".app", ".photoslibrary", ".sparsebundle")


def _alts(ext: str):
    ext = ext.lower()
    for fam in FAMILIES:
        if ext in fam:
            return [ext] + [e for e in fam if e != ext]
    return [ext]


class Index:
    """Case-insensitive file index of one folder tree (no reads, metadata only)."""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.files: dict[str, str] = {}
        self.dirs: dict[str, str] = {"": self.root}
        for d, dirs, files in os.walk(self.root):
            dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.lower().endswith(PACKAGE_EXT)]
            rel = os.path.relpath(d, self.root)
            rel = "" if rel == "." else rel
            for x in dirs:
                self.dirs[os.path.join(rel, x).lower()] = os.path.join(d, x)
            for x in files:
                if x.startswith(".") or x.lower().endswith(".nobackup"):
                    continue
                self.files[os.path.join(rel, x).lower()] = os.path.join(d, x)
        self.by_name: dict[str, list[str]] = {}
        for k, v in self.files.items():
            self.by_name.setdefault(os.path.basename(k), []).append(v)

    def get(self, rel: str):
        rel = rel.strip("/").lower()
        if rel in self.files:
            return self.files[rel], False
        stem, ext = os.path.splitext(rel)
        for alt in _alts(ext)[1:]:
            if stem + alt in self.files:
                return self.files[stem + alt], True
        return None, False

    def get_dir(self, rel: str):
        return self.dirs.get(rel.strip("/").lower())


class Resolver:
    def __init__(self, cd_root: str | None, resource_roots: list[str], extra_cd_roots: list[str] = ()):
        # %SrcDir% = the CD. Archives often split one CD over several folders, so extra roots are searched after it.
        self.cds = [Index(r) for r in ([cd_root] if cd_root else []) + list(extra_cd_roots) if os.path.isdir(r)]
        self.cd = self.cds[0] if self.cds else None
        self.res = [Index(r) for r in resource_roots if os.path.isdir(r)]

    @staticmethod
    def _parts(ref: str):
        p = ref.replace("\\", "/")
        p = re.sub(r"^[A-Za-z]:/", "", p)
        return [x for x in p.split("/") if x and x != "."]

    def resolve(self, ref: str):
        """-> dict(path, kind='file'|'dir', substituted: bool, via) or None."""
        if not ref or not ref.strip():
            return None
        ref = ref.strip()
        is_dir_ref = ref.endswith(("\\", "/"))
        m = re.match(r"(?i)^%SrcDir%[\\/]?(.*)$", ref)
        if m:
            parts = self._parts(m.group(1))
            indexes = self.cds
        else:
            parts = self._parts(ref)
            indexes = self.res + self.cds
        if not parts:
            return {"path": self.cd.root, "kind": "dir", "substituted": False, "via": "cd"} if self.cd else None
        # try full relative path, then shorter trailing tails
        for start in range(len(parts)):
            rel = "/".join(parts[start:])
            for ix in indexes:
                f, sub = (None, False) if is_dir_ref else ix.get(rel)
                if f:
                    return {"path": f, "kind": "file", "substituted": sub or start > 0 or ix is not indexes[0] and bool(m),
                            "via": ix.root}
                d = ix.get_dir(rel)
                if d:
                    return {"path": d, "kind": "dir", "substituted": start > 0, "via": ix.root}
            if m:  # %SrcDir% refs must stay inside the CD
                break
        # last resort: unique basename anywhere in the resource roots
        name = parts[-1].lower()
        stem, ext = os.path.splitext(name)
        for alt in _alts(ext):
            hits = [p for ix in indexes for p in ix.by_name.get(stem + alt, [])]
            if len(set(hits)) == 1:
                return {"path": hits[0], "kind": "file", "substituted": True, "via": "basename"}
        return None
