"""Glossary-mining check: is the English side a translation, or just the word's sound spelled out?

Asks the app's own mining prompt (catalogue step, and one script window) and then judges every rule it gets
back: a rule whose English side is the Japanese side's romaji reading (神隠し=Kamikakushi) translates nothing,
and a translator that obeys it writes "kamikakushi" into an English subtitle. Those are counted separately
from rules that do translate, so a prompt change can be judged by counting, not by eye.

    python tests/_bench_glossary.py meta model [model ...]
    python tests/_bench_glossary.py window model [model ...]
    python tests/_bench_glossary.py meta            # every model the server lists
"""
from __future__ import annotations

import json
import pathlib
import re
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
import requests  # noqa: E402

from core import db  # noqa: E402
from core import romaji  # noqa: E402
from audio import vocab  # noqa: E402

BASE = "http://127.0.0.1:1234/v1"
CD_ID = 1590


def sound(text):
    """'Oohashi Ken'ichirou' / 'Oohashi Kenichirou' / 'kamikakushi' → one comparable shape."""
    return re.sub(r"[^a-z]", "", str(text or "").lower())


def reading(term):
    """The term's romaji reading, or "" when the splitter isn't installed."""
    try:
        return romaji.title(term) or ""
    except Exception:  # noqa: BLE001 - a benchmark reports, never raises
        return ""


def judge(rules):
    """[(rule, verdict)] with verdict 'sound' when the English side spells the Japanese sound."""
    out = []
    for line in str(rules or "").splitlines():
        left, _, right = line.replace("＝", "=").partition("=")
        left, right = left.strip(), right.strip()
        if not left or not right:
            continue
        r = sound(reading(left))
        verdict = "sound" if r and sound(right) == r else "meaning"
        out.append((line, verdict, reading(left)))
    return out


def models():
    r = requests.get(BASE + "/models", timeout=10)
    return [m["id"] for m in r.json().get("data", []) if "whisper" not in m["id"] and "embed" not in m["id"]]


def ask(model, prompt, max_tokens=2500):
    r = requests.post(BASE + "/chat/completions", timeout=1800, json={
        "model": model, "temperature": 0.2, "max_tokens": max_tokens, "stream": False,
        "messages": [{"role": "system", "content": vocab.MINE_SYSTEM},
                     {"role": "user", "content": prompt}]})
    data = r.json()
    if "choices" not in data:
        raise RuntimeError(f"HTTP {r.status_code}: {json.dumps(data, ensure_ascii=False)[:400]}")
    c = data["choices"][0]
    return ((c["message"].get("content") or ""), c.get("finish_reason"), data.get("usage") or {})


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "meta"
    cd = db.get_cd(CD_ID)
    script = vocab._script(cd)
    if kind == "window":
        text = vocab._windows(script)[0]
        known = vocab.merge(vocab.get_global(), cd.get("glossary"))
        prompt = vocab._prompt(cd, known, cd.get("tone_notes") or "", text)
        print(f"[script window, {len(text)} chars of {len(script)}, {len(known.splitlines())} known rules]")
    else:
        prompt = vocab._prompt(cd, "", "", None)
    print(f"[prompt: {len(prompt)} chars]")
    for model in (sys.argv[2:] or models()):
        t0 = time.time()
        try:
            body, finish, usage = ask(model, prompt)
        except Exception as e:  # noqa: BLE001
            print(f"\n### {model}: FAILED {type(e).__name__}: {e}")
            continue
        secs = time.time() - t0
        parsed = vocab._parse_reply(body)
        kept = parsed["glossary"]
        if kind == "window":        # what the app keeps: terms that come back in the whole script, and no sounds
            kept = vocab.recurring(kept, script, keep=vocab.names_of(cd))
            kept, spelled = vocab.sound_only(kept, cd)
            if spelled:
                print(f"    dropped as sound-only: {spelled}")
        judged = judge(kept)
        bad = [j for j in judged if j[1] == "sound"]
        print(f"\n### {model}  ({secs:.1f}s, finish={finish}, {usage.get('completion_tokens')} out, "
              f"{len(parsed['glossary'].splitlines())} raw → {len(judged)} kept rules)")
        print(f"    sound (romaji, translates nothing): {len(bad)}   meaning: {len(judged) - len(bad)}")
        for line, verdict, read in judged:
            print(f"    {'!!' if verdict == 'sound' else '  '} {line}" + (f"   [{read}]" if verdict == "sound" else ""))
        if not judged:
            print("    (no rules)")


if __name__ == "__main__":
    main()
