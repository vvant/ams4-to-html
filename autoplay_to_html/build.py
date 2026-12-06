"""Build one offline HTML presentation from an AutoPlay project + its CD files.

Config (JSON; relative paths are relative to the config file):
{
  "title": "My CD - presentation (2005)",
  "project": "path/to/project.am4",
  "cd_root": "path/to/built/cd",          # what %SrcDir% pointed at
  "resource_dirs": ["path/to/Resources"],  # extra places to look for Images\\, Audio\\ ...
  "built_backgrounds": "path/to/cd/data",  # optional: MenuN.bah used when a page image is missing
  "fonts": {"Font Name": "path/to/font.ttf"},
  "flash_runtime": "path/to/_runtime",     # file-shim.js + ruffle/ (only needed for Flash)
  "output": "path/to/output",
  "media_mode": "copy",                    # or "link": reference unchanged originals in place
  "encoding": "cp1250"
}
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import re
import shutil

from . import am4, __version__
from .media import Assets, kind_of, IMAGE_EXT
from .resolve import Resolver

HERE = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(HERE, "runtime")


def norm_ref(ref: str) -> str:
    return re.sub(r"[\\/]+", "/", (ref or "").strip()).lower()


def _natural(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def load_config(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
    base = os.path.dirname(os.path.abspath(path))

    def p(v):
        return os.path.abspath(os.path.join(base, os.path.expanduser(v))) if v else v

    for k in ("project", "cd_root", "built_backgrounds", "flash_runtime", "output", "link_base"):
        if cfg.get(k):
            cfg[k] = p(cfg[k])
    cfg["extra_cd_roots"] = [p(x) for x in cfg.get("extra_cd_roots", [])]
    # an override is one path, or a list of folders shown together as one folder (each as a subfolder)
    cfg["overrides"] = {k: ([p(x) for x in v] if isinstance(v, list) else p(v)) for k, v in cfg.get("overrides", {}).items()}
    cfg["resource_dirs"] = [p(x) for x in cfg.get("resource_dirs", [])]
    cfg["fonts"] = {k: p(v) for k, v in cfg.get("fonts", {}).items()}
    return cfg


def _refs(project):
    """Yield (ref, expected_kind, where) for every file reference in the project."""
    for key in ("splash", "credits"):
        if project[key].get("image"):
            yield project[key]["image"], "image", key
    for evs in [project["events"]] + [pg["events"] for pg in project["pages"]]:
        for acts in evs.values():
            for a in acts:
                for k, v in a["params"].items():
                    if k in am4.FILE_PARAMS and v:
                        yield v, None, "action %s" % a["name"]
    for pg in project["pages"]:
        bg = pg["background"]
        for k in ("image", "imageOver", "imageDown"):
            if bg.get(k):
                yield bg[k], "image", "page %s background" % pg["name"]
        for o in pg["objects"]:
            where = "page %s / %s" % (pg["name"], o["name"])
            if o.get("file"):
                yield o["file"], {"flash": "flash", "media": None, "textbox": "file"}.get(o["kind"]), where
            for s in (o.get("sounds") or {}).values():
                if s:
                    yield s, "audio", where + " sound"
            for acts in o["events"].values():
                for a in acts:
                    for k, v in a["params"].items():
                        if k in am4.FILE_PARAMS and v:
                            yield v, None, where + " " + a["name"]


def build(cfg, log=print):
    project = am4.load(cfg["project"], cfg.get("encoding", "cp1250"))
    out = cfg["output"]
    os.makedirs(out, exist_ok=True)
    roots = [os.path.join(os.path.dirname(cfg["project"]), "Resources"),
             os.path.dirname(cfg["project"])] + cfg["resource_dirs"]
    resolver = Resolver(cfg.get("cd_root"), roots, cfg.get("extra_cd_roots", []))
    assets = Assets(out, cfg.get("media_mode", "copy"), log=log, link_base=cfg.get("link_base"))
    table, missing, substitutions, notes = {}, [], [], ([cfg["notes"]] if cfg.get("notes") else [])

    # built page backgrounds (data/MenuN.bah): one per distinct background image, in page order
    built = {}
    if cfg.get("built_backgrounds") and os.path.isdir(cfg["built_backgrounds"]):
        order = []
        for pg in project["pages"]:
            r = norm_ref(pg["background"]["image"])
            if r and r not in order:
                order.append(r)
        for i, r in enumerate(order, 1):
            for ext in (".bah", ".BAH"):
                f = os.path.join(cfg["built_backgrounds"], "Menu%d%s" % (i, ext))
                if os.path.exists(f):
                    built[r] = f

    seen = set()
    for ref, want, where in _refs(project):
        key = norm_ref(ref)
        if key in seen:
            continue
        seen.add(key)
        ov = {norm_ref(k): v for k, v in cfg.get("overrides", {}).items()}.get(key)
        if isinstance(ov, list):
            dirs = [x for x in ov if os.path.isdir(x)]
            hit = {"path": dirs[0], "paths": dirs, "kind": "dir", "substituted": True, "via": "override"} if dirs else None
        else:
            hit = ({"path": ov, "kind": "dir" if os.path.isdir(ov) else "file", "substituted": True, "via": "override"}
                   if ov and os.path.exists(ov) else resolver.resolve(ref))
        if not hit and key in built:
            hit = {"path": built[key], "kind": "file", "substituted": True, "via": "built CD background"}
        if not hit and want == "flash" and cfg.get("flash_photo_fallback", True):
            # A missing Flash photo viewer whose photos survive: show them as an inline slideshow instead.
            folder = resolver.resolve(re.sub(r"[\\/][^\\/]*$", "", ref) + "\\")
            pics = []
            if folder and folder["kind"] == "dir":
                for sub in ("images", ""):
                    d = os.path.join(folder["path"], sub)
                    if os.path.isdir(d):
                        pics = sorted((f for f in os.listdir(d) if os.path.splitext(f)[1].lower() in IMAGE_EXT
                                       and not f.startswith(".")), key=_natural)
                        if pics:
                            pics = [os.path.join(d, f) for f in pics]
                            break
            if pics:
                items = []
                for fp in pics:
                    a = assets.add(fp, "image")
                    if a.get("url"):
                        items.append({"url": a["url"], "name": os.path.basename(fp), "kind": "image"})
                table[key] = {"kind": "slideshow", "name": os.path.basename(ref.replace("\\", "/")), "items": items,
                              "note": "Flash file not archived; showing the %d photos it displayed" % len(items)}
                substitutions.append((ref, os.path.dirname(pics[0]), "photos shown instead of missing Flash"))
                continue
        if not hit:
            missing.append((ref, where))
            continue
        if hit["substituted"]:
            substitutions.append((ref, hit["path"], hit["via"]))
        if hit["kind"] == "dir":
            # Windows Explorer showed the folder; we show its files, root first, then each subfolder
            items = []
            roots = hit.get("paths") or [hit["path"]]
            for root in roots:
                rel_base = os.path.dirname(root) if len(roots) > 1 else root
                for d, dirs, files in sorted(os.walk(root), key=lambda t: (t[0] != root, _natural(t[0]))):
                    dirs[:] = [x for x in dirs if not x.startswith(".")]
                    for f in sorted((f for f in files if not f.startswith(".")), key=_natural):
                        fp = os.path.join(d, f)
                        a = assets.add(fp)
                        if a.get("url"):
                            items.append({"url": a["url"], "name": os.path.relpath(fp, rel_base), "kind": a["kind"],
                                          "original": a.get("original")})
            name = re.split(r"[\\/]", ref.rstrip("\\/"))[-1] if len(roots) > 1 else os.path.basename(hit["path"].rstrip("/"))
            table[key] = {"kind": "folder", "name": name, "items": items}
            continue
        src = hit["path"]
        kind = want or kind_of(src)
        if src.lower().endswith((".bah", ".bal")):
            kind = "image"
        if kind == "file":
            kind = kind_of(src)
        a = assets.add(src, kind)
        if a.get("url"):
            table[key] = a
        else:
            missing.append((ref, where + " (conversion failed: %s)" % a.get("error")))

    # fonts
    fonts = {}
    for fam, path in cfg.get("fonts", {}).items():
        if os.path.exists(path):
            fonts[fam] = assets.add(path, "font")["url"]
        else:
            notes.append("font file missing for %s: %s" % (fam, path))
    used_fonts = sorted({o["font"]["family"] for pg in project["pages"] for o in pg["objects"] if o.get("font")})

    # flash: bundle swf bytes so Ruffle can load them from file://
    swfs = [v for v in table.values() if v.get("kind") == "flash"]
    flash_scripts = []
    if swfs:
        rt = cfg.get("flash_runtime")
        if not rt or not os.path.exists(os.path.join(rt, "ruffle", "ruffle.js")):
            notes.append("Flash objects present but no flash_runtime configured: they show a placeholder")
        else:
            dest = os.path.join(out, "runtime")
            for rel in ("file-shim.js", "ruffle/ruffle.js", "ruffle/ruffle-wasm-assets.js"):
                d = os.path.join(dest, rel)
                os.makedirs(os.path.dirname(d), exist_ok=True)
                s = os.path.join(rt, rel)
                if not os.path.exists(d) or os.path.getsize(d) != os.path.getsize(s):
                    shutil.copy2(s, d)
            bundle = {}
            for v in swfs:
                src = next(r["source"] for r in assets.records if r.get("url") == v["url"])
                with open(src, "rb") as f:
                    b64 = base64.b64encode(f.read()).decode()
                bundle[v["url"]] = b64
                bundle[os.path.basename(v["url"])] = b64
            with open(os.path.join(out, "flash-bundle.js"), "w") as f:
                f.write("window.__FILE_ASSETS=Object.assign(window.__FILE_ASSETS||{},%s);\n" % json.dumps(bundle))
            flash_scripts = ["flash-bundle.js", "runtime/file-shim.js", "runtime/ruffle/ruffle-wasm-assets.js",
                             "runtime/ruffle/ruffle.js"]

    project["assets"] = table
    project["missing"] = [{"ref": r, "where": w} for r, w in missing]
    project["fonts"] = fonts
    project["title"] = cfg.get("title") or (project["pages"][0]["title"] if project["pages"] else "AutoPlay")
    project["generator"] = "autoplay-to-html %s" % __version__

    with open(os.path.join(out, "project.js"), "w", encoding="utf-8") as f:
        f.write("window.AUTOPLAY_PROJECT = ")
        json.dump(project, f, ensure_ascii=False, indent=1)
        f.write(";\n")
    for name in ("player.js", "player.css"):
        shutil.copy2(os.path.join(RUNTIME, name), os.path.join(out, name))
    with open(os.path.join(RUNTIME, "index.html"), encoding="utf-8") as f:
        html = f.read()
    import html as h
    html = html.replace("{{TITLE}}", h.escape(project["title"]))
    html = html.replace("{{FLASH_SCRIPTS}}", "\n".join('<script src="%s"></script>' % s for s in flash_scripts))
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)

    # report
    counts = {}
    for o in (o for pg in project["pages"] for o in pg["objects"]):
        counts[o["kind"]] = counts.get(o["kind"], 0) + 1
    acts = {}
    for evs in [project["events"]] + [pg["events"] for pg in project["pages"]] + \
            [o["events"] for pg in project["pages"] for o in pg["objects"]]:
        for al in evs.values():
            for a in al:
                acts[a["name"]] = acts.get(a["name"], 0) + 1
    lines = [
        "# Build report — %s" % project["title"], "",
        "Built %s by autoplay-to-html %s from `%s`." % (dt.datetime.now().strftime("%Y-%m-%d %H:%M"), __version__,
                                                        os.path.basename(cfg["project"])), "",
        "- AutoPlay version: %s (%s); window %dx%d; %d pages" % (project["version"], project["edition"],
                                                               project["window"]["width"], project["window"]["height"],
                                                               len(project["pages"])),
        "- Objects: " + ", ".join("%s %d" % kv for kv in sorted(counts.items())),
        "- Actions: " + ", ".join("%s %d" % kv for kv in sorted(acts.items())),
        "- Fonts used: " + ", ".join("%s%s" % (f, " (embedded)" if f in fonts else " (system fallback)") for f in used_fonts),
        "- Files: %d placed, %d converted, %d failed" % (
            sum(1 for r in assets.records if r["action"] in ("copy", "link")),
            sum(1 for r in assets.records if "->" in r["action"]),
            sum(1 for r in assets.records if r["action"] == "failed")), "",
        "## Missing (%d)" % len(missing), "",
    ]
    lines += ["- `%s` — %s" % m for m in missing] or ["None."]
    lines += ["", "## Found under another name or place (%d)" % len(substitutions), ""]
    def sub_line(r, p, v):
        if v == "photos shown instead of missing Flash":
            return "- `%s` → photos in `%s/` (Flash file not archived; inline slideshow instead)" % (r, os.path.basename(p))
        tag = " (%s)" % v if v in ("basename", "built CD background", "override") else ""
        if v == "override":
            ov = cfg["overrides"].get(next((k for k in cfg["overrides"] if norm_ref(k) == norm_ref(r)), ""), p)
            if isinstance(ov, list):
                return "- `%s` → folders %s (override)" % (r, ", ".join("`%s/`" % os.path.basename(x) for x in ov))
        if v not in ("basename", "built CD background") and cfg.get("extra_cd_roots") and v in cfg["extra_cd_roots"]:
            tag = " (from `%s`)" % os.path.basename(v)
        return "- `%s` → `%s`%s" % (r, os.path.basename(p), tag)
    lines += [sub_line(*t) for t in substitutions] or ["None."]
    lines += ["", "## Conversions", ""]
    lines += ["- %s: `%s` → `%s`%s" % (r["action"], os.path.basename(r["source"]), r.get("url"),
                                        " — %s" % r["error"] if r.get("error") else "")
              for r in assets.records if r["action"] not in ("copy", "link")] or ["None."]
    if notes:
        lines += ["", "## Notes", ""] + ["- " + n for n in notes]
    with open(os.path.join(out, "build-report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    log("built %s: %d pages, %d missing, %d substituted -> %s" % (
        project["title"], len(project["pages"]), len(missing), len(substitutions), out))
    return {"missing": missing, "substitutions": substitutions, "records": assets.records, "out": out}
