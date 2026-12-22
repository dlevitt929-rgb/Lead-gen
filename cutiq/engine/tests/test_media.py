"""Importing real files in many formats, including the kinds an iPhone 15 Pro records."""
import hashlib, os, shutil
import cv2, numpy as np, pytest
from cutiq_engine import media as MD
from cutiq_engine.compositor import Compositor
import footage
from footage import ff, read_code
from helpers import *


@pytest.fixture(scope="module")
def d(tmp_path_factory):
    return tmp_path_factory.mktemp("media")


SRC = ["-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-f", "lavfi", "-i", "sine=440:d=2"]


@pytest.mark.parametrize("ext,args", [
    ("mp4", ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"]), ("mov", ["-c:v", "prores_ks", "-profile:v", "3", "-c:a", "pcm_s16le"]), ("mov", ["-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1", "-c:a", "aac", "-x265-params", "log-level=error"]),
    ("mkv", ["-c:v", "libx264", "-c:a", "flac"]), ("webm", ["-c:v", "libvpx-vp9", "-c:a", "libopus"]), ("avi", ["-c:v", "mpeg4", "-c:a", "libmp3lame"]), ("m4v", ["-c:v", "libx264", "-c:a", "aac"])])
def test_video_formats(d, ext, args):
    f = d / f"v{abs(hash(tuple(args)))}.{ext}"
    ff(*SRC, *args, "-shortest", f)
    m = MD.probe(str(f))
    assert m["kind"] == "video" and (m["width"], m["height"]) == (640, 360) and m["duration"] == pytest.approx(2, abs=0.1) and m["fps"] == pytest.approx(30, abs=0.01) and m["has_audio"]
    r = MD.FrameReader(str(f), 360, m["space"])
    im = r.get(1.0)
    r.close()
    assert im.shape == (360, 640, 3) and im.std() > 30
    ref = d / "ref.png"
    ff("-ss", "1", "-i", f, "-frames:v", "1", ref)
    assert psnr(im, cv2.imread(str(ref))[..., ::-1]) > 27  # same picture and colours as ffmpeg decodes
    assert len(MD.waveform(dict(m, id="x"))) == pytest.approx(200, abs=8)


@pytest.mark.parametrize("ext,args", [("wav", []), ("mp3", ["-c:a", "libmp3lame"]), ("m4a", ["-c:a", "aac"]), ("aac", ["-c:a", "aac"]), ("flac", []), ("ogg", ["-c:a", "libvorbis"])])
def test_audio_formats(d, ext, args):
    f = d / f"a.{ext}"
    ff("-f", "lavfi", "-i", "sine=440:d=2:r=44100", *args, f)
    m = MD.probe(str(f))
    assert m["kind"] == "audio" and m["has_audio"] and m["duration"] == pytest.approx(2, abs=0.12)
    x = MD.read_audio(MD.conform_audio(m), 0.5, 1.0)[:, 0]
    assert abs(np.argmax(np.abs(np.fft.rfft(x))) - 440) <= 1


def test_photos(d):
    im = np.zeros((300, 400, 3), np.uint8)
    im[:, :200] = (200, 30, 30)
    from PIL import Image
    import pillow_heif
    pillow_heif.register_heif_opener()
    for ext in ("jpg", "png", "webp", "tiff", "bmp", "heic"):
        f = d / f"p.{ext}"
        Image.fromarray(im).save(f)
        m = MD.probe(str(f))
        q = MD.load_image(str(f), 300)
        assert m["kind"] == "image" and (m["width"], m["height"]) == (400, 300) and abs(int(q[150, 100, 0]) - 200) < 8 and q[150, 300, 0] < 10
    ex = Image.Exif()
    ex[0x0112] = 6  # phone held upright
    Image.fromarray(im).save(d / "rot.jpg", exif=ex)
    m = MD.probe(str(d / "rot.jpg"))
    assert (m["width"], m["height"]) == (300, 400) and MD.load_image(str(d / "rot.jpg"), 400)[100, 150, 0] > 150


def test_phone_rotation(d):
    """A portrait phone clip is stored sideways with a rotation tag."""
    a, b = d / "flat.mp4", d / "upright.mov"
    footage.write_video(a, footage.pan(footage.texture(seed=4), 20, 640, 360))
    ff("-display_rotation", "-90", "-i", a, "-c", "copy", b)
    m = MD.probe(str(b))
    ff("-i", b, "-frames:v", "1", d / "up.png")  # ffmpeg applies the tag itself
    ref = cv2.imread(str(d / "up.png"))[..., ::-1]
    r = MD.FrameReader(str(b), m["height"], m["space"])
    im = r.get(0)
    r.close()
    assert (m["width"], m["height"]) == (360, 640) and im.shape == ref.shape and psnr(im, ref) > 30


def test_variable_frame_rate_stays_in_sync(d):
    """Phones record variable frame rates. A frame must appear at its own time stamp, not at index / fps."""
    a, b = d / "c.mp4", d / "vfr.mp4"
    footage.write_video(a, footage.frame_code(120))
    ff("-i", a, "-vf", "select='not(between(n,30,59)*mod(n,3))'", "-fps_mode", "vfr", "-c:v", "libx264", "-crf", "15", b)
    m = MD.probe(str(b))
    r = MD.FrameReader(str(b), 240, m["space"])
    got = [read_code(r.get(t + 0.001)) for t in (0, 0.5, 1.0, 1.1, 1.2, 1.9, 2.0, 3.0, 3.9)]
    r.close()
    assert m["vfr"] and got == [0, 15, 30, 33, 36, 57, 60, 90, 117]


@pytest.mark.parametrize("trc,name", [("arib-std-b67", "hlg"), ("smpte2084", "pq")])
def test_hdr_becomes_natural_sdr(d, trc, name):
    """HDR: mid grey must land in the middle, whites must stay bright, and nothing may look washed out."""
    f = d / f"{name}.mov"
    v = dict(hlg=(0.38, 0.75), pq=(0.38, 0.58))[name]  # signal levels of a grey card and of diffuse white (BT.2408)
    ff("-f", "lavfi", "-i", f"color=black:s=640x360:d=1:r=30,format=yuv420p10le,geq=lum='64+876*if(lt(X,213),0,if(lt(X,426),{v[0]},{v[1]}))':cb=512:cr=512", "-c:v", "libx265", "-crf", "10", "-tag:v", "hvc1",
       "-x265-params", f"log-level=error:colorprim=bt2020:transfer={trc}:colormatrix=bt2020nc", "-color_primaries", "bt2020", "-color_trc", trc, "-colorspace", "bt2020nc", f)
    m = MD.probe(str(f))
    r = MD.FrameReader(str(f), 360, m["space"])
    im = r.get(0.5).astype(int)
    r.close()
    bk, gr, wh = (im[180, x].mean() for x in (100, 320, 540))
    assert m["space"] == name and bk < 12 and 85 < gr < 150 and 205 < wh <= 255 and np.ptp(im[180, 320]) < 6


def test_apple_log_is_normalised(d):
    from cutiq_engine import color
    f = d / "log.mov"
    grey = 0.4885  # Apple Log code value of 18 % grey
    ff("-f", "lavfi", "-i", f"color=black:s=320x180:d=0.5:r=30,format=yuv422p10le,geq=lum='64+876*{grey}':cb=512:cr=512", "-c:v", "prores_ks", "-profile:v", "3", "-color_primaries", "bt2020", "-colorspace", "bt2020nc", f)
    r = MD.FrameReader(str(f), 180, "applelog")
    v = r.get(0.2)[90, 160].mean()
    r.close()
    assert 95 < v < 145


def test_awkward_names_duplicates_and_broken_files(d, project, clips):
    f = d / "ma vidéo – 视频 (1) 'x' %d.mp4"
    shutil.copy(clips["code"][0], f)
    m = MD.probe(str(f))
    assert m["name"].startswith("ma vidéo") and m["fp"] == MD.probe(str(clips["code"][0]))["fp"]
    assert len(MD.thumbnail(m, 1, 90)) > 500 and MD.conform_audio(m).exists()
    for n, b in (("broken.mp4", b"not a video" * 1000), ("empty.mov", b""), ("cut.mp4", open(clips["good"][0], "rb").read()[:200000]), ("x.txt", b"hi")):
        (d / n).write_bytes(b)
        with pytest.raises(ValueError):
            MD.probe(str(d / n))


def test_missing_media_shows_a_placeholder(d, project, clips):
    f = d / "gone.mp4"
    shutil.copy(clips["good"][0], f)
    p, _ = timeline(project, f)
    os.unlink(f)
    c = Compositor(p)
    im = c.frame(p["sequences"][p["active"]], 10)
    assert im.shape == (720, 1280, 3) and c.warnings and im.std() > 1


def test_proxies_show_the_same_frames(d, clips):
    m = MD.probe(str(clips["code"][0]))
    f = MD.make_proxy(m)
    r = MD.FrameReader(str(f), 240, "rec709")
    assert [read_code(r.get(i / 30 + 0.001)) for i in (0, 1, 29, 150, 299, 77)] == [0, 1, 29, 150, 299, 77]
    r.close()


def test_original_files_are_never_changed(clips, project):
    h = lambda f: hashlib.sha256(open(f, "rb").read()).hexdigest()
    a = {k: (h(v[0]), os.path.getmtime(v[0])) for k, v in clips.items()}
    for k, v in clips.items():
        m = MD.probe(str(v[0]))
        MD.thumbnail(m, 1, 90)
        if m["has_audio"]:
            MD.waveform(m)
    assert a == {k: (h(v[0]), os.path.getmtime(v[0])) for k, v in clips.items()}
