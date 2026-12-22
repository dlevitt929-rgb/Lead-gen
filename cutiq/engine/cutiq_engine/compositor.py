"""The one renderer. The preview, thumbnails, scopes and the final export all call Compositor.frame()."""
from __future__ import annotations
import math
from collections import OrderedDict
import cv2, numpy as np
from . import color, effects as FX, media as MD, text as TX, transitions as TR
from .effects import Ctx, Layer
from .model import clip_media, ease, end, kf_value, src_time


class Compositor:
    """Not thread-safe: use one per thread or worker process."""

    def __init__(self, project: dict, height: int = 0, proxies: bool = False):
        self.p, self.height, self.proxies = project, height, proxies
        self.readers: OrderedDict = OrderedDict()
        self.missing: set[str] = set()
        self.warnings: set[str] = set()

    def update(self, project: dict):
        self.p = project

    def close(self):
        for r in self.readers.values():
            r.close()
        self.readers.clear()

    def size(self, s: dict) -> tuple[int, int]:
        if not self.height or self.height >= min(s["height"], s["width"]):
            return s["width"], s["height"]
        k = self.height / min(s["height"], s["width"])
        return max(2, round(s["width"] * k / 2) * 2), max(2, round(s["height"] * k / 2) * 2)

    # ---------------------------------------------------------------- sources
    def _reader(self, m: dict, key: str, h: int) -> MD.FrameReader:
        proxy = self.proxies and MD.has_proxy(m)
        k = (m["id"], key, h, proxy, m.get("space"))
        r = self.readers.pop(k, None)
        if r is None:
            r = MD.FrameReader(str(MD.proxy_path(m)) if proxy else m["path"], h, m.get("space", "rec709"))
            while len(self.readers) >= 8:
                self.readers.popitem(last=False)[1].close()
        self.readers[k] = r
        return r

    def _placeholder(self, w, h, name):
        im = np.full((h, w, 3), (52, 22, 26), np.uint8)
        cv2.putText(im, "MEDIA OFFLINE", (int(w * 0.08), h // 2), cv2.FONT_HERSHEY_SIMPLEX, h / 480, (255, 190, 190), max(1, h // 300), cv2.LINE_AA)
        cv2.putText(im, name.encode("ascii", "replace").decode()[:48], (int(w * 0.08), h // 2 + h // 12), cv2.FONT_HERSHEY_SIMPLEX, h / 900, (220, 160, 160), max(1, h // 480), cv2.LINE_AA)
        return im

    def _source(self, s, c, lf, W, H):
        """Picture for a clip at local frame lf -> Layer, plus source time and media."""
        fps, st = s["fps"], src_time(c, lf, s["fps"])
        if c["kind"] == "solid":
            return Layer(np.full((H, W, 3), FX.hex_rgb(c.get("fill", "#000000")), np.uint8)), st, None
        if c["kind"] == "sequence":
            n = self.p["sequences"][c["seq"]]
            rgb, a = self.frame(n, st * n["fps"], alpha=True)
            return Layer(rgb, a if a.min() < 0.999 else None), st, None
        m = clip_media(self.p, c)
        if not m:
            return Layer(self._placeholder(W, H, c["name"])), st, None
        if c["kind"] == "multicam":
            st += c["angles"][c["angle"]]["offset"]
        z = max([c["transform"]["scale"] * max(c["transform"]["sx"], c["transform"]["sy"])] + [k["v"] for k in c["kf"].get("scale", [])])
        z *= max([1.0] + [max(e["params"].get("start", 1), e["params"].get("end", 1)) for e in c["effects"] if e["enabled"] and e["type"] in ("ken_burns", "zoom_in")])
        fit = self._fit(c, m["width"], m["height"], W, H) * m["height"]
        want = int(math.ceil(min(m["height"], fit * min(z, 4)) / 2) * 2)
        try:
            if m["kind"] == "image":
                im = MD.load_image(m["path"], want)
            else:
                r = self._reader(m, c["id"], want)
                im = r.get(st)
                if c["interp"] != "none" and not c["freeze"]:
                    im = self._between(r, im, st, m["fps"], c)
        except (OSError, RuntimeError, ValueError) as e:
            if m["id"] not in self.missing:
                self.missing.add(m["id"])
                self.warnings.add(f"{m['name']}: {e}")
            return Layer(self._placeholder(W, H, m["name"])), st, m
        self.missing.discard(m["id"])
        if im.shape[2] == 4:
            return Layer(np.ascontiguousarray(im[..., :3]), im[..., 3].astype(np.float32) / 255), st, m
        return Layer(im), st, m

    @staticmethod
    def _between(r, a, st, mfps, c):
        """Slow motion: blend or optical-flow warp between the two neighbouring source frames."""
        pos = st * mfps + 1e-3
        u = pos - math.floor(pos)
        if u < 0.08 or c["speed"] >= 1 and not c["kf"].get("speed"):
            return a
        b = r.get((math.floor(pos) + 1.02) / mfps)
        if b.shape != a.shape or a.shape[2] != 3:
            return a
        if c["interp"] == "blend":
            return cv2.addWeighted(a, 1 - u, b, u, 0)
        h, w = a.shape[:2]
        k = min(1.0, 360 / h)
        sz = (int(w * k), int(h * k))
        ga, gb = (cv2.resize(cv2.cvtColor(x, cv2.COLOR_RGB2GRAY), sz, interpolation=cv2.INTER_AREA) for x in (a, b))
        flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_FAST).calc(ga, gb, None)
        flow = cv2.resize(flow, (w, h)) / k
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        wa = cv2.remap(a, x - flow[..., 0] * u, y - flow[..., 1] * u, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        wb = cv2.remap(b, x + flow[..., 0] * (1 - u), y + flow[..., 1] * (1 - u), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        return cv2.addWeighted(wa, 1 - u, wb, u, 0)

    @staticmethod
    def _fit(c, w, h, W, H):
        f = c["transform"]["fit"]
        cl, ct, cr, cb = c["transform"]["crop"]
        w, h = w * max(0.01, 1 - cl - cr), h * max(0.01, 1 - ct - cb)
        return {"contain": min, "cover": max}.get(f, min)(W / w, H / h)

    # ---------------------------------------------------------------- clip -> canvas layer
    def _params(self, e, t):
        if not e.get("kf"):
            return e["params"]
        return dict(e["params"], **{k: kf_value(v, t, e["params"].get(k)) for k, v in e["kf"].items() if k in e["params"]})

    def _matrix(self, c, t, dur, w, h, W, H, src_t, px, frame, media, extra=None):
        """Source pixels -> canvas pixels."""
        tr = c["transform"]
        g = lambda k: kf_value(c["kf"].get(k), t, tr[k])
        x, y, sc, sx, sy, rot = (g(k) for k in ("x", "y", "scale", "sx", "sy", "rot"))
        fit = self._fit(c, w, h, W, H) if c["kind"] != "text" else 1.0
        ctx = Ctx(t, dur, src_t, px, media, frame)
        for e in c["effects"]:
            r = FX.REGISTRY.get(e["type"])
            if e["enabled"] and r and r.geo:
                dx, dy, z, a = r.geo(self._params(e, t), ctx)
                x, y, sc, rot = x + dx * sc, y + dy * sc, sc * z, rot + a
        if extra:
            x, y, sc = x + extra[0], y + extra[1], sc * extra[2]
        sx, sy = sx * sc * fit * (-1 if tr["flip_h"] else 1), sy * sc * fit * (-1 if tr["flip_v"] else 1)
        cl, ct, cr, cb = tr["crop"]
        ax, ay = (cl + (1 - cl - cr) * tr["anchor"][0]) * w, (ct + (1 - ct - cb) * tr["anchor"][1]) * h
        co, si = math.cos(math.radians(rot)), math.sin(math.radians(rot))
        fx, fy = (tr["anchor"][0] - 0.5) * w * (1 - cl - cr) * fit, (tr["anchor"][1] - 0.5) * h * (1 - ct - cb) * fit
        cx, cy = W / 2 + x * W + fx, H / 2 + y * H + fy
        return np.array([[co * sx, -si * sy, cx - co * sx * ax + si * sy * ay], [si * sx, co * sy, cy - si * sx * ax - co * sy * ay]], np.float64)

    def _mask(self, c, a, t, h, w, px):
        for m in c["masks"]:
            if not m.get("enabled", True):
                continue
            v = lambda k, d=0: kf_value(m.get("kf", {}).get(k), t, m.get(k, d))
            k = np.zeros((h, w), np.float32)
            cx, cy, mw, mh = v("x", 0.5) * w, v("y", 0.5) * h, v("w", 0.5) * w, v("h", 0.5) * h
            if m["type"] == "ellipse":
                cv2.ellipse(k, ((cx, cy), (max(1, mw), max(1, mh)), v("rot")), 1.0, -1, cv2.LINE_AA)
            elif m["type"] == "rect":
                cv2.fillPoly(k, [np.int32(cv2.boxPoints(((cx, cy), (max(1, mw), max(1, mh)), v("rot"))) * 16)], 1.0, cv2.LINE_AA, 4)
            elif m["type"] == "poly" and len(m.get("points", [])) > 2:
                off = np.array([v("x", 0.5) - 0.5, v("y", 0.5) - 0.5])
                cv2.fillPoly(k, [np.int32((np.array(m["points"]) + off) * [w, h] * 16)], 1.0, cv2.LINE_AA, 4)
            elif m["type"] == "linear":
                r = math.radians(v("rot"))
                yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
                k = np.clip(((xx - cx) * math.sin(r) - (yy - cy) * math.cos(r)) / max(1, v("feather") * h) + 0.5, 0, 1).astype(np.float32)
            if m["type"] != "linear" and v("feather") > 0:
                k = FX.blur(k, v("feather") * h * 0.5)
            k = 1 - k if m.get("invert") else k
            k = 1 - (1 - k) * m.get("opacity", 1)
            a = k if a is None else a * k
        return a

    def _clip(self, s, c, lf, W, H, frame):
        """Fully processed clip on a canvas-size layer -> (rgb, alpha or None) or None."""
        fps = s["fps"]
        t, dur, px = lf / fps, c["dur"] / fps, min(W, H) / 1080
        extra = None
        if c["kind"] == "text":
            r = TX.render(c, t, dur, W, H)
            if r is None:
                return None
            l, st, m, extra = Layer(r[0], r[1]), t, None, r[2][1:]
            op = r[2][0]
        else:
            l, st, m = self._source(s, c, lf, W, H)
            op = 1.0
        h, w = l.rgb.shape[:2]
        fxs = [(FX.REGISTRY[e["type"]], e) for e in c["effects"] if e["enabled"] and e["type"] in FX.REGISTRY and FX.REGISTRY[e["type"]].fn]
        M = self._matrix(c, t, dur, w, h, W, H, st, px, frame, m, extra)
        graded = color.is_neutral(c["color"])
        if fxs or c["masks"]:
            if not graded:
                l.rgb, graded = color.apply_grade(l.rgb, c["color"]), True
            lpx = px / max(1e-6, math.hypot(M[0, 0], M[1, 0])) if c["kind"] != "text" else px
            vel = (0.0, 0.0)
            if any(e["type"] == "motion_blur" for _, e in fxs):
                M2 = self._matrix(c, t + 1 / fps, dur, w, h, W, H, st, px, frame + 1, m)
                q = np.array([w / 2, h / 2, 1])
                vel = tuple((M2 @ q - M @ q) / max(1e-6, math.hypot(M[0, 0], M[1, 0])))
            for r, e in fxs:
                try:
                    r.fn(l, self._params(e, t), Ctx(t, dur, st, lpx, m, frame, vel))
                except RuntimeError as ex:
                    self.warnings.add(str(ex))
            l.a = self._mask(c, l.a, t, h, w, lpx)
        cl, ct, cr, cb = c["transform"]["crop"]
        if cl or ct or cr or cb:
            a = np.zeros((h, w), np.float32)
            a[int(ct * h):h - int(cb * h), int(cl * w):w - int(cr * w)] = 1
            l.a = a if l.a is None else l.a * a
        persp = c["transform"]["persp"]
        ident = (w, h) == (W, H) and np.allclose(M, [[1, 0, 0], [0, 1, 0]], atol=1e-3)
        if any(persp):
            q = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
            dst = (np.c_[q, np.ones(4)] @ M.T).astype(np.float32) + np.float32(persp).reshape(4, 2) * [W, H]
            P = cv2.getPerspectiveTransform(q, dst.astype(np.float32))
            a = l.a if l.a is not None else np.ones((h, w), np.float32)
            rgb = cv2.warpPerspective(l.rgb, P, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            l = Layer(rgb, cv2.warpPerspective(a, P, (W, H), flags=cv2.INTER_LINEAR))
        elif not ident:
            corners = np.array([[0, 0, 1], [w, 0, 1], [0, h, 1], [w, h, 1]]) @ M.T
            axis = abs(M[0, 1]) < 1e-9 and abs(M[1, 0]) < 1e-9
            covers = axis and corners[:, 0].min() <= 0.51 and corners[:, 1].min() <= 0.51 and corners[:, 0].max() >= W - 0.51 and corners[:, 1].max() >= H - 0.51
            sc = math.hypot(M[0, 0], M[1, 0])
            src = l.rgb
            if sc < 0.6:  # shrink with area averaging first, otherwise small pictures shimmer
                k = max(sc, 2 / w, 2 / h)
                nw, nh = max(1, round(w * k)), max(1, round(h * k))
                src = cv2.resize(src, (nw, nh), interpolation=cv2.INTER_AREA)
                if l.a is not None:
                    l.a = cv2.resize(l.a, (nw, nh), interpolation=cv2.INTER_AREA)
                M = M @ np.array([[w / nw, 0, 0], [0, h / nh, 0], [0, 0, 1]])
                w, h = nw, nh
            M = M.copy()
            M[:, 2] += (M[:, 0] + M[:, 1]) * 0.5 - 0.5  # pixel centres
            rgb = cv2.warpAffine(src, M, (W, H), flags=cv2.INTER_CUBIC if sc > 1.05 else cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            if l.a is None and covers:
                a = None
            else:
                a = l.a if l.a is not None else np.ones((h, w), np.float32)
                if l.a is None and axis:  # crisp anti-aliased edge without softening a pixel-aligned picture
                    x0, x1 = sorted((corners[0, 0], corners[1, 0]))
                    y0, y1 = sorted((corners[0, 1], corners[2, 1]))
                    cov = lambda n, lo, hi: np.clip(np.minimum(np.arange(n) + 1, hi) - np.maximum(np.arange(n), lo), 0, 1).astype(np.float32)
                    a = np.outer(cov(H, y0, y1), cov(W, x0, x1))
                else:
                    a = cv2.warpAffine(a, M, (W, H), flags=cv2.INTER_LINEAR)
            l = Layer(rgb, a)
        if not graded:
            l.rgb = color.apply_grade(l.rgb, c["color"])
        op *= kf_value(c["kf"].get("opacity"), t, c["transform"]["opacity"])
        if op < 0.999:
            l.a = np.full((H, W), max(0, op), np.float32) if l.a is None else l.a * max(0, op)
        return l.rgb, l.a

    # ---------------------------------------------------------------- canvas
    def frame(self, s: dict, f: float, alpha=False):
        """Composite one frame -> RGB, or (RGB, alpha) for transparent output."""
        W, H = self.size(s)
        bg = FX.hex_rgb(s["bg"])
        cv = np.empty((H, W, 3), np.uint8)
        cv[:] = np.array(bg if not alpha else (0, 0, 0), np.uint8) if any(bg) and not alpha else 0  # a plain zero is ten times quicker than a colour
        ca = np.zeros((H, W), np.float32) if alpha else None
        solo = any(t["solo"] and t["kind"] != "audio" for t in s["tracks"])
        for t in s["tracks"]:
            if t["kind"] == "audio" or t["hidden"] or (solo and not t["solo"]):
                continue
            i = next((i for i, c in enumerate(t["clips"]) if c["start"] <= f < end(c)), None)
            if i is None or not t["clips"][i]["enabled"]:
                continue
            c = t["clips"][i]
            lf = f - c["start"]
            if c["kind"] == "adjustment":
                cv = self._adjust(s, c, cv, lf, W, H, int(f))
                continue
            x = c.get("transition")
            if x and lf < x["dur"]:
                prev = t["clips"][i - 1] if i and end(t["clips"][i - 1]) == c["start"] and t["clips"][i - 1]["enabled"] else None
                empty = (np.zeros((H, W, 3), np.uint8), np.zeros((H, W), np.float32))
                full = lambda r: empty if r is None else (r[0], r[1] if r[1] is not None else np.ones((H, W), np.float32))
                a = full(self._clip(s, prev, prev["dur"] + lf, W, H, int(f)) if prev else None)
                b = full(self._clip(s, c, lf, W, H, int(f)))
                p = ease((lf + 0.5) / x["dur"], x["ease"])
                r = TR.REGISTRY[x["type"]]["fn"](a, b, p, x)
            else:
                r = self._clip(s, c, lf, W, H, int(f))
            if r is None:
                continue
            cv, ca = self._over(cv, ca, r[0], r[1], c["blend"])
        return (cv, ca) if alpha else cv

    def _adjust(self, s, c, cv, lf, W, H, frame):
        t, fps = lf / s["fps"], s["fps"]
        l = Layer(cv)
        l.rgb = color.apply_grade(l.rgb, c["color"])
        for e in c["effects"]:
            r = FX.REGISTRY.get(e["type"])
            if not e["enabled"] or not r:
                continue
            cx = Ctx(t, c["dur"] / fps, t, min(W, H) / 1080, None, frame)
            if r.fn:
                try:
                    r.fn(l, self._params(e, t), cx)
                except RuntimeError as ex:
                    self.warnings.add(str(ex))
            else:
                dx, dy, z, a = r.geo(self._params(e, t), cx)
                M = cv2.getRotationMatrix2D((W / 2, H / 2), -a, z)
                M[:, 2] += (dx * W, dy * H)
                l.rgb = cv2.warpAffine(l.rgb, M, (W, H), borderMode=cv2.BORDER_REPLICATE)
        a = self._mask(c, None, t, H, W, 1)
        op = kf_value(c["kf"].get("opacity"), t, c["transform"]["opacity"])
        if a is None and op >= 0.999:
            return l.rgb
        return FX.mix(cv, l.rgb, a * op if a is not None else op)

    @staticmethod
    def _over(cv, ca, rgb, a, blend):
        if blend != "normal":
            x, y = cv.astype(np.float32) / 255, rgb.astype(np.float32) / 255
            r = {"multiply": lambda: x * y, "screen": lambda: 1 - (1 - x) * (1 - y), "add": lambda: x + y, "subtract": lambda: x - y,
                 "difference": lambda: np.abs(x - y), "darken": lambda: np.minimum(x, y), "lighten": lambda: np.maximum(x, y),
                 "overlay": lambda: np.where(x < 0.5, 2 * x * y, 1 - 2 * (1 - x) * (1 - y)),
                 "hard_light": lambda: np.where(y < 0.5, 2 * x * y, 1 - 2 * (1 - x) * (1 - y)),
                 "soft_light": lambda: (1 - 2 * y) * x * x + 2 * y * x,
                 "color_dodge": lambda: x / np.maximum(1 - y, 1e-3), "color_burn": lambda: 1 - (1 - x) / np.maximum(y, 1e-3)}[blend]()
            rgb = (np.clip(r, 0, 1) * 255 + 0.5).astype(np.uint8)
        if ca is not None:
            aa = a if a is not None else np.ones_like(ca)
            out = aa + ca * (1 - aa)
            k = aa / np.maximum(out, 1e-5)
            return cv2.blendLinear(np.ascontiguousarray(rgb), cv, k, 1 - k), out
        if a is None:
            return np.ascontiguousarray(rgb), None
        return cv2.blendLinear(np.ascontiguousarray(rgb), np.ascontiguousarray(cv), a, 1 - a), None
