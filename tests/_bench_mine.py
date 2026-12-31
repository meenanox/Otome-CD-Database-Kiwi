"""Mining benchmark: what each LM Studio model makes of the app's real mining prompt.

Prints the raw reply's length and finish_reason, the parsed counts, and the rules themselves, for the catalogue
step and one script window of a real CD. Throwaway harness.

    python tests/_bench_mine.py meta model [model ...]
    python tests/_bench_mine.py window model [model ...]
"""
from __future__ import annotations

import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
import requests  # noqa: E402

from core import db  # noqa: E402
from audio import vocab  # noqa: E402

BASE = "http://127.0.0.1:1234/v1"
CD_ID = 1590


def ask(model, prompt, max_tokens):
    r = requests.post(BASE + "/chat/completions", timeout=1800, json={
        "model": model, "temperature": 0.2, "max_tokens": max_tokens, "stream": False,
        "messages": [{"role": "system", "content": vocab.MINE_SYSTEM},
                     {"role": "user", "content": prompt}]})
    data = r.json()
    if "choices" not in data:
        raise RuntimeError(f"HTTP {r.status_code}: {json.dumps(data, ensure_ascii=False)[:400]}")
    choice = data["choices"][0]
    return {"content": choice["message"].get("content") or "",
            "reasoning": (choice["message"].get("reasoning_content") or "")[:0],
            "finish": choice.get("finish_reason"), "usage": data.get("usage") or {}}


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "meta"
    models = sys.argv[2:] or ["qwen/qwen3-14b"]
    cd = db.get_cd(CD_ID)
    if kind == "window":
        script = vocab._script(cd)
        windows = vocab._windows(script)
        text = windows[0]
        known = vocab.merge(vocab.get_global(), cd.get("glossary"))     # what a real run already has when window 1 runs
        prompt = vocab._prompt(cd, known, cd.get("tone_notes") or "", text)
        print(f"[script window 1/{len(windows)}, {len(text)} chars, {len(known.splitlines())} known rules]")
    else:
        prompt = vocab._prompt(cd, "", "", None)
    for model in models:
        t0 = time.time()
        try:
            got = ask(model, prompt, 1500)          # the app's current max_tokens
        except Exception as e:                      # noqa: BLE001 - a benchmark reports, never raises
            print(f"\n### {model}: HTTP FAILED {type(e).__name__}: {e}")
            continue
        secs = time.time() - t0
        body = got["content"]
        parsed = vocab._parse_reply(body)
        rules, tone = parsed["glossary"], parsed["tone"]
        print(f"\n### {model}  ({secs:.1f}s, finish={got['finish']}, usage={got['usage']})")
        print(f"raw reply: {len(body)} chars")
        print(f"glossary rules: {len(rules.splitlines()) if rules else 0}")
        print(rules or "  (none)")
        print(f"tone lines: {len(tone.splitlines()) if tone else 0}")
        print(tone[:1200])
        if not rules:
            print("--- raw head ---")
            print(body[:800])


if __name__ == "__main__":
    main()
