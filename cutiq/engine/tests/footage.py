"""Synthetic test footage with known properties: good, blurry, shaky, dark and duplicate shots, and interviews whose exact words are known."""
import os, shutil, subprocess, tempfile
from pathlib import Path
import cv2, numpy as np, soundfile as sf
from cutiq_engine.config import ffmpeg

SR = 48000
A = [  # (sentence, pause after)
    ("Hello, um, is this thing on.", 1.2), ("My name is Thabo and I grew up in a small town near the coast.", 0.6), ("When I moved to the city I felt completely alone.", 0.7),
    ("I remember sitting in my room and nobody called me for weeks.", 4.5), ("The parking there is quite expensive on a Tuesday.", 0.8), ("My mother never gave up on me and that changed my life.", 0.9),
    ("I learned that asking for help is not a weakness.", 0.8), ("I learned that asking for help is not a weakness.", 1.0), ("My advice is to talk to someone today, because tomorrow can be better.", 1.2)]
B = [("Why do we pretend that everything is always fine.", 0.8), ("I lost my best friend and I never told anyone how much it hurt.", 0.9), ("We sell cables and adapters and some other things.", 0.7),
     ("People need a community where they feel they belong.", 0.8), ("I hope the future is kinder to all of us.", 1.0)]


def ff(*a):
    subprocess.run([ffmpeg(), "-v", "error", "-y", *map(str, a)], check=True)


def texture(w=1700, h=1000, seed=0):
    r = np.random.default_rng(seed)
    im = np.zeros((h, w, 3), np.uint8)
    im[:] = np.linspace(60, 170, h)[:, None, None]
    for _ in range(260):
        c = tuple(int(v) for v in r.integers(30, 230, 3))
        x, y, s = int(r.integers(0, w)), int(r.integers(0, h)), int(r.integers(8, 90))
        cv2.rectangle(im, (x, y), (x + s, y + s // 2), c, -1) if r.random() < 0.5 else cv2.circle(im, (x, y), s // 2, c, -1)
    return im


def write_video(path, frames, fps=30, audio=None, extra=()):
    it = iter(frames)
    f0 = next(it)
    h, w = f0.shape[:2]
    tmp = str(path) + ".wav"
    if audio is not None:
        sf.write(tmp, audio, SR)
    p = subprocess.Popen([ffmpeg(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-", *(["-i", tmp] if audio is not None else []),
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", *extra, str(path)], stdin=subprocess.PIPE)
    p.stdin.write(f0.tobytes())
    for f in it:
        p.stdin.write(f.tobytes())
    p.stdin.close()
    assert p.wait() == 0
    if audio is not None:
        os.unlink(tmp)


def pan(im, n, w=1280, h=720, shake=0.0, blur=0.0, dark=1.0, speed=1.0, seed=1):
    r = np.random.default_rng(seed)
    for i in range(n):
        x, y = 40 + i * speed + r.normal() * shake, 40 + i * speed * 0.3 + r.normal() * shake
        f = cv2.warpAffine(im, np.float32([[1, 0, -x], [0, 1, -y]]), (w, h), borderMode=cv2.BORDER_REFLECT)
        if blur:
            f = cv2.GaussianBlur(f, (0, 0), blur)
        yield np.clip(f * dark, 0, 255).astype(np.uint8)


def frame_code(n, fps=30, w=320, h=240):
    """Frame number written as 12 black/white blocks, so exact frames can be identified after export."""
    for i in range(n):
        f = np.full((h, w, 3), 90, np.uint8)
        for b in range(12):
            f[40:200, 10 + b * 25:10 + b * 25 + 22] = 235 if i >> b & 1 else 16
        yield f


def read_code(rgb):
    h, w = rgb.shape[:2]
    return sum(1 << b for b in range(12) if rgb[int(h * 0.5), int((21 + b * 25) / 320 * w)].mean() > 125)


def speech(lines, voice, noise=0.0005, seed=0):
    """-> audio, transcript segments with word times."""
    r, out, segs, t = np.random.default_rng(seed), [np.zeros(int(0.8 * SR))], [], 0.8
    for txt, gap in lines:
        w = os.path.join(tempfile.gettempdir(), f"cutiq_{os.getpid()}.wav")
        subprocess.run(["espeak-ng", "-v", voice, "-s", "150", "-w", w, txt], check=True)
        y, sr = sf.read(w)
        os.unlink(w)
        y = np.interp(np.arange(int(len(y) * SR / sr)) * sr / SR, np.arange(len(y)), y) * 0.6
        nz = np.flatnonzero(np.abs(y) > 0.01)
        y = y[nz[0]:nz[-1]]
        d, ws = len(y) / SR, txt.split()
        k = np.cumsum([0] + [len(x) + 1.5 for x in ws])
        k = k / k[-1] * d
        segs.append(dict(s=t, e=t + d, words=[dict(w=x, s=t + k[i], e=t + k[i + 1] - 0.02, p=0.95) for i, x in enumerate(ws)]))
        out += [y, np.zeros(int(gap * SR))]
        t += (len(y) + int(gap * SR)) / SR
    y = np.concatenate(out)
    return y + r.normal(0, noise, len(y)), segs


def portrait(smile=0.6, h=720, w=560):
    """A procedurally drawn, entirely fictional face that real face detectors accept."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    im = np.zeros((h, w, 3), np.float32)
    im[:] = (92, 104, 120)
    e = lambda cx, cy, rx, ry: np.hypot((x - cx * w) / (rx * w), (y - cy * h) / (ry * h))

    def lay(m, col, soft=0.03):
        k = np.clip((1 - m) / soft, 0, 1)[..., None]
        im[:] = im * (1 - k) + np.array(col, np.float32) * k
    lay(e(0.5, 1.12, 0.52, 0.33), (48, 66, 92), 0.05)      # shoulders
    lay(e(0.5, 0.40, 0.33, 0.35), (44, 30, 24), 0.05)      # hair
    lay(e(0.5, 0.80, 0.13, 0.14), (176, 126, 98), 0.1)     # neck
    lay(e(0.5, 0.47, 0.27, 0.32), (206, 154, 122), 0.06)   # face
    im[:] *= (1 - 0.28 * np.clip(e(0.42, 0.40, 0.42, 0.46) - 0.45, 0, 1) * (e(0.5, 0.47, 0.27, 0.32) < 1))[..., None]
    for s in (-1, 1):
        cx = 0.5 + s * 0.115
        lay(e(cx, 0.425, 0.075, 0.036), (150, 104, 84), 0.8)
        lay(e(cx, 0.43, 0.052, 0.022), (240, 236, 230), 0.15)
        lay(e(cx, 0.43, 0.022, 0.021), (62, 40, 28), 0.15)
        lay(e(cx, 0.43, 0.010, 0.010), (12, 10, 10), 0.2)
        lay(e(cx - 0.006, 0.425, 0.005, 0.004), (255, 255, 255), 0.3)
        lay(e(cx, 0.375, 0.075, 0.012), (52, 34, 26), 0.6)
        lay(e(0.5 + s * 0.028, 0.565, 0.014, 0.008), (110, 66, 54), 0.6)
    lay(e(0.488, 0.52, 0.018, 0.075), (226, 178, 146), 0.9)
    lay(e(0.5, 0.572, 0.05, 0.012), (170, 116, 92), 0.9)
    c = 0.655 - 0.03 * smile * np.clip(np.abs(x / w - 0.5) / 0.11, 0, 1.2) ** 2
    d = np.hypot((x / w - 0.5) / (0.09 + 0.03 * smile), (y / h - c) / (0.016 + 0.012 * smile))
    lay(d, (168, 74, 72), 0.25)
    lay(d * 1.45, (244, 240, 236), 0.2)
    return cv2.GaussianBlur(np.clip(im, 0, 255).astype(np.uint8), (0, 0), 1.2)


def person(face, n, w=1280, h=720, cx=0.5, seed=0, move=0.0):
    bg = cv2.GaussianBlur(texture(w, h, seed + 50), (0, 0), 6)
    if face is not None:
        k = h * 0.95 / face.shape[0]
        fc = cv2.resize(face, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    for i in range(n):
        f = bg.copy()
        if face is not None:
            x = int(w * (cx + move * np.sin(i / 40)) - fc.shape[1] / 2 + 3 * np.sin(i / 25))
            x0, x1 = max(0, x), min(w, x + fc.shape[1])
            f[h - fc.shape[0]:, x0:x1] = fc[:, x0 - x:x1 - x]
        yield f


def build(d: Path) -> dict:
    d.mkdir(parents=True, exist_ok=True)
    face, out = portrait(), {}
    if shutil.which("espeak-ng"):
        for name, lines, voice, cx in (("interview_a", A, "en-us", 0.36), ("interview_b", B, "en-gb+f3", 0.64)):
            au, segs = speech(lines, voice, seed=len(name))
            n = int(len(au) / SR * 30)
            f = d / f"{name}.mp4"
            if not f.exists():
                write_video(f, person(face, n, cx=cx, seed=len(lines)), audio=au)
            out[name] = (f, segs)
    im, im2 = texture(seed=1), texture(seed=2)
    for name, src, kw in (("good", im, dict(speed=1.4)), ("good_copy", im, dict(speed=1.4, seed=9)), ("other", im2, dict(speed=2.2)), ("blurry", im, dict(blur=9)), ("shaky", im2, dict(shake=14)), ("dark", im, dict(dark=0.07))):
        f = d / f"{name}.mp4"
        if not f.exists():
            write_video(f, pan(src, 150, **kw))
        out[name] = (f, None)
    f = d / "cuts.mp4"  # three shots with a black gap: cuts at exactly frames 60, 100, 130
    if not f.exists():
        write_video(f, [*pan(im, 60), *pan(im2, 40), *[np.zeros((720, 1280, 3), np.uint8)] * 30, *pan(texture(seed=3), 50)])
    out["cuts"] = (f, None)
    f = d / "code.mp4"
    if not f.exists():
        t = np.arange(10 * SR) / SR
        beep = np.where((t % 1) < 0.05, np.sin(2 * np.pi * 1000 * t) * 0.6, 0)  # a beep starts exactly on every full second
        write_video(f, frame_code(300), audio=beep, extra=["-bf", "2", "-g", "48"])
    out["code"] = (f, None)
    return out
