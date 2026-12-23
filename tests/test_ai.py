import json

import httpx
import pytest
from fastapi.testclient import TestClient

from jdtrix.ai import AIError, BadAnswer, Writer, clean
from jdtrix.api import create_app

GOOD = {"headline": "Warm soup today \U0001F372", "subtitle": "From noon", "points": [{"title": "One", "text": "Two"}], "cta": "Visit us", "caption": "नमस्ते! Come in.", "hashtags": ["#soup", "winter soup", "#soup"]}
MODELS = [{"name": "big:20b", "size": 9, "capabilities": ["completion"]}, {"name": "codellama:latest", "size": 1}, {"name": "small:3b", "size": 2},
          {"name": "huge:cloud", "size": 0}, {"name": "far:1b", "size": 0, "remote_host": "https://ollama.com"}, {"name": "nomic-embed-text", "size": 1, "capabilities": ["embedding"]}]


class Ollama:
    def __init__(self, *answers): self.answers, self.asked, self.down = list(answers), [], False

    def __call__(self, r):
        if self.down: raise httpx.ConnectError("x")
        assert r.url.host == "127.0.0.1"
        if r.url.path == "/api/tags": return httpx.Response(200, json={"models": MODELS})
        self.asked.append(json.loads(r.read())); a = self.answers.pop(0)
        if isinstance(a, httpx.Response): return a
        a = a if isinstance(a, str) else json.dumps(a)
        return httpx.Response(200, text="\n".join(json.dumps({"message": {"thinking": "hmm", "content": c}}) for c in (a[:20], a[20:])))


@pytest.fixture
def make(kit):
    def build(*answers):
        o = Ollama(*answers)
        c = TestClient(create_app(kit.store, kit.vault, kit.meta, kit.engine, {"127.0.0.1:8420"}, Writer(httpx.MockTransport(o))), base_url="http://127.0.0.1:8420", headers={"X-Jdtrix": "1"})
        b = c.post("/api/brands", json={"name": "Shop", "hashtags": "#shop #soup"}).json()["id"]
        return o, c, {"brand_id": b, "model": "small:3b", "topic": "Soup", "slides": 1}
    return build


def test_writes_and_remembers_the_model(make):
    o, c, q = make(GOOD); assert [m["name"] for m in c.get("/api/ai").json()["models"]] == ["small:3b", "big:20b", "codellama:latest"]
    d = c.post("/api/ai/write", json={**q, "model": "big:20b"}).json()
    assert d["headline"] == "Warm soup today" and d["caption"].startswith("नमस्ते") and d["hashtags"] == "#shop #soup #wintersoup"
    assert c.get("/api/ai").json()["model"] == "big:20b" and "Never invent" in o.asked[0]["messages"][0]["content"]
    assert c.post("/api/design/preview", json={"brand_id": q["brand_id"], **{k: d[k] for k in ("headline", "subtitle", "points", "cta")}}).status_code == 200


def test_bad_answer_is_asked_again_once(make):
    o, c, q = make("sorry", GOOD); assert c.post("/api/ai/write", json=q).status_code == 200 and len(o.asked) == 2
    o, c, q = make("sorry", "{}"); assert c.post("/api/ai/write", json=q).status_code == 400 and len(o.asked) == 2


def test_problems_are_explained(make):
    o, c, q = make(httpx.Response(500, json={"error": "out of memory"})); assert "out of memory" in c.post("/api/ai/write", json=q).json()["detail"]
    for m in ("huge:cloud", "far:1b", "unknown"): assert c.post("/api/ai/write", json={**q, "model": m}).status_code == 400
    assert len(o.asked) == 1      # nothing was sent to a cloud or unknown model
    o.down = True; assert c.get("/api/ai").json() == {"running": False, "models": [], "model": ""}
    assert "not running" in c.post("/api/ai/write", json=q).json()["detail"]


def test_cancel_and_one_at_a_time():
    w = Writer(httpx.MockTransport(Ollama(GOOD, GOOD))); brand = {"name": "S", "tagline": "", "website": ""}
    real = w._ask; w._ask = lambda *a: (w.cancel(), real(*a))[1]
    with pytest.raises(AIError, match="Cancelled"): w.write("small:3b", brand, "x", "Friendly", 1, "English")
    w._ask = real; assert w.write("small:3b", brand, "x", "Friendly", 1, "English")["cta"] == "Visit us"
    w._busy.acquire(); w.patience = 0.1
    with pytest.raises(AIError, match="still busy"): w.write("small:3b", brand, "x", "Friendly", 1, "English")


def test_new_request_replaces_an_abandoned_one():
    import threading
    w, started, seen = Writer(httpx.MockTransport(Ollama(GOOD))), threading.Event(), []; brand = {"name": "S", "tagline": "", "website": ""}; real = w._ask

    def stuck(*a):
        started.set(); assert w._stop.wait(5); raise AIError("Cancelled.")

    def first():
        try: w.write("small:3b", brand, "old", "Friendly", 1, "English")
        except AIError as exc: seen.append(str(exc))
    w._ask = stuck; t = threading.Thread(target=first); t.start(); assert started.wait(5); w._ask = real
    assert w.write("small:3b", brand, "new", "Friendly", 1, "English")["cta"] == "Visit us"; t.join(5); assert seen == ["Cancelled."]


@pytest.mark.parametrize("change", [{"headline": "नमस्ते"}, {"headline": ""}, {"caption": ""}, {"points": []}, {"points": [{"text": "x"}]}, {"caption": "a" * 1900}, {"cta": "a" * 90}, {"points": "x"}])
def test_unusable_answers_are_refused(change):
    with pytest.raises(BadAnswer): clean(json.dumps({**GOOD, **change}), 1)
