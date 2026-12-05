"""CLI:  python3 -m autoplay_to_html build <config.json> [...]
       python3 -m autoplay_to_html dump <project.am4>       (print the parsed project as JSON)
       python3 -m autoplay_to_html index <folder>           (write folder/index.html linking each build)
"""
import argparse
import json
import sys

from . import am4
from .build import build, load_config
from .hub import write_index


def main(argv=None):
    ap = argparse.ArgumentParser(prog="autoplay_to_html")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build HTML from one or more config files")
    b.add_argument("configs", nargs="+")
    b.add_argument("--strict", action="store_true", help="exit 1 when any referenced file is missing")
    d = sub.add_parser("dump", help="print a parsed .am4 as JSON")
    d.add_argument("project")
    d.add_argument("--encoding", default="cp1250")
    i = sub.add_parser("index", help="write index.html linking every build in a folder")
    i.add_argument("folder")
    i.add_argument("--title", default="CD menus")
    a = ap.parse_args(argv)
    if a.cmd == "index":
        out, n = write_index(a.folder, a.title)
        print(f"{out}: {n} links")
        return 0
    if a.cmd == "dump":
        json.dump(am4.load(a.project, a.encoding), sys.stdout, ensure_ascii=False, indent=1)
        return 0
    bad = 0
    for c in a.configs:
        r = build(load_config(c))
        bad += bool(r["missing"])
    return 1 if bad and a.strict else 0


if __name__ == "__main__":
    sys.exit(main())
