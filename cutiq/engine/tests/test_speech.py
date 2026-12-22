"""Real speech recognition. Downloads the "base" speech model (148 MB) once; skipped without a connection."""
import os, re, subprocess, tempfile
from pathlib import Path
import numpy as np, pytest, soundfile as sf
from cutiq_engine import analyze as AN, media as MD, models
from cutiq_engine.config import Settings
from helpers import *

words = lambda t: re.sub(r"[^\w' ]", " ", t.lower().replace("’", "'").replace("-", " ")).split()


def errors(a, b):
    """Word error count: the edit distance between two lists of words."""
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, y in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (x != y))
    return d[-1]


@pytest.fixture
def use_base(monkeypatch):
    d = Path(os.environ.get("CUTIQ_TEST_CACHE", tempfile.gettempdir())) / "speech"  # apart from the models the other tests see
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(models, "models_dir", lambda: d)
    monkeypatch.setattr(Settings, "whisper", property(lambda s: "base"))
    try:
        models.download("whisper-base")
    except RuntimeError as e:
        pytest.skip(str(e))


def test_words_and_their_times(use_base, clips):
    if "interview_a" not in clips:
        pytest.skip("espeak-ng not installed")
    f, segs = clips["interview_a"]
    m = MD.probe(str(f))
    want = [w for s in segs for w in s["words"]]
    got = [w for s in AN.transcribe(m, "en", force=True)["segments"] for w in s["words"]]
    a = words(" ".join(w["w"] for w in want))
    assert errors(a, words(" ".join(w["w"] for w in got))) / len(a) < 0.15
    off = [min(abs(q["s"] - w["s"]) for q in got if words(q["w"]) == words(w["w"])) for w in want if any(words(q["w"]) == words(w["w"]) for q in got)]
    assert np.median(off) < 0.2
    assert any(q["text"].rstrip().endswith((".", "?", "!")) for q in AN.sentences(m))  # punctuation, needed for whole sentences


def test_translation_to_english(use_base, tmp_path):
    """This once failed for every file, because nothing had ever run it with a real model."""
    f = tmp_path / "es.wav"
    try:
        subprocess.run(["espeak-ng", "-v", "es", "-s", "140", "-w", str(f), "Buenos días. Mi madre vive en una casa grande cerca del mar. Tengo tres hermanos."], check=True)
    except FileNotFoundError:
        pytest.skip("espeak-ng not installed")
    t = AN.translate_en(MD.probe(str(f)))
    text = " ".join(w["w"] for s in t["segments"] for w in s["words"]).lower()
    assert t["source"] == "es"
    assert sum(k in text for k in ("mother", "house", "sea", "three", "brothers", "big", "large")) >= 3, text


def test_silence_gives_no_words(use_base, tmp_path):
    f = tmp_path / "quiet.wav"
    sf.write(f, np.random.default_rng(0).normal(0, 0.003, 48000 * 8), 48000)
    assert AN.transcribe(MD.probe(str(f)), force=True)["segments"] == []
