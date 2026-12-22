import json, subprocess
import av, numpy as np
from cutiq_engine import media
from cutiq_engine.model import find
from cutiq_engine.ops import apply
from conftest import add


def ffprobe(f):
    return json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(f)], capture_output=True, check=True).stdout)


def stream(f, kind="video"):
    return next((s for s in ffprobe(f)["streams"] if s["codec_type"] == kind), None)


def frames(f):
    with av.open(str(f)) as c:
        return [x.to_ndarray(format="rgb24") for x in c.decode(video=0)]


def sound(f):
    with av.open(str(f)) as c:
        r = av.AudioResampler("fltp", "stereo", 48000)
        out = [y.to_ndarray() for x in c.decode(audio=0) for y in r.resample(x)] + [y.to_ndarray() for y in r.resample(None)]
    return np.concatenate(out, 1).T


def timeline(p, *paths, **k):
    """Lay files end to end. -> project, [clip ids of the first clip kind of each]"""
    at, out = 0, []
    for f in paths:
        p, m = add(p, f)
        p, r = apply(p, [dict(op="add_media", media=m, start=at, **k)])
        at = max(c["start"] + c["dur"] for t in p["sequences"][p["active"]]["tracks"] for c in t["clips"])
        out.append(r[0][0])
    return p, out


def psnr(a, b):
    return 10 * np.log10(255 ** 2 / max(1e-9, ((a.astype(float) - b.astype(float)) ** 2).mean()))


def beep_times(f):
    """Seconds at which a beep begins (after at least 0.2 s without one)."""
    y = np.abs(sound(f)[:, 0])
    k = y[:len(y) // 48 * 48].reshape(-1, 48).max(1)
    on = [i / 1000 for i in range(1, len(k)) if k[i] > 0.1 and k[i - 1] <= 0.1]
    return [t for i, t in enumerate(on) if i == 0 or t - on[i - 1] > 0.2]
