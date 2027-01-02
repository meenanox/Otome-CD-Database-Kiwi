"""Translation engines (web services and a local OpenAI-compatible LLM), with the network faked."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
import requests
from audio import translate as T


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status
        self.text = json.dumps(data)

    def json(self):
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


def fake(get=None, post=None):
    calls = []
    def g(url, **kw):
        calls.append(("GET", url, kw))
        return get(url, **kw)
    def p(url, **kw):
        calls.append(("POST", url, kw))
        return post(url, **kw)
    T.requests.get, T.requests.post = g, p
    return calls


REAL = (requests.get, requests.post)


def restore():
    T.requests.get, T.requests.post = REAL


def test_only_japanese_is_sent():
    calls = fake(get=lambda url, **kw: Resp([[["Prologue", "プロローグ"]]]))
    try:
        assert T.translate(["プロローグ", "Track 3", "", None], "google") == ["Prologue", "Track 3", "", None]
        assert len(calls) == 1
        assert T.translate(["Track 1"], "google") == ["Track 1"] and len(calls) == 1
    finally:
        restore()


def test_google_falls_back_when_rate_limited():
    def get(url, **kw):
        if "googleapis" in url:
            return Resp({}, 429)
        return Resp(["prologue", "invitation from an old friend"])
    calls = fake(get=get)
    try:
        assert T.translate(["プロローグ", "旧友の誘い"], "google") == ["Prologue", "Invitation from an old friend"]
        assert calls[-1][2]["params"]["q"] == ["プロローグ", "旧友の誘い"]
    finally:
        restore()


def test_auto_tries_mymemory_last():
    def get(url, **kw):
        if "mymemory" in url:
            return Resp({"responseStatus": 200, "responseData": {"translatedText": "Prologue"}})
        return Resp({}, 503)
    fake(get=get)
    try:
        assert T.translate(["プロローグ"], "auto") == ["Prologue"]
    finally:
        restore()


def test_mymemory_quota_is_an_error():
    fake(get=lambda url, **kw: Resp({"responseStatus": 429, "responseDetails": "QUOTA",
                                     "responseData": {"translatedText": "MYMEMORY WARNING: ..."}}))
    try:
        T.translate(["プロローグ"], "mymemory")
        assert False, "expected an error"
    except T.TranslateError as e:
        assert "QUOTA" in str(e)
    finally:
        restore()


def test_mymemory_chunks_long_text():
    text = "あ" * 300 + "。" + "い" * 300 + "。"
    parts = T._chunks(text)
    assert "".join(parts) == text and all(len(p) <= 450 for p in parts)


def test_deepl_needs_key_and_picks_free_host():
    try:
        T.translate(["プロローグ"], "deepl")
        assert False
    except T.TranslateError as e:
        assert "API key" in str(e)
    calls = fake(post=lambda url, **kw: Resp({"translations": [{"text": "Prologue"}]}))
    try:
        assert T.translate(["プロローグ"], "deepl", api_key="abc:fx") == ["Prologue"]
        assert calls[0][1] == "https://api-free.deepl.com/v2/translate"
        assert calls[0][2]["headers"]["Authorization"] == "DeepL-Auth-Key abc:fx"
    finally:
        restore()


def test_llm_models_and_address():
    assert T.clean_base("http://127.0.0.1:1234/") == "http://127.0.0.1:1234/v1"
    assert T.clean_base("http://127.0.0.1:1234/v1") == "http://127.0.0.1:1234/v1"
    for bad in ("", "file:///etc/passwd", "127.0.0.1:1234"):
        try:
            T.clean_base(bad)
            assert False, bad
        except T.TranslateError:
            pass
    fake(get=lambda url, **kw: Resp({"data": [{"id": "sugoi-14b"}, {"id": "nomic-embed-text"}]}))
    try:
        assert T.list_models("http://127.0.0.1:1234") == ["sugoi-14b"]
    finally:
        restore()


def test_suggested_model_prefers_a_translation_model():
    assert T.suggest_model(["qwen/qwen3-14b", "hy-mt2-7b", "sugoi-14b"]) == "hy-mt2-7b"
    assert T.suggest_model(["sugoi-14b", "qwen/qwen3-14b"]) == "qwen/qwen3-14b"
    assert T.suggest_model(["some-unknown-model"]) == "some-unknown-model"
    assert T.suggest_model([]) == ""


def test_narration_lines_are_numbered_within_the_batch_sent():
    sent = []
    def post(url, **kw):
        sent.append((kw["json"]["messages"][0]["content"], kw["json"]["messages"][1]["content"]))
        user = kw["json"]["messages"][1]["content"]
        last = user.split("\n")[-1]
        if "JSON array" in user:
            return Resp({"choices": [{"message": {"content": json.dumps(["E"] * len(json.loads(last)) or [], ensure_ascii=False)}}]})
        return Resp({"choices": [{"message": {"content": "E"}}]})
    fake(post=post)
    try:
        # line 2 isn't Japanese, so it's never sent: narration of line 3 becomes line 2 of the request
        out = T.translate(["あ", "(laughs)", "い"], "llm", base_url="http://x", model="m",
                          style="subtitles", narration=[1, 3])
        assert out == ["E", "(laughs)", "E"]
        assert "Line 1–2 of this batch are the narrator" in sent[0][0]
    finally:
        restore()


def test_subtitle_translation_turns_thinking_off():
    sent = []

    def post(url, **kw):
        sent.append(kw["json"])
        user = kw["json"]["messages"][1]["content"]
        if "JSON array" in user:
            reply = '["Hello", "Goodbye"]'
        else:
            reply = "Prologue"
        return Resp({"choices": [{"message": {"content": reply}}]})

    fake(post=post)
    try:
        assert T.translate(["こんにちは", "さようなら"], "llm", base_url="http://x", model="m",
                           style="subtitles") == ["Hello", "Goodbye"]
        assert sent[0]["reasoning_effort"] == "none"             # subtitles skip hidden thinking
        assert T.translate(["プロローグ"], "llm", base_url="http://x", model="m") == ["Prologue"]
        assert "reasoning_effort" not in sent[1]                  # metadata keeps the model default
    finally:
        restore()


def test_server_that_rejects_reasoning_gets_one_retry_without_it():
    sent = []

    def post(url, **kw):
        sent.append(kw["json"].copy())          # _chat removes the field in place before its retry
        if "reasoning_effort" in kw["json"]:
            return Resp({"error": {"message": "Unknown parameter: reasoning_effort"}}, 400)
        return Resp({"choices": [{"message": {"content": "Hello"}}]})

    fake(post=post)
    try:
        assert T.translate(["こんにちは"], "llm", base_url="http://x", model="m", style="subtitles") == ["Hello"]
        assert len(sent) == 2
        assert sent[0]["reasoning_effort"] == "none" and "reasoning_effort" not in sent[1]
    finally:
        restore()


def test_llm_batch_then_single_fallback():
    replies = []
    def post(url, **kw):
        user = kw["json"]["messages"][1]["content"]
        assert kw["json"]["model"] == "m"
        replies.append(user)
        if "JSON array" in user:
            return Resp({"choices": [{"message": {"content": '<think>hmm</think>["Prologue", "An Invitation from an Old Friend"]'}}]})
        return Resp({"choices": [{"message": {"content": '"Haruki moved to France."'}}]})
    fake(post=post)
    try:
        long = "フランスで暮らし始めたハルキ。" * 20
        out = T.translate(["プロローグ", "旧友の誘い", long], "llm", base_url="http://x:1234", model="m")
        assert out == ["Prologue", "An Invitation from an Old Friend", "Haruki moved to France."]
        assert len(replies) == 2                 # one batch for short lines, one for the long story
    finally:
        restore()


def test_llm_miscounted_batch_goes_one_by_one():
    n = {"calls": 0}
    def post(url, **kw):
        n["calls"] += 1
        user = kw["json"]["messages"][1]["content"]
        if "JSON array" in user:
            return Resp({"choices": [{"message": {"content": '["only one"]'}}]})
        return Resp({"choices": [{"message": {"content": user.split("\n", 1)[1] + "!"}}]})
    fake(post=post)
    try:
        assert T.translate(["あ", "い"], "llm", base_url="http://x", model="m") == ["あ!", "い!"]
        assert n["calls"] == 3
    finally:
        restore()


def test_llm_needs_model_and_server_errors_are_readable():
    try:
        T.translate(["あ"], "llm", base_url="http://x")
        assert False
    except T.TranslateError as e:
        assert "model" in str(e)
    fake(post=lambda url, **kw: Resp({"error": {"message": "Model not loaded"}}, 400))
    try:
        T.translate(["あ"], "llm", base_url="http://x", model="m")
        assert False
    except T.TranslateError as e:
        assert "Model not loaded" in str(e)
    finally:
        restore()


class HtmlError:
    """LM Studio's bare 500 page when the requested model was just unloaded (model swap)."""
    status_code = 500
    text = ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>Error</title>"
            "</head><body>\n<pre>Internal Server Error</pre>\n</body>\n</html>")

    def json(self):
        raise ValueError("not json")


def test_llm_retries_a_model_swap_and_reads_an_html_error_page():
    states = {"calls": 0}
    slept = []

    def post(url, **kw):
        states["calls"] += 1
        if states["calls"] == 1:
            return HtmlError()                               # model still swapping: 500 HTML page
        if states["calls"] == 2:
            return Resp({"error": "terminated"}, 400)        # the previous generation was cut off
        return Resp({"choices": [{"message": {"content": "Hello"}}]})

    real_sleep = T.time.sleep
    T.time.sleep = slept.append
    fake(post=post)
    try:
        assert T.translate(["こんにちは"], "llm", base_url="http://x", model="m") == ["Hello"]
        assert states["calls"] == 3
        assert slept == list(T.LLM_RETRY_DELAYS)
    finally:
        T.time.sleep = real_sleep
        restore()


def test_llm_gives_up_with_a_readable_error_instead_of_the_html_page():
    slept = []
    real_sleep = T.time.sleep
    T.time.sleep = slept.append
    fake(post=lambda url, **kw: HtmlError())
    try:
        try:
            T.translate(["こんにちは"], "llm", base_url="http://x", model="m")
            assert False
        except T.TranslateError as e:
            msg = str(e)
        assert "<html" not in msg and "<!DOCTYPE" not in msg
        assert "HTTP 500" in msg and "Internal Server Error" in msg
        assert len(slept) == len(T.LLM_RETRY_DELAYS)
    finally:
        T.time.sleep = real_sleep
        restore()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("OK")
