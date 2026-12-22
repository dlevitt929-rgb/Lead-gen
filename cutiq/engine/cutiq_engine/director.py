"""The storytelling engine: chooses, orders and assembles clips into ordinary, fully editable timelines."""
from __future__ import annotations
import copy, math, re
import numpy as np
from . import analyze as AN, audio as AU, color, media as MD, model as M, musicgen, scoring as SC
from .config import Cancelled
from .model import end, new_clip, new_sequence, nid, seq_len
from .text import CAPTION_STYLES

SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350), "21:9": (2560, 1080)}
PLATFORM = dict(youtube=("16:9", -14), tiktok=("9:16", -14), reels=("9:16", -14), shorts=("9:16", -14), film=("21:9", -23), web=("16:9", -16), square=("1:1", -14))
BRIEF = dict(prompt="", topic="", duration=60.0, styles=["documentary"], platform="youtube", aspect="16:9", fps=30, music="auto", music_media=None, music_level=-16.0,
             captions=True, caption_style="", clean_audio=True, colour=True, broll=True, transitions=True, order="story", media=[], variants=1, shorts=0, documentary=False,
             weights={}, min_score=34)
# share of the edit carried by speech, montage clip length (s), B-roll coverage, colour look, transition set
FEEL = {
    "cinematic": (0.55, 4.2, 0.45, "Teal & orange", ["dissolve", "fade_black"]), "documentary": (0.9, 4.5, 0.3, "Documentary natural", ["dissolve"]), "emotional": (0.85, 4.5, 0.3, "Warm film", ["dissolve"]),
    "travel": (0.15, 2.8, 0.5, "Vivid", ["dissolve", "seamless"]), "tiktok": (0.7, 1.8, 0.3, "Vivid", ["zoom"]), "reels": (0.65, 1.9, 0.35, "Vivid", ["seamless"]), "shorts": (0.7, 1.9, 0.3, "Vivid", ["zoom"]),
    "youtube": (0.8, 3.0, 0.3, "Natural", ["dissolve"]), "podcast": (1.0, 4.0, 0.08, "Natural", []), "street_interview": (0.95, 3.0, 0.15, "Natural", ["swipe"]), "fitness": (0.15, 1.4, 0.5, "Cool drama", ["whip", "flash"]),
    "nightlife": (0.1, 1.2, 0.5, "Night neon", ["flash", "glitch"]), "luxury": (0.3, 3.8, 0.5, "Warm film", ["dissolve"]), "funny": (0.8, 2.0, 0.1, "Natural", ["whip"]), "educational": (0.95, 3.5, 0.3, "Natural", ["dissolve"]),
    "business": (0.7, 2.8, 0.45, "Bright & airy", ["push"]), "high_energy": (0.2, 1.1, 0.5, "Cool drama", ["whip", "zoom", "flash"]), "minimalist": (0.6, 4.0, 0.2, "Natural", []),
}
VARIANTS = [("Best overall edit", {}, {}), ("Most engaging edit", dict(hook=3.2, humour=1.6, reaction=1.6, delivery=1.6, action=1.2), dict(pace=0.75)),
            ("Most cinematic edit", dict(sharpness=2.2, exposure=2.2, stability=2.2, framing=2.2), dict(pace=1.2, look="Teal & orange", broll=1.5))]
CALM = {"documentary", "emotional", "cinematic", "luxury", "minimalist", "podcast"}


def full_brief(b: dict) -> dict:
    o = dict(BRIEF, **{k: v for k, v in b.items() if k in BRIEF and v is not None})
    o["styles"] = [s for s in o["styles"] if s in M.STYLES] or ["documentary"]
    o["duration"] = float(min(7200, max(3, o["duration"])))
    if o["aspect"] not in SIZES and not re.fullmatch(r"\d{2,4}x\d{2,4}", o["aspect"]):
        o["aspect"] = "16:9"
    if o["documentary"] and "documentary" not in o["styles"]:
        o["styles"] = ["documentary"] + o["styles"]
    o["documentary"] = "documentary" in o["styles"]
    return o


def size_of(aspect):
    return SIZES.get(aspect) or tuple(int(v) // 2 * 2 for v in aspect.split("x"))


def feel(b):
    f = [FEEL[s] for s in b["styles"]]
    return dict(talk=float(np.mean([x[0] for x in f])), pace=float(np.mean([x[1] for x in f])), broll=float(np.mean([x[2] for x in f])), look=f[0][3], trans=[t for x in f for t in x[4]])


def usable(m) -> bool:
    """Private or refused footage never enters an automatic edit."""
    return not m.get("private") and m.get("consent") != "denied" and not m.get("generated")


# ---------------------------------------------------------------- choosing
def pick_hook(pool, T, avoid=()):
    best, item = 0, None
    for c in sorted(pool, key=lambda c: -(c["scores"]["hook"] + c["scores"]["meaning"] * 0.4 + c["rank"] * 0.3))[:14]:
        S = AN.sentences(c["_m"])
        ss = [S[i] for i in c["sents"]]
        for i in range(len(ss)):
            for n in (1, 2):
                g = ss[i:i + n]
                d = g[-1]["e"] - g[0]["s"]
                if len(g) < n or not 1.4 <= d <= max(5, min(11, T * 0.22)):
                    continue
                nx = S[g[-1]["i"] + 1] if g[-1]["i"] + 1 < len(S) else None
                q = SC.text_scores(g, nx, c["_m"])
                if q["complete"] < 60:
                    continue
                v = q["hook"] + 0.35 * q["meaning"] + 0.15 * c["rank"] + 0.2 * c["scores"].get("relevance", 0) + (8 if c.get("mark") in ("lock", "priority") else 0)
                if v > best:
                    a, b = SC._bounds(g, c["_m"])
                    if g[0]["text"] in avoid:
                        continue
                    best, item = v, dict(c, start=a, end=b, sents=[s["i"] for s in g], text=" ".join(s["text"] for s in g), parent=c["key"], reason=f"Opening hook: strongest complete line ({round(q['hook'])}/100). " + c["reason"])
    return item


def context(c) -> tuple[int, bool]:
    """How many neighbouring sentences of the same train of thought a statement leaves out, and whether that parts a question from its answer."""
    if not c.get("sents"):
        return 0, False
    S, a, z = AN.sentences(c["_m"]), c["sents"][0], c["sents"][-1]
    before = a > 0 and S[a]["s"] - S[a - 1]["e"] < 1.2
    after = z + 1 < len(S) and S[z + 1]["s"] - S[z]["e"] < 1.2
    asks = lambda i: S[i]["text"].rstrip().endswith("?")
    return before + after, (before and asks(a - 1)) or (after and asks(z))


def choose_dialogue(D, T, b, avoid=()):
    pool = [c for c in D if not c.get("dup_of") and c.get("mark") != "reject" and (c["score"] >= b["min_score"] or c.get("mark")) and c["key"] not in avoid]
    top = sorted((c["score"] for c in pool), reverse=True)[:3]
    pool = [c for c in pool if c.get("mark") or c["score"] >= 0.74 * np.mean(top)]  # a shorter edit beats padding it with weak material
    if b.get("topic"):
        rel = [c for c in pool if c["scores"].get("relevance", 0) >= 40 or c.get("mark")]
        if sum(c["end"] - c["start"] for c in rel) >= T * 0.6:
            pool = rel
    pool = [c for c in pool if c.get("mark") or not context(c)[1]] or pool  # an answer needs its question, and the other way round
    if not pool:
        return []
    hook = (pick_hook(pool, T, b.get("_hooks", ())) or pick_hook(pool, T)) if T >= 12 else None
    left = T - (hook["end"] - hook["start"] if hook else 0)
    rest = [c for c in pool if not hook or c["key"] != hook["parent"]] or []
    themes: dict = {}
    for c in rest:
        for t in c["topics"]:
            themes[t] = themes.get(t, 0) + c["score"]
    chosen, cur, count = [], 0.0, {}
    while rest and cur < left * 0.96:
        def val(c):
            d = c["end"] - c["start"]
            v = c["rank"] + 6 * max((themes[t] / max(themes.values()) for t in c["topics"]), default=0) - 34 * max([SC.similar(c, o) for o in chosen + ([hook] if hook else [])], default=0)
            v -= 4 * count.get(c["media"], 0) if len({x["media"] for x in rest}) > 1 else 0  # let several people contribute
            over = cur + d - left
            return v - (1000 if over > max(2.0, 0.06 * T) and c.get("mark") != "lock" else max(0, over) * 3)
        c = max(rest, key=val)
        if val(c) < -400:
            break
        rest.remove(c)
        chosen.append(c)
        cur += c["end"] - c["start"]
        count[c["media"]] = count.get(c["media"], 0) + 1
    return order_story(hook, chosen, b)


def order_story(hook, items, b):
    """Setup, rising interest, peak, ending. Statements from one recording always keep their original order."""
    out = [dict(hook, section="hook")] if hook else []
    if not items:
        return out
    if b["order"] == "chronological" or len(items) < 3:
        seq = sorted(items, key=lambda c: (c["media"], c["start"]))
        secs = ["intro"] + ["story"] * (len(seq) - 2) + ["ending"] if len(seq) > 1 else ["story"]
        return out + [dict(c, section=s) for c, s in zip(seq, secs)]
    last = {m: max((c for c in items if c["media"] == m), key=lambda c: c["start"]) for m in {c["media"] for c in items}}
    first = {m: min((c for c in items if c["media"] == m), key=lambda c: c["start"]) for m in last}
    ending = max(last.values(), key=lambda c: c["scores"]["_end"] + 0.4 * c["scores"]["meaning"])
    intro = max([c for c in first.values() if c is not ending] or [c for c in items if c is not ending], key=lambda c: c["scores"]["_intro"] + 0.2 * c["score"])
    mid = [c for c in items if c is not ending and c is not intro]
    groups: dict = {}
    for c in mid:
        groups.setdefault(c["topics"][0] if c["topics"] else "", []).append(c)
    mid = [c for g in sorted(groups.values(), key=lambda g: np.mean([c["scores"]["meaning"] for c in g])) for c in sorted(g, key=lambda c: (c["media"], c["start"]))]
    seq = [intro] + mid + [ending]
    for m in last:  # restore source order inside every recording without disturbing the others
        pos = [i for i, c in enumerate(seq) if c["media"] == m]
        for i, c in zip(pos, sorted([seq[i] for i in pos], key=lambda c: c["start"])):
            seq[i] = c
    n = len(seq)
    pk = max(range(1, n - 1), key=lambda i: seq[i]["scores"]["meaning"] + seq[i]["scores"]["delivery"] * 0.4 + 14 * i / n) if n > 2 else None
    return out + [dict(c, section="intro" if i == 0 else "ending" if i == n - 1 else "peak" if i == pk else "story") for i, c in enumerate(seq)]


def choose_visual(V, T, pace, b, avoid=(), strongest_first=True):
    pool = [c for c in V if not c.get("dup_of") and c.get("mark") != "reject" and (c["score"] >= b["min_score"] - 4 or c.get("mark")) and c["key"] not in avoid]
    chosen, cur, count = [], 0.0, {}
    while pool and cur < T - 0.3:
        c = max(pool, key=lambda c: c["rank"] - 40 * max([max(0, SC.similar(c, o) - 0.45) for o in chosen], default=0) - 7 * count.get(c["media"], 0))
        pool.remove(c)
        d = min(c["end"] - c["start"], pace * (0.85 + 0.3 * c["scores"].get("framing", 50) / 100))
        if d < 0.6:
            continue
        chosen.append(dict(c, end=c["start"] + min(d, max(0.6, T - cur)), section="montage"))
        cur += d
        count[c["media"]] = count.get(c["media"], 0) + 1
    if len(chosen) > 2 and strongest_first:
        chosen.sort(key=lambda c: -c["rank"])
        a, z, mid = chosen[0], chosen[1], sorted(chosen[2:], key=lambda c: (c["order"], c["start"]))
        chosen = [dict(a, section="hook")] + mid + [dict(z, section="ending")]
    else:
        chosen.sort(key=lambda c: (c["order"], c["start"]))
    return chosen


# ---------------------------------------------------------------- transcript on the timeline
def timeline_words(p, s) -> list[dict]:
    """Every spoken word at its timeline position, with the clip and source time it comes from."""
    out, fps = [], s["fps"]
    for t in s["tracks"]:
        if t["kind"] != "audio" or t["role"] in ("music", "sfx") or t["muted"]:
            continue
        for c in t["clips"]:
            m = M.clip_media(p, c)
            tr = AN.load(m, "transcript") if m and not c["audio"]["mute"] and not c["reverse"] else None
            if not tr:
                continue
            a, b = c["in"], c["in"] + M.src_span(c, fps)
            grid = None
            if c["kf"].get("speed"):
                ts = np.linspace(0, c["dur"] / fps, 200)
                grid = (np.array([M.consumed(c, x) for x in ts]), ts)
            for w in M.speech_words(tr):
                if w["e"] <= a + 0.02 or w["s"] >= b - 0.02 or (w["s"] + w["e"]) / 2 < a or (w["s"] + w["e"]) / 2 > b:
                    continue
                f = lambda x: c["start"] / fps + (float(np.interp(x - a, *grid)) if grid else (min(b, max(a, x)) - a) / c["speed"])
                out.append(dict(w=w["w"], s=round(f(w["s"]), 3), e=round(f(w["e"]), 3), clip=c["id"], media=m["id"], src=w["s"], p=w.get("p", 1)))
    out.sort(key=lambda w: w["s"])
    return out


def below_faces(p, s) -> float:
    """One caption height for a whole vertical video: under the chins, but above the area that phone apps cover with their own buttons."""
    chins = []
    for t in s["tracks"]:
        for c in t["clips"] if t["role"] == "main" else []:
            m = M.clip_media(p, c)
            d = AN.load(m, "visual") if m and m.get("width") else None
            if not d or c["kind"] != "video":
                continue
            a, b, ar, box = c["in"], c["in"] + M.src_span(c, s["fps"]), m["width"] / m["height"], s["width"] / s["height"]
            k = max(1.0, box / ar) * c["transform"]["scale"]  # how much taller than the canvas the picture is
            for r in d["rows"]:
                if a <= r[0] <= b and r[10] > 0:
                    chins.append((r[12] + r[14] / 2 - 0.5) * k + c["transform"]["y"])
    return round(float(np.clip(np.percentile(chins, 80) + 0.05, 0.2, 0.3)), 3) if chins else 0.2


def caption_clips(p, s, style=None, y=None) -> list[dict]:
    st = dict(CAPTION_STYLES.get(style) or CAPTION_STYLES["Clean"]) if not isinstance(style, dict) else dict(style)
    vert, fps = s["height"] > s["width"] * 1.05, s["fps"]
    big = st.get("karaoke", "none") != "none"
    lim, nmax = (18, 4) if vert and big else (30, 7) if vert else (24, 5) if big else (64, 13)
    y = y if y is not None else (below_faces(p, s) if vert else 0.36)
    if vert and not big:
        st["size"] = round(st.get("size", 50) * 1.35)  # phones are small
    W, phrases, cur = timeline_words(p, s), [], []
    for i, w in enumerate(W):
        if cur and (w["s"] - cur[-1]["e"] > 0.7 or w["clip"] != cur[-1]["clip"] and w["s"] - cur[-1]["e"] > 0.25):
            phrases.append(cur)
            cur = []
        cur.append(w)
        if w["w"][-1:] in ".?!\u2026":
            phrases.append(cur)
            cur = []
    phrases += [cur] if cur else []
    lines: list = []
    for ph in phrases:  # split each phrase evenly, preferring commas, so no line is left with one orphan word
        ln = lambda a, b: sum(len(q["w"]) + 1 for q in ph[a:b]) - 1
        k = max(math.ceil(ln(0, len(ph)) / lim), math.ceil(len(ph) / nmax))
        a = 0
        while k > 1:
            goal = ln(a, len(ph)) / k
            c = min(range(a + 1, len(ph)), key=lambda c: abs(ln(a, c) - goal) - (0.22 * lim if ph[c - 1]["w"][-1:] in ",;:" else 0)) if len(ph) - a > 1 else len(ph)
            lines.append(ph[a:c])
            a, k = c, k - 1
        if a < len(ph):
            lines.append(ph[a:])
    out: list = []
    for i, cur in enumerate(lines):
        a, b = cur[0]["s"], cur[-1]["e"]
        nx = lines[i + 1][0]["s"] if i + 1 < len(lines) else 1e9
        fa, fb = int(round(a * fps)), max(int(round(a * fps)) + 2, int(round(max(b, min(b + 0.45, nx - 0.001)) * fps)))
        if out:
            fa = max(fa, out[-1]["start"] + out[-1]["dur"])
        if fb > fa:
            t0 = fa / fps
            out.append(dict(start=fa, dur=fb - fa, transform=dict(y=y), text=dict(content=" ".join(w["w"] for w in cur), style=st,
                       words=[dict(w=w["w"], s=round(w["s"] - t0, 3), e=round(w["e"] - t0, 3)) for w in cur])))
    return out


# ---------------------------------------------------------------- reframing
def subject_path(m, a, b):
    """[(t, x, y)] centre of the main face, else the main detected object, else None."""
    d = AN.load(m, "visual")
    if not d:
        return []
    if m["kind"] == "image":
        r = d["rows"][0]
        return [(0, r[11], r[12])] if r[10] else []
    pts = [(r[0], r[11], r[12]) for r in d["rows"] if a - 0.5 <= r[0] <= b + 0.5 and r[10] > 0]
    n = sum(1 for r in d["rows"] if a <= r[0] <= b)
    if len(pts) >= max(1, 0.25 * n):
        return pts
    return [(o[0], o[3] + o[5] / 2, o[4] + o[6] / 2) for o in d["objects"] if a - 1 <= o[0] <= b + 1 and o[1] in ("person", "dog", "cat", "bicycle", "car", "horse", "surfboard", "sports ball")]


def reframe(p, s, c):
    """Fill the canvas and follow the subject with smooth, limited keyframes. Modifies c."""
    m = M.clip_media(p, c)
    if not m or not m["width"]:
        return
    c["transform"]["fit"] = "cover"
    ar, car = m["width"] / m["height"], s["width"] / s["height"]
    wide = ar > car
    room = (ar / car - 1) / 2 if wide else (car / ar - 1) / 2
    for k in ("x", "y"):
        c["kf"].pop(k, None)
    c["transform"]["x"] = c["transform"]["y"] = 0.0
    if room < 0.01:
        return
    a, dur = c["in"], c["dur"] / s["fps"]
    off = c["angles"][c["angle"]]["offset"] if c["kind"] == "multicam" else 0
    pts = subject_path(m, a + off, a + off + M.src_span(c, s["fps"]))
    if not pts:
        return
    k, ratio, i = ("x", ar / car, 1) if wide else ("y", car / ar, 2)
    aim = 0.5 if wide else 0.42
    ts = np.array([(q[0] - a - off) / max(0.05, c["speed"]) for q in pts])
    vs = np.clip(np.array([(0.5 - q[i]) * ratio - (0.5 - aim) * (0 if wide else 1) for q in pts]), -room, room)
    vs = np.array([np.median(vs[max(0, j - 2):j + 3]) for j in range(len(vs))])
    keys, cur = [(0.0, float(np.median(vs[:5])))], float(np.median(vs[:5]))
    for t, v in zip(ts, vs):
        if 0.2 < t < dur - 0.1 and abs(v - cur) > 0.09 * (ratio if wide else 1) and t - keys[-1][0] > 0.7:  # dead zone: a still speaker gets a still frame
            keys += [(max(keys[-1][0] + 0.02, t - 0.45), cur), (t + 0.15, float(v))]
            cur = float(v)
    c["transform"][k] = round(keys[0][1], 4)
    if len(keys) > 1:
        c["kf"][k] = [dict(t=round(min(t, dur), 3), v=round(v, 4), ease="inout") for t, v in keys]


def speaker_layout(p, s, c) -> dict | None:
    """Two people far apart in a wide shot -> stacked halves for vertical video. Returns a second clip for the track above."""
    m = M.clip_media(p, c)
    d = AN.load(m, "faces") or None
    if not d or s["height"] <= s["width"]:
        return None
    a, b = c["in"], c["in"] + M.src_span(c, s["fps"])
    tr = []
    for t in d["tracks"]:
        q = [x for x in t["s"] if a <= x[0] <= b]
        if len(q) >= max(3, 0.35 * (b - a) / d.get("step", 0.125)):
            tr.append((float(np.median([x[1] + x[3] / 2 for x in q])), float(np.median([x[2] + x[4] / 2 for x in q])), len(q)))
    tr = sorted(sorted(tr, key=lambda q: -q[2])[:2])
    if len(tr) < 2 or tr[1][0] - tr[0][0] < 0.22:
        return None
    ar = m["width"] / m["height"]
    half = s["width"] / (s["height"] / 2)
    cw = min(half / ar, abs(tr[1][0] - tr[0][0]) * 1.05, 1)
    chh = min(1, cw * ar / half)
    n = copy.deepcopy(c)
    n["id"], n["link"], n["name"] = nid(), None, c["name"] + " (speaker 2)"
    n["audio"]["mute"] = True
    for q, (fx, fy, _), y in ((c, tr[0], -0.25), (n, tr[1], 0.25)):
        l, t = min(1 - cw, max(0, fx - cw / 2)), min(1 - chh, max(0, fy - chh * 0.45))
        q["kf"].pop("x", None)
        q["kf"].pop("y", None)
        q["transform"].update(fit="contain", crop=[l, t, 1 - l - cw, 1 - t - chh], x=0.0, y=y, scale=1.0)
    return n


# ---------------------------------------------------------------- colour, sound, music
def grade_for(m, a, b, look, height=270):
    """Correction measured from this footage plus the chosen look."""
    if m["kind"] == "image":
        fr = [MD.load_image(m["path"], height)]
    else:
        r = MD.FrameReader(MD.playable(m), height, m.get("space", "rec709"))
        try:
            fr = [r.get(a + (b - a) * u) for u in (0.2, 0.5, 0.8)]
        finally:
            r.close()
    g = color.auto_grade(fr, 0.7)
    for k, v in color.PRESETS.get(look, {}).items():
        g[k] = v if isinstance(v, list) else round(g.get(k, 0) + v, 2)
    return g


def voice_fx(m, clean=True):
    d = AN.load(m, "sound")
    if not clean or not d:
        return dict(normalize=-18.0) if clean else {}
    ev = d["events"] or [{}]
    wind = float(np.mean([e.get("wind", 0) for e in ev]))
    fx = dict(enhance=True, normalize=-18.0)
    if d["noise_db"] > -58:
        fx["isolate"] = round(float(np.clip((d["noise_db"] + 62) / 28, 0.3, 0.85)), 2)  # never 100 %: a little real ambience keeps the scene believable
    if wind > 0.12 or np.mean(d["low"]) > 0.6 and d["noise_db"] > -50:
        fx["wind"] = 0.6
    return fx


def music_item(p, b, T, seed=1):
    """Pick the user's own music when given, otherwise compose an original bed."""
    if b["music"] == "none":
        return None, None
    if b.get("music_media") and b["music_media"] in p["media"]:
        return p["media"][b["music_media"]], None
    mood = b["music"] if b["music"] in musicgen.MOODS else musicgen.STYLE_MOOD.get(b["styles"][0], "ambient")
    path = musicgen.compose(mood, T + 1.0, seed)
    m = dict(MD.probe(path), id=nid("m"), generated=True, name=f"{musicgen.MOODS[mood]['label']} (CUTIQ original)", role="music")
    return m, m


def lay_music(p, s, m, level, offset=0.0):
    """Loop or trim to length, on the ducked music track, with fades."""
    t = next(t for t in s["tracks"] if t["role"] == "music")
    t["clips"], t["duck"] = [], True
    L, fps, at = seq_len(s), s["fps"], 0
    full = int(m["duration"] * fps)
    while at < L:
        n = min(full - int(offset * fps) if not at else full, L - at)
        if n < 2:
            break
        c = new_clip("audio", at, n, media=m["id"], in_=offset if not at else 0.0, name=m["name"])
        c["audio"]["gain"] = level
        t["clips"].append(c)
        at += n
    if t["clips"]:
        t["clips"][0]["audio"]["fade_in"] = 1.0
        t["clips"][-1]["audio"]["fade_out"] = min(3.0, t["clips"][-1]["dur"] / fps / 2)
        for a, c in zip(t["clips"], t["clips"][1:]):
            c["transition"] = dict(type="dissolve", dur=min(int(fps), c["dur"]), dir="left", ease="linear", intensity=0.5)


# ---------------------------------------------------------------- assembly
def tighten(c, b):
    """Remove dead air and immediate retakes inside a statement. Reflective styles keep natural pauses."""
    lim = 3.2 if CALM & set(b["styles"]) else 0.9
    keep = 1.6 if lim > 2 else 0.35
    ws = [w for w in M.speech_words(AN.load(c["_m"], "transcript")) if c["start"] - 0.02 <= w["s"] and w["e"] <= c["end"] + 0.02]
    S = [q for q in AN.sentences(c["_m"]) if q["s"] >= c["start"] - 0.02 and q["e"] <= c["end"] + 0.02]
    drop = [(q["s"], r["s"]) for q, r in zip(S, S[1:]) if q["n"] >= 4 and SC.similar(dict(kind="dialogue", media=1, start=0, end=0, text=q["text"]), dict(kind="dialogue", media=2, start=0, end=0, text=r["text"])) >= 0.85]
    if drop:  # the speaker said it again: keep the later attempt
        ws = [w for w in ws if not any(x - 0.01 <= w["s"] < y - 0.01 for x, y in drop)]
        lead = min(0.15, max(0.0, ws[0]["s"] - c["start"])) if ws else 0
        c = dict(c, start=max(c["start"], ws[0]["s"] - lead)) if ws and drop[0][0] <= c["start"] + 0.5 else c
    out, a = [], c["start"]
    for x, y in zip(ws, ws[1:]):
        if any(x["e"] <= p + 0.02 and y["s"] >= q - 0.02 for p, q in drop):
            out.append((a, x["e"] + min(0.25, (y["s"] - x["e"]) / 4)))
            a = y["s"] - 0.12
            continue
        g = y["s"] - x["e"]
        if g > lim:
            out.append((a, x["e"] + keep / 2))
            a = y["s"] - keep / 2
    return out + [(a, c["end"])]


def assemble(p, items, b, name, brolls=(), music=None, look=None, cancel=None, progress=None, extras=True) -> dict:
    W, H = size_of(b["aspect"])
    s = new_sequence(name, W, H, b["fps"])
    tr = {t["role"]: t for t in s["tracks"]}
    fps, f, fe = s["fps"], 0, feel(b)
    look = look or fe["look"]
    grades: dict = {}
    beat = AU.beats(music)["beats"] if music and extras else []
    speechless = not any(c["kind"] == "dialogue" or c.get("voice") for c in items)
    prev = None
    for i, c in enumerate(items):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        if progress:
            progress(i / max(1, len(items)))
        m = c["_m"]
        ai = dict(key=c["key"], score=c["score"], reason=c["reason"], section=c["section"], use=c.get("use", ""), scores=c["scores_view"], src=[c["start"], c["end"]], text=c["text"][:600], **({"voice": True} if c.get("voice") else {}))
        spans = tighten(c, b) if c["kind"] == "dialogue" else [(c["start"], c["end"])]
        for j, (x, y) in enumerate(spans):
            n = max(2, int(round((y - x) * fps)))
            if c["kind"] == "visual" and beat and speechless:  # land cuts on the beat
                later = [q for q in beat if q * fps > f + fps * 0.6]
                if later:
                    q = min(later, key=lambda q: abs(q * fps - (f + n)))
                    nn = int(round(q * fps)) - f
                    if m["kind"] == "image" or x + nn / fps < min(c["shot"][1], m["duration"]) - 0.02:
                        n = max(2, nn)
            n = min(n, max(2, int((m["duration"] - x) * fps + 0.01))) if m["kind"] != "image" else n
            lk = nid("l")
            v = None
            if m["kind"] != "audio":
                v = new_clip(m["kind"], f, n, media=m["id"], in_=x, name=m["name"], ai=dict(ai, part=j), link=lk)
                v["audio"]["mute"] = True
                if b["colour"]:
                    if m["id"] not in grades:
                        grades[m["id"]] = grade_for(m, c["start"], c["end"], look)
                    v["color"] = copy.deepcopy(grades[m["id"]])
                if m["width"] / m["height"] > W / H * 1.15 or m["width"] / m["height"] < W / H * 0.87 and c["kind"] == "visual":
                    reframe(p, s, v)
                elif m["width"] / m["height"] < W / H * 0.87:
                    v["transform"]["fit"] = "contain"
                else:
                    v["transform"]["fit"] = "cover"
                if m["kind"] == "image":
                    v["link"] = None
                    v["effects"].append(dict(id=nid("e"), type="ken_burns", enabled=True, params=dict(start=1.0, end=1.1, dx=0.03 if i % 2 else -0.03, dy=0), kf={}))
                if prev and prev["media"] == m["id"] and j and not v["kf"].get("x"):
                    v["transform"]["scale"] = 1.0 if prev["transform"]["scale"] > 1.01 else 1.1  # punch in hides a jump cut inside one shot
                tr["main"]["clips"].append(v)
            if m["has_audio"]:
                a = new_clip("audio", f, n, media=m["id"], in_=x, name=m["name"], ai=dict(ai, part=j), link=lk if v and m["kind"] != "image" else None)
                if c["kind"] == "dialogue" or c.get("voice"):
                    a["audio"]["fx"] = voice_fx(m, b["clean_audio"])
                else:
                    a["audio"]["gain"] = -16.0 if music else -4.0
                    a["audio"]["fade_in"] = a["audio"]["fade_out"] = 0.15
                tr["dialogue"]["clips"].append(a)
            f += n
            prev = v
    if not f:
        return s
    main, dia = tr["main"]["clips"], tr["dialogue"]["clips"]
    if b["transitions"] and extras:
        ts, k = fe["trans"], 0
        quick = not (CALM & set(b["styles"]))
        for x, y in zip(main, main[1:]):
            change = x["ai"]["section"] != y["ai"]["section"] or x["media"] != y["media"]
            if ts and change and end(x) == y["start"] and (y["ai"]["section"] != x["ai"]["section"] or (k % 3 == 0 and speechless)):
                y["transition"] = dict(type=ts[k % len(ts)], dur=int(min(fps * (0.35 if quick else 0.7), y["dur"] // 2, x["dur"] // 2)), dir="left", ease="inout", intensity=0.5)
                if y["transition"]["dur"] < 3:
                    y["transition"] = None
            k += change
        if not quick:  # J-cuts: the next voice begins before we see the next person
            for i, (x, y) in enumerate(zip(main, main[1:])):
                d = int(fps * 0.4)
                if i % 2 == 0 and x["media"] != y["media"] and not y["transition"] and end(x) == y["start"] and y["dur"] > fps * 3 and x["ai"]["section"] != "hook" \
                        and x["in"] + (x["dur"] + d) / fps < p["media"].get(x["media"], {"duration": 0})["duration"]:
                    x["dur"] += d
                    y["start"] += d
                    y["dur"] -= d
                    y["in"] += d / fps
                    y["ai"]["jcut"] = True
    if brolls and extras:
        cover_broll(p, s, tr, list(brolls), b, fe)
    if b["captions"] and any(c["kind"] == "dialogue" for c in items):
        from .ops import set_captions
        set_captions({"sequences": {s["id"]: s}, "active": s["id"], "media": {}}, caption_clips(dict(p, media=dict(p["media"])), s, b["caption_style"] or default_caption(b)), s["id"])
    if extras and main:
        d = min(1.0, main[0]["dur"] / fps / 3)
        if CALM & set(b["styles"]) and H <= W:  # phone videos start at once: their first frame is often the cover
            main[0]["kf"]["opacity"] = [dict(t=0.0, v=0.0, ease="out"), dict(t=d, v=1.0, ease="linear")]
        L = main[-1]["dur"] / fps
        main[-1]["kf"]["opacity"] = main[-1]["kf"].get("opacity", []) + [dict(t=max(d + 0.05, L - min(1.2, L / 3)), v=1.0, ease="in"), dict(t=L, v=0.0, ease="linear")]
        dia and dia[-1]["audio"].update(fade_out=min(0.4, dia[-1]["dur"] / fps / 3))
    if music and extras:
        lay_music(p, s, music, b["music_level"] if not speechless else -5.0)
    s["info"] = dict(brief={k: v for k, v in b.items() if k != "media" and k[0] != "_"}, media=b["media"], generated=True, sections=sections(s))
    return s


def default_caption(b):
    if b["documentary"]:
        return "Documentary"
    return "Bold highlight" if {"tiktok", "reels", "shorts", "funny", "high_energy"} & set(b["styles"]) else "Elegant" if {"cinematic", "luxury"} & set(b["styles"]) else "Clean"


def sections(s) -> list[dict]:
    out = []
    t = next((t for t in s["tracks"] if t["role"] == "main" and t["clips"]), None) or next((t for t in s["tracks"] if t["role"] == "dialogue"), None)
    for c in t["clips"] if t else []:
        n = (c.get("ai") or {}).get("section")
        if not n:
            continue
        if out and out[-1]["name"] == n:
            out[-1]["b"] = end(c)
        else:
            out.append(dict(name=n, a=c["start"], b=end(c)))
    return out


def cover_broll(p, s, tr, V, b, fe):
    """Place relevant cutaways over long statements. Hooks and the emotional peak stay on the speaker."""
    fps, budget, used, vt = s["fps"], seq_len(s) * fe["broll"] * (fe.get("boost", 1)), 0, tr["broll"]
    look = fe["look"]
    main_media = {c["media"] for c in tr["main"]["clips"]}
    V = [c for c in V if c["score"] >= b["min_score"] - 4 and (not c["scores"].get("_talk") or c["_m"].get("role") == "broll")]
    taken = [(c["media"], c["in"], c["in"] + M.src_span(c, fps)) for c in tr["main"]["clips"]]
    V = [c for c in V if not any(m == c["media"] and c["start"] < y and c["end"] > x for m, x, y in taken)]
    blocks: list = []
    for c in tr["dialogue"]["clips"]:
        if c["ai"] and (c["ai"].get("text") or c["ai"].get("voice")):
            if blocks and blocks[-1][3]["key"] == c["ai"]["key"] and blocks[-1][3]["section"] == c["ai"]["section"]:
                blocks[-1][1] = end(c)
            else:
                blocks.append([c["start"], end(c), c["media"], c["ai"]])
    for a, z, mid, ai in blocks:
        audio_only = mid not in main_media
        if (ai["section"] in ("hook", "peak") and not audio_only) or not V:
            continue
        at = a if audio_only else a + int(2.6 * fps)
        words = {SC.stem(w) for w in SC.content(ai["text"])}
        while V and at < z - fps * (0.5 if audio_only else 1.8) and (audio_only or used < budget):
            c = max(V, key=lambda c: c["rank"] + 40 * len(words & {SC.stem(o) for o in c.get("objects", [])}) + (15 if c["_m"].get("role") == "broll" else 0) - 25 * (c["media"] == mid))
            n = int(min(fe["pace"], 4.0, c["end"] - c["start"]) * fps)
            n = min(n, z - at) if audio_only else min(n, z - at - int(fps * 0.6))
            if n < fps * 0.9 and not audio_only or n < 3:
                break
            V.remove(c)
            m = c["_m"]
            q = new_clip(m["kind"], at, n, media=m["id"], in_=c["start"], name=m["name"], ai=dict(key=c["key"], score=c["score"], reason="B-roll: " + c["reason"], section=ai["section"], use="B-roll", scores=c["scores_view"], src=[c["start"], c["end"]], text=""))
            q["audio"]["mute"] = True
            q["transform"]["fit"] = "cover"
            if b["colour"]:
                q["color"] = grade_for(m, c["start"], c["end"], look)
            if m["kind"] == "image":
                q["effects"].append(dict(id=nid("e"), type="ken_burns", enabled=True, params=dict(start=1.0, end=1.1, dx=0.02, dy=0), kf={}))
            else:
                reframe(p, s, q)
            vt["clips"].append(q)
            used += n
            at += n if audio_only else n + int(fps * 5)


# ---------------------------------------------------------------- entry points
def _pool(p, b):
    ids = b["media"] or list(p["media"])
    ms = [p["media"][i] for i in ids if i in p["media"] and usable(p["media"][i]) and p["media"][i].get("role") != "music" and i != b.get("music_media")]
    if not ms:
        raise ValueError("There is no usable footage. Private clips and clips without consent are left out of automatic edits.")
    talk = [m for m in ms if m["kind"] != "audio" or m.get("role") != "music"]
    C = SC.candidates(talk, b, p["clip_marks"])
    order = {m["id"]: i for i, m in enumerate(ms)}
    for c in C:
        c["_m"], c["order"] = p["media"][c["media"]], order[c["media"]]
    # pictures that are plainly out of focus, unusably dark or badly shaken stay out unless the user marked them, or there is nothing else
    k = 0.5 if {"nightlife", "high_energy", "fitness"} & set(b["styles"]) else 1.0
    poor = lambda c: c["kind"] == "visual" and not c.get("mark") and (c["scores"].get("sharpness", 100) < 42 * k or c["scores"].get("exposure", 100) < 38 * k or c["scores"].get("stability", 100) < 30 * k)
    ok = [c for c in C if not poor(c)]
    return ms, ok or C


def passages(ms, b, lo=3.0, hi=12.0):
    """Without a transcript the words are unknown, but where somebody speaks is not: whole spoken passages, cut only in pauses."""
    out = []
    for m in ms:
        if AN.load(m, "transcript") is not None and AN.sentences(m):
            continue
        g: list = []
        for a, z in [*(AN.speech_regions(m) or []), (1e9, 1e9)]:
            if g and (a - g[-1][1] > 1.6 or z - g[0][0] > hi or (g[-1][1] - g[0][0] >= lo and a - g[-1][1] > 0.55)):
                x, y = max(0.0, g[0][0] - 0.12), min(m["duration"], g[-1][1] + 0.2)
                if y - x >= 1.5:
                    c = dict(key=f"{m['id']}:{x:.2f}", kind="visual", voice=True, media=m["id"], name=m["name"], start=round(x, 3), end=round(y, 3), text="", emb=[], topics=[], objects=[], use="Spoken passage",
                             scores=dict(SC.snd_scores(m, x, y), **SC.pic_scores(m, x, y), _talk=1.0), shot=[x, y], _m=m, mark=None, order=ms.index(m))
                    c = SC.finish(c, SC.weights(b["styles"], b.get("weights")))
                    out.append(dict(c, rank=c["score"]))
                g = []
            g.append((a, z))
    return out


def choose_passages(P, T, avoid=(), section="story"):
    """The clearest recordings first, shared between the people who speak, then told in their original order."""
    pool, got, cur, n = [c for c in P if c["key"] not in avoid], [], 0.0, {}
    while pool and cur < T - 1.5:
        c = max(pool, key=lambda c: c["rank"] - 12 * n.get(c["media"], 0))
        pool.remove(c)
        d = c["end"] - c["start"]
        if cur + d > T * 1.12 and got:
            continue
        got.append(dict(c, section=section))
        cur += d
        n[c["media"]] = n.get(c["media"], 0) + 1
    return sorted(got, key=lambda c: (c["order"], c["start"]))


def plan(p, b, avoid=()):
    ms, C = _pool(p, b)
    fe, T, notes = feel(b), b["duration"], []
    D, V = [c for c in C if c["kind"] == "dialogue"], [c for c in C if c["kind"] == "visual" and c["_m"]["kind"] != "audio"]
    items: list = []
    if D and (fe["talk"] >= 0.3 or not V):
        items = choose_dialogue(D, T * min(1.0, fe["talk"] + 0.12) if V and fe["talk"] < 0.8 else T, b, avoid)
    elif not D and fe["talk"] >= 0.3:
        items = choose_passages(passages(ms, b), T, avoid)
    have = sum(c["end"] - c["start"] for c in items)
    if not items or have < T * 0.92:
        gap = T - have
        used = [(c["media"], c["start"], c["end"]) for c in items]
        VV = [c for c in V if not any(m == c["media"] and c["start"] < y and c["end"] > x for m, x, y in used) and (not items or not c["scores"].get("_talk"))]
        if VV and gap > 1.5 and (not items or b["broll"]):
            mont = choose_visual(VV, gap, fe["pace"] * b.get("pace", 1), b, avoid, not items)
            if items:  # interludes give the story room to breathe between sections
                spots = [i for i in range(1, len(items)) if items[i]["section"] != items[i - 1]["section"] or items[i]["media"] != items[i - 1]["media"]] or [len(items)]
                n = min(len(spots), max(1, math.ceil(len(mont) / 2)))
                spots = [spots[int(i * len(spots) / n)] for i in range(n)]  # spread over the whole film
                groups = np.array_split(np.arange(len(mont)), n)
                for pos, g in reversed(list(zip(spots, groups))):
                    items[pos:pos] = [dict(mont[i], section="interlude") for i in g]
            else:
                items = mont
    total = sum(c["end"] - c["start"] for c in items)
    if total < T * 0.85:
        notes.append(f"Only {total:.0f} seconds of footage met the quality and relevance bar, so the edit is shorter than the {T:.0f} seconds requested.")
    if fe["talk"] >= 0.5 and not D and any(m["has_audio"] for m in ms):
        notes.append("No transcript is available, so spoken passages were chosen by sound and picture, not by what is said, and there are no captions. Install a speech model in Settings for story-driven edits.")
    return ms, items, V, notes


def create(p, brief, cancel=None, progress=None) -> dict:
    """-> {media: [...], sequences: [...], notes: [...]}. Nothing in the project changes until the result is applied."""
    b = full_brief(brief)
    if b["music"] == "auto" and b["prompt"]:
        from .brief import parse
        b["music"] = parse(b["prompt"]).get("music", "auto")
    n = 3 if b["variants"] >= 3 else 1
    media, seqs, notes, hooks = [], [], [], []
    for i in range(n):
        name, w, opt = VARIANTS[i]
        bb = dict(b, weights=dict(w, **b["weights"]), pace=opt.get("pace", 1), _hooks=tuple(hooks))
        pr = lambda f, m="": progress and progress((i + f) / (n + (1 if b["shorts"] else 0)), m or f"Building: {name}")
        pr(0.02, "Scoring clips")
        ms, items, V, nt = plan(p, bb)
        if not items:
            raise ValueError("No clips passed the quality checks. Try lowering the minimum score or adding more footage.")
        notes += [x for x in nt if x not in notes]
        hooks += [AN.sentences(c["_m"])[c["sents"][0]]["text"] for c in items if c["section"] == "hook" and c.get("sents")]  # each version opens differently
        pr(0.3)
        T = sum(c["end"] - c["start"] for c in items)
        mu, new = music_item(p, bb, T, 1 + i)
        if new:
            media.append(new)
        pp = dict(p, media=dict(p["media"], **{m["id"]: m for m in media}))
        s = assemble(pp, items, bb, name if n > 1 else (b["prompt"][:48].strip() or "AI edit"), V if b["broll"] else [], mu, opt.get("look"), cancel, lambda f: pr(0.35 + 0.6 * f))
        seqs.append(s)
    if b["shorts"]:
        r = shorts(p, dict(b, duration=30.0, styles=["reels"] + [x for x in b["styles"] if x in ("documentary", "emotional", "funny")]), b["shorts"], [30.0], cancel, lambda f, m="": progress and progress((n + f) / (n + 1), "Building short videos"))
        media += r["media"]
        seqs += r["sequences"]
        notes += r["notes"]
    return dict(media=media, sequences=seqs, notes=notes)


def extend_short(items, D, V, T, left, b):
    """One short recording rarely fills a short video. Add related statements from other recordings, then pictures, and leave enough for the videos still to come."""
    length = lambda l: sum(c["end"] - c["start"] for c in l)
    clash = lambda c: any(o["media"] == c["media"] and c["start"] < o["end"] + 0.1 and c["end"] > o["start"] - 0.1 for o in items)
    hook, D = items[0], [c for c in D if not (c["media"] == items[0]["media"] and c["start"] < items[0]["end"] and c["end"] > items[0]["start"])]
    share = (length(D) + length(items)) / max(1, left)
    goal, more = min(T * 0.85, max(T * 0.45, share)), []
    if length(items) >= T * 0.6:
        return items
    while length(items) < goal:
        pool = [c for c in D if not clash(c) and length(items) + c["end"] - c["start"] <= T * 1.1 and max(SC.similar(c, o) for o in items) < 0.8 and not context(c)[1]]
        if not pool:
            break
        c = max(pool, key=lambda c: c["rank"] + 12 * len(set(c["topics"]) & set(hook["topics"])) + 20 * SC.similar(c, hook) - 25 * context(c)[0])
        more.append(c)
        items = [hook] + more
    more.sort(key=lambda c: (c["order"], c["start"]))
    items = [hook] + [dict(c, section="ending" if i == len(more) - 1 else "story") for i, c in enumerate(more)]
    gap = T * 0.75 - length(items)
    if gap > 2 and b["broll"]:
        pics = [dict(c, section="interlude") for c in choose_visual([c for c in V if not c["scores"].get("_talk") and not clash(c)], min(gap, max(3, length(V) / max(1, left))), feel(b)["pace"], b, strongest_first=False)]
        k = max(1, len(items) - 1)  # before the last statement, so a voice opens and closes the video
        items[k:k] = pics
    return items


def shorts(p, b, count, durations, cancel=None, progress=None, aspect="9:16", layout=False) -> dict:
    """Several different short videos. Each is a continuous passage of speech (or a montage), and no passage is used twice."""
    b = full_brief(dict(b, aspect=aspect, shorts=0))
    ms, C = _pool(p, b)
    D = [c for c in C if c["kind"] == "dialogue" and not c.get("dup_of") and c.get("mark") != "reject"]
    V = [c for c in C if c["kind"] == "visual" and not c.get("dup_of") and c.get("mark") != "reject"]
    used: list = []
    seqs, media, notes = [], [], []
    free = lambda m, a, z: not any(u[0] == m and a < u[2] - 0.1 and z > u[1] + 0.1 for u in used)
    for i in range(count):
        T = float(durations[i % len(durations)])
        if progress:
            progress(i / count, f"Short {i + 1} of {count}")
        items = []
        seeds = [c for c in sorted(D, key=lambda c: -(0.5 * c["scores"]["hook"] + 0.3 * c["scores"]["meaning"] + 0.3 * c["rank"] + 0.2 * c["scores"].get("relevance", 0))) if free(c["media"], c["start"], c["end"])]
        for c in [c for c in seeds if not context(c)[1]] or seeds:
            S = AN.sentences(c["_m"])
            g = [S[c["sents"][0]]]
            while g[-1]["i"] + 1 < len(S):  # extend sentence by sentence in the original order, so context is kept
                nx = S[g[-1]["i"] + 1]
                if nx["e"] - g[0]["s"] > T * 1.12 or nx["before"] > 6 or not free(c["media"], nx["s"], nx["e"]):
                    break
                g.append(nx)
            while len(g) > 1 and not g[-1]["ends"]:
                g.pop()
            a, z = SC._bounds(g, c["_m"])
            if z - a < min(T * 0.4, 8) and len(seeds) > 1 and c is not seeds[-1] and len({x["media"] for x in seeds}) <= 2:  # with many short recordings, others are added below
                continue
            items = [dict(c, start=a, end=z, sents=[s["i"] for s in g], text=" ".join(s["text"] for s in g), section="hook")]
            break
        if items:
            items = extend_short(items, [c for c in D if free(c["media"], c["start"], c["end"])], [c for c in V if free(c["media"], c["start"], c["end"])], T, count - i, b)
        if not items and not D and feel(b)["talk"] >= 0.3:
            items = choose_passages([c for c in passages(ms, b) if free(c["media"], c["start"], c["end"])], T)
        if not items:
            VV = [c for c in V if free(c["media"], c["start"], c["end"])]
            items = choose_visual(VV, T, feel(b)["pace"], b)
        tot = sum(c["end"] - c["start"] for c in items)
        if not items or tot < 3:
            notes.append(f"There was enough different material for {len(seqs)} of the {count} short videos you asked for.")
            break
        used += [(c["media"], c["start"], c["end"]) for c in items]
        bb = dict(b, duration=T, captions=b["captions"])
        mu, new = music_item(p, bb, tot, 11 + i)
        if new:
            media.append(new)
        pp = dict(p, media=dict(p["media"], **{m["id"]: m for m in media}))
        tl = title_ideas(items)
        s = assemble(pp, items, bb, f"Short {len(seqs) + 1}: {tl[0][:40]}", [c for c in V if free(c["media"], c["start"], c["end"])][:12] if b["broll"] else [], mu, None, cancel)
        if layout:
            vt = next(t for t in s["tracks"] if t["role"] == "broll")
            for c in next(t for t in s["tracks"] if t["role"] == "main")["clips"]:
                n = speaker_layout(pp, s, c)
                if n:
                    vt["clips"] = [x for x in vt["clips"] if end(x) <= n["start"] or x["start"] >= end(n)] + [n]
        s["info"].update(meta=metadata(items, b), short=True)
        seqs.append(s)
    return dict(media=media, sequences=seqs, notes=notes)


# ---------------------------------------------------------------- titles and descriptions, built only from what is said
def title_ideas(items) -> list[str]:
    txt = " ".join(c["text"] for c in items)
    ss = [x.strip() for x in re.split(r"(?<=[.?!])\s+", txt) if len(x.split()) > 3]
    ss = sorted(ss, key=lambda x: -(len(set(SC.toks(x)) & (SC.HOOKY | SC.EXPERIENCE)) * 3 + (4 if "?" in x else 0) - abs(len(x.split()) - 8) * 0.5))
    out = []
    for x in ss[:3]:
        w = x.rstrip(".").split()
        out.append(("\u201c" + " ".join(w[:11]) + ("\u2026" if len(w) > 11 else "") + "\u201d"))
    tp = SC.topics_of(txt)
    if tp:
        out.append(f"An honest conversation about {tp[0]}")
    names = {c["name"].rsplit(".", 1)[0] for c in items}
    return out or [f"Highlights from {sorted(names)[0]}"]


def metadata(items, b) -> dict:
    txt = " ".join(c["text"] for c in items)
    tp = SC.topics_of(txt)
    from collections import Counter
    kw = [w for w, _ in Counter(w for w in SC.content(txt) if len(w) > 3).most_common(6)]
    tags = list(dict.fromkeys(["#" + re.sub(r"\W", "", t) for t in tp + kw + [s.replace("_", "") for s in b["styles"]]]))[:10]
    hooks = [s["text"] for s in sorted((s for c in items if c["kind"] == "dialogue" for s in [AN.sentences(c["_m"])[i] for i in c["sents"]]), key=lambda s: -SC.text_scores([s], None, next(c["_m"] for c in items if c["kind"] == "dialogue"))["hook"])[:3]]
    first = re.split(r"(?<=[.?!])\s+", txt)[0] if txt else ""
    return dict(titles=title_ideas(items), hooks=hooks, description=(first + (f"\n\nThemes: {', '.join(tp)}." if tp else "")).strip(), hashtags=tags)


def themes(p, ids=None) -> list[dict]:
    """Recurring themes across interviews, based on the words people actually use."""
    out: dict = {}
    for m in p["media"].values():
        if (ids and m["id"] not in ids) or not usable(m):
            continue
        S = AN.sentences(m)
        for s in S:
            for t in SC.topics_of(s["text"]):
                if s["n"] >= 5:
                    out.setdefault(t, []).append(dict(media=m["id"], name=m["name"], interviewee=m.get("interviewee", ""), s=s["s"], e=s["e"], text=s["text"], score=round(SC.text_scores([s], None, m)["meaning"])))
    return sorted((dict(theme=k, count=len(v), people=len({q["media"] for q in v}), quotes=sorted(v, key=lambda q: -q["score"])[:12]) for k, v in out.items() if len(v) > 1), key=lambda t: (-t["people"], -t["count"]))


def regenerate(p, seq, a, b_, cancel=None) -> dict:
    """New material for one range of an AI edit -> {remove: [a, b], clips, len}. Everything outside the range is untouched."""
    s = p["sequences"][seq]
    if not s["info"].get("brief"):
        raise ValueError("This timeline was not made by AI Auto Edit, so there is no brief to regenerate from.")
    b = full_brief(dict(s["info"]["brief"], media=s["info"].get("media", []), duration=(b_ - a) / s["fps"], captions=False, music="none", transitions=False, shorts=0))
    used = {c["ai"]["key"] for t in s["tracks"] for c in t["clips"] if c.get("ai") and c["ai"].get("key")}
    names = {c["ai"]["section"] for t in s["tracks"] for c in t["clips"] if c.get("ai") and c["start"] < b_ and end(c) > a}
    src = [(c["media"], c["ai"]["src"][0], c["ai"]["src"][1]) for t in s["tracks"] for c in t["clips"] if c.get("ai") and c["ai"].get("src")]
    _, C = _pool(p, b)
    ok = [c for c in C if c["key"] not in used and not any(m == c["media"] and c["start"] < y and c["end"] > x for m, x, y in src)]
    T = b["duration"]
    D, V = [c for c in ok if c["kind"] == "dialogue"], [c for c in ok if c["kind"] == "visual"]
    if "hook" in names and D:
        h = pick_hook([c for c in D if not c.get("dup_of") and c.get("mark") != "reject"], max(T, 20))
        items = [h] if h else []
    elif D and feel(b)["talk"] >= 0.3 and "montage" not in names:
        items = [c for c in choose_dialogue(D, max(T, 4), dict(b, order="chronological")) if c["section"] != "hook"] or choose_dialogue(D, max(T, 4), b)
    else:
        items = choose_visual(V, T, feel(b)["pace"], b, (), False)
    if not items:
        raise ValueError("There is no unused material left that is good enough to replace this section.")
    nm = sorted(names)[0] if names else "story"
    m = assemble(p, [dict(c, section=nm) for c in items], b, "x", V if D else [], None, None, cancel, extras=False)
    return dict(clips=[(t["role"], c) for t in m["tracks"] for c in t["clips"]], len=seq_len(m), a=a, b=b_)
