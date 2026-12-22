"""Local HTTP and WebSocket server. Listens on 127.0.0.1 only and requires a per-launch secret."""
from __future__ import annotations
import asyncio, io, json, math, mimetypes, os, re, secrets, struct, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from aiohttp import WSMsgType, web
from . import media as MD
from .config import SR, settings
from .model import seq_len
from .service import API, Service, do_import


class Player:
    """Streams frames slightly ahead of the interface's audio clock and skips frames instead of falling behind."""

    def __init__(self, svc, loop, ws):
        self.svc, self.loop, self.ws, self.gen, self.clock, self.on = svc, loop, ws, 0, 0.0, False

    def start(self, seq, frame, rate, gen):
        self.stop()
        self.gen, self.clock, self.on = gen, float(frame), True
        self.svc.playing = True
        threading.Thread(target=self._run, args=(seq, float(frame), float(rate), gen), daemon=True, name="player").start()

    def stop(self):
        self.on = False
        self.svc.playing = False

    def _run(self, seq, f, rate, gen):
        try:
            s = self.svc.seq(seq)
            L, last = seq_len(s), None
            ahead = max(6.0, 14 * abs(rate))
            while self.on and self.gen == gen and not self.ws.closed:
                d = 1 if rate > 0 else -1
                if (f - self.clock) * d > ahead:
                    time.sleep(0.004)
                    continue
                if (f - self.clock) * d < -1:
                    f = self.clock + d * max(1.0, self.svc.preview.cost * s["fps"] * abs(rate) + 1)
                n = int(math.floor(f))
                if n >= L or n < 0:
                    break
                if n != last:
                    b = self.svc.preview.frame(seq, n, 80)
                    asyncio.run_coroutine_threadsafe(self.ws.send_bytes(struct.pack("<II", gen, n) + b), self.loop).result(5)
                    last = n
                f += rate
        except Exception as e:
            if not self.ws.closed:
                asyncio.run_coroutine_threadsafe(self.ws.send_json(dict(type="error", message=str(e))), self.loop)
        finally:
            if self.gen == gen:
                self.svc.playing = False


def build(token: str, ui: Path | None, on_quit=None) -> web.Application:
    socks: set = set()
    state: dict = {}
    pool = ThreadPoolExecutor(6, thread_name_prefix="api")

    def notify(msg):
        loop = state.get("loop")
        if not loop or loop.is_closed():
            return
        t = json.dumps(msg, default=lambda o: o.item() if hasattr(o, "item") else str(o))

        async def go():
            for w in list(socks):
                try:
                    await w.send_str(t)
                except (ConnectionError, RuntimeError):
                    socks.discard(w)
        asyncio.run_coroutine_threadsafe(go(), loop)

    svc = Service(notify)

    @web.middleware
    async def guard(req, handler):
        host = (req.host or "").rsplit(":", 1)[0]
        if host not in ("127.0.0.1", "localhost"):  # blocks DNS-rebinding from web pages
            return web.Response(status=403, text="Forbidden")
        if req.path.startswith(("/api", "/ws")):
            t = req.headers.get("X-Cutiq") or req.query.get("k", "")
            if not secrets.compare_digest(t.encode(), token.encode()):
                return web.Response(status=401, text="Unauthorised")
        try:
            r = await handler(req)
        except web.HTTPException:
            raise
        except (ValueError, KeyError, RuntimeError, OSError, IndexError) as e:
            msg = str(e.args[0]) if isinstance(e, KeyError) and e.args else str(e)
            return web.json_response(dict(error=msg or type(e).__name__), status=400)
        if isinstance(r, web.Response):
            r.headers.setdefault("Cache-Control", "no-store")
        return r

    async def run(fn, *a, **k):
        return await asyncio.get_running_loop().run_in_executor(pool, lambda: fn(*a, **k))

    async def call(req):
        f = API.get(req.match_info["name"])
        if not f:
            raise ValueError("Unknown request")
        a = await req.json() if req.can_read_body else {}
        if not isinstance(a, dict):
            raise ValueError("Bad request")
        try:
            r = await run(f, svc, **a)
        except TypeError as e:
            if "argument" in str(e):
                raise ValueError(f"Bad request: {e}")
            raise
        return web.json_response(dict(ok=r), dumps=lambda o: json.dumps(o, default=lambda v: v.item() if hasattr(v, "item") else str(v)))

    def media(req):
        return svc.media(req.query["m"])

    async def frame(req):
        f = int(float(req.query.get("f", 0)))
        if "h" not in req.query:
            svc.playhead, svc.last = f, time.time()
        b = await run(svc.preview.ungraded if req.query.get("before") else svc.preview.frame, req.query.get("s"), f)
        if "h" in req.query:
            import cv2, numpy as np
            from .preview import jpeg
            im = cv2.cvtColor(cv2.imdecode(np.frombuffer(b, np.uint8), 1), cv2.COLOR_BGR2RGB)
            h = min(im.shape[0], int(req.query["h"]))
            b = jpeg(cv2.resize(im, (round(im.shape[1] * h / im.shape[0]), h), interpolation=cv2.INTER_AREA))
        w = svc.preview.warnings()
        return web.Response(body=b, content_type="image/jpeg", headers={"X-Warnings": re.sub(r"[^\x20-\x7e]", "?", " | ".join(w))[:400]} if w else {})

    async def thumb(req):
        return web.Response(body=await run(MD.thumbnail, media(req), float(req.query.get("t", 0)), min(720, int(req.query.get("h", 90)))), content_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})

    async def poster(req):
        from . import store
        p = await run(store.read, req.query["p"])
        return web.Response(body=await run(MD.thumbnail, p["media"][req.query["m"]], 1.0, 270), content_type="image/jpeg")

    async def wave(req):
        return web.Response(body=(await run(MD.waveform, media(req))).tobytes(), content_type="application/octet-stream", headers={"Cache-Control": "private, max-age=86400"})

    async def audio(req):
        import soundfile as sf
        t, d = float(req.query["t"]), min(20.0, float(req.query["d"]))

        def go():
            mx = state.get("mixer")
            if not mx or mx[0] != svc.session.rev:
                from .audio import Mixer
                mx = state["mixer"] = (svc.session.rev, Mixer(svc.p))
            x, b = mx[1].render(svc.seq(req.query.get("s")), t, d), io.BytesIO()
            sf.write(b, x, SR, "PCM_16", format="WAV")
            return b.getvalue()
        return web.Response(body=await run(go), content_type="audio/wav")

    async def source(req):
        """Preview sound of one media item."""
        import soundfile as sf

        def go():
            b = io.BytesIO()
            sf.write(b, MD.read_audio(MD.conform_audio(media(req)), float(req.query["t"]), min(20.0, float(req.query["d"]))), SR, "PCM_16", format="WAV")
            return b.getvalue()
        return web.Response(body=await run(go), content_type="audio/wav")

    async def upload(req):
        """Voice-over recordings and files dropped into a browser window: saved inside the project folder, then imported."""
        svc.p
        rd = await req.multipart()
        paths = []
        while part := await rd.next():
            if part.filename:
                d = settings.dir("projects_dir") / "media" / svc.p["id"]
                d.mkdir(parents=True, exist_ok=True)
                stem, ext = os.path.splitext(re.sub(r"[^\w .()-]", "_", os.path.basename(part.filename))[-120:])
                f, i = d / f"{stem}{ext}", 1
                while f.exists():
                    f, i = d / f"{stem} ({i}){ext}", i + 1
                with open(f, "wb") as o:
                    while b := await part.read_chunk(1 << 20):
                        o.write(b)
                paths.append(str(f))
        r = await run(do_import, svc, paths, threading.Event(), lambda *a: None)
        return web.json_response(dict(ok=dict(r, paths=paths)))

    async def ws(req):
        w = web.WebSocketResponse(max_msg_size=1 << 20, heartbeat=20)
        await w.prepare(req)
        socks.add(w)
        pl = Player(svc, asyncio.get_running_loop(), w)
        try:
            async for m in w:
                if m.type != WSMsgType.TEXT:
                    continue
                d = json.loads(m.data)
                if d["type"] == "play":
                    pl.start(d.get("seq"), d["frame"], d.get("rate", 1), d["gen"])
                elif d["type"] == "clock":
                    pl.clock = float(d["frame"])
                    svc.playhead, svc.last = int(pl.clock), time.time()
                elif d["type"] == "stop":
                    pl.stop()
        finally:
            pl.stop()
            socks.discard(w)
        return w

    async def static(req):
        if not ui:
            return web.Response(text="CUTIQ engine is running.")
        f = (ui / (req.match_info["path"] or "index.html")).resolve()
        if not f.is_relative_to(ui.resolve()) or not f.is_file():
            return web.Response(status=404, text="Not found")
        return web.Response(body=f.read_bytes(), content_type=mimetypes.guess_type(f.name)[0] or "application/octet-stream",
                            headers={"Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' ws://127.0.0.1:* ws://localhost:*; media-src 'self' blob:; font-src 'self' data:"})

    async def quit_(req):
        if on_quit:
            asyncio.get_running_loop().call_later(0.1, on_quit)
        return web.json_response(dict(ok=True))

    app = web.Application(middlewares=[guard], client_max_size=1 << 34)
    app.add_routes([web.get("/ws", ws), web.get("/api/frame", frame), web.get("/api/thumb", thumb), web.get("/api/poster", poster), web.get("/api/wave", wave), web.get("/api/audio", audio), web.get("/api/source", source),
                    web.post("/api/upload", upload), web.post("/api/quit", quit_), web.post("/api/{name}", call), web.get("/{path:.*}", static)])

    async def up(app):
        def failed(loop, c):  # Windows reports a window that simply closed as an error
            if not isinstance(c.get("exception"), (ConnectionResetError, ConnectionAbortedError)):
                loop.default_exception_handler(c)
        asyncio.get_running_loop().set_exception_handler(failed)
        state["loop"] = asyncio.get_running_loop()

    async def down(app):
        await run(svc.close)  # save first: a window that is already gone must not delay it
        if socks:
            await asyncio.wait([asyncio.ensure_future(w.close()) for w in list(socks)], timeout=0.4)
        pool.shutdown(wait=False)
    app.on_startup.append(up)
    app.on_shutdown.append(down)
    app["svc"] = svc
    return app
