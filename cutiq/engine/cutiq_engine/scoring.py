"""Turns measurements into candidate clips scored 0-100, with weights that depend on the editing style."""
from __future__ import annotations
import re
from collections import Counter
import numpy as np
from . import analyze as AN, models

W = lambda **k: k
CATS = dict(sharpness="Sharpness & focus", exposure="Exposure & light", stability="Stability", framing="Framing", movement="Movement", clarity="Speech clarity",
            clean="Clean sound", hook="Opening strength", meaning="Meaningful content", humour="Humour & laughter", reaction="Visible reaction", action="Action",
            relevance="Relevance to your brief", complete="Complete thought", delivery="Vocal delivery")
BASE = W(sharpness=1, exposure=1, stability=1, framing=1, movement=0.5, clarity=1, clean=0.7, hook=1, meaning=1, humour=0.5, reaction=0.5, action=0.4, relevance=1.5, complete=1.2, delivery=0.7)
STYLE_WEIGHTS = {
    "cinematic": W(sharpness=2, exposure=2, stability=2, framing=2, movement=1), "documentary": W(meaning=3, complete=2.5, clarity=1.6, hook=1, sharpness=0.6, movement=0.1, humour=0.4, action=0.1, relevance=2),
    "emotional": W(meaning=3, delivery=1.6, complete=2, clarity=1.3, humour=0.2, action=0.1), "travel": W(sharpness=1.8, exposure=1.8, movement=2, framing=1.5, stability=1.4, meaning=0.4, complete=0.4),
    "tiktok": W(hook=3, humour=1.2, action=1.2, reaction=1.2, delivery=1.2), "reels": W(hook=2.8, sharpness=1.3, humour=1, action=1.1, reaction=1.1), "shorts": W(hook=3, meaning=1.3, humour=1, action=1.1),
    "youtube": W(hook=1.5, meaning=1.6, complete=1.6, clarity=1.4), "podcast": W(meaning=2.4, complete=2, clarity=1.8, humour=1.2, hook=1.8, sharpness=0.4, movement=0),
    "street_interview": W(meaning=2, humour=1.4, reaction=1.4, complete=1.8, hook=1.5, clean=0.5), "fitness": W(action=3, movement=2.4, sharpness=1.2, meaning=0.4), "nightlife": W(movement=2.4, action=1.6, exposure=0.4, reaction=1, clean=0.1),
    "luxury": W(sharpness=2, stability=2.2, exposure=2, framing=2, movement=0.6), "funny": W(humour=4, reaction=2.5, hook=1.4), "educational": W(meaning=2, complete=2.4, clarity=2.2, relevance=2.2),
    "business": W(clarity=2, sharpness=1.5, stability=1.5, hook=1.6, complete=1.6), "high_energy": W(movement=2.8, action=2.6, hook=1.4, meaning=0.4), "minimalist": W(stability=2, framing=2, exposure=1.6, movement=0.2),
}
CONCEPTS = {
    "loneliness": "lonely alone loneliness isolated isolation nobody friendless disconnected solitude lonesome abandoned", "family": "family mother father mom mum dad parents sister brother son daughter grandmother gogo granny kids children wife husband",
    "friendship": "friend friends friendship mates buddy chommie bra", "love": "love loved relationship partner marriage married heartbreak dating romance", "loss": "lost loss died death passed funeral grief grieving buried mourning",
    "hope": "hope hopeful better future dream dreams believe faith tomorrow", "work": "work job career boss office unemployed employment business money salary hustle", "struggle": "struggle struggled hard difficult tough pain hurt suffering fight battle",
    "healing": "heal healing recovery recover therapy therapist counselling support talk talking help helped", "fear": "afraid fear scared worry worried anxious nervous terrified", "happiness": "happy happiness joy smile laugh grateful gratitude thankful blessed",
    "identity": "myself identity who person culture language proud belong belonging", "community": "community people neighbours township street together ubuntu society", "faith": "god church pray prayer faith spiritual religion lord",
    "childhood": "child childhood grew growing young school boy girl teacher", "home": "home house moved city village town place", "health": "health sick hospital doctor illness body sleep", "change": "change changed changing different learned realised realized lesson grow",
    "travel": "travel trip journey flight beach mountain adventure explore", "food": "food eat cooking braai dinner lunch restaurant hungry", "sport": "sport football soccer rugby cricket running gym training team match",
}
CONCEPT_WORDS = {k: set(v.split()) for k, v in CONCEPTS.items()}
EXPERIENCE = set("felt feel remember realised realized learned lost loved afraid alone hope dream changed believe never always moment life heart struggle survived family mother father died born forgive truth proud grateful broke cried honest "
                 "understand mattered matter story lonely pain healing helped saved decided promise".split())
HOOKY = set("never nobody everyone secret truth worst best biggest wrong mistake crazy insane unbelievable suddenly shocked imagine why how stop first only died lost almost changed honest actually".split())
FUNNY = set("funny hilarious joke laughing laughed lol ridiculous crazy silly weird awkward haha hahaha".split())
CONTEXT_START = set("and but so because or then he she they it that this those these which also like yeah yes no well anyway".split())
HEDGE = set("um uh like basically actually literally whatever stuff thing things kinda sorta".split())
ENDING = set("hope learned lesson advice believe future tomorrow today end finally always remember thank grateful message forward peace better together matter important".split())
INTRO = set("name i'm from born grew grow started live lived years old originally background began first".split())
STOP = set("the a an and or but so of to in on at for with is are was were be been am i you he she it we they me him her us them my your his its our their this that these those there here what which who whom when where why how do does did have has had "
           "not no yes just then than as if by from up out about into over after before again once can could will would should may might must just like really very know think got get go going one said say".split())
toks = lambda s: re.findall(r"[a-z\u00c0-\u024f']+", s.lower().replace("\u2019", "'"))
content = lambda s: [w for w in toks(s) if w not in STOP and len(w) > 2]
clamp = lambda v, a=0.0, b=100.0: float(min(b, max(a, v)))


def weights(styles, custom=None) -> dict:
    w = dict(BASE)
    if styles:
        for k in w:
            w[k] = float(np.mean([STYLE_WEIGHTS.get(s, {}).get(k, BASE[k]) for s in styles]))
    for k, v in (custom or {}).items():
        if k in w:
            w[k] = float(min(5, max(0, v)))
    return w


def stem(w):
    for s in ("ingly", "iness", "ness", "ing", "edly", "ies", "ed", "ly", "es", "s"):
        if w.endswith(s) and len(w) - len(s) >= 3:
            return w[:-len(s)] + ("y" if s == "ies" else "")
    return w


def topics_of(text) -> list[str]:
    s = {stem(w) for w in toks(text)}
    return [k for k, v in CONCEPT_WORDS.items() if len(s & {stem(x) for x in v}) >= 1]


class Relevance:
    """Topic match = shared words + shared concepts + embedding similarity, each normalised against the footage itself."""

    def __init__(self, query: str, corpus: list[str]):
        self.words = {stem(w) for w in content(query)}
        self.con = {k for k in CONCEPT_WORDS if self.words & ({stem(x) for x in CONCEPT_WORDS[k]} | {stem(k)})}
        self.con_words = {stem(x) for k in self.con for x in CONCEPT_WORDS[k]}
        self.corpus, self.emb = corpus, None
        self.scores = np.zeros(len(corpus))
        if not self.words or not corpus:
            return
        lex = np.array([self._lex(t) for t in corpus])
        sem = np.zeros(len(corpus))
        E = models.embed_texts(corpus + [query] + [CONCEPTS[k] for k in self.con])
        if E is not None and len(corpus) > 2:
            mu = E[:len(corpus)].mean(0)
            C = E - mu  # centring removes the "everything is similar" bias of small sentence encoders
            C /= np.linalg.norm(C, axis=1, keepdims=True) + 1e-6
            sim = (C[:len(corpus)] @ C[len(corpus):].T).max(1)
            sem = np.clip((sim - 0.05) / 0.5, 0, 1)
        self.scores = np.clip(0.75 * lex + 0.35 * sem, 0, 1)

    def _lex(self, t):
        s = {stem(w) for w in content(t)}
        direct = len(s & self.words)
        con = len(s & self.con_words)
        return min(1.0, 0.55 * min(1, direct) + 0.15 * max(0, direct - 1) + 0.6 * min(1, con) + 0.15 * max(0, con - 1))


# ---------------------------------------------------------------- measurements -> scores
def pic_scores(m, a, b) -> dict:
    d = AN.load(m, "visual")
    if not d or not d["rows"]:
        return {}
    R = np.array(d["rows"], float)
    q = R[(R[:, 0] >= a - 0.13) & (R[:, 0] <= b + 0.13)]
    if not len(q):
        q = R[[int(np.argmin(np.abs(R[:, 0] - (a + b) / 2)))]]
    c = {k: q[:, i] for i, k in enumerate(AN.COLS)}
    ref = np.percentile(R[:, 1], 90)
    sh = np.median(c["sharp"])
    o = {}
    o["sharpness"] = clamp(85 * np.log2(max(sh, 0.8) / 0.8) / np.log2(6 / 0.8) + 15 * min(1, sh / max(ref, 1e-3)))
    lum = np.median(c["luma"])
    o["exposure"] = clamp(100 - 260 * max(0, 0.24 - lum) * 1.4 - 260 * max(0, lum - 0.68) - 160 * max(0, c["bright"].mean() - 0.04) - 120 * max(0, c["dark"].mean() - 0.12) - 180 * max(0, 0.1 - c["contrast"].mean()))
    v = np.stack([c["vx"], c["vy"]], 1)
    k = min(5, len(v))
    if len(v) > 2:
        sm = np.stack([np.convolve(np.pad(v[:, i], (k // 2, k - 1 - k // 2), "edge"), np.ones(k) / k, "valid") for i in (0, 1)], 1)
        jit = float(np.hypot(*(v - sm).T).mean())
        pan = float(np.hypot(*sm.T).mean())
    else:
        jit, pan = 0.0, float(np.hypot(*v.T).mean())
    o["stability"] = clamp(100 - max(0, jit - 0.0009) * 12500 - max(0, pan - 0.014) * 2200)
    res = float(np.median(c["resid"]))
    o["movement"] = clamp(18 + res * 11 + min(pan, 0.012) * 3600)
    o["action"] = clamp(res * 14 + np.percentile(c["resid"], 90) * 5 - 12)
    face = c["faces"] > 0
    if face.mean() > 0.3:
        fx, fy, fh = np.median(c["fx"][face]), np.median(c["fy"][face]), np.median(c["fh"][face])
        third = min(abs(fx - 0.5), abs(fx - 1 / 3), abs(fx - 2 / 3))
        cut = max(0, fh / 2 - fy) + max(0, fy + fh / 2 - 1)
        o["framing"] = clamp(100 - third * 210 - abs(fy - 0.4) * 90 - max(0, 0.1 - fh) * 420 - max(0, fh - 0.6) * 200 - cut * 500 - (1 - face.mean()) * 25)
    else:  # no person: reward detail spread over the picture and colour rather than a face position
        o["framing"] = clamp(38 + c["contrast"].mean() * 130 + min(0.25, c["colour"].mean()) * 120)
    o["reaction"] = clamp(np.percentile(c["smile"], 85) * 95 + np.percentile(c["mouth"], 90) * 45)
    if any(x < b and y > a for x, y in d["black"]):
        o["exposure"] = min(o["exposure"], 5)
        o["_black"] = 1
    o["_face"], o["_jit"] = float(face.mean()), jit
    return o


def snd_scores(m, a, b) -> dict:
    d = AN.load(m, "sound")
    if not d:
        return {}
    i, j = int(a * 10), max(int(a * 10) + 1, int(b * 10))
    r, cl, lo = (np.array(d[k][i:j] or [v]) for k, v in (("rms", -90), ("clip", 0), ("low", 0)))
    ev = d["events"][int(a / d["ev_step"]):int(b / d["ev_step"]) + 1] or [{}]
    g = lambda k: max(e.get(k, 0) for e in ev)
    mean = lambda k: float(np.mean([e.get(k, 0) for e in ev]))
    loud = float(np.percentile(r, 70))
    snr = loud - d["noise_db"]
    clean = 100 - max(0, d["noise_db"] + 52) * 2.2 - cl.mean() * 900 - mean("wind") * 45 - mean("traffic") * 25 - max(0, lo.mean() - 0.55) * 60
    return dict(clean=clamp(clean), clarity=clamp(snr * 3.6 - cl.mean() * 700 - mean("wind") * 25 - max(0, -38 - loud) * 2), _laugh=g("laughter"), _music=mean("music"), _wind=mean("wind"), _clip=float(cl.mean()), _loud=loud)


def text_scores(ss: list[dict], nx: dict | None, m) -> dict:
    """ss: consecutive sentences. Uses wording, structure and delivery; never guesses anyone's mental state."""
    txt = " ".join(s["text"] for s in ss)
    w, first = toks(txt), toks(ss[0]["text"])
    n = max(1, len(w))
    st = set(w)
    exp = len([x for x in w if x in EXPERIENCE])
    me = len([x for x in w if x in ("i", "me", "my", "myself", "i'm", "i've", "we", "our")]) / n
    hedge = len([x for x in w if x in HEDGE]) / n
    uniq = len(set(content(txt))) / max(1, len(content(txt)))
    meaning = 28 + min(34, exp * 9) + min(16, me * 130) + min(14, len(topics_of(txt)) * 5) + min(10, max(0, n - 8) * 0.5) - hedge * 130 - (1 - uniq) * 25 - (22 if n < 6 else 0)
    f12 = set(first[:14])
    hook = 30 + min(30, len(f12 & HOOKY) * 13) + (14 if "?" in ss[0]["text"] else 0) + (8 if re.search(r"\d", ss[0]["text"]) else 0) + min(20, len(f12 & EXPERIENCE) * 8) + (10 if 5 <= len(first) <= 18 else -8) \
        - (18 if first and first[0] in CONTEXT_START else 0) - hedge * 80 + (6 if first and first[0] in ("i", "imagine", "when", "nobody", "everyone") else 0)
    comp = 100 - (26 if first and first[0] in CONTEXT_START else 0) - (0 if ss[-1]["ends"] else 30) - (14 if ss[-1]["after"] < 0.15 else 0) - (12 if ss[0]["before"] < 0.1 and ss[0]["i"] else 0) - (25 if n < 5 else 0)
    if nx and toks(nx["text"])[:1] and toks(nx["text"])[0] in ("because", "but", "except", "unless") and nx["before"] < 1:
        comp -= 22  # what follows qualifies this statement, so stopping here could misrepresent it
    dv = 40 + min(35, np.mean([s["range"] for s in ss]) * 2.6) + min(15, np.ptp([s["rate"] for s in ss]) * 6 if len(ss) > 1 else 5) + (8 if 1.6 <= np.mean([s["rate"] for s in ss]) <= 3.8 else -6)
    snd = snd_scores(m, ss[0]["s"], ss[-1]["e"] + 2.0)
    fun = min(45, len(st & FUNNY) * 22) + snd.get("_laugh", 0) * 95
    conf = float(np.mean([s["conf"] for s in ss]))
    return dict(meaning=clamp(meaning), hook=clamp(hook), complete=clamp(comp), delivery=clamp(dv), humour=clamp(fun), _conf=conf,
                _end=clamp(30 + 14 * len(st & ENDING) + (10 if ss[-1]["after"] > 0.7 else 0)), _intro=clamp(20 + 18 * len(set(w[:25]) & INTRO)))


REASONS = dict(sharpness="sharp picture", exposure="good light", stability="steady camera", framing="well framed", movement="engaging movement", clarity="clear speech", clean="clean sound", hook="strong opening line",
               meaning="meaningful statement", humour="laughter or humour", reaction="visible reaction", action="lots of action", relevance="matches your brief", complete="complete thought", delivery="expressive delivery")
WEAK = dict(sharpness="soft focus", exposure="poor exposure", stability="shaky camera", clarity="speech hard to hear", clean="noisy sound", complete="may need context")


def finish(c, w):
    s = {k: v for k, v in c["scores"].items() if not k.startswith("_")}
    avg = lambda ks: sum(s[k] * w[k] for k in ks) / max(sum(w[k] for k in ks), 1e-6)
    said = [k for k in ("hook", "meaning", "complete", "delivery", "relevance") if k in s] + [k for k in ("humour",) if s.get(k, 0) > 45]
    if c["kind"] == "dialogue":  # what is said decides; picture and sound can only hold it back or lift it a little
        base = 0.68 * avg(said) + 0.32 * avg([k for k in s if k not in ("hook", "meaning", "complete", "delivery", "relevance", "humour", "reaction", "action", "movement")] or said)
    else:
        base = avg(s)
    top = sorted((k for k in s if w[k] > 0.3), key=lambda k: -(s[k] - 45) * w[k])
    peak = float(np.mean([s[k] for k in top[:3]])) if top else 0
    pen = 0
    for k, lim, amt in (("sharpness", 30, 14), ("exposure", 25, 18), ("clarity", 25, 16), ("stability", 22, 12)):
        if k in s and s[k] < lim and w[k] > 0.3:
            pen += amt * min(1, w[k])
    if c["scores"].get("_black"):
        pen += 40
    if c["kind"] == "dialogue" and s["meaning"] < 42 and s.get("humour", 0) < 45 and s.get("relevance", 0) < 40:
        pen += (42 - s["meaning"]) * 0.8 * min(1.5, w["meaning"])  # small talk and logistics
    c["score"] = round(clamp(0.72 * base + 0.28 * peak - pen), 1)
    good = [REASONS[k] for k in top[:3] if s[k] >= 58]
    bad = [WEAK[k] for k in WEAK if k in s and s[k] < 38 and w[k] > 0.3]
    c["reason"] = (", ".join(good).capitalize() or "Average material") + (f". Watch out: {', '.join(bad)}." if bad else ".")
    c["scores_view"] = {k: round(v) for k, v in s.items()}
    return c


# ---------------------------------------------------------------- candidates
def _bounds(ss, m):
    """Cut in the silence around the words so nobody is clipped."""
    a = ss[0]["s"] - min(0.22, max(0.03, ss[0]["before"] * 0.5))
    b = ss[-1]["e"] + min(0.5, max(0.06, ss[-1]["after"] * 0.5))
    return max(0, round(a, 3)), min(m["duration"], round(b, 3))


def dialogue(m, lo, hi) -> list[dict]:
    S = AN.sentences(m)
    if not S:
        return []
    E = models.embed_texts([s["text"] for s in S])
    out, cur = [], []

    def flush():
        if cur:
            out.append(list(cur))
            cur.clear()
    for i, s in enumerate(S):
        if cur:
            d = s["e"] - cur[0]["s"]
            sim = float(E[i] @ E[i - 1]) if E is not None else 0.5
            sofar = cur[-1]["e"] - cur[0]["s"]
            dep = toks(s["text"])[:1] and toks(s["text"])[0] in CONTEXT_START
            if d > hi or s["speaker"] != cur[-1]["speaker"] or s["before"] > 2.6 or (sofar >= lo and not dep and (s["before"] > 0.7 or sim < 0.72 or sofar > (lo + hi) / 2)):
                flush()
        cur.append(s)
    flush()
    res = []
    for g in out:
        a, b = _bounds(g, m)
        nx = S[g[-1]["i"] + 1] if g[-1]["i"] + 1 < len(S) else None
        sc = dict(text_scores(g, nx, m), **snd_scores(m, a, b), **pic_scores(m, a, b))
        res.append(dict(key=f"{m['id']}:{a:.2f}", kind="dialogue", media=m["id"], name=m["name"], start=a, end=b, text=" ".join(s["text"] for s in g), sents=[s["i"] for s in g],
                        speaker=g[0]["speaker"], topics=topics_of(" ".join(s["text"] for s in g)), scores=sc, use=""))
    return res


def shots(m, ideal=4.0) -> list[dict]:
    d = AN.load(m, "visual")
    if not d:
        return []
    out = []
    if m["kind"] == "image":
        s = pic_scores(m, 0, 1)
        s.update(movement=30, stability=90)
        return [dict(key=f"{m['id']}:0.00", kind="visual", media=m["id"], name=m["name"], start=0, end=5.0, text="", emb=d["shots"][0][2], topics=[], scores=s, objects=sorted({o[1] for o in d["objects"]}), use="")]
    tr = AN.sentences(m)
    for a, b, emb in d["shots"]:
        n = max(1, int((b - a) // (ideal * 1.6)))
        for k in range(min(n, 40)):
            x0, x1 = a + (b - a) * k / n, a + (b - a) * (k + 1) / n
            L = min(x1 - x0, ideal)
            best = max((x0 + (x1 - x0 - L) * u for u in ((0, 0.5, 1) if x1 - x0 > L * 1.2 else (0,))), key=lambda x: (lambda p: p.get("sharpness", 0) + p.get("stability", 0) + p.get("exposure", 0) + p.get("action", 0) * 0.3)(pic_scores(m, x, x + L)))
            x, y = best + (0.04 if best > a else 0), min(best + L, b - 0.04)
            if y - x < 0.5:
                continue
            s = dict(pic_scores(m, x, y))
            sn = snd_scores(m, x, y)
            s["humour"] = clamp(sn.get("_laugh", 0) * 95)
            s["_talk"] = float(any(q["s"] < y and q["e"] > x for q in tr))
            out.append(dict(key=f"{m['id']}:{x:.2f}", kind="visual", media=m["id"], name=m["name"], start=round(x, 3), end=round(y, 3), text="", emb=emb, topics=[], scores=s,
                            objects=[o for o, _ in Counter(q[1] for q in d["objects"] if a <= q[0] <= b).most_common(4)], use="", shot=[a, b]))
    return out


def similar(a, b) -> float:
    """0..1 likeness of two candidates: picture for shots, wording for speech."""
    if a["media"] == b["media"] and min(a["end"], b["end"]) - max(a["start"], b["start"]) > 0.15:
        return 1.0
    if a["kind"] != b["kind"]:
        return 0.0
    if a["kind"] == "visual":
        s = float(np.dot(a["emb"], b["emb"])) if len(a["emb"]) == len(b["emb"]) else 0
        return max(0.0, s)
    x, y = Counter(map(stem, content(a["text"]))), Counter(map(stem, content(b["text"])))
    n = sum((x & y).values())
    return n / max(1, min(sum(x.values()), sum(y.values()))) if min(sum(x.values()), sum(y.values())) >= 3 else 0.0


DUP = dict(visual=0.9, dialogue=0.62)


def candidates(media: list[dict], brief: dict, marks: dict | None = None) -> list[dict]:
    """All scored candidates, best first; repeated takes point at the stronger version through `dup_of`."""
    marks, styles = marks or {}, brief.get("styles") or []
    w = weights(styles, brief.get("weights"))
    short = bool({"tiktok", "reels", "shorts", "high_energy", "funny"} & set(styles))
    lo, hi = (2.5, 11) if short or brief.get("duration", 60) <= 45 else (5, 20)
    D = [c for m in media for c in dialogue(m, lo, hi)]
    V = [c for m in media for c in shots(m, 2.6 if short else 4.5)]
    q = brief.get("topic", "")
    if q:
        r = Relevance(q, [c["text"] for c in D])
        for c, s in zip(D, r.scores):
            c["scores"]["relevance"] = clamp(s * 100)
        objs = {stem(x) for x in content(q)}
        for c in V:
            hit = {stem(o) for o in c.get("objects", [])} & objs
            if hit:
                c["scores"]["relevance"] = 90.0
    out = [finish(c, w) for c in D + V]
    for c in out:
        mk = marks.get(c["key"])
        c["mark"] = mk
        c["rank"] = c["score"] + dict(favourite=18, priority=35, lock=60).get(mk, 0)
    out.sort(key=lambda c: -c["rank"])
    kept: list[dict] = []
    for c in out:
        for k in kept:
            if k["kind"] == c["kind"] and similar(k, c) >= DUP[c["kind"]]:
                c["dup_of"] = k["key"]
                break
        else:
            kept.append(c)
    for c in out:
        s = c["scores"]
        c["use"] = ("Repeated take" if c.get("dup_of") else "B-roll" if c["kind"] == "visual" and not s.get("_talk") else "Cutaway" if c["kind"] == "visual"
                    else "Opening hook" if s["hook"] >= 68 else "Ending" if s["_end"] >= 62 else "Introduction" if s["_intro"] >= 60 else "Main story" if c["score"] >= 50 else "Supporting context")
    return out


def public(c: dict) -> dict:
    return {k: v for k, v in c.items() if k not in ("emb", "scores", "rank", "shot")} | {"scores": c["scores_view"]}
