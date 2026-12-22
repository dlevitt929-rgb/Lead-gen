"""The exported file is decoded again and compared with what was asked for."""
import threading, time
import numpy as np, pytest
from cutiq_engine import export as EX, subtitles as SUB, text as TX
from cutiq_engine.compositor import Compositor
from cutiq_engine.config import Cancelled
from cutiq_engine.ops import apply
from footage import read_code
from helpers import *

G = lambda f: f[..., :3]


@pytest.fixture()
def out(tmp_path):
    return lambda p, **o: EX.export(p, p["active"], dict(dict(folder=str(tmp_path), name="t", quality=85), **o))


@pytest.fixture()
def coded(clips, project):
    """320x240 clip whose frames carry their own number, with a beep on every second."""
    p, _ = apply(project, [dict(op="update_sequence", patch=dict(width=320, height=240))])
    return timeline(p, clips["code"][0])


def test_every_frame_and_beep_is_in_place(coded, out):
    """Cut 2 s out of the middle: frames 0-89 then 150-299, checked one by one, and beeps still on the right frames."""
    p, _ = apply(coded[0], [dict(op="remove_range", a=90, b=150)])
    f = out(p)["path"]
    got = [read_code(x) for x in frames(f)]
    assert got == [*range(90), *range(150, 300)]
    assert beep_times(f)[:7] == pytest.approx([1, 2, 3, 4, 5, 6, 7], abs=0.012)
    s = ffprobe(f)
    assert stream(f)["codec_name"] == "h264" and stream(f)["pix_fmt"] == "yuv420p" and stream(f)["color_space"] == "bt709" and float(s["format"]["duration"]) == pytest.approx(8, abs=0.05)


def test_export_matches_preview(clips, project, out):
    p, ids = timeline(project, clips["good"][0], clips["other"][0])
    p, _ = apply(p, [dict(op="update", ids=[ids[0]], patch=dict(color=dict(exposure=0.3, saturation=20), transform=dict(rot=6, scale=1.2))), dict(op="add_effect", ids=[ids[1]], type="vignette"), dict(op="set_transition", id=ids[1], transition=dict(type="dissolve", dur=20)),
                     dict(op="add_clip", clip=dict(kind="text", start=30, dur=90, text=dict(content="Hello world")))])
    fs = frames(out(p, quality=100)["path"])
    s, c = p["sequences"][p["active"]], Compositor(p)
    assert len(fs) == 300
    for f in (0, 45, 100, 152, 160, 250):
        assert psnr(fs[f], c.frame(s, f)) > 33, f
    lo = Compositor(p, 360, proxies=True)  # and the low-resolution preview is the same composition
    import cv2
    for f in (45, 155):
        assert psnr(cv2.resize(fs[f], (640, 360), interpolation=cv2.INTER_AREA), lo.frame(s, f)) > 25, f


@pytest.mark.parametrize("fmt,codec,pix,audio", [("hevc", "hevc", "yuv420p", "aac"), ("mov", "prores", "yuv422p10le", "pcm_s16le"), ("mov_alpha", "prores", "yuva444p", "pcm_s16le"), ("webm", "vp9", "yuv420p", "opus"), ("gif", "gif", None, None),
                                                 ("wav", None, None, "pcm_s24le"), ("mp3", None, None, "mp3"), ("m4a", None, None, "aac"), ("flac", None, None, "flac")])
def test_formats(coded, out, fmt, codec, pix, audio):
    f = out(coded[0], format=fmt, range=[30, 60])["path"]
    v, a = stream(f), stream(f, "audio")
    if codec:
        assert v["codec_name"] == codec and (not pix or v["pix_fmt"].startswith(pix))
        got = [read_code(x) for x in frames(f)]
        assert got == list(range(30, 60)) or fmt == "gif" and len(got) >= 28 and got[0] == 30
    else:
        assert not v
    assert (a or {}).get("codec_name") == audio
    if audio:
        assert float(a.get("duration") or ffprobe(f)["format"]["duration"]) == pytest.approx(1, abs=0.06)


def test_transparent_export(project, out):
    p, _ = apply(project, [dict(op="add_clip", clip=dict(kind="text", start=0, dur=12, text=dict(content="ALPHA", style=dict(size=200))))])
    import av
    for fmt in ("mov_alpha",):
        with av.open(out(p, format=fmt)["path"]) as c:
            a = next(c.decode(video=0)).to_ndarray(format="rgba")[..., 3]
        assert a[5, 5] == 0 and a.max() > 250 and 0.005 < (a > 128).mean() < 0.4


@pytest.mark.parametrize("w,h,fps", [(1280, 720, 24), (3840, 2160, 30), (720, 1280, 60), (640, 360, 29.97)])
def test_sizes_and_frame_rates(clips, project, out, w, h, fps):
    p, _ = timeline(project, clips["good"][0])
    f = out(p, width=w, height=h, fps=fps, range=[0, 15])["path"]
    v = stream(f)
    n, d = map(int, v["r_frame_rate"].split("/"))
    assert (v["width"], v["height"]) == (w, h) and n / d == pytest.approx(fps, abs=0.02) and len(frames(f)) == pytest.approx(0.5 * fps, abs=1)


def test_speed_change_shows_the_right_frames(coded, out):
    p, ids = coded
    q, _ = apply(p, [dict(op="set_speed", ids=[ids[0]], speed=2.0)])
    f = out(q, range=[0, 60])["path"]
    assert [read_code(x) for x in frames(f)] == list(range(0, 120, 2))
    assert beep_times(f)[:3] == pytest.approx([0.5, 1.0, 1.5], abs=0.03)
    q, _ = apply(p, [dict(op="update", ids=[ids[0]], patch=dict(reverse=True))])
    assert [read_code(x) for x in frames(out(q, range=[0, 12])["path"])] == list(range(299, 287, -1))


def test_never_overwrites_and_cancel_leaves_nothing(coded, out, tmp_path):
    a, b = out(coded[0], range=[0, 5])["path"], out(coded[0], range=[0, 5])["path"]
    assert a != b and len(list(tmp_path.iterdir())) == 2
    ev = threading.Event()
    threading.Timer(1.0, ev.set).start()
    t = time.time()
    with pytest.raises(Cancelled):
        EX.export(coded[0], coded[0]["active"], dict(folder=str(tmp_path), name="c", width=1920, height=1440, fps=60), ev)
    assert time.time() - t < 6 and len(list(tmp_path.iterdir())) == 2


def test_bitrate_and_estimate(clips, project, out):
    p, _ = timeline(project, clips["good"][0])
    e = EX.estimate(p["sequences"][p["active"]], dict(bitrate=6))
    r = out(p, bitrate=6)
    assert r["bytes"] == pytest.approx(e["bytes"], rel=0.45)


def test_loudness_target(clips, project, out):
    from cutiq_engine.audio import loudness
    p, _ = timeline(project, clips["interview_b"][0])
    x = sound(out(p, format="wav", loudness=-16)["path"])
    assert loudness([x.astype(np.float32)])["lufs"] == pytest.approx(-16, abs=0.6)


def test_subtitles_round_trip(project, out):
    subs = [dict(s=1.0, e=2.5, text="First line"), dict(s=3.0, e=4.2, text="Çava? – ok")]
    p, _ = apply(project, [dict(op="set_captions", clips=SUB.to_clips(subs, 30, TX.CAPTION_STYLES["Clean"], 0.36))])
    r = out(p, subtitles="srt", captions=False)
    for fmt in ("srt", "vtt"):
        back = SUB.parse(SUB.dump(p["sequences"][p["active"]], fmt))
        assert [b["text"] for b in back] == [q["text"] for q in subs] and np.allclose([[b["s"], b["e"]] for b in back], [[1, 2.5], [3, 4.2]], atol=0.04)
    assert "Çava? – ok" in open(r["files"][1], encoding="utf-8").read()
    im = frames(r["path"])[45]
    assert im.max() < 20  # captions left out of the picture
    im = frames(out(p)["path"])[45]
    assert im.max() > 200


def test_interchange(coded):
    import xml.etree.ElementTree as ET
    p, _ = apply(coded[0], [dict(op="remove_range", a=90, b=150)])
    s = p["sequences"][p["active"]]
    e = SUB.edl(p, s)
    assert "00:00:05:00" in e and e.count("AA/V") + e.count(" V ") >= 2
    x = ET.fromstring(SUB.fcpxml7(p, s).split("?>", 1)[1].split(">", 1)[1] if "<!DOCTYPE" in SUB.fcpxml7(p, s) else SUB.fcpxml7(p, s))
    v = x.findall(".//video/track/clipitem")
    assert [(int(c.find("start").text), int(c.find("end").text), int(c.find("in").text)) for c in v] == [(0, 90, 0), (90, 240, 150)]


def test_export_warnings(clips, project):
    p, ids = timeline(project, clips["interview_a"][0])
    m = next(iter(p["media"]))
    p, _ = apply(p, [dict(op="update_media", id=m, patch=dict(private=True, consent="pending")), dict(op="add_effect", ids=[ids[0]], type="face_blur")])
    t = " ".join(r["text"] for r in EX.review(p, p["sequences"][p["active"]]))
    assert "private" in t and "Consent" in t and "tracked" in t


def test_an_unexpected_error_does_not_hang_the_export(coded, out, monkeypatch):
    """Windows can refuse to delete a file that is still open; that once left the export waiting for ever."""
    def broken(*a):
        yield bytes(1280 * 720 * 3)
        raise PermissionError("file in use")
    monkeypatch.setattr(EX, "_frames", broken)
    with pytest.raises(RuntimeError, match="file in use"):
        out(coded[0])
