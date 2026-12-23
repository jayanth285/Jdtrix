"""Local web API and interface. It listens on this computer only."""
from __future__ import annotations

import io
import json
import re
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

from . import __version__, design
from .ai import TONES, AIError, Writer
from .engine import LOCKED, Engine
from .meta import Meta, MetaError, full_text, problems
from .store import Store, Vault, VaultError, iso, now, parse

WEB = Path(__file__).parent / "web"
IMAGE_MAX, VIDEO_MAX = 30_000_000, 300_000_000
Image.MAX_IMAGE_PIXELS = 80_000_000
CSP = ("default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
COLOR = r"^#[0-9a-fA-F]{6}$"


class BrandIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    tagline: str = Field("", max_length=120)
    website: str = Field("", max_length=200)
    primary_color: str = Field("#14532D", pattern=COLOR)
    accent_color: str = Field("#F2B84B", pattern=COLOR)
    hashtags: str = Field("", max_length=500)
    post_time: str = Field("18:00", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class PostIn(BaseModel):
    brand_id: int
    title: str = Field("", max_length=120)
    caption: str = Field("", max_length=60000)
    hashtags: str = Field("", max_length=2000)
    media: list[int] = Field([], max_length=20)
    channels: list[int] = Field([], max_length=50)
    action: str = Field("draft", pattern="^(draft|schedule|now)$")
    at: str | None = None


class DesignIn(BaseModel):
    brand_id: int
    headline: str = Field("", max_length=200)
    subtitle: str = Field("", max_length=240)
    points: list[dict[str, str]] = Field([], max_length=8)
    cta: str = Field("", max_length=80)
    style: str = "bold"
    size: str = "portrait"


class AppIn(BaseModel):
    app_id: str = Field(pattern=r"^\d{5,25}$")
    app_secret: str = Field("", max_length=100)
    config_id: str = Field("", pattern=r"^\d{0,25}$")


class SettingsIn(BaseModel):
    practice: bool | None = None
    paused: bool | None = None
    late_minutes: int | None = Field(None, ge=5, le=1440)


class WriteIn(BaseModel):
    brand_id: int
    model: str = Field(min_length=1, max_length=200)
    topic: str = Field(min_length=3, max_length=1000)
    tone: str = Field(TONES[0], max_length=30)
    slides: int = Field(0, ge=0, le=6)
    language: str = Field("English", min_length=2, max_length=40)


class Text(BaseModel):
    value: str = Field(max_length=4000)


class BrandRef(BaseModel):
    brand_id: int | None = None


class Resolve(BaseModel):
    posted: bool


def bad(message: str, code: int = 400) -> HTTPException:
    return HTTPException(code, message)


def callback_app(meta: Meta) -> FastAPI:
    """The https address Facebook returns to. It exposes nothing except this one page."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, telemetry={"auto_configure": False})

    @app.get("/oauth/callback", response_class=HTMLResponse)
    def back(state: str = "", code: str = "", error: str = ""):
        import html
        try:
            if error:
                raise MetaError("Sign-in was cancelled on Facebook.")
            r = meta.finish(state, code)
            head, text = "You’re connected", f"{r['connected']} account(s) are ready."
            if r["lost"]:
                head, text = "Some accounts lost access", "Not ticked this time: " + ", ".join(r["lost"]) + ". Connect again and tick every account."
        except (MetaError, VaultError) as exc:
            head, text = "Not connected", str(exc)
        return HTMLResponse(f"""<!doctype html><meta charset=utf-8><title>Jdtrix</title><style>body{{font:16px/1.6 system-ui;display:grid;
place-items:center;height:90vh;margin:0;background:#f6f6f3;color:#17201c}}main{{background:#fff;padding:40px 48px;border-radius:16px;
border:1px solid #e3e4de;max-width:440px}}h1{{font-size:22px;margin:0 0 8px}}</style><main><h1>{html.escape(head)}</h1>
<p>{html.escape(text)}</p><p>You can close this tab and go back to Jdtrix.</p></main>""",
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    return app


def create_app(store: Store, vault: Vault, meta: Meta, engine: Engine, hosts: set[str], writer: Writer | None = None) -> FastAPI:
    writer = writer or Writer()
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, telemetry={"auto_configure": False})

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Host check stops DNS rebinding; the custom header stops other websites from sending commands
        if request.headers.get("host") not in hosts:
            return JSONResponse({"detail": "Open Jdtrix at its local address."}, 421)
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if request.headers.get("x-jdtrix") != "1" or (origin and origin.removeprefix("http://") not in hosts):
                return JSONResponse({"detail": "Request refused."}, 403)
        r = await call_next(request)
        r.headers.update({"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                          "Cross-Origin-Resource-Policy": "same-origin"})
        r.headers.setdefault("Cache-Control", "no-cache")
        return r

    @app.exception_handler(MetaError)
    @app.exception_handler(VaultError)
    @app.exception_handler(AIError)
    @app.exception_handler(design.DesignError)
    async def known(_, exc):
        return JSONResponse({"detail": str(exc)}, 400)

    @app.exception_handler(httpx.HTTPError)
    async def offline(_, exc):
        return JSONResponse({"detail": "Could not reach Meta. Check your internet connection."}, 502)

    def need(table: str, id_: int) -> dict:
        assert table in ("brands", "posts", "channels", "media", "deliveries")
        row = store.one(f"SELECT * FROM {table} WHERE id=?", id_)
        if not row:
            raise bad("Not found", 404)
        return row

    # ---------------------------------------------------------------- overview
    def post_view(p: dict, deliveries: list[dict], media: list[dict]) -> dict:
        st = [d["status"] for d in deliveries]
        if not st:
            status = "draft"
        elif any(x in ("failed", "missed") for x in st):
            status = "attention"
        elif any(x in ("publishing", "unsure") for x in st):
            status = "publishing"
        elif "queued" in st:
            status = "scheduled"
        else:
            status = "practice" if "simulated" in st else "published"
        return {**p, "channel_ids": json.loads(p["channel_ids"]), "status": status, "locked": any(x in LOCKED for x in st),
                "deliveries": deliveries, "media": media}

    def posts_view(where: str = "", *args) -> list[dict]:
        with store.lock:
            posts = store.all(f"SELECT * FROM posts {where} ORDER BY COALESCE(scheduled_at, updated_at) DESC LIMIT 2000", *args)
            ds, ms = {}, {}
            for d in store.all("SELECT d.*, c.kind, c.name FROM deliveries d JOIN channels c ON c.id=d.channel_id ORDER BY c.kind, d.id"):
                ds.setdefault(d["post_id"], []).append(d)
            for m in store.all("SELECT id,post_id,kind,width,height,bytes FROM media WHERE post_id IS NOT NULL ORDER BY position"):
                ms.setdefault(m["post_id"], []).append(m)
        return [post_view(p, ds.get(p["id"], []), ms.get(p["id"], [])) for p in posts]

    @app.get("/api/state")
    def state():
        try:
            configured, vault_error = meta.configured(), None
        except VaultError as exc:
            configured, vault_error = False, str(exc)
        return {"version": __version__, "now": iso(now()), "data_dir": str(store.home),
                "settings": {k: store.get(k) for k in ("practice", "paused", "late_minutes", "meta_app_id", "meta_config_id")},
                "meta_ready": configured, "vault_error": vault_error, "redirect_uri": meta.redirect_uri,
                "brands": store.all("SELECT * FROM brands ORDER BY name"),
                "channels": store.all("SELECT * FROM channels ORDER BY kind, name"), "posts": posts_view(),
                "events": store.all("SELECT * FROM events ORDER BY id DESC LIMIT 200")}

    @app.put("/api/settings")
    def settings(b: SettingsIn):
        for k, v in b.model_dump(exclude_none=True).items():
            if store.get(k) != v:
                store.set(k, v)
                store.event("info", {"practice": f"Practice mode turned {'on' if v else 'off'}",
                                     "paused": "Publishing paused" if v else "Publishing resumed",
                                     "late_minutes": f"Allowed delay set to {v} minutes"}[k])
        engine.wake()
        return {"ok": True}

    @app.get("/api/backup")
    def backup():
        tmp = Path(tempfile.mkdtemp(prefix="jdtrix-"))
        db, out = tmp / "jdtrix.db", tmp / "backup.zip"
        store.snapshot(db)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
            z.write(db, "jdtrix.db")
            for f in store.media.iterdir():
                if f.is_file():
                    z.write(f, f"media/{f.name}")

        def clean():
            db.unlink(missing_ok=True)
            out.unlink(missing_ok=True)
            tmp.rmdir()
        return FileResponse(out, filename=f"jdtrix-backup-{now():%Y%m%d}.zip", background=BackgroundTask(clean))

    # ---------------------------------------------------------------- brands
    def clean_brand(b: BrandIn) -> tuple:
        if b.website and not re.match(r"^https?://[^\s]+$", b.website):
            raise bad("The website must start with https://")
        return (b.name.strip(), b.tagline, b.website, b.primary_color, b.accent_color, b.hashtags, b.post_time)

    @app.post("/api/brands")
    def add_brand(b: BrandIn):
        return {"id": store.run("INSERT INTO brands(name,tagline,website,primary_color,accent_color,hashtags,post_time,created_at) "
                                "VALUES(?,?,?,?,?,?,?,?)", *clean_brand(b), iso(now()))}

    @app.put("/api/brands/{id_}")
    def edit_brand(id_: int, b: BrandIn):
        need("brands", id_)
        store.run("UPDATE brands SET name=?,tagline=?,website=?,primary_color=?,accent_color=?,hashtags=?,post_time=? WHERE id=?",
                  *clean_brand(b), id_)
        return {"id": id_}

    @app.delete("/api/brands/{id_}")
    def drop_brand(id_: int):
        need("brands", id_)
        if store.one("SELECT 1 FROM posts WHERE brand_id=?", id_):
            raise bad("This brand still has posts. Delete them first.")
        store.run("DELETE FROM brands WHERE id=?", id_)
        return {"ok": True}

    @app.put("/api/brands/{id_}/logo")
    async def brand_logo(id_: int, request: Request):
        need("brands", id_)
        im = open_image(await body(request, 10_000_000))
        im.thumbnail((1200, 1200), Image.LANCZOS)
        name = f"logo-{id_}-{int(now().timestamp())}.png"
        im.convert("RGBA").save(store.media / name)
        store.run("UPDATE brands SET logo=? WHERE id=?", name, id_)
        return {"logo": name}

    @app.get("/files/logo/{id_}")
    def logo_file(id_: int):
        b = need("brands", id_)
        if not b["logo"]:
            raise bad("No logo", 404)
        return FileResponse(store.media / b["logo"])

    # ---------------------------------------------------------------- media
    async def body(request: Request, limit: int) -> bytes:
        buf = bytearray()
        async for chunk in request.stream():
            buf += chunk
            if len(buf) > limit:
                raise bad(f"This file is too large (limit {limit // 1_000_000} MB).", 413)
        return bytes(buf)

    def open_image(data: bytes) -> Image.Image:
        try:
            im = Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"])
            im.load()
            return ImageOps.exif_transpose(im)
        except (OSError, ValueError, Image.DecompressionBombError):
            raise bad("Use a PNG, JPEG or WebP image, or an MP4 video.") from None

    def keep_image(im: Image.Image) -> dict:
        """Saved as a clean JPEG: location and camera data in the original are dropped."""
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, "white")
            flat.paste(im, mask=im.getchannel("A"))
            im = flat
        im = im.convert("RGB")
        im.thumbnail((2160, 2700), Image.LANCZOS)
        with store.tx():
            mid = store.run("INSERT INTO media(file,kind,width,height,bytes,created_at) VALUES('','image',?,?,0,?)", *im.size, iso(now()))
            path = store.media / f"{mid}.jpg"
            im.save(path, "JPEG", quality=94, subsampling=0, optimize=True)
            store.run("UPDATE media SET file=?, bytes=? WHERE id=?", path.name, path.stat().st_size, mid)
        return {k: v for k, v in need("media", mid).items() if k != "file"}

    @app.post("/api/media")
    async def upload(request: Request):
        if request.headers.get("content-type") != "video/mp4":
            return keep_image(open_image(await body(request, IMAGE_MAX)))
        tmp, size = store.media / f"upload-{now().timestamp()}.part", 0
        try:
            with open(tmp, "wb") as fh:
                async for chunk in request.stream():
                    if size == 0 and chunk and chunk[4:8] != b"ftyp":
                        raise bad("This is not a valid MP4 video.")
                    size += len(chunk)
                    if size > VIDEO_MAX:
                        raise bad(f"This video is too large (limit {VIDEO_MAX // 1_000_000} MB).", 413)
                    fh.write(chunk)
            if not size:
                raise bad("The file is empty.")
            mid = store.run("INSERT INTO media(file,kind,bytes,created_at) VALUES('','video',?,?)", size, iso(now()))
            tmp.replace(store.media / f"{mid}.mp4")
            store.run("UPDATE media SET file=? WHERE id=?", f"{mid}.mp4", mid)
        finally:
            tmp.unlink(missing_ok=True)
        return {"id": mid, "kind": "video", "bytes": size, "width": None, "height": None, "post_id": None}

    @app.get("/files/media/{id_}")
    def media_file(id_: int):
        return FileResponse(store.media / need("media", id_)["file"], headers={"Cache-Control": "private, max-age=86400, immutable"})

    @app.post("/api/media/{id_}/fit")
    def fit(id_: int):
        """A copy that Instagram accepts: the whole picture on a softly matching background, nothing cropped."""
        m = need("media", id_)
        if m["kind"] != "image":
            raise bad("Only images can be fitted.")
        with Image.open(store.media / m["file"]) as im:
            im = im.convert("RGB")
        size = (1080, 1350) if im.height > im.width else (1080, 566)
        back = Image.new("RGB", size, im.resize((1, 1), Image.BOX).getpixel((0, 0)))
        top = ImageOps.contain(im, size, Image.LANCZOS)
        back.paste(top, ((size[0] - top.width) // 2, (size[1] - top.height) // 2))
        return keep_image(back)

    def spec(b: DesignIn) -> design.Spec:
        br = need("brands", b.brand_id)
        return design.Spec(br["name"], br["primary_color"], br["accent_color"], b.headline, b.subtitle, b.points, b.cta,
                           re.sub(r"^https?://(www\.)?", "", br["website"]).rstrip("/"),
                           store.media / br["logo"] if br["logo"] else None, b.style, b.size)

    @app.post("/api/design/preview")
    def design_preview(b: DesignIn, slide: int = 0):
        slides = design.render(spec(b))
        im = slides[max(0, min(slide, len(slides) - 1))]
        im.thumbnail((720, 900), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, "PNG")
        return Response(out.getvalue(), media_type="image/png", headers={"X-Slides": str(len(slides)), "Cache-Control": "no-store"})

    @app.post("/api/design")
    def design_make(b: DesignIn):
        return [keep_image(im) for im in design.render(spec(b))]

    # ---------------------------------------------------------------- writing help (optional)
    @app.get("/api/ai")
    def ai_status():
        models = writer.models()
        names, chosen = [m["name"] for m in models or []], store.get("ai_model")
        return {"running": models is not None, "models": models or [], "model": chosen if chosen in names else (names or [""])[0]}

    @app.post("/api/ai/write")
    def ai_write(b: WriteIn):
        brand = need("brands", b.brand_id)
        out = writer.write(b.model, brand, b.topic.strip(), b.tone, b.slides, b.language.strip())
        store.set("ai_model", b.model)
        out["hashtags"] = " ".join(dict.fromkeys((brand["hashtags"] + " " + out["hashtags"]).split()))
        return out

    @app.post("/api/ai/cancel")
    def ai_cancel():
        writer.cancel()
        return {"ok": True}

    # ---------------------------------------------------------------- posts
    def content(b: PostIn) -> tuple[list[dict], list[dict], list[str]]:
        media = [need("media", i) for i in dict.fromkeys(b.media)]
        channels = [need("channels", i) for i in dict.fromkeys(b.channels)]
        return media, channels, problems(full_text(b.model_dump()), media, channels)

    @app.post("/api/posts/check")
    def check(b: PostIn):
        return content(b)[2]

    def save_post(b: PostIn, id_: int | None) -> dict:
        need("brands", b.brand_id)
        when = parse_at(b.at)
        with store.tx():
            media, channels, issues = content(b)
            if any(c["brand_id"] != b.brand_id for c in channels):
                raise bad("An account you chose is not linked to this brand.")
            if any(m["post_id"] not in (None, id_) for m in media):
                raise bad("One of these files belongs to another post.")
            if b.action != "draft":
                if issues:
                    raise bad(" ".join(issues))
                if b.action == "now":
                    when = now()
                elif when is None or when <= now():
                    raise bad("Choose a time in the future.")
            if id_:
                need("posts", id_)
                if store.one(f"SELECT 1 FROM deliveries WHERE post_id=? AND status IN {LOCKED}", id_):
                    raise bad("This post has already been sent to an account, so it can’t be edited. Duplicate it instead.", 409)
                store.run("DELETE FROM deliveries WHERE post_id=?", id_)
                store.run("UPDATE media SET post_id=NULL WHERE post_id=?", id_)
            else:
                id_ = store.run("INSERT INTO posts(brand_id,created_at,updated_at) VALUES(?,?,?)", b.brand_id, iso(now()), iso(now()))
            store.run("UPDATE posts SET brand_id=?,title=?,caption=?,hashtags=?,channel_ids=?,scheduled_at=?,updated_at=? WHERE id=?",
                      b.brand_id, b.title.strip(), b.caption, b.hashtags, json.dumps([c["id"] for c in channels]),
                      iso(when) if when else None, iso(now()), id_)
            for i, m in enumerate(media):
                store.run("UPDATE media SET post_id=?, position=? WHERE id=?", id_, i, m["id"])
            if b.action != "draft":
                for c in channels:
                    store.run("INSERT INTO deliveries(post_id,channel_id,due_at) VALUES(?,?,?)", id_, c["id"], iso(when))
        engine.wake()
        return {"id": id_}

    def parse_at(at: str | None):
        try:
            return parse(at) if at else None
        except ValueError:
            raise bad("That date is not valid.") from None

    @app.post("/api/posts")
    def new_post(b: PostIn):
        return save_post(b, None)

    @app.put("/api/posts/{id_}")
    def edit_post(id_: int, b: PostIn):
        return save_post(b, id_)

    @app.post("/api/posts/{id_}/move")
    def move(id_: int, b: Text):
        need("posts", id_)
        when = parse_at(b.value)
        if when is None or when <= now():
            raise bad("Choose a time in the future.")
        with store.tx():
            if store.one("SELECT 1 FROM deliveries WHERE post_id=? AND status!='queued'", id_):
                raise bad("Only posts that are still waiting can be moved.", 409)
            store.run("UPDATE deliveries SET due_at=? WHERE post_id=?", iso(when), id_)
            store.run("UPDATE posts SET scheduled_at=?, updated_at=? WHERE id=?", iso(when), iso(now()), id_)
        return {"ok": True}

    @app.post("/api/posts/{id_}/duplicate")
    def duplicate(id_: int):
        import shutil
        with store.tx():
            p = need("posts", id_)
            new = store.run("INSERT INTO posts(brand_id,title,caption,hashtags,channel_ids,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                            p["brand_id"], p["title"], p["caption"], p["hashtags"], p["channel_ids"], iso(now()), iso(now()))
            for m in store.all("SELECT * FROM media WHERE post_id=? ORDER BY position", id_):
                mid = store.run("INSERT INTO media(post_id,position,file,kind,width,height,bytes,created_at) VALUES(?,?,'',?,?,?,?,?)",
                                new, m["position"], m["kind"], m["width"], m["height"], m["bytes"], iso(now()))
                name = f"{mid}{Path(m['file']).suffix}"
                shutil.copyfile(store.media / m["file"], store.media / name)
                store.run("UPDATE media SET file=? WHERE id=?", name, mid)
        return {"id": new}

    @app.delete("/api/posts/{id_}")
    def drop_post(id_: int):
        with store.tx():
            need("posts", id_)
            if store.one("SELECT 1 FROM deliveries WHERE post_id=? AND status IN ('publishing','unsure')", id_):
                raise bad("This post is being sent right now. Try again in a few minutes.", 409)
            files = [m["file"] for m in store.all("SELECT file FROM media WHERE post_id=?", id_)]
            store.run("DELETE FROM posts WHERE id=?", id_)
        for f in files:
            (store.media / f).unlink(missing_ok=True)
        return {"ok": True}

    @app.post("/api/deliveries/{id_}/retry")
    def retry(id_: int):
        d = need("deliveries", id_)
        ch = need("channels", d["channel_id"])
        if ch["status"] != "connected":
            raise bad(f"{ch['name']} has lost access. Connect it again first.")
        if not store.run("UPDATE deliveries SET status='queued', due_at=?, attempts=0, error=NULL WHERE id=? "
                         "AND status IN ('failed','missed','simulated')", iso(now()), id_):
            raise bad("This can’t be sent again.", 409)
        engine.wake()
        return {"ok": True}

    @app.post("/api/deliveries/{id_}/resolve")
    def resolve(id_: int, b: Resolve):
        """The owner checked the account when Jdtrix could not."""
        if not store.run("UPDATE deliveries SET status=?, done_at=?, error=? WHERE id=? AND status='unsure'",
                         "published" if b.posted else "failed", iso(now()), None if b.posted else "You confirmed it was not posted.", id_):
            raise bad("This no longer needs an answer.", 409)
        return {"ok": True}

    # ---------------------------------------------------------------- connections
    @app.put("/api/meta/app")
    def meta_app(b: AppIn):
        if b.app_secret:
            vault.put("meta_app_secret", b.app_secret.strip())
        elif not vault.get("meta_app_secret"):
            raise bad("Add the app secret too.")
        store.set("meta_app_id", b.app_id)
        store.set("meta_config_id", b.config_id)
        return {"ok": True}

    @app.post("/api/meta/connect")
    def connect():
        return {"url": meta.login_url()}

    @app.post("/api/meta/finish")
    def finish(b: Text):
        return meta.finish_from_url(b.value)

    @app.put("/api/channels/{id_}/brand")
    def assign(id_: int, b: BrandRef):
        need("channels", id_)
        if b.brand_id is not None:
            need("brands", b.brand_id)
        if store.one("SELECT 1 FROM deliveries WHERE channel_id=? AND status IN ('queued','publishing','unsure')", id_):
            raise bad("This account has posts waiting. Move or delete them first.", 409)
        store.run("UPDATE channels SET brand_id=? WHERE id=?", b.brand_id, id_)
        return {"ok": True}

    @app.post("/api/channels/{id_}/test")
    def test(id_: int):
        ch = need("channels", id_)
        if ch["demo"]:
            return {"name": ch["name"] + " (sample)"}
        try:
            return {"name": meta.test(ch)}
        except MetaError as exc:
            if exc.bad_token:
                store.run("UPDATE channels SET status='lost', error=? WHERE id=?", str(exc), id_)
            raise

    @app.post("/api/meta/disconnect")
    def disconnect():
        """Forget every token on this computer. Published posts and history stay."""
        with store.tx():
            if store.one("SELECT 1 FROM deliveries d JOIN channels c ON c.id=d.channel_id WHERE c.demo=0 AND d.status='publishing'"):
                raise bad("A post is being sent right now. Try again in a minute.", 409)
            for c in store.all("SELECT DISTINCT page_id FROM channels WHERE demo=0"):
                vault.delete(f"page/{c['page_id']}")
            store.run("UPDATE channels SET status='lost', error='Disconnected by you' WHERE demo=0")
            store.event("info", "Disconnected from Facebook and Instagram")
        return {"ok": True}

    @app.post("/api/sample")
    def sample():
        """A sample brand to explore with. Its accounts can never publish anything."""
        if store.one("SELECT 1 FROM channels WHERE demo=1"):
            raise bad("The sample brand is already here.")
        with store.tx():
            bid = store.run("INSERT INTO brands(name,tagline,website,primary_color,accent_color,hashtags,post_time,created_at) VALUES(?,?,?,?,?,?,?,?)",
                            "Fern & Oak Café", "Slow coffee, quick smiles", "https://example.com", "#1F4D3A", "#F0B54A",
                            "#coffee #neighbourhoodcafe", "09:30", iso(now()))
            cs = [store.run("INSERT INTO channels(kind,ext_id,name,page_id,brand_id,demo) VALUES(?,?,?,?,?,1)", k, f"sample-{k}", n, "sample", bid)
                  for k, n in (("facebook", "Fern & Oak Café"), ("instagram", "@fernandoak"))]
        ideas = [("bold", "Three small habits for better coffee at home", "Save this for Sunday morning",
                  [{"title": "Grind just before brewing", "text": "Ground coffee loses its aroma within minutes."},
                   {"title": "Weigh, don’t guess", "text": "Start with 15 g of coffee for 250 g of water."},
                   {"title": "Let the water rest", "text": "Wait thirty seconds after it boils, then pour."}], "Visit us this weekend", 1),
                 ("editorial", "The winter menu is here", "Spiced orange latte, almond cake and a warmer corner by the window.", [], "See the menu", 2),
                 ("night", "An evening of live acoustic music", "Doors open at 7 pm", [], "Save your seat", 4)]
        for style, head, sub, pts, cta, days in ideas:
            media = design_make(DesignIn(brand_id=bid, headline=head, subtitle=sub, points=pts, cta=cta, style=style))
            at = (now() + timedelta(days=days)).replace(minute=0, second=0)
            save_post(PostIn(brand_id=bid, title=head, caption=f"{head}.\n\n{sub}", hashtags="#coffee #neighbourhoodcafe",
                             media=[m["id"] for m in media], channels=cs, action="schedule", at=iso(at)), None)
        return {"brand_id": bid}

    @app.get("/files/font")
    def font():
        return FileResponse(design.FONT, media_type="font/ttf", headers={"Cache-Control": "max-age=604800"})

    app.mount("/", StaticFiles(directory=WEB, html=True))
    return app
