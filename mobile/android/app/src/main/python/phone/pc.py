"""Talking to the PC at home (Mobile Lite M6): find it, pair once, sync, and ask it for CD
details, tracks and transcripts. The PC side is core/mobile_sync.py (python app.py --mobile).
"""
import json
import socket
import time

import requests

from core import db
from phone import store

DISCOVERY_PORT = 8766
DISCOVERY_ASK = b"OTOME-LITE?"
QUICK = 2.5         # seconds: is the PC there?
SLOW = 30           # seconds: a sync or a track scan


class Offline(Exception):
    pass


class NotPaired(Exception):
    pass


def _get(key):
    return store.meta(key)


def _set(**values):
    with db._lock:
        con = store._con()
        for k, v in values.items():
            if v is None:
                con.execute("DELETE FROM phone_meta WHERE key = ?", (k,))
            else:
                store._set_meta(con, k, v)
        con.commit()


def paired():
    return bool(_get("pc_token") and _get("pc_url"))


def _url(address):
    address = (address or "").strip().rstrip("/")
    if not address:
        raise ValueError("Type the PC's address, like 192.168.1.20:8779")
    if "://" not in address:
        address = "http://" + address
    if address.count(":") < 2:          # no port given
        address += ":8779"
    return address


def call(path, body=None, timeout=QUICK, url=None, token=None):
    url, token = url or _get("pc_url"), token or _get("pc_token")
    if not url:
        raise NotPaired("This phone isn't connected to a PC yet")
    try:
        r = requests.request("POST" if body is not None else "GET", url + path, json=body, timeout=timeout,
                             headers={"X-Otome-Token": token} if token else {})
    except requests.RequestException as e:
        raise Offline("Can't reach your PC. Is it on, with Pair mobile turned on (Maintenance tab), on the same Wi-Fi?") from e
    if r.status_code == 401:
        try:
            msg = r.json().get("error")
        except ValueError:
            msg = None
        raise NotPaired(msg or "This phone isn't paired with that PC")
    if r.status_code >= 400:
        try:
            msg = r.json().get("error")
        except ValueError:
            msg = None
        raise ValueError(msg or f"The PC answered {r.status_code}")
    return r.json()


def find(wait=1.5):
    """PCs answering on this Wi-Fi: [{name, address}]."""
    found = {}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.3)
        try:
            s.sendto(DISCOVERY_ASK, ("255.255.255.255", DISCOVERY_PORT))
        except OSError:
            return []
        end = time.time() + wait
        while time.time() < end:
            try:
                data, addr = s.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                info = json.loads(data)
            except ValueError:
                continue
            if info.get("app") == "otome":
                found[addr[0]] = {"name": info.get("name") or addr[0], "address": f"{addr[0]}:{info.get('port')}"}
    return list(found.values())


def device_name():
    try:
        from android.os import Build      # Chaquopy: the phone's own model name
        return f"{Build.MANUFACTURER} {Build.MODEL}".strip()
    except Exception:
        return "Phone"


def connect(address, code):
    url = _url(address)
    out = call("/mobile/pair", {"code": str(code).strip(), "device": device_name()}, url=url, token="")
    _set(pc_url=url, pc_token=out["token"], pc_name=out.get("pc_name") or url)
    _media.update(key=None, until=0.0)      # a key from an earlier pairing doesn't open anything now
    return status()


def forget():
    _set(pc_url=None, pc_token=None, pc_name=None)
    _media.update(key=None, until=0.0)


def status():
    if not paired():
        return {"paired": False, "online": False}
    base = {"paired": True, "pc_name": _get("pc_name"), "url": _get("pc_url")}
    try:
        out = {**base, "online": True, **call("/mobile/hello")}
        try:
            out["media"] = media_base()      # list rows load the PC's cover files from here
        except Exception:
            pass
        return out
    except Offline:
        return {**base, "online": False}
    except NotPaired:
        return {**base, "online": False, "unpaired": True}


def sync():
    """Send what changed here, take the PC's library list back, and settle CDs the PC reviewed."""
    sent_at = db.now()
    payload = store.pending()
    out = call("/mobile/sync", {"payload": payload}, timeout=SLOW)
    store.ack(out["ack"], out["synced_at"], payload.get("listens") if out.get("listens_ok") else None,
              payload.get("diary") if out.get("diary_ok") else None)
    counts = store.load_index(out["index"], out["synced_at"])
    if "diary" in out:                                  # an older PC app has no Diary
        from phone import diary
        diary.load(out["diary"], out.get("diary_days"))
        if "cd_notes" in out:
            diary.notes_sent(payload.get("cd_notes"))
            diary.load_notes(out["cd_notes"])
    lists = None
    if "lists" in out:                                  # an older PC app doesn't send them: the lists stay as they are
        lists = store.load_lists(out["lists"], sent_at)
        if not store.meta("lists_synced"):              # the first time: what arrives isn't news
            from phone import alerts
            if alerts.enabled():
                alerts.seen()
            with db._lock:
                con = store._con()
                store._set_meta(con, "lists_synced", out["synced_at"])
                con.commit()
    dropped = store.settle(out.get("reviewed") or [])
    return {"counts": out.get("counts"), "index": counts, "lists": lists, "dropped": dropped,
            "summary": store.summary()}


def pc_id(cd_id):
    with db._lock:
        row = store._con().execute("SELECT pc_id FROM pc_ids WHERE cd_id = ?", (int(cd_id),)).fetchone()
    return row[0] if row else None


_media = {"key": None, "until": 0.0}


def media_base():
    """Where the phone's <img>/<audio> load covers and audio from (a key the PC hands out for a few hours)."""
    if not _media["key"] or time.time() > _media["until"]:
        out = call("/mobile/media-key")
        _media.update(key=out["key"], until=time.time() + out.get("hours", 12) * 3600 - 600)
    return f"{_get('pc_url')}/mobile/m/{_media['key']}"
