"""Video effects. Each works on a Layer (uint8 RGB + optional float alpha) with resolution-independent parameters."""
from __future__ import annotations
import json, math
from dataclasses import dataclass
from functools import lru_cache
import cv2, numpy as np
from .config import cache


@dataclass
class Layer:
    rgb: np.ndarray
    a: np.ndarray | None = None


@dataclass
class Ctx:
    t: float = 0.0        # seconds since the clip started
    dur: float = 1.0
    src_t: float = 0.0    # source time, for effects driven by analysis data
    px: float = 1.0       # layer pixels per 1080p pixel, so a blur looks identical in preview and in a 4K export
    media: dict | None = None
    frame: int = 0
    velocity: tuple = (0.0, 0.0)


@dataclass
class Effect:
    id: str
    label: str
    group: str
    params: dict
    fn: object = None
    geo: object = None
    note: str = ""

    def clean(self, p: dict) -> dict:
        out = {}
        for k, d in self.params.items():
            v = p.get(k, d["default"])
            if d["type"] == "num":
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise ValueError(f"{self.label}: {d['label']} must be a number.")
                v = min(d["max"], max(d["min"], v))
            elif d["type"] == "choice" and v not in d["options"]:
                raise ValueError(f"{self.label}: unknown option {v}")
            elif d["type"] == "bool":
                v = bool(v)
            elif d["type"] == "color" and not (isinstance(v, str) and len(v) == 7 and v[0] == "#"):
                raise ValueError(f"{self.label}: invalid colour")
            out[k] = v
        return out


REGISTRY: dict[str, Effect] = {}


def num(label, default, lo, hi, step=None):
    return dict(type="num", label=label, default=default, min=lo, max=hi, step=step or (1 if hi - lo > 10 else 0.01))


choice = lambda label, default, options: dict(type="choice", label=label, default=default, options=options)
boolean = lambda label, default: dict(type="bool", label=label, default=default)
colour = lambda label, default: dict(type="color", label=label, default=default)
hidden = lambda default: dict(type="hidden", label="", default=default)


def fx(id, label, group, note="", **params):
    def deco(f):
        REGISTRY[id] = Effect(id, label, group, params, fn=f, note=note)
        return f
    return deco


def geo(id, label, **params):
    def deco(f):
        REGISTRY[id] = Effect(id, label, "Motion", params, geo=f)
        return f
    return deco


hex_rgb = lambda s: tuple(int(s[i:i + 2], 16) for i in (1, 3, 5))


def blur(img, r):
    if r < 0.3:
        return img
    if r > 12:  # large blurs run on a reduced picture: visually identical and many times faster
        k = max(1, int(r / 5))
        h, w = img.shape[:2]
        s = cv2.resize(img, (max(2, w // k), max(2, h // k)), interpolation=cv2.INTER_AREA)
        return cv2.resize(cv2.GaussianBlur(s, (0, 0), r / k), (w, h), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(img, (0, 0), r)


def mix(a, b, w):
    """a where w = 0, b where w = 1."""
    if np.isscalar(w):
        return cv2.addWeighted(a, 1 - w, b, w, 0)
    w = np.ascontiguousarray(w, np.float32)
    return cv2.blendLinear(np.ascontiguousarray(a), np.ascontiguousarray(b), 1 - w, w)


def _noise(shape, seed):
    return np.random.default_rng(seed).standard_normal(shape, np.float32)


@lru_cache(8)
def _radial(h, w):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return np.hypot((x - w / 2) / (w / 2), (y - h / 2) / (h / 2)) / math.sqrt(2)


# ---------------------------------------------------------------- blur and focus
@fx("blur", "Gaussian blur", "Blur & sharpen", radius=num("Radius", 12, 0, 120))
def _(l, p, c):
    l.rgb = blur(l.rgb, p["radius"] * c.px)


@fx("motion_blur", "Motion blur", "Blur & sharpen", note="Automatic follows the clip's own keyframed movement.", length=num("Length", 20, 0, 150), angle=num("Angle", 0, -180, 180),
    auto=boolean("Automatic from movement", False))
def _(l, p, c):
    n, ang = p["length"] * c.px, math.radians(p["angle"])
    if p["auto"]:
        n, ang = min(150 * c.px, math.hypot(*c.velocity) * 0.5), math.atan2(c.velocity[1], c.velocity[0])
    n = int(n)
    if n < 2:
        return
    k = np.zeros((n | 1, n | 1), np.float32)
    m = n // 2
    cv2.line(k, (int(round(m - m * math.cos(ang))), int(round(m - m * math.sin(ang)))), (int(round(m + m * math.cos(ang))), int(round(m + m * math.sin(ang)))), 1.0)
    l.rgb = cv2.filter2D(l.rgb, -1, k / k.sum())


@fx("sharpen", "Sharpen", "Blur & sharpen", amount=num("Amount", 0.5, 0, 3), radius=num("Radius", 1.5, 0.5, 10, 0.1))
def _(l, p, c):
    l.rgb = cv2.addWeighted(l.rgb, 1 + p["amount"], blur(l.rgb, max(0.4, p["radius"] * c.px)), -p["amount"], 0)


@fx("tilt_shift", "Tilt-shift", "Blur & sharpen", centre=num("Focus position", 0.5, 0, 1), size=num("Focus size", 0.25, 0.02, 1), radius=num("Blur", 14, 0, 60))
def _(l, p, c):
    h, w = l.rgb.shape[:2]
    d = np.clip((np.abs(np.linspace(0, 1, h, dtype=np.float32) - p["centre"]) - p["size"] / 2) / 0.2, 0, 1)
    l.rgb = mix(l.rgb, blur(l.rgb, p["radius"] * c.px), np.repeat(d[:, None], w, 1))


@fx("denoise_video", "Reduce picture noise", "Blur & sharpen", strength=num("Strength", 0.4, 0, 1))
def _(l, p, c):
    if p["strength"] > 0:
        l.rgb = mix(l.rgb, cv2.bilateralFilter(l.rgb, 5, 10 + 40 * p["strength"], 3), min(1.0, 0.4 + p["strength"]))


# ---------------------------------------------------------------- light and film
@fx("glow", "Glow", "Light & film", threshold=num("Threshold", 0.65, 0, 1), radius=num("Radius", 30, 1, 120), intensity=num("Intensity", 0.6, 0, 2))
def _(l, p, c):
    t = int(p["threshold"] * 255)
    hi = cv2.subtract(l.rgb, (t, t, t, 0))
    l.rgb = cv2.addWeighted(l.rgb, 1, blur(hi, p["radius"] * c.px), p["intensity"] * 255 / max(20, 255 - t), 0)


@fx("grain", "Film grain", "Light & film", amount=num("Amount", 0.25, 0, 1), size=num("Size", 1.4, 0.5, 5, 0.1))
def _(l, p, c):
    h, w = l.rgb.shape[:2]
    s = max(1.0, p["size"] * c.px)
    n = cv2.resize(_noise((int(h / s) + 1, int(w / s) + 1), c.frame), (w, h), interpolation=cv2.INTER_LINEAR) * (p["amount"] * 26)
    l.rgb = cv2.add(l.rgb, cv2.merge([n, n, n]), dtype=cv2.CV_8U)


@fx("vignette", "Vignette", "Light & film", amount=num("Amount", 0.45, -1, 1), size=num("Size", 0.55, 0, 1), softness=num("Softness", 0.5, 0.05, 1))
def _(l, p, c):
    r = _radial(*l.rgb.shape[:2])
    m = np.clip((r - p["size"]) / max(0.05, p["softness"]), 0, 1)
    m = m * m * (3 - 2 * m) * abs(p["amount"])
    l.rgb = mix(l.rgb, np.full_like(l.rgb, 0 if p["amount"] >= 0 else 255), m)


@fx("light_leak", "Light leak", "Light & film", intensity=num("Intensity", 0.5, 0, 1), hue=num("Hue", 22, 0, 360), speed=num("Speed", 0.5, 0, 3))
def _(l, p, c):
    h, w = 54, 96
    y, x = np.mgrid[0:h, 0:w].astype(np.float32) / np.array([[[h]], [[w]]], np.float32)
    o = np.zeros((h, w, 3), np.float32)
    for i in range(3):
        a = c.t * p["speed"] * (0.5 + 0.23 * i) + i * 2.1
        d = np.hypot(x - (0.5 + 0.65 * math.cos(a)), (y - (0.5 + 0.5 * math.sin(a * 1.3))) * 0.8)
        col = cv2.cvtColor(np.array([[[(p["hue"] + i * 14) % 360, 0.85, 1.0]]], np.float32), cv2.COLOR_HSV2RGB)[0, 0]
        o += np.exp(-(d / 0.42) ** 2)[..., None] * col * 0.6
    leak = cv2.resize((np.clip(o * p["intensity"], 0, 1) * 255).astype(np.uint8), l.rgb.shape[1::-1], interpolation=cv2.INTER_CUBIC)
    l.rgb = 255 - cv2.multiply(255 - l.rgb, 255 - leak, scale=1 / 255)


@fx("letterbox", "Cinema bars", "Light & film", ratio=num("Ratio", 2.39, 1, 3))
def _(l, p, c):
    h, w = l.rgb.shape[:2]
    b = int((h - w / p["ratio"]) / 2)
    if b > 0:
        l.rgb = l.rgb.copy()
        l.rgb[:b] = l.rgb[h - b:] = 0


@fx("old_film", "Old film", "Light & film", amount=num("Amount", 0.6, 0, 1))
def _(l, p, c):
    r, a = np.random.default_rng(c.frame // 2), p["amount"]
    g = cv2.cvtColor(l.rgb, cv2.COLOR_RGB2GRAY)
    sep = cv2.merge([cv2.convertScaleAbs(g, alpha=k, beta=o) for k, o in ((1.05, 12), (0.95, 6), (0.75, 0))])
    out = cv2.convertScaleAbs(mix(l.rgb, sep, a), alpha=1 + (r.random() - 0.5) * 0.14 * a)
    h, w = g.shape
    for _ in range(int(5 * a)):
        x = int(r.random() * w)
        cv2.line(out, (x, 0), (x + int(r.integers(-3, 4)), h), (225, 215, 200), 1, cv2.LINE_AA)
        cv2.circle(out, (int(r.random() * w), int(r.random() * h)), max(1, int(3 * c.px)), (30, 25, 20), -1, cv2.LINE_AA)
    l.rgb = out


# ---------------------------------------------------------------- stylise
@fx("glitch", "Glitch", "Stylise", amount=num("Amount", 0.5, 0, 1), rate=num("Changes per second", 8, 1, 30))
def _(l, p, c):
    r = np.random.default_rng(int(c.t * p["rate"]) + 7)
    a, (h, w) = p["amount"], l.rgb.shape[:2]
    d = int(w * 0.02 * a * r.random()) + 1
    out = np.dstack([np.roll(l.rgb[..., 0], d, 1), l.rgb[..., 1], np.roll(l.rgb[..., 2], -d, 1)])
    for _ in range(int(9 * a)):
        y, n = int(r.random() * h), max(2, int(r.random() * h * 0.07))
        out[y:y + n] = np.roll(out[y:y + n], int((r.random() - 0.5) * w * 0.22 * a), 1)
    l.rgb = np.ascontiguousarray(out)


@fx("rgb_split", "Colour split", "Stylise", distance=num("Distance", 8, 0, 60), angle=num("Angle", 0, -180, 180))
def _(l, p, c):
    dx, dy = p["distance"] * c.px * math.cos(math.radians(p["angle"])), p["distance"] * c.px * math.sin(math.radians(p["angle"]))
    s = l.rgb.shape[1::-1]
    sh = lambda i, k: cv2.warpAffine(l.rgb[..., i], np.float32([[1, 0, k * dx], [0, 1, k * dy]]), s, borderMode=cv2.BORDER_REPLICATE)
    l.rgb = cv2.merge([sh(0, 1), l.rgb[..., 1].copy(), sh(2, -1)])


@fx("pixelate", "Pixelate", "Stylise", size=num("Block size", 24, 2, 200))
def _(l, p, c):
    l.rgb = _pix(l.rgb, p["size"] * c.px)


def _pix(img, s):
    h, w = img.shape[:2]
    s = max(1, s)
    return cv2.resize(cv2.resize(img, (max(1, round(w / s)), max(1, round(h / s))), interpolation=cv2.INTER_AREA), (w, h), interpolation=cv2.INTER_NEAREST)


@fx("mirror", "Mirror", "Stylise", mode=choice("Mode", "left to right", ["left to right", "right to left", "top to bottom", "bottom to top", "four-way"]))
def _(l, p, c):
    def half(img):
        o = img.copy()
        h, w = o.shape[:2]
        m = p["mode"]
        if m in ("left to right", "four-way"):
            o[:, w - w // 2:] = o[:, :w // 2][:, ::-1]
        if m == "right to left":
            o[:, :w // 2] = o[:, w - w // 2:][:, ::-1]
        if m in ("top to bottom", "four-way"):
            o[h - h // 2:] = o[:h // 2][::-1]
        if m == "bottom to top":
            o[:h // 2] = o[h - h // 2:][::-1]
        return o
    l.rgb = half(l.rgb)
    if l.a is not None:
        l.a = half(l.a)


@fx("posterize", "Posterise", "Stylise", levels=num("Levels", 6, 2, 32))
def _(l, p, c):
    n = int(p["levels"]) - 1
    l.rgb = cv2.LUT(l.rgb, (np.round(np.arange(256) / 255 * n) / n * 255).astype(np.uint8))


@fx("invert", "Invert", "Stylise", amount=num("Amount", 1, 0, 1))
def _(l, p, c):
    l.rgb = mix(l.rgb, 255 - l.rgb, p["amount"])


@fx("lens", "Lens distortion", "Stylise", amount=num("Amount", 0.2, -1, 1), zoom=num("Zoom", 1, 0.5, 2))
def _(l, p, c):
    h, w = l.rgb.shape[:2]
    mx, my = _lens(h, w, round(p["amount"], 3), round(p["zoom"], 3))
    l.rgb = cv2.remap(l.rgb, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    if l.a is not None:
        l.a = cv2.remap(l.a, mx, my, cv2.INTER_LINEAR)


@lru_cache(4)
def _lens(h, w, k, z):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    nx, ny = (x - w / 2) / (w / 2), (y - h / 2) / (w / 2)
    f = (1 + k * 0.6 * (nx * nx + ny * ny)) / z
    return (nx * f * w / 2 + w / 2).astype(np.float32), (ny * f * w / 2 + h / 2).astype(np.float32)


# ---------------------------------------------------------------- keying and people
@fx("chroma_key", "Green screen (chroma key)", "Keying", color=colour("Key colour", "#00b140"), tolerance=num("Tolerance", 0.28, 0.01, 1), softness=num("Edge softness", 0.12, 0.005, 0.6),
    spill=num("Spill removal", 0.7, 0, 1))
def _(l, p, c):
    k = np.array([[hex_rgb(p["color"])]], np.uint8)
    kc = cv2.cvtColor(k, cv2.COLOR_RGB2YCrCb)[0, 0, 1:].astype(np.float32)
    y = cv2.cvtColor(l.rgb, cv2.COLOR_RGB2YCrCb)
    d = np.hypot(y[..., 1].astype(np.float32) - kc[0], y[..., 2].astype(np.float32) - kc[1]) / 128
    a = np.clip((d - p["tolerance"]) / p["softness"], 0, 1)
    a = cv2.GaussianBlur(a, (0, 0), max(0.5, 0.8 * c.px))
    if p["spill"]:
        ch = int(np.argmax(k[0, 0]))
        o = [i for i in range(3) if i != ch]
        cap = cv2.max(l.rgb[..., o[0]], l.rgb[..., o[1]])
        l.rgb = l.rgb.copy()
        l.rgb[..., ch] = mix(l.rgb[..., ch], cv2.min(l.rgb[..., ch], cap), p["spill"])
    l.a = a if l.a is None else l.a * a


def _person(l, p, c):
    from . import models
    m = models.person_mask(l.rgb)
    m = np.clip((m - p["threshold"]) / 0.25 + 0.5, 0, 1)
    return cv2.GaussianBlur(m, (0, 0), max(0.5, p["feather"] * c.px)).astype(np.float32)


@fx("remove_background", "Remove background", "Keying", note="Works on people. Needs the segmentation model.", threshold=num("Threshold", 0.5, 0.1, 0.9), feather=num("Feather", 3, 0, 40))
def _(l, p, c):
    m = _person(l, p, c)
    l.a = m if l.a is None else l.a * m


@fx("background_blur", "Blur background", "Keying", note="Keeps people sharp. Needs the segmentation model.", radius=num("Blur", 24, 1, 100), threshold=num("Threshold", 0.5, 0.1, 0.9),
    feather=num("Feather", 6, 0, 40))
def _(l, p, c):
    l.rgb = mix(blur(l.rgb, p["radius"] * c.px), l.rgb, _person(l, p, c))


# ---------------------------------------------------------------- privacy
def _hide(l, boxes, mode, strength, pad, px, ellipse=True):
    """Irreversibly hide regions: the picture inside is reduced to a handful of blocks before any smoothing."""
    if not boxes:
        return
    H, W = l.rgb.shape[:2]
    out = l.rgb.copy()
    for x, y, w, h in boxes:
        x0, y0 = int(max(0, (x - w * pad) * W)), int(max(0, (y - h * pad * 1.4) * H))
        x1, y1 = int(min(W, (x + w * (1 + pad)) * W)), int(min(H, (y + h * (1 + pad)) * H))
        if x1 - x0 < 2 or y1 - y0 < 2:
            continue
        roi = out[y0:y1, x0:x1]
        n = max(3, int(12 - 9 * strength))
        s = cv2.resize(roi, (n, n), interpolation=cv2.INTER_AREA)
        hid = cv2.resize(s, (x1 - x0, y1 - y0), interpolation=cv2.INTER_NEAREST if mode == "pixelate" else cv2.INTER_CUBIC)
        if mode == "black":
            hid = np.zeros_like(roi)
        if ellipse:
            m = np.zeros(roi.shape[:2], np.float32)
            cv2.ellipse(m, ((x1 - x0) // 2, (y1 - y0) // 2), ((x1 - x0) // 2, (y1 - y0) // 2), 0, 0, 360, 1, -1, cv2.LINE_AA)
            hid = mix(roi, hid, m)
        out[y0:y1, x0:x1] = hid
    l.rgb = out


@lru_cache(32)
def _tracks(path, _m):
    with open(path) as f:
        return json.load(f)["tracks"]


def tracked_boxes(media, kind, t, skip=(), hold=0.5):
    """Interpolated boxes at source time t. Tracks are held briefly past their ends, because missing one frame would reveal a face."""
    p = cache("analysis", media["fp"], kind + ".json")
    if not p.exists():
        return []
    out = []
    for tr in _tracks(str(p), p.stat().st_mtime):
        s = tr["s"]
        if tr["id"] in skip or t < s[0][0] - hold or t > s[-1][0] + hold:
            continue
        ts = [q[0] for q in s]
        out.append(tuple(float(np.interp(t, ts, [q[i] for q in s])) for i in (1, 2, 3, 4)))
    return out


@fx("face_blur", "Blur faces", "Privacy", note="Uses analysed face tracks plus a live check on every frame. Always review the result before sharing.",
    mode=choice("Style", "blur", ["blur", "pixelate", "black"]), strength=num("Strength", 0.7, 0, 1), padding=num("Padding", 0.25, 0, 1), skip=hidden([]))
def _(l, p, c):
    from . import models
    boxes = tracked_boxes(c.media, "faces", c.src_t, p["skip"]) if c.media else []
    if not p["skip"]:
        s = l.rgb if l.rgb.shape[0] <= 720 else cv2.resize(l.rgb, (int(l.rgb.shape[1] * 720 / l.rgb.shape[0]), 720), interpolation=cv2.INTER_AREA)
        boxes += [b[:4] for b in models.detect_faces(s, conf=0.45)]
    _hide(l, boxes, p["mode"], p["strength"], p["padding"], c.px)


@fx("plate_blur", "Blur number plates", "Privacy", note="Needs \"Track number plates\" first. Detection is approximate: check the result and add a manual blur where needed.",
    mode=choice("Style", "blur", ["blur", "pixelate", "black"]), strength=num("Strength", 0.8, 0, 1), padding=num("Padding", 0.2, 0, 1), skip=hidden([]))
def _(l, p, c):
    _hide(l, tracked_boxes(c.media, "plates", c.src_t, p["skip"]) if c.media else [], p["mode"], p["strength"], p["padding"], c.px, False)


@fx("region_blur", "Blur a region", "Privacy", note="Position can be keyframed by hand or by motion tracking.", x=num("Centre X", 0.5, -0.2, 1.2), y=num("Centre Y", 0.5, -0.2, 1.2), w=num("Width", 0.2, 0.01, 1.5),
    h=num("Height", 0.3, 0.01, 1.5), mode=choice("Style", "blur", ["blur", "pixelate", "black"]), strength=num("Strength", 0.7, 0, 1), ellipse=boolean("Rounded", True))
def _(l, p, c):
    _hide(l, [(p["x"] - p["w"] / 2, p["y"] - p["h"] / 2, p["w"], p["h"])], p["mode"], p["strength"], 0, c.px, p["ellipse"])


# ---------------------------------------------------------------- movement: these adjust the clip's transform, so nothing is resampled twice
@geo("ken_burns", "Ken Burns", start=num("Start zoom", 1.0, 1, 3), end=num("End zoom", 1.12, 1, 3), dx=num("Pan X", 0.02, -0.5, 0.5), dy=num("Pan Y", 0, -0.5, 0.5))
def _(p, c):
    u = min(1, max(0, c.t / max(0.01, c.dur)))
    z = p["start"] + (p["end"] - p["start"]) * u
    lim = (z - 1) / 2  # never pan past the edge of the picture
    f = lambda d: max(-lim, min(lim, d * (u - 0.5)))
    return f(p["dx"]), f(p["dy"]), z, 0.0


@geo("shake", "Camera shake", amount=num("Amount", 0.3, 0, 2), speed=num("Speed", 6, 0.5, 30, 0.5))
def _(p, c):
    s = lambda k: math.sin(c.t * p["speed"] * k[0] + k[1]) * 0.6 + math.sin(c.t * p["speed"] * k[0] * 2.3 + k[1] * 3) * 0.4
    a = p["amount"] * 0.02
    return s((1.7, 0.3)) * a, s((2.1, 1.7)) * a, 1 + a * 2.4, s((1.3, 4.0)) * p["amount"] * 0.8


@geo("pulse_zoom", "Animated zoom", amount=num("Amount", 0.12, 0, 1), period=num("Every (seconds)", 1, 0.1, 10), decay=num("Snap", 6, 1, 20))
def _(p, c):
    return 0, 0, 1 + p["amount"] * math.exp(-(c.t % p["period"]) * p["decay"]), 0


@geo("zoom_in", "Slow zoom", start=num("Start", 1, 0.5, 4), end=num("End", 1.15, 0.5, 4))
def _(p, c):
    return 0, 0, p["start"] + (p["end"] - p["start"]) * min(1, max(0, c.t / max(0.01, c.dur))), 0


@geo("spin", "Rotate over time", speed=num("Degrees per second", 20, -720, 720))
def _(p, c):
    return 0, 0, 1, c.t * p["speed"]


@lru_cache(16)
def _stab(path):
    d = np.load(path)
    return d["t"], d["p"]


@lru_cache(16)
def _smooth(path, sigma):
    from scipy.ndimage import gaussian_filter1d
    t, q = _stab(path)
    fps = (len(t) - 1) / max(1e-3, t[-1] - t[0])
    return t, gaussian_filter1d(q, max(1, sigma * fps), axis=0, mode="nearest") - q


@geo("stabilise", "Stabilise", strength=num("Smoothness", 0.5, 0.05, 1), zoom=num("Crop zoom", 1.06, 1, 1.5), data=hidden(""))
def _(p, c):
    if not p["data"]:
        return 0, 0, 1, 0
    f = cache("analysis", p["data"])
    if not f.exists():
        return 0, 0, 1, 0
    t, d = _smooth(str(f), round(p["strength"] * 1.6, 2))
    lim = (p["zoom"] - 1) / 2
    dx, dy, da = (float(np.interp(c.src_t, t, d[:, i])) for i in range(3))
    return max(-lim, min(lim, dx)), max(-lim, min(lim, dy)), p["zoom"], math.degrees(da)


def describe() -> list:
    return [dict(id=e.id, label=e.label, group=e.group, params=e.params, note=e.note) for e in REGISTRY.values()]
