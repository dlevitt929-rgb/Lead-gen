"""Colour science. Every per-pixel grade is baked into one 33-point 3D LUT, so cost does not depend on how many controls are used."""
from __future__ import annotations
import json, os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import cv2, numpy as np
from PIL import Image, ImageFilter

N = 33
_pool = ThreadPoolExecutor(4, thread_name_prefix="lut")
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def grid(n: int = N) -> np.ndarray:
    """Identity LUT as (n*n*n, 3) RGB with red varying fastest: the order used by both .cube files and Pillow."""
    v = np.linspace(0, 1, n, dtype=np.float32)
    b, g, r = np.meshgrid(v, v, v, indexing="ij")
    return np.stack([r, g, b], -1).reshape(-1, 3)


def to_filter(tab: np.ndarray) -> ImageFilter.Color3DLUT:
    n = round(len(tab) ** (1 / 3))
    return ImageFilter.Color3DLUT(n, np.clip(tab, 0, 1).astype(np.float32).ravel())


def apply_lut(img: np.ndarray, lut) -> np.ndarray:
    rgb = img[..., :3]
    h = rgb.shape[0]
    if h < 200:
        out = np.asarray(Image.fromarray(np.ascontiguousarray(rgb)).filter(lut))
    else:
        cuts = [h * i // 4 for i in range(5)]
        out = np.concatenate(list(_pool.map(lambda i: np.asarray(Image.fromarray(np.ascontiguousarray(rgb[cuts[i]:cuts[i + 1]])).filter(lut)), range(4))))
    return np.dstack([out, img[..., 3]]) if img.shape[2] == 4 else out


# ---------------------------------------------------------------- camera / HDR input transforms to Rec.709
def _bt2020_to_709(x):
    return x @ np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]], np.float32).T


def _tone(x):
    """Filmic shoulder: linear to 60%, then rolls off so highlights reach white smoothly. 1.0 = SDR reference white."""
    k = 0.6
    y = np.maximum(x.max(-1, keepdims=True), 1e-6)
    m = np.where(y <= k, y, k + (1 - k) * (1 - np.exp(-(y - k) / (1 - k) * 0.75)))
    return x * (m / y)


def _gamma709(x):
    return np.power(np.clip(x, 0, 1), 1 / 2.2)


def _hlg(e):
    a, b, c = 0.17883277, 0.28466892, 0.55991073
    lin = np.where(e <= 0.5, e * e / 3, (np.exp((e - c) / a) + b) / 12)
    y = lin @ np.array([0.2627, 0.6780, 0.0593], np.float32)
    return lin * np.power(np.maximum(y, 1e-6), 0.2)[:, None] * 1000 / 203


def _pq(e):
    m1, m2, c1, c2, c3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875
    p = np.power(e, 1 / m2)
    return np.power(np.maximum(p - c1, 0) / (c2 - c3 * p), 1 / m1) * 10000 / 203


def _apple_log(p):
    r0, rt, c, beta, gam, delta = -0.05641088, 0.01, 47.28711236, 0.00964052, 0.08550479, 0.69336945
    pt = c * (rt - r0) ** 2
    return np.maximum(0, np.where(p >= pt, np.exp2((p - delta) / gam) - beta, np.sqrt(np.maximum(p, 0) / c) + r0))


def _slog3(p):
    return np.maximum(0, np.where(p >= 171.2102946929 / 1023, np.power(10, (p * 1023 - 420) / 261.5) * 0.19 - 0.01,
                                  (p * 1023 - 95) * 0.01125 / (171.2102946929 - 95)))


@lru_cache(8)
def input_lut(space: str):
    f = {"hlg": _hlg, "pq": _pq, "applelog": lambda e: _apple_log(e) * 1.6, "slog3": lambda e: _slog3(e) * 1.6}.get(space)
    if not f:
        return None
    return to_filter(_gamma709(np.clip(_tone(np.maximum(0, _bt2020_to_709(f(grid(N))))), 0, 1)))


# ---------------------------------------------------------------- grading
GRADE_DEFAULTS = dict(
    exposure=0, brightness=0, contrast=0, temperature=0, tint=0, saturation=0, vibrance=0, highlights=0, shadows=0, whites=0, blacks=0,
    gamma=0, lift=[0, 0, 0, 0], mid=[0, 0, 0, 0], gain=[0, 0, 0, 0],  # wheels: r, g, b offsets and a master
    curves=dict(m=[], r=[], g=[], b=[]), hue_sat=[], hsl={}, lut="", lut_intensity=1.0, match=None)
HUES = dict(red=0, orange=30, yellow=60, green=120, aqua=180, blue=230, purple=275, magenta=320)


def is_neutral(g: dict | None) -> bool:
    if not g:
        return True
    return all(k not in GRADE_DEFAULTS or v == GRADE_DEFAULTS[k] or not np.any(_flat(v)) and k not in ("lut", "match", "lut_intensity") for k, v in g.items() if k != "enabled" and k != "lut_intensity") or g.get("enabled") is False


def _flat(v):
    if isinstance(v, dict):
        return [x for y in v.values() for x in (_flat(y) or [0])] or [0]
    if isinstance(v, (list, tuple)):
        return [x for y in v for x in (_flat(y) or [0])] or [0]
    return [v] if isinstance(v, (int, float)) else [1 if v else 0]


def curve(points, x):
    """Monotone cubic through control points, so curves never overshoot between them."""
    from scipy.interpolate import PchipInterpolator
    pts = sorted({round(float(p[0]), 4): float(p[1]) for p in points}.items())
    if len(pts) < 2:
        return x
    xs, ys = zip(*pts)
    return np.clip(PchipInterpolator(xs, ys, extrapolate=False)(np.clip(x, xs[0], xs[-1])), 0, 1).astype(np.float32)


def grade_table(g: dict, n: int = N) -> np.ndarray:
    x = grid(n).copy()
    v = lambda k: float(g.get(k, 0) or 0)
    m = g.get("match")
    if m:  # shot matching: per-channel mean/deviation transfer in Lab, blended by strength
        lab = cv2.cvtColor(x.reshape(-1, 1, 3), cv2.COLOR_RGB2Lab).reshape(-1, 3)
        s, t = np.array(m["src"], np.float32), np.array(m["dst"], np.float32)
        out = (lab - s[0]) * np.clip(t[1] / np.maximum(s[1], 1), 0.6, 1.6) + t[0]
        w = float(m.get("strength", 0.8))
        x = np.clip(cv2.cvtColor((lab * (1 - w) + out * w).astype(np.float32).reshape(-1, 1, 3), cv2.COLOR_Lab2RGB).reshape(-1, 3), 0, 1)
    if v("temperature") or v("tint") or v("exposure"):
        lin = np.power(x, 2.2)
        t, ti = v("temperature") / 100, v("tint") / 100
        k = np.array([1 + 0.35 * t, 1 - 0.18 * ti, 1 - 0.35 * t], np.float32)
        k[0] += 0.09 * ti
        k[2] += 0.09 * ti
        k /= (k * LUMA).sum()
        x = np.power(np.maximum(lin * k * 2 ** v("exposure"), 0), 1 / 2.2)
        x = np.where(x > 0.9, 0.9 + 0.1 * (1 - np.exp(-(x - 0.9) / 0.1)), x)  # soft clip instead of hard clipping
    if v("brightness"):
        x = x + v("brightness") / 100 * 0.4
    if v("contrast"):
        c = v("contrast") / 100
        x = np.clip(x, 0, 1)
        if c > 0:
            s = 1 / (1 + np.exp(-(x - 0.45) * 7))
            lo, hi = 1 / (1 + np.exp(0.45 * 7)), 1 / (1 + np.exp(-0.55 * 7))
            x = x * (1 - c) + (s - lo) / (hi - lo) * c
        else:
            x = 0.45 + (x - 0.45) * (1 + c * 0.8)
    y = np.clip(x @ LUMA, 0, 1)[:, None]
    zones = dict(shadows=np.clip(1 - y / 0.5, 0, 1) ** 1.2 * np.clip(y / 0.06, 0, 1), highlights=np.clip((y - 0.45) / 0.55, 0, 1) ** 1.2,
                 blacks=np.clip(1 - y / 0.25, 0, 1) ** 2, whites=np.clip((y - 0.72) / 0.28, 0, 1) ** 1.5)
    amt = dict(shadows=0.28, highlights=0.28, blacks=0.16, whites=0.18)
    for k, w in zones.items():
        if v(k):
            x = x + w * v(k) / 100 * amt[k]
    lift, mid, gain = (np.array(g.get(k) or [0, 0, 0, 0], np.float32) for k in ("lift", "mid", "gain"))
    if lift.any() or mid.any() or gain.any() or v("gamma"):
        x = np.clip(x, 0, 1.5)
        x = x * (1 + (gain[:3] + gain[3]) * 0.6)
        x = x + (lift[:3] + lift[3]) * 0.35 * (1 - np.clip(x, 0, 1))
        x = np.power(np.maximum(x, 0), 1 / np.clip(1 + (mid[:3] + mid[3]) * 0.8 + v("gamma") / 100, 0.2, 5))
    x = np.clip(x, 0, 1)
    cv = g.get("curves") or {}
    for i, ch in enumerate("rgb"):
        if cv.get("m"):
            x[:, i] = curve(cv["m"], x[:, i])
        if cv.get(ch):
            x[:, i] = curve(cv[ch], x[:, i])
    if v("saturation") or v("vibrance"):
        y = (x @ LUMA)[:, None]
        sat = x.max(1, keepdims=True) - x.min(1, keepdims=True)
        skin = np.clip(1 - np.abs(_hue(x) - 25) / 25, 0, 1)[:, None]  # vibrance protects skin tones
        x = np.clip(y + (x - y) * np.maximum(0, 1 + v("saturation") / 100 + v("vibrance") / 100 * (1 - sat) * (1 - 0.6 * skin)), 0, 1)
    hsl, hs = {k: a for k, a in (g.get("hsl") or {}).items() if any(a)}, g.get("hue_sat")
    if hsl or hs:
        hls = cv2.cvtColor(x.reshape(-1, 1, 3).astype(np.float32), cv2.COLOR_RGB2HLS).reshape(-1, 3)
        h0 = hls[:, 0].copy()
        for name, (dh, ds, dl) in hsl.items():
            d = np.abs((h0 - HUES[name] + 180) % 360 - 180)
            w = np.clip(1 - d / 40, 0, 1) * np.clip(hls[:, 2] / 0.1, 0, 1)
            hls[:, 0] += w * dh * 0.45
            hls[:, 1] = np.clip(hls[:, 1] * (1 + w * dl / 100 * 0.6), 0, 1)
            hls[:, 2] = np.clip(hls[:, 2] * (1 + w * ds / 100), 0, 1)
        if hs:  # hue-versus-saturation curve: points are [hue 0-360, multiplier 0-2]
            p = sorted(hs)
            xs, ys = np.array([q[0] for q in p]), np.array([q[1] for q in p])
            hls[:, 2] = np.clip(hls[:, 2] * np.interp(h0, xs, ys, period=360), 0, 1)
        hls[:, 0] %= 360
        x = np.clip(cv2.cvtColor(hls.reshape(-1, 1, 3).astype(np.float32), cv2.COLOR_HLS2RGB).reshape(-1, 3), 0, 1)
    if g.get("lut"):
        tab = load_cube(g["lut"], os.path.getmtime(g["lut"]) if os.path.exists(g["lut"]) else 0)
        w = float(g.get("lut_intensity", 1))
        x = x * (1 - w) + sample(tab, x) * w
    return np.clip(x, 0, 1).astype(np.float32)


def _hue(x):
    return cv2.cvtColor(x.reshape(-1, 1, 3).astype(np.float32), cv2.COLOR_RGB2HSV)[:, 0, 0]


@lru_cache(128)
def _grade_filter(key: str):
    return to_filter(grade_table(json.loads(key)))


def apply_grade(img: np.ndarray, g: dict | None) -> np.ndarray:
    if is_neutral(g):
        return img
    return apply_lut(img, _grade_filter(json.dumps(g, sort_keys=True)))


def sample(tab: np.ndarray, x: np.ndarray) -> np.ndarray:
    """Trilinear lookup of colours x in a cube table."""
    from scipy.ndimage import map_coordinates
    n = round(len(tab) ** (1 / 3))
    c = tab.reshape(n, n, n, 3)
    co = (np.clip(x, 0, 1) * (n - 1))[:, ::-1].T
    return np.stack([map_coordinates(c[..., i], co, order=1, mode="nearest") for i in range(3)], -1)


@lru_cache(16)
def load_cube(path: str, _mtime: float = 0) -> np.ndarray:
    if not os.path.exists(path):
        raise FileNotFoundError(f"LUT file is missing: {path}")
    n1 = n3 = 0
    rows, lo, hi = [], np.zeros(3), np.ones(3)
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            p = line.split()
            if not p or p[0][0] == "#":
                continue
            if p[0] == "LUT_3D_SIZE":
                n3 = int(p[1])
            elif p[0] == "LUT_1D_SIZE":
                n1 = int(p[1])
            elif p[0] == "DOMAIN_MIN":
                lo = np.array(p[1:4], float)
            elif p[0] == "DOMAIN_MAX":
                hi = np.array(p[1:4], float)
            elif p[0][0] in "-.0123456789":
                rows.append([float(q) for q in p[:3]])
    tab = np.array(rows, np.float32)
    if n3 and len(tab) == n3 ** 3 and 2 <= n3 <= 65:
        if np.any(lo != 0) or np.any(hi != 1):
            tab = sample(tab, (grid(n3) - lo) / (hi - lo))
        return tab
    if n1 and len(tab) == n1:
        g = grid(33)
        return np.stack([np.interp(g[:, i], np.linspace(lo[i], hi[i], n1), tab[:, i]) for i in range(3)], -1).astype(np.float32)
    raise ValueError(f"{os.path.basename(path)} is not a valid .cube LUT.")


# ---------------------------------------------------------------- automatic correction, from real pixel statistics
def lab_stats(img: np.ndarray) -> list:
    s = cv2.resize(img[..., :3], (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    lab = cv2.cvtColor(s, cv2.COLOR_RGB2Lab).reshape(-1, 3)
    return [lab.mean(0).round(3).tolist(), lab.std(0).round(3).tolist()]


def auto_grade(frames: list[np.ndarray], strength: float = 0.8, full_wb=False) -> dict:
    """Exposure, contrast range and white balance from percentiles and near-neutral pixels. full_wb removes a cast completely instead of gently."""
    wb = 95 if full_wb else 45
    px = np.concatenate([cv2.resize(f[..., :3], (160, 90), interpolation=cv2.INTER_AREA).reshape(-1, 3) for f in frames]).astype(np.float32) / 255
    y = px @ LUMA
    p2, p50, p98 = np.percentile(y, [2, 50, 98])
    g: dict = {}
    if p98 > 0.05:
        ev = np.clip(np.log2((0.44 / max(p50, 0.03)) ** 2.2) * 0.35, -1.0, 1.2)
        ev = min(ev, np.log2((0.97 / max(p98, 0.05)) ** 2.2) + 0.25) if ev > 0 else ev
        if abs(ev) > 0.08:
            g["exposure"] = round(float(ev * strength), 2)
        spread = p98 - p2
        if spread < 0.75:
            g["contrast"] = round(float(np.clip((0.78 - spread) * 60, 0, 35) * strength), 1)
        if p2 > 0.08:
            g["blacks"] = round(float(-np.clip(p2 * 180, 0, 50) * strength), 1)
    mx, mn = px.max(1), px.min(1)
    neutral = (mx - mn < (0.34 if full_wb else 0.22)) & (y > 0.2) & (y < 0.92)  # white balance uses near-grey pixels only, so coloured scenes stay coloured
    if neutral.sum() > len(px) * 0.03:
        r, gr, b = np.power(px[neutral], 2.2).mean(0)
        t = np.clip((b - r) / max(b + r, 1e-4) / 0.35 * 100, -wb, wb)
        ti = np.clip((gr - (r + b) / 2) / max(gr, 1e-4) / 0.27 * 100, -wb * 0.66, wb * 0.66)
        if abs(t) > 4:
            g["temperature"] = round(float(t if full_wb else t * strength * 0.8), 1)
        if abs(ti) > 5:
            g["tint"] = round(float(ti if full_wb else ti * strength * 0.7), 1)
    sat = float((mx - mn).mean())
    if sat < 0.14:
        g["vibrance"] = round(float((0.14 - sat) * 150 * strength), 1)
    return g


PRESETS = {
    "Natural": {}, "Documentary natural": dict(contrast=8, saturation=-6, highlights=-12, shadows=8),
    "Teal & orange": dict(contrast=14, lift=[-0.05, 0.02, 0.08, 0], gain=[0.07, 0.01, -0.06, 0], saturation=6),
    "Warm film": dict(temperature=14, contrast=10, highlights=-14, blacks=12, saturation=-6, gain=[0.03, 0.01, -0.03, 0]),
    "Cool drama": dict(temperature=-16, contrast=20, saturation=-14, shadows=-8),
    "Moody": dict(exposure=-0.25, contrast=22, saturation=-20, shadows=-14, lift=[0, 0.01, 0.03, 0]),
    "Bright & airy": dict(exposure=0.3, contrast=-8, highlights=-18, shadows=24, saturation=4),
    "Vivid": dict(contrast=16, vibrance=38, saturation=8), "Black & white": dict(saturation=-100, contrast=18),
    "Golden hour": dict(temperature=24, tint=4, vibrance=16, highlights=-8, gain=[0.05, 0.02, -0.04, 0]),
    "Night neon": dict(contrast=20, vibrance=30, lift=[0.02, -0.01, 0.07, 0], gain=[0.03, -0.01, 0.05, 0]),
    "Faded": dict(contrast=-14, blacks=34, saturation=-16),
}


# ---------------------------------------------------------------- scopes
def scopes(img: np.ndarray) -> dict:
    s = cv2.resize(img[..., :3], (256, 144), interpolation=cv2.INTER_AREA)
    y = np.clip(s.astype(np.float32) @ LUMA, 0, 255).astype(np.uint8)
    hist = [np.bincount(s[..., i].ravel(), minlength=256).tolist() for i in range(3)] + [np.bincount(y.ravel(), minlength=256).tolist()]

    def wave(ch):  # columns = picture x position, rows = level (128 bins)
        o = np.zeros((128, 256), np.int32)
        np.add.at(o, (127 - (ch >> 1), np.broadcast_to(np.arange(256), ch.shape)), 1)
        return np.clip(o * 14, 0, 255).astype(np.uint8)
    ycc = cv2.cvtColor(s, cv2.COLOR_RGB2YCrCb)
    vec = np.zeros((128, 128), np.int32)
    np.add.at(vec, (127 - (ycc[..., 1] >> 1), ycc[..., 2] >> 1), 1)
    import base64
    b = lambda a: base64.b64encode(a.tobytes()).decode()
    return dict(hist=hist, wave=b(wave(y)), parade=[b(wave(s[..., i])) for i in range(3)], vector=b(np.clip(vec * 10, 0, 255).astype(np.uint8)))
