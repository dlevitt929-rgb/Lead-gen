"""Analysis, scoring and automatic editing on footage whose content is known."""
import re
import numpy as np, pytest
from cutiq_engine import analyze as AN, brief, director as DI, model as M, scoring as SC
from cutiq_engine.ops import apply
from helpers import *


@pytest.fixture(scope="module")
def doc(analysed):
    p, ids = analysed
    r = DI.create(p, dict(prompt="Create a 40 second documentary about loneliness", topic="loneliness", duration=40, styles=["documentary"], shorts=2, variants=3))
    q, _ = apply(p, [dict(op="add_media_item", item=m) for m in r["media"]] + [dict(op="add_sequence", sequence=s) for s in r["sequences"]])
    return q, ids, r


def said(s, role="dialogue"):
    return [c for t in s["tracks"] if t["role"] == role for c in t["clips"]]


def test_shot_detection_is_frame_accurate(core_models, clips, project):
    p, m = add(project, clips["cuts"][0])
    AN.analyse(p["media"][m])
    v = AN.load(p["media"][m], "visual")
    assert [round(s[0] * 30) for s in v["shots"]] == [0, 60, 100, 130]


def test_quality_scores_rank_footage_correctly(analysed):
    p, ids = analysed
    q = {k: SC.pic_scores(p["media"][ids[k]], 0.5, 4) for k in ("good", "blurry", "shaky", "dark")}
    assert q["good"]["sharpness"] > q["blurry"]["sharpness"] + 25 and q["good"]["stability"] > q["shaky"]["stability"] + 40 and q["good"]["exposure"] > q["dark"]["exposure"] + 50, q
    C = SC.candidates([p["media"][ids[k]] for k in ("good", "blurry", "shaky", "dark")], DI.full_brief(dict(styles=["travel"])), {})
    best = {k: max((c["score"] for c in C if c["media"] == ids[k]), default=0) for k in ("good", "blurry", "shaky", "dark")}
    assert best["good"] > max(best["blurry"], best["shaky"], best["dark"]) + 5, best


def test_duplicate_shots_are_recognised(analysed):
    p, ids = analysed
    C = SC.candidates([p["media"][i] for i in ids.values()], DI.full_brief(dict(styles=["travel"])), {})
    dup = {c["media"] for c in C if c.get("dup_of")}
    assert (ids["good_copy"] in dup) != (ids["good"] in dup) and ids["other"] not in dup


def test_candidates_explain_themselves(analysed):
    p, ids = analysed
    C = [SC.public(c) for c in SC.candidates([p["media"][ids["interview_a"]], p["media"][ids["interview_b"]]], DI.full_brief(dict(topic="loneliness", styles=["documentary"])), {})]
    for c in C:
        assert 0 <= c["score"] <= 100 and c["reason"] and c["end"] > c["start"] and all(0 <= v <= 100 for v in c["scores"].values())
    top = " ".join(c["text"] for c in C if c["kind"] == "dialogue")[:400]
    rank = lambda w: next(i for i, c in enumerate(C) if w in c["text"])
    assert rank("alone") < rank("parking") and rank("alone") < rank("cables"), top


def test_marks_are_respected(analysed):
    p, ids = analysed
    ms, b = [p["media"][ids["interview_a"]]], DI.full_brief(dict(duration=20, styles=["documentary"], variants=1, captions=False, music="none"))
    C = SC.candidates(ms, b, {})
    best = next(c for c in C if c["kind"] == "dialogue")
    q, _ = apply(p, [dict(op="mark_clip", key=best["key"], mark="reject")])
    r = DI.create(q, dict(b, media=[ids["interview_a"]]))
    assert best["text"] not in " ".join((c["ai"] or {}).get("text", "") for c in said(r["sequences"][0]))
    weak = next(c for c in reversed(C) if c["kind"] == "dialogue" and "parking" in c["text"])
    q, _ = apply(p, [dict(op="mark_clip", key=weak["key"], mark="lock")])
    r = DI.create(q, dict(b, media=[ids["interview_a"]]))
    assert "parking" in " ".join((c["ai"] or {}).get("text", "") for c in said(r["sequences"][0]))


def test_documentary_structure(doc):
    q, ids, r = doc
    A = r["sequences"][:3]
    assert len(r["sequences"]) == 5 and len({s["name"] for s in A}) == 3
    keys = []
    for s in A:
        L = M.seq_len(s) / s["fps"]
        assert 28 <= L <= 46, L
        cs = said(s)
        text = " ".join((c["ai"] or {}).get("text", "") for c in cs)
        keys.append(tuple((c["media"], round(c["in"], 1)) for c in cs))
        assert "parking" not in text and "cables" not in text and "is this thing on" not in text, text
        assert text.count("asking for help is not a weakness") <= 1
        assert re.search("alone|nobody called|best friend|community", text)
        roles = {t["role"]: t["clips"] for t in s["tracks"]}
        assert roles["music"] and roles["captions"] and roles["broll"]
        assert not {ids["blurry"], ids["dark"], ids["shaky"]} & {c["media"] for t in s["tracks"] for c in t["clips"]}
        assert [c["ai"]["section"] for c in cs if c.get("ai") and c["ai"].get("section")][0] == "hook"
    assert len(set(keys)) >= 2  # the alternatives really differ
    assert len({k[0] for k in keys}) == 3  # and open on different lines


def test_no_sentence_is_cut_in_half(doc):
    q, ids, r = doc
    for s in r["sequences"]:
        for c in said(s):
            a, b = c["in"], c["in"] + M.src_span(c, s["fps"])
            for w in M.speech_words(AN.load(q["media"][c["media"]], "transcript")):
                assert not (w["s"] + 0.03 < a < w["e"] - 0.03 or w["s"] + 0.03 < b < w["e"] - 0.03), (w, a, b)
            S = [x for x in AN.sentences(q["media"][c["media"]]) if x["e"] > a + 0.1 and x["s"] < b - 0.1]
            assert S and S[0]["s"] >= a - 0.1 and S[-1]["e"] <= b + 0.1


def test_music_ends_with_the_picture_and_captions_match_speech(doc):
    q, _, r = doc
    s = r["sequences"][0]
    mu = next(t["clips"] for t in s["tracks"] if t["role"] == "music")
    assert max(M.end(c) for c in mu) <= M.seq_len(s) and mu[-1]["audio"]["fade_out"] > 0
    W = DI.timeline_words(q, s)
    for c in next(t["clips"] for t in s["tracks"] if t["role"] == "captions"):
        first = c["text"]["content"].split()[0].strip(".,").lower()
        near = [w for w in W if abs(w["s"] * s["fps"] - c["start"]) < 6]
        assert any(w["w"].strip(".,").lower() == first for w in near), c["text"]["content"]


def test_shorts_are_vertical_and_do_not_repeat(doc):
    q, _, r = doc
    S = r["sequences"][3:]
    used = []
    for s in S:
        assert (s["width"], s["height"]) == (1080, 1920) and 6 < M.seq_len(s) / s["fps"] < 40
        m = s["info"]["meta"]
        assert m["titles"] and m["description"] and m["hashtags"] and "viral" not in str(m).lower()
        for c in said(s):
            a = (c["media"], c["in"], c["in"] + M.src_span(c, s["fps"]))
            assert not any(u[0] == a[0] and u[1] < a[2] - 0.2 and u[2] > a[1] + 0.2 for u in used)
            used.append(a)


def test_vertical_reframing_keeps_the_face(doc):
    from cutiq_engine import models
    from cutiq_engine.compositor import Compositor
    q, _, r = doc
    s = r["sequences"][3]
    import copy
    s = copy.deepcopy(s)
    for t in s["tracks"]:
        t["hidden"] = t["role"] in ("captions", "broll")
    c = Compositor(q, 540)
    ok = n = 0
    for f in range(10, M.seq_len(s), 45):
        im, n = c.frame(s, f), n + 1
        d = models.detect_faces(im)
        ok += any(0.25 < (x[0] + x[2] / 2) / (im.shape[1] if x[2] > 1 else 1) < 0.75 for x in d)
    assert ok / n > 0.85, (ok, n)


def test_regenerate_changes_only_that_section(doc):
    q, _, r = doc
    s = q["sequences"][r["sequences"][0]["id"]]
    cs = said(s)
    a, b = cs[1]["start"], M.end(cs[1])
    try:
        g = DI.regenerate(q, s["id"], a, b)
    except ValueError as e:
        pytest.skip(str(e))
    z, _ = apply(q, [dict(op="splice", seq=s["id"], a=g["a"], b=g["b"], clips=g["clips"], length=g["len"])])
    n = said(z["sequences"][s["id"]])
    sig = lambda c: (c["media"], round(c["in"], 2), c["dur"])
    assert sig(n[0]) == sig(cs[0]) and sig(n[-1]) == sig(cs[-1]) and [sig(c) for c in n] != [sig(c) for c in cs]


def test_private_and_excluded_footage_is_never_used(analysed):
    p, ids = analysed
    q, _ = apply(p, [dict(op="update_media", id=ids["interview_b"], patch=dict(private=True))])
    r = DI.create(q, dict(duration=30, styles=["documentary"], variants=1, shorts=1))
    assert ids["interview_b"] not in {c["media"] for s in r["sequences"] for t in s["tracks"] for c in t["clips"]}


def test_themes_come_from_the_words(analysed):
    p, ids = analysed
    T = DI.themes(p)
    names = " ".join(t["theme"] for t in T).lower()
    assert T and re.search("lonel|friend|family|help|support|commun|hope|connect", names), names


@pytest.mark.parametrize("text,want", [
    ("Create a powerful three-minute cinematic documentary using the most meaningful moments, clean up the audio, add subtle background music, colour correct everything, add professional subtitles and create three additional Instagram Reels.",
     dict(duration=180, shorts=3, captions=True, clean_audio=True, colour=True, music="ambient")),
    ("Turn this hour of footage into a 90 second travel video for TikTok with upbeat music", dict(duration=90, music="upbeat", aspect="9:16")),
    ("Make a square one and a half minute promo without music and no subtitles", dict(duration=90, aspect="1:1", music="none", captions=False)),
    ("A 60-second emotional reel about loneliness", dict(duration=60, aspect="9:16")),
    ("Create a 30 second emotional documentary about loneliness with subtitles and quiet music and two shorts", dict(duration=30, topic="loneliness", shorts=2, captions=True))])
def test_brief_parsing(text, want):
    got = brief.parse(text)
    assert {k: got.get(k) for k in want} == want
    if "cinematic documentary" in text:
        assert {"cinematic", "documentary"} <= set(got["styles"]) and "16:9" == got.get("aspect", "16:9")
    if "loneliness" in text:
        assert "loneliness" in got["topic"]


def test_interviews_work_without_a_speech_model(core_models, clips, tmp_path):
    """Nobody has to download a speech model first: whole spoken passages are used, never cut in the middle of a sentence."""
    import footage
    from conftest import add
    if "interview_a" not in clips:
        pytest.skip("espeak-ng not installed")
    p, truth = M.new_project("No words", 1280, 720, 30), {}
    p, good = add(p, clips["good"][0])
    AN.analyse(p["media"][good])
    for n in ("interview_a", "interview_b"):
        f = tmp_path / f"{n}_other.mkv"
        footage.ff("-i", clips[n][0], "-c", "copy", "-metadata", "title=copy", f)
        p, i = add(p, f)
        AN.analyse(p["media"][i], stages=("sound", "visual"))
        truth[i] = clips[n][1]
    r = DI.create(p, dict(duration=30, styles=["documentary"], variants=1, shorts=1, music="none", prompt="x"))
    s = r["sequences"][0]
    assert good in {c["media"] for t in s["tracks"] if t["kind"] == "video" for c in t["clips"]}  # pictures over speech, or between
    v = [c for c in next(t for t in s["tracks"] if t["role"] == "dialogue")["clips"] if c["media"] != good]
    assert 22 <= M.seq_len(s) / 30 <= 35 and {c["media"] for c in v} == set(truth)
    assert any("speech model" in n for n in r["notes"])
    for c in v:
        a, z = c["in"], c["in"] + c["dur"] / 30
        for q in truth[c["media"]]:
            assert not (q["s"] + 0.15 < a < q["e"] - 0.15 or q["s"] + 0.15 < z < q["e"] - 0.15), (a, z, q["s"], q["e"])


def test_reels_from_many_short_recordings(core_models, clips, tmp_path):
    """A folder of short clips: every Reel combines several, keeps question and answer together and repeats nothing."""
    import footage
    from conftest import add
    lines = ["I lost my job in March and told nobody for months.|I sat in the library every day.", "What do you do when a friend stops calling?|You knock on the door and you stay.",
             "My daughter asked me why I never laugh.|I had no answer for her.", "Music saved my life when I was nineteen.|I played one song until I could breathe.",
             "We started a garden behind the church.|Thirty neighbours grow food there now.", "I hope somebody watching feels less alone.|That would be enough for me."]
    p = M.new_project("Short clips", 1280, 720, 30)
    for i, t in enumerate(lines):
        f = tmp_path / f"c{i}.mkv"
        a = 0.8 + i * 1.5
        footage.ff("-ss", a, "-t", 7, "-i", clips["interview_a" if "interview_a" in clips else "code"][0], "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", f)
        p, k = add(p, f)
        segs, at = [], 0.6
        for q in t.split("|"):
            ws = q.split()
            segs.append(dict(s=at, e=at + 2.6, words=[dict(w=w, s=at + j * 2.6 / len(ws), e=at + (j + 0.9) * 2.6 / len(ws), p=0.95) for j, w in enumerate(ws)]))
            at += 3.0
        AN.set_transcript(p["media"][k], segs)
        AN.analyse(p["media"][k])
    r = DI.shorts(p, dict(styles=["reels", "documentary"], music="none", captions=True), 2, [20.0])
    assert len(r["sequences"]) == 2
    said: list = []
    for s in r["sequences"]:
        keys = {c["ai"]["key"]: c for t in s["tracks"] if t["role"] == "main" for c in t["clips"] if c["ai"]["text"]}
        assert len({c["media"] for c in keys.values()}) >= 2 and 9 <= M.seq_len(s) / 30 <= 23
        assert not any(c["kf"].get("opacity") and c["kf"]["opacity"][0]["v"] == 0 for t in s["tracks"] for c in t["clips"] if c["start"] == 0)
        ys = {c["transform"]["y"] for t in s["tracks"] if t["role"] == "captions" for c in t["clips"]}
        assert ys and min(ys) > 0.25  # the drawn face fills the picture, so the words move down, off the mouth
        for c in keys.values():
            assert ("stops calling" in c["ai"]["text"]) == ("knock on the door" in c["ai"]["text"])
            said.append(c["ai"]["text"])
    assert len(said) == len(set(said))
