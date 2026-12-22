"""Footage analysis. Every stage measures real pixels or samples, is cached per file and can resume after a stop."""
from __future__ import annotations
import json, math, os, re, threading
from functools import lru_cache
import cv2, numpy as np
from . import audio as AU, media as MD, models
from .config import Cancelled, atomic_write, cache, settings

FILLERS = {"um", "uh", "umm", "uhm", "erm", "er", "ah", "hmm", "mm", "mhm", "uh-huh"}


def f_of(m, name):
    return cache("analysis", m["fp"], name)


def load(m, name):
    p = f_of(m, name + ".json")
    return _load(str(p), p.stat().st_mtime_ns) if p.exists() else None


@lru_cache(512)
def _load(p, _t):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save(m, name, d):
    atomic_write(f_of(m, name + ".json"), json.dumps(d))
    return d


def _chk(cancel):
    if cancel is not None and cancel.is_set():
        raise Cancelled()


# ---------------------------------------------------------------- picture
COLS = ["t", "sharp", "luma", "dark", "bright", "contrast", "colour", "vx", "vy", "resid", "faces", "fx", "fy", "fw", "fh", "smile", "mouth", "person"]


def visual(m, cancel=None, progress=None) -> dict | None:
    """Per-sample measurements plus frame-accurate shot boundaries."""
    if m["kind"] == "audio":
        return None
    d = load(m, "visual")
    if d:
        return d
    has = {k: models.installed(k) for k in ("face", "landmarks", "objects", "image_embed")}
    if m["kind"] == "image":
        im = MD.load_image(m["path"], 720)[..., :3]
        row, _, _ = _measure(im, None, 0.0, has, True)
        return save(m, "visual", dict(cols=COLS, rows=[row], shots=[[0, 5, _emb(im, has)]], objects=_obj(im, 0.0, has), black=[], fps=1))
    part = f_of(m, "visual.part.json")
    st = dict(rows=[], cuts=[0.0], objects=[], embs=[], pos=0.0, last=None, diffs=[])
    if part.exists():
        try:
            st = json.loads(part.read_text())
        except ValueError:
            pass
    fps_a = settings.perf["analysis_fps"]
    r = MD.FrameReader(MD.playable(m), 360, m.get("space", "rec709"))
    try:
        prev_tiny, pend, next_s, n = None, None, st["pos"], len(st["rows"])
        for t, f in r.times(st["pos"]):
            if t < st["pos"] - 1e-3:
                continue
            _chk(cancel)
            tiny = f.reformat(64, 36, "rgb24", interpolation="AREA").to_ndarray().astype(np.int16)
            if prev_tiny is not None:
                df = float(np.abs(tiny - prev_tiny).mean())
                med = float(np.median(st["diffs"][-24:])) if st["diffs"] else 0.0
                if df > 14 and df > 3.2 * med + 6 and t - st["cuts"][-1] > 0.35:
                    st["cuts"].append(round(t, 4))
                    st["diffs"] = []
                    pend = None
                else:
                    st["diffs"] = (st["diffs"] + [round(df, 2)])[-24:]
            prev_tiny = tiny
            if pend is not None:  # adjacent frame pair gives true frame-to-frame camera motion
                g2 = _gray(r._convert(f))
                (dx, dy), resid = _shift(pend[1], g2)
                row = pend[0]
                k = min(4.0, 1 / max(1e-3, t - row[0]) / 30)  # per-frame shift normalised to 30 fps
                row[7], row[8], row[9] = round(dx * k, 5), round(dy * k, 5), round(resid, 3)
                st["rows"].append(row)
                pend = None
            if t >= next_s - 1e-3:
                im = r._convert(f)
                row, g, _ = _measure(im, None, t, has, n % 3 == 0)
                pend = (row, g)
                n += 1
                next_s = t + 1 / fps_a
                if has["objects"] and (not st["objects"] or t - st["objects"][-1][0] >= 2):
                    st["objects"] += _obj(im, t, has) or [[round(t, 2), "", 0, 0, 0, 0, 0]]
                if n % 150 == 0:
                    st["pos"] = round(t + 1e-3, 4)
                    atomic_write(part, json.dumps(st))
                if progress and n % 8 == 0:
                    progress(min(0.99, t / max(0.1, m["duration"])))
        if pend is not None:
            st["rows"].append(pend[0])
        dur = m["duration"]
        ends = st["cuts"][1:] + [dur]
        shots = []
        for a, b in zip(st["cuts"], ends):
            if b - a < 0.1:
                continue
            shots.append([a, b, _emb(r.get((a + b) / 2), has)])
            _chk(cancel)
    finally:
        r.close()
    rows = st["rows"]
    black, i = [], 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j][2] < 0.06 and rows[j][5] < 0.03:
            j += 1
        if j - i >= 2:
            black.append([rows[i][0], rows[j - 1][0] + 1 / fps_a])
        i = max(j, i + 1)
    d = save(m, "visual", dict(cols=COLS, rows=rows, shots=shots, objects=[o for o in st["objects"] if o[1]], black=black, fps=fps_a))
    part.unlink(missing_ok=True)
    return d


def _gray(im):
    return cv2.resize(cv2.cvtColor(im[..., :3], cv2.COLOR_RGB2GRAY), (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32)


_win = cv2.createHanningWindow((160, 90), cv2.CV_32F)


def _shift(a, b):
    (dx, dy), resp = cv2.phaseCorrelate(a, b, _win)
    if resp < 0.05 or abs(dx) > 50 or abs(dy) > 30:
        dx = dy = 0.0
    w = cv2.warpAffine(a, np.float32([[1, 0, dx], [0, 1, dy]]), (160, 90), borderMode=cv2.BORDER_REPLICATE)
    return (dx / 160, dy / 90), float(np.abs(w - b)[8:-8, 8:-8].mean())


def _emb(im, has):
    if not has["image_embed"]:
        s = cv2.resize(im[..., :3], (8, 8), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
        s -= s.mean()
        return (s / (np.linalg.norm(s) + 1e-6)).round(4).tolist()
    return models.embed_image(im[..., :3]).round(4).tolist()


def _obj(im, t, has):
    return [[round(t, 2), n, round(s, 2), *[round(v, 3) for v in b]] for n, s, *b in models.detect_objects(im[..., :3])] if has["objects"] else []


def _measure(im, _, t, has, faces_full):
    im = np.ascontiguousarray(im[..., :3])
    g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
    k = 360 / max(1, g.shape[0])
    if k < 0.98:
        g = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    lap = cv2.Laplacian(cv2.GaussianBlur(g, (3, 3), 0), cv2.CV_32F)
    bl = np.sort(np.abs(lap[:g.shape[0] // 6 * 6, :g.shape[1] // 8 * 8]).reshape(6, g.shape[0] // 6, 8, -1).mean((1, 3)).ravel())
    sharp = float(bl[-12:].mean())  # sharpest quarter of the picture: a blurred background must not count as out of focus
    con = float(g.std() / 255)
    rg, yb = im[::4, ::4, 0].astype(np.float32) - im[::4, ::4, 1], (im[::4, ::4, 0].astype(np.float32) + im[::4, ::4, 1]) / 2 - im[::4, ::4, 2]
    colour = float(np.hypot(rg.std(), yb.std()) + 0.3 * np.hypot(rg.mean(), yb.mean())) / 255
    nf, fb, sm, mo = 0, (0, 0, 0, 0), 0.0, 0.0
    if has["face"]:
        fs = models.detect_faces(im, conf=0.55)
        nf = len(fs)
        if fs:
            fb = max(fs, key=lambda b: b[2] * b[3])[:4]
            if has["landmarks"] and faces_full:
                e = models.expressions(im)
                sm, mo = e["smile"], e["mouth_open"]
    row = [round(t, 4), round(sharp, 3), round(float(g.mean()) / 255, 4), round(float((g < 8).mean()), 4), round(float((g > 248).mean()), 4), round(con, 4), round(colour, 4),
           0.0, 0.0, 0.0, nf, *[round(float(v), 4) for v in (fb[0] + fb[2] / 2, fb[1] + fb[3] / 2, fb[2], fb[3])], round(sm, 3), round(mo, 3), 0]
    return row, cv2.resize(g, (160, 90), interpolation=cv2.INTER_AREA).astype(np.float32), im


# ---------------------------------------------------------------- sound
_vad_lock = threading.Lock()


def speech_regions(m, compute=True):
    """[(start, end)] of speech from the bundled Silero detector; None if it cannot run."""
    if not m.get("has_audio"):
        return []
    d = load(m, "vad")
    if d is None and compute:
        try:
            from faster_whisper.vad import VadOptions, get_speech_timestamps
        except (ImportError, OSError):
            return None
        with _vad_lock:
            d = load(m, "vad")
            if d is None:
                out, step = [], 300.0
                for i in range(max(1, math.ceil(m["duration"] / step))):
                    y = AU.mono(m, 16000, i * step, step)
                    if len(y) < 512:
                        continue
                    pk = np.percentile(np.abs(y), 99.5)
                    y = y * min(8.0, 0.5 / max(pk, 1e-4)) if pk < 0.3 else y  # quiet phone recordings still need to be heard
                    for q in get_speech_timestamps(y, VadOptions(min_silence_duration_ms=250, speech_pad_ms=60, threshold=0.45)):
                        a, b = q["start"] / 16000 + i * step, q["end"] / 16000 + i * step
                        if out and a - out[-1][1] < 0.05:
                            out[-1][1] = round(b, 3)
                        else:
                            out.append([round(a, 3), round(b, 3)])
                d = save(m, "vad", out)
    return d


GROUPS = dict(laughter=["Laughter", "Giggle", "Chuckle, chortle", "Belly laugh", "Snicker", "Baby laughter"], music=["Music", "Singing", "Musical instrument", "Song"],
              wind=["Wind", "Wind noise (microphone)", "Rustling leaves"], traffic=["Vehicle", "Traffic noise, roadway noise", "Car", "Truck", "Motorcycle", "Bus", "Engine", "Car passing by"],
              applause=["Applause", "Clapping", "Cheering", "Crowd"], speech=["Speech", "Conversation", "Narration, monologue"], crying=["Crying, sobbing", "Whimper"],
              impact=["Explosion", "Bang", "Thump, thud", "Slam", "Door"])


def sound(m, cancel=None, progress=None) -> dict | None:
    """Loudness, clipping, noise floor and sound events."""
    if not m.get("has_audio"):
        return None
    d = load(m, "sound")
    if d:
        return d
    import soundfile as sf
    from scipy import signal
    src = MD.conform_audio(m, cancel)
    rms, clip, low, ev = [], [], [], []
    yam = models.installed("audio_events")
    lp = signal.butter(4, 140, fs=48000, output="sos")
    with sf.SoundFile(str(src)) as f:
        n = f.frames
        while True:
            _chk(cancel)
            x = f.read(48000 * 39, dtype="float32", always_2d=True)
            if not len(x):
                break
            y = x.mean(1)
            p = np.pad(y, (0, -len(y) % 4800)).reshape(-1, 4800)
            rms += (10 * np.log10((p ** 2).mean(1) + 1e-10)).round(1).tolist()
            clip += (np.abs(p) > 0.985).mean(1).round(4).tolist()
            lo = signal.sosfilt(lp, y)
            q = np.pad(lo, (0, -len(lo) % 4800)).reshape(-1, 4800)
            low += ((q ** 2).mean(1) / ((p ** 2).mean(1) + 1e-10)).clip(0, 1).round(3).tolist()
            if yam and len(y) >= 48000:
                z = signal.resample_poly(y, 1, 3)
                for w in models.audio_events(z)[:math.ceil(len(z) / 15600)]:
                    ev.append({g: round(max(w.get(c, 0) for c in cs), 2) for g, cs in GROUPS.items() if max(w.get(c, 0) for c in cs) > 0.12})
            if progress:
                progress(f.tell() / max(1, n))
    sp = speech_regions(m) or []
    r = np.array(rms or [-90.0])
    mask = np.zeros(len(r), bool)
    for a, b in sp:
        mask[int(a * 10):int(b * 10) + 1] = True
    noise = float(np.percentile(r[~mask], 40)) if (~mask).sum() > 5 else float(np.percentile(r, 5))
    return save(m, "sound", dict(rms=rms, clip=clip, low=low, events=ev, ev_step=0.975, noise_db=round(noise, 1), speech_db=round(float(np.median(r[mask])), 1) if mask.any() else None))


# ---------------------------------------------------------------- transcription
ZA_PROMPT = "A conversation in South African English. Ja, howzit, lekker, eish, shame, bakkie, braai, robot, township, Joburg, Cape Town, Durban, Soweto."


def speech_chunks(m, reg) -> list:
    """Minutes-long pieces, cut only inside silences."""
    chunks, a = [], reg[0][0]
    for (s0, e0), nx in zip(reg, reg[1:] + [[1e12, 0]]):
        if nx[0] == 1e12 or (nx[0] - a > 150 and nx[0] - e0 > 0.35) or nx[0] - a > 280:
            chunks.append((max(0, a - 0.2), min(m["duration"], e0 + 0.3)))
            a = nx[0]
    return chunks


def speech_audio(m, x, y):
    au = AU.mono(m, 16000, x, y - x)
    return au * min(10, 0.7 / max(np.abs(au).max(), 1e-4))


def transcribe(m, language="auto", cancel=None, progress=None, force=False) -> dict | None:
    """Word-timed transcript, saved every few minutes of audio so long recordings can resume."""
    if not m.get("has_audio"):
        return None
    d = load(m, "transcript")
    if d and not force and not d.get("partial"):
        return d
    name = models.pick_whisper()
    if not name:
        return None
    reg = speech_regions(m) or []
    if not reg:
        return save(m, "transcript", dict(language="", model=name, segments=[]))
    w = models.whisper(name)
    chunks = speech_chunks(m, reg)
    out = d if d and d.get("partial") and not force else dict(language="", model=name, segments=[], partial=True, done=0)
    lang = None if language == "auto" else language
    for i, (x, y) in enumerate(chunks):
        if i < out["done"]:
            continue
        _chk(cancel)
        au = speech_audio(m, x, y)
        prompt = ZA_PROMPT if settings["accent"] == "south_african" and (lang or out["language"] or "en") == "en" and i == 0 and lang == "en" else None
        segs, info = w.transcribe(au, language=lang or out["language"] or None, word_timestamps=True, beam_size=5 if name not in ("tiny",) else 3, vad_filter=True,
                                  vad_parameters=dict(min_silence_duration_ms=400), condition_on_previous_text=False, initial_prompt=prompt)
        for s in segs:
            _chk(cancel)
            ws = [dict(w=q.word.strip(), s=round(q.start + x, 3), e=round(q.end + x, 3), p=round(q.probability, 2)) for q in s.words or [] if q.word.strip()]
            if ws and not (s.no_speech_prob > 0.8 and s.avg_logprob < -1):
                out["segments"].append(dict(s=ws[0]["s"], e=ws[-1]["e"], words=ws))
            if progress:
                progress(min(0.99, (s.end + x) / m["duration"]))
        out["language"] = out["language"] or info.language
        out["done"] = i + 1
        save(m, "transcript", out)
    out.pop("partial", None)
    out.pop("done", None)
    f_of(m, "speakers.json").unlink(missing_ok=True)
    return save(m, "transcript", out)


def set_transcript(m, segments, language="en"):
    """Store an edited or imported transcript."""
    clean = []
    for s in segments:
        ws = [dict(w=str(w["w"]).strip()[:80], s=round(float(w["s"]), 3), e=round(max(float(w["e"]), float(w["s"]) + 0.02), 3), p=float(w.get("p", 1))) for w in s["words"] if str(w["w"]).strip()]
        if ws:
            clean.append(dict(s=ws[0]["s"], e=ws[-1]["e"], words=ws))
    f_of(m, "speakers.json").unlink(missing_ok=True)
    return save(m, "transcript", dict(language=language, model="edited", segments=sorted(clean, key=lambda s: s["s"])))


def translate_en(m, cancel=None, progress=None) -> dict:
    """English translation by the local speech model."""
    name = models.pick_whisper()
    if not name:
        raise models.ModelMissing("Install a speech model first (Settings > AI models).")
    out, w, lang = [], models.whisper(name), ((load(m, "transcript") or {}).get("language") or None)
    reg = speech_regions(m) or []
    for x, y in speech_chunks(m, reg) if reg else []:
        segs, info = w.transcribe(speech_audio(m, x, y), task="translate", language=lang, word_timestamps=True, vad_filter=True, condition_on_previous_text=False)
        lang = lang or info.language
        for s in segs:
            _chk(cancel)
            out.append(dict(s=s.start + x, e=s.end + x, words=[dict(w=q.word.strip(), s=round(q.start + x, 3), e=round(q.end + x, 3), p=round(q.probability, 2)) for q in s.words or []]))
            if progress:
                progress(min(0.99, (s.end + x) / m["duration"]))
    return save(m, "translation", dict(language="en", source=lang or "", segments=out))


ABBR = re.compile(r"^(mr|mrs|ms|dr|st|vs|etc|e\.g|i\.e|prof|no)\.$", re.I)


def sentences(m) -> list[dict]:
    """Whole sentences with timing, pauses, delivery measures and speaker labels."""
    tr = load(m, "transcript")
    if not tr or not tr["segments"]:
        return []
    c = load(m, "sentences")
    key = f_of(m, "transcript.json").stat().st_mtime_ns
    if c and c["key"] == key:
        return c["items"]
    ws = [w for s in tr["segments"] for w in s["words"]]
    out, cur = [], []
    for i, w in enumerate(ws):
        cur.append(w)
        nx = ws[i + 1] if i + 1 < len(ws) else None
        gap = nx["s"] - w["e"] if nx else 9
        stop = w["w"][-1:] in ".?!\u2026" and not ABBR.match(w["w"])
        if nx is None or (stop and gap > -0.05) or gap > 1.4 or (len(cur) > 45 and gap > 0.35) or (len(cur) > 14 and w["w"][-1:] in ",;:" and gap > 0.6):
            out.append(cur)
            cur = []
    items = []
    rms = np.array((sound(m) or {}).get("rms", [-60.0]))
    for i, q in enumerate(out):
        a, b = q[0]["s"], q[-1]["e"]
        r = rms[int(a * 10):int(b * 10) + 1]
        items.append(dict(i=i, s=a, e=b, text=" ".join(w["w"] for w in q), n=len(q), conf=round(float(np.mean([w["p"] for w in q])), 2), before=round(a - (out[i - 1][-1]["e"] if i else 0), 2),
                          after=round((out[i + 1][0]["s"] if i + 1 < len(out) else m["duration"]) - b, 2), ends=q[-1]["w"][-1:] in ".?!\u2026", rate=round(len(q) / max(0.3, b - a), 2),
                          level=round(float(np.median(r)) if len(r) else -60, 1), range=round(float(np.percentile(r, 90) - np.percentile(r, 30)) if len(r) > 3 else 0, 1), speaker=0))
    lab = _speakers(m, items)
    for s, k in zip(items, lab):
        s["speaker"] = int(k)
    save(m, "sentences", dict(key=key, items=items))
    return items


def _speakers(m, items):
    """Speaker grouping from average voice spectrum and pitch. Approximate: works best with clearly different voices."""
    if len(items) < 4:
        return [0] * len(items)
    from scipy import fft
    from scipy.cluster.hierarchy import fcluster, linkage
    mel = _mel()
    X = []
    for s in items:
        y = AU.mono(m, 16000, s["s"], min(8, max(0.4, s["e"] - s["s"])))
        if len(y) < 1024:
            y = np.pad(y, (0, 1024 - len(y)))
        fr = np.lib.stride_tricks.sliding_window_view(y, 512)[::256] * np.hanning(512)
        P = np.abs(np.fft.rfft(fr, axis=1)) ** 2
        e = P.sum(1)
        P = P[e > np.percentile(e, 40)]
        cc = fft.dct(np.log(P @ mel.T + 1e-8), axis=1, norm="ortho")[:, 1:16]
        X.append(np.r_[cc.mean(0) * 0.25, 7 * np.log2(max(60.0, _pitch(y)) / 100)])
    X = np.array(X)
    Z = linkage(X, "ward")
    best, lab = 0.33, np.ones(len(X), int)
    D = np.linalg.norm(X[:, None] - X[None], axis=2)
    for k in range(2, min(5, len(X) // 2 + 1)):
        l = fcluster(Z, k, "maxclust")
        if min(np.bincount(l)[1:]) < 2:
            continue
        sil = []
        for i in range(len(X)):
            same = l == l[i]
            a = D[i][same].sum() / max(1, same.sum() - 1)
            b = min(D[i][l == o].mean() for o in set(l) if o != l[i])
            sil.append((b - a) / max(a, b, 1e-9))
        if np.mean(sil) > best + 0.03:
            best, lab = np.mean(sil), l
    seen: dict = {}
    return [seen.setdefault(x, len(seen)) for x in lab]


@lru_cache(1)
def _mel():
    f = np.linspace(0, 8000, 257)
    hz = 700 * (10 ** (np.linspace(2595 * np.log10(1 + 80 / 700), 2595 * np.log10(1 + 7600 / 700), 28) / 2595) - 1)
    return np.array([np.clip(np.minimum((f - a) / (b - a), (c - f) / (c - b)), 0, None) for a, b, c in zip(hz, hz[1:], hz[2:])])


def _pitch(y):
    best = []
    for i in range(0, len(y) - 1024, 2048):
        q = y[i:i + 1024] - y[i:i + 1024].mean()
        if (q ** 2).mean() < 1e-6:
            continue
        ac = np.fft.irfft(np.abs(np.fft.rfft(q, 4096)) ** 2)[:320]
        k = 40 + int(np.argmax(ac[40:270]))
        if ac[k] > 0.4 * ac[0]:
            best.append(16000 / k)
    return float(np.median(best)) if best else 120.0


# ---------------------------------------------------------------- tracking
def _link(dets, gap):
    """Join per-frame boxes into tracks by overlap. dets: [(t, [box...])]."""
    live, done = [], []
    for t, bs in dets:
        bs = list(bs)
        for tr in sorted(live, key=lambda q: -len(q)):
            if not bs:
                break
            b = max(bs, key=lambda x: models.iou(tr[-1][1:], x))
            near = math.hypot(b[0] + b[2] / 2 - tr[-1][1] - tr[-1][3] / 2, b[1] + b[3] / 2 - tr[-1][2] - tr[-1][4] / 2) < 0.8 * max(b[2], tr[-1][3])
            if tr[-1][0] < t and (models.iou(tr[-1][1:], b) > 0.2 or near):
                tr.append([round(t, 3), *[round(float(v), 4) for v in b[:4]]])
                bs.remove(b)
        live += [[[round(t, 3), *[round(float(v), 4) for v in b[:4]]]] for b in bs]
        done += [q for q in live if t - q[-1][0] > gap]
        live = [q for q in live if t - q[-1][0] <= gap]
    return done + live


def faces(m, cancel=None, progress=None) -> dict:
    """Dense face tracks for privacy blurring and reframing."""
    d = load(m, "faces")
    if d:
        return d
    if m["kind"] == "image":
        b = models.detect_faces(MD.load_image(m["path"], 1080), True, 0.45)
        return save(m, "faces", dict(tracks=[dict(id=i, s=[[0, *q[:4]], [1e6, *q[:4]]]) for i, q in enumerate(b)], step=1))
    r, dets, step, nxt = MD.FrameReader(MD.playable(m), 720, m.get("space", "rec709")), [], 1 / 8, 0.0
    try:
        for i, (t, f) in enumerate(r.times()):
            if t < nxt - 1e-3:
                continue
            _chk(cancel)
            nxt = t + step
            dets.append((t, [b[:4] for b in models.detect_faces(r._convert(f), len(dets) % 2 == 0, 0.45)]))
            if progress and len(dets) % 8 == 0:
                progress(min(0.99, t / max(0.1, m["duration"])))
    finally:
        r.close()
    tr = [q for q in _link(dets, 1.0) if len(q) >= 2]
    return save(m, "faces", dict(tracks=[dict(id=i, s=q) for i, q in enumerate(sorted(tr, key=lambda q: q[0][0]))], step=step, frames=len(dets)))


def plates(m, cancel=None, progress=None) -> dict:
    """Approximate number-plate tracks: vehicles are located first, then plate-shaped regions inside them."""
    d = load(m, "plates")
    if d:
        return d
    cas = [cv2.CascadeClassifier(os.path.join(cv2.data.haarcascades, n)) for n in ("haarcascade_russian_plate_number.xml", "haarcascade_license_plate_rus_16stages.xml")]

    def det(im):
        g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
        H, W = g.shape
        zones = [(x, y, w, h) for n, s, x, y, w, h in (models.detect_objects(im, 0.3) if models.installed("objects") else []) if n in ("car", "truck", "bus", "motorcycle")]
        out = []
        for c in cas:
            for x, y, w, h in c.detectMultiScale(g, 1.08, 4, minSize=(int(W * 0.02), int(H * 0.012))):
                b = (x / W, y / H, w / W, h / H)
                cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
                sure = any(zx <= cx <= zx + zw and zy <= cy <= zy + zh for zx, zy, zw, zh in zones)
                out.append((*b, 1.0 if sure else 0.5))
        return [(*b[:4], b[4] < 1) for b in models.nms(out)]
    if m["kind"] == "image":
        return save(m, "plates", dict(tracks=[dict(id=i, s=[[0, *q], [1e6, *q]]) for i, q in enumerate(q[:4] for q in det(np.ascontiguousarray(MD.load_image(m["path"], 1080)[..., :3])))]))
    r, dets, nxt = MD.FrameReader(m["path"], 1080, m.get("space", "rec709")), [], 0.0
    sure: set = set()
    try:
        for t, f in r.times():
            if t < nxt - 1e-3:
                continue
            _chk(cancel)
            nxt = t + 1 / 6
            ds = det(r._convert(f))
            sure |= {(round(t, 3), round(float(d[0]), 4)) for d in ds if not d[4]}
            dets.append((t, ds))
            if progress:
                progress(min(0.99, t / max(0.1, m["duration"])))
    finally:
        r.close()
    # keep what sits on a vehicle, and anything plate-shaped that persists: a needless blur is better than a readable plate
    keep = [q for q in _link(dets, 1.2) if len(q) >= 4 or len(q) >= 2 and any((x[0], x[1]) in sure for x in q)]
    return save(m, "plates", dict(tracks=[dict(id=i, s=q) for i, q in enumerate(keep)]))


def stabilise(m, a, b, cancel=None, progress=None) -> str:
    """Measure camera motion for [a, b]. Returns the name of the data file used by the Stabilise effect."""
    a, b = max(0, math.floor(a - 1)), min(math.ceil(m["duration"]), math.ceil(b + 1))
    name = f"{m['fp']}/stab_{a}_{b}.npz"
    out = cache("analysis", name)
    if out.exists():
        return name
    r = MD.FrameReader(MD.playable(m), 360, "rec709")
    ts, tot, prev, pos = [], [], None, np.zeros(3)
    try:
        for t, f in r.times(a, b):
            _chk(cancel)
            g = cv2.cvtColor(r._convert(f)[..., :3], cv2.COLOR_RGB2GRAY)
            if prev is not None:
                p0 = cv2.goodFeaturesToTrack(prev, 200, 0.01, 12)
                M = None
                if p0 is not None and len(p0) > 8:
                    p1, ok, _ = cv2.calcOpticalFlowPyrLK(prev, g, p0, None)
                    ok = ok.ravel() == 1
                    if ok.sum() > 8:
                        M, _ = cv2.estimateAffinePartial2D(p0[ok], p1[ok], ransacReprojThreshold=2)
                if M is not None:
                    h, w = g.shape
                    c = M @ [w / 2, h / 2, 1] - [w / 2, h / 2]
                    pos = pos + [c[0] / w, c[1] / h, math.atan2(M[1, 0], M[0, 0])]
            ts.append(t)
            tot.append(pos)
            prev = g
            if progress and len(ts) % 10 == 0:
                progress(min(0.99, (t - a) / max(0.1, b - a)))
    finally:
        r.close()
    if len(ts) < 3:
        raise ValueError("This clip is too short to stabilise.")
    np.savez(out, t=np.array(ts), p=np.array(tot))
    return name


def track_object(m, t0, box, t1, cancel=None, progress=None) -> list:
    """Follow a box (normalised x, y, w, h of the top-left corner and size) forward -> [[t, cx, cy, w, h, ok]]."""
    r = MD.FrameReader(MD.playable(m), 480, m.get("space", "rec709"))
    out, tk = [], None
    try:
        for t, f in r.times(t0, t1):
            if t < t0 - 0.02:
                continue
            _chk(cancel)
            im = cv2.cvtColor(r._convert(f)[..., :3], cv2.COLOR_RGB2BGR)
            H, W = im.shape[:2]
            if tk is None:
                tk = cv2.TrackerCSRT_create()
                tk.init(im, tuple(int(v) for v in (max(0, box[0]) * W, max(0, box[1]) * H, max(8, box[2] * W), max(8, box[3] * H))))
                b, ok = (box[0] * W, box[1] * H, box[2] * W, box[3] * H), True
            else:
                ok, nb = tk.update(im)
                b = nb if ok else b
            out.append([round(t, 4), (b[0] + b[2] / 2) / W, (b[1] + b[3] / 2) / H, b[2] / W, b[3] / H, bool(ok)])
            if progress and len(out) % 10 == 0:
                progress(min(0.99, (t - t0) / max(0.1, t1 - t0)))
    finally:
        r.close()
    if len(out) < 2:
        raise ValueError("Tracking needs at least two frames of video.")
    return out


# ---------------------------------------------------------------- everything
def analyse(m, language="auto", cancel=None, progress=None, stages=("sound", "transcript", "visual")) -> dict:
    """Run the stages that are not cached yet. Returns a summary including anything that had to be skipped."""
    notes, k = [], [s for s in stages if not (s == "visual" and m["kind"] == "audio" or s != "visual" and not m.get("has_audio"))]
    for i, s in enumerate(k):
        pr = lambda f, i=i, s=s: progress and progress((i + f) / len(k), {"sound": "Listening", "transcript": "Transcribing", "visual": "Watching"}[s])
        pr(0)
        if s == "sound":
            sound(m, cancel, pr)
        elif s == "transcript":
            if models.pick_whisper():
                transcribe(m, language, cancel, pr)
                sentences(m)
            elif load(m, "transcript") is None:
                notes.append("No speech model is installed, so spoken words were not transcribed.")
        else:
            visual(m, cancel, pr)
    if not models.installed("face"):
        notes.append("The basic AI models are not installed, so faces and framing were not analysed.")
    return dict(notes=notes)


def status(m) -> dict:
    have = lambda n: f_of(m, n + ".json").exists()
    tr = load(m, "transcript")
    return dict(visual=have("visual"), sound=have("sound"), transcript=bool(tr and not tr.get("partial")), faces=have("faces"), plates=have("plates"),
                language=(tr or {}).get("language", ""))
