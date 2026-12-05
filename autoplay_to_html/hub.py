"""Write a plain index.html linking every built presentation in a folder."""
import html
import json
import os

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
body {{ margin: 48px auto; max-width: 560px; padding: 0 20px; background: #fff; color: #222;
  font: 15px/1.5 -apple-system, "Helvetica Neue", Arial, sans-serif; }}
h1 {{ font-size: 20px; font-weight: 600; margin: 0 0 20px; }}
ul {{ list-style: none; margin: 0; padding: 0; }}
li {{ border-top: 1px solid #eee; }}
li:last-child {{ border-bottom: 1px solid #eee; }}
a {{ display: block; padding: 10px 2px; color: #117ACA; text-decoration: none; }}
a:hover {{ background: #f6f9fc; }}
</style>
</head>
<body>
<h1>{title}</h1>
<ul>
{items}
</ul>
</body>
</html>
"""


def _title(project_js):
    with open(project_js, encoding="utf-8") as f:
        s = f.read()
    s = s[s.index("=") + 1:].strip().rstrip(";")
    return json.loads(s).get("title") or ""


def write_index(folder, title="CD menus"):
    items = []
    for name in sorted(os.listdir(folder)):
        pj = os.path.join(folder, name, "project.js")
        if not os.path.isfile(pj):
            continue
        t = _title(pj) or name
        items.append(f'<li><a href="{html.escape(name)}/index.html">{html.escape(t)}</a></li>')
    out = os.path.join(folder, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(PAGE.format(title=html.escape(title), items="\n".join(items)))
    return out, len(items)
