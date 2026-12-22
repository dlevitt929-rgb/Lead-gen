"""Original background music and sound effects, synthesised on this computer. The user owns the result, so there is nothing to license."""
from __future__ import annotations
from functools import lru_cache
import numpy as np
import soundfile as sf
from scipy import signal
from .config import SR, cache

# mood: bpm, scale root (MIDI), chord degrees, minor, instruments
MOODS = {
    "ambient": dict(bpm=66, root=50, prog=[0, 4, 5, 3], minor=False, pad=1.0, pluck=0.25, bass=0.35, drums=0, label="Ambient calm"),
    "reflective": dict(bpm=72, root=57, prog=[0, 5, 2, 6], minor=True, pad=0.75, pluck=0.6, bass=0.35, drums=0, label="Reflective piano"),
    "cinematic": dict(bpm=80, root=50, prog=[0, 5, 2, 6], minor=True, pad=1.0, pluck=0.35, bass=0.8, drums=0.35, label="Cinematic rise"),
    "uplifting": dict(bpm=104, root=55, prog=[0, 4, 5, 3], minor=False, pad=0.7, pluck=0.8, bass=0.7, drums=0.55, label="Uplifting"),
    "upbeat": dict(bpm=122, root=57, prog=[5, 3, 0, 4], minor=False, pad=0.5, pluck=0.9, bass=1.0, drums=1.0, label="Upbeat pop"),
    "energetic": dict(bpm=138, root=52, prog=[0, 0, 5, 6], minor=True, pad=0.45, pluck=0.8, bass=1.1, drums=1.2, label="High energy"),
    "lofi": dict(bpm=82, root=53, prog=[1, 4, 0, 5], minor=False, pad=0.7, pluck=0.55, bass=0.8, drums=0.6, label="Lo-fi"),
    "tense": dict(bpm=92, root=48, prog=[0, 0, 5, 4], minor=True, pad=0.9, pluck=0.2, bass=0.9, drums=0.3, label="Tension"),
    "funky": dict(bpm=110, root=52, prog=[0, 3, 0, 4], minor=False, pad=0.3, pluck=1.0, bass=1.1, drums=0.9, label="Playful"),
}
STYLE_MOOD = dict(cinematic="cinematic", documentary="reflective", emotional="reflective", travel="uplifting", tiktok="upbeat", reels="upbeat", shorts="upbeat",
                  youtube="uplifting", podcast="ambient", street_interview="lofi", fitness="energetic", nightlife="energetic", luxury="lofi", funny="funky",
                  educational="ambient", business="uplifting", high_energy="energetic", minimalist="ambient")
hz = lambda m: 440 * 2 ** ((m - 69) / 12)


def _add(buf, at, x):
    i = int(at * SR)
    if i < len(buf):
        n = min(len(x), len(buf) - i)
        buf[i:i + n] += x[:n] if x.ndim == 2 else x[:n, None]


def _pad(f, d, rng):
    n, r = int((d + 1.2) * SR), SR // 4  # nothing above 6 kHz here, so synthesise at a quarter of the rate
    t = np.arange(n // 4 + 2, dtype=np.float32) / r
    out = np.zeros((len(t), 2), np.float32)
    for ch in (0, 1):
        for det in (-0.004, 0.0, 0.005):
            z = np.exp(1j * (2 * np.pi * f * (1 + det * (1 if ch else -1)) * t + rng.random() * 6.28)).astype(np.complex64)
            w = z.copy()
            for a in (1, 0.35, 0.16, 0.06):
                out[:, ch] += a * w.imag
                w *= z
    out = signal.resample_poly(out, 4, 1, axis=0)[:n]
    t = np.arange(n, dtype=np.float32) / SR
    env = np.clip(t / 0.9, 0, 1) * np.clip((d + 1.2 - t) / 1.2, 0, 1)
    return out * env[:, None] / 5


@lru_cache(256)
def _pluck(f, d, bright=1.0):
    t = np.arange(int(d * SR)) / SR
    x = sum(np.sin(2 * np.pi * f * h * (1 + 0.0004 * h * h) * t) * np.exp(-t * (1.6 + h * 1.3)) / h ** (1.9 - 0.5 * bright) for h in range(1, 8))
    return x * np.clip(t / 0.004, 0, 1) * np.clip((d - t) / 0.05, 0, 1)


def _bass(f, d):
    t = np.arange(int(d * SR)) / SR
    return np.tanh(1.6 * (np.sin(2 * np.pi * f * t) + 0.3 * np.sin(4 * np.pi * f * t))) * np.clip(t / 0.01, 0, 1) * np.clip((d - t) / 0.06, 0, 1) * np.exp(-t * 0.8)


def _kick():
    t = np.arange(int(0.32 * SR)) / SR
    return np.sin(2 * np.pi * (48 * t + 9 * (1 - np.exp(-t * 32)))) * np.exp(-t * 11)


def _noise_hit(rng, d, lo, hi, k):
    t = np.arange(int(d * SR)) / SR
    return signal.sosfilt(signal.butter(2, [lo, hi], "band", fs=SR, output="sos"), rng.standard_normal(len(t))) * np.exp(-t * k)


def reverb(x, rng, size=1.6, wet=0.25):
    n = int(size * SR)
    ir = rng.standard_normal((n, 2)) * np.exp(-np.arange(n) / SR * 5 / size)[:, None]
    ir = signal.sosfilt(signal.butter(1, [250, 5200], "band", fs=SR, output="sos"), ir, axis=0)
    ir /= np.sqrt((ir ** 2).sum(0))
    return x * (1 - wet * 0.4) + signal.oaconvolve(x, ir, axes=0)[:len(x)] * wet


def compose(mood="ambient", duration=60.0, seed=1) -> str:
    """Create a stereo WAV with an intro, build, main part and ending. Same inputs give the same music."""
    if mood not in MOODS:
        raise ValueError(f"Unknown music mood: {mood}")
    duration = float(min(900, max(4, duration)))
    out = cache("music", f"{mood}_{round(duration, 1)}_{seed}.wav")
    if out.exists():
        return str(out)
    q, rng = MOODS[mood], np.random.default_rng(seed * 101 + sum(map(ord, mood)))
    bar, scale = 240 / q["bpm"], [0, 2, 3, 5, 7, 8, 10] if q["minor"] else [0, 2, 4, 5, 7, 9, 11]
    bars = max(1, int(np.ceil(duration / bar)))
    buf, dr = np.zeros((int((duration + 3) * SR), 2)), np.zeros((int((duration + 3) * SR), 2))
    note = lambda deg, o=0: q["root"] + scale[deg % 7] + 12 * (deg // 7) + 12 * o
    kick, snare, hat = _kick(), _noise_hit(rng, 0.2, 900, 7000, 20), _noise_hit(rng, 0.06, 7000, 15000, 70)
    pattern = rng.choice([0, 2, 4, 7, 4, 2, 9, 7], 8)
    for b in range(bars):
        u, t0, deg = b / max(1, bars), b * bar, q["prog"][b % 4]
        lev = 0.55 if u < 0.12 else 0.8 if u < 0.3 else 1.0 if u < 0.88 else 0.6  # arrangement grows, then winds down
        for iv in (0, 2, 4):
            _add(buf, t0, _pad(hz(note(deg + iv)), bar, rng) * 0.16 * q["pad"])
        if q["bass"] and u > 0.06:
            for k in range(4 if q["drums"] > 0.8 else 2):
                st = bar / (4 if q["drums"] > 0.8 else 2)
                _add(buf, t0 + k * st, _bass(hz(note(deg, -2) + (12 if q["root"] < 50 else 0)), st * 0.95) * 0.2 * q["bass"] * lev)
        for k in range(8):
            if q["pluck"] and (rng.random() < 0.45 + 0.5 * lev * q["pluck"]):
                sw = 0.02 if k % 2 and q["label"] == "Lo-fi" else 0
                _add(buf, t0 + k * bar / 8 + sw, np.stack([_pluck(hz(note(deg + int(pattern[k]), 1)), 1.4, q["pluck"])] * 2, 1) * np.array([0.6 + 0.4 * (k % 2), 1 - 0.4 * (k % 2)]) * 0.13 * q["pluck"] * lev)
        if q["drums"] and 0.12 <= u < 0.94:
            d = q["drums"] * lev
            for k in range(4):
                if q["drums"] > 0.8 or k in (0, 2):
                    _add(dr, t0 + k * bar / 4, kick * 0.5 * d)
                if k in (1, 3) and q["drums"] > 0.4:
                    _add(dr, t0 + k * bar / 4, snare * 0.3 * d)
            if q["drums"] > 0.4:
                for k in range(8):
                    _add(dr, t0 + k * bar / 8, hat * (0.16 if k % 2 else 0.1) * d)
    x = reverb(buf, rng, 2.4 if q["drums"] < 0.4 else 1.5, 0.4 if q["drums"] < 0.4 else 0.22) + reverb(dr, rng, 0.6, 0.08)
    x = x[:int(duration * SR)]
    n = min(len(x) // 3, int(2.5 * SR))
    x[-n:] *= np.cos(np.linspace(0, np.pi / 2, n))[:, None]
    x = np.tanh(x / (np.percentile(np.abs(x), 99.5) + 1e-9) * 0.8) * 0.7
    sf.write(str(out), x.astype(np.float32), SR, "PCM_16")
    return str(out)


SFX = {"whoosh": "Whoosh", "impact": "Impact", "riser": "Riser", "pop": "Pop", "click": "Click", "ding": "Ding"}


def effect(name: str) -> str:
    if name not in SFX:
        raise ValueError("Unknown sound effect")
    out = cache("music", f"sfx_{name}.wav")
    if out.exists():
        return str(out)
    rng = np.random.default_rng(5)
    T = lambda d: np.arange(int(d * SR)) / SR
    if name in ("whoosh", "riser"):
        d = 0.7 if name == "whoosh" else 2.5
        t = T(d)
        n, y = rng.standard_normal(len(t)), np.zeros(len(t))
        for i in range(12):
            c = 300 * 1.45 ** i
            w = np.exp(-((np.log(c) - np.log(400 + (7000 if name == "riser" else 5000) * (t / d if name == "riser" else np.sin(np.pi * t / d)))) / 0.5) ** 2)
            y += signal.sosfilt(signal.butter(2, [c * 0.8, min(c * 1.25, 23000)], "band", fs=SR, output="sos"), n) * w if c * 0.8 < 20000 else 0
        x = y * (np.sin(np.pi * t / d) ** 2 if name == "whoosh" else (t / d) ** 2 * np.clip((d - t) / 0.03, 0, 1))
    elif name == "impact":
        t = T(1.8)
        x = np.sin(2 * np.pi * (38 * t + 6 * (1 - np.exp(-t * 20)))) * np.exp(-t * 2.6) + 0.35 * _noise_hit(rng, 1.8, 60, 2500, 9)
    elif name == "ding":
        t = T(1.5)
        x = sum(np.sin(2 * np.pi * 1318 * r * t) * np.exp(-t * k) * a for r, k, a in ((1, 3, 1), (2.76, 6, 0.4), (5.4, 10, 0.2)))
    else:
        t = T(0.09)
        x = np.sin(2 * np.pi * (500 if name == "pop" else 1800) * t * (1 + 3 * t)) * np.exp(-t * (45 if name == "pop" else 160))
    x = np.stack([x, x], 1)
    sf.write(str(out), (x / np.abs(x).max() * 0.7).astype(np.float32), SR, "PCM_16")
    return str(out)
