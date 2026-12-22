"""Interactive preview: single frames, streamed playback and a disk cache of rendered one-second segments."""
from __future__ import annotations
import hashlib, json, os, struct, threading, time
from collections import OrderedDict
import cv2
from . import color
from .compositor import Compositor
from .config import cache, settings
from .model import end, seq_len


def jpeg(rgb, q=86):
    return cv2.imencode(".jpg", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, q])[1].tobytes()


class Preview:
    def __init__(self, session):
        self.s = session
        self.lock = threading.Lock()
        self.comp: Compositor | None = None
        self.mem: OrderedDict = OrderedDict()
        self.keys: dict = {}
        self.rev = -1
        self.cost = 0.0  # smoothed seconds per composited frame

    def _sync(self):
        p = self.s.need()
        if self.rev != self.s.rev or self.comp is None:
            h = settings.perf["preview_height"]
            if self.comp is None or self.comp.height != h:
                if self.comp:
                    self.comp.close()
                self.comp = Compositor(p, h, proxies=True)
            self.comp.update(p)
            self.rev, self.keys = self.s.rev, {}
        return p

    def key(self, p, s, f):
        """Hash of everything visible in the second containing f; unchanged parts of a timeline keep their cache after an edit."""
        sec = int(f // s["fps"])
        k = (s["id"], sec)
        if k not in self.keys:
            a, b = sec * s["fps"], (sec + 1) * s["fps"]
            parts = [[t["hidden"], t["solo"], [c for i, c in enumerate(t["clips"]) if end(c) > a and c["start"] < b or i + 1 < len(t["clips"]) and t["clips"][i + 1]["transition"] and a - 200 < end(c) <= b]] for t in s["tracks"] if t["kind"] != "audio"]
            nested = [p["sequences"][c["seq"]] for q in parts for c in q[2] if c["kind"] == "sequence"]
            ms = {m: p["media"].get(m, {}).get("space") for q in parts for c in q[2] if (m := c.get("media"))}
            from .media import has_proxy
            px = sorted(str(m) for m in ms if m in p["media"] and has_proxy(p["media"][m]))
            self.keys[k] = hashlib.sha1(json.dumps([2, s["width"], s["height"], s["fps"], s["bg"], self.comp.height, parts, nested, ms, px], sort_keys=True, default=str).encode()).hexdigest()
        return self.keys[k]

    def ungraded(self, sid, f):
        """The same frame without colour work, for before/after comparison."""
        with self.lock:
            p = self._sync()
            s = p["sequences"][sid or p["active"]]
            s = dict(s, tracks=[dict(t, clips=[dict(c, color={}, enabled=c["enabled"] and c["kind"] != "adjustment") for c in t["clips"]]) for t in s["tracks"]])
            return jpeg(self.comp.frame(s, max(0, min(int(f), max(0, seq_len(s) - 1)))))

    def frame(self, sid, f, q=86, raw=False):
        with self.lock:
            p = self._sync()
            s = p["sequences"][sid or p["active"]]
            f = max(0, min(int(f), max(0, seq_len(s) - 1)))
            k = (self.key(p, s, f), f % 100000)
            if not raw:
                if k in self.mem:
                    self.mem.move_to_end(k)
                    return self.mem[k]
                b = self._disk(k[0], f - int(int(f // s["fps"]) * s["fps"]))
                if b:
                    return b
            t = time.perf_counter()
            im = self.comp.frame(s, f)
            self.cost = self.cost * 0.9 + (time.perf_counter() - t) * 0.1
            if raw:
                return im
            b = jpeg(im, q)
            self.mem[k] = b
            while len(self.mem) > 900:
                self.mem.popitem(last=False)
            return b

    # segment file: count, then offsets, then JPEG data
    def _disk(self, key, i):
        f = cache("render", key + ".seg")
        try:
            with open(f, "rb") as h:
                n = struct.unpack("<I", h.read(4))[0]
                if i >= n:
                    return None
                h.seek(4 + i * 8)
                a, l = struct.unpack("<II", h.read(8))
                h.seek(a)
                return h.read(l)
        except (OSError, struct.error):
            return None

    def cached_seconds(self, sid) -> list[int]:
        with self.lock:
            p = self._sync()
            s = p["sequences"][sid or p["active"]]
            return [i for i in range(int(seq_len(s) / s["fps"]) + 1) if cache("render", self.key(p, s, i * s["fps"] + 0.5) + ".seg").exists()]

    def render_segment(self, sid, sec, comp=None, cancel=None) -> bool:
        with self.lock:
            p = self._sync()
            s = p["sequences"][sid or p["active"]]
            key, rev, h = self.key(p, s, sec * s["fps"] + 0.5), self.rev, self.comp.height
        out = cache("render", key + ".seg")
        if out.exists():
            return False
        comp.height = h
        comp.update(p)
        fr, L = [], seq_len(s)
        f0 = int(sec * s["fps"])
        for f in range(f0, min(L, int((sec + 1) * s["fps"]) + 1)):
            if cancel is not None and cancel.is_set() or self.s.rev != rev and self.s.p is not None and self.s.p["id"] != p["id"]:
                return False
            fr.append(jpeg(comp.frame(s, f)))
        off, head = 4 + 8 * len(fr), [struct.pack("<I", len(fr))]
        for b in fr:
            head.append(struct.pack("<II", off, len(b)))
            off += len(b)
        tmp = out.with_suffix(".part")
        tmp.write_bytes(b"".join(head + fr))
        os.replace(tmp, out)
        return True

    def scopes(self, sid, f):
        return color.scopes(self.frame(sid, f, raw=True))

    def warnings(self):
        w = sorted(self.comp.warnings) if self.comp else []
        if self.comp:
            self.comp.warnings.clear()
        return w
