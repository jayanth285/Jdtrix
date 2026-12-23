"""Everything that talks to Meta: sign-in, account discovery, publishing and checking what was published.

Only the official Graph API is used. Each user signs in through their OWN Meta developer app; its secret and the
Page tokens stay in the operating system's password store. Tokens are never logged or returned to the interface.

Docs: https://developers.facebook.com/docs/pages-api/posts
      https://developers.facebook.com/docs/instagram-platform/content-publishing
"""
from __future__ import annotations

import io
import json
import re
import secrets
import time
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from PIL import Image

from .store import Store, Vault, now, parse

VERSION = "v27.0"
GRAPH = f"https://graph.facebook.com/{VERSION}"
VIDEO = f"https://graph-video.facebook.com/{VERSION}"
RUPLOAD = "https://rupload.facebook.com/"
SCOPES = ["pages_show_list", "pages_read_engagement", "pages_manage_posts", "business_management",
          "instagram_basic", "instagram_content_publish"]
THROTTLED, BAD_TOKEN = {4, 9, 17, 32, 613, 80001, 80002}, {102, 190}
IG_MIN, IG_MAX, IG_CAPTION, IG_TAGS, IG_SLIDES = 0.8, 1.91, 2200, 30, 10
STATE_TTL = timedelta(minutes=15)
_TOKEN = re.compile(r"(access_token|client_secret|fb_exchange_token|code)=[^&\s\"']+")


class MetaError(RuntimeError):
    """A definite refusal: nothing was published."""

    def __init__(self, message: str, *, retry_after: float | None = None, retry: bool = False, bad_token: bool = False,
                 server: bool = False):
        super().__init__(_TOKEN.sub(r"\1=hidden", message)[:300])
        self.retry_after, self.retry, self.bad_token, self.server = retry_after, retry, bad_token, server


class Unsure(RuntimeError):
    """The request was sent but no clear answer came back: the post may or may not be live."""


def full_text(post: dict) -> str:
    return "\n\n".join(x.strip() for x in (post["caption"], post["hashtags"]) if x.strip())


class Meta:
    def __init__(self, store: Store, vault: Vault, redirect_uri: str, transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep):
        self.store, self.vault, self.redirect_uri, self.sleep = store, vault, redirect_uri, sleep
        self.http = httpx.Client(timeout=httpx.Timeout(90, connect=15), transport=transport)
        self.states: dict[str, object] = {}

    # ---------------------------------------------------------------- calls
    def _check(self, r: httpx.Response) -> dict:
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code < 400 and "error" not in data:
            return data
        e = data.get("error") if isinstance(data.get("error"), dict) else {}
        code = e.get("code")
        text = e.get("error_user_msg") or e.get("message") or f"HTTP {r.status_code} {r.text[:160]}"
        wait = None
        if code in THROTTLED or r.status_code == 429:
            ra = r.headers.get("retry-after", "")
            wait = float(ra) if ra.isdigit() else 3600.0
        raise MetaError(f"Meta says: {text}" + (f" (code {code})" if code else ""), retry_after=wait,
                        bad_token=code in BAD_TOKEN, server=r.status_code >= 500)

    def _get(self, path: str, token: str, **params) -> dict:
        return self._check(self.http.get(f"{GRAPH}/{path}", params={**params, "access_token": token}))

    def _post(self, url: str, token: str, data: dict | None = None, file: tuple | None = None) -> dict:
        return self._check(self.http.post(url if url.startswith("http") else f"{GRAPH}/{url}",
                                          data={**(data or {}), "access_token": token},
                                          files={"source": file} if file else None))

    # ---------------------------------------------------------------- sign-in
    def configured(self) -> bool:
        return bool(self.store.get("meta_app_id") and self.vault.get("meta_app_secret"))

    def login_url(self) -> str:
        if not self.configured():
            raise MetaError("Add your Meta app ID and secret first.")
        self.states = {k: t for k, t in self.states.items() if now() - t < STATE_TTL}
        state = secrets.token_urlsafe(24)
        self.states[state] = now()
        q = {"client_id": self.store.get("meta_app_id"), "redirect_uri": self.redirect_uri, "state": state,
             "response_type": "code"}
        if self.store.get("meta_config_id"):      # Facebook Login for Business: permissions live in the configuration
            q["config_id"] = self.store.get("meta_config_id")
        else:
            q["scope"] = ",".join(SCOPES)
        return f"https://www.facebook.com/{VERSION}/dialog/oauth?{urlencode(q)}"

    def finish_from_url(self, url: str) -> dict:
        q = {k: v[0] for k, v in parse_qs(urlparse(url.strip()).query).items()}
        if "error" in q:
            raise MetaError("Sign-in was cancelled on Facebook.")
        return self.finish(q.get("state", ""), q.get("code", ""))

    def finish(self, state: str, code: str) -> dict:
        started = self.states.pop(state, None)      # single use
        if started is None or now() - started > STATE_TTL or not code:
            raise MetaError("This sign-in link has expired or was already used. Start again from Jdtrix.")
        app = {"client_id": self.store.get("meta_app_id"), "client_secret": self.vault.get("meta_app_secret")}

        def token(**kw) -> str:
            return self._check(self.http.get(f"{GRAPH}/oauth/access_token", params={**app, **kw}))["access_token"]

        try:
            user = token(grant_type="fb_exchange_token", fb_exchange_token=token(code=code, redirect_uri=self.redirect_uri))
            return self._save_accounts(self._pages(user))
        except httpx.HTTPError as exc:
            raise MetaError(f"Could not reach Meta: {exc}") from None

    def _pages(self, user: str) -> list[dict]:
        fields = "id,name,access_token,tasks,instagram_business_account{id,username}"
        pages = {p["id"]: p for p in self._get("me/accounts", user, fields=fields, limit=100).get("data", [])}
        try:      # Pages owned through a business portfolio can be missing from me/accounts
            for b in self._get("me/businesses", user, fields="id", limit=50).get("data", []):
                for edge in ("owned_pages", "client_pages"):
                    for p in self._get(f"{b['id']}/{edge}", user, fields=fields.replace("tasks,", ""), limit=100).get("data", []):
                        pages.setdefault(p["id"], p)
        except MetaError:
            pass
        return [p for p in pages.values() if p.get("access_token") and "CREATE_CONTENT" in p.get("tasks", ["CREATE_CONTENT"])]

    def _save_accounts(self, pages: list[dict]) -> dict:
        """Meta replaces the whole permission on every sign-in, so accounts left out this time have lost access."""
        found = []
        for p in pages:
            self.vault.put(f"page/{p['id']}", p["access_token"])
            found.append(("facebook", p["id"], p.get("name") or p["id"], p["id"]))
            ig = p.get("instagram_business_account")
            if ig:
                found.append(("instagram", ig["id"], "@" + (ig.get("username") or ig["id"]), p["id"]))
        with self.store.tx() as s:
            for kind, ext, name, page in found:
                s.run("INSERT INTO channels(kind,ext_id,name,page_id) VALUES(?,?,?,?) ON CONFLICT(kind,ext_id) DO UPDATE "
                      "SET name=excluded.name, page_id=excluded.page_id, status='connected', error=NULL", kind, ext, name, page)
            keep = {(f[0], f[1]) for f in found}
            lost = [c for c in s.all("SELECT * FROM channels WHERE demo=0 AND status='connected'")
                    if (c["kind"], c["ext_id"]) not in keep]
            for c in lost:
                s.run("UPDATE channels SET status='lost', error=? WHERE id=?",
                      "Not included in the latest sign-in. Connect again and tick every Page and Instagram account.", c["id"])
            s.event("warn" if lost else "ok", f"Signed in with Facebook: {len(found)} account(s) connected"
                    + (f", {len(lost)} lost access" if lost else ""))
        return {"connected": len(found), "lost": [c["name"] for c in lost]}

    def token_for(self, ch: dict) -> str:
        t = self.vault.get(f"page/{ch['page_id']}")
        if ch["status"] != "connected" or not t:
            raise MetaError(f"{ch['name']} is not connected. Connect it again.", bad_token=True)
        return t

    def test(self, ch: dict) -> str:
        r = self._get(ch["ext_id"], self.token_for(ch), fields="name" if ch["kind"] == "facebook" else "username")
        return r.get("name") or "@" + r.get("username", "")

    # ---------------------------------------------------------------- publishing
    def publish(self, ch: dict, post: dict, media: list[dict]) -> tuple[str, str | None]:
        """Returns (id, link). Raises MetaError if nothing was published, Unsure if that cannot be known."""
        token = self.token_for(ch)
        send = self._facebook if ch["kind"] == "facebook" else self._instagram
        ext = send(ch, token, full_text(post), media)
        try:
            field = "permalink_url" if ch["kind"] == "facebook" else "permalink"
            link = self._get(ext, token, fields=field).get(field)
            if link and link.startswith("/"):
                link = "https://www.facebook.com" + link
        except (MetaError, httpx.HTTPError):
            link = f"https://www.facebook.com/{ext}" if ch["kind"] == "facebook" else None
        return ext, link

    def _prepare(self, fn):
        """Steps before the visible one: any failure leaves nothing online, so a network error may be retried."""
        try:
            return fn()
        except httpx.HTTPError as exc:
            raise MetaError(f"Network problem, nothing was posted: {type(exc).__name__}", retry=True) from None
        except MetaError as exc:
            exc.retry = exc.retry or exc.server
            raise

    def _go_live(self, fn) -> str:
        """The single request that makes the post visible."""
        try:
            ext = fn().get
            ext = ext("post_id") or ext("id")
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise MetaError(f"Network problem, nothing was posted: {type(exc).__name__}", retry=True) from None
        except httpx.HTTPError as exc:
            raise Unsure(f"No answer from Meta ({type(exc).__name__})") from None
        except MetaError as exc:
            if exc.server:
                raise Unsure(str(exc)) from None
            raise
        if not ext:
            raise Unsure("Meta returned no post id")
        return str(ext)

    def _photo(self, page: str, token: str, name: str, data: bytes) -> str:
        return self._post(f"{page}/photos", token, {"published": "false"}, (name, data, "image/jpeg"))["id"]

    def _facebook(self, ch: dict, token: str, text: str, media: list[dict]) -> str:
        page = ch["ext_id"]
        files = [self.store.media / m["file"] for m in media]
        if not media:
            return self._go_live(lambda: self._post(f"{page}/feed", token, {"message": text}))
        if media[0]["kind"] == "video":
            with open(files[0], "rb") as fh:
                return self._go_live(lambda: self._post(f"{VIDEO}/{page}/videos", token, {"description": text},
                                                        (files[0].name, fh, "video/mp4")))
        if len(files) == 1:
            data = files[0].read_bytes()
            return self._go_live(lambda: self._post(f"{page}/photos", token, {"caption": text}, (files[0].name, data, "image/jpeg")))
        ids = self._prepare(lambda: [self._photo(page, token, f.name, f.read_bytes()) for f in files])
        body = {"message": text, **{f"attached_media[{i}]": json.dumps({"media_fbid": x}) for i, x in enumerate(ids)}}
        return self._go_live(lambda: self._post(f"{page}/feed", token, body))

    def _instagram(self, ch: dict, token: str, text: str, media: list[dict]) -> str:
        ig = ch["ext_id"]

        def container() -> str:
            lim = (self._get(f"{ig}/content_publishing_limit", token, fields="quota_usage,config").get("data") or [{}])[0]
            total = (lim.get("config") or {}).get("quota_total") or 50
            if (lim.get("quota_usage") or 0) >= total:
                raise MetaError("Instagram's 24-hour posting limit is reached.", retry_after=3600)
            if media[0]["kind"] == "video":
                r = self._post(f"{ig}/media", token, {"media_type": "REELS", "upload_type": "resumable", "caption": text,
                                                      "share_to_feed": "true"})
                uri = r.get("uri", "")
                if not uri.startswith(RUPLOAD):      # never send the token anywhere else
                    raise MetaError("Instagram returned an unexpected upload address.")
                path = self.store.media / media[0]["file"]
                with open(path, "rb") as fh:
                    self._check(self.http.post(uri, content=fh, headers={
                        "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(path.stat().st_size),
                        "Content-Length": str(path.stat().st_size)}))
                self._wait(r["id"], token, [15, 30, 60, 60, 60, 60])
                return r["id"]
            # Instagram downloads images from a public address: use an unpublished photo on the linked Page
            urls = []
            for m in media:
                pid = self._photo(ch["page_id"], token, m["file"], instagram_jpeg(self.store.media / m["file"]))
                images = self._get(pid, token, fields="images").get("images") or []
                if not images:
                    raise MetaError("Meta did not return an address for the image.", retry=True)
                urls.append(max(images, key=lambda i: i.get("width", 0))["source"])
            if len(urls) == 1:
                cid = self._post(f"{ig}/media", token, {"image_url": urls[0], "caption": text})["id"]
            else:
                kids = [self._post(f"{ig}/media", token, {"image_url": u, "is_carousel_item": "true"})["id"] for u in urls]
                for k in kids:
                    self._wait(k, token)
                cid = self._post(f"{ig}/media", token, {"media_type": "CAROUSEL", "children": ",".join(kids), "caption": text})["id"]
            self._wait(cid, token)
            return cid

        cid = self._prepare(container)
        return self._go_live(lambda: self._post(f"{ig}/media_publish", token, {"creation_id": cid}))

    def _wait(self, cid: str, token: str, delays=(3,) * 20) -> None:
        for d in (*delays, None):
            code = self._get(cid, token, fields="status_code").get("status_code")
            if code in ("FINISHED", None):
                return
            if code in ("ERROR", "EXPIRED"):
                raise MetaError("Instagram could not process this media. Try exporting the file again.")
            if d:
                self.sleep(d)
        raise MetaError("Instagram is still processing the media.", retry_after=600)

    def find(self, ch: dict, post: dict, since) -> tuple[str, str | None] | None:
        """Look for a post with the same text published since the attempt. None = definitely not listed."""
        token, want = self.token_for(ch), full_text(post)
        spec = [("posts", "message", "created_time", "permalink_url"), ("videos", "description", "created_time", "permalink_url")] \
            if ch["kind"] == "facebook" else [("media", "caption", "timestamp", "permalink")]
        for edge, text, when, link in spec:
            for p in self._get(f"{ch['ext_id']}/{edge}", token, fields=f"id,{text},{when},{link}", limit=25).get("data", []):
                stamp = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", p[when])
                if (p.get(text) or "").strip() == want and parse(stamp) >= since - timedelta(minutes=2):
                    return p["id"], p.get(link)
        return None


def instagram_jpeg(path: Path) -> bytes:
    with Image.open(path) as im:
        im = im.convert("RGB")
        if im.width > 1440:
            im = im.resize((1440, round(im.height * 1440 / im.width)), Image.LANCZOS)
        for q in (92, 84, 72):
            out = io.BytesIO()
            im.save(out, "JPEG", quality=q, optimize=True)
            if out.tell() <= 8_000_000:
                break
        return out.getvalue()


def problems(text: str, media: list[dict], channels: list[dict]) -> list[str]:
    """Reasons this content cannot be sent to these accounts."""
    out = []
    videos = [m for m in media if m["kind"] == "video"]
    if not channels:
        out.append("Choose at least one account.")
    if not text and not media:
        out.append("Write a caption or add media.")
    if videos and len(media) > 1:
        out.append("A video must be the only file in a post.")
    if len(media) > IG_SLIDES:
        out.append(f"Use at most {IG_SLIDES} images.")
    out += [f"{c['name']} has lost access. Connect it again." for c in channels if c["status"] != "connected"]
    if any(c["kind"] == "instagram" for c in channels):
        if not media:
            out.append("Instagram needs an image or a video.")
        if len(text) > IG_CAPTION:
            out.append(f"Instagram allows {IG_CAPTION:,} characters; this has {len(text):,}.")
        if len(re.findall(r"#\w", text)) > IG_TAGS:
            out.append(f"Instagram allows {IG_TAGS} hashtags.")
        for i, m in enumerate(media, 1):
            if m["kind"] == "image" and not IG_MIN - .005 <= m["width"] / m["height"] <= IG_MAX + .005:
                out.append(f"Image {i} is too {'tall' if m['width'] < m['height'] else 'wide'} for Instagram. Use Fit.")
            elif m["kind"] == "image" and m["width"] < 320:
                out.append(f"Image {i} is too small for Instagram (at least 320 px wide).")
    return out
