"""Mercari reader: its results only exist once the page has run in a browser, so this drives a real Chromium
(Playwright), one search per button press, and hands the rendered HTML to the parser.

Kept deliberately gentle so Mercari has no reason to flag us: one page load per search, never in the
background, at least MIN_GAP seconds between loads, and a long pause as soon as it answers with a block or
a challenge page. A visible window (OTOME_MERCARI_HEADED=1) lets you clear a challenge by hand once; the
browser profile is kept so that sticks.
"""
import os
import re
import threading
import time

from core import db

MIN_GAP = 10                  # seconds between two Mercari page loads, however many searches are queued
COOLDOWN = 15 * 60            # seconds to leave Mercari alone after it blocks or challenges us
PAGE_TIMEOUT_MS = 30_000
RESULT_TIMEOUT_MS = 20_000
BLOCK_STATUS = (403, 429)
CELL = 'li[data-testid="item-cell"]'
BLOCK_MARKERS = re.compile(r"captcha|are you a robot|アクセスが集中|アクセスできません|access denied|unusual traffic", re.I)

_gate = threading.Lock()      # one Mercari load at a time
_last = 0.0
_blocked_until = 0.0


class Blocked(Exception):
    pass


def looks_blocked(html):
    """True for a challenge / block page: no result cells and a known marker (a plain empty search has neither)."""
    return 'data-testid="item-cell"' not in html and bool(BLOCK_MARKERS.search(html))


def image_for(item_id):
    return f"https://static.mercdn.net/c!/w=240,f=webp/thumb/photos/{item_id}_1.jpg"


def parse_cells(html, make, text, to_int):
    """Listings from rendered search HTML. `make` builds one listing dict (secondhand.listing); ads and tiles
    without an /item/ link are skipped."""
    out, seen = [], set()
    for cell in html.split('<li data-testid="item-cell">')[1:]:
        cell = cell.split("</li>")[0]
        link = re.search(r'href="/item/(m\d+)', cell)
        alt = re.search(r'<img[^>]*\balt="([^"]*)"', cell)
        price = re.search(r'data-testid="item-tile-price"[^>]*>(.*)', cell, re.S)
        if not (link and alt and price) or link.group(1) in seen:
            continue
        item_id, title = link.group(1), text(alt.group(1))
        sold = "売り切れ" in title or ">SOLD<" in cell
        title = re.sub(r"\s*のサムネイル(?:\s*売り切れ)?$", "", title)
        out.append(make("mercari", title, "https://jp.mercari.com/item/" + item_id, to_int(text(price.group(1))[:40]),
                        image=image_for(item_id), condition="売り切れ" if sold else "", in_stock=not sold))
        seen.add(item_id)
    return out


NO_BROWSER = "Mercari's browser isn't installed: run src\\bats\\install\\install-mercari-browser.bat, then search again"


def _profile_dir():
    return os.path.join(db.DATA_DIR, "mercari_profile")


def _render(url, error):
    try:
        from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout
    except ImportError:
        raise error(NO_BROWSER)
    headed = os.environ.get("OTOME_MERCARI_HEADED") == "1"
    with sync_playwright() as pw:
        try:
            ctx = pw.chromium.launch_persistent_context(_profile_dir(), headless=not headed, locale="ja-JP",
                                                        viewport={"width": 1280, "height": 900})
        except Exception as e:
            if "Executable doesn't exist" in str(e):      # pip installed playwright, but not its browser
                raise error(NO_BROWSER)
            raise
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
            if resp is not None and resp.status in BLOCK_STATUS:
                raise Blocked(f"HTTP {resp.status}")
            try:
                page.wait_for_selector(CELL, timeout=RESULT_TIMEOUT_MS)
            except PwTimeout:
                pass                                    # no results, or a challenge: decided from the page below
            html = page.content()
        finally:
            ctx.close()
    if looks_blocked(html):
        raise Blocked("challenge page")
    return html


def render_html(url, error=RuntimeError):
    """Rendered HTML of one Mercari page, waiting out MIN_GAP and refusing while a cooldown is running."""
    global _last, _blocked_until
    with _gate:
        now = time.monotonic()
        if now < _blocked_until:
            raise error(f"Mercari asked us to slow down; paused for {int((_blocked_until - now) / 60) + 1} more min")
        if now < _last + MIN_GAP:
            time.sleep(_last + MIN_GAP - now)
        try:
            return _render(url, error)
        except Blocked as b:
            _blocked_until = time.monotonic() + COOLDOWN
            raise error(f"Mercari blocked the request ({b}); pausing for {COOLDOWN // 60} min")
        except Exception as e:
            if isinstance(e, error):
                raise
            raise error(f"Couldn't load Mercari ({e.__class__.__name__})")
        finally:
            _last = time.monotonic()
