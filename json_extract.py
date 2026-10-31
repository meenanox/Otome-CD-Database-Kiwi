"""Robust JSON extraction for LLM replies.

Models wrap JSON in markdown fences or prose, reasoning models prepend
<think>…</think>, and translated speech with quotes ("Uu-chan") breaks string
escaping. ``loads_robust`` runs the whole repair chain and raises ValueError
(with a snippet) if nothing parses.
"""
import json
import re

_THINK_RE = re.compile(r"(?s)<think>.*?</think>")


def strip_reasoning(raw):
    return _THINK_RE.sub("", str(raw or "")).strip()


def strip_code_fence(payload):
    payload = (payload or "").strip()
    if payload.startswith("```"):
        payload = payload.strip("`")
        nl = payload.find("\n")
        if nl >= 0:
            payload = payload[nl + 1:]
    payload = payload.strip()
    if payload.startswith("json"):
        payload = payload[4:].strip()
    if payload.endswith("```"):
        payload = payload[:-3].strip()
    return payload.strip()


def escape_inner_quotes(payload):
    """Escape literal double quotes inside JSON strings. A quote inside a string
    only ends it when the next non-space character is a JSON delimiter;
    otherwise it's content. Already-valid JSON is left alone."""
    out, in_str, i, n = [], False, 0, len(payload)
    while i < n:
        c = payload[i]
        if not in_str:
            in_str = c == '"'
            out.append(c)
        elif c == "\\" and i + 1 < n:
            out.append(c + payload[i + 1])
            i += 2
            continue
        elif c == '"':
            j = i + 1
            while j < n and payload[j] in " \t\r\n":
                j += 1
            if j >= n or payload[j] in ",:}]":
                in_str = False
                out.append(c)
            else:
                out.append('\\"')
        else:
            out.append(c)
        i += 1
    return "".join(out)


def loads_robust(raw):
    payload = strip_code_fence(strip_reasoning(raw))
    for attempt in (payload, escape_inner_quotes(payload)):
        try:
            return json.loads(attempt)
        except ValueError:
            pass
    # prose around the JSON: try the outermost span, bracket type opening first
    spans = []
    for opener, closer in (("{", "}"), ("[", "]")):
        first, last = payload.find(opener), payload.rfind(closer)
        if first >= 0 and last > first:
            spans.append((first, payload[first:last + 1]))
    for _, candidate in sorted(spans):
        for attempt in (candidate, escape_inner_quotes(candidate)):
            try:
                return json.loads(attempt)
            except ValueError:
                continue
    raise ValueError(f"no parseable JSON in model response: {payload[:200]!r}")
