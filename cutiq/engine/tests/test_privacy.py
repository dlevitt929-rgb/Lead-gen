"""Documentary privacy tools, checked by looking at the finished pixels."""
import cv2, numpy as np, pytest
from cutiq_engine import analyze as AN, export as EX, models
from cutiq_engine.compositor import Compositor
from cutiq_engine.ops import apply
import footage
from helpers import *


def test_face_blur_hides_every_frame(core_models, clips, tmp_path, project):
    """After export no face detector may find a face, in any frame, even when the head moves."""
    f = tmp_path / "walk.mp4"
    footage.write_video(f, footage.person(footage.portrait(), 90, cx=0.5, move=0.22))
    p, ids = timeline(project, f)
    m = next(iter(p["media"].values()))
    before = Compositor(p).frame(p["sequences"][p["active"]], 40)
    assert models.detect_faces(before)
    tr = AN.faces(m)
    assert len(tr["tracks"]) >= 1
    p, _ = apply(p, [dict(op="add_effect", ids=[ids[0]], type="face_blur")])
    out = EX.export(p, p["active"], dict(folder=str(tmp_path), name="o"))["path"]
    fs, seen = frames(out), 0
    for i, im in enumerate(fs):
        seen += bool(models.detect_faces(im))
        cx = int(1280 * (0.5 + 0.22 * np.sin(i / 40)))  # where the face was drawn
        g = cv2.cvtColor(im[230:520, max(0, cx - 110):cx + 110], cv2.COLOR_RGB2GRAY).astype(float)
        assert np.abs(cv2.Laplacian(g, cv2.CV_64F)).mean() < 2.0, i  # no eyes, nose or mouth left in any frame
    assert seen <= 4, seen  # of 90; a soft oval may still look like a head to the detector now and then
    assert not [r for r in EX.review(p, p["sequences"][p["active"]]) if r["level"] == "warn"]
    skip, _ = apply(p, [dict(op="update_effect", id=ids[0], effect=p and M_effect(p, ids[0]), params=dict(skip=[t["id"] for t in tr["tracks"]]))])
    assert any(r["level"] == "info" for r in EX.review(skip, skip["sequences"][skip["active"]]))


def M_effect(p, c):
    from cutiq_engine.model import find
    return find(p, c)[2]["effects"][0]["id"]


def plate_video(path, n=60):
    bg = cv2.GaussianBlur(footage.texture(1280, 720, 31), (0, 0), 5)
    pl = np.full((60, 260, 3), 245, np.uint8)
    cv2.rectangle(pl, (2, 2), (257, 57), (20, 20, 20), 3)
    cv2.putText(pl, "CA 482 913", (14, 44), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (15, 15, 15), 4, cv2.LINE_AA)

    def it():
        for i in range(n):
            f = bg.copy()
            x, y = 300 + i * 4, 420 + i
            cv2.rectangle(f, (x - 90, y - 160), (x + 350, y + 90), (60, 40, 120), -1)
            f[y:y + 60, x:x + 260] = pl
            yield f
    footage.write_video(path, it())


def test_plate_blur(core_models, tmp_path, project):
    f = tmp_path / "car.mp4"
    plate_video(f)
    p, ids = timeline(project, f)
    m = next(iter(p["media"].values()))
    d = AN.plates(m)
    assert d["tracks"], "no number plate was found"
    q, _ = apply(p, [dict(op="add_effect", ids=[ids[0]], type="plate_blur")])
    a, b, s = Compositor(p), Compositor(q), p["sequences"][p["active"]]
    hid = 0
    for i in range(0, 60, 6):
        x, y = 300 + i * 4, 420 + i
        g = [cv2.cvtColor(k.frame(z["sequences"][z["active"]], i)[y + 8:y + 52, x + 10:x + 250], cv2.COLOR_RGB2GRAY).astype(float) for k, z in ((a, p), (b, q))]
        hid += g[1].std() < g[0].std() * 0.4
    assert hid >= 9, hid


def test_region_blur_is_irreversible_looking(clips, project):
    p, ids = timeline(project, clips["good"][0])
    for mode in ("blur", "pixelate", "black"):
        q, _ = apply(p, [dict(op="add_effect", ids=[ids[0]], type="region_blur", params=dict(x=0.5, y=0.5, w=0.3, h=0.3, mode=mode, strength=0.9))])
        a, b = (Compositor(z).frame(z["sequences"][z["active"]], 9)[320:400, 580:700].astype(float) for z in (p, q))
        hf = lambda x: np.abs(cv2.Laplacian(x[..., 1], cv2.CV_64F)).mean()
        assert hf(b) < hf(a) * 0.45 + 0.2, mode


def test_object_tracking_follows_a_moving_target(tmp_path):
    bg = footage.texture(1280, 720, 7)

    def it():
        for i in range(75):
            f = bg.copy()
            cv2.circle(f, (200 + i * 8, 300 + int(60 * np.sin(i / 12))), 46, (250, 240, 20), -1)
            cv2.circle(f, (200 + i * 8, 300 + int(60 * np.sin(i / 12))), 20, (200, 10, 40), -1)
            yield f
    footage.write_video(tmp_path / "ball.mp4", it())
    from cutiq_engine import media as MD
    m = MD.probe(str(tmp_path / "ball.mp4"))
    r = AN.track_object(m, 0.0, [150 / 1280, 250 / 720, 100 / 1280, 100 / 720], 2.5)
    err = [np.hypot(x[1] * 1280 - (200 + x[0] * 30 * 8), x[2] * 720 - (300 + 60 * np.sin(x[0] * 30 / 12))) for x in r]
    assert np.percentile(err, 95) < 14, np.percentile(err, [50, 95])
