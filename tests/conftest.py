import json
from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from jdtrix.api import create_app
from jdtrix.engine import Engine
from jdtrix.meta import Meta
from jdtrix.store import MemoryVault, Store, iso, now


class FakeMeta:
    """Stands in for Meta's servers. `fail` maps part of an address to a response or an exception (used once)."""

    def __init__(self):
        self.calls, self.fail, self.listed, self.n = [], {}, [], 0
        self.pages = [{"id": "P1", "name": "Page", "access_token": "TOKEN-P1", "tasks": ["CREATE_CONTENT"],
                       "instagram_business_account": {"id": "I1", "username": "insta"}}]

    def __call__(self, r: httpx.Request) -> httpx.Response:
        body = r.read()
        path = r.url.path.removeprefix("/v27.0")
        self.calls.append((r.method, path, body, r))
        for k in list(self.fail):
            if k in path and r.method == "POST":
                f = self.fail.pop(k)
                if isinstance(f, Exception):
                    raise f
                return f
        if path == "/oauth/access_token":
            return httpx.Response(200, json={"access_token": "USER"})
        if path == "/me/accounts":
            return httpx.Response(200, json={"data": self.pages})
        if r.method == "GET" and path.endswith(("/posts", "/videos", "/media")):
            return httpx.Response(200, json={"data": self.listed if path.endswith(("/posts", "/media")) else []})
        if r.method == "GET":
            return httpx.Response(200, json={"data": [], "status_code": "FINISHED", "images": [{"width": 1080, "source": "https://cdn/x.jpg"}],
                                             "permalink_url": "/P1/posts/1", "permalink": "https://www.instagram.com/p/x/", "name": "Page", "username": "insta"})
        self.n += 1
        return httpx.Response(200, json={"id": f"id{self.n}", "uri": "https://rupload.facebook.com/ig-api-upload/1"})

    def sent(self, end):
        return [c for c in self.calls if c[0] == "POST" and c[1].endswith(end)]


class Kit:
    def __init__(self, tmp):
        self.net, self.store, self.vault = FakeMeta(), Store(tmp), MemoryVault()
        self.meta = Meta(self.store, self.vault, "https://localhost:8421/oauth/callback", httpx.MockTransport(self.net), sleep=lambda s: None)
        self.engine = Engine(self.store, self.meta)
        self.http = TestClient(create_app(self.store, self.vault, self.meta, self.engine, {"127.0.0.1:8420"}),
                               base_url="http://127.0.0.1:8420", headers={"X-Jdtrix": "1"})
        self.vault.put("meta_app_secret", "SECRET")
        self.store.set("meta_app_id", "123456")

    def login(self):
        url = self.meta.login_url()
        return self.meta.finish(parse_qs(url.split("?")[1])["state"][0], "CODE")

    def ready(self, live=True):
        self.login()
        self.brand = self.http.post("/api/brands", json={"name": "Shop"}).json()["id"]
        for c in self.store.all("SELECT id FROM channels"):
            assert self.http.put(f"/api/channels/{c['id']}/brand", json={"brand_id": self.brand}).status_code == 200
        self.fb, self.ig = (self.store.one("SELECT id FROM channels WHERE kind=?", k)["id"] for k in ("facebook", "instagram"))
        self.store.set("practice", not live)
        self.net.calls.clear()

    def images(self, n=1):
        r = self.http.post("/api/design", json={"brand_id": self.brand, "headline": "Hi", "cta": "Go" if n > 1 else "",
                                                "points": [{"title": f"T{i}"} for i in range(n - 2)]})
        return [m["id"] for m in r.json()][:n]

    def post(self, channels, media=(), action="now", **kw):
        r = self.http.post("/api/posts", json={"brand_id": self.brand, "caption": "Hello", "channels": channels, "media": list(media), "action": action, **kw})
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def d(self, post, channel=None):
        rows = self.store.all("SELECT * FROM deliveries WHERE post_id=?", post)
        return next(r for r in rows if channel in (None, r["channel_id"]))

    def age(self, **delta):
        self.store.run("UPDATE deliveries SET due_at=?, started_at=CASE WHEN started_at IS NULL THEN NULL ELSE ? END", *[iso(now() - timedelta(**delta))] * 2)


@pytest.fixture
def kit(tmp_path):
    k = Kit(tmp_path)
    yield k
    k.store.conn.close()
