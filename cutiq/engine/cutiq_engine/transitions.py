"""Transitions. a and b are (rgb uint8, alpha float32) at canvas size; p runs 0..1 after easing."""
from __future__ import annotations
import math
import cv2, numpy as np
from .effects import blur

DEFAULTS = dict(type="dissolve", dur=15, dir="left", ease="inout", intensity=0.6)
REGISTRY: dict = {}
DIRS = dict(left=(-1, 0), right=(1, 0), up=(0, -1), down=(0, 1))


def tr(id, label, directional=False):
    def d(f):
        REGISTRY[id] = dict(id=id, label=label, directional=directional, fn=f)
        return f
    return d


def mixl(a, b, w):
    """Blend two RGBA layers; w is a scalar or a map of b's weight."""
    (ar, aa), (br, ba) = a, b
    w = np.full(aa.shape, w, np.float32) if np.isscalar(w) else w.astype(np.float32)
    wa, wb = (1 - w) * aa, w * ba
    al = wa + wb
    if al.min() > 0.999:
        return cv2.blendLinear(ar, br, wa, wb), al
    return cv2.blendLinear(ar, br, wa / np.maximum(al, 1e-5), wb / np.maximum(al, 1e-5)), al


def move(x, m):
    s = x[0].shape[1::-1]
    m = np.float32(m)
    return cv2.warpAffine(x[0], m, s, borderMode=cv2.BORDER_REPLICATE), cv2.warpAffine(x[1], m, s)


def over(top, bot):
    (tr_, ta), (br, ba) = top, bot
    al = ta + ba * (1 - ta)
    k = ta / np.maximum(al, 1e-5)
    return cv2.blendLinear(tr_, br, k, 1 - k), al


def zoomm(x, z, ang=0.0):
    h, w = x[1].shape
    return move(x, cv2.getRotationMatrix2D((w / 2, h / 2), ang, z))


def solid(x, v):
    return np.full_like(x[0], v), np.ones_like(x[1])


bump = lambda p: math.sin(math.pi * p)


@tr("dissolve", "Cross dissolve")
def _(a, b, p, k):
    return mixl(a, b, p)


@tr("fade_black", "Fade to black")
def _(a, b, p, k):
    return mixl(a, solid(a, 0), p * 2) if p < 0.5 else mixl(solid(b, 0), b, p * 2 - 1)


@tr("fade_white", "Fade to white")
def _(a, b, p, k):
    return mixl(a, solid(a, 255), p * 2) if p < 0.5 else mixl(solid(b, 255), b, p * 2 - 1)


@tr("flash", "Flash")
def _(a, b, p, k):
    x = b if p > 0.25 else a
    return mixl(x, solid(x, 255), max(0.0, 1 - abs(p - 0.25) / (0.25 if p < 0.25 else 0.75)) * (0.4 + 0.6 * k["intensity"]))


@tr("zoom", "Zoom")
def _(a, b, p, k):
    z = 1 + 1.6 * k["intensity"]
    return mixl(zoomm(a, 1 + (z - 1) * p), zoomm(b, 1 + (z - 1) * 0.35 * (1 - p)), max(0, min(1, (p - 0.3) / 0.4)))


def _shift(x, dx, dy):
    h, w = x[1].shape
    return move(x, [[1, 0, dx * w], [0, 1, dy * h]])


@tr("push", "Push", True)
def _(a, b, p, k):
    dx, dy = DIRS[k["dir"]]
    return over(_shift(b, -dx * (1 - p), -dy * (1 - p)), _shift(a, dx * p, dy * p))


@tr("slide", "Slide", True)
def _(a, b, p, k):
    dx, dy = DIRS[k["dir"]]
    return over(_shift(b, -dx * (1 - p), -dy * (1 - p)), a)


@tr("swipe", "Swipe", True)
def _(a, b, p, k):
    h, w = a[1].shape
    dx, dy = DIRS[k["dir"]]
    g = np.repeat(np.linspace(0, 1, w, dtype=np.float32)[None], h, 0) if dx else np.repeat(np.linspace(0, 1, h, dtype=np.float32)[:, None], w, 1)
    g = 1 - g if dx + dy < 0 else g
    s = 0.02 + 0.25 * (1 - k["intensity"])
    return mixl(a, b, np.clip((p * (1 + s) - g) / s, 0, 1))


def _dirblur(img, n, horiz):
    n = int(n) | 1
    return img if n < 3 else cv2.blur(img, (n, 1) if horiz else (1, n))


@tr("whip", "Whip pan", True)
def _(a, b, p, k):
    dx, dy = DIRS[k["dir"]]
    r, al = over(_shift(b, -dx * (1 - p), -dy * (1 - p)), _shift(a, dx * p, dy * p))
    return _dirblur(r, bump(p) * al.shape[1] * 0.25 * k["intensity"], dx != 0), al


@tr("seamless", "Seamless zoom blur")
def _(a, b, p, k):
    z = 1 + 2.2 * k["intensity"]
    r, al = zoomm(a, z ** (p * 1.2)) if p < 0.5 else zoomm(b, 1 + (z - 1) * 0.5 * (1 - p) ** 2)
    return blur(r, bump(p) * al.shape[0] * 0.02 * (0.5 + k["intensity"])), al


@tr("blur", "Blur")
def _(a, b, p, k):
    r, al = mixl(a, b, max(0, min(1, (p - 0.35) / 0.3)))
    return blur(r, bump(p) * al.shape[0] * 0.05 * (0.3 + k["intensity"])), al


@tr("film_burn", "Film burn")
def _(a, b, p, k):
    h, w = a[1].shape
    y, x = np.mgrid[0:36, 0:64].astype(np.float32)
    n = np.sin(x * 0.19 + 1.3) * np.cos(y * 0.23 + x * 0.07) * 0.5 + 0.5
    g = cv2.resize((x / 64 * 0.6 + n * 0.4).astype(np.float32), (w, h), interpolation=cv2.INTER_CUBIC)
    r, al = mixl(a, b, np.clip((p * 1.5 - g) / 0.25, 0, 1))
    e = np.exp(-((p * 1.5 - g - 0.12) / 0.2) ** 2) * bump(p) * (0.6 + 0.8 * k["intensity"])
    burn = (np.clip(np.dstack([e * 1.5, e * 0.75, e * 0.2]), 0, 1) * 255).astype(np.uint8)
    return cv2.add(r, burn), al


@tr("glitch", "Glitch")
def _(a, b, p, k):
    q = int(p * 12)
    rng = np.random.default_rng(q + 3)
    x = b if rng.random() < p else a
    r, (h, w), s = x[0].copy(), x[1].shape, bump(p) * k["intensity"]
    d = int(w * 0.06 * s)
    r[..., 0], r[..., 2] = np.roll(r[..., 0], d, 1), np.roll(r[..., 2], -d, 1)
    for _ in range(int(14 * s)):
        y, n = int(rng.random() * h), max(2, int(rng.random() * h * 0.08))
        r[y:y + n] = np.roll(r[y:y + n], int((rng.random() - 0.5) * w * 0.4 * s), 1)
    return r, x[1]


@tr("spin", "Spin")
def _(a, b, p, k):
    ang = 180 * (0.4 + k["intensity"])
    r, al = zoomm(a, 1 + p * 1.4, ang * p) if p < 0.5 else zoomm(b, 1 + (1 - p) * 1.4, -ang * (1 - p))
    return blur(r, bump(p) * al.shape[0] * 0.012), al


def _mask(a, b, d, p, k):
    s = 0.01 + 0.2 * (1 - k["intensity"])
    return mixl(a, b, np.clip((p * (1 + s) - d) / s, 0, 1))


@tr("iris", "Circle mask")
def _(a, b, p, k):
    h, w = a[1].shape
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return _mask(a, b, np.hypot(x - w / 2, y - h / 2) / math.hypot(w / 2, h / 2), p, k)


@tr("clock", "Clock mask")
def _(a, b, p, k):
    h, w = a[1].shape
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return _mask(a, b, (np.arctan2(x - w / 2, h / 2 - y) / (2 * math.pi)) % 1, p, k)


@tr("match", "Match cut")
def _(a, b, p, k):
    """Aligns the outgoing picture to the incoming one, so the shared shape appears to stay still."""
    sm = lambda im: cv2.resize(cv2.cvtColor(im, cv2.COLOR_RGB2GRAY), (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)
    (dx, dy), resp = cv2.phaseCorrelate(sm(a[0]), sm(b[0]), cv2.createHanningWindow((160, 90), cv2.CV_32F))
    lim = 0.18 * k["intensity"]
    dx, dy = max(-lim, min(lim, dx / 160)), max(-lim, min(lim, dy / 90))
    z = 1 + 2 * max(abs(dx), abs(dy))
    h, w = a[1].shape
    f = lambda x, u: move(x, [[1 + (z - 1) * bump(p), 0, u * dx * w - (z - 1) * bump(p) * w / 2], [0, 1 + (z - 1) * bump(p), u * dy * h - (z - 1) * bump(p) * h / 2]])
    return mixl(f(a, p), f(b, p - 1), p)


def describe():
    return [dict(id=t["id"], label=t["label"], directional=t["directional"]) for t in REGISTRY.values()]
