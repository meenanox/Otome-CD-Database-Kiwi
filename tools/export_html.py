"""Save the library as one self-contained, read-only HTML file.

    python tools/export_html.py [out_dir]

Writes otome-cd-database-<YYYY-MM-DD_HHMM>.html (default: the app folder). It is
the normal app page (static/index.html + app.css + app.js) with the library
and covers baked in: a small fetch() shim answers the read calls (/api/cds,
/api/cds/<id>) from the embedded data and refuses anything that would change
it, so the file opens by double-click with no server. Covers are shrunk to
JPEGs (long side 600 px) to keep the file small.
"""
import base64
import io
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "src"))

from core import db  # noqa: E402

STATIC = os.path.join(ROOT, "src", "static")
COVER_SIDE = 600

SHIM = """
<script>
window.SNAPSHOT = %(data)s;
(function () {
  const S = window.SNAPSHOT;
  const json = (o, status) => new Response(JSON.stringify(o), {status: status || 200, headers: {"Content-Type": "application/json"}});
  const empty = {"/api/sources": {sources: []}, "/api/catalog": {catalogs: [], job: null},
                 "/api/translate/engines": {web: [], presets: []}};
  window.fetch = async (path, init) => {
    const method = ((init && init.method) || "GET").toUpperCase();
    const p = new URL(path, "http://snapshot/").pathname;
    if (method === "GET") {
      if (p === "/api/cds") return json({cds: S.cds, stats: S.stats});
      if (p === "/api/stats") return json(S.stats);
      const m = /^\\/api\\/cds\\/(\\d+)$/.exec(p);
      if (m) return S.details[m[1]] ? json(S.details[m[1]]) : json({error: "No such CD"}, 404);
      if (empty[p]) return json(empty[p]);
    }
    return json({error: "This is a read-only snapshot. Open the app (run.bat) to change anything."}, 403);
  };
  // the detail panel stays readable but can't be edited
  new MutationObserver(() => {
    document.querySelectorAll("#detail input, #detail textarea, #detail select").forEach(el => {
      if (el.tagName === "TEXTAREA") el.readOnly = true; else el.disabled = true;
    });
  }).observe(document.documentElement, {childList: true, subtree: true});
})();
</script>
"""

STYLE = """
#addBtn, #reloadBtn, #catalogPill, .d-cover .cover-edit,
[data-act="check"], [data-act="delete"], [data-act="edit"], [data-mode="translate"], [data-act="tr-open"] { display: none !important; }
.snapshot-note { margin: 2px 0 0; font-size: 12px; opacity: .75; }
"""


def cover_data_url(name):
    path = os.path.join(db.COVERS_DIR, name or "")
    if not name or not os.path.isfile(path):
        return None
    try:
        from PIL import Image
        with Image.open(path) as im:
            im = im.convert("RGB")
            im.thumbnail((COVER_SIDE, COVER_SIDE))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=82, optimize=True)
            raw, mime = buf.getvalue(), "image/jpeg"
    except Exception:       # no Pillow, or an odd file: embed it as it is
        with open(path, "rb") as f:
            raw = f.read()
        mime = "image/png" if name.lower().endswith(".png") else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def read(name):
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def build(stamp):
    cds = db.list_cds()
    details = {str(c["id"]): db.get_cd(c["id"]) for c in cds}
    covers = {}
    for cd in list(details.values()) + cds:
        name = cd.get("cover_path")
        if name and name not in covers:
            covers[name] = cover_data_url(name)
    data = {"cds": cds, "details": details, "stats": db.stats(), "covers": {k: v for k, v in covers.items() if v},
            "saved": stamp}

    js = read("app.js")
    old = 'const coverSrc = cd => cd.cover_path ? `/covers/${encodeURIComponent(cd.cover_path)}` : "";'
    if old not in js:
        raise SystemExit("app.js changed: update the coverSrc line in tools/export_html.py")
    js = js.replace(old, 'const coverSrc = cd => (cd.cover_path && window.SNAPSHOT.covers[cd.cover_path]) || "";')

    page = read("index.html")
    css_link = '<link rel="stylesheet" href="/static/app.css">'
    if css_link not in page:
        raise SystemExit("index.html changed: update the stylesheet link in tools/export_html.py")
    # </script> inside embedded JSON would end the script tag early
    payload = json.dumps(data, ensure_ascii=False, default=str).replace("</", "<\\/")
    page = page.replace(css_link, f"<style>\n{read('app.css')}\n{STYLE}</style>\n" + SHIM % {"data": payload})
    page = page.replace("<title>Otome CD Collection</title>", f"<title>Otome CD Collection ({stamp})</title>")
    page = page.replace('<p class="sub" id="headStats">',
                        f'<p class="snapshot-note">Read-only snapshot · saved {stamp}</p>\n      <p class="sub" id="headStats">', 1)
    scripts = [s for s in ('<script src="/static/app.js"></script>', '<script src="/static/app.js" defer></script>')
               if s in page]
    if not scripts:
        raise SystemExit("index.html changed: update the app.js script tag in tools/export_html.py")
    page = page.replace(scripts[0], "<script>\n" + js.replace("</script", "<\\/script") + "\n</script>")
    return page, len(cds)


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else ROOT
    now = time.localtime()
    stamp = time.strftime("%Y-%m-%d %H:%M", now)
    page, n = build(stamp)
    path = os.path.join(out_dir, f"otome-cd-database-{time.strftime('%Y-%m-%d_%H%M', now)}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Saved {n} CDs to {path} ({os.path.getsize(path) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
