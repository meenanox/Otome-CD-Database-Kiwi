"""Zip and Export > 📝 Create post: a ready-to-paste BBCode forum post, saved as a .txt.

Two kinds, each with its own template the user can edit (kept in data/, made from the built-in one):

    one CD          post_template.txt        (CD detail > Zip and Export)
    several CDs     post_template_many.txt   (Library > select CDs > Zip selected): one [TABS] slide per
                                              CD, numbered 1…N, filled from post_template_slide.txt

{placeholders} are filled from the CD. A {?name}…{/name} block is dropped when that value is empty, so a
CD with no character images has no Characters spoiler. Unknown {words} are left as written.

For one DLsite work (RJ… / BJ…) the live work page is read for its images: the sample images (img_smp1…)
and the pictures in each description section, so the header image and the Characters spoiler can be
picked from them. Pictures the forum hosts itself ([ATTACH]) can't be made here, so the many-CD post puts
[IMAGE HERE] where each cover goes, for replacing by hand (or the cover's web link, if asked).

Nothing is changed: the CDs, their folders and the DLsite page are only read. The download links, host and
password are typed in the dialog and never stored.
"""
import os
import re

from bs4 import BeautifulSoup

from core import db

TEMPLATES = {"one": "post_template.txt", "many": "post_template_many.txt", "slide": "post_template_slide.txt"}
AUDIO_EXTS = (".mp3", ".wav", ".flac", ".m4a", ".m4b", ".aac", ".ogg", ".opus", ".wma", ".ape", ".aiff", ".aif")
_IMG = re.compile(r"//img\.dlsite\.jp/[^\"'\s<>]+?_img_(?:main|smp\d+)\.(?:jpg|webp|png)")
CHAR_HEAD = re.compile(r"キャラ|character|登場人物|プロフィール", re.I)
IMAGE_HERE = "[IMAGE HERE]"
HOSTS = {"mega": "MEGA", "mediafire": "MediaFire", "pixeldrain": "Pixeldrain", "gofile": "Gofile",
         "terabox": "TeraBox", "drive": "Google Drive", "google": "Google Drive", "dropbox": "Dropbox",
         "katfile": "Katfile", "rapidgator": "Rapidgator", "workupload": "Workupload", "send": "Send.Now",
         "vikingfile": "Vikingfile", "buzzheavier": "Buzzheavier", "1fichier": "1fichier"}

DEFAULTS = {}
DEFAULTS["one"] = """[CENTER][SIZE=7][B]{title}[/B][/SIZE][/CENTER]

{?header_image}
[IMG]{header_image}[/IMG]

{/header_image}[boxgray]
[Boxinfo]
[B]{code_label}:[/B] {code}
[B]Release Date:[/B] {release_date}
[B]Format:[/B] {format}
[B]Voice Actors:[/B] {voice_actors}

{?story}
[U][B]STORY[/B][/U]
[TABLE width="100%"]
[TR]
[td width="100.0000%"]{story}[/td]
[/TR]
[/TABLE]

{/story}{?character_images}
[B][U]Characters:[/U][/B]
[spoiler=Characters]
{character_images}
[/spoiler]{/character_images}[/boxinfo]


[HR=3][/HR]

[boxgreen]
[SIZE=5][B]DOWNLOAD[/B][/SIZE]
[CENTER]
[HIDEGROUP={hide_group}]
{?password}
[ICODE]{password}[/ICODE]
{/password}{download_links}
[/hidegroup]

[/CENTER]
[/boxgreen]
[CENTER][/CENTER]

[/boxgray]
[HR=3][/HR]

[CENTER]
[boxred][SIZE=4]DO NOT SHARE OUTSIDE OF AS[/SIZE][/boxred]

A thank you goes a long way, thank you for supporting the forum.

:akazukin_yeah:

[/CENTER]
"""
DEFAULTS["many"] = """[CENTER]{image}
[/CENTER]
[TABLE width="100%"]
[TR]
[td width="100.0000%"][CENTER][SIZE=7][B]{title}[/B][/SIZE][/CENTER][/td]
[/TR]
[/TABLE]

{?intro}
[CENTER][boxblue]{intro}[/boxblue]
[/CENTER]
{/intro}[TABS]
{slides}[/TABS]

[HR=3][/HR]

[CENTER][B][SIZE=6]DOWNLOADS[/SIZE][/B]
[Boxgreen]
[hidegroup={hide_group}]
{?password}
[ICODE]{password}[/ICODE]
{/password}{download_links}
[/hidegroup][/boxgreen]

[boxred]

[SIZE=5]DO NOT SHARE OUTSIDE OF ANIME SHARING[/SIZE]

[/boxred][/CENTER]
"""
DEFAULTS["slide"] = """[SLIDE_HEADER]
{n} {tab_title}
[/SLIDE_HEADER]
[SLIDE]
[boxinfo]
[h1]{title}[/h1]
{image}
[B]Release Date:[/B] {release_date}
[B]Format:[/B] {format}
[B]Voice Actors:[/B] {voice_actors}
{?story}
[U][B]STORY[/B][/U]
{story}
{/story}{?tokuten}

[boxred] Includes {tokuten}[/boxred]{/tokuten}
[/boxinfo]
[/SLIDE]
"""


_saved = set()      # posts saved since the app started: the only files "Show in folder" opens


class PostError(Exception):
    pass


# ---------------------------------------------------------------- templates

def _path(kind):
    if kind not in TEMPLATES:
        raise PostError("No such template.")
    return os.path.join(db.DATA_DIR, TEMPLATES[kind])


def template(kind="one"):
    try:
        with open(_path(kind), encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return DEFAULTS[kind]


def save_template(kind, text):
    """Keep the user's template; an emptied one goes back to the built-in one."""
    text = (text or "").replace("\r\n", "\n")
    path = _path(kind)
    if not text.strip() or text == DEFAULTS[kind]:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        return DEFAULTS[kind]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return text


def fill(text, values):
    """{?k}…{/k} blocks kept only when values[k] is set; then {k} replaced. Unknown {words} stay as they are."""
    def block(m):
        return m.group(2) if str(values.get(m.group(1)) or "").strip() else ""
    text = re.sub(r"\{\?(\w+)\}\n?(.*?)\{/\1\}\n?", block, text, flags=re.S)
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m.group(1)) or "") if m.group(1) in values else m.group(0), text)


def host_name(url):
    """"Gofile" for https://gofile.io/d/…; HOSTHERE when there's no link yet."""
    m = re.match(r"https?://(?:www\.)?([^/:]+)", url or "")
    if not m:
        return "HOSTHERE"
    parts = m.group(1).split(".")
    name = parts[-2] if len(parts) >= 2 else parts[0]
    return HOSTS.get(name.lower(), name.capitalize())


def download_links(urls, host=""):
    """One link: [[URL='…']Host[/URL]]. Several (a split upload): [B]Host: [/B][[URL='…']001[/URL]] [[URL='…']002[/URL]]."""
    urls = [u.strip() for u in urls or () if u and u.strip()]
    if len(urls) <= 1:
        u = urls[0] if urls else "URL HERE"
        return f"[[URL='{u}']{host or host_name(u if urls else '')}[/URL]]"
    return f"[B]{host or host_name(urls[0])}: [/B]" + " ".join(f"[[URL='{u}']{i:03d}[/URL]]" for i, u in enumerate(urls, 1))


def _common(values, urls, host):
    v = {k: str(x if x is not None else "").strip() for k, x in (values or {}).items()}
    v["hide_group"] = v.get("hide_group") or "55"
    v["download_links"] = download_links(urls, host)
    return v


def render(text, values, header="", characters=(), urls=(), host=""):
    """The one-CD post: values plus the picked header image and Characters images, put into the template."""
    v = _common(values, urls, host)
    v["header_image"] = header or ""
    chars = [u for u in characters or () if u]
    v["character_images"] = "\n\n".join(f"[IMG]{u}[/IMG]" for u in chars) + ("\n" if chars else "")
    return fill(text if (text or "").strip() else template("one"), v)


def render_many(text, slide, values, items, urls=(), host="", cover_links=False):
    """The many-CD post: one numbered slide per item (in the order given), then the outer template."""
    v = _common(values, urls, host)
    slide = slide if (slide or "").strip() else template("slide")
    image = lambda url: f"[IMG]{url}[/IMG]" if cover_links and url else IMAGE_HERE
    slides = []
    for n, it in enumerate(items or (), 1):
        s = {k: str(x if x is not None else "").strip() for k, x in it.items()}
        s["n"] = str(n)
        s["image"] = image(it.get("cover_url"))
        slides.append(fill(slide, s))
    v["slides"] = "".join(s if s.endswith("\n") else s + "\n" for s in slides)
    v["image"] = image(v.get("cover_url"))
    return fill(text if (text or "").strip() else template("many"), v)


# ---------------------------------------------------------------- the CD

def audio_format(folder):
    """"MP3 + WAV" from the audio files in the CD's folder (most files first)."""
    counts = {}
    if folder and os.path.isdir(folder):
        for _, _, files in os.walk(folder):
            for f in files:
                ext = os.path.splitext(f)[1].lower()
                if ext in AUDIO_EXTS:
                    counts[ext] = counts.get(ext, 0) + 1
    return " + ".join(e[1:].upper() for e, _ in sorted(counts.items(), key=lambda kv: -kv[1]))


def jp_date(iso):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", iso or "")
    return f"{m[1]}年{m[2]}月{m[3]}日" if m else (iso or "")


def slash_date(iso):
    return (iso or "").replace("-", "/")


def dlsite_page(pid):
    """(images, sale date text, cast) from the live DLsite page: images is [{url, kind, section}], kind sample|part."""
    from importers.dlsite import DLsiteSource, SourceError
    floor = "girls-drama" if pid.upper().startswith("BJ") else "girls"
    url = f"https://www.dlsite.com/{floor}/work/=/product_id/{pid}.html"
    try:
        html = DLsiteSource().get(url, cookies={"adultchecked": "1", "locale": "ja-jp"}).text
    except SourceError as e:
        raise PostError(str(e)) from e
    soup = BeautifulSoup(html, "html.parser")
    full = lambda u: "https:" + u if u.startswith("//") else u
    images, seen = [], set()

    def add(u, kind, section=""):
        u = full(u)
        if u not in seen:
            seen.add(u)
            images.append({"url": u, "kind": kind, "section": section})
    # sample images in page order, .webp preferred over .jpg when both are offered (as the site shows them)
    by_name = {}
    for u in (full(u) for u in _IMG.findall(html)):
        by_name.setdefault(u.rsplit(".", 1)[0], []).append(u)
    for base, urls in by_name.items():
        add(next((u for u in urls if u.endswith(".webp")), urls[0]), "sample", "main" if base.endswith("_img_main") else "")
    head = ""
    for part in soup.select(".work_parts_container .work_parts") or soup.select("section.c-productContent"):
        h = part.select_one(".work_parts_heading, .headline")
        if h and h.get_text(strip=True):
            head = h.get_text(" ", strip=True)       # a part with no heading belongs to the one before it
        for img in part.find_all("img"):
            u = img.get("src") or img.get("data-src") or ""
            if "img.dlsite.jp" in u:
                add(u, "part", head)
    rows = {}
    for tr in soup.select("#work_outline tr"):
        if tr.th and tr.td:
            rows.setdefault(tr.th.get_text(strip=True), tr.td)
    for item in soup.select(".c-productInfo__item"):
        k, v = item.select_one(".c-productInfo__key"), item.select_one(".c-productInfo__value")
        if k and v:
            rows.setdefault(k.get_text(strip=True), v)
    date = re.sub(r"\s+", "", rows["販売日"].get_text()) if "販売日" in rows else ""
    cast = []
    if "声優" in rows:      # as credited on the page (the pen name, in Japanese)
        for a in rows["声優"].find_all("a") or [rows["声優"]]:
            cast += [n for n in re.split(r"\s*[/／、,]\s*", a.get_text(" ", strip=True)) if n and n not in cast]
    return images, date, cast


JAPANESE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


def _names(cd):
    """The cast as credited, in Japanese when the CD has it (a pen name before the usual name)."""
    out = []
    for v in cd.get("voice_actors") or []:
        names = [n for n in (v.get("credited_as"), v.get("name_jp"), v.get("name")) if n]
        out.append(next((n for n in names if JAPANESE.search(n)), names[0] if names else ""))
    return out


def gaps(cds):
    """(ids, notes): the CDs whose metadata isn't complete yet (ids: fetch these first), and what each lacks."""
    ids, notes = [], []
    for c in cds:
        lack = []
        if (c.get("source") or "") in ("", "folder"):
            lack.append("no source matched")
        if not c.get("release_date"):
            lack.append("release date")
        if not any(_names(c)):
            lack.append("voice actors")
        if not (c.get("synopsis") or "").strip():
            lack.append("synopsis")
        if not c.get("cover_path") or not os.path.exists(os.path.join(db.COVERS_DIR, c["cover_path"])):
            lack.append("cover")
        if lack:
            ids.append(c["id"])
            notes.append(f"{c.get('title') or c['id']}: {', '.join(lack)}")
    return ids, notes


def story(text):
    """A synopsis stored from DLsite has a blank line after every line; one line break each reads as the page does."""
    text = (text or "").strip().replace("\r\n", "\n")
    if "\n\n" in text and not re.search(r"(?<!\n)\n(?!\n)", text):
        text = text.replace("\n\n", "\n")
    return text


def _tokuten(cd):
    """"アニメイト特典 「…」" from the CD's store bonuses."""
    out = []
    for b in cd.get("bonuses") or []:
        items = [i if isinstance(i, str) else (i.get("title") or i.get("name") or "") for i in b.get("items") or []]
        items = [i for i in items if i]
        if items:
            out.append(f"{b.get('store') or ''}特典 " + " ".join(f"「{i}」" for i in items))
    return " / ".join(out)


def data(cd_id):
    """Everything the one-CD dialog needs: the CD's values, the images to pick from and the template."""
    cd = db.get_cd(int(cd_id or 0))
    if not cd:
        raise PostError("No such CD.")
    code = (cd.get("catalog_no") or "").strip()
    pid = code.upper() if re.fullmatch(r"[RBV]J\d{6,8}", code, re.I) else ""
    images, date, cast, warning = [], "", [], ""
    if pid:
        try:
            images, date, cast = dlsite_page(pid)
        except PostError as e:
            warning = f"DLsite couldn't be read, so only the cover is offered ({e})."
    stem = lambda u: u.rsplit(".", 1)[0]
    if cd.get("cover_url") and stem(cd["cover_url"]) not in {stem(i["url"]) for i in images}:
        images.insert(0, {"url": cd["cover_url"], "kind": "cover", "section": "cover"})
    samples = [i for i in images if i["kind"] == "sample" and i["section"] != "main"]
    gap_ids, gap_notes = gaps([cd])
    return {
        "cd_id": cd["id"],
        "gap_ids": gap_ids,
        "gaps": gap_notes,
        "values": {
            "title": cd.get("title_jp") or cd.get("title") or "",
            "code_label": "DLSITE" if pid else "Catalog No.",
            "code": code,
            "release_date": date or jp_date(cd.get("release_date")),
            "format": audio_format(cd.get("audio_dir") or cd.get("local_path")),
            "voice_actors": " / ".join(n for n in (cast or _names(cd)) if n),
            "story": story(cd.get("synopsis")),
        },
        "images": images,
        # header: the last sample image (DLsite's pages usually end on the key visual), else the cover
        "header": (samples[-1] if samples else images[0])["url"] if images else "",
        "characters": [i["url"] for i in images if i["kind"] == "part" and CHAR_HEAD.search(i["section"])],
        "template": template("one"),
        "warning": warning,
        "save_dir": default_dir(cd),
    }


def _sort_key(cd):
    return (cd.get("series_order") is None, cd.get("series_order") or 0, cd.get("release_date") or "", cd.get("title") or "")


def data_many(cd_ids):
    """Everything the many-CD dialog needs: one item per CD (series order, then date), the post's own values."""
    cds = [c for c in (db.get_cd(int(i)) for i in cd_ids or ()) if c]
    if not cds:
        raise PostError("None of those CDs are in the library any more.")
    cds.sort(key=_sort_key)
    series = [s for s in dict.fromkeys((c.get("series_jp") or c.get("series") or "").strip() for c in cds) if s]
    title = series[0] if len(series) == 1 else ""
    if not title and len(cds) > 1:          # no one series: what the titles start with
        titles = [c.get("title_jp") or c.get("title") or "" for c in cds]
        title = os.path.commonprefix(titles).strip(" 「『:：-－―・　")
    items = []
    for c in cds:
        t = c.get("title_jp") or c.get("title") or ""
        short = t.replace(title, "", 1).strip(" :：-－―・　") if title and title in t else t
        items.append({"cd_id": c["id"], "title": t, "tab_title": short or t, "cover_url": c.get("cover_url") or "",
                      "release_date": slash_date(c.get("release_date")),
                      "format": audio_format(c.get("audio_dir") or c.get("local_path")),
                      "voice_actors": ", ".join(n for n in _names(c) if n),
                      "story": story(c.get("synopsis")), "tokuten": _tokuten(c)})
    gap_ids, gap_notes = gaps(cds)
    return {"values": {"title": title or items[0]["title"], "intro": "", "cover_url": cds[0].get("cover_url") or ""},
            "gap_ids": gap_ids, "gaps": gap_notes,
            "items": items, "template": template("many"), "slide": template("slide"),
            "save_dir": default_dir(cds[0])}


def default_dir(cd):
    """Beside the CD's folder (the folder itself is left alone, like the zip)."""
    for p in (cd.get("audio_dir"), cd.get("local_path")):
        if p:
            parent = os.path.dirname(os.path.normpath(p))
            if os.path.isdir(parent):
                return parent
    return ""


def save(text, out_dir, name):
    """Write the post as UTF-8 .txt (Windows line ends); a taken name gets " (2)" … so nothing is overwritten."""
    from core.zip_export import clean_name
    out_dir = os.path.normpath(out_dir) if out_dir else ""
    if not out_dir or not os.path.isdir(out_dir):
        raise PostError("The folder to save the post in isn't there.")
    if not (text or "").strip():
        raise PostError("The post is empty.")
    base = clean_name(re.sub(r"\.txt$", "", name or "", flags=re.I)) or "post"
    path, n = os.path.join(out_dir, base + ".txt"), 2
    while os.path.exists(path):
        path, n = os.path.join(out_dir, f"{base} ({n}).txt"), n + 1
    with open(path, "x", encoding="utf-8", newline="\r\n") as f:
        f.write(text.replace("\r\n", "\n"))
    _saved.add(path)
    return {"path": path, "name": os.path.basename(path)}


def was_saved(path):
    return path in _saved
