"""Probing, frame-accurate decoding, audio conforming, thumbnails, waveforms and proxies.

Source files are only ever opened for reading. Everything derived goes to the cache folder,
keyed by a content fingerprint, so moved files keep their analysis and nothing is written next to footage.
"""
from __future__ import annotations
import hashlib, os, threading
from collections import OrderedDict
from pathlib import Path
import av, cv2, numpy as np
from PIL import Image, ImageOps
from .config import SR, cache, run_ffmpeg, settings
from . import color

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:  # HEIC simply becomes unsupported; probe() reports it clearly
    pass

av.logging.set_level(av.logging.ERROR)
VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".m2ts", ".mpg", ".mpeg", ".3gp", ".mxf", ".wmv", ".gif"}
AUDIO = {".wav", ".mp3", ".aac", ".m4a", ".flac", ".ogg", ".opus", ".aif", ".aiff", ".wma"}
IMAGE = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".bmp", ".tif", ".tiff"}


def fingerprint(path: str) -> str:
    h, size = hashlib.sha1(), os.path.getsize(path)
    h.update(str(size).encode())
    with open(path, "rb") as f:
        for pos in {0, max(0, size // 2 - 32768), max(0, size - 65536)}:
            f.seek(pos)
            h.update(f.read(65536))
    return h.hexdigest()[:20]


def probe(path: str) -> dict:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    if p.stat().st_size == 0:
        raise ValueError(f"{p.name} is empty (0 bytes).")
    ext = p.suffix.lower()
    base = dict(path=str(p.resolve()), name=p.name, size=p.stat().st_size, mtime=p.stat().st_mtime, fp=fingerprint(path))
    if ext in IMAGE:
        try:
            with Image.open(path) as im:
                w, h = ImageOps.exif_transpose(im).size
        except Exception as e:
            raise ValueError(f"{p.name} could not be read as an image: {e}")
        return dict(base, kind="image", duration=0.0, width=w, height=h, fps=0, has_audio=False, codec=ext[1:])
    try:
        c = av.open(path)
    except Exception as e:
        raise ValueError(f"{p.name} is not a media file CUTIQ can read ({e}).")
    with c:
        vs = [s for s in c.streams.video if not (s.disposition & av.stream.Disposition.attached_pic)] if c.streams.video else []
        aus = c.streams.audio
        if not vs and not aus:
            raise ValueError(f"{p.name} contains no video or audio.")
        dur = c.duration / 1e6 if c.duration else 0.0
        out = dict(base, kind="video" if vs else "audio", duration=dur, width=0, height=0, fps=0.0, rotation=0, vfr=False,
                   has_audio=bool(aus), codec="", space="rec709")
        if aus:
            out.update(audio_codec=aus[0].codec_context.name, audio_channels=aus[0].codec_context.channels, audio_rate=aus[0].codec_context.sample_rate)
        if vs:
            s = vs[0]
            if s.duration and s.time_base and not dur:
                out["duration"] = float(s.duration * s.time_base)
            avg, base_r = float(s.average_rate or 0), float(s.base_rate or 0)
            fr, times = None, []
            for i, f in enumerate(c.decode(s)):
                fr = fr or f
                times.append(f.time or 0)
                if i > 45:
                    break
            if fr is None:
                raise ValueError(f"{p.name}: no video frames could be decoded (codec {s.codec_context.name}).")
            gaps = np.diff(times)
            out["vfr"] = bool(len(gaps) > 4 and gaps.max() > gaps.min() * 1.5 + 1e-3) or bool(avg and base_r and abs(avg - base_r) / base_r > 0.02 and base_r < 130)
            rot = int(round(fr.rotation or 0)) % 360
            w, h = fr.width, fr.height
            trc = int(fr.color_trc or 0)
            out.update(codec=s.codec_context.name, pix_fmt=fr.format.name, rotation=rot, fps=round(avg or base_r or 30, 3),
                       width=h if rot in (90, 270) else w, height=w if rot in (90, 270) else h,
                       space={18: "hlg", 16: "pq"}.get(trc, "rec709"), alpha="a" in fr.format.name.replace("gray", "").replace("bgra", "a") and
                       any(comp.is_alpha for comp in fr.format.components))
            if not out["duration"]:  # e.g. browser-recorded WebM files carry no duration
                last = 0.0
                c.seek(0)
                for pk in c.demux(s):
                    if pk.pts is not None:
                        last = max(last, float((pk.pts + (pk.duration or 0)) * pk.time_base))
                out["duration"] = last
        elif not dur:
            out["duration"] = sum(f.samples / f.sample_rate for f in c.decode(aus[0]))
    return out


_ROT = {90: cv2.ROTATE_90_COUNTERCLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_CLOCKWISE}


class FrameReader:
    """Returns the frame that is on screen at time t (seconds). Handles VFR, rotation, reverse and scrubbing."""

    def __init__(self, path: str, height: int = 0, space: str = "rec709"):
        self.path, self.height, self.space = path, height, space
        self.lock = threading.Lock()
        self.c = av.open(path)
        self.s = next(s for s in self.c.streams.video if not (s.disposition & av.stream.Disposition.attached_pic))
        self.s.codec_context.thread_type = "AUTO"
        self.t0 = (self.c.start_time or 0) / 1e6
        self.it = None
        self.cur = self.nxt = None
        self.cache: OrderedDict[float, np.ndarray] = OrderedDict()
        self.lut = color.input_lut(space)
        self.fd = 1 / float(self.s.average_rate or 30)

    def close(self):
        self.it = None
        self.c.close()

    def _time(self, f) -> float:
        return (float(f.pts * f.time_base) if f.pts is not None else 0.0) - self.t0

    def _seek(self, t: float):
        ts = int((max(0.0, t) + self.t0) / float(self.s.time_base))
        try:
            self.c.seek(ts, stream=self.s, backward=True)
        except av.FFmpegError:
            self.c.seek(0)
        self.it = self.c.decode(self.s)
        self.cur, self.nxt = None, self._next()
        if self.nxt is not None and self._time(self.nxt) > t + 1e-4 and t > 0:  # imprecise index: go back to the start
            self.c.seek(0)
            self.it = self.c.decode(self.s)
            self.nxt = self._next()

    def _next(self):
        while True:
            try:
                return next(self.it)
            except StopIteration:
                return None
            except av.error.InvalidDataError:  # damaged packet: skip it and carry on with the next frame
                continue

    def _convert(self, f) -> np.ndarray:
        k = self._time(f)
        if k in self.cache:
            self.cache.move_to_end(k)
            return self.cache[k]
        rot = int(round(f.rotation or 0)) % 360
        w, h = f.width, f.height
        disp_h = w if rot in (90, 270) else h
        if self.height and disp_h > self.height:
            sc = self.height / disp_h
            w, h = max(2, round(w * sc)), max(2, round(h * sc))
        alpha = any(c.is_alpha for c in f.format.components)
        a = f.reformat(w, h, "rgba" if alpha else "rgb24", interpolation="AREA" if w < f.width else "BILINEAR").to_ndarray()
        if rot in _ROT:
            a = cv2.rotate(a, _ROT[rot])
        if self.lut is not None:
            a = color.apply_lut(a, self.lut)
        a = np.ascontiguousarray(a)
        a.setflags(write=False)
        self.cache[k] = a
        budget = 90_000_000
        while len(self.cache) > 2 and len(self.cache) * a.nbytes > budget:
            self.cache.popitem(last=False)
        return a

    def get(self, t: float) -> np.ndarray:
        with self.lock:
            t = max(0.0, t) + 1e-4  # tolerance for rounding in container time bases
            cur_t = self._time(self.cur) if self.cur is not None else None
            if cur_t is not None and t < cur_t:
                hit = [k for k in self.cache if k <= t]
                if hit:  # reverse playback: serve from the cached run when the exact frame is known
                    k = max(hit)
                    after = [x for x in self.cache if x > k]
                    if after and min(after) - k < self.fd * 1.6 and t - k < self.fd * 1.6:
                        return self.cache[k]
                back = max(0.0, t - 0.4)
                self._seek(back)
                self._forward(t, keep_from=back)
            else:
                ahead = t - (cur_t if cur_t is not None else -1e9)
                if self.it is None or ahead > 3.0:
                    self._seek(t)
                self._forward(t)
            f = self.cur if self.cur is not None else self.nxt
            if f is None:
                raise RuntimeError(f"No video frame at {t:.2f}s in {os.path.basename(self.path)}")
            return self._convert(f)

    def _forward(self, t: float, keep_from: float | None = None):
        while self.nxt is not None and self._time(self.nxt) <= t:
            self.cur, self.nxt = self.nxt, self._next()
            if keep_from is not None and self._time(self.cur) >= keep_from:
                self._convert(self.cur)

    def times(self, t0=0.0, t1=1e12):
        """Iterate (time, frame) from t0 to t1 without converting; used by the analysers."""
        self._seek(t0)
        while self.nxt is not None:
            f, self.nxt = self.nxt, self._next()
            t = self._time(f)
            if t > t1:
                return
            yield t, f


_img_cache: OrderedDict = OrderedDict()
_img_lock = threading.Lock()


def load_image(path: str, height: int = 0) -> np.ndarray:
    key = (path, height, os.path.getmtime(path))
    with _img_lock:
        if key in _img_cache:
            _img_cache.move_to_end(key)
            return _img_cache[key]
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        has_a = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
        im = im.convert("RGBA" if has_a else "RGB")
        lim = height or 4320
        if im.height > lim:
            im = im.resize((max(1, round(im.width * lim / im.height)), lim), Image.LANCZOS)
        a = np.array(im)
    a.setflags(write=False)
    with _img_lock:
        _img_cache[key] = a
        while len(_img_cache) > 12:
            _img_cache.popitem(last=False)
    return a


# ---------------------------------------------------------------- audio
_audio_locks: dict[str, threading.Lock] = {}
_guard = threading.Lock()


def _lock_for(key: str) -> threading.Lock:
    with _guard:
        return _audio_locks.setdefault(key, threading.Lock())


def conform_audio(m: dict, cancel=None, on_time=None) -> Path | None:
    """48 kHz stereo FLAC aligned to the start of the video, so long recordings can be read in small pieces."""
    if not m.get("has_audio"):
        return None
    out = cache("audio", m["fp"] + ".flac")
    with _lock_for(m["fp"]):
        if not out.exists():
            tmp = out.with_suffix(".part.flac")
            run_ffmpeg(["-i", m["path"], "-map", "0:a:0", "-vn", "-af", "aresample=async=1000:first_pts=0", "-ar", str(SR), "-ac", "2",
                        "-sample_fmt", "s16", "-compression_level", "2", str(tmp)], cancel, on_time)
            os.replace(tmp, out)
    return out


def read_audio(path, start: float, dur: float) -> np.ndarray:
    """Float32 (n, 2) from a conformed file, zero-padded outside the recording."""
    import soundfile as sf
    n, s0 = int(round(dur * SR)), int(round(start * SR))
    out = np.zeros((n, 2), np.float32)
    with sf.SoundFile(str(path)) as f:
        a, b = max(0, s0), min(f.frames, s0 + n)
        if b > a:
            f.seek(a)
            out[a - s0:b - s0] = f.read(b - a, dtype="float32", always_2d=True)[:, :2]
    return out


PEAKS = 100  # waveform peaks per second


def waveform(m: dict) -> np.ndarray:
    import soundfile as sf
    out = cache("wave", m["fp"] + ".npy")
    if out.exists():
        return np.load(out)
    src = conform_audio(m)
    if not src:
        return np.zeros(0, np.uint8)
    step, chunks = SR // PEAKS, []
    with sf.SoundFile(str(src)) as f:
        for b in f.blocks(blocksize=step * 6000, dtype="float32", always_2d=True):
            v = np.abs(b).max(1)
            v = np.pad(v, (0, -len(v) % step))
            chunks.append(v.reshape(-1, step).max(1))
    w = (np.concatenate(chunks or [np.zeros(1)]).clip(0, 1) * 255).astype(np.uint8)
    np.save(out, w)
    return w


# ---------------------------------------------------------------- pictures for the interface
def thumbnail(m: dict, t: float, h: int = 90) -> bytes:
    t = round(max(0.0, min(t, max(0, m["duration"] - 0.05))) * 2) / 2
    out = cache("thumbs", m["fp"], f"{t:.1f}_{h}.jpg")
    if out.exists():
        return out.read_bytes()
    if m["kind"] == "image":
        im = load_image(m["path"], max(h, 540))
    else:
        r = FrameReader(playable(m), h, m.get("space", "rec709"))
        try:
            r._seek(t)
            im = r._convert(r.nxt or r.cur) if (r.nxt or r.cur) is not None else np.zeros((h, h, 3), np.uint8)
        finally:
            r.close()
    im = im[..., :3]
    im = cv2.resize(im, (max(1, round(im.shape[1] * h / im.shape[0])), h), interpolation=cv2.INTER_AREA)
    data = cv2.imencode(".jpg", cv2.cvtColor(im, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 78])[1].tobytes()
    out.write_bytes(data)
    return data


# ---------------------------------------------------------------- proxies
def proxy_path(m: dict) -> Path:
    return cache("proxy", f"{m['fp']}_{settings.perf['proxy_height']}.mp4")


def has_proxy(m: dict) -> bool:
    return m["kind"] == "video" and proxy_path(m).exists()


def playable(m: dict) -> str:
    return str(proxy_path(m)) if has_proxy(m) else m["path"]


def wants_proxy(m: dict) -> bool:
    if m["kind"] != "video" or m.get("alpha"):
        return False
    heavy = m["codec"] in ("hevc", "prores", "av1", "vp9", "dnxhd") or m["height"] > 1100 or m["fps"] > 61
    return settings.perf["auto_proxy"] and heavy and m["height"] > settings.perf["proxy_height"]


def make_proxy(m: dict, cancel=None, progress=None) -> Path:
    out = proxy_path(m)
    if out.exists():
        return out
    tmp = out.with_suffix(".part.mp4")
    h = settings.perf["proxy_height"]
    try:
        run_ffmpeg(["-i", m["path"], "-map", "0:v:0", "-an", "-vf", f"scale=-2:{h}", "-fps_mode", "passthrough", "-c:v", "libx264", "-preset",
                    "veryfast", "-crf", "21", "-g", "15", "-bf", "0", "-pix_fmt", "yuv420p", str(tmp)], cancel,
                   lambda t: progress and progress(min(1, t / max(0.1, m["duration"]))))
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return out


def cache_usage() -> dict:
    root, out = settings.dir("cache_dir"), {}
    for d in root.iterdir() if root.exists() else []:
        if d.is_dir():
            out[d.name] = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
    return out


def clear_cache(kinds: list[str]):
    import shutil
    root = settings.dir("cache_dir")
    for k in [kinds] if isinstance(kinds, str) else kinds:
        if k not in ("audio", "wave", "thumbs", "proxy", "render", "afx", "analysis", "music"):
            raise ValueError("Unknown cache type")
        shutil.rmtree(root / k, ignore_errors=True)


def enforce_cache_limit():
    """Delete the least recently used rebuildable files once the cache passes the user's limit."""
    root = settings.dir("cache_dir")
    files = [(f.stat().st_atime, f.stat().st_size, f) for k in ("render", "afx", "thumbs", "proxy", "audio") for f in (root / k).rglob("*") if f.is_file()]
    total, lim = sum(f[1] for f in files), settings["cache_limit_gb"] * 2**30
    for _, size, f in sorted(files, key=lambda x: x[0]):
        if total <= lim:
            break
        try:
            f.unlink()
            total -= size
        except OSError:
            pass
