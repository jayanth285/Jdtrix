"""The publishing engine: a background loop that sends due posts and never sends one twice.

queued -> publishing -> published | simulated | failed | unsure
queued -> missed when the computer was off for longer than the allowed delay.
An unsure result (timeout, crash, power cut) is looked up on the account. It is never resent automatically.
"""
from __future__ import annotations

import threading
from datetime import timedelta

import httpx

from .meta import Meta, MetaError, Unsure
from .store import Store, VaultError, iso, now, parse

RETRY_MINUTES = (5, 15)
LOCKED = ("publishing", "published", "unsure")      # content can no longer change


class Engine:
    def __init__(self, store: Store, meta: Meta):
        self.store, self.meta = store, meta
        self._wake, self._stop, self._busy = threading.Event(), threading.Event(), threading.Lock()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        # only one Jdtrix can use a data folder, so anything still 'publishing' was cut off
        self.store.run("UPDATE deliveries SET status='unsure', error='Interrupted while publishing' WHERE status='publishing'")
        self.thread = threading.Thread(target=self._loop, daemon=True, name="publisher")
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def wake(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.run_once()
            except Exception as exc:      # keep the loop alive; the event log shows what happened
                self.store.event("error", f"Publisher problem: {type(exc).__name__}")
            self._wake.wait(15)
            self._wake.clear()

    def run_once(self) -> None:
        with self._busy:
            if self.store.get("paused"):
                return
            self._verify()
            late = timedelta(minutes=int(self.store.get("late_minutes")))
            for d in self.store.all("SELECT * FROM deliveries WHERE status='queued' AND due_at<=? ORDER BY due_at, id", iso(now())):
                if self.store.get("paused") or self._stop.is_set():
                    return
                if now() - parse(d["due_at"]) > late:
                    if self.store.run("UPDATE deliveries SET status='missed', error='Jdtrix was not running at the planned time' "
                                      "WHERE id=? AND status='queued'", d["id"]):
                        self.store.event("error", f"Missed: {self._label(d)}", d["post_id"])
                    continue
                self._send(d)

    def _label(self, d: dict) -> str:
        r = self.store.one("SELECT p.title, p.caption, c.name FROM posts p, channels c WHERE p.id=? AND c.id=?", d["post_id"], d["channel_id"])
        return f"“{(r['title'] or r['caption'] or 'Untitled')[:50]}” on {r['name']}"

    def _load(self, d: dict) -> tuple[dict, dict, list[dict]]:
        s = self.store
        return (s.one("SELECT * FROM channels WHERE id=?", d["channel_id"]), s.one("SELECT * FROM posts WHERE id=?", d["post_id"]),
                s.all("SELECT * FROM media WHERE post_id=? ORDER BY position", d["post_id"]))

    def _set(self, d: dict, status: str, **kw) -> None:
        cols = "".join(f", {k}=?" for k in kw)
        self.store.run(f"UPDATE deliveries SET status=?{cols} WHERE id=?", status, *kw.values(), d["id"])

    def _send(self, d: dict) -> None:
        s = self.store
        if not s.run("UPDATE deliveries SET status='publishing', started_at=?, attempts=attempts+1, error=NULL "
                     "WHERE id=? AND status='queued'", iso(now()), d["id"]):
            return      # edited, cancelled or taken meanwhile
        ch, post, media = self._load(d)
        label, tries = self._label(d), d["attempts"] + 1
        if s.get("practice") or ch["demo"]:
            self._set(d, "simulated", done_at=iso(now()))
            s.event("info", f"Practice run: {label}", post["id"])
            return
        try:
            ext, url = self.meta.publish(ch, post, media)
        except Unsure as exc:
            self._set(d, "unsure", error=str(exc))
            s.event("warn", f"Checking whether it was posted: {label}", post["id"])
        except (MetaError, VaultError, OSError) as exc:
            if getattr(exc, "bad_token", False):
                s.run("UPDATE channels SET status='lost', error=? WHERE id=?", str(exc), ch["id"])
            wait = getattr(exc, "retry_after", None)
            if wait is None and getattr(exc, "retry", False) and tries <= len(RETRY_MINUTES):
                wait = RETRY_MINUTES[tries - 1] * 60
            if wait is not None and tries <= 5:
                self._set(d, "queued", due_at=iso(now() + timedelta(seconds=wait)), error=str(exc))
                s.event("warn", f"Will try again in {max(1, round(wait / 60))} min: {label}. {exc}", post["id"])
            else:
                self._set(d, "failed", error=str(exc))
                s.event("error", f"Failed: {label}. {exc}", post["id"])
        except Exception as exc:
            self._set(d, "unsure", error=f"Unexpected problem: {type(exc).__name__}")
            s.event("warn", f"Checking whether it was posted: {label}", post["id"])
        else:
            self._set(d, "published", ext_id=ext, url=url, done_at=iso(now()))
            s.event("ok", f"Published: {label}", post["id"])

    def _verify(self) -> None:
        """Give Meta two minutes to list the post, then look for it."""
        for d in self.store.all("SELECT * FROM deliveries WHERE status='unsure' AND (started_at IS NULL OR started_at<=?)",
                                iso(now() - timedelta(minutes=2))):
            ch, post, _ = self._load(d)
            try:
                hit = self.meta.find(ch, post, parse(d["started_at"] or d["due_at"]))
            except (MetaError, VaultError, httpx.HTTPError):
                continue      # cannot tell yet: stays unsure
            if hit:
                self._set(d, "published", ext_id=hit[0], url=hit[1], done_at=iso(now()), error=None)
                self.store.event("ok", f"Published (confirmed on the account): {self._label(d)}", post["id"])
            else:
                self._set(d, "failed", error="Not found on the account after an interrupted attempt. Check it, then retry.")
                self.store.event("error", f"Failed: {self._label(d)}. It was not found on the account.", post["id"])
