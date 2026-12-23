import httpx
import pytest

from jdtrix.store import iso, now

ERR = lambda code, status=400, **h: httpx.Response(status, json={"error": {"message": "no", "code": code}}, headers=h)


def test_facebook_shapes(kit):
    kit.ready()
    t, one, many = kit.post([kit.fb]), kit.post([kit.fb], kit.images()), kit.post([kit.fb], kit.images(3))
    kit.engine.run_once()
    assert [kit.d(p)["status"] for p in (t, one, many)] == ["published"] * 3
    assert len(kit.net.sent("/P1/feed")) == 2 and len(kit.net.sent("/P1/photos")) == 4
    assert kit.net.sent("/P1/feed")[1][2].count(b"attached_media") == 3
    assert kit.d(t)["url"] == "https://www.facebook.com/P1/posts/1"


def test_instagram_carousel_and_video(kit):
    kit.ready()
    c = kit.post([kit.ig], kit.images(3))
    v = kit.http.post("/api/media", content=b"\0\0\0\x18ftypmp42" + b"\0" * 50, headers={"Content-Type": "video/mp4"}).json()["id"]
    r = kit.post([kit.ig], [v])
    kit.engine.run_once()
    assert kit.d(c)["status"] == kit.d(r)["status"] == "published", (kit.d(c), kit.d(r))
    assert b"CAROUSEL" in kit.net.sent("/I1/media")[3][2] and b"REELS" in kit.net.sent("/I1/media")[4][2]
    assert all(b"false" in p[2] for p in kit.net.sent("/P1/photos"))      # helper photos stay unpublished
    assert len(kit.net.sent("media_publish")) == 2


def test_practice_and_pause_send_nothing(kit):
    kit.ready(live=False)
    p = kit.post([kit.fb])
    kit.store.set("paused", True); kit.engine.run_once()
    assert kit.d(p)["status"] == "queued"
    kit.store.set("paused", False); kit.engine.run_once()
    assert kit.d(p)["status"] == "simulated" and not kit.net.calls


def test_sample_accounts_never_publish(kit):
    assert kit.http.post("/api/sample").status_code == 200
    kit.store.set("practice", False); kit.age(minutes=1); kit.engine.run_once()
    assert {d["status"] for d in kit.store.all("SELECT status FROM deliveries")} == {"simulated"} and not kit.net.calls


@pytest.mark.parametrize("found", [True, False])
def test_timeout_is_looked_up_not_resent(kit, found):
    kit.ready(); p = kit.post([kit.fb]); kit.net.fail["/feed"] = httpx.ReadTimeout("x")
    kit.engine.run_once(); assert kit.d(p)["status"] == "unsure"
    kit.engine.run_once(); assert kit.d(p)["status"] == "unsure"      # too early to look
    if found:
        kit.net.listed = [{"id": "77", "message": "Hello", "created_time": iso(now()).replace("Z", "+0000"), "permalink_url": "https://www.facebook.com/77"}]
    kit.age(minutes=3); kit.engine.run_once(); kit.engine.run_once()
    assert kit.d(p)["status"] == ("published" if found else "failed") and len(kit.net.sent("/feed")) == 1


def test_crash_while_sending_is_not_resent(kit):
    kit.ready(); p = kit.post([kit.fb])
    kit.store.run("UPDATE deliveries SET status='publishing', started_at=?", iso(now()))
    kit.engine.start(); kit.engine.stop(); kit.engine.thread.join(10)
    assert kit.d(p)["status"] == "unsure" and not kit.net.sent("/feed")


def test_connection_failure_retries_then_gives_up(kit):
    kit.ready(); p = kit.post([kit.fb])
    for i in range(3):
        kit.net.fail["/feed"] = httpx.ConnectError("x"); kit.age(minutes=1); kit.engine.run_once()
        assert kit.d(p)["status"] == ("queued" if i < 2 else "failed")


def test_early_instagram_step_retries_safely(kit):
    kit.ready(); p = kit.post([kit.ig], kit.images()); kit.net.fail["/photos"] = httpx.ReadTimeout("x")
    kit.engine.run_once(); assert kit.d(p)["status"] == "queued"
    kit.age(minutes=1); kit.engine.run_once()
    assert kit.d(p)["status"] == "published" and len(kit.net.sent("media_publish")) == 1


def test_refusals(kit):
    kit.ready()
    a = kit.post([kit.fb]); kit.net.fail["/feed"] = ERR(100); kit.engine.run_once()
    b = kit.post([kit.fb]); kit.net.fail["/feed"] = ERR(4, 400, **{"retry-after": "600"}); kit.engine.run_once()
    assert kit.d(a)["status"] == "failed" and kit.d(b)["status"] == "queued" and kit.d(b)["due_at"] > iso(now())
    c = kit.post([kit.fb]); kit.net.fail["/feed"] = ERR(190); kit.engine.run_once()
    assert kit.d(c)["status"] == "failed" and kit.store.one("SELECT status FROM channels WHERE id=?", kit.fb)["status"] == "lost"


def test_missed_is_not_sent_late(kit):
    kit.ready(); p = kit.post([kit.fb]); kit.age(hours=3); kit.engine.run_once()
    assert kit.d(p)["status"] == "missed" and not kit.net.sent("/feed")
    assert kit.http.post(f"/api/deliveries/{kit.d(p)['id']}/retry").status_code == 200
    kit.engine.run_once(); assert kit.d(p)["status"] == "published"


def test_one_account_failing_does_not_resend_the_other(kit):
    kit.ready(); p = kit.post([kit.fb, kit.ig], kit.images()); kit.net.fail["media_publish"] = ERR(100); kit.engine.run_once()
    assert kit.d(p, kit.fb)["status"] == "published" and kit.d(p, kit.ig)["status"] == "failed"
    kit.http.post(f"/api/deliveries/{kit.d(p, kit.ig)['id']}/retry"); n = len(kit.net.sent("/P1/photos")); kit.engine.run_once()
    assert kit.d(p, kit.ig)["status"] == "published" and len(kit.net.sent("/P1/photos")) == n + 1      # the helper photo only
    assert kit.http.post(f"/api/deliveries/{kit.d(p, kit.fb)['id']}/retry").status_code == 409


def test_upload_address_is_checked_before_the_token_is_sent(kit):
    kit.ready()
    v = kit.http.post("/api/media", content=b"\0\0\0\x18ftypmp42", headers={"Content-Type": "video/mp4"}).json()["id"]
    p = kit.post([kit.ig], [v]); kit.net.fail["/I1/media"] = httpx.Response(200, json={"id": "9", "uri": "https://evil.example/"})
    kit.engine.run_once()
    assert kit.d(p)["status"] == "failed" and not any(c[3].url.host == "evil.example" for c in kit.net.calls)
