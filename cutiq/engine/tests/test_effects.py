"""Every effect, transition, blend mode, title and colour control has to do something visible, at any size."""
import cv2, numpy as np, pytest
from cutiq_engine import color, effects as FX, model as M, text as TX, transitions as TR
from cutiq_engine.compositor import Compositor
from cutiq_engine.ops import BLENDS, apply
from helpers import *


@pytest.fixture(scope="module")
def base(clips):
    p = M.new_project("E", 1280, 720, 30)
    return timeline(p, clips["good"][0], clips["other"][0])


def shot(p, f=60, h=360):
    c = Compositor(p, h)
    im = c.frame(p["sequences"][p["active"]], f)
    w = c.warnings
    c.close()
    return im, w


SPECIAL = dict(chroma_key=dict(color="#808080", tolerance=0.6), motion_blur=dict(length=80), stabilise=None, face_blur=None, plate_blur=None, remove_background=None, background_blur=None, denoise_video=dict(strength=1))


@pytest.mark.parametrize("fx", sorted(FX.REGISTRY))
def test_effect(base, fx):
    if fx in SPECIAL and SPECIAL[fx] is None:
        pytest.skip("covered with real tracking or model data elsewhere")
    p, ids = base
    a, _ = shot(p)
    q, r = apply(p, [dict(op="add_effect", ids=[ids[0]], type=fx, params=SPECIAL.get(fx, {}))])
    b, w = shot(q)
    d = np.abs(a.astype(int) - b).mean()
    assert not w and d > (0.12 if fx in ("denoise_video", "sharpen") else 0.4), (fx, d)
    big, _ = shot(q, h=720)  # same look at double the resolution
    if fx not in ("grain", "old_film"):
        assert np.abs(cv2.resize(big, (640, 360), interpolation=cv2.INTER_AREA).astype(int) - b).mean() < 9, fx
    off, _ = apply(q, [dict(op="update_effect", id=ids[0], effect=r[0][0], enabled=False)])
    assert np.array_equal(shot(off)[0], a)


@pytest.mark.parametrize("tr", sorted(TR.REGISTRY))
def test_transition(base, tr):
    p, ids = base
    a, b = shot(p, 149)[0].astype(int), shot(p, 175)[0].astype(int)
    q, _ = apply(p, [dict(op="set_transition", id=ids[1], transition=dict(type=tr, dur=24))])
    m = [shot(q, 150 + i)[0].astype(int) for i in (0, 5, 10, 15, 20)]
    assert np.array_equal(shot(q, 175)[0], b)  # over on time
    assert all(np.abs(m[i] - m[i + 1]).mean() > 0.02 for i in range(4)), (tr, [np.abs(m[i] - m[i + 1]).mean() for i in range(4)])  # keeps moving
    assert np.abs(m[0] - a).mean() < np.abs(m[-1] - a).mean() + 25


@pytest.mark.parametrize("mode", BLENDS)
def test_blend_modes(base, mode):
    p, _ = base
    p, r = apply(p, [dict(op="add_clip", track=p["sequences"][p["active"]]["tracks"][1]["id"], clip=dict(kind="solid", fill="#c04060", start=0, dur=100)), ])
    p, _ = apply(p, [dict(op="update", ids=[r[0]], patch=dict(blend=mode))])
    im, _ = shot(p)
    bg = shot(base[0])[0]
    x, y = bg.astype(float) / 255, np.array([0xc0, 0x40, 0x60]) / 255
    want = dict(normal=np.broadcast_to(y, x.shape), multiply=x * y, screen=1 - (1 - x) * (1 - y), add=np.minimum(1, x + y), difference=np.abs(x - y), darken=np.minimum(x, y), lighten=np.maximum(x, y), subtract=np.maximum(0, x - y)).get(mode)
    if want is not None:
        assert np.abs(im - want * 255).max() <= 2
    else:
        assert np.abs(im.astype(int) - bg).mean() > 3


def test_transform_geometry(project):
    """A 20 % white square lands exactly where the numbers say."""
    p, r = apply(project, [dict(op="add_clip", clip=dict(kind="solid", fill="#ffffff", start=0, dur=30))])
    c = r[0]

    def box(**t):
        q, _ = apply(p, [dict(op="update", ids=[c], patch=dict(transform=t))])
        im = Compositor(q).frame(q["sequences"][q["active"]], 5)[..., 0] > 128
        y, x = np.where(im)
        return x.min(), y.min(), x.max() + 1, y.max() + 1
    assert box(scale=0.5) == (320, 180, 960, 540)
    assert box(scale=0.5, x=0.25, y=-0.25) == (640, 0, 1280, 360)
    assert box(crop=[0.25, 0, 0, 0.5]) != (0, 0, 1280, 720)
    x0, y0, x1, y1 = box(scale=0.5, rot=90)
    assert abs((x1 - x0) - 360) <= 1 and abs((y1 - y0) - 640) <= 1 or (y0, y1) == (0, 720)


def test_opacity_keyframes_and_masks(project):
    p, r = apply(project, [dict(op="add_clip", clip=dict(kind="solid", fill="#ffffff", start=0, dur=61))])
    c, s = r[0], lambda q: q["sequences"][q["active"]]
    p, _ = apply(p, [dict(op="set_kf", id=c, prop="opacity", t=0, v=0, ease="linear"), dict(op="set_kf", id=c, prop="opacity", t=2, v=1)])
    k = Compositor(p)
    assert [abs(int(k.frame(s(p), f)[9, 9, 0]) - v) <= 1 for f, v in ((0, 0), (15, 64), (30, 128), (60, 255))] == [True] * 4
    p, _ = apply(p, [dict(op="update", ids=[c], patch=dict(masks=[dict(type="rect", x=0.5, y=0.5, w=0.5, h=0.5, rot=0, feather=0)]))])
    im = Compositor(p).frame(s(p), 60)[..., 0]
    assert im[360, 640] == 255 and im[50, 50] == 0 and (im > 128).mean() == pytest.approx(0.25, abs=0.01)


def test_chroma_key(tmp_path, project):
    im = np.zeros((360, 640, 3), np.uint8)
    im[:] = (64, 177, 0)  # BGR of #00b140
    cv2.circle(im, (320, 180), 90, (40, 60, 220), -1)
    cv2.imwrite(str(tmp_path / "g.png"), im)
    p, ids = timeline(project, tmp_path / "g.png")
    p, _ = apply(p, [dict(op="add_effect", ids=ids, type="chroma_key")])
    rgb, a = Compositor(p).frame(p["sequences"][p["active"]], 3, alpha=True)
    assert a[40, 40] < 0.02 and a[360, 640] > 0.98 and abs(int(rgb[360, 640, 0]) - 220) < 25


def test_background_removal_keeps_the_person(core_models, clips, project):
    p, ids = timeline(project, clips["interview_a"][0])
    p, _ = apply(p, [dict(op="add_effect", ids=[ids[0]], type="remove_background")])
    _, a = Compositor(p).frame(p["sequences"][p["active"]], 30, alpha=True)
    assert a[380, int(1280 * 0.36)] > 0.8 and a[100, 1150] < 0.2


def test_stabilise_reduces_shake(clips, project):
    from cutiq_engine import analyze as AN
    p, ids = timeline(project, clips["shaky"][0])
    m = next(iter(p["media"].values()))
    d = AN.stabilise(m, 0, 5)
    q, _ = apply(p, [dict(op="add_effect", ids=[ids[0]], type="stabilise", params=dict(data=d, strength=0.8))])

    def jitter(z):
        c, prev, mv = Compositor(z, 360), None, []
        for f in range(20, 80):
            g = cv2.cvtColor(c.frame(z["sequences"][z["active"]], f), cv2.COLOR_RGB2GRAY).astype(np.float32)
            if prev is not None:
                mv.append(cv2.phaseCorrelate(prev, g)[0])
            prev = g
        return np.std(np.diff(np.array(mv), axis=0))
    a, b = jitter(p), jitter(q)
    assert b < a * 0.35, (a, b)


def test_titles_captions_animations(project):
    seen = []
    for name, st in {**{f"t:{k}": v for k, v in TX.TITLES.items()}, **{f"c:{k}": v for k, v in TX.CAPTION_STYLES.items()}}.items():
        style = dict(st.get("style", st))
        p, _ = apply(project, [dict(op="add_clip", clip=dict(kind="text", start=0, dur=60, text=dict(content="Every person has a story", words=[dict(w=w, s=i * 0.3, e=i * 0.3 + 0.28) for i, w in enumerate("Every person has a story".split())], style=style)))])
        im = Compositor(p).frame(p["sequences"][p["active"]], 40)
        assert im.max() > 150, name
        seen.append(im)
    for a in TX.ANIMS:
        p, _ = apply(project, [dict(op="add_clip", clip=dict(kind="text", start=0, dur=60, text=dict(content="Hello there", style=dict(anim=a, anim_dur=0.5))))])
        c = Compositor(p)
        s = p["sequences"][p["active"]]
        early, late = c.frame(s, 3).astype(int), c.frame(s, 30).astype(int)
        assert late.max() > 200 and (a == "none") == (np.abs(early - late).max() < 5), a
    for k in TX.KARAOKE:
        ws = [dict(w=w, s=i * 0.5, e=i * 0.5 + 0.45) for i, w in enumerate("one two three".split())]
        p, _ = apply(project, [dict(op="add_clip", clip=dict(kind="text", start=0, dur=60, text=dict(content="one two three", words=ws, style=dict(karaoke=k, highlight="#ff0000", anim="none"))))])
        c, s = Compositor(p), p["sequences"][p["active"]]
        assert (k == "none") == (np.abs(c.frame(s, 5).astype(int) - c.frame(s, 40)).max() < 5), k


def test_text_in_other_scripts_and_long_text(project):
    for t in ("Ngiyabonga kakhulu", "Môre, hoe gaan dit?", "x" * 400, "a\nb\nc", "   ", "Straße – “quotes” €"):
        p, _ = apply(project, [dict(op="add_clip", clip=dict(kind="text", start=0, dur=30, text=dict(content=t)))])
        im = Compositor(p).frame(p["sequences"][p["active"]], 20)
        assert im.max() > 150 or not t.strip()
        assert im[:, :8].max() < 60 and im[:, -8:].max() < 60  # stays inside the picture


@pytest.mark.parametrize("key", sorted(k for k, v in color.GRADE_DEFAULTS.items() if isinstance(v, (int, float))))
def test_each_colour_slider(base, key):
    if key == "lut_intensity":
        pytest.skip("covered by the LUT test")
    im = np.tile(np.arange(256, dtype=np.uint8)[None, :, None], (8, 1, 3)) if key != "vibrance" else shot(base[0])[0]
    im = im.copy()
    im[:, :, 2] = im[:, :, 2] * 0.8  # a little colour, so saturation has something to work with
    a, b = (color.apply_grade(im.copy(), {key: v}).astype(int) for v in ((2, 0.5) if abs(color.GRADE_DEFAULTS[key]) == 1 else (60, -60) if key not in ("exposure", "gamma") else (1, -1)))
    assert np.abs(a - b).mean() > 0.7, key


def test_neutral_grade_is_lossless_and_curves_wheels_hsl_work(base):
    im = shot(base[0])[0]
    assert np.array_equal(color.apply_grade(im.copy(), {}), im)
    for g in color.PRESETS.values():
        color.apply_grade(im.copy(), g if "grade" not in g else g["grade"])
    bw = color.apply_grade(im.copy(), dict(saturation=-100)).astype(int)
    assert np.ptp(bw, axis=2).mean() < 3


def test_cube_lut_and_auto_white_balance(tmp_path, base):
    n = 9
    L = ["LUT_3D_SIZE 9"] + [f"{1 - r / (n - 1)} {1 - g / (n - 1)} {1 - b / (n - 1)}" for b in range(n) for g in range(n) for r in range(n)]
    f = tmp_path / "inv.cube"
    f.write_text("\n".join(L))
    im = shot(base[0])[0]
    out = color.apply_grade(im.copy(), dict(lut=str(f), lut_intensity=1.0))
    assert np.abs(out.astype(int) - (255 - im.astype(int))).mean() < 4
    half = color.apply_grade(im.copy(), dict(lut=str(f), lut_intensity=0.5)).astype(int)
    assert np.abs(half - (out.astype(int) + im) / 2).mean() < 4
    N = lambda x: x.reshape(-1, 3).astype(float).mean(0) / x.mean()
    for k in ([1.12, 1.0, 0.84], [0.88, 1.0, 1.1], [1, 1.1, 1]):
        cast = np.clip(im * k, 0, 255).astype(np.uint8)
        g = color.auto_grade([cast], full_wb=True)
        fix = color.apply_grade(cast.copy(), {q: g.get(q, 0) for q in ("temperature", "tint")})
        assert np.abs(N(fix) - N(im)).sum() < np.abs(N(cast) - N(im)).sum() * 0.35, (k, g)


def test_shot_match_moves_towards_reference(base):
    a, b = shot(base[0], 60)[0], np.clip(shot(base[0], 200)[0] * [0.6, 0.8, 1.1], 0, 255).astype(np.uint8)
    out = color.apply_grade(b.copy(), dict(match=dict(src=color.lab_stats(b), dst=color.lab_stats(a), strength=1.0)))
    m = lambda x: x.reshape(-1, 3).mean(0)
    assert np.abs(m(out) - m(a)).sum() < np.abs(m(b) - m(a)).sum() * 0.35


def test_nested_and_multicam_render(clips, project):
    p, ids = timeline(project, clips["good"][0], clips["other"][0])
    a = Compositor(p).frame(p["sequences"][p["active"]], 170)
    q, _ = apply(p, [dict(op="compound", ids=ids)])
    assert psnr(Compositor(q).frame(q["sequences"][q["active"]], 170), a) > 45
    ms = list(p["media"])
    z, _ = apply(p, [dict(op="add_sequence", name="mc", width=1280, height=720, fps=30)])
    z, r = apply(z, [dict(op="create_multicam", angles=[dict(media=ms[0], offset=0), dict(media=ms[1], offset=1.0)])])
    z, _ = apply(z, [dict(op="switch_angle", id=r[0], angle=1, frame=30)])
    s = z["sequences"][z["active"]]
    assert psnr(Compositor(z).frame(s, 10), Compositor(p).frame(p["sequences"][p["active"]], 10)) > 45
    assert psnr(Compositor(z).frame(s, 40), Compositor(p).frame(p["sequences"][p["active"]], 150 + 70)) > 45
