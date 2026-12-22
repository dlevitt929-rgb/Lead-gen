"""Timeline editing on pure data: no video files are needed."""
import json, random
import pytest
from cutiq_engine import model as M
from cutiq_engine.ops import apply
from cutiq_engine.model import end, find, seq_len, src_span


@pytest.fixture()
def P():
    p = M.new_project("T", 1280, 720, 30)
    for i, k in ((1, "video"), (2, "video"), (3, "image"), (4, "audio")):
        p["media"][f"m{i}"] = dict(id=f"m{i}", name=f"m{i}", kind=k, path="/nowhere", fp=f"f{i}", duration=20.0 if k != "image" else 0, fps=30, width=1280, height=720, has_audio=k != "image" and i != 2)
    return p


def do(p, *ops):
    return apply(p, list(ops))


def tr(p, role):
    return next(t for t in p["sequences"][p["active"]]["tracks"] if t["role"] == role)


def lay(p, *durs):
    ids, at = [], 0
    for d in durs:
        p, r = do(p, dict(op="add_media", media="m1", start=at, in_=5.0, dur=d / 30))
        ids.append(r[0][0])
        at += d
    return p, ids


def spans(p, role="main"):
    return [(c["start"], end(c)) for c in tr(p, role)["clips"]]


def test_add_links_picture_and_sound(P):
    p, (a, b, c) = lay(P, 60, 60, 60)
    assert spans(p) == [(0, 60), (60, 120), (120, 180)] == spans(p, "dialogue")
    assert tr(p, "main")["clips"][0]["link"] == tr(p, "dialogue")["clips"][0]["link"]


def test_split_ripple_delete_and_join(P):
    p, (a, b, c) = lay(P, 60, 60, 60)
    p, r = do(p, dict(op="split", frame=90))
    assert len(r[0]) == 2 and spans(p)[1:3] == [(60, 90), (90, 120)]
    right = find(p, r[0][0])[2]
    assert right["in"] == pytest.approx(6.0)
    j, _ = do(p, dict(op="join", ids=[b, r[0][0]]))
    assert spans(j) == [(0, 60), (60, 120), (120, 180)] and tr(j, "main")["clips"][1]["in"] == pytest.approx(5)
    p, _ = do(p, dict(op="delete", ids=[b], ripple=True))
    assert spans(p) == [(0, 60), (60, 90), (90, 150)] == spans(p, "dialogue")


def test_trims(P):
    p, (a, b, c) = lay(P, 60, 60, 60)
    q, _ = do(p, dict(op="trim", id=b, edge="r", delta=-20, mode="ripple"))
    assert spans(q) == [(0, 60), (60, 100), (100, 160)] == spans(q, "dialogue")
    q, _ = do(p, dict(op="trim", id=b, edge="l", delta=20, mode="ripple"))
    assert spans(q) == [(0, 60), (60, 100), (100, 160)] and find(q, b)[2]["in"] == pytest.approx(5 + 20 / 30)
    q, _ = do(p, dict(op="trim", id=b, edge="l", delta=10, mode="roll"))
    assert spans(q) == [(0, 70), (70, 120), (120, 180)] and seq_len(q["sequences"][q["active"]]) == 180
    q, _ = do(p, dict(op="trim", id=b, edge="r", delta=40))  # a normal trim stops at the neighbour
    assert spans(q) == spans(p)
    q, _ = do(p, dict(op="slip", id=b, secs=1.5))
    assert find(q, b)[2]["in"] == pytest.approx(6.5) and spans(q) == spans(p)
    q, _ = do(p, dict(op="slide", id=b, delta=15))
    assert spans(q) == [(0, 75), (75, 135), (135, 180)] and find(q, b)[2]["in"] == 5
    q, _ = do(p, dict(op="slip", id=b, secs=999))
    assert find(q, b)[2]["in"] == pytest.approx(18)


def test_ripple_move_reorders(P):
    p, (a, b, c) = lay(P, 30, 60, 90)
    q, _ = do(p, dict(op="move", ids=[a], delta=90, ripple=True))
    assert [x["id"] for x in tr(q, "main")["clips"]] == [b, a, c] and spans(q) == [(0, 60), (60, 90), (90, 180)] == spans(q, "dialogue")


def test_overwrite_and_insert(P):
    p, _ = lay(P, 60, 60)
    q, _ = do(p, dict(op="add_media", media="m3", start=30, dur=1.0))
    assert spans(q) == [(0, 30), (30, 60), (60, 120)]
    q, _ = do(p, dict(op="add_media", media="m3", start=30, dur=1.0, insert=True))
    assert spans(q) == [(0, 30), (30, 60), (60, 90), (90, 150)] and seq_len(q["sequences"][q["active"]]) == 150


def test_speed_keeps_source_range(P):
    p, (a, b) = lay(P, 60, 60)
    for sp, want in ((2.0, 30), (0.5, 120)):
        q, _ = do(p, dict(op="set_speed", ids=[a], speed=sp))
        c = find(q, a)[2]
        assert c["dur"] == want and src_span(c, 30) == pytest.approx(2.0, abs=0.04) and spans(q)[1] == (want, want + 60)
    q, _ = do(p, dict(op="set_speed", ids=[a], curve=[dict(t=0, v=1), dict(t=0.5, v=3), dict(t=1, v=1)]))
    c = find(q, a)[2]
    assert c["dur"] < 45 and src_span(c, 30) == pytest.approx(2.0, abs=0.12)


def test_freeze_frame(P):
    p, (a, b) = lay(P, 60, 60)
    q, r = do(p, dict(op="freeze_frame", id=a, frame=20, dur=45))
    f = find(q, r[0])[2]
    assert spans(q) == [(0, 20), (20, 65), (65, 105), (105, 165)] and M.src_time(f, 0, 30) == M.src_time(f, 40, 30) == pytest.approx(5 + 20 / 30)


def test_compound_nest_and_unnest(P):
    p, (a, b, c) = lay(P, 60, 60, 60)
    q, r = do(p, dict(op="compound", ids=[a, b]))
    assert len(q["sequences"]) == 2 and seq_len(q["sequences"][q["active"]]) == 180
    cid = next(x["id"] for x in tr(q, "main")["clips"] if x["kind"] == "sequence")
    with pytest.raises(ValueError):  # a sequence can never contain itself
        n = find(q, cid)[2]["seq"]
        do(q, dict(op="add_clip", seq=n, clip=dict(kind="sequence", seq=q["active"], start=500, dur=30)))
    u, _ = do(q, dict(op="uncompound", id=cid))
    assert spans(u) == spans(p) and spans(u, "dialogue") == spans(p, "dialogue")


def test_locked_tracks_and_bad_input_change_nothing(P):
    p, (a, b) = lay(P, 60, 60)
    t = tr(p, "main")["id"]
    p, _ = do(p, dict(op="update_track", id=t, patch=dict(locked=True)))
    before = json.dumps(p)
    for bad in (dict(op="move", ids=[a], delta=5), dict(op="nope"), dict(op="update", ids=[a], patch=dict(start=4)), dict(op="update", ids=[b], patch=dict(transform=dict(scale=float("nan")))), dict(op="set_speed", ids=[a], speed="fast"),
                dict(op="add_effect", ids=[a], type="os.system"), dict(op="split", frame=5, evil=1)):
        with pytest.raises((ValueError, KeyError)):
            do(p, bad)
    assert json.dumps(p) == before
    with pytest.raises(ValueError):  # all or nothing: the first operation is valid
        do(p, dict(op="add_marker", f=3), dict(op="nope"))
    assert json.dumps(p) == before


def test_keyframes_and_easing(P):
    p, (a,) = lay(P, 90)
    p, _ = do(p, dict(op="set_kf", id=a, prop="scale", t=0, v=1, ease="linear"), dict(op="set_kf", id=a, prop="scale", t=2, v=3))
    k = find(p, a)[2]["kf"]["scale"]
    assert M.kf_value(k, 1, 1) == 2 and M.kf_value(k, 5, 1) == 3
    assert M.ease(0.5, "bezier", [0.42, 0, 0.58, 1]) == pytest.approx(0.5, abs=1e-3) and M.ease(0.25, "bezier", [0.42, 0, 0.58, 1]) == pytest.approx(0.129, abs=0.01)
    p, _ = do(p, dict(op="split", frame=30))  # animation continues across a cut
    l, r = tr(p, "main")["clips"]
    assert M.kf_value(l["kf"]["scale"], 1, 1) == pytest.approx(2, abs=0.05) and M.kf_value(r["kf"]["scale"], 0, 1) == pytest.approx(2, abs=0.05) and M.kf_value(r["kf"]["scale"], 1, 1) == pytest.approx(3)


def test_fps_change_keeps_timing(P):
    p, (a, b) = lay(P, 60, 60)
    q, _ = do(p, dict(op="update_sequence", patch=dict(fps=60)))
    assert spans(q) == [(0, 120), (120, 240)] and src_span(find(q, a)[2], 60) == pytest.approx(2)


def test_random_edits_never_break_the_timeline(P):
    """600 random edits. Every accepted edit must leave a valid timeline whose source ranges stay inside the media."""
    R = random.Random(7)
    p, _ = lay(P, 60, 45, 90, 30, 75)
    ok = no = 0
    for _ in range(600):
        s = p["sequences"][p["active"]]
        cs = [c for t in s["tracks"] for c in t["clips"]]
        i = R.choice(cs)["id"] if cs else None
        o = R.choice([dict(op="add_media", media=R.choice(["m1", "m2", "m3", "m4"]), start=R.randrange(400), in_=R.random() * 15, dur=R.random() * 4 + 0.1, insert=R.random() < 0.4),
                      dict(op="split", frame=R.randrange(400)), dict(op="trim", id=i, edge=R.choice("lr"), delta=R.randrange(-60, 60), mode=R.choice(["normal", "ripple", "roll"])), dict(op="move", ids=[i], delta=R.randrange(-100, 100), track_delta=R.choice([0, 0, 1, -1]), ripple=R.random() < 0.3),
                      dict(op="delete", ids=[i], ripple=R.random() < 0.5), dict(op="slide", id=i, delta=R.randrange(-20, 20)), dict(op="slip", id=i, secs=R.uniform(-3, 3)), dict(op="set_speed", ids=[i], speed=R.uniform(0.3, 3)), dict(op="duplicate", ids=[i]),
                      dict(op="remove_range", a=(a := R.randrange(300)), b=a + R.randrange(1, 40)), dict(op="set_transition", id=i, transition=dict(type="dissolve", dur=10)), dict(op="link", ids=[i], on=False)])
        try:
            p, _ = do(p, o)
            ok += 1
        except (ValueError, KeyError):
            no += 1
            continue
        for t in p["sequences"][p["active"]]["tracks"]:
            last = 0
            for c in t["clips"]:
                assert c["start"] >= last and c["dur"] >= 1, o
                last = end(c)
                m = p["media"][c["media"]]
                if m["kind"] != "image":
                    assert c["in"] >= -1e-6 and c["in"] + src_span(c, 30) <= m["duration"] + 0.1, (o, c["in"], src_span(c, 30))
    assert ok > 350, (ok, no)


def test_ripples_keep_titles_and_split_sound_in_sync(P):
    """Speeding up or trimming a clip must work when the sound leads the picture and other tracks have material on top."""
    p, (a, b, c) = lay(P, 60, 60, 60)
    v, au = tr(p, "main")["clips"], tr(p, "dialogue")["clips"]
    p, _ = do(p, dict(op="trim", id=au[1]["id"], edge="l", delta=-12, mode="roll", linked=False), dict(op="add_clip", clip=dict(kind="text", start=100, dur=15)), dict(op="add_clip", clip=dict(kind="text", start=115, dur=40)))
    q, _ = do(p, dict(op="set_speed", ids=[b], speed=1.5))
    assert spans(q) == [(0, 60), (60, 100), (100, 160)] and spans(q, "dialogue")[2] == (100, 160)
    q, _ = do(p, dict(op="trim", id=b, edge="l", delta=20, mode="ripple"))
    assert spans(q)[2] == (100, 160)


def test_removing_an_overlay_keeps_the_footage_below(P):
    p, ids = lay(P, 100, 100)
    v2 = p["sequences"][p["active"]]["tracks"][1]["id"]
    p, r = do(p, dict(op="add_media", media="m2", track=v2, start=50, dur=1.0))
    q, _ = do(p, dict(op="delete", ids=[r[0][0]], ripple=True))
    assert seq_len(q["sequences"][q["active"]]) == 200 and [c["dur"] for c in tr(q, "main")["clips"]] == [100, 100]
    q, _ = do(p, dict(op="delete", ids=[ids[0]], ripple=True))
    assert seq_len(q["sequences"][q["active"]]) == 100


def test_slide_with_linked_sound_that_has_no_neighbour(P):
    p, r = do(P, dict(op="add_media", media="m2", start=0, in_=5.0, dur=2.0))
    p, m = do(p, dict(op="add_media", media="m1", start=60, in_=5.0, dur=2.0))
    p, _ = do(p, dict(op="add_media", media="m2", start=120, in_=5.0, dur=2.0))
    q, _ = do(p, dict(op="slide", id=m[0][0], delta=10))
    v = sorted((c["start"], c["dur"]) for c in tr(q, "main")["clips"])
    assert v == [(0, 70), (70, 60), (130, 50)]
    assert [c["start"] for t in q["sequences"][q["active"]]["tracks"] if t["kind"] == "audio" for c in t["clips"]] == [70]
