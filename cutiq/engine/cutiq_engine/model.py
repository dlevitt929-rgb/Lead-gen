"""Project document. Timeline positions are integer frames at the sequence rate; source positions are seconds."""
from __future__ import annotations
import copy, math, uuid
import numpy as np

VERSION = 1
nid = lambda p="c": p + uuid.uuid4().hex[:10]
VISUAL = {"video", "image", "text", "adjustment", "sequence", "solid", "multicam"}
AUDIBLE = {"audio", "video", "sequence", "multicam"}
TRANSFORM = dict(x=0.0, y=0.0, scale=1.0, sx=1.0, sy=1.0, rot=0.0, opacity=1.0, crop=[0, 0, 0, 0], flip_h=False, flip_v=False, fit="contain",
                 persp=[0, 0, 0, 0, 0, 0, 0, 0], anchor=[0.5, 0.5])
AUDIO = dict(gain=0.0, pan=0.0, fade_in=0.0, fade_out=0.0, mute=False, pitch=0.0, fx={})
TEXT_STYLE = dict(font="Inter-800", size=64, color="#ffffff", align="center", bold=False, outline=0, outline_color="#000000", shadow=0.5,
                  bg="", bg_opacity=0.7, bg_radius=14, highlight="", uppercase=False, spacing=0, line=1.15, anim="none", anim_dur=0.35,
                  karaoke="none", max_width=0.82)
STYLES = ["cinematic", "documentary", "emotional", "travel", "tiktok", "reels", "shorts", "youtube", "podcast", "street_interview", "fitness",
          "nightlife", "luxury", "funny", "educational", "business", "high_energy", "minimalist"]


def new_track(kind: str, name: str, **k) -> dict:
    return dict(dict(id=nid("t"), kind=kind, name=name, locked=False, hidden=False, muted=False, solo=False, volume=0.0, pan=0.0, role="",
                     duck=False, clips=[]), **k)


def new_sequence(name="Main edit", w=1920, h=1080, fps=30.0) -> dict:
    return dict(id=nid("s"), name=name, width=w, height=h, fps=fps, bg="#000000", markers=[], mark_in=None, mark_out=None, master=0.0,
                duck_db=-12.0, info={}, tracks=[
                    new_track("video", "V1", role="main"), new_track("video", "V2", role="broll"), new_track("text", "Captions", role="captions"),
                    new_track("audio", "A1", role="dialogue"), new_track("audio", "A2", role="sfx"), new_track("audio", "Music", role="music", duck=True)])


def new_project(name="Untitled project", w=1920, h=1080, fps=30.0) -> dict:
    s = new_sequence("Main edit", w, h, fps)
    return dict(version=VERSION, id=nid("p"), name=name, created=0, modified=0, media={}, bins=[], sequences={s["id"]: s}, order=[s["id"]],
                active=s["id"], clip_marks={}, brief={}, notes="")


def new_clip(kind: str, start: int, dur: int, **k) -> dict:
    c = dict(id=nid(), kind=kind, start=int(start), dur=max(1, int(dur)), media=None, speed=1.0, reverse=False, freeze=False, interp="none", link=None,
             name="", enabled=True, blend="normal", transform=copy.deepcopy(TRANSFORM), kf={}, effects=[], masks=[], color={},
             audio=copy.deepcopy(AUDIO), transition=None, ai=None)
    c["in"] = 0.0
    for a, b in k.items():
        c[{"in_": "in"}.get(a, a)] = b
    return c


# ---------------------------------------------------------------- lookups
def find(p: dict, cid: str):
    for s in p["sequences"].values():
        for t in s["tracks"]:
            for c in t["clips"]:
                if c["id"] == cid:
                    return s, t, c
    raise KeyError(f"Clip {cid} no longer exists.")


def seq_len(s: dict) -> int:
    return max((c["start"] + c["dur"] for t in s["tracks"] for c in t["clips"]), default=0)


def end(c: dict) -> int:
    return c["start"] + c["dur"]


# ---------------------------------------------------------------- keyframes
def ease(u: float, kind="linear", bez=None) -> float:
    u = min(1.0, max(0.0, u))
    if kind == "hold":
        return 0.0
    if kind == "bezier" and bez:
        x1, y1, x2, y2 = bez
        lo, hi = 0.0, 1.0
        for _ in range(22):  # x(s) is monotone for x1, x2 in [0, 1], so bisection always converges
            m = (lo + hi) / 2
            x = 3 * (1 - m) ** 2 * m * x1 + 3 * (1 - m) * m * m * x2 + m ** 3
            lo, hi = (m, hi) if x < u else (lo, m)
        return 3 * (1 - lo) ** 2 * lo * y1 + 3 * (1 - lo) * lo * lo * y2 + lo ** 3
    if kind == "in":
        return u ** 3
    if kind == "out":
        return 1 - (1 - u) ** 3
    if kind == "inout":
        return 4 * u ** 3 if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2
    return u


def kf_value(kfs: list, t: float, default):
    """kfs: sorted [{t, v, ease, bez}]; easing belongs to the segment that starts at a keyframe."""
    if not kfs:
        return default
    if t <= kfs[0]["t"]:
        return kfs[0]["v"]
    for a, b in zip(kfs, kfs[1:]):
        if t < b["t"]:
            u = ease((t - a["t"]) / max(1e-6, b["t"] - a["t"]), a.get("ease", "linear"), a.get("bez"))
            return a["v"] + (b["v"] - a["v"]) * u
    return kfs[-1]["v"]


# ---------------------------------------------------------------- time mapping
def _ramp(c: dict, t: float) -> float:
    kfs = c["kf"]["speed"]
    if t <= 0:
        return 0.0
    n = max(2, int(t * 60) + 1)
    ts = np.linspace(0, t, n)
    v = np.array([max(0.05, kf_value(kfs, x, 1.0)) for x in ts])
    return float(np.trapezoid(v, ts))


def consumed(c: dict, t: float) -> float:
    """Seconds of source used after t seconds of clip time."""
    if c.get("freeze"):
        return 0.0
    if c["kf"].get("speed"):
        return _ramp(c, t)
    return t * c["speed"]


def src_span(c: dict, fps: float) -> float:
    return consumed(c, c["dur"] / fps)


def src_time(c: dict, frame: float, fps: float) -> float:
    """Source time shown at a clip-local frame. Handles may lie outside the clip during transitions."""
    t = frame / fps
    off = consumed(c, t) if t >= 0 else t * c["speed"]
    if c.get("reverse") and not c.get("freeze"):
        return c["in"] + max(0.0, src_span(c, fps) - off - 1 / fps * c["speed"])
    return c["in"] + off


def clip_media(p: dict, c: dict) -> dict | None:
    if c["kind"] == "multicam":
        return p["media"].get(c["angles"][c["angle"]]["media"])
    return p["media"].get(c.get("media"))


def speech_words(tr: dict | None) -> list:
    return [w for s in (tr or {}).get("segments", []) for w in s["words"]]


# ---------------------------------------------------------------- integrity
def check(p: dict):
    """Invariants every edit must preserve. Raises ValueError, in which case the edit is discarded."""
    for s in p["sequences"].values():
        if not (16 <= s["width"] <= 8192 and 16 <= s["height"] <= 8192 and 1 <= s["fps"] <= 120):
            raise ValueError("Sequence size must be 16-8192 pixels and 1-120 fps.")
        for t in s["tracks"]:
            t["clips"].sort(key=lambda c: c["start"])
            last = 0
            for c in t["clips"]:
                if c["dur"] < 1 or c["start"] < 0 or not math.isfinite(c["in"]):
                    raise ValueError("That edit would produce an invalid clip.")
                if c["start"] < last:
                    raise ValueError("That edit would overlap another clip on the same track.")
                last = end(c)
                if c["kind"] == "sequence" and c.get("seq") not in p["sequences"]:
                    raise ValueError("Nested sequence is missing.")
        _cycle(p, s["id"], ())


def _cycle(p, sid, seen):
    if sid in seen:
        raise ValueError("A sequence cannot contain itself.")
    for t in p["sequences"][sid]["tracks"]:
        for c in t["clips"]:
            if c["kind"] == "sequence":
                _cycle(p, c["seq"], seen + (sid,))
