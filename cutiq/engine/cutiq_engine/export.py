"""Final rendering. Worker processes run the same Compositor as the preview and stream raw frames, in order, to one encoder."""
from __future__ import annotations
import copy, json, math, os, queue, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
import numpy as np
from .compositor import Compositor
from .config import NO_WINDOW, SR, Cancelled, disk_free_gb, ffmpeg, hardware, settings
from .audio import Mixer
from .model import clip_media, seq_len

FORMATS = {
    "mp4": dict(label="MP4 (H.264)", ext="mp4", v="libx264", a="aac"), "hevc": dict(label="MP4 (H.265/HEVC)", ext="mp4", v="libx265", a="aac"),
    "mov": dict(label="MOV (ProRes 422 HQ)", ext="mov", v="prores_ks", a="pcm_s16le"), "mov_alpha": dict(label="MOV (ProRes 4444, transparent)", ext="mov", v="prores_ks", a="pcm_s16le", alpha=True),
    "webm": dict(label="WebM (VP9)", ext="webm", v="libvpx-vp9", a="libopus"), "webm_alpha": dict(label="WebM (VP9, transparent)", ext="webm", v="libvpx-vp9", a="libopus", alpha=True),
    "gif": dict(label="Animated GIF", ext="gif", v="gif", a=None), "wav": dict(label="Audio only (WAV)", ext="wav", v=None, a="pcm_s24le"), "mp3": dict(label="Audio only (MP3)", ext="mp3", v=None, a="libmp3lame"),
    "m4a": dict(label="Audio only (AAC)", ext="m4a", v=None, a="aac"), "flac": dict(label="Audio only (FLAC)", ext="flac", v=None, a="flac"),
}
DEFAULTS = dict(format="mp4", width=0, height=0, fps=0, quality=70, bitrate=0, hw=False, range=None, captions=True, subtitles="none", loudness=None, name="", folder="")
PRESETS = {
    "YouTube 1080p": dict(format="mp4", short=1080, quality=78, loudness=-14), "YouTube 4K": dict(format="mp4", short=2160, quality=78, loudness=-14), "Instagram Reels": dict(format="mp4", short=1080, quality=74, loudness=-14, fps=30),
    "TikTok": dict(format="mp4", short=1080, quality=74, loudness=-14, fps=30), "YouTube Shorts": dict(format="mp4", short=1080, quality=78, loudness=-14), "WhatsApp (small)": dict(format="mp4", short=720, quality=48, loudness=-16),
    "Master (ProRes)": dict(format="mov", short=0, quality=90),
}


def clean(o: dict, s: dict) -> dict:
    o = dict(DEFAULTS, **{k: v for k, v in o.items() if k in DEFAULTS and v is not None})
    if o["format"] not in FORMATS:
        raise ValueError("Unknown export format.")
    o["width"], o["height"] = int(o["width"] or s["width"]) // 2 * 2, int(o["height"] or s["height"]) // 2 * 2
    if not (16 <= o["width"] <= 8192 and 16 <= o["height"] <= 8192):
        raise ValueError("Export size must be between 16 and 8192 pixels.")
    o["fps"] = float(o["fps"] or s["fps"])
    if not 1 <= o["fps"] <= 120:
        raise ValueError("Frame rate must be between 1 and 120.")
    o["quality"] = min(100, max(1, o["quality"]))
    o["bitrate"] = min(400, max(0, float(o["bitrate"])))
    a, b = o["range"] or (0, seq_len(s))
    o["range"] = [max(0, int(a)), min(int(b), seq_len(s))]
    if o["range"][1] <= o["range"][0]:
        raise ValueError("There is nothing to export. Add clips to the timeline first.")
    return o


def scaled(p, s, o):
    """The sequence at export size; every position is relative, so nothing else changes."""
    q = copy.deepcopy(s)
    q["width"], q["height"] = o["width"], o["height"]
    if not o["captions"]:
        for t in q["tracks"]:
            if t["role"] == "captions":
                t["hidden"] = True
    return q


def crf(o):
    return round(36 - o["quality"] * 0.22)  # 70 -> 21, 100 -> 14


def estimate(s, o) -> dict:
    o = clean(o, s)
    d = (o["range"][1] - o["range"][0]) / s["fps"]
    f, px = FORMATS[o["format"]], o["width"] * o["height"] * o["fps"]
    if not f["v"]:
        rate = dict(wav=2304, mp3=256, m4a=256, flac=1300)[o["format"]] * 1000
    elif o["bitrate"]:
        rate = o["bitrate"] * 1e6 + 256e3
    else:
        bpp = dict(mp4=0.085, hevc=0.05, webm=0.055, webm_alpha=0.07, mov=1.55, mov_alpha=2.4, gif=1.6)[o["format"]]
        rate = px * bpp * (2 ** ((o["quality"] - 70) / 27) if f["v"] not in ("prores_ks", "gif") else 1) + 256e3
    return dict(seconds=d, bytes=int(rate * d / 8), free_gb=round(disk_free_gb(settings.dir("export_dir")), 1), **{k: o[k] for k in ("width", "height", "fps")})


def review(p, s) -> list[dict]:
    """Things a person should look at before sharing: consent, private footage, blur coverage, missing files."""
    from . import analyze as AN
    out, seen = [], {}

    def walk(q):
        for t in q["tracks"]:
            if t["hidden"] and t["kind"] != "audio" or t["muted"] and t["kind"] == "audio":
                continue
            for c in t["clips"]:
                if c["kind"] == "sequence":
                    walk(p["sequences"][c["seq"]])
                m = clip_media(p, c)
                if m and c["enabled"]:
                    e = seen.setdefault(m["id"], dict(m=m, clips=[]))
                    e["clips"].append((c, q["fps"]))
    walk(s)
    for e in seen.values():
        m = e["m"]
        if not os.path.exists(m["path"]):
            out.append(dict(level="error", text=f"{m['name']} is missing. Relink it before exporting.", media=m["id"]))
        if m.get("private"):
            out.append(dict(level="warn", text=f"{m['name']} is marked private.", media=m["id"]))
        if m.get("consent") in ("pending", "denied"):
            out.append(dict(level="warn", text=f"Consent for {m['name']} is {m['consent']}.", media=m["id"]))
        for c, fps in e["clips"]:
            fx = [x for x in c["effects"] if x["type"] == "face_blur" and x["enabled"]]
            if fx:
                cov = blur_coverage(m, c, fps)
                if cov is None:
                    out.append(dict(level="warn", text=f"Faces in {m['name']} have not been tracked yet. Run \"Track faces\" and check the result.", media=m["id"]))
                elif cov["gaps"]:
                    out.append(dict(level="warn", text=f"Face blur in {m['name']}: check {len(cov['gaps'])} moment(s) where tracking was lost.", media=m["id"], clip=c["id"], gaps=cov["gaps"]))
                if fx[0]["params"].get("skip"):
                    out.append(dict(level="info", text=f"{len(fx[0]['params']['skip'])} face(s) in {m['name']} are set to stay visible.", media=m["id"]))
            if any(x["type"] == "plate_blur" and x["enabled"] for x in c["effects"]) and not AN.load(m, "plates"):
                out.append(dict(level="warn", text=f"Number plates in {m['name']} have not been tracked yet, so none are blurred.", media=m["id"]))
    return out


def blur_coverage(m, c, fps):
    """Moments in a clip where a tracked face disappears although it was on screen just before and after, or near the clip's middle."""
    from . import analyze as AN
    from .model import src_span
    d = AN.load(m, "faces")
    if not d:
        return None
    a, b = c["in"], c["in"] + src_span(c, fps)
    iv = sorted((max(a, t["s"][0][0]), min(b, t["s"][-1][0])) for t in d["tracks"] if t["s"][0][0] < b and t["s"][-1][0] > a)
    gaps, last = [], None
    for x, y in iv:
        if last is not None and x - last > 0.5:
            gaps.append([round(last, 2), round(x, 2)])
        last = max(last or 0, y)
    for t in d["tracks"]:
        q = [r for r in t["s"] if a <= r[0] <= b]
        gaps += [[round(u[0], 2), round(v[0], 2)] for u, v in zip(q, q[1:]) if v[0] - u[0] > 0.6]
    return dict(faces=len(iv), gaps=sorted(gaps))


def audio_file(p, s, o, path, cancel=None, progress=None):
    import soundfile as sf
    m, fps = Mixer(p), s["fps"]
    a, b = o["range"][0] / fps, o["range"][1] / fps
    q = s
    if o["loudness"] is not None:
        from .audio import loudness

        def it():
            t = a
            while t < b:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                yield m.render(dict(s, master=0.0), t, min(10.0, b - t))
                t += 10
        l = loudness(it())
        if l["lufs"] > -60:
            q = dict(s, master=float(np.clip(o["loudness"] - l["lufs"], -20, 20)))
    n, k = int(round((b - a) * SR)), 0
    with sf.SoundFile(str(path), "w", SR, 2, "PCM_24") as f:
        while k < n:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            c = min(SR * 10, n - k)
            f.write(m.render(q, a + k / SR, c / SR))
            k += c
            progress and progress(k / n)
    return m.warnings


def _frames(p, s, o, alpha, cancel):
    """Yield raw frames in order, using several processes for longer jobs."""
    total = math.ceil((o["range"][1] - o["range"][0]) / s["fps"] * o["fps"] - 1e-6)
    step = s["fps"] / o["fps"]
    import psutil
    want = max(1, min(settings.perf["workers"], (os.cpu_count() or 2) - 1, int(psutil.virtual_memory().available / 2**30 / (0.6 + o["width"] * o["height"] / 4e6))))
    if want == 1 or total < 90:
        c = Compositor(p)
        try:
            for i in range(total):
                yield pack(c.frame(s, o["range"][0] + i * step, alpha), alpha)
        finally:
            c.close()
        return
    size = o["width"] * o["height"] * (4 if alpha else 3)
    chunk = max(4, min(24, int(150e6 / size)))
    with tempfile.TemporaryDirectory(prefix="cutiq-", ignore_cleanup_errors=True) as d:
        job = Path(d) / "job.json"
        job.write_text(json.dumps(dict(p={k: p[k] for k in ("media", "sequences")}, s=s, start=o["range"][0], step=step, total=total, chunk=chunk, n=want, alpha=alpha)), "utf-8")
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(Path(__file__).parent.parent), os.environ.get("PYTHONPATH", "")]), OPENCV_FOR_THREADS_NUM="2")
        ps, ready, stop = [], [queue.Queue(chunk) for _ in range(want)], threading.Event()

        def collect(w, q):  # each process has room for one whole turn, so it works on while the others are being read
            b = b"-"
            while b and not stop.is_set():
                try:
                    b = w.stdout.read(size)
                except (OSError, ValueError):
                    b = b""
                while not stop.is_set():
                    try:
                        q.put(b, timeout=0.2)
                        break
                    except queue.Full:
                        pass
        try:
            for i in range(want):
                with open(Path(d) / f"e{i}", "wb") as err:
                    ps.append(subprocess.Popen([sys.executable, "-m", "cutiq_engine.render_worker", str(job), str(i)], stdout=subprocess.PIPE, stderr=err, env=env, bufsize=size, **NO_WINDOW))
                threading.Thread(target=collect, args=(ps[i], ready[i]), daemon=True).start()
            for i in range(total):
                b = ready[(i // chunk) % want].get()
                if len(b) != size:
                    err = (Path(d) / f"e{(i // chunk) % want}").read_text("utf-8", "replace").strip().splitlines()
                    raise RuntimeError("Rendering stopped: " + (err[-1] if err else "a render process ended early. The computer may be low on memory."))
                yield b
        finally:
            stop.set()
            for w in ps:
                w.kill()
            for w in ps:
                try:
                    w.wait(10)
                except subprocess.TimeoutExpired:
                    pass


def pack(r, alpha):
    if alpha:
        return np.dstack([r[0], (r[1] * 255 + 0.5).astype(np.uint8)]).tobytes()
    return np.ascontiguousarray(r).tobytes()


def video_args(o, hw_ok) -> list[str]:
    f = FORMATS[o["format"]]
    v, q, br = f["v"], o["quality"], o["bitrate"]
    gop = ["-g", str(int(o["fps"] * 2))]
    tag = ["-vf", "scale=out_color_matrix=bt709:out_range=tv:flags=accurate_rnd+full_chroma_int", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]
    if v == "libx264" and o["hw"] and hw_ok:
        e = hw_ok[0]
        rate = br or o["width"] * o["height"] * o["fps"] * 0.11 * 2 ** ((q - 70) / 27) / 1e6
        return ["-c:v", e, "-b:v", f"{rate:.2f}M", "-maxrate", f"{rate * 1.6:.2f}M", "-bufsize", f"{rate * 2:.2f}M", *gop, *tag, "-pix_fmt", "yuv420p" if "qsv" not in e else "nv12", "-movflags", "+faststart"]
    rc = ["-b:v", f"{br}M", "-maxrate", f"{br * 1.5}M", "-bufsize", f"{br * 2}M"] if br else ["-crf", str(crf(o))]
    if v == "libx264":
        return ["-c:v", v, "-preset", "medium" if q > 85 else "faster" if q > 60 else "veryfast", *rc, *gop, *tag, "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    if v == "libx265":
        return ["-c:v", v, "-preset", "fast", *(rc if br else ["-crf", str(crf(o) + 3)]), *gop, *tag, "-pix_fmt", "yuv420p", "-tag:v", "hvc1", "-movflags", "+faststart", "-x265-params", "log-level=error"]
    if v == "prores_ks":
        return ["-c:v", v, "-profile:v", "4" if f.get("alpha") else "3", "-vendor", "apl0", *tag, "-pix_fmt", "yuva444p10le" if f.get("alpha") else "yuv422p10le"]
    if v == "libvpx-vp9":
        return ["-c:v", v, "-row-mt", "1", "-deadline", "good", "-cpu-used", "4", *(rc if br else ["-crf", str(crf(o) + 9), "-b:v", "0"]), *gop, *tag, "-pix_fmt", "yuva420p" if f.get("alpha") else "yuv420p"]
    return ["-filter_complex", "[0:v]split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a", "-loop", "0"]


def safe_name(n):
    n = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", n).strip(" .")[:100] or "CUTIQ export"
    return "_" + n if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", n) else n


def out_path(o, s) -> Path:
    d = Path(o["folder"]) if o["folder"] else settings.dir("export_dir")
    if not d.is_dir():
        raise ValueError("The export folder does not exist.")
    ext, base = FORMATS[o["format"]]["ext"], safe_name(o["name"] or s["name"])
    p, i = d / f"{base}.{ext}", 2
    while p.exists():  # never overwrite anything
        p, i = d / f"{base} ({i}).{ext}", i + 1
    return p


def export(p, sid, opts, cancel=None, progress=None) -> dict:
    s0 = p["sequences"][sid]
    o = clean(opts, s0)
    errs = [r["text"] for r in review(p, s0) if r["level"] == "error"]
    if errs:
        raise ValueError(errs[0])
    est, out = estimate(s0, o), out_path(o, s0)
    if disk_free_gb(out.parent) * 2**30 < est["bytes"] * 1.3 + 2e8:
        raise RuntimeError(f"Not enough free disk space in {out.parent}: about {est['bytes'] / 1e9:.1f} GB is needed.")
    f, s, t0 = FORMATS[o["format"]], scaled(p, s0, o), time.time()
    part = out.with_name(out.stem + ".part." + f["ext"])
    warnings: set = set()
    total = math.ceil((o["range"][1] - o["range"][0]) / s["fps"] * o["fps"] - 1e-6)
    with tempfile.TemporaryDirectory(prefix="cutiq-", ignore_cleanup_errors=True) as d:
        wav, enc = Path(d) / "a.wav", None
        try:
            if f["a"]:
                progress and progress(0.0, "Mixing sound")
                warnings |= audio_file(p, s, o, wav, cancel, lambda q: progress and progress(q * (0.05 if f["v"] else 0.9), "Mixing sound"))
            ab = ["-c:a", f["a"], *(["-b:a", "256k"] if f["a"] in ("aac", "libmp3lame") else ["-b:a", "160k"] if f["a"] == "libopus" else [])] if f["a"] else []
            log: list = []
            if not f["v"]:
                from .config import run_ffmpeg
                run_ffmpeg(["-i", str(wav), *ab, str(part)], cancel)
            else:
                alpha = bool(f.get("alpha"))
                hw = hardware()["hw_encoders"] if o["hw"] else []
                cmd = [ffmpeg(), "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgba" if alpha else "rgb24", "-s", f"{o['width']}x{o['height']}", "-r", f"{o['fps']:g}", "-i", "-",
                       *(["-i", str(wav), "-map", "0:v", "-map", "1:a"] if f["a"] else []), *video_args(o, hw), *ab, str(part)]
                enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, **NO_WINDOW)
                th = threading.Thread(target=lambda: log.extend(enc.stderr.read().decode("utf-8", "replace").splitlines()), daemon=True)
                th.start()
                t1 = time.time()
                try:
                    for i, b in enumerate(_frames(p, s, o, alpha, cancel)):
                        if cancel is not None and cancel.is_set():
                            raise Cancelled()
                        enc.stdin.write(b)
                        if progress and i % 4 == 0:
                            el = time.time() - t1
                            progress(0.05 + 0.94 * (i + 1) / total, "Rendering", dict(eta=round(el / (i + 1) * (total - i - 1)), fps=round((i + 1) / max(el, 0.01), 1), size=part.stat().st_size if part.exists() else 0))
                    enc.stdin.close()
                except OSError as e:
                    try:
                        enc.wait(5)
                    except subprocess.TimeoutExpired:  # the encoder is fine, something else went wrong
                        raise RuntimeError(f"The export stopped: {e}") from e
                    th.join(5)
                    raise RuntimeError("The video encoder stopped: " + (" | ".join(log[-3:]) or "unknown reason"))
                if enc.wait() != 0:
                    raise RuntimeError("The video encoder failed: " + " | ".join(log[-3:]))
            os.replace(part, out)
        finally:
            if enc and enc.poll() is None:
                enc.kill()
                enc.wait()
            part.unlink(missing_ok=True)
    files = [str(out)]
    if o["subtitles"] in ("srt", "vtt"):
        sub = out.with_suffix("." + o["subtitles"])
        if not sub.exists():
            from .subtitles import dump
            sub.write_text(dump(s0, o["subtitles"], o["range"][0]), "utf-8")
            files.append(str(sub))
    return dict(path=str(out), files=files, bytes=out.stat().st_size, seconds=round(time.time() - t0, 1), warnings=sorted(warnings))
