"""Every edit, whether from the mouse, the AI director or the chat assistant, is one of these validated operations.

`apply(project, [{"op": name, ...args}])` works on a copy: either all operations succeed or nothing changes.
"""
from __future__ import annotations
import copy, inspect, math
import numpy as np
from .model import *
from . import model as M

OPS: dict = {}


def op(f):
    OPS[f.__name__] = f
    return f


def apply(p: dict, ops: list[dict]) -> tuple[dict, list]:
    q, results = copy.deepcopy(p), []
    for o in ops:
        o = dict(o)
        name = o.pop("op", None)
        f = OPS.get(name)
        if not f:
            raise ValueError(f"Unknown operation: {name}")
        allowed = inspect.signature(f).parameters
        bad = [k for k in o if k not in allowed]
        if bad:
            raise ValueError(f"{name}: unknown argument {bad[0]}")
        results.append(f(q, **o))
    M.check(q)
    return q, results


# ---------------------------------------------------------------- helpers
def _seq(p, seq=None):
    s = p["sequences"].get(seq or p["active"])
    if not s:
        raise ValueError("That sequence no longer exists.")
    return s


def _track(s, tid):
    for t in s["tracks"]:
        if t["id"] == tid:
            return t
    raise ValueError("That track no longer exists.")


def _open(t):
    if t["locked"]:
        raise ValueError(f"Track {t['name']} is locked.")
    return t


def _group(p, ids, linked=True):
    """(track, clip) pairs for ids plus anything linked to them."""
    s0 = find(p, ids[0])[0] if ids else _seq(p)
    links = {c["link"] for t in s0["tracks"] for c in t["clips"] if c["id"] in ids and c["link"]} if linked else set()
    g = [(t, c) for t in s0["tracks"] for c in t["clips"] if c["id"] in ids or (c["link"] and c["link"] in links)]
    for t, _ in g:
        _open(t)
    return s0, g


def _shift_kf(c, dt):
    """Move keyframes when the clip's left edge moves by dt seconds; interpolate a new one at the cut."""
    def fix(kfs):
        if not kfs:
            return kfs
        v0 = kf_value(kfs, dt, 0)
        keep = [dict(k, t=round(k["t"] - dt, 5)) for k in kfs if k["t"] > dt + 1e-6]
        return [dict(kfs[0], t=0.0, v=v0)] + keep if dt > 0 else keep
    c["kf"] = {k: fix(v) for k, v in c["kf"].items()}
    for e in c["effects"]:
        e["kf"] = {k: fix(v) for k, v in e.get("kf", {}).items()}
    if c.get("text") and c["text"].get("words"):
        c["text"]["words"] = [dict(w, s=round(w["s"] - dt, 4), e=round(w["e"] - dt, 4)) for w in c["text"]["words"]]


def _cut_left(c, n, fps):
    """Remove n frames from the start of c, keeping what remains exactly where it was."""
    adv = consumed(c, n / fps) if n >= 0 else n / fps * c["speed"]
    if not c["reverse"]:
        c["in"] = c["in"] + adv
        if c["kind"] in ("video", "audio", "multicam") and c["in"] < -1e-6:
            raise ValueError("There is no more footage before this point.")
        c["in"] = max(0.0, c["in"])
    c["start"] += n
    c["dur"] -= n
    if n:
        _shift_kf(c, n / fps)
        c["audio"]["fade_in"] = 0.0 if n > 0 else c["audio"]["fade_in"]


def _cut_right(p, c, n, fps):
    """Remove n frames from the end (negative extends)."""
    if c["reverse"]:
        c["in"] += src_span(c, fps) - consumed(c, (c["dur"] - n) / fps)
    c["dur"] -= n
    if n > 0:
        c["audio"]["fade_out"] = 0.0
    m = clip_media(p, c)
    if n < 0 and m and m["kind"] != "image" and not c["freeze"] and (c["in"] + src_span(c, fps) > m["duration"] + 1.5 / fps or c["in"] < -1e-6):
        raise ValueError("There is no more footage after this point.")


def _split(c, frame, fps):
    n = frame - c["start"]
    if not 0 < n < c["dur"]:
        return None
    r = copy.deepcopy(c)
    r["id"] = nid()
    r["transition"] = None
    if r["reverse"]:
        c["in"] += src_span(c, fps) - consumed(c, n / fps)
    _cut_left(r, n, fps)
    c["dur"] = n
    c["audio"]["fade_out"] = 0.0
    if c.get("text") and c["text"].get("words"):
        T = n / fps
        lw, rw = [w for w in c["text"]["words"] if w["s"] < T - 1e-3], [w for w in r["text"]["words"] if w["s"] >= -1e-3]
        for x, ws in ((c, lw), (r, rw)):
            x["text"]["words"] = ws
            x["text"]["content"] = " ".join(w["w"] for w in ws)
    return r


def _carve(p, t, a, b, fps, keep=()):
    """Clear [a, b) on a track so something can be placed there (overwrite edit)."""
    out = []
    for c in t["clips"]:
        if c["id"] in keep or end(c) <= a or c["start"] >= b:
            out.append(c)
            continue
        if c["start"] < a and end(c) > b:
            r = _split(c, b, fps)
            c["dur"] = a - c["start"]
            out += [c, r]
        elif c["start"] < a:
            _cut_right(p, c, end(c) - a, fps)
            out.append(c)
        elif end(c) > b:
            _cut_left(c, b - c["start"], fps)
            out.append(c)
    t["clips"] = out


def _ripple(s, at, n, skip=(), p=None):
    """Shift everything at or after `at` by n frames on every unlocked track; markers follow.

    With p, time that disappears is also cut out of the other tracks, so titles and B-roll stay in sync with what they covered."""
    for t in s["tracks"]:
        if t["locked"]:
            continue
        if n < 0 and p is not None and not any(c["id"] in skip for c in t["clips"]):
            _close_track(p, s, t, max(0, at + n), at)
            continue
        for c in t["clips"]:
            if c["start"] >= at and c["id"] not in skip:
                c["start"] += n
    for m in s["markers"]:
        if m["f"] >= at:
            m["f"] = max(0, m["f"] + n)


def _settle(p, s, ids):
    """Trim the end of these clips where a ripple moved their neighbour over them (sound edits that lead or trail the picture)."""
    for t in s["tracks"]:
        cs = sorted(t["clips"], key=lambda c: c["start"])
        for a, b in zip(cs, cs[1:]):
            if a["id"] in ids and end(a) > b["start"] > a["start"]:
                _cut_right(p, a, end(a) - b["start"], s["fps"])


def _num(v, lo, hi, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError(f"{what} must be a number.")
    return min(hi, max(lo, v))


# ---------------------------------------------------------------- clips
def media_clips(p, s, media, in_, dur_s, start, video=True, audio=True, **extra):
    """Build (visual, audio) clips for a media item, linked when both exist."""
    m = p["media"].get(media)
    if not m:
        raise ValueError("That media item is not in the project.")
    fps = s["fps"]
    if m["kind"] != "image":
        in_ = max(0.0, min(in_, max(0, m["duration"] - 1 / fps)))
        dur_s = min(dur_s, m["duration"] - in_)
    n = max(1, int(round(dur_s * fps + 1e-6)) if m["kind"] == "image" else int(dur_s * fps + 0.01))
    out, link = [], nid("l")
    if m["kind"] != "audio" and video:
        out.append(new_clip(m["kind"], start, n, media=media, in_=in_, name=m["name"], **extra))
    if m["has_audio"] and audio:
        out.append(new_clip("audio", start, n, media=media, in_=in_, name=m["name"], **{k: v for k, v in extra.items() if k == "ai"}))
    if len(out) == 2:
        out[0]["link"] = out[1]["link"] = link
        out[0]["audio"]["mute"] = True  # sound comes from the linked audio clip
    return out


@op
def add_media(p, media, start=0, track=None, seq=None, in_=0.0, dur=None, insert=False, video=True, audio=True):
    s = _seq(p, seq)
    m = p["media"].get(media)
    if not m:
        raise ValueError("That media item is not in the project.")
    cs = media_clips(p, s, media, in_, dur or (5.0 if m["kind"] == "image" else m["duration"] - in_), int(start), video, audio)
    if not cs:
        raise ValueError("Nothing to add: this clip has no audio." if not video else "Nothing to add.")
    tgt = _track(s, track) if track else None
    if insert:
        for t in s["tracks"]:
            if not t["locked"]:
                for c in list(t["clips"]):
                    if c["start"] < start < end(c):
                        t["clips"].append(_split(c, int(start), s["fps"]))
        _ripple(s, int(start), cs[0]["dur"])
    vis = [t for t in s["tracks"] if t["kind"] != "audio" and t["role"] != "captions"]
    aud = [t for t in s["tracks"] if t["kind"] == "audio"]
    for c in cs:
        pool = aud if c["kind"] == "audio" else vis
        if tgt and (tgt["kind"] == "audio") == (c["kind"] == "audio"):
            t = tgt
        elif tgt and tgt in vis and c["kind"] == "audio" and pool:  # V2 pairs with A2 and so on
            t = pool[min(vis.index(tgt), len(pool) - 1)]
        elif m["kind"] == "audio" and pool:
            t = next((t for t in pool if t["role"] == "music" and not t["locked"]), pool[0])
        else:
            t = next((t for t in pool if not t["locked"]), None)
        if t is None:
            raise ValueError("Add an unlocked track first.")
        _carve(p, _open(t), c["start"], end(c), s["fps"])
        t["clips"].append(c)
    return [c["id"] for c in cs]


@op
def add_clip(p, clip, track=None, seq=None):
    """Add a text, solid, adjustment, or fully specified clip."""
    s = _seq(p, seq)
    kind = clip.get("kind")
    if kind not in VISUAL | {"audio"}:
        raise ValueError("Unknown clip type.")
    base = new_clip(kind, clip.get("start", 0), clip.get("dur", int(s["fps"] * 4)))
    if kind == "text":
        base["text"] = dict(content="Title", words=[], style=dict(TEXT_STYLE))
        base["name"] = "Title"
    if kind == "solid":
        base["fill"] = "#1b2a4a"
    lnk = clip.get("link")
    c = merge(base, {k: v for k, v in clip.items() if k not in ("id", "link")})
    c["start"], c["dur"], c["link"] = int(c["start"]), int(c["dur"]), lnk
    if kind == "text":
        c["text"]["style"] = dict(TEXT_STYLE, **c["text"].get("style", {}))
    if c.get("media") and c["media"] not in p["media"]:
        raise ValueError("That media item is not in the project.")
    ok = [t for t in s["tracks"] if (t["kind"] == "audio") == (kind == "audio") and not t["locked"]]
    t = _track(s, track) if track else next((t for t in reversed(ok) if t["role"] != "captions" and not any(x["start"] < end(c) and end(x) > c["start"] for x in t["clips"])), None)
    if t is None:
        t = OPS["add_track"](p, "audio" if kind == "audio" else "video", seq=s["id"], obj=True)
    if (t["kind"] == "audio") != (kind == "audio"):
        raise ValueError("That clip type does not belong on this track.")
    _carve(p, _open(t), c["start"], end(c), s["fps"])
    t["clips"].append(c)
    return c["id"]


@op
def move(p, ids, delta=0, track_delta=0, linked=True, ripple=False):
    s, g = _group(p, ids, linked)
    delta = max(int(delta), -min(c["start"] for _, c in g))
    if ripple:  # close the hole, then open one at the destination
        a, b = min(c["start"] for _, c in g), max(end(c) for _, c in g)
        gid = {c["id"] for _, c in g}
        dest = a + delta
        for t, c in g:
            t["clips"].remove(c)
        _ripple(s, b, -(b - a))
        dest = dest - (b - a) if dest >= b else dest
        edges = sorted({0} | {c["start"] for t, _ in g for c in t["clips"]} | {end(c) for t, _ in g for c in t["clips"]})
        dest = min(edges, key=lambda e: abs(e - dest))
        _ripple(s, dest, b - a, gid)
        for t, c in g:
            c["start"] += dest - a
            t["clips"].append(c)
        return
    keep = {c["id"] for _, c in g}
    for fam in ("audio", "visual"):
        ts = [t for t in s["tracks"] if (t["kind"] == "audio") == (fam == "audio")]
        for t, c in g:
            if t not in ts:
                continue
            c["start"] += delta
            i = ts.index(t)
            j = min(len(ts) - 1, max(0, i + track_delta)) if c["id"] in ids else i
            if ts[j] is not t:
                t["clips"].remove(c)
                _open(ts[j])["clips"].append(c)
    for t in s["tracks"]:
        for c in [c for c in t["clips"] if c["id"] in keep]:
            _carve(p, t, c["start"], end(c), s["fps"], keep)


@op
def trim(p, id, edge, delta, mode="normal", linked=True):
    """edge: 'l' or 'r'. mode: normal, ripple (closes the gap) or roll (moves the cut with the neighbour)."""
    delta = int(delta)
    s, g = _group(p, [id], linked)
    fps = s["fps"]
    if edge not in ("l", "r") or mode not in ("normal", "ripple", "roll"):
        raise ValueError("Unknown trim type.")
    ref = next(c for _, c in g if c["id"] == id)
    at = ref["start"] if edge == "l" else end(ref)
    for t, c in g:
        if (c["start"] if edge == "l" else end(c)) != at and c["id"] != id:
            continue
        d = min(delta, c["dur"] - 1) if edge == "l" else max(delta, 1 - c["dur"])
        nb = next((x for x in t["clips"] if x is not c and (end(x) == c["start"] if edge == "l" else x["start"] == end(c))), None)
        if mode == "roll":
            if not nb:
                raise ValueError("A rolling edit needs two clips that touch.")
            if edge == "l":
                _cut_right(p, nb, -d, fps)
            else:
                _cut_left(nb, d, fps)
        elif mode == "normal":
            room = (max((end(x) for x in t["clips"] if x is not c and end(x) <= c["start"]), default=0) - c["start"]) if edge == "l" else \
                   (min((x["start"] for x in t["clips"] if x is not c and x["start"] >= end(c)), default=10 ** 9) - end(c))
            d = max(d, room) if edge == "l" else min(d, room)
        if edge == "l":
            _cut_left(c, d, fps)
            if mode == "ripple":
                c["start"] -= d
        else:
            _cut_right(p, c, -d, fps)
    if mode == "ripple":
        gid = {c["id"] for _, c in g}
        if edge == "l":
            _ripple(s, at + max(1, d), -d, gid, p)
        else:
            _ripple(s, at, d, gid, p)
        _settle(p, s, gid)


@op
def slip(p, id, secs):
    s, g = _group(p, [id])
    for _, c in g:
        m = clip_media(p, c)
        if m and m["kind"] != "image":
            c["in"] = max(0.0, min(c["in"] + float(secs), max(0.0, m["duration"] - src_span(c, s["fps"]))))


@op
def slide(p, id, delta):
    """Move a clip between its neighbours: the left one gets longer as the right one gets shorter."""
    s, g = _group(p, [id])
    near = lambda t, c: (next((x for x in t["clips"] if end(x) == c["start"]), None), next((x for x in t["clips"] if x["start"] == end(c)), None))
    d, sides = int(delta), {c["id"]: near(t, c) for t, c in g}
    if None in sides[id]:
        raise ValueError("A slide edit needs a touching clip on both sides.")
    for l, r in sides.values():
        d = max(1 - l["dur"] if l else d, min(d, r["dur"] - 1 if r else d))
    for t, c in g:  # linked sound moves along; it may have nothing next to it
        l, r = sides[c["id"]]
        if l:
            _cut_right(p, l, -d, s["fps"])
        if r:
            _cut_left(r, d, s["fps"])
        c["start"] = max(0, c["start"] + d)
        _carve(p, t, c["start"], end(c), s["fps"], {c["id"]})


@op
def split(p, frame, ids=None, seq=None):
    """Razor. With no ids, cuts every unlocked track at the frame."""
    s = find(p, ids[0])[0] if ids else _seq(p, seq)
    want = {c["id"] for _, c in _group(p, ids)[1]} if ids else None
    relink, made = {}, []
    for t in s["tracks"]:
        if t["locked"]:
            continue
        for c in list(t["clips"]):
            if (want is None or c["id"] in want) and c["start"] < frame < end(c):
                r = _split(c, int(frame), s["fps"])
                if r["link"]:
                    r["link"] = relink.setdefault(r["link"], nid("l"))
                t["clips"].append(r)
                made.append(r["id"])
    if not made:
        raise ValueError("There is nothing to split at the playhead.")
    return made


@op
def join(p, ids):
    """Rejoin neighbouring pieces of the same source when they are continuous."""
    s, g = _group(p, ids)
    done = 0
    for t in {id(t): t for t, _ in g}.values():
        cs = sorted([c for tt, c in g if tt is t], key=lambda c: c["start"])
        for a, b in zip(cs, cs[1:]):
            if end(a) == b["start"] and a["media"] == b["media"] and a["kind"] == b["kind"] and a["speed"] == b["speed"] and not a["reverse"] \
                    and not b["reverse"] and abs(a["in"] + src_span(a, s["fps"]) - b["in"]) < 1.5 / s["fps"]:
                b["in"], b["start"], b["dur"] = a["in"], a["start"], a["dur"] + b["dur"]
                b["transition"] = a["transition"]
                t["clips"].remove(a)
                done += 1
    if not done:
        raise ValueError("Only touching pieces of the same continuous shot can be joined.")


@op
def delete(p, ids, ripple=False, linked=True):
    s, g = _group(p, ids, linked)
    if not g:
        return
    for t, c in g:
        t["clips"].remove(c)
    if ripple:
        spans = []
        for a, b in sorted({(c["start"], end(c)) for _, c in g}):
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(b, spans[-1][1])
            else:
                spans.append([a, b])
        # Removing something that lay over the main picture must not cut time out of what is underneath it.
        main = next((t for t in s["tracks"] if t["kind"] == "video" and not t["locked"]), None)
        under = [] if main is None or any(t is main for t, _ in g) else sorted((c["start"], end(c)) for c in main["clips"])
        for a, b in reversed(spans):
            free, x = [], a
            for u, v in under:
                if v > x and u < b:
                    if u > x:
                        free.append((x, u))
                    x = v
            if x < b:
                free.append((x, b))
            for u, v in reversed(free):
                _close(p, s, u, v)


def _close_track(p, s, t, a, b):
    if t["role"] == "music":  # a continuous music bed is shortened at its end instead of being chopped
        for c in list(t["clips"]):
            if c["start"] <= a and end(c) >= b and c["dur"] > b - a:
                c["dur"] -= b - a
            elif c["start"] >= b:
                c["start"] -= b - a
            elif c["start"] < b and end(c) > a:
                _carve(p, t, a, b, s["fps"])
                for x in t["clips"]:
                    if x["start"] >= b:
                        x["start"] -= b - a
                break
        return
    _carve(p, t, a, b, s["fps"])
    for c in t["clips"]:
        if c["start"] >= b:
            c["start"] -= b - a


def _close(p, s, a, b):
    """Close a range on all unlocked tracks. Clips still inside are trimmed so sync is kept."""
    for t in s["tracks"]:
        if not t["locked"]:
            _close_track(p, s, t, a, b)
    s["markers"] = [dict(m, f=m["f"] - (b - a) if m["f"] >= b else m["f"]) for m in s["markers"] if not a <= m["f"] < b]


@op
def remove_range(p, a, b, seq=None, ripple=True):
    s = _seq(p, seq)
    a, b = int(a), int(b)
    if b <= a:
        raise ValueError("The range is empty.")
    if ripple:
        _close(p, s, a, b)
    else:
        for t in s["tracks"]:
            if not t["locked"]:
                _carve(p, t, a, b, s["fps"])


@op
def remove_ranges(p, ranges, seq=None):
    for a, b in sorted(ranges, reverse=True):
        if b > a:
            remove_range(p, a, b, seq)


@op
def duplicate(p, ids):
    s, g = _group(p, ids)
    b = max(end(c) for _, c in g)
    a = min(c["start"] for _, c in g)
    links, out = {}, []
    for t, c in g:
        n = copy.deepcopy(c)
        n["id"], n["start"] = nid(), c["start"] + b - a
        if n["link"]:
            n["link"] = links.setdefault(n["link"], nid("l"))
        _carve(p, t, n["start"], end(n), s["fps"])
        t["clips"].append(n)
        out.append(n["id"])
    return out


@op
def paste(p, items, at, seq=None):
    """items: [{track, clip}] as copied from a timeline."""
    s = _seq(p, seq)
    if not items:
        raise ValueError("The clipboard is empty.")
    a, links, out = min(i["clip"]["start"] for i in items), {}, []
    for i in items:
        c = copy.deepcopy(i["clip"])
        same = [t for t in s["tracks"] if (t["kind"] == "audio") == (c["kind"] == "audio")]
        t = next((t for t in same if t["id"] == i.get("track")), same[0] if same else None)
        if not t or (c.get("media") and c["media"] not in p["media"]):
            raise ValueError("The copied clip does not fit this sequence.")
        c["id"], c["start"] = nid(), int(at) + c["start"] - a
        if c["link"]:
            c["link"] = links.setdefault(c["link"], nid("l"))
        _carve(p, _open(t), c["start"], end(c), s["fps"])
        t["clips"].append(c)
        out.append(c["id"])
    return out


ATTRS = ("transform", "effects", "color", "audio", "masks", "blend", "kf")


@op
def paste_attributes(p, source, ids, attrs=ATTRS):
    src = source if isinstance(source, dict) else find(p, source)[2]
    for i in ids:
        c = find(p, i)[2]
        for a in attrs:
            if a in ATTRS and a in src and not (a in ("effects", "color", "masks", "transform") and c["kind"] == "audio"):
                c[a] = copy.deepcopy(src[a])
        for e in c["effects"]:
            e["id"] = nid("e")


# ---------------------------------------------------------------- properties
EDITABLE = {"transform", "audio", "color", "text", "blend", "name", "enabled", "reverse", "interp", "fill", "masks", "ai", "freeze"}


def merge(a, b):
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else copy.deepcopy(v)
    return out


@op
def update(p, ids, patch):
    bad = set(patch) - EDITABLE
    if bad:
        raise ValueError(f"Property {bad.pop()} cannot be set directly.")
    tr = patch.get("transform", {})
    lim = dict(x=(-5, 5), y=(-5, 5), scale=(0.01, 20), sx=(0.01, 20), sy=(0.01, 20), rot=(-3600, 3600), opacity=(0, 1))
    for k, v in tr.items():
        if k not in TRANSFORM:
            raise ValueError(f"Unknown transform property {k}")
        if k in lim:
            tr[k] = _num(v, *lim[k], k)
    if "blend" in patch and patch["blend"] not in BLENDS:
        raise ValueError("Unknown blend mode.")
    au = patch.get("audio", {})
    for k, (lo, hi) in dict(gain=(-60, 24), pan=(-1, 1), fade_in=(0, 60), fade_out=(0, 60), pitch=(-12, 12)).items():
        if k in au:
            au[k] = _num(au[k], lo, hi, k)
    for i in ids:
        s, t, c = find(p, i)
        _open(t)
        old = c["color"]
        n = merge(c, patch)
        if "color" in patch:  # nulls remove a control
            n["color"] = {k: v for k, v in merge(old, patch["color"]).items() if v is not None}
            if patch["color"] == {}:
                n["color"] = {}
        c.clear()
        c.update(n)


BLENDS = ["normal", "multiply", "screen", "overlay", "soft_light", "hard_light", "add", "subtract", "difference", "darken", "lighten", "color_dodge", "color_burn"]


@op
def set_speed(p, ids, speed=None, curve=None, ripple=True, keep_duration=False):
    """Constant speed, or a ramp given as [{t: 0..1 of clip, v: speed, ease}]."""
    s, g = _group(p, ids)
    fps, seen = s["fps"], set()
    for t, c in g:
        if c["kind"] not in ("video", "audio", "sequence", "multicam"):
            continue
        span, old_end = src_span(c, fps), end(c)
        if curve:
            c["speed"] = 1.0
            mean = np.mean([max(0.05, kf_value(curve, x, 1.0)) for x in np.linspace(0, 1, 400)])
            d = span / mean
            c["kf"]["speed"] = [dict(t=k["t"] * d, v=_num(k["v"], 0.05, 16, "Speed"), ease=k.get("ease", "inout")) for k in curve]
        else:
            c["kf"].pop("speed", None)
            c["speed"] = _num(speed, 0.05, 16, "Speed")
            d = span / c["speed"]
        if not keep_duration:
            n = max(1, round(d * fps))
            c["dur"] = n
            grow = end(c) - old_end
            if grow and (old_end not in seen):
                seen.add(old_end)
                gid = {x["id"] for _, x in g}
                if ripple:
                    if c["id"] in ids or not any(x["id"] in ids and x["link"] == c["link"] for _, x in g):
                        _ripple(s, old_end, grow, gid, p)
                elif grow > 0:
                    _carve(p, t, old_end, end(c), fps, gid)
    _settle(p, s, {x["id"] for _, x in g})


@op
def freeze_frame(p, id, frame, dur=None):
    """Insert a held frame at the playhead."""
    s, t, c = find(p, id)
    if c["kind"] not in ("video", "multicam") or not c["start"] <= frame < end(c):
        raise ValueError("Place the playhead over a video clip first.")
    n = int(dur or s["fps"] * 2)
    src = src_time(c, frame - c["start"], s["fps"])
    if frame > c["start"]:
        split(p, frame, [id])
    _ripple(s, frame, n)
    f = copy.deepcopy(c)
    f.update(id=nid(), start=int(frame), dur=n, freeze=True, link=None, transition=None, kf={})
    f["in"] = src
    f["audio"]["mute"] = True
    t["clips"].append(f)
    return f["id"]


@op
def set_kf(p, id, prop, t, v, ease="inout", bez=None, effect=None):
    s, tr, c = find(p, id)
    _open(tr)
    if ease not in ("linear", "in", "out", "inout", "hold", "bezier"):
        raise ValueError("Unknown easing.")
    if bez is not None:
        bez = [_num(bez[0], 0, 1, "Curve"), _num(bez[1], -2, 3, "Curve"), _num(bez[2], 0, 1, "Curve"), _num(bez[3], -2, 3, "Curve")]
    store = c["kf"] if not effect else next(e for e in c["effects"] if e["id"] == effect).setdefault("kf", {})
    if not effect and prop not in ("x", "y", "scale", "sx", "sy", "rot", "opacity", "gain", "pan"):
        raise ValueError(f"{prop} cannot be animated.")
    t = _num(t, 0, c["dur"] / s["fps"], "Time")
    l = [k for k in store.get(prop, []) if abs(k["t"] - t) > 0.5 / s["fps"]]
    l.append(dict(t=round(t, 5), v=_num(v, -1e5, 1e5, "Value"), ease=ease, **({"bez": bez} if bez else {})))
    store[prop] = sorted(l, key=lambda k: k["t"])


@op
def del_kf(p, id, prop, t=None, effect=None):
    s, _, c = find(p, id)
    store = c["kf"] if not effect else next(e for e in c["effects"] if e["id"] == effect).setdefault("kf", {})
    l = [] if t is None else [k for k in store.get(prop, []) if abs(k["t"] - t) > 0.5 / s["fps"]]
    if l:
        store[prop] = l
    else:
        store.pop(prop, None)


@op
def add_effect(p, ids, type, params=None, index=None):
    from .effects import REGISTRY
    if type not in REGISTRY:
        raise ValueError(f"Unknown effect: {type}")
    out = []
    for i in ids:
        s, t, c = find(p, i)
        if c["kind"] == "audio":
            continue
        e = dict(id=nid("e"), type=type, enabled=True, params=REGISTRY[type].clean(params or {}), kf={})
        c["effects"].insert(len(c["effects"]) if index is None else index, e)
        out.append(e["id"])
    return out


@op
def update_effect(p, id, effect, params=None, enabled=None, index=None):
    from .effects import REGISTRY
    c = find(p, id)[2]
    e = next((e for e in c["effects"] if e["id"] == effect), None)
    if not e:
        raise ValueError("That effect no longer exists.")
    if params:
        e["params"] = REGISTRY[e["type"]].clean(dict(e["params"], **params))
    if enabled is not None:
        e["enabled"] = bool(enabled)
    if index is not None:
        c["effects"].remove(e)
        c["effects"].insert(int(index), e)


@op
def remove_effect(p, id, effect):
    c = find(p, id)[2]
    c["effects"] = [e for e in c["effects"] if e["id"] != effect]


@op
def set_transition(p, id, transition):
    """Transition into this clip from the clip before it (or from black), or null to remove."""
    from .transitions import REGISTRY as TR, DEFAULTS as TD
    s, t, c = find(p, id)
    if transition is None:
        c["transition"] = None
        return
    if transition.get("type") not in TR:
        raise ValueError("Unknown transition.")
    x = dict(TD, **{k: v for k, v in transition.items() if k in ("type", "dur", "dir", "ease", "intensity")})
    x["dur"] = int(max(2, min(x["dur"], c["dur"])))
    c["transition"] = x


@op
def link(p, ids, on=True):
    s, g = _group(p, ids, linked=not on)
    l = nid("l") if on else None
    for _, c in g:
        c["link"] = l


# ---------------------------------------------------------------- tracks, markers, sequences
@op
def add_track(p, kind="video", seq=None, name=None, role="", obj=False):
    if kind not in ("video", "audio", "text"):
        raise ValueError("Unknown track type.")
    s = _seq(p, seq)
    n = sum(t["kind"] == kind for t in s["tracks"]) + 1
    t = new_track(kind, name or f"{dict(video='V', audio='A', text='T')[kind]}{n}", role=role)
    vis = [i for i, x in enumerate(s["tracks"]) if x["kind"] != "audio"]
    s["tracks"].insert(len(s["tracks"]) if kind == "audio" else (vis[-1] + 1 if vis else 0), t)
    return t if obj else t["id"]


@op
def update_track(p, id, patch, seq=None):
    t = _track(_seq(p, seq), id)
    ok = {"name": str, "locked": bool, "hidden": bool, "muted": bool, "solo": bool, "duck": bool, "volume": (int, float), "pan": (int, float), "role": str}
    for k, v in patch.items():
        if k not in ok or not isinstance(v, ok[k]):
            raise ValueError(f"Cannot set track property {k}")
        t[k] = _num(v, -60, 12, k) if k == "volume" else _num(v, -1, 1, k) if k == "pan" else v


@op
def remove_track(p, id, seq=None):
    s = _seq(p, seq)
    t = _open(_track(s, id))
    if sum(x["kind"] == t["kind"] for x in s["tracks"]) <= 1 and t["kind"] != "text":
        raise ValueError("A sequence needs at least one video and one audio track.")
    s["tracks"].remove(t)


@op
def move_track(p, id, delta, seq=None):
    s = _seq(p, seq)
    t = _track(s, id)
    i = s["tracks"].index(t)
    j = i + delta
    if 0 <= j < len(s["tracks"]) and (s["tracks"][j]["kind"] == "audio") == (t["kind"] == "audio"):
        s["tracks"].insert(j, s["tracks"].pop(i))


@op
def add_marker(p, f, name="", color="#3d8bff", seq=None):
    m = dict(id=nid("m"), f=max(0, int(f)), name=str(name)[:200], color=color)
    _seq(p, seq)["markers"].append(m)
    return m["id"]


@op
def update_marker(p, id, name=None, f=None, remove=False, seq=None):
    s = _seq(p, seq)
    if remove:
        s["markers"] = [m for m in s["markers"] if m["id"] != id]
        return
    for m in s["markers"]:
        if m["id"] == id:
            if name is not None:
                m["name"] = str(name)[:200]
            if f is not None:
                m["f"] = max(0, int(f))


@op
def update_sequence(p, patch, seq=None):
    s = _seq(p, seq)
    for k in patch:
        if k not in ("name", "width", "height", "fps", "bg", "mark_in", "mark_out", "master", "duck_db", "info"):
            raise ValueError(f"Cannot set sequence property {k}")
    if "fps" in patch and patch["fps"] != s["fps"]:
        r = _num(patch["fps"], 1, 120, "Frame rate") / s["fps"]
        for t in s["tracks"]:
            for c in t["clips"]:
                a, b = round(c["start"] * r), round(end(c) * r)
                c["start"], c["dur"] = a, max(1, b - a)
                if c["transition"]:
                    c["transition"]["dur"] = max(2, round(c["transition"]["dur"] * r))
        for m in s["markers"]:
            m["f"] = round(m["f"] * r)
        for k in ("mark_in", "mark_out"):
            if s[k] is not None:
                s[k] = round(s[k] * r)
    for k in ("width", "height"):
        if k in patch:
            patch[k] = int(_num(patch[k], 16, 8192, k)) // 2 * 2
    s.update(patch)


@op
def add_sequence(p, sequence=None, name="New sequence", width=1920, height=1080, fps=30, activate=True):
    s = copy.deepcopy(sequence) if sequence else new_sequence(name, int(width) // 2 * 2, int(height) // 2 * 2, fps)
    if s["id"] in p["sequences"]:
        s["id"] = nid("s")
    p["sequences"][s["id"]] = s
    p["order"].append(s["id"])
    if activate:
        p["active"] = s["id"]
    return s["id"]


@op
def duplicate_sequence(p, seq):
    s = copy.deepcopy(_seq(p, seq))
    s["id"], s["name"] = nid("s"), s["name"] + " copy"
    links = {}
    for t in s["tracks"]:
        t["id"] = nid("t")
        for c in t["clips"]:
            c["id"] = nid()
            if c["link"]:
                c["link"] = links.setdefault(c["link"], nid("l"))
    return add_sequence(p, s)


@op
def remove_sequence(p, seq):
    if len(p["sequences"]) == 1:
        raise ValueError("A project needs at least one sequence.")
    for s in p["sequences"].values():
        if s["id"] != seq and any(c.get("seq") == seq for t in s["tracks"] for c in t["clips"]):
            raise ValueError(f"This sequence is used inside \"{s['name']}\".")
    del p["sequences"][seq]
    p["order"].remove(seq)
    if p["active"] == seq:
        p["active"] = p["order"][0]


@op
def activate(p, seq):
    p["active"] = _seq(p, seq)["id"]


@op
def replace_sequence(p, seq, sequence):
    """Swap a sequence's whole contents (used by the AI director; undo restores the old one)."""
    s = _seq(p, seq)
    n = copy.deepcopy(sequence)
    n["id"] = s["id"]
    p["sequences"][s["id"]] = n


@op
def compound(p, ids, name="Compound clip"):
    s, g = _group(p, ids)
    a, b = min(c["start"] for _, c in g), max(end(c) for _, c in g)
    n = new_sequence(name, s["width"], s["height"], s["fps"])
    n["tracks"] = []
    for t in s["tracks"]:
        cs = [c for tt, c in g if tt is t]
        if cs:
            nt = dict(copy.deepcopy({k: v for k, v in t.items() if k != "clips"}), id=nid("t"), clips=[])
            for c in cs:
                t["clips"].remove(c)
                nt["clips"].append(dict(c, start=c["start"] - a))
            n["tracks"].append(nt)
    for k, nm in (("video", "V1"), ("audio", "A1")):
        if not any((t["kind"] == "audio") == (k == "audio") for t in n["tracks"]):
            n["tracks"].append(new_track(k, nm))
    p["sequences"][n["id"]] = n
    p["order"].append(n["id"])
    vis = [t for t, c in g if t["kind"] != "audio"]
    t = vis[0] if vis else next(t for t in s["tracks"] if t["kind"] != "audio")
    c = new_clip("sequence", a, b - a, seq=n["id"], name=name)
    _carve(p, _open(t), a, b, s["fps"])
    t["clips"].append(c)
    return c["id"]


@op
def uncompound(p, id):
    s, t, c = find(p, id)
    if c["kind"] != "sequence":
        raise ValueError("This is not a compound clip.")
    n = p["sequences"][c["seq"]]
    t["clips"].remove(c)
    off = round(c["in"] * n["fps"])
    for kind in ("visual", "audio"):
        src = [x for x in n["tracks"] if (x["kind"] == "audio") == (kind == "audio") and x["clips"]]
        dst = [x for x in s["tracks"] if (x["kind"] == "audio") == (kind == "audio")]
        base = dst.index(t) if kind == "visual" else 0
        for i, st in enumerate(src):
            while base + i >= len(dst):
                dst.append(add_track(p, "audio" if kind == "audio" else "video", seq=s["id"], obj=True))
            d = dst[base + i]
            for x in copy.deepcopy(st["clips"]):
                x["id"], x["start"] = nid(), x["start"] - off + c["start"]
                if x["start"] < c["start"] or end(x) > end(c):
                    continue
                _carve(p, d, x["start"], end(x), s["fps"])
                d["clips"].append(x)


@op
def create_multicam(p, angles, start=0, seq=None, dur=None, audio_angle=0):
    """angles: [{media, offset}] with offset = seconds into that recording at the shared start."""
    s = _seq(p, seq)
    if len(angles) < 2:
        raise ValueError("Multicam needs at least two recordings.")
    ms = [p["media"][a["media"]] for a in angles]
    n = int((dur or min(m["duration"] - a["offset"] for m, a in zip(ms, angles))) * s["fps"])
    if n < 1:
        raise ValueError("These recordings do not overlap.")
    vis = [i for i, m in enumerate(ms) if m["kind"] == "video"]
    c = new_clip("multicam", start, n, name="Multicam", angles=[dict(media=a["media"], offset=float(a["offset"])) for a in angles], angle=vis[0], link=nid("l"))
    c["audio"]["mute"] = True
    v = next(t for t in s["tracks"] if t["kind"] == "video" and not t["locked"])
    _carve(p, v, start, start + n, s["fps"])
    v["clips"].append(c)
    m = ms[audio_angle]
    if m["has_audio"]:
        a = new_clip("audio", start, n, media=m["id"], in_=float(angles[audio_angle]["offset"]), name=m["name"], link=c["link"])
        t = next(t for t in s["tracks"] if t["kind"] == "audio" and not t["locked"])
        _carve(p, t, start, start + n, s["fps"])
        t["clips"].append(a)
    return c["id"]


@op
def switch_angle(p, id, angle, frame=None):
    s, t, c = find(p, id)
    if c["kind"] != "multicam" or not 0 <= angle < len(c["angles"]) or p["media"][c["angles"][angle]["media"]]["kind"] != "video":
        raise ValueError("That camera angle does not exist.")
    if frame is not None and c["start"] < frame < end(c):
        lk, c["link"] = c["link"], None  # cut only the picture; the shared sound keeps running
        r = _split(c, int(frame), s["fps"])
        c["link"] = lk
        t["clips"].append(r)
        c = r
    c["angle"] = int(angle)
    return c["id"]


# ---------------------------------------------------------------- media pool
@op
def add_media_item(p, item):
    p["media"][item["id"]] = item
    return item["id"]


@op
def update_media(p, id, patch):
    m = p["media"].get(id)
    if not m:
        raise ValueError("That media item is not in the project.")
    for k, v in patch.items():
        if k not in ("name", "consent", "private", "space", "favourite", "bin", "notes", "interviewee", "path", "role"):
            raise ValueError(f"Cannot set media property {k}")
        if k == "consent" and v not in ("", "approved", "pending", "denied"):
            raise ValueError("Unknown consent status.")
        m[k] = v


@op
def remove_media(p, ids):
    used = {c.get("media") for s in p["sequences"].values() for t in s["tracks"] for c in t["clips"]} | \
           {a["media"] for s in p["sequences"].values() for t in s["tracks"] for c in t["clips"] for a in c.get("angles", [])}
    for i in ids:
        if i in used:
            raise ValueError(f"\"{p['media'][i]['name']}\" is used in a timeline. Remove it there first.")
        p["media"].pop(i, None)


@op
def mark_clip(p, key, mark):
    """key: media:start of an analysed candidate. mark: favourite, reject, lock, priority or null."""
    if mark not in (None, "favourite", "reject", "lock", "priority"):
        raise ValueError("Unknown mark.")
    p["clip_marks"].pop(key, None)
    if mark:
        p["clip_marks"][key] = mark


@op
def set_project(p, name=None, brief=None, notes=None):
    if name is not None:
        p["name"] = str(name)[:120] or p["name"]
    if brief is not None:
        p["brief"] = brief
    if notes is not None:
        p["notes"] = notes


@op
def set_captions(p, clips, seq=None):
    """Replace the captions track."""
    s = _seq(p, seq)
    t = next((t for t in s["tracks"] if t["role"] == "captions"), None) or add_track(p, "text", seq=s["id"], name="Captions", role="captions", obj=True)
    _open(t)["clips"] = []
    for c in clips:
        b = new_clip("text", c["start"], c["dur"], name="Caption", text=dict(content=c["text"]["content"], words=c["text"].get("words", []),
                     style=dict(TEXT_STYLE, **c["text"].get("style", {}))), transform=dict(copy.deepcopy(TRANSFORM), **c.get("transform", {})))
        _carve(p, t, b["start"], end(b), s["fps"])
        t["clips"].append(b)


@op
def style_captions(p, style, y=None, seq=None):
    for t in _seq(p, seq)["tracks"]:
        if t["role"] == "captions":
            for c in t["clips"]:
                c["text"]["style"] = dict(TEXT_STYLE, **style)
                if y is not None:
                    c["transform"]["y"] = y


@op
def splice(p, seq, a, b, clips, length, captions=None):
    """Replace [a, b) with new clips of another length; everything after moves along in sync."""
    s = _seq(p, seq)
    _close(p, s, int(a), int(b))
    music = [t for t in s["tracks"] if t["role"] == "music"]
    for t in s["tracks"]:
        if t in music:
            for c in t["clips"][-1:]:  # stretch the bed over the new length where the source allows it
                m = clip_media(p, c)
                room = int((m["duration"] - c["in"] - src_span(c, s["fps"])) * s["fps"]) if m else 0
                c["dur"] += max(0, min(room, int(length)))
            continue
        for c in list(t["clips"]):
            if c["start"] < a < end(c):
                t["clips"].append(_split(c, int(a), s["fps"]))
        for c in t["clips"]:
            if c["start"] >= a:
                c["start"] += int(length)
    for m in s["markers"]:
        if m["f"] >= a:
            m["f"] += int(length)
    roles = {t["role"]: t for t in reversed(s["tracks"]) if t["role"]}
    for role, c in clips:
        t = roles.get(role)
        if t is None:
            t = roles[role] = add_track(p, "audio" if c["kind"] == "audio" else "video", seq=s["id"], role=role, obj=True)
        c = dict(copy.deepcopy(c), start=c["start"] + int(a))
        _carve(p, t, c["start"], end(c), s["fps"])
        t["clips"].append(c)
    if s["info"].get("sections"):
        from .director import sections
        for t in s["tracks"]:
            t["clips"].sort(key=lambda c: c["start"])
        s["info"]["sections"] = sections(s)
