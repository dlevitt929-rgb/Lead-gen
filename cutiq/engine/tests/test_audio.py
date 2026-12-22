"""Sound is measured, not just generated."""
import numpy as np, pytest, soundfile as sf
from cutiq_engine import audio as AU, media as MD, model as M, musicgen
from cutiq_engine.ops import apply
from helpers import *
SR = 48000
rms = lambda x: 20 * np.log10(np.sqrt((x.astype(float) ** 2).mean()) + 1e-9)


def wav(path, y):
    sf.write(str(path), np.stack([y, y], 1) if y.ndim == 1 else y, SR)
    return path


def band(x, lo, hi):
    F = np.abs(np.fft.rfft(x[:, 0])) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return 10 * np.log10(F[(f >= lo) & (f < hi)].sum() + 1e-9)


@pytest.fixture()
def tone(tmp_path, project):
    t = np.arange(6 * SR) / SR
    p, ids = timeline(project, wav(tmp_path / "t.wav", 0.2 * np.sin(2 * np.pi * 440 * t)))
    return p, ids[0]


def mix(p, t0=1.0, d=2.0):
    return AU.Mixer(p).render(p["sequences"][p["active"]], t0, d)


def test_gain_pan_fades_mute_solo(tone):
    p, c = tone
    b = rms(mix(p))
    up = lambda **a: apply(p, [dict(op="update", ids=[c], patch=dict(audio=a))])[0]
    assert rms(mix(up(gain=-6))) == pytest.approx(b - 6, abs=0.05)
    x = mix(up(pan=1.0))
    assert rms(x[:, 0]) < -80 and rms(x[:, 1]) > -20
    q = up(fade_in=2.0, fade_out=2.0)
    assert rms(mix(q, 0, 0.1)) < b - 20 and rms(mix(q, 5.9, 0.1)) < b - 20 and rms(mix(q, 2.5, 1)) == pytest.approx(b, abs=0.05)
    assert rms(mix(up(mute=True))) < -150
    t = M.find(p, c)[1]["id"]
    assert rms(mix(apply(p, [dict(op="update_track", id=t, patch=dict(muted=True))])[0])) < -150
    q, _ = apply(p, [dict(op="set_kf", id=c, prop="gain", t=0, v=-40, ease="linear"), dict(op="set_kf", id=c, prop="gain", t=4, v=0)])
    assert rms(mix(q, 1.99, 0.02)) == pytest.approx(b - 20, abs=1)


def test_chunked_rendering_is_seamless(tone):
    p, c = tone
    p, _ = apply(p, [dict(op="update", ids=[c], patch=dict(audio=dict(fade_in=1.0, fx=dict(eq=[dict(f=440, g=3, q=1)]))))])
    m, s = AU.Mixer(p), p["sequences"][p["active"]]
    parts = np.concatenate([m.render(s, i * 0.25, 0.25) for i in range(12)])
    assert np.abs(parts - m.render(s, 0, 3)).max() < 1e-4


def test_eq_pitch_speed(tone):
    p, c = tone
    b = mix(p)
    q, _ = apply(p, [dict(op="update", ids=[c], patch=dict(audio=dict(fx=dict(eq=[dict(f=440, g=9, q=1)]))))])
    assert rms(mix(q)) - rms(b) == pytest.approx(9, abs=0.5)
    pk = lambda x: np.argmax(np.abs(np.fft.rfft(x[:, 0] * np.hanning(len(x))))) / (len(x) / SR)
    q, _ = apply(p, [dict(op="update", ids=[c], patch=dict(audio=dict(pitch=12)))])
    assert pk(mix(q)) == pytest.approx(880, abs=8)
    q, _ = apply(p, [dict(op="set_speed", ids=[c], speed=2.0)])
    assert pk(mix(q, 0.5, 1.5)) == pytest.approx(440, abs=6) and M.find(q, c)[2]["dur"] == 90  # faster without a chipmunk voice


@pytest.mark.parametrize("fx", [dict(isolate=1.0), dict(denoise=0.8)])
def test_noise_reduction_measured_on_speech(tmp_path, project, clips, fx):
    """Speech plus known noise: noise in the gaps must drop a lot while the voice stays."""
    m = MD.probe(str(clips["interview_a"][0]))
    y = MD.read_audio(MD.conform_audio(m), 0, 20)[:, 0]
    r = np.random.default_rng(1)
    p, ids = timeline(project, wav(tmp_path / "n.wav", y + r.normal(0, 0.02, len(y)).astype(np.float32)))
    env = np.sqrt(np.convolve(y ** 2, np.ones(4800) / 4800, "same"))
    gap, talk = env < 0.0015, env > 0.05
    a = mix(p, 0, 20)[:, 0]
    q, _ = apply(p, [dict(op="update", ids=ids, patch=dict(audio=dict(fx=fx)))])
    b = mix(q, 0, 20)[:, 0]
    drop, voice = rms(a[gap]) - rms(b[gap]), rms(b[talk]) - rms(a[talk])
    assert drop > 9 and abs(voice) < 3.5, (fx, drop, voice)
    assert len(b) == len(a) and np.corrcoef(b[talk], y[:len(b)][talk])[0, 1] > 0.85  # still in sync with the picture


def test_wind_deess_compressor_gate_dereverb_enhance(tmp_path, project, clips):
    m = MD.probe(str(clips["interview_a"][0]))
    y = MD.read_audio(MD.conform_audio(m), 0, 12)
    t = np.arange(len(y)) / SR
    y = y + (0.15 * np.sin(2 * np.pi * 45 * t))[:, None].astype(np.float32)
    p, ids = timeline(project, wav(tmp_path / "w.wav", y))
    fx = lambda **k: mix(apply(p, [dict(op="update", ids=ids, patch=dict(audio=dict(fx=k)))])[0], 0, 12)
    a = mix(p, 0, 12)
    w = fx(wind=1.0)
    assert band(w, 30, 60) < band(a, 30, 60) - 12 and abs(band(w, 300, 3000) - band(a, 300, 3000)) < 2
    c = fx(comp=dict(threshold=-30, ratio=8, attack=2, release=80))
    crest = lambda x: 20 * np.log10(np.abs(x).max()) - rms(x)
    assert crest(c) < crest(a) - 0.5
    for k in (dict(deess=0.8), dict(gate=dict(threshold=-30)), dict(echo=0.8), dict(enhance=True), dict(limiter=True, eq=[dict(f=1000, g=20, q=0.3)]), dict(reverb=0.5), AU.OUTDOOR_DIALOGUE):
        z = fx(**k)
        assert np.isfinite(z).all() and z.shape == a.shape and np.abs(z).max() <= 1 and rms(z) > -45 and np.abs(z - a).max() > 0.01, k


def test_voice_anonymiser_changes_the_voice(project, clips):
    p, ids = timeline(project, clips["interview_a"][0])
    a = mix(p, 1, 10)
    q, _ = apply(p, [dict(op="update", ids=[c["id"] for t in p["sequences"][p["active"]]["tracks"] for c in t["clips"]], patch=dict(audio=dict(fx=dict(anonymise=1.0))))])
    b = mix(q, 1, 10)

    def f0(x):
        best = []
        for i in range(0, len(x) - 4096, 4800):
            w = x[i:i + 4096, 0]
            if rms(w) > -35:
                ac = np.correlate(w, w, "full")[4095:]
                best.append(SR / (np.argmax(ac[120:900]) + 120))
        return np.median(best)
    assert f0(b) < f0(a) * 0.8 and rms(b) > -40


def test_normalise_ducking_and_loudness(tmp_path, project, clips):
    p, ids = timeline(project, clips["interview_b"][0])
    a = [c["id"] for t in p["sequences"][p["active"]]["tracks"] if t["kind"] == "audio" for c in t["clips"]]
    p, _ = apply(p, [dict(op="update", ids=a, patch=dict(audio=dict(fx=dict(normalize=-18))))])
    assert AU.sequence_loudness(p, p["sequences"][p["active"]])["lufs"] == pytest.approx(-18, abs=1)
    t = np.arange(24 * SR) / SR
    p, mid = add(p, wav(tmp_path / "m.wav", 0.3 * np.sin(2 * np.pi * 220 * t)))
    mt = next(t["id"] for t in p["sequences"][p["active"]]["tracks"] if t["role"] == "music")
    p, _ = apply(p, [dict(op="add_media", media=mid, track=mt)])
    st = {}
    AU.Mixer(p).render(p["sequences"][p["active"]], 0, 16, stems=st)
    x = st[mt]
    speech = AU.speech_intervals(p, p["sequences"][p["active"]])
    q = x[int((speech[0][0] + 0.5) * SR):int((speech[0][0] + 1.5) * SR)]
    assert speech and rms(q) == pytest.approx(rms(x[:int(0.3 * SR)]) - 12, abs=0.7)


def test_silences_match_the_known_pauses(clips):
    m = MD.probe(str(clips["interview_a"][0]))
    s = AU.silences(m, -34, 0.6)
    segs = clips["interview_a"][1]
    gaps = [(a["e"], b["s"]) for a, b in zip(segs, segs[1:])]
    long = next(g for g in gaps if g[1] - g[0] > 4)
    assert any(abs(a - long[0]) < 0.4 and abs(b - long[1]) < 0.4 for a, b in s)
    mid = [(q["s"] + q["e"]) / 2 for q in segs]
    assert len(s) >= 6 and not any(a < t < b for a, b in s for t in mid)


@pytest.mark.parametrize("off", [2.345, -1.5])
def test_external_microphone_sync(tmp_path, clips, off):
    m = MD.probe(str(clips["interview_a"][0]))
    y = MD.read_audio(MD.conform_audio(m), 0, 25)[:, 0]
    r = np.random.default_rng(3)
    z = np.concatenate([np.zeros(int(off * SR), np.float32), y]) if off > 0 else y[int(-off * SR):]
    z = np.convolve(z, [0.6, 0.3, 0.1], "same") * 0.5 + r.normal(0, 0.004, len(z))
    o, conf = AU.sync_offset(m, MD.probe(str(wav(tmp_path / "mic.wav", z))))
    assert o == pytest.approx(off, abs=0.004) and conf > 0.2
    o, conf = AU.sync_offset(m, MD.probe(str(clips["interview_b"][0])))
    assert conf < 0.12  # different recordings are not declared a match


def test_beats_and_generated_music():
    for mood in musicgen.MOODS:
        f = musicgen.compose(mood, 16, 5)
        y, sr = sf.read(str(f))
        assert sr == SR and len(y) >= 16 * SR and -40 < rms(y) < -8 and np.abs(y).max() <= 1
    a, b = (open(musicgen.compose("ambient", 16, s), "rb").read() for s in (5, 6))
    assert a != b
    for n in musicgen.SFX:
        y, _ = sf.read(str(musicgen.effect(n)))
        assert rms(y) > -50, n


def test_beat_detection_on_a_click_track(tmp_path):
    y = np.zeros(20 * SR, np.float32)
    for k in range(40):
        i = int((0.25 + k * 0.5) * SR)
        y[i:i + 2400] += (np.random.default_rng(k).normal(0, 0.4, 2400) * np.exp(-np.arange(2400) / 300))[:len(y) - i]
    b = AU.beats(MD.probe(str(wav(tmp_path / "c.wav", y))))
    d = [min(abs(t - (0.25 + k * 0.5)) for k in range(40)) for t in b["beats"]]
    assert b["bpm"] == pytest.approx(120, abs=1) and np.median(d) < 0.02 and len(b["beats"]) > 32


def test_vocal_separation_basic(tmp_path, project):
    """Centre voice and side instrument: the basic separator must favour the right part."""
    t = np.arange(4 * SR) / SR
    v, g = 0.2 * np.sin(2 * np.pi * 500 * t), 0.2 * np.sin(2 * np.pi * 1300 * t)
    p, ids = timeline(project, wav(tmp_path / "s.wav", np.stack([v + g, v], 1)))
    x = lambda w: mix(apply(p, [dict(op="update", ids=ids, patch=dict(audio=dict(fx=dict(separate=w))))])[0])
    a, b = x("vocals"), x("music")
    assert band(a, 480, 520) - band(a, 1280, 1320) > 15 and band(b, 1280, 1320) - band(b, 480, 520) > 10


def test_pitch_and_disguise_without_rubber_band(tone, monkeypatch):
    """The Mac build of FFmpeg has no Rubber Band."""
    monkeypatch.setattr(AU, "_available", lambda: set())
    p, c = tone
    pk = lambda x: np.argmax(np.abs(np.fft.rfft(x[:, 0] * np.hanning(len(x))))) / (len(x) / SR)
    for semis in (7, -5, 12):
        q, _ = apply(p, [dict(op="update", ids=[c], patch=dict(audio=dict(pitch=semis)))])
        y = mix(q)
        assert pk(y) == pytest.approx(440 * 2 ** (semis / 12), rel=0.01) and rms(y) == pytest.approx(rms(mix(p)), abs=2)
    q, _ = apply(p, [dict(op="update", ids=[c], patch=dict(audio=dict(fx=dict(anonymise=0.6))))])
    assert rms(mix(q)) > rms(mix(p)) - 12 and pk(mix(q)) < 370


def test_every_filter_and_encoder_exists():
    """Different computers get different FFmpeg builds; a missing part must be noticed here, not by silence in a film."""
    import re, subprocess
    from cutiq_engine.config import ffmpeg
    from cutiq_engine.export import FORMATS
    fx = dict(wind=0.5, gate={}, enhance=1, eq=[dict(f=100, g=1)], deess=0.5, comp={}, anonymise=0.5, reverb=0.5, limiter=1)
    used = {f.split("=")[0] for f in AU.filters(fx, 3)} | {"atempo", "areverse", "volume", "alimiter", "aresample", "scale", "palettegen", "paletteuse", "split"}
    assert not used - AU._available()
    enc = {l.split()[1] for l in subprocess.run([ffmpeg(), "-hide_banner", "-encoders"], capture_output=True, text=True).stdout.splitlines() if len(l.split()) > 2}
    assert not {f[k] for f in FORMATS.values() for k in "va" if f[k]} - enc
