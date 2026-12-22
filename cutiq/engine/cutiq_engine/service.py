"""Everything the interface can ask the engine to do. Each public function is one API call taking JSON arguments."""
from __future__ import annotations
import copy, os, threading, time
from pathlib import Path
import cv2, numpy as np
from . import __version__, analyze as AN, assistant, audio as AU, color, compositor as CP, config, director as DI, effects as FX, export as EX, llm, media as MD, model as M, models, musicgen, scoring as SC, store, subtitles as SUB, text as TX, transitions as TR
from .config import settings
from .jobs import Jobs
from .model import end, nid, seq_len, src_span, src_time
from .ops import BLENDS
from .preview import Preview

API: dict = {}


def api(name):
    def d(f):
        API[name] = f
        return f
    return d


class Service:
    def __init__(self, notify):
        self.notify = notify
        self.jobs = Jobs(notify)
        self.session = store.Session()
        self.preview = Preview(self.session)
        self.playhead, self.playing, self.last = 0, False, time.time()
        self._stop = threading.Event()
        threading.Thread(target=self._idle, daemon=True, name="prerender").start()

    # ---------------------------------------------------------------- helpers
    @property
    def p(self):
        return self.session.need()

    def seq(self, sid=None):
        return self.p["sequences"][sid or self.p["active"]]

    def changed(self):
        self.last = time.time()
        self.notify(dict(type="project", project=self.session.p, info=self.session.info()))

    def apply(self, ops, label, source="user", merge=False):
        r = self.session.apply(ops, label, source, merge)
        self.changed()
        return r

    def media(self, mid):
        m = self.p["media"].get(mid)
        if not m:
            raise ValueError("That media item is not in the project.")
        return m

    def close(self):
        self._stop.set()
        for j in self.jobs.jobs.values():
            j["cancel"].set()
        self.session.close()

    def _idle(self):
        """Background rendering: while nothing else happens, pre-render slow parts of the timeline around the playhead."""
        comp = None
        while not self._stop.wait(0.7):
            try:
                p = self.session.p
                if not p or self.playing or self.jobs.busy() or time.time() - self.last < 2.5 or settings["performance"] == "light":
                    continue
                s = self.seq()
                if self.preview.cost * s["fps"] < 0.75 or not seq_len(s):
                    continue
                n = int((seq_len(s) - 1) / s["fps"]) + 1
                done = set(self.preview.cached_seconds(None))
                at = int(self.playhead / s["fps"])
                todo = [i for i in list(range(at, min(n, at + 40))) + list(range(0, min(n, at))) if i not in done]
                if todo:
                    comp = comp or CP.Compositor(p, 0, True)
                    if self.preview.render_segment(None, todo[0], comp):
                        self.notify(dict(type="cached", seconds=self.preview.cached_seconds(None)))
            except Exception:  # a preview cache must never disturb editing
                time.sleep(2)


# ---------------------------------------------------------------- start-up, settings, models
@api("boot")
def boot(S):
    return dict(version=__version__, settings=settings.d, projects=store.listing(), crashed=S.session.crashed, models=models.catalog(), whisper=models.pick_whisper(), dirs={k: str(settings.dir(k)) for k in ("cache_dir", "projects_dir", "export_dir")},
                effects=FX.describe(), transitions=TR.describe(), blends=BLENDS, fonts=TX.fonts(), caption_styles=TX.CAPTION_STYLES, text_style=M.TEXT_STYLE, titles=TX.TITLES, anims=TX.ANIMS, karaoke=TX.KARAOKE,
                looks=color.PRESETS, grade=color.GRADE_DEFAULTS, hues=color.HUES, styles=M.STYLES, feel={k: v[3] for k, v in DI.FEEL.items()}, sizes=DI.SIZES, platforms=DI.PLATFORM, moods={k: v["label"] for k, v in musicgen.MOODS.items()}, style_mood=musicgen.STYLE_MOOD,
                sfx=musicgen.SFX, formats={k: dict(label=v["label"], video=bool(v["v"])) for k, v in EX.FORMATS.items()}, export_presets=EX.PRESETS, eq_presets=AU.EQ_PRESETS, outdoor=AU.OUTDOOR_DIALOGUE, score_cats=SC.CATS,
                weights={k: SC.weights([k]) for k in M.STYLES}, brief=DI.BRIEF, performance=config.PERFORMANCE, project=S.session.p, info=S.session.info(), jobs=S.jobs.list(), help=assistant.HELP)


@api("hardware")
def hardware(S):
    return dict(config.hardware(), free_gb=round(config.disk_free_gb(settings.dir("cache_dir")), 1), llm=llm.status())


@api("settings")
def set_settings(S, patch):
    if S.jobs.busy() and set(patch) & {"cache_dir", "projects_dir"}:
        raise ValueError("Wait until running jobs have finished before moving folders.")
    for k in ("cache_dir", "projects_dir", "export_dir"):
        if patch.get(k):
            d = Path(patch[k])
            if not d.is_absolute():
                raise ValueError("Choose a full folder path.")
            d.mkdir(parents=True, exist_ok=True)
            if not os.access(d, os.W_OK):
                raise ValueError(f"CUTIQ cannot write to {d}.")
    settings.update(patch)
    S.preview.rev = -1
    return settings.d


@api("models")
def list_models(S):
    return dict(models=models.catalog(), whisper=models.pick_whisper(), free_gb=round(config.disk_free_gb(config.models_dir()), 1))


@api("models.download")
def download(S, ids):
    out = []
    for i in ids:
        if i not in models.BY_ID:
            raise ValueError("Unknown model.")
        if not models.installed(i):
            out.append(S.jobs.add("model", f"Downloading {models.BY_ID[i]['label']}", lambda c, pr, i=i: models.download(i, c, lambda f: pr(f)), "download", key="model:" + i))
    return out


@api("models.remove")
def remove_model(S, id):
    if id not in models.BY_ID:
        raise ValueError("Unknown model.")
    models.remove(id)
    models.whisper.cache_clear()
    return models.catalog()


@api("cache")
def cache_info(S, clear=None):
    if clear:
        if S.jobs.busy():
            raise ValueError("Wait until running jobs have finished.")
        MD.clear_cache(clear)
        S.preview.mem.clear()
    return dict(usage=MD.cache_usage(), free_gb=round(config.disk_free_gb(settings.dir("cache_dir")), 1), limit_gb=settings["cache_limit_gb"])


# ---------------------------------------------------------------- projects and editing
@api("project.list")
def p_list(S):
    return store.listing()


@api("project.new")
def p_new(S, name="", width=1920, height=1080, fps=30):
    S.session.new(name, width, height, fps)
    S.changed()
    return S.session.p["id"]


@api("project.open")
def p_open(S, id):
    S.session.open(id)
    S.changed()
    return dict(missing=[m["id"] for m in S.p["media"].values() if not os.path.exists(m["path"])])


@api("project.delete")
def p_delete(S, id):
    if S.session.p and S.session.p["id"] == id:
        raise ValueError("Close this project before deleting it.")
    store.delete(id)
    return store.listing()


@api("project.close")
def p_close(S):
    S.session.save()
    S.session.p = None
    S.session._mark()
    S.notify(dict(type="project", project=None, info=S.session.info()))


@api("project.duplicate")
def p_dup(S, id):
    S.session.save()
    store.duplicate(id)
    return store.listing()


@api("project.save")
def p_save(S):
    S.session.save(True)
    return S.session.info()


@api("project.backups")
def p_backups(S, id):
    return store.backups(id)


@api("project.restore")
def p_restore(S, id, file):
    S.session.restore(id, file)
    S.changed()


@api("op")
def op(S, ops, label="Edit", merge=False):
    r = S.apply(ops, label, "user", merge)
    return dict(results=r, rev=S.session.rev)


@api("undo")
def undo(S):
    l = S.session.undo()
    S.changed()
    return l


@api("redo")
def redo(S):
    l = S.session.redo()
    S.changed()
    return l


# ---------------------------------------------------------------- media
def walk(paths):
    out = []
    for q in paths:
        q = Path(q)
        out += sorted(f for f in q.rglob("*") if f.is_file() and not f.name.startswith(".") and f.suffix.lower() in MD.VIDEO | MD.AUDIO | MD.IMAGE) if q.is_dir() else [q]
    return out


def do_import(S, paths, cancel, pr, **extra):
    files, items, errs, have = walk(paths), [], [], {m["fp"] for m in S.p["media"].values()}
    ids = []
    for i, f in enumerate(files):
        if cancel.is_set():
            break
        pr(i / max(1, len(files)), f.name)
        try:
            m = MD.probe(str(f))
        except (ValueError, OSError) as e:
            errs.append(str(e))
            continue
        if m["fp"] in have:
            ids.append(next((x["id"] for x in [*S.p["media"].values(), *items] if x["fp"] == m["fp"])))
            continue
        have.add(m["fp"])
        items.append(dict(m, id=nid("m"), consent="", private=False, favourite=False, bin="", interviewee="", notes="", role="", **extra))
        ids.append(items[-1]["id"])
        if len(items) >= 25:  # show a large folder as it arrives
            S.apply([dict(op="add_media_item", item=m) for m in items], "Import media", merge=True)
            prepare(S, items)
            items = []
    if items:
        S.apply([dict(op="add_media_item", item=m) for m in items], "Import media", merge=True)
        prepare(S, items)
    if errs and not ids:
        raise ValueError(errs[0] + (f" ({len(errs) - 1} more files could not be read.)" if len(errs) > 1 else ""))
    return dict(ids=ids, errors=errs)


def prepare(S, items):
    """Make sound, waveforms and proxies in the background."""
    for m in items:
        if m["has_audio"]:
            S.jobs.add("prepare", f"Preparing sound: {m['name']}", lambda c, pr, m=m: (MD.conform_audio(m, c, lambda t: pr(t / max(1, m["duration"]))), MD.waveform(m), None)[-1], "misc", key="wave:" + m["fp"])
        if MD.wants_proxy(m):
            S.jobs.add("proxy", f"Preview copy: {m['name']}", lambda c, pr, m=m: str(MD.make_proxy(m, c, pr)), "proxy", key="proxy:" + m["fp"])


@api("import")
def import_(S, paths):
    S.p  # raises when no project is open
    return S.jobs.add("import", "Importing media", lambda c, pr: do_import(S, paths, c, pr))


@api("media.proxy")
def proxies(S, ids):
    ms = [S.media(i) for i in ids if S.media(i)["kind"] == "video"]
    return [S.jobs.add("proxy", f"Preview copy: {m['name']}", lambda c, pr, m=m: str(MD.make_proxy(m, c, pr)), "proxy", key="proxy:" + m["fp"]) for m in ms]


@api("media.status")
def m_status(S):
    return {i: dict(AN.status(m), proxy=MD.has_proxy(m), missing=not os.path.exists(m["path"])) for i, m in S.p["media"].items()}


@api("media.relink")
def relink(S, id=None, path=None, folder=None):
    """Point one item at a new file, or search a folder for everything that is missing."""
    ops, n = [], 0
    if folder:
        miss = {m["fp"]: m for m in S.p["media"].values() if not os.path.exists(m["path"])}
        sizes = {m["size"] for m in miss.values()}
        for f in walk([folder]):
            if f.stat().st_size in sizes:
                m = miss.get(MD.fingerprint(str(f)))
                if m:
                    ops.append(dict(op="update_media", id=m["id"], patch=dict(path=str(f.resolve()))))
                    miss.pop(m["fp"])
        n = len(miss)
    else:
        m, q = S.media(id), MD.probe(path)
        if q["fp"] != m["fp"] and (q["kind"] != m["kind"] or abs(q["duration"] - m["duration"]) > 0.5):
            raise ValueError("That file does not match the original clip.")
        ops.append(dict(op="add_media_item", item=dict(m, **{k: q[k] for k in q if k not in ("name",)})))
    if ops:
        S.apply(ops, "Relink media")
    return dict(found=len(ops), still_missing=n)


@api("media.transcript")
def transcript(S, id):
    m = S.media(id)
    return dict(sentences=AN.sentences(m), transcript=AN.load(m, "transcript"), translation=AN.load(m, "translation"), music=False)


@api("media.edit_sentence")
def edit_sentence(S, id, index, text):
    """Correct a transcript. Timing is kept word for word where the count matches, otherwise spread over the sentence."""
    m = S.media(id)
    s = AN.sentences(m)[index]
    ws, new = [w for q in AN.load(m, "transcript")["segments"] for w in q["words"]], text.split()
    old = [w for w in ws if s["s"] - 1e-3 <= w["s"] and w["e"] <= s["e"] + 1e-3]
    if not new:
        raise ValueError("The sentence cannot be empty.")
    if len(new) == len(old):
        rep = [dict(o, w=n, p=1.0) for o, n in zip(old, new)]
    else:
        k = np.cumsum([0] + [len(w) + 1 for w in new]) / sum(len(w) + 1 for w in new) * (s["e"] - s["s"]) + s["s"]
        rep = [dict(w=w, s=round(k[i], 3), e=round(k[i + 1], 3), p=1.0) for i, w in enumerate(new)]
    i0 = ws.index(old[0])
    ws[i0:i0 + len(old)] = rep
    AN.set_transcript(m, [dict(words=ws[i:i + 40]) for i in range(0, len(ws), 40)], AN.load(m, "transcript")["language"])
    return transcript(S, id)


@api("media.import_transcript")
def import_transcript(S, id, path):
    m = S.media(id)
    subs = SUB.parse(Path(path).read_text("utf-8", "replace"))
    seg = []
    for q in subs:
        ws = q["text"].split()
        d = (q["e"] - q["s"]) / len(ws)
        seg.append(dict(words=[dict(w=w, s=q["s"] + d * i, e=q["s"] + d * (i + 1)) for i, w in enumerate(ws)]))
    AN.set_transcript(m, seg)
    return transcript(S, id)


@api("analyse")
def analyse(S, ids, language=None):
    language = language or settings["language"]
    out = []
    for i in ids:
        m = S.media(i)
        if m.get("role") == "music" or m.get("generated"):
            continue
        out.append(S.jobs.add("analyse", f"Analysing {m['name']}", lambda c, pr, m=m: AN.analyse(m, language, c, pr), "analyse", key="an:" + m["fp"]))
    return out


@api("transcribe")
def transcribe(S, id, language="auto", translate=False):
    m = S.media(id)
    if not models.pick_whisper():
        raise ValueError("No speech model is installed. Open Settings > AI models to download one.")
    fn = (lambda c, pr: bool(AN.translate_en(m, c, pr))) if translate else (lambda c, pr: bool(AN.transcribe(m, language, c, pr, True)))
    return S.jobs.add("analyse", f"{'Translating' if translate else 'Transcribing'} {m['name']}", fn, "analyse", key=f"tr:{m['fp']}:{translate}")


@api("track.faces")
def track_faces(S, ids):
    return [S.jobs.add("faces", f"Tracking faces: {S.media(i)['name']}", lambda c, pr, m=S.media(i): dict(faces=len(AN.faces(m, c, pr)["tracks"])), "analyse", key="faces:" + S.media(i)["fp"]) for i in ids if S.media(i)["kind"] != "audio"]


@api("track.plates")
def track_plates(S, ids):
    return [S.jobs.add("plates", f"Tracking number plates: {S.media(i)['name']}", lambda c, pr, m=S.media(i): dict(plates=len(AN.plates(m, c, pr)["tracks"])), "analyse", key="plates:" + S.media(i)["fp"]) for i in ids if S.media(i)["kind"] != "audio"]


@api("faces")
def faces(S, clip):
    """Face tracks inside a clip, with coverage gaps, for reviewing a blur."""
    s, _, c = M.find(S.p, clip)
    m = M.clip_media(S.p, c)
    d = AN.load(m, "faces")
    if not d:
        return None
    a, b = c["in"], c["in"] + src_span(c, s["fps"])
    tl = lambda t: c["start"] + (t - a) / c["speed"] * s["fps"]
    out = [dict(id=t["id"], a=round(tl(max(a, t["s"][0][0]))), b=round(tl(min(b, t["s"][-1][0]))), at=(q := t["s"][len(t["s"]) // 2]), src=min(max(a, q[0]), b)) for t in d["tracks"] if t["s"][0][0] < b and t["s"][-1][0] > a]
    return dict(tracks=out, gaps=[[round(tl(x)), round(tl(y))] for x, y in EX.blur_coverage(m, c, s["fps"])["gaps"]])


def simplify(ts, vs, tol):
    keep = [0, len(ts) - 1]
    st = [(0, len(ts) - 1)]
    while st:
        a, b = st.pop()
        if b - a < 2:
            continue
        u = (ts[a + 1:b] - ts[a]) / (ts[b] - ts[a])
        d = np.abs(vs[a + 1:b] - (vs[a] + (vs[b] - vs[a]) * u[:, None])).max(1)
        k = int(np.argmax(d))
        if d[k] > tol:
            keep.append(a + 1 + k)
            st += [(a, a + 1 + k), (a + 1 + k, b)]
    return sorted(keep)


@api("track.object")
def track_object(S, clip, box, frame, target="blur", text_clip=None):
    """Follow something in the picture. target: blur, mask, text (move a title with it) or centre (keep it in the middle)."""
    s, _, c = M.find(S.p, clip)
    m, fps = M.clip_media(S.p, c), s["fps"]
    if not m or m["kind"] != "video" or c["reverse"]:
        raise ValueError("Tracking needs a video clip that plays forwards.")
    if target == "text" and not text_clip:
        raise ValueError("Select the title that should follow the object as well.")
    lf = max(0, frame - c["start"])
    t0, t1 = src_time(c, lf, fps), c["in"] + src_span(c, fps)

    def run(cancel, pr):
        r = np.array(AN.track_object(m, t0, box, t1, cancel, pr), float)
        ts, ok = lf / fps + (r[:, 0] - r[0, 0]) / c["speed"], r[:, 5] > 0
        n = int(len(ok) if ok.all() else np.argmin(ok))
        ts, v = ts[:max(2, n)], r[:max(2, n), 1:5]
        if target == "blur":
            v = v * [1, 1, 1.15, 1.15]
            k = simplify(ts, v, 0.004)
            e = dict(id=nid("e"), type="region_blur", enabled=True, params=FX.REGISTRY["region_blur"].clean({}), kf={p: [dict(t=round(float(ts[i]), 4), v=round(float(v[i, j]), 5), ease="linear") for i in k] for j, p in enumerate("xywh")})
            ops = [dict(op="add_effect", ids=[clip], type="region_blur")]
            S.session.apply(ops, "Track and blur")
            q = M.find(S.p, clip)[2]["effects"][-1]
            q["kf"], q["params"] = e["kf"], dict(q["params"], **{p: round(float(v[0, j]), 5) for j, p in enumerate("xywh")})
            S.session.rev += 1
            S.changed()
        elif target == "mask":
            k = simplify(ts, v, 0.004)
            mk = dict(id=nid("k"), type="ellipse", enabled=True, x=float(v[0, 0]), y=float(v[0, 1]), w=float(v[0, 2]) * 1.2, h=float(v[0, 3]) * 1.2, rot=0, feather=0.05, invert=False, opacity=1, kf={p: [dict(t=round(float(ts[i]), 4), v=round(float(v[i, j]), 5), ease="linear") for i in k] for j, p in enumerate("xy")})
            S.apply([dict(op="update", ids=[clip], patch=dict(masks=c["masks"] + [mk]))], "Track mask")
        elif target == "text":
            comp = CP.Compositor(S.p)
            _, _, tc = M.find(S.p, text_clip)
            W, H, pts = s["width"], s["height"], []
            for t, q in zip(ts, v):
                A = comp._matrix(c, t, c["dur"] / fps, m["width"], m["height"], W, H, 0, 1, 0, m)
                x, y = A @ [q[0] * m["width"], (q[1] - q[3] * 0.75) * m["height"], 1]
                pts.append((x / W - 0.5, y / H - 0.5))
            off = (c["start"] - tc["start"]) / fps
            tt, pts = ts + off, np.array(pts)
            w = (tt >= 0) & (tt <= tc["dur"] / fps)
            if w.sum() < 2:
                raise ValueError("The title and the tracked clip do not overlap in time.")
            tt, pts = tt[w], pts[w]
            k = simplify(tt, pts, 0.004)
            S.apply([dict(op="del_kf", id=text_clip, prop=p) for p in "xy"] + [dict(op="set_kf", id=text_clip, prop=p, t=float(tt[i]), v=float(pts[i, j]), ease="linear") for i in k for j, p in enumerate("xy")], "Attach title to object")
        else:
            fit = CP.Compositor._fit(c, m["width"], m["height"], s["width"], s["height"])
            z = max(1.0, c["transform"]["scale"])
            rx, ry = m["width"] * fit / s["width"], m["height"] * fit / s["height"]
            lx, ly = max(0, (rx * z - 1) / 2), max(0, (ry * z - 1) / 2)
            xy = np.stack([np.clip((0.5 - v[:, 0]) * rx * z, -lx, lx), np.clip((0.5 - v[:, 1]) * ry * z, -ly, ly)], 1)
            k = simplify(ts, xy, 0.01)
            S.apply([dict(op="del_kf", id=clip, prop=p) for p in "xy"] + [dict(op="set_kf", id=clip, prop=p, t=float(ts[i]), v=float(xy[i, j]), ease="linear") for i in k for j, p in enumerate("xy")], "Keep object centred")
        return dict(frames=len(ts), lost_at=float(ts[-1]) if n < len(r) else None)
    return S.jobs.add("track", "Tracking object", run, "analyse")


@api("stabilise")
def stabilise(S, clip, strength=0.5):
    s, _, c = M.find(S.p, clip)
    m = M.clip_media(S.p, c)
    if not m or m["kind"] != "video":
        raise ValueError("Only video clips can be stabilised.")

    def run(cancel, pr):
        d = AN.stabilise(m, c["in"], c["in"] + src_span(c, s["fps"]), cancel, pr)
        old = next((e for e in M.find(S.p, clip)[2]["effects"] if e["type"] == "stabilise"), None)
        S.apply([dict(op="update_effect", id=clip, effect=old["id"], params=dict(data=d, strength=strength))] if old else [dict(op="add_effect", ids=[clip], type="stabilise", params=dict(data=d, strength=strength))], "Stabilise")
    return S.jobs.add("stabilise", f"Stabilising {c['name']}", run, "analyse")


# ---------------------------------------------------------------- AI
def _ensure(S, ids, cancel, pr, share=0.7):
    ms = [S.media(i) for i in ids]
    ms = [m for m in ms if DI.usable(m) and m.get("role") != "music"]
    need = [m for m in ms if not (m["kind"] == "audio" or AN.load(m, "visual")) or m["has_audio"] and (not AN.load(m, "sound") or models.pick_whisper() and not AN.status(m)["transcript"])]
    tot = sum(max(1, m["duration"]) for m in need) or 1
    k = 0.0
    for m in need:
        w = max(1, m["duration"]) / tot
        AN.analyse(m, settings["language"], cancel, lambda f, msg="", k=k, w=w, m=m: pr(share * (k + w * f), f"{msg} {m['name']}"))
        k += w
    return share if need else 0.0


def _commit(S, r, label):
    seqs = r["sequences"]
    S.apply([dict(op="add_media_item", item=m) for m in r["media"]] + [dict(op="add_sequence", sequence=s, activate=i == 0) for i, s in enumerate(seqs)], label, "ai")
    return dict(sequences=[dict(id=s["id"], name=s["name"], seconds=seq_len(s) / s["fps"], meta=s["info"].get("meta")) for s in seqs], notes=r["notes"])


@api("brief.parse")
def parse_brief(S, prompt):
    from .brief import parse
    return parse(prompt)


@api("auto.create")
def auto_create(S, brief):
    b = dict(brief)
    ids = b.get("media") or [m["id"] for m in S.p["media"].values() if not m.get("generated")]
    if not ids:
        raise ValueError("Import some footage first.")

    def run(cancel, pr):
        a = _ensure(S, ids, cancel, pr)
        S.session.apply([dict(op="set_project", brief=b)], "Brief")
        r = DI.create(S.p, dict(b, media=ids), cancel, lambda f, m="": pr(a + (1 - a) * f, m))
        return _commit(S, r, "AI Auto Edit")
    return S.jobs.add("auto", "AI Auto Edit", run, "ai", key="auto")


@api("auto.shorts")
def auto_shorts(S, brief, count=5, durations=(30,), aspect="9:16", layout=False):
    ids = brief.get("media") or [m["id"] for m in S.p["media"].values() if not m.get("generated")]
    if not ids:
        raise ValueError("Import some footage first.")

    def run(cancel, pr):
        a = _ensure(S, ids, cancel, pr)
        if layout:
            for i in ids:
                if S.media(i)["kind"] == "video":
                    AN.faces(S.media(i), cancel, lambda f: pr(a, "Finding speakers"))
        r = DI.shorts(S.p, dict(brief, media=ids), int(min(30, max(1, count))), [float(min(600, max(5, d))) for d in durations], cancel, lambda f, m="": pr(a + (1 - a) * f, m), aspect, layout)
        if not r["sequences"]:
            raise ValueError("There was not enough usable footage for a short video.")
        return _commit(S, r, "Content Factory")
    return S.jobs.add("auto", "Content Factory", run, "ai", key="auto")


@api("auto.candidates")
def candidates(S, brief, limit=300):
    b = DI.full_brief(brief)
    ids = b["media"] or list(S.p["media"])
    ms = [S.media(i) for i in ids if S.media(i).get("role") != "music" and not S.media(i).get("generated")]
    return [SC.public(c) for c in SC.candidates(ms, b, S.p["clip_marks"])[:limit]]


@api("auto.regenerate")
def regenerate(S, a, b, seq=None):
    sid = seq or S.p["active"]
    cap = next((t for t in S.seq(sid)["tracks"] if t["role"] == "captions" and t["clips"]), None)

    def run(cancel, pr):
        g = DI.regenerate(S.p, sid, int(a), int(b), cancel)
        ops = [dict(op="splice", seq=sid, a=g["a"], b=g["b"], clips=g["clips"], length=g["len"])]
        if cap:
            from .ops import apply
            q, _ = apply(S.p, ops)
            ops.append(dict(op="set_captions", seq=sid, clips=DI.caption_clips(q, q["sequences"][sid], cap["clips"][0]["text"]["style"], cap["clips"][0]["transform"]["y"])))
        S.apply(ops, "Regenerate section", "ai")
    return S.jobs.add("auto", "Finding a better section", run, "ai", key="auto")


@api("themes")
def themes(S, ids=None):
    return DI.themes(S.p, ids)


@api("chat.plan")
def chat_plan(S, text, selection=(), playhead=0, brief=None):
    return assistant.plan(S.p, text, selection, playhead, brief or S.p.get("brief"))


@api("chat.apply")
def chat_apply(S, plan):
    """Apply a plan that the user has seen. Operations are validated again."""
    out, act = {}, plan.get("action")
    if plan.get("ops"):
        S.apply(plan["ops"], "Assistant: " + str(plan.get("title", "edit"))[:60], "ai")
    for j in plan.get("jobs") or []:
        if j.get("type") == "faces":
            out["jobs"] = track_faces(S, j["media"])
    if act:
        if act["type"] == "create":
            out["job"] = auto_create(S, act["brief"])
        elif act["type"] == "shorts":
            out["job"] = auto_shorts(S, act["brief"], act["count"], act["durations"])
        elif act["type"] == "undo_ai":
            l = S.session.undo_ai()
            S.changed()
            out["message"] = f"Undid: {l}" if l else "There is no AI edit to undo."
    return out


# ---------------------------------------------------------------- words, captions
@api("words")
def words(S, seq=None):
    s = S.seq(seq)
    f, who = s["fps"], {}

    def speaker(w):  # 1, 2, ... when a recording has more than one voice, otherwise 0
        l = who.get(w["media"])
        if l is None:
            l = AN.sentences(S.p["media"][w["media"]])
            l = who[w["media"]] = l if len({x["speaker"] for x in l}) > 1 else []
        return next((x["speaker"] + 1 for x in l if x["s"] - 0.01 <= w["src"] <= x["e"]), 0)
    return [dict(w, a=round(w["s"] * f), b=round(w["e"] * f), speaker=speaker(w)) for w in DI.timeline_words(S.p, s)]


@api("captions.generate")
def gen_captions(S, style="Clean", y=None):
    cs = DI.caption_clips(S.p, S.seq(), style, y)
    if not cs:
        raise ValueError("There is no transcript for the clips on this timeline. Analyse them first.")
    S.apply([dict(op="set_captions", clips=cs)], "Generate captions")
    return len(cs)


@api("captions.import")
def import_captions(S, path=None, text=None, style="Clean"):
    s = S.seq()
    subs = SUB.parse(text or Path(path).read_text("utf-8", "replace"))
    S.apply([dict(op="set_captions", clips=SUB.to_clips(subs, s["fps"], TX.CAPTION_STYLES.get(style, {}), 0.2 if s["height"] > s["width"] else 0.36))], "Import subtitles")
    return len(subs)


@api("translate_captions")
def translate_captions(S):
    """Replace the captions with the local English translation where one exists."""
    s, subs = S.seq(), []
    for t in s["tracks"]:
        for c in t["clips"] if t["kind"] == "audio" and t["role"] not in ("music", "sfx") else []:
            m = M.clip_media(S.p, c)
            for q in (AN.load(m, "translation") or {}).get("segments", []):
                a, b = max(q["s"], c["in"]), min(q["e"], c["in"] + src_span(c, s["fps"]))
                if b - a > 0.3:
                    o = c["start"] / s["fps"] - c["in"] / c["speed"]
                    subs.append(dict(s=a / c["speed"] + o, e=b / c["speed"] + o, text=" ".join(w["w"] for w in q["words"])))
    if not subs:
        raise ValueError("Translate the clips first (Media > Translate to English).")
    S.apply([dict(op="set_captions", clips=SUB.to_clips(subs, s["fps"], TX.CAPTION_STYLES["Clean"], 0.36))], "Translated captions")
    return len(subs)


# ---------------------------------------------------------------- colour and sound tools
def _sources(S, ids):
    for i in ids:
        s, t, c = M.find(S.p, i)
        m = M.clip_media(S.p, c)
        if m and m["kind"] != "audio" and c["kind"] != "audio":
            yield s, c, m


def _look_frames(s, c, m):
    if m["kind"] == "image":
        return [MD.load_image(m["path"], 270)]
    r = MD.FrameReader(MD.playable(m), 270, m.get("space", "rec709"))
    try:
        a, d = c["in"], src_span(c, s["fps"])
        return [r.get(a + d * u) for u in (0.2, 0.5, 0.8)]
    finally:
        r.close()


@api("colour.auto")
def colour_auto(S, ids, only=None):
    """Measured correction. only='wb' restricts it to white balance."""
    ops = []
    for s, c, m in _sources(S, ids):
        g = color.auto_grade(_look_frames(s, c, m), full_wb=only == "wb")
        keys = ("temperature", "tint") if only == "wb" else ("exposure", "contrast", "blacks", "temperature", "tint", "vibrance")
        ops.append(dict(op="update", ids=[c["id"]], patch=dict(color={k: g.get(k) for k in keys})))
    if ops:
        S.apply(ops, "Auto white balance" if only == "wb" else "Auto colour")
    return len(ops)


@api("colour.match")
def colour_match(S, reference, ids, strength=0.8):
    (rs, rc, rm), = _sources(S, [reference])
    grade = {k: v for k, v in rc["color"].items()}
    dst = color.lab_stats(np.concatenate([color.apply_grade(np.ascontiguousarray(f[..., :3]), grade) for f in _look_frames(rs, rc, rm)]))
    ops = [dict(op="update", ids=[c["id"]], patch=dict(color=dict({k: None for k in c["color"]}, match=dict(src=color.lab_stats(np.concatenate([f[..., :3] for f in _look_frames(s, c, m)])), dst=dst, strength=strength)))) for s, c, m in _sources(S, ids) if c["id"] != reference]
    if not ops:
        raise ValueError("Select the clips to change and choose a different reference clip.")
    S.apply(ops, "Match colour")
    return len(ops)


@api("scopes")
def scopes(S, frame, seq=None):
    return S.preview.scopes(seq, frame)


@api("geometry")
def geometry(S, clip, frame):
    """Where a clip's picture sits on the canvas: normalised positions of its top-left, top-right, bottom-right and bottom-left corners."""
    s, _, c = M.find(S.p, clip)
    if c["kind"] in ("audio", "adjustment") or not c["start"] <= frame < end(c):
        return None
    W, H, fps = s["width"], s["height"], s["fps"]
    t, dur, extra, m = (frame - c["start"]) / fps, c["dur"] / fps, None, M.clip_media(S.p, c)
    if c["kind"] == "text":
        r = TX.render(c, max(t, min(dur / 2, 1)), dur, W, H)
        if r is None:
            return None
        h, w = r[0].shape[:2]
    else:
        w, h = (m["width"], m["height"]) if m else (W, H)
        if c["kind"] == "sequence":
            w, h = (S.p["sequences"][c["seq"]][k] for k in ("width", "height"))
    A = CP.Compositor._matrix(CP.Compositor(S.p), c, t, dur, w, h, W, H, 0, min(W, H) / 1080, frame, m, extra)
    return [[float(v[0] / W), float(v[1] / H)] for v in (A @ [x * w, y * h, 1] for x, y in ((0, 0), (1, 0), (1, 1), (0, 1)))]


@api("media.search")
def search(S, query, limit=80):
    """Find words in every transcript."""
    q = [w for w in query.lower().split() if w]
    out = []
    for m in S.p["media"].values():
        for s in AN.sentences(m) if q and m["has_audio"] else []:
            if all(w in s["text"].lower() for w in q):
                out.append(dict(media=m["id"], name=m["name"], s=s["s"], e=s["e"], text=s["text"]))
    return out[:limit]


@api("cached")
def cached(S):
    return S.preview.cached_seconds(None)


@api("lut.check")
def lut_check(S, path):
    color.load_cube(path, os.path.getmtime(path))
    return dict(path=path, name=Path(path).stem)


@api("audio.loudness")
def loudness(S, normalise=None):
    s = S.seq()
    l = AU.sequence_loudness(S.p, dict(s, master=0.0) if normalise is not None else s)
    if normalise is not None and l["lufs"] > -60:
        S.apply([dict(op="update_sequence", patch=dict(master=float(np.clip(normalise - l["lufs"], -20, 20))))], "Normalise loudness")
        l = AU.sequence_loudness(S.p, S.seq())
    return l


@api("audio.levels")
def levels(S, t, seq=None):
    """Peak and RMS per track in a 100 ms window, for the mixer meters."""
    st: dict = {}
    m = AU.Mixer(S.p)
    x = m.render(S.seq(seq), max(0, t), 0.1, stems=st)
    q = lambda a: [round(float(v), 1) for v in (20 * np.log10(np.abs(a).max(0) + 1e-5))]
    return dict(master=q(x), tracks={k: q(v) for k, v in st.items()})


@api("audio.silences")
def silences(S, clip, threshold=-34, min_len=0.6):
    s, _, c = M.find(S.p, clip)
    return [[a, b] for a, b in AU.silences(M.clip_media(S.p, c), threshold, min_len) if b > c["in"] and a < c["in"] + src_span(c, s["fps"])]


@api("audio.sync")
def sync_audio(S, clip, media, replace=True):
    """Line up a separately recorded microphone with a video clip and use it instead of the camera sound."""
    s, _, c = M.find(S.p, clip)
    vm, am = M.clip_media(S.p, c), S.media(media)
    if not vm or not vm["has_audio"] or not am["has_audio"]:
        raise ValueError("Both recordings need sound so they can be lined up.")

    def run(cancel, pr):
        pr(0.1, "Comparing recordings")
        off, conf = AU.sync_offset(vm, am)
        if conf < 0.12:
            raise ValueError("These recordings do not seem to contain the same sound, so they were not synchronised.")
        a0, d, fps = c["in"] + off, src_span(c, s["fps"]), s["fps"]
        lead = max(0.0, -a0)
        n = int((min(d - lead, am["duration"] - max(0, a0))) * fps)
        if n < 2:
            raise ValueError("The two recordings do not overlap in this clip.")
        ops = [dict(op="update", ids=[x["id"]], patch=dict(audio=dict(mute=True))) for t in s["tracks"] for x in t["clips"] if replace and x["link"] and x["link"] == c["link"] and x["kind"] == "audio"]
        q = M.new_clip("audio", c["start"] + int(lead * fps), n, media=am["id"], in_=max(0.0, a0), name=am["name"])
        tr = next((t for t in s["tracks"] if t["kind"] == "audio" and t["role"] not in ("music", "dialogue") and not t["locked"] and not any(x["start"] < end(q) and end(x) > q["start"] for x in t["clips"])), None)
        ops.append(dict(op="add_clip", clip=q, **({"track": tr["id"]} if tr else {})))
        S.apply(ops, "Synchronise audio")
        return dict(offset=off, confidence=conf)
    return S.jobs.add("sync", "Synchronising audio", run)


@api("multicam")
def multicam(S, ids):
    ms = [S.media(i) for i in ids]
    if len(ms) < 2 or any(not m["has_audio"] for m in ms):
        raise ValueError("Choose at least two recordings that all have sound.")

    def run(cancel, pr):
        lag = [0.0]
        for i, m in enumerate(ms[1:], 1):
            pr(i / len(ms), f"Synchronising {m['name']}")
            l, conf = AU.sync_offset(ms[0], m)
            if conf < 0.12:
                raise ValueError(f"{m['name']} does not share sound with {ms[0]['name']}, so it could not be synchronised.")
            lag.append(l)
        t0 = max(0.0, -min(lag))
        best = max(range(len(ms)), key=lambda i: ((AN.load(ms[i], "sound") or {}).get("speech_db") or -99) - ((AN.load(ms[i], "sound") or {}).get("noise_db") or 0) + (5 if ms[i]["kind"] == "audio" else 0))
        s = S.seq()
        r = S.apply([dict(op="add_sequence", name="Multicam", width=s["width"], height=s["height"], fps=s["fps"]), dict(op="create_multicam", angles=[dict(media=m["id"], offset=t0 + l) for m, l in zip(ms, lag)], audio_angle=best)], "Create multicam")
        return dict(clip=r[1], offsets=lag)
    return S.jobs.add("sync", "Creating multicam", run)


@api("music.compose")
def compose(S, mood="ambient", seconds=None, seed=None, add=True):
    s = S.seq()
    T = float(seconds or max(15, seq_len(s) / s["fps"]))

    def run(cancel, pr):
        pr(0.2, "Composing")
        m = dict(MD.probe(musicgen.compose(mood, T, seed or int(time.time()) % 9999)), id=nid("m"), generated=True, role="music", name=f"{musicgen.MOODS[mood]['label']} (CUTIQ original)")
        ops = [dict(op="add_media_item", item=m)]
        if add and seq_len(s):
            q = copy.deepcopy(S.seq())
            DI.lay_music(S.p, q, m, -14.0)
            ops.append(dict(op="replace_sequence", seq=q["id"], sequence=q))
        S.apply(ops, "Add music")
        return m["id"]
    return S.jobs.add("music", "Composing music", run)


@api("sfx.add")
def sfx(S, name, frame):
    m = dict(MD.probe(musicgen.effect(name)), id=nid("m"), generated=True, role="sfx", name=musicgen.SFX[name])
    old = next((x for x in S.p["media"].values() if x["fp"] == m["fp"]), None)
    m = old or m
    c = M.new_clip("audio", int(frame), max(1, int(m["duration"] * S.seq()["fps"])), media=m["id"], name=m["name"])
    tr = next((t["id"] for t in S.seq()["tracks"] if t["role"] == "sfx"), None)
    S.apply(([] if old else [dict(op="add_media_item", item=m)]) + [dict(op="add_clip", clip=c, **({"track": tr} if tr else {}))], "Add sound effect")


@api("beats")
def beats(S, id):
    return AU.beats(S.media(id))


@api("beat_markers")
def beat_markers(S, clip, every=1):
    s, _, c = M.find(S.p, clip)
    b = AU.beats(M.clip_media(S.p, c))["beats"][::max(1, int(every))]
    ops = [dict(op="add_marker", f=c["start"] + round((x - c["in"]) / c["speed"] * s["fps"]), name="Beat", color="#ff9f43") for x in b if c["in"] <= x < c["in"] + src_span(c, s["fps"])]
    if not ops:
        raise ValueError("No steady beat was found.")
    S.apply(ops, "Beat markers")
    return len(ops)


@api("reframe")
def reframe(S, ids):
    ops = []
    for i in ids:
        s, t, c = M.find(S.p, i)
        if c["kind"] in ("video", "image", "multicam"):
            q = copy.deepcopy(c)
            DI.reframe(S.p, s, q)
            ops += [dict(op="update", ids=[i], patch=dict(transform=dict(fit="cover", x=q["transform"]["x"], y=q["transform"]["y"])))] + [dict(op="del_kf", id=i, prop=k) for k in "xy"] + [dict(op="set_kf", id=i, prop=k, t=v["t"], v=v["v"], ease=v["ease"]) for k in "xy" for v in q["kf"].get(k, [])]
    if ops:
        S.apply(ops, "Follow subject")


@api("speaker_layout")
def speaker_layout(S, clip):
    s, t, c = M.find(S.p, clip)
    m = M.clip_media(S.p, c)

    def run(cancel, pr):
        AN.faces(m, cancel, pr)
        q = copy.deepcopy(c)
        n = DI.speaker_layout(S.p, s, q)
        if not n:
            raise ValueError("I need a vertical timeline and two people sitting apart in the same shot.")
        S.apply([dict(op="update", ids=[clip], patch=dict(transform=q["transform"])), dict(op="del_kf", id=clip, prop="x"), dict(op="add_clip", clip=n)], "Stacked speakers")
    return S.jobs.add("faces", "Building speaker layout", run, "analyse")


LAYOUTS = {"side by side": [(-0.25, 0, 0.5, 1), (0.25, 0, 0.5, 1)], "stacked": [(0, -0.25, 1, 0.5), (0, 0.25, 1, 0.5)], "picture in picture": [(0, 0, 1, 1), (0.33, 0.33, 0.28, 0.28)],
           "grid of four": [(-0.25, -0.25, 0.5, 0.5), (0.25, -0.25, 0.5, 0.5), (-0.25, 0.25, 0.5, 0.5), (0.25, 0.25, 0.5, 0.5)]}


@api("layout")
def layout(S, ids, kind):
    """Split screen and picture-in-picture for clips stacked at the same time."""
    cells = LAYOUTS.get(kind)
    cs = [M.find(S.p, i) for i in ids]
    cs = [(s, t, c) for s, t, c in cs if c["kind"] in ("video", "image", "multicam", "sequence", "solid")]
    if not cells or len(cs) < 2:
        raise ValueError("Select two or more overlapping clips on different video tracks.")
    cs.sort(key=lambda q: q[0]["tracks"].index(q[1]))
    ops = []
    for (s, t, c), (x, y, w, h) in zip(cs, cells):
        m = M.clip_media(S.p, c)
        ar = (m["width"] / m["height"] if m and m["height"] else s["width"] / s["height"]) / (w * s["width"] / (h * s["height"]))
        cx, cy = (max(0, (1 - 1 / ar) / 2), 0) if ar > 1 else (0, max(0, (1 - ar) / 2))
        W, H = (m["width"], m["height"]) if m and m["height"] else (s["width"], s["height"])
        vw, vh = W * (1 - 2 * cx), H * (1 - 2 * cy)
        sc = (w * s["width"] / vw) / min(s["width"] / vw, s["height"] / vh)
        ops.append(dict(op="update", ids=[c["id"]], patch=dict(transform=dict(fit="contain", x=x, y=y, scale=sc, crop=[cx, cy, cx, cy]))))
    S.apply(ops, "Layout: " + kind)


# ---------------------------------------------------------------- output
@api("export.estimate")
def estimate(S, seq=None, options=None):
    s = S.seq(seq)
    return dict(EX.estimate(s, options or {}), review=EX.review(S.p, s))


@api("export.start")
def export(S, items, acknowledged=False):
    """items: [{seq, options}]. Footage without consent needs an explicit acknowledgement."""
    p = copy.deepcopy(S.p)
    for it in items:
        EX.clean(it.get("options") or {}, p["sequences"][it["seq"]])
        w = [r for r in EX.review(p, p["sequences"][it["seq"]]) if r["level"] == "warn"]
        if w and not acknowledged:
            raise ValueError("Please review the warnings before exporting: " + w[0]["text"])
    return [S.jobs.add("export", f"Exporting {it.get('options', {}).get('name') or p['sequences'][it['seq']]['name']}", lambda c, pr, it=it: EX.export(p, it["seq"], it.get("options") or {}, c, pr), "export") for it in items]


@api("export.interchange")
def interchange(S, kind, seq=None):
    s = S.seq(seq)
    f = {"edl": (SUB.edl, "edl"), "xml": (SUB.fcpxml7, "xml"), "srt": (lambda p, s: SUB.dump(s), "srt"), "vtt": (lambda p, s: SUB.dump(s, "vtt"), "vtt")}
    if kind not in f:
        raise ValueError("Unknown format.")
    if kind in ("srt", "vtt") and not any(t["role"] == "captions" and t["clips"] for t in s["tracks"]):
        raise ValueError("There are no captions to export.")
    d, base, i = settings.dir("export_dir"), EX.safe_name(s["name"]), 1
    while (out := d / f"{base}{'' if i == 1 else f' ({i})'}.{f[kind][1]}").exists():
        i += 1
    out.write_text(f[kind][0](S.p, s), "utf-8")
    return str(out)


@api("thumbs.suggest")
def thumb_suggest(S, seq=None, count=6):
    """Sharp, well-exposed frames with a visible face, spread over the video."""
    s = S.seq(seq)
    L = seq_len(s)
    if not L:
        raise ValueError("The timeline is empty.")
    q = copy.deepcopy(s)
    for t in q["tracks"]:
        t["hidden"] = t["hidden"] or t["kind"] == "text"
    cp, out = CP.Compositor(S.p, 360, True), []
    has = {k: models.installed(k) for k in ("face", "landmarks", "objects", "image_embed")}
    try:
        for f in np.unique(np.linspace(L * 0.02, L * 0.96, min(36, L)).astype(int)):
            r, _, _ = AN._measure(cp.frame(q, int(f)), None, 0, has, True)
            v = dict(zip(AN.COLS, r))
            out.append((min(1, v["sharp"] / 8) * 30 + (30 if v["faces"] else 0) + min(20, v["fh"] * 60) + v["smile"] * 15 + v["colour"] * 40 - abs(v["luma"] - 0.45) * 60, int(f)))
    finally:
        cp.close()
    pick: list = []
    for sc, f in sorted(out, reverse=True):
        if all(abs(f - o) > L / (count * 2.5) for o in pick):
            pick.append(f)
        if len(pick) == count:
            break
    return pick


@api("thumbs.save")
def thumb_save(S, frame, text="", style=None, y=0.25, seq=None, preview=False):
    """Write a thumbnail picture, or with preview=True return a small one to look at."""
    s = copy.deepcopy(S.seq(seq))
    for t in s["tracks"]:
        t["hidden"] = t["hidden"] or t["kind"] == "text"
    if text.strip():
        c = M.new_clip("text", 0, seq_len(s) + 1, text=dict(content=text[:200], words=[], style={**M.TEXT_STYLE, **dict(font="Anton-400", size=170, outline=8, uppercase=True, max_width=0.9), **(style or {})}))
        c["text"]["style"]["anim"] = "none"
        c["transform"]["y"] = float(y)
        s["tracks"].append(M.new_track("text", "x", clips=[c]))
    cp = CP.Compositor(S.p, 480) if preview else CP.Compositor(S.p)
    try:
        im = cp.frame(s, int(frame))
    finally:
        cp.close()
    if preview:
        import base64
        return "data:image/jpeg;base64," + base64.b64encode(cv2.imencode(".jpg", cv2.cvtColor(im, cv2.COLOR_RGB2BGR))[1]).decode()
    d, base, i = settings.dir("export_dir"), EX.safe_name(s["name"] + " thumbnail"), 1
    while (out := d / f"{base} {i}.jpg").exists():
        i += 1
    out.write_bytes(cv2.imencode(".jpg", cv2.cvtColor(im, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 94])[1].tobytes())
    return str(out)


@api("jobs.cancel")
def cancel(S, id):
    S.jobs.cancel(id)


@api("llm")
def llm_status(S):
    return llm.status()
