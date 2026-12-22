"""Audio engine: per-clip processing (cached), sample-accurate mixing, ducking, metering, beats and synchronisation."""
from __future__ import annotations
import hashlib, json, math, os, subprocess, threading
from functools import lru_cache
import numpy as np
import soundfile as sf
from scipy import signal
from . import media as MD
from .config import SR, cache, ffmpeg, run_ffmpeg
from .model import clip_media, consumed, end, kf_value, src_span

FX_DEFAULTS = dict(isolate=0.0, denoise=0.0, wind=0.0, echo=0.0, enhance=False, eq=[], comp=None, limiter=False, gate=None, deess=0.0,
                   reverb=0.0, normalize=None, anonymise=0.0, separate="")
db = lambda x: 10 ** (np.asarray(x, dtype=np.float64) / 20)
OUTDOOR_DIALOGUE = dict(isolate=0.75, wind=0.7, denoise=0.25, enhance=True, deess=0.3, normalize=-18.0)
EQ_PRESETS = {
    "Flat": [], "Voice clarity": [dict(f=110, g=-4, q=0.8), dict(f=300, g=-2.5, q=1), dict(f=3200, g=3, q=0.9), dict(f=9000, g=1.5, q=0.8)],
    "Warm voice": [dict(f=180, g=2.5, q=0.8), dict(f=3000, g=1, q=1), dict(f=7000, g=-2, q=0.8)],
    "Lapel mic": [dict(f=700, g=-3, q=1), dict(f=4500, g=4, q=0.8), dict(f=10000, g=2, q=0.7)],
    "Phone recording": [dict(f=140, g=3, q=0.8), dict(f=1200, g=-3, q=1.2), dict(f=5500, g=3, q=0.8)],
    "Bass boost": [dict(f=80, g=6, q=0.7)], "Radio": [dict(f=150, g=-18, q=0.5), dict(f=1800, g=8, q=0.6), dict(f=8000, g=-18, q=0.5)],
}


# ---------------------------------------------------------------- processors that run on numpy blocks
def _rnnoise(x: np.ndarray) -> np.ndarray:
    """RNNoise, delay-compensated. Raises if the native library is not available on this system."""
    from pyrnnoise import rnnoise as R
    import ctypes
    out = np.zeros_like(x)
    n = len(x)
    chans = [0] if np.array_equal(x[:, 0], x[:, 1]) else [0, 1]
    for ch in chans:
        st = R.create()
        try:
            src = np.concatenate([x[:, ch] * 32767, np.zeros(1440 + (-n % 480))]).astype(np.float32)
            y = np.empty_like(src)
            for i in range(0, len(src), 480):
                b = src[i:i + 480].copy()
                p = b.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
                R.lib.rnnoise_process_frame(st, p, p)
                y[i:i + 480] = b
            out[:, ch] = y[960:960 + n] / 32767  # two frames of latency
        finally:
            R.destroy(st)
    if len(chans) == 1:
        out[:, 1] = out[:, 0]
    return out


def _stft_gain(x, fn, n=2048):
    """Apply a spectral gain computed by fn(magnitude [freq, time]) to both channels."""
    f, t, Z = signal.stft(x.T, SR, nperseg=n, noverlap=n * 3 // 4)
    g = fn(np.abs(Z).mean(0), f)
    _, y = signal.istft(Z * g, SR, nperseg=n, noverlap=n * 3 // 4)
    y = y.T.astype(np.float32)
    return y[:len(x)] if len(y) >= len(x) else np.pad(y, ((0, len(x) - len(y)), (0, 0)))


def _spectral_denoise(x, amount):
    def g(m, f):
        noise = np.percentile(m, 15, axis=1, keepdims=True) * 4.2  # the quietest moments of every frequency are noise
        k = np.clip(1 - (noise / np.maximum(m, 1e-9)) ** 2, 0, 1)
        k = signal.convolve2d(k, np.ones((3, 5)) / 15, mode="same", boundary="symm")
        return 1 - amount * 0.95 * (1 - k)
    return _stft_gain(x, g)


def _dereverb(x, amount):
    def g(m, f):  # late reflections: energy that is only the decaying tail of earlier frames
        tail = np.zeros_like(m)
        for i in range(1, m.shape[1]):
            tail[:, i] = np.maximum(tail[:, i - 1] * 0.86, m[:, max(0, i - 4)] * 0.42)
        k = np.clip(1 - (tail / np.maximum(m, 1e-9)) ** 2, 0.08, 1)
        return 1 - amount * (1 - k)
    return _stft_gain(x, g)


def _separate(x, what):
    """Basic separation using stereo position and harmonic content; no neural model needed."""
    f, t, Z = signal.stft(x.T, SR, nperseg=4096, noverlap=3072)
    L, R = Z
    sim = 2 * np.abs(L * np.conj(R)) / (np.abs(L) ** 2 + np.abs(R) ** 2 + 1e-12) * np.clip(np.cos(np.angle(L) - np.angle(R)), 0, 1)
    band = ((f > 110) & (f < 9000)).astype(float)[:, None]
    v = np.clip((sim - 0.7) / 0.28, 0, 1) * band
    m = v if what == "vocals" else 1 - v * 0.95
    _, y = signal.istft(Z * m, SR, nperseg=4096, noverlap=3072)
    y = y.T.astype(np.float32)[:len(x)]
    y = np.pad(y, ((0, len(x) - len(y)), (0, 0)))
    return y


def _process_blocks(src, dst, fn, cancel=None, block=30.0, lap=1.0):
    """Stream a long file through fn with overlapping, crossfaded blocks so memory use stays constant."""
    b, o = int(block * SR), int(lap * SR)
    with sf.SoundFile(str(src)) as f, sf.SoundFile(str(dst), "w", SR, 2, "PCM_24") as g:
        n, pos, tail = f.frames, 0, None
        while pos < n:
            if cancel and cancel.is_set():
                from .config import Cancelled
                raise Cancelled()
            f.seek(pos)
            x = f.read(b + o, dtype="float32", always_2d=True)
            y = fn(x)
            if tail is not None:
                k = np.linspace(0, 1, len(tail), dtype=np.float32)[:, None][:len(y)]
                y[:len(k)] = y[:len(k)] * k + tail[:len(k)] * (1 - k)
            last = pos + b + o >= n
            g.write(np.clip(y if last else y[:b], -1, 1))
            tail = None if last else y[b:b + o].copy()
            if last:
                break
            pos += b


@lru_cache(maxsize=1)
def _available() -> set:
    r = subprocess.run([ffmpeg(), "-hide_banner", "-filters"], capture_output=True, text=True, errors="replace")
    return {q[1] for q in (l.split() for l in r.stdout.splitlines()) if len(q) > 2}


def shift(ratio, formants=False) -> list[str]:
    """Change pitch and keep the length. Some FFmpeg builds (the Mac one) come without Rubber Band; there the sound is resampled and stretched back."""
    if "rubberband" in _available():
        return [f"rubberband=pitch={ratio:.5f}" + (":formant=shifted" if formants else "")]
    return [f"asetrate={SR * ratio:.0f}", f"aresample={SR}", f"atempo={1 / ratio:.6f}"]


def filters(fx: dict, pitch=0.0) -> list[str]:
    out = []
    if fx.get("wind"):
        out += [f"highpass=f={60 + 70 * fx['wind']:.0f}:poles=2", f"bass=g={-9 * fx['wind']:.1f}:f=140:w=0.7"]
    if fx.get("gate"):
        out.append(f"agate=threshold={float(db(fx['gate'].get('threshold', -45))):.5f}:ratio=4:attack=8:release=180:range=0.06")
    if fx.get("enhance"):
        out += ["highpass=f=75", "equalizer=f=280:t=q:w=1:g=-2", "equalizer=f=3400:t=q:w=0.9:g=2.5", "equalizer=f=8500:t=q:w=0.8:g=1.2",
                "acompressor=threshold=0.09:ratio=2.6:attack=12:release=180:makeup=1.7:knee=6"]
    for b in fx.get("eq") or []:
        out.append(f"equalizer=f={min(20000, max(20, float(b['f']))):.0f}:t=q:w={min(10, max(0.1, float(b.get('q', 1)))):.2f}:g={min(24, max(-24, float(b['g']))):.1f}")
    if fx.get("deess"):
        out.append(f"deesser=i={min(1, fx['deess']):.2f}:m=0.5:f=0.5")
    if fx.get("comp"):
        c = fx["comp"]
        out.append(f"acompressor=threshold={min(1, max(0.001, float(db(c.get('threshold', -20))))):.4f}:ratio={min(20, max(1, c.get('ratio', 3)))}:attack={min(2000, max(0.1, c.get('attack', 15)))}"
                   f":release={min(9000, max(1, c.get('release', 200)))}:makeup={min(64, max(1, float(db(c.get('makeup', 0))))):.3f}")
    if pitch:
        out += shift(2 ** (pitch / 12))
    if fx.get("anonymise"):  # lower pitch and formants together, then blur the fine voice print with a short chorus
        a = fx["anonymise"]
        out += [*shift(2 ** (-(3 + 3.5 * a) / 12), True), f"vibrato=f=5.5:d={0.12 + 0.2 * a:.2f}", "aecho=0.9:0.5:11|17:0.35|0.25", "lowpass=f=4800"]
    if fx.get("reverb"):
        r = fx["reverb"]
        out.append(f"aecho=0.95:{0.5 + 0.35 * r:.2f}:23|37|53|79|113:{'|'.join(f'{v * r:.2f}' for v in (0.42, 0.36, 0.3, 0.24, 0.18))}")
    if fx.get("limiter"):
        out.append("alimiter=limit=0.89:attack=4:release=60:level=0")
    return out


_locks: dict = {}
_g = threading.Lock()


def processed(p, s, c, tail=0.0, cancel=None):
    """Path of the fully processed audio of a clip, or None when it can be read straight from the source."""
    m, a, fps = clip_media(p, c), c["audio"], s["fps"]
    fx = {k: v for k, v in a.get("fx", {}).items() if k in FX_DEFAULTS and v not in (None, 0, 0.0, False, "", [])}
    speed, ramp = c["speed"], c["kf"].get("speed")
    if not fx and not a["pitch"] and speed == 1 and not ramp and not c["reverse"]:
        return None
    dur, span = c["dur"] / fps, src_span(c, fps)
    key = hashlib.sha1(json.dumps([5, m["fp"], round(c["in"], 4), c["dur"], fps, speed, ramp, c["reverse"], fx, a["pitch"], tail], sort_keys=True).encode()).hexdigest()
    out = cache("afx", key + ".wav")
    with _g:
        lock = _locks.setdefault(key, threading.Lock())
    with lock:
        if out.exists():
            os.utime(out)
            return out
        src = MD.conform_audio(m, cancel)
        t1, t2, t3 = (out.with_name(f"{key}.{i}.wav") for i in "abc")
        try:
            run_ffmpeg(["-ss", f"{c['in']:.6f}", "-t", f"{span + tail * speed:.6f}", "-i", str(src), "-c:a", "pcm_s24le", str(t1)], cancel)
            stages = []
            if fx.get("separate"):
                stages.append(lambda x: _separate(x, fx["separate"]))
            if fx.get("isolate"):
                w = float(fx["isolate"])

                def iso(x):
                    try:
                        return _rnnoise(x) * w + x * (1 - w)
                    except (ImportError, OSError, AttributeError):
                        return _spectral_denoise(x, w)
                stages.append(iso)
            if fx.get("denoise"):
                stages.append(lambda x: _spectral_denoise(x, float(fx["denoise"])))
            if fx.get("echo"):
                stages.append(lambda x: _dereverb(x, float(fx["echo"])))
            if stages:
                def run(x):
                    for st in stages:
                        x = st(x)
                    return x
                _process_blocks(t1, t2, run, cancel)
                os.replace(t2, t1)
            fl = filters(fx, a["pitch"])
            if c["reverse"]:
                fl.insert(0, "areverse")
            if speed != 1 and not ramp:
                r = speed
                while r > 2:
                    fl.append("atempo=2")
                    r /= 2
                while r < 0.5:
                    fl.append("atempo=0.5")
                    r *= 2
                fl.append(f"atempo={r:.6f}")
            run_ffmpeg(["-i", str(t1), *(["-af", ",".join(fl)] if fl else []), "-ar", str(SR), "-ac", "2", "-c:a", "pcm_s24le", str(t2)], cancel)
            if ramp:  # tape-style varispeed keeps picture and sound locked through a ramp
                y, n = sf.read(str(t2), dtype="float32", always_2d=True)[0], int(dur * SR)
                ts = np.arange(0, dur + 0.02, 0.02)
                pos = np.interp(np.arange(n) / SR, ts, [consumed(c, q) for q in ts]) * SR
                sf.write(str(t2), np.stack([np.interp(pos, np.arange(len(y)), y[:, i]) for i in (0, 1)], 1), SR, "PCM_24")
            if fx.get("normalize") is not None:
                l = file_loudness(t2)
                if l > -60:
                    g = float(np.clip(fx["normalize"] - l, -24, 24))
                    run_ffmpeg(["-i", str(t2), "-af", f"volume={g:.2f}dB,alimiter=limit=0.89:attack=4:release=60:level=0", "-c:a", "pcm_s24le", str(t3)], cancel)
                    os.replace(t3, t2)
            os.replace(t2, out)
        finally:
            for t in (t1, t2, t3):
                t.unlink(missing_ok=True)
    return out


# ---------------------------------------------------------------- mixer
def _env(times, fn):
    """Evaluate a control curve on an absolute 10 ms grid, so the result never depends on how playback was chunked."""
    k0, k1 = math.floor(times[0] * 100), math.ceil(times[-1] * 100) + 1
    g = np.arange(k0, k1 + 1) / 100
    return np.interp(times, g, [fn(x) for x in g]).astype(np.float32)


def speech_intervals(p, s):
    """Timeline intervals (seconds) in which someone speaks on a dialogue track."""
    from .analyze import speech_regions
    out, fps = [], s["fps"]
    for t in s["tracks"]:
        if t["kind"] != "audio" or t["duck"] or t["role"] in ("music", "sfx") or t["muted"]:
            continue
        for c in t["clips"]:
            m = clip_media(p, c)
            if not m or c["audio"]["mute"] or not c["enabled"]:
                continue
            a, b = c["start"] / fps, end(c) / fps
            reg = speech_regions(m)
            if reg is None or c["reverse"] or c["kf"].get("speed"):
                out.append((a, b))
                continue
            for x, y in reg:
                x, y = a + (x - c["in"]) / c["speed"], a + (y - c["in"]) / c["speed"]
                if y > a and x < b:
                    out.append((max(a, x), min(b, y)))
    out.sort()
    m: list = []
    for x, y in out:
        if m and x - m[-1][1] < 0.9:
            m[-1][1] = max(m[-1][1], y)
        else:
            m.append([x, y])
    return m


class Mixer:
    def __init__(self, project):
        self.p = project
        self._duck: dict = {}
        self.levels: dict = {}
        self.warnings: set[str] = set()

    def update(self, project):
        self.p = project
        self._duck.clear()

    def duck_env(self, s, times):
        if s["id"] not in self._duck:
            pts = [(0.0, 0.0)]
            for a, b in speech_intervals(self.p, s):
                pts += [(max(pts[-1][0], a - 0.3), 0.0), (max(a - 0.02, 0), s["duck_db"]), (b + 0.15, s["duck_db"]), (b + 0.8, 0.0)]
            self._duck[s["id"]] = np.array(pts)
        q = self._duck[s["id"]]
        return db(np.interp(times, q[:, 0], q[:, 1])).astype(np.float32)

    def _clip(self, s, t, c, i, t0, n, depth):
        """Contribution of one clip to [t0, t0 + n/SR)."""
        fps = s["fps"]
        nxt = t["clips"][i + 1] if i + 1 < len(t["clips"]) else None
        xf_in = c["transition"]["dur"] / fps if c.get("transition") else 0.0
        tail = nxt["transition"]["dur"] / fps if nxt and nxt.get("transition") and nxt["start"] == end(c) else 0.0
        a, dur = c["start"] / fps, c["dur"] / fps
        i0, i1 = max(0, round((a - t0) * SR)), min(n, round((a + dur + tail - t0) * SR))
        if i1 <= i0 or c["audio"]["mute"] or not c["enabled"] or c.get("freeze"):
            return None
        lt = t0 + i0 / SR - a
        if c["kind"] == "sequence":
            ns = self.p["sequences"][c["seq"]]
            x = self.render(ns, c["in"] + lt * c["speed"], (i1 - i0) / SR * c["speed"], depth + 1)
            if len(x) != i1 - i0:
                q = np.linspace(0, len(x) - 1, i1 - i0)
                x = np.stack([np.interp(q, np.arange(len(x)), x[:, k]) for k in (0, 1)], 1).astype(np.float32)
        else:
            m = clip_media(self.p, c)
            if not m or not m["has_audio"]:
                return None
            try:
                f = processed(self.p, s, c, tail)
                if f:
                    x = MD.read_audio(f, lt, (i1 - i0) / SR)
                else:
                    off = c["angles"][c["angle"]]["offset"] if c["kind"] == "multicam" else 0
                    x = MD.read_audio(MD.conform_audio(m), c["in"] + off + lt, (i1 - i0) / SR)
            except (OSError, RuntimeError) as e:
                self.warnings.add(f"{m['name']}: {e}")
                return None
            x = x[:i1 - i0] if len(x) >= i1 - i0 else np.pad(x, ((0, i1 - i0 - len(x)), (0, 0)))
        times = lt + np.arange(i1 - i0) / SR
        g = np.ones(len(times), np.float32)
        au = c["audio"]
        if c["kf"].get("gain"):
            g *= _env(times, lambda q: db(kf_value(c["kf"]["gain"], q, au["gain"])))
        else:
            g *= float(db(au["gain"]))
        fi, fo = max(au["fade_in"], xf_in), max(au["fade_out"], tail)
        e = dur + tail
        fi, fo = max(fi, 0.004), max(fo, 0.004)  # 4 ms minimum removes clicks at every cut
        g *= np.sin(np.clip(times / fi, 0, 1) * np.pi / 2) * np.sin(np.clip((e - times) / fo, 0, 1) * np.pi / 2)
        x = x * g[:, None]
        pan = _env(times, lambda q: kf_value(c["kf"]["pan"], q, 0)) if c["kf"].get("pan") else au["pan"]
        return i0, _pan(x, pan)

    def render(self, s, t0, dur, depth=0, stems=None):
        n = int(round(dur * SR))
        out = np.zeros((n, 2), np.float32)
        if n <= 0:
            return out
        if depth > 6:
            raise ValueError("Sequences are nested too deeply.")
        solo = any(t["solo"] and t["kind"] == "audio" for t in s["tracks"])
        for t in s["tracks"]:
            if t["muted"] or (solo and not t["solo"]) or (t["kind"] != "audio" and not any(c["kind"] in ("sequence", "video", "multicam") for c in t["clips"])):
                continue
            tr = np.zeros((n, 2), np.float32)
            for i, c in enumerate(t["clips"]):
                if c["start"] / s["fps"] > t0 + dur or (end(c) + 200) / s["fps"] < t0:
                    continue
                r = self._clip(s, t, c, i, t0, n, depth)
                if r:
                    tr[r[0]:r[0] + len(r[1])] += r[1]
            if t["volume"]:
                tr *= float(db(t["volume"]))
            tr = _pan(tr, t["pan"])
            if t["duck"]:
                tr *= self.duck_env(s, t0 + np.arange(n) / SR)[:, None]
            if stems is not None:
                stems[t["id"]] = tr
            out += tr
        if s.get("master"):
            out *= float(db(s["master"]))
        if depth == 0:
            over = np.abs(out) > 0.85  # smooth, stateless ceiling just below full scale
            if over.any():
                out[over] = np.sign(out[over]) * (0.85 + 0.14 * np.tanh((np.abs(out[over]) - 0.85) / 0.14))
        return out


def _pan(x, pan):
    if np.isscalar(pan):
        if not pan:
            return x
        return x * np.array([min(1, 1 - pan), min(1, 1 + pan)], np.float32)
    return x * np.stack([np.minimum(1, 1 - pan), np.minimum(1, 1 + pan)], 1)


# ---------------------------------------------------------------- loudness (ITU-R BS.1770)
@lru_cache(1)
def _k():
    a = np.array([[1.53512485958697, -2.69169618940638, 1.19839281085285, 1, -1.69065929318241, 0.73248077421585],
                  [1.0, -2.0, 1.0, 1, -1.99004745483398, 0.99007225036621]])
    return a


def loudness(blocks) -> dict:
    """Integrated LUFS and peak from an iterable of float32 stereo blocks at 48 kHz."""
    zi, z, buf, peak, h = np.zeros((2, 2, 2)), [], np.zeros((0, 2)), 0.0, SR // 10
    for x in blocks:
        peak = max(peak, float(np.abs(x).max(initial=0)))
        y, zi = signal.sosfilt(_k(), x, axis=0, zi=zi)
        buf = np.concatenate([buf, y ** 2])
        k = len(buf) // h
        z += list(buf[:k * h].reshape(k, h, 2).mean(1).sum(1))
        buf = buf[k * h:]
    e = np.convolve(z, np.ones(4) / 4, "valid") if len(z) >= 4 else np.array([np.mean(z) if z else 0])
    lu = -0.691 + 10 * np.log10(np.maximum(e, 1e-12))
    g = e[lu > -70]
    if len(g):
        g = e[lu > max(-70, -0.691 + 10 * math.log10(g.mean()) - 10)]
    return dict(lufs=round(-0.691 + 10 * math.log10(g.mean()), 2) if len(g) else -70.0, peak_db=round(20 * math.log10(max(peak, 1e-6)), 2))


def file_loudness(path) -> float:
    with sf.SoundFile(str(path)) as f:
        return loudness(f.blocks(SR * 10, dtype="float32", always_2d=True))["lufs"]


def sequence_loudness(p, s, cancel=None) -> dict:
    from .model import seq_len
    m, L = Mixer(p), seq_len(s) / s["fps"]

    def it():
        t = 0.0
        while t < L:
            if cancel and cancel.is_set():
                return
            yield m.render(s, t, min(10.0, L - t))
            t += 10.0
    return loudness(it())


# ---------------------------------------------------------------- music and synchronisation
def mono(m: dict, rate: int, start=0.0, dur=None) -> np.ndarray:
    src = MD.conform_audio(m)
    k = SR // rate
    with sf.SoundFile(str(src)) as f:
        f.seek(min(f.frames, int(start * SR)))
        out, left = [], int(dur * SR) if dur else f.frames
        while left > 0:
            b = f.read(min(left, SR * 30), dtype="float32", always_2d=True)
            if not len(b):
                break
            left -= len(b)
            out.append(signal.resample_poly(b.mean(1), 1, k).astype(np.float32))
    return np.concatenate(out) if out else np.zeros(1, np.float32)


def onset_env(y, sr=16000, hop=160):
    """Spectral flux at 100 Hz."""
    out, prev, win = [], None, np.hanning(1024).astype(np.float32)
    y = np.pad(y, (512, 1024))
    for i in range(0, len(y) - 1024, hop * 2000):
        seg = y[i:i + hop * 2000 + 1024 - hop]
        fr = np.lib.stride_tricks.sliding_window_view(seg, 1024)[::hop]
        S = np.log1p(30 * np.abs(np.fft.rfft(fr * win, axis=1)))
        if prev is not None:
            S = np.vstack([prev, S])
        out.append(np.maximum(0, np.diff(S, axis=0)).mean(1))
        prev = S[-1:]
    return np.concatenate([[0], *out]).astype(np.float32)


def beats(m: dict) -> dict:
    """Tempo, beat times and an energy curve; dynamic-programming tracker after Ellis (2007)."""
    f = cache("analysis", m["fp"], "beats.json")
    if f.exists():
        return json.loads(f.read_text())
    y = mono(m, 16000)
    o = onset_env(y)
    o = o - signal.medfilt(o, 101) if len(o) > 101 else o
    o = np.maximum(0, o) / (o.std() + 1e-9)
    ac = np.correlate(o[:6000], o[:6000], "full")[len(o[:6000]) - 1:]
    lags = np.arange(30, min(120, len(ac)))  # 50-200 bpm
    res = dict(bpm=0.0, beats=[], energy=[], confidence=0.0)
    if len(lags) > 20 and ac[0] > 0:
        w = np.exp(-0.5 * (np.log2(lags / 50) / 0.8) ** 2)
        k = int(lags[np.argmax(ac[lags] * w)])
        per = float(k)
        if 30 < k < len(ac) - 1:
            a, b, c = ac[k - 1], ac[k], ac[k + 1]
            per = k + 0.5 * (a - c) / (a - 2 * b + c + 1e-9)
        sc, back = o.copy(), -np.ones(len(o), int)
        rng = np.arange(-int(2 * per), -int(per / 2))
        pen = -100 * np.log(-rng / per) ** 2 * 0.25
        for i in range(int(2 * per), len(o)):
            v = sc[i + rng] + pen
            j = int(np.argmax(v))
            if v[j] > 0:
                sc[i], back[i] = o[i] + v[j], i + rng[j]
        i, bt = int(np.argmax(sc[-int(2 * per):]) + len(sc) - int(2 * per)), []
        while i >= 0:
            bt.append(i / 100)
            i = back[i]
        bt = bt[::-1]
        res.update(bpm=round(float(6000 / per), 1), beats=[round(b, 3) for b in bt], confidence=round(float(np.clip(ac[k] / ac[0] * 1.6, 0, 1)), 2))
    e = np.sqrt(np.convolve(y ** 2, np.ones(1600) / 1600, "same")[::1600])
    res["energy"] = [round(float(v), 3) for v in e / (e.max() + 1e-9)]  # 10 values per second
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(res))
    return res


def sync_offset(a: dict, b: dict) -> tuple[float, float]:
    """Seconds to add to a time in `a` to get the matching time in `b`, with a confidence from 0 to 1."""
    ea, eb = onset_env(mono(a, 16000)), onset_env(mono(b, 16000))
    z = lambda x: (x - x.mean()) / (x.std() + 1e-9)
    c = signal.correlate(z(eb), z(ea), "full", method="fft")
    lags = np.arange(-len(ea) + 1, len(eb))
    ov = np.minimum(np.minimum(len(ea), len(eb)), np.minimum(len(ea) + lags.clip(max=0), len(eb) - lags.clip(min=0))).clip(1)
    n = c / np.sqrt(ov * min(len(ea), len(eb)))
    n[ov < 200] = -9
    k = int(np.argmax(n))
    lag = lags[k] / 100
    conf = float(np.clip(c[k] / ov[k], 0, 1))
    ta = max(0.0, -lag)  # refine to under a millisecond with a phase-weighted correlation on raw audio
    d = min(12.0, a["duration"] - ta, b["duration"] - (ta + lag))
    if d > 1 and conf > 0.1:
        x, y = mono(a, 16000, ta, d), mono(b, 16000, ta + lag, d)
        N = 1 << (len(x) + len(y)).bit_length()
        X = np.fft.rfft(y, N) * np.conj(np.fft.rfft(x, N))
        r = np.fft.irfft(X / (np.abs(X) + 1e-9), N)
        w = 480
        spread = float(np.std(r))
        r = np.concatenate([r[-w:], r[:w + 1]])
        peak = float(r.max() / (spread + 1e-12))  # a shared sound gives one sharp spike; similar rhythm alone does not
        conf = float(np.clip((peak - 8) / 30, 0, 1))
        lag += (int(np.argmax(r)) - w) / 16000
    return round(lag, 5), round(conf, 3)


def silences(m: dict, threshold_db=-40.0, min_len=0.6, pad=0.12) -> list:
    """Quiet stretches, measured against the recording's own loud parts rather than an absolute level."""
    w = MD.waveform(m).astype(np.float32) / 255
    if not len(w):
        return []
    ref = max(np.percentile(w, 95), 0.01)
    quiet = np.convolve(w, np.ones(5) / 5, "same") < ref * 10 ** (threshold_db / 20) + 0.004
    out, i = [], 0
    while i < len(quiet):
        if quiet[i]:
            j = i
            while j < len(quiet) and quiet[j]:
                j += 1
            if (j - i) / MD.PEAKS >= min_len:
                out.append((i / MD.PEAKS + pad, j / MD.PEAKS - pad))
            i = j
        i += 1
    return [q for q in out if q[1] - q[0] > 0.05]
