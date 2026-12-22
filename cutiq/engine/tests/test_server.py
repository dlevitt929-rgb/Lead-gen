"""The real server process, driven over HTTP and WebSocket exactly as the interface does."""
import asyncio, io, json, os, struct, subprocess, sys, time
from pathlib import Path
import aiohttp, numpy as np, pytest, soundfile as sf
from cutiq_engine import analyze as AN, media as MD
from conftest import CACHE
import footage

KEY = "test-key"


@pytest.fixture(scope="module")
def srv(tmp_path_factory, core_models):
    d = tmp_path_factory.mktemp("srv")
    (d / "models").symlink_to(CACHE / "models")
    ui = d / "ui"
    ui.mkdir()
    (ui / "index.html").write_text("<h1>hi</h1>")
    (d / "secret.txt").write_text("secret")
    q = subprocess.Popen([sys.executable, "-m", "cutiq_engine", "--ui", str(ui)], stdout=subprocess.PIPE, stderr=open(d / "err", "w"), text=True, env=dict(os.environ, CUTIQ_DATA=str(d), CUTIQ_TOKEN=KEY, PYTHONPATH=str(Path(__file__).parent.parent)))
    port = int(q.stdout.readline().split()[1])
    import urllib.request, urllib.error

    class S:
        base, dir = f"http://127.0.0.1:{port}", d

        def raw(self, path, data=None, key=KEY, **h):
            r = urllib.request.Request(self.base + path, data, dict({"X-Cutiq": key, "Content-Type": "application/json"}, **h))
            try:
                with urllib.request.urlopen(r, timeout=60) as f:
                    return f.status, f.read(), f.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read(), e.headers

        def call(self, name, /, **a):
            st, b, _ = self.raw(f"/api/{name}", json.dumps(a).encode())
            j = json.loads(b)
            if st != 200:
                raise ValueError(j["error"])
            return j["ok"]

        def wait(self, job, timeout=90):
            t = time.time()
            while time.time() - t < timeout:
                j = next((x for x in self.call("boot")["jobs"] if x["id"] == job), None)
                if j and j["state"] not in ("queued", "running"):
                    assert j["state"] == "done", j
                    return j.get("result")
                time.sleep(0.15)
            raise AssertionError("job timed out")
    s = S()
    s.call("settings", patch=dict(export_dir=str(d / "out"), autosave_seconds=1))
    yield s
    s.raw("/api/quit", b"{}")
    assert q.wait(20) == 0
    assert not (d / "session.lock").exists()
    err = (d / "err").read_text()
    assert "Traceback" not in err, err[-3000:]


@pytest.fixture(scope="module")
def proj(srv, clips):
    srv.call("project.new", name="Server test", width=1280, height=720)
    r = srv.wait(srv.call("import", paths=[str(clips[k][0]) for k in ("code", "good", "other")]))
    assert len(r["ids"]) == 3 and not r["errors"]
    return r["ids"]


def P(srv):
    p = srv.call("boot")["project"]
    return p, p["sequences"][p["active"]]


def test_only_the_app_can_talk_to_it(srv):
    assert srv.raw("/api/boot", b"{}", key="wrong")[0] == 401
    assert srv.raw("/api/boot", b"{}", Host="evil.example")[0] == 403
    assert srv.raw("/", key="")[0] == 200
    for p in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt"):
        assert b"secret" not in srv.raw(p)[1]
    assert srv.raw("/api/nope", b"{}")[0] == 400 and srv.raw("/api/op", b'{"wrong":1}')[0] == 400


def test_edit_undo_and_frames(srv, proj):
    srv.call("op", ops=[dict(op="add_media", media=proj[0])], label="Add clip")
    st, b, h = srv.raw("/api/frame?f=77")
    import cv2
    im = cv2.imdecode(np.frombuffer(b, np.uint8), 1)
    assert st == 200 and im.shape[0] in (540, 720)
    H, W = im.shape[:2]
    w = H * 320 // 240
    assert footage.read_code(cv2.resize(im[:, (W - w) // 2:(W + w) // 2], (320, 240))) == 77
    assert srv.call("undo") == "Add clip" and not [c for t in P(srv)[1]["tracks"] for c in t["clips"]]
    assert srv.call("redo") == "Add clip"
    assert cv2.imdecode(np.frombuffer(srv.raw("/api/frame?f=5&h=90")[1], np.uint8), 1).shape[0] == 90
    with pytest.raises(ValueError):
        srv.call("op", ops=[dict(op="delete", ids=["nope"]), dict(op="nope")])


def test_sound_waveform_thumbnail(srv, proj):
    x, sr = sf.read(io.BytesIO(srv.raw("/api/audio?t=1&d=0.5")[1]))
    assert sr == 48000 and x.shape == (24000, 2) and np.abs(x[:2000]).max() > 0.3 and np.abs(x[8000:]).max() < 0.05
    assert len(srv.raw(f"/api/wave?m={proj[0]}")[1]) == pytest.approx(1000, abs=10)
    assert srv.raw(f"/api/thumb?m={proj[1]}&t=1&h=90")[1][:2] == b"\xff\xd8"
    assert srv.call("scopes", frame=10)["histogram" if "histogram" in srv.call("scopes", frame=10) else next(iter(srv.call("scopes", frame=10)))]


def test_playback_stream(srv, proj):
    async def go():
        got, t0 = [], time.time()
        async with aiohttp.ClientSession() as s, s.ws_connect(f"{srv.base}/ws?k={KEY}") as w:
            await w.send_json(dict(type="play", frame=30, rate=1, gen=7))
            while time.time() - t0 < 3:
                await w.send_json(dict(type="clock", frame=30 + (time.time() - t0) * 30))
                try:
                    m = await asyncio.wait_for(w.receive(), 0.03)
                except asyncio.TimeoutError:
                    continue
                if m.type == aiohttp.WSMsgType.BINARY:
                    gen, n = struct.unpack("<II", m.data[:8])
                    got.append((gen, n, time.time() - t0))
            await w.send_json(dict(type="stop"))
        return got
    g = asyncio.run(go())
    n = [x[1] for x in g]
    assert g and all(x[0] == 7 for x in g) and n == sorted(set(n)) and n[0] == 30
    assert len(n) > 75, len(n)  # about 90 frames are due in 3 seconds
    assert all(f <= 30 + t * 30 + 20 for _, f, t in g)


def test_audio_job_progress_export_and_cancel(srv, proj):
    p, s = P(srv)
    j = srv.call("export.start", items=[dict(seq=s["id"], options=dict(range=[0, 60], name="via server"))])[0]
    r = srv.wait(j)
    assert os.path.getsize(r["path"]) > 10000 and str(srv.dir / "out") in r["path"]
    j = srv.call("export.start", items=[dict(seq=s["id"], options=dict(width=3840, height=2160, fps=60, name="big"))])[0]
    time.sleep(1.5)
    srv.call("jobs.cancel", id=j)
    t = time.time()
    while next(x for x in srv.call("boot")["jobs"] if x["id"] == j)["state"] in ("running", "queued"):
        assert time.time() - t < 10
        time.sleep(0.1)
    assert next(x for x in srv.call("boot")["jobs"] if x["id"] == j)["state"] == "cancelled" and not list((srv.dir / "out").glob("big*"))


def test_auto_edit_from_a_prompt(srv, proj):
    b = srv.call("brief.parse", prompt="Make a 6 second travel video with upbeat music and one reel")
    assert b["duration"] == 6
    r = srv.wait(srv.call("auto.create", brief=dict(b, prompt="Make a 6 second travel video", media=proj[1:], variants=3)))
    assert len(r["sequences"]) >= 3
    p, s = P(srv)
    assert s["id"] == r["sequences"][0]["id"] and any(t["role"] == "music" and t["clips"] for t in s["tracks"])
    assert srv.call("auto.candidates", brief=dict(media=proj[1:], styles=["travel"]))
    pl = srv.call("chat.plan", text="make it black and white")
    srv.call("chat.apply", plan=pl)
    assert srv.call("undo").startswith("Assistant")
    srv.call("chat.apply", plan=srv.call("chat.plan", text="undo the last ai edit"))
    assert P(srv)[1]["id"] != s["id"]


def test_tools(srv, proj):
    p, s = P(srv)
    c = next(c for t in s["tracks"] if t["role"] == "main" for c in t["clips"])
    srv.call("op", ops=[dict(op="add_media", media=proj[1], start=300), dict(op="add_media", media=proj[2], start=450)])
    v = [c["id"] for t in P(srv)[1]["tracks"] if t["role"] == "main" for c in t["clips"]]
    assert srv.call("colour.auto", ids=v) == 3 and srv.call("colour.match", reference=v[1], ids=v) == 2
    srv.wait(srv.call("stabilise", clip=v[2]))
    srv.wait(srv.call("track.object", clip=v[1], box=[0.4, 0.4, 0.2, 0.2], frame=300, target="blur"))
    e = next(c for t in P(srv)[1]["tracks"] for c in t["clips"] if c["id"] == v[1])["effects"]
    assert e[0]["type"] == "region_blur" and len(e[0]["kf"]["x"]) >= 2
    srv.wait(srv.call("music.compose", mood="ambient"))
    srv.call("sfx.add", name="whoosh", frame=290)
    l = srv.call("audio.loudness", normalise=-16)
    assert l["lufs"] == pytest.approx(-16, abs=0.5)
    assert len(srv.call("thumbs.suggest", count=4)) >= 2
    assert Path(srv.call("thumbs.save", frame=320, text="Big moment")).stat().st_size > 20000
    for k in ("edl", "xml"):
        assert Path(srv.call("export.interchange", kind=k)).exists()
    assert srv.call("media.status")[proj[0]]["missing"] is False


def test_upload_voice_over(srv, proj):
    async def go():
        b = io.BytesIO()
        sf.write(b, np.zeros(48000), 48000, format="WAV")
        f = aiohttp.FormData()
        f.add_field("f", b.getvalue(), filename="../../voice over.wav")
        async with aiohttp.ClientSession() as s, s.post(f"{srv.base}/api/upload", data=f, headers={"X-Cutiq": KEY}) as r:
            return await r.json()
    r = asyncio.run(go())["ok"]
    assert len(r["ids"]) == 1 and str(srv.dir / "projects" / "media") in r["paths"][0]


def test_relink_after_moving_files(srv, proj, tmp_path, clips):
    import shutil
    f = tmp_path / "a" / "moved.mp4"
    f.parent.mkdir()
    shutil.copy(clips["shaky"][0], f)
    i = srv.wait(srv.call("import", paths=[str(f)]))["ids"][0]
    (tmp_path / "b").mkdir()
    shutil.move(f, tmp_path / "b" / "new name.mp4")
    assert srv.call("media.status")[i]["missing"]
    assert srv.call("media.relink", folder=str(tmp_path / "b")) == dict(found=1, still_missing=0)
    assert not srv.call("media.status")[i]["missing"]


def test_autosave_and_reopen(srv, proj):
    pid = P(srv)[0]["id"]
    time.sleep(1.6)
    assert srv.call("boot")["info"]["saved"]
    n = len([c for t in P(srv)[1]["tracks"] for c in t["clips"]])
    srv.call("project.new", name="Other")
    assert srv.call("project.open", id=pid)["missing"] == []
    assert len([c for t in P(srv)[1]["tracks"] for c in t["clips"]]) == n
