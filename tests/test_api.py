import io
import logging
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from jdtrix import design
from jdtrix.api import callback_app
from jdtrix.meta import MetaError
from jdtrix.store import iso, now

LATER = lambda **k: iso(now() + timedelta(**(k or {"days": 1})))


def png(w, h):
    b = io.BytesIO(); Image.new("RGB", (w, h), "red").save(b, "PNG"); return b.getvalue()


def test_only_this_computers_page_can_send_commands(kit):
    c = kit.http
    assert c.get("/api/state", headers={"Host": "evil.example"}).status_code == 421
    assert c.post("/api/sample", headers={"X-Jdtrix": ""}).status_code == 403
    assert c.post("/api/sample", headers={"Origin": "http://evil.example"}).status_code == 403
    assert "script-src" not in c.get("/").headers["content-security-policy"] and "default-src 'self'" in c.get("/").headers["content-security-policy"]


def test_secrets_never_reach_the_page_or_database(kit, caplog):
    caplog.set_level(logging.DEBUG); kit.ready()
    text = kit.http.get("/api/state").text + "\n".join(kit.store.conn.iterdump())
    assert "TOKEN-P1" not in text and "SECRET" not in text
    assert "hidden" in str(MetaError("x access_token=abc&y=1")) and "abc" not in str(MetaError("x access_token=abc&y=1"))


def test_sign_in_state_is_single_use(kit):
    with pytest.raises(MetaError): kit.meta.finish("made-up", "CODE")
    url = kit.meta.login_url(); state = url.split("state=")[1].split("&")[0]
    back = TestClient(callback_app(kit.meta))
    assert "connected" in back.get("/oauth/callback", params={"state": state, "code": "C"}).text
    assert "expired" in back.get("/oauth/callback", params={"state": state, "code": "C"}).text
    assert back.get("/api/state").status_code == 404
    assert "<script>" not in back.get("/oauth/callback", params={"error": "<script>"}).text


def test_account_left_out_of_a_new_sign_in_is_flagged_then_restored(kit):
    kit.ready(); saved = kit.net.pages
    kit.net.pages = [{**saved[0], "instagram_business_account": None}]
    assert kit.login()["lost"] == ["@insta"]
    assert kit.http.post("/api/posts", json={"brand_id": kit.brand, "caption": "x", "channels": [kit.ig], "media": kit.images(), "action": "now"}).status_code == 400
    kit.net.pages = saved; kit.login()
    c = kit.store.one("SELECT * FROM channels WHERE id=?", kit.ig); assert c["status"] == "connected" and c["brand_id"] == kit.brand


def test_disconnect_forgets_tokens(kit):
    kit.ready(); kit.http.post("/api/meta/disconnect"); assert kit.vault.get("page/P1") is None


def test_sent_posts_cannot_be_edited(kit):
    kit.ready(); m = kit.images(); p = kit.post([kit.fb], m); body = {"brand_id": kit.brand, "caption": "New", "channels": [kit.fb], "media": m, "action": "draft"}
    kit.engine.run_once(); assert kit.http.put(f"/api/posts/{p}", json=body).status_code == 409
    assert kit.store.one("SELECT caption FROM posts WHERE id=?", p)["caption"] == "Hello" and kit.store.one("SELECT post_id FROM media WHERE id=?", m[0])["post_id"] == p
    q = kit.http.post(f"/api/posts/{p}/duplicate").json()["id"]; assert not kit.store.all("SELECT * FROM deliveries WHERE post_id=?", q)
    assert kit.http.delete(f"/api/posts/{p}").status_code == 200
    copy = kit.store.one("SELECT file FROM media WHERE post_id=?", q)["file"]; assert (kit.store.media / copy).exists()


def test_schedule_edit_move_delete(kit):
    kit.ready(); m = kit.images(); p = kit.post([kit.fb], m, "schedule", at=LATER())
    kit.engine.run_once(); assert kit.d(p)["status"] == "queued"
    t = LATER(days=3); assert kit.http.post(f"/api/posts/{p}/move", json={"value": t}).status_code == 200 and kit.d(p)["due_at"] == t
    assert kit.http.post(f"/api/posts/{p}/move", json={"value": LATER(days=-1)}).status_code == 400
    kit.http.put(f"/api/posts/{p}", json={"brand_id": kit.brand, "caption": "x", "channels": [], "media": m, "action": "draft"})
    assert not kit.store.all("SELECT * FROM deliveries"); f = kit.store.media / kit.store.one("SELECT file FROM media")["file"]
    kit.http.delete(f"/api/posts/{p}"); assert not f.exists()


@pytest.mark.parametrize("bad", [{"at": None}, {"at": "2020-01-01T00:00:00Z"}, {"at": "soon"}, {"caption": "", "at": LATER()}, {"channels": [], "at": LATER()}, {"caption": "a" * 2300, "ig": 1, "at": LATER()}, {"caption": "#a " * 31, "ig": 1, "at": LATER()}])
def test_bad_posts_are_refused_and_leave_nothing(kit, bad):
    kit.ready(); bad = dict(bad); ig = bad.pop("ig", 0)
    r = kit.http.post("/api/posts", json={"brand_id": kit.brand, "caption": "x", "channels": [kit.ig if ig else kit.fb], "media": kit.images() if ig else [], "action": "schedule", **bad})
    assert r.status_code == 400 and not kit.store.all("SELECT * FROM posts")


def test_uploads(kit):
    kit.ready(); c = kit.http
    tall = c.post("/api/media", content=png(400, 1200), headers={"Content-Type": "image/png"}).json()
    q = {"brand_id": kit.brand, "caption": "x", "channels": [kit.ig], "media": [tall["id"]]}
    assert "too tall" in c.post("/api/posts/check", json=q).json()[0]
    fit = c.post(f"/api/media/{tall['id']}/fit").json(); assert c.post("/api/posts/check", json={**q, "media": [fit["id"]]}).json() == []
    for data, kind in ((b"<svg/>", "image/svg+xml"), (b"GIF89a", "image/gif"), (b"not a video at all", "video/mp4"), (b"", "video/mp4")):
        assert c.post("/api/media", content=data, headers={"Content-Type": kind}).status_code == 400
    assert not list(kit.store.media.glob("*.part")); assert c.get("/files/media/..%2F..%2Fjdtrix.db").status_code in (404, 422)


def test_images_are_never_served_from_an_old_copy(kit):
    kit.ready(); assert kit.http.get(f"/files/media/{kit.images()[0]}").headers["cache-control"] == "no-store"


def test_backup_and_missing_files(kit):
    import zipfile
    kit.ready(); kit.images(); z = zipfile.ZipFile(io.BytesIO(kit.http.get("/api/backup").content))
    assert "jdtrix.db" in z.namelist() and len(z.namelist()) == 2 and kit.http.get("/files/media/999").status_code == 404


def spec(**k): return design.Spec(**{"brand": "Fern", "primary": "#1F4D3A", "accent": "#F0B54A", "headline": "Hello there", **k})


@pytest.mark.parametrize("style", design.STYLES)
@pytest.mark.parametrize("size", design.SIZES)
@pytest.mark.parametrize("colors", [("#FFFFFF", "#FFFF00"), ("#000000", "#111111"), ("#808080", "#7F7F7F")])
def test_every_design_renders_and_stays_readable(style, size, colors):
    s = spec(style=style, size=size, primary=colors[0], accent=colors[1], points=[{"title": "One", "text": "Two"}], cta="Go")
    ims = design.render(s); assert len(ims) == 3 and all(i.size == design.SIZES[size] for i in ims)
    p = design._palette(s); assert min(design.contrast(p[k], p["bg"]) for k in ("ink", "soft", "accent")) >= 4.5


@pytest.mark.parametrize("k", [{"headline": "word " * 200}, {"headline": "x" * 90}, {"headline": "नमस्ते"}, {"headline": " "}, {"points": [{"title": "t"}] * 9}])
def test_text_is_never_cut_off(k):
    with pytest.raises(design.DesignError): design.render(spec(**k))
