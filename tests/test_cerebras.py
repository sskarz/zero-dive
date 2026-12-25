"""Cerebras, against a stand-in that refuses what its documentation does not list. No key and no internet."""
import dataclasses
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from zerodive import models
from zerodive.models import Model, ModelError, levels_of

FIELDS = {"model", "messages", "stream", "max_tokens", "max_completion_tokens", "reasoning_effort", "prompt_cache_key", "temperature", "top_p", "seed", "stop"}
EFFORTS = {"qwen-3.8-27b": {"none", "low", "medium", "high"}, "gpt-oss-120b": {"low", "medium", "high"}, "inkling-2-small": {"none", "minimal", "low", "medium", "high", "xhigh", "max"}}


class Server(BaseHTTPRequestHandler):
    asked, most_pictures = [], 10

    def log_message(self, *_):
        pass

    def _send(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _no(self, words, status=400):
        self._send(status, json.dumps({"message": words, "type": "invalid_request_error", "code": "wrong_api_format"}).encode())

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer test":
            return self._no("Wrong API Key", 401)
        self._send(200, json.dumps({"object": "list", "data": [{"id": n, "object": "model", "created": 0, "owned_by": "Cerebras"} for n in EFFORTS]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Server.asked.append(body)
        if self.headers.get("Authorization") != "Bearer test":
            return self._no("Wrong API Key", 401)
        if self.path != "/v1/chat/completions" or body["model"] not in EFFORTS:
            return self._no("Not found", 404)
        if extra := set(body) - FIELDS:
            return self._no(f"property '{extra.pop()}' is unsupported")
        if body.get("reasoning_effort", "low") not in EFFORTS[body["model"]]:
            return self._no("reasoning_effort: unsupported value")
        content = body["messages"][1]["content"]
        pictures = [x for x in content if x["type"] == "image_url"] if isinstance(content, list) else []
        if pictures and body["model"] == "gpt-oss-120b":
            return self._no("this model does not support image input")
        if len(pictures) > self.most_pictures:
            return self._no(f"too many images: at most {self.most_pictures}")
        if any(set(x["image_url"]) != {"url"} or not x["image_url"]["url"].startswith("data:image/jpeg;base64,") for x in pictures):
            return self._no("image_url is not valid")
        chunks = [{"choices": [{"index": 0, "delta": {"role": "assistant"}}]}]
        if body["reasoning_effort"] != "none":
            chunks.append({"choices": [{"index": 0, "delta": {"reasoning": "Let me see."}}]})
        chunks += [{"choices": [{"index": 0, "delta": {"content": x}}]} for x in ("click #1\n", 'done "Ok."')]
        chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 3000, "completion_tokens": 9, "total_tokens": 3009,
                       "prompt_tokens_details": {"cached_tokens": 2816}}, "time_info": {"queue_time": 0.001, "total_time": 0.02}})
        self._send(200, b"".join(b"data: " + json.dumps({"object": "chat.completion.chunk", **c}).encode() + b"\n\n" for c in chunks) + b"data: [DONE]\n\n", "text/event-stream")


@pytest.fixture
def cerebras(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setitem(models.PROVIDERS, "cerebras", dataclasses.replace(models.PROVIDERS["cerebras"], url=f"http://127.0.0.1:{server.server_port}/v1"))
    monkeypatch.setattr(models, "CONFIG", {"CEREBRAS_API_KEY": "test", "DEEPSEEK_API_KEY": "other"})
    monkeypatch.setattr(models, "CHOICE", {})
    Server.asked, Server.most_pictures = [], 10
    yield Server
    server.shutdown()


def test_it_is_the_first_choice_and_the_first_request_is_right(cerebras):
    m = Model()
    assert m.spec == "cerebras:qwen-3.8-27b" and m.vision and not m.room
    assert "".join(m.stream("system", "text")) == 'click #1\ndone "Ok."'
    assert len(cerebras.asked) == 1 and cerebras.asked[0]["reasoning_effort"] == "none"
    assert (m.timing.tokens_in, m.timing.tokens_cached, m.timing.tokens_out) == (3000, 2816, 9)


def test_a_model_that_always_thinks_does_so_briefly(cerebras):
    m = Model("cerebras:gpt-oss-120b")
    assert not m.vision and m.quick is None
    assert "".join(m.stream("system", "text", think=False)).startswith("click")
    assert len(cerebras.asked) == 1 and cerebras.asked[0]["reasoning_effort"] == "low" and cerebras.asked[0]["max_tokens"] == 5200


def test_efforts(cerebras):
    for name, takes in EFFORTS.items():
        assert set(levels_of("cerebras", name)) <= takes
    m = Model("cerebras", "high")
    list(m.stream("s", "t", think=False))
    list(m.stream("s", "t"))
    assert [b["reasoning_effort"] for b in cerebras.asked] == ["none", "high"]
    assert cerebras.asked[0]["prompt_cache_key"] == cerebras.asked[1]["prompt_cache_key"]


def test_the_free_trial_takes_two_pictures_and_is_asked_only_once(cerebras):
    cerebras.most_pictures = 2
    m = Model()
    old = [(f"Earlier screenshot {n}:", f"old{n}") for n in range(3)]
    list(m.stream("s", "t", "now", earlier=old))
    list(m.stream("s", "t", "now", earlier=old))
    shown = [[x["image_url"]["url"].rpartition(",")[2] for x in b["messages"][1]["content"] if x["type"] == "image_url"] for b in cerebras.asked]
    assert shown == [["old0", "old1", "old2", "now"], ["old2", "now"], ["old2", "now"]]
    assert m.vision


def test_the_list_and_a_wrong_key(cerebras):
    offers = models.list_models("cerebras")
    assert offers[0].id == "qwen-3.8-27b" and {o.id: o.vision for o in offers} == {"qwen-3.8-27b": True, "gpt-oss-120b": False, "inkling-2-small": True}
    models.CONFIG["CEREBRAS_API_KEY"] = "wrong"
    with pytest.raises(ModelError, match="did not accept the key"):
        models.list_models("cerebras")
    with pytest.raises(ModelError, match="Cerebras answered 401: Wrong API Key"):
        list(Model().stream("s", "t"))
