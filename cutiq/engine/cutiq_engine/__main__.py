"""python -m cutiq_engine [--port N] [--ui DIR] [--parent PID]"""
import argparse, asyncio, os, secrets, signal, sys, threading, time
from pathlib import Path


def main():
    a = argparse.ArgumentParser(prog="cutiq_engine")
    a.add_argument("--port", type=int, default=0)
    a.add_argument("--ui", type=Path)
    a.add_argument("--parent", type=int, default=0, help="exit when this process ends")
    a.add_argument("--open", action="store_true", help="open the interface in the default browser")
    a = a.parse_args()
    for st in (sys.stdout, sys.stderr):
        if hasattr(st, "reconfigure"):
            st.reconfigure(encoding="utf-8", errors="replace")
    from aiohttp import web
    from .server import build
    token = os.environ.get("CUTIQ_TOKEN") or secrets.token_urlsafe(24)

    async def run():
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        app = build(token, a.ui, stop.set)
        r = web.AppRunner(app, access_log=None, shutdown_timeout=0.5)
        await r.setup()
        site = web.TCPSite(r, "127.0.0.1", a.port)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        url = f"http://127.0.0.1:{port}/#k={token}"
        print(f"CUTIQ_READY {port}", flush=True)
        if a.open:
            import webbrowser
            print(url, flush=True)
            webbrowser.open(url)
        for s in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(s, stop.set)
            except NotImplementedError:  # Windows
                signal.signal(s, lambda *_: loop.call_soon_threadsafe(stop.set))
        if a.parent:
            import psutil

            def watch():
                while psutil.pid_exists(a.parent):
                    time.sleep(2)
                loop.call_soon_threadsafe(stop.set)
            threading.Thread(target=watch, daemon=True).start()
        await stop.wait()
        await r.cleanup()
    asyncio.run(run())
    os._exit(0)  # worker threads inside native libraries must not keep the process alive


if __name__ == "__main__":
    main()
