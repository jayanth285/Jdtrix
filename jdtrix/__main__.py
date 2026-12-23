"""Start Jdtrix:  python -m jdtrix"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
import threading
import webbrowser
from datetime import timedelta

import uvicorn

from . import __version__
from .api import callback_app, create_app
from .engine import Engine
from .meta import Meta
from .store import Store, Vault, data_dir, iso, now
from .tls import ensure_localhost_cert


def lock(path):
    """Hold an exclusive lock for as long as the program runs: one Jdtrix per data folder."""
    fh = open(path, "a+b")
    try:
        if sys.platform == "win32":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return None
    return fh


def main() -> int:
    ap = argparse.ArgumentParser(prog="jdtrix", description="Plan, design and publish Facebook and Instagram posts.")
    ap.add_argument("--port", type=int, default=8420, help="local address port (sign-in uses the next one)")
    ap.add_argument("--no-browser", action="store_true", help="do not open the browser")
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args()
    url, home = f"http://127.0.0.1:{a.port}", data_dir()
    home.mkdir(parents=True, exist_ok=True)
    held = lock(home / "jdtrix.lock")
    if held is None:
        print(f"Jdtrix is already running. Open {url}")
        if not a.no_browser:
            webbrowser.open(url)
        return 0
    logging.getLogger("httpx").setLevel(logging.WARNING)      # request lines would contain tokens
    store, vault = Store(home), Vault()
    for m in store.all("SELECT id, file FROM media WHERE post_id IS NULL AND created_at<?", iso(now() - timedelta(days=2))):
        store.run("DELETE FROM media WHERE id=?", m["id"])      # uploads that never became part of a post
        (store.media / m["file"]).unlink(missing_ok=True)
    meta = Meta(store, vault, f"https://localhost:{a.port + 1}/oauth/callback")
    engine = Engine(store, meta)
    crt, key = ensure_localhost_cert(home / "tls")
    app = create_app(store, vault, meta, engine, {f"127.0.0.1:{a.port}", f"localhost:{a.port}"})
    # access logs stay off: the sign-in address contains a one-time code
    common = {"host": "127.0.0.1", "log_level": "warning", "access_log": False}
    servers = [uvicorn.Server(uvicorn.Config(app, port=a.port, **common)),
               uvicorn.Server(uvicorn.Config(callback_app(meta), port=a.port + 1, ssl_certfile=str(crt), ssl_keyfile=str(key), **common))]

    async def serve():
        await asyncio.gather(*(s.serve() for s in servers))

    engine.start()
    print(f"\n  Jdtrix {__version__} is running at {url}\n  Your data: {home}\n  Keep this window open. Press Ctrl+C to stop.\n")
    if not a.no_browser:
        threading.Timer(1.2, webbrowser.open, (url,)).start()
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass
    finally:
        engine.stop()
        engine.thread.join(timeout=5)
        held.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
