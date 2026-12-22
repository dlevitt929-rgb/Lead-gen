import os, shutil, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).parent
sys.path[:0] = [str(ROOT.parent), str(ROOT)]
CACHE = Path(os.environ.get("CUTIQ_TEST_CACHE", Path(tempfile.gettempdir()) / "cutiq-test"))
_d = Path(tempfile.mkdtemp(prefix="cutiq-data-"))
os.environ["CUTIQ_DATA"] = str(_d)
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
import hashlib, pytest
from cutiq_engine import analyze, config, media, model, models, ops

(CACHE / "models").mkdir(parents=True, exist_ok=True)
(_d / "models").symlink_to(CACHE / "models")
# Analysis results are reused between runs until the code that makes them changes.
_src = ROOT.parent / "cutiq_engine"
_key = "analysis-" + hashlib.sha1(b"".join((_src / f).read_bytes() for f in ("analyze.py", "media.py", "models.py", "audio.py"))).hexdigest()[:12]
for old in CACHE.glob("analysis-*"):
    if old.name != _key:
        shutil.rmtree(old, ignore_errors=True)
(CACHE / _key).mkdir(exist_ok=True)
(_d / "cache").mkdir(exist_ok=True)
(_d / "cache" / "analysis").symlink_to(CACHE / _key)


def pytest_sessionfinish():
    shutil.rmtree(_d, ignore_errors=True)


@pytest.fixture(scope="session")
def core_models():
    try:
        for m in models.CATALOG:
            if m["group"] == "core":
                models.download(m["id"])
    except RuntimeError as e:
        pytest.skip(f"models unavailable: {e}")


@pytest.fixture(scope="session")
def clips():
    import footage
    return footage.build(CACHE / "footage")


def add(p, path, **k):
    m = dict(media.probe(str(path)), id=model.nid("m"), **k)
    q, r = ops.apply(p, [dict(op="add_media_item", item=m)])
    return q, r[0]


@pytest.fixture()
def project():
    return model.new_project("Test", 1280, 720, 30)


@pytest.fixture(scope="session")
def analysed(core_models, clips):
    """A project whose footage has been analysed for real; only the transcript text is supplied (the words are known exactly)."""
    if "interview_a" not in clips:
        pytest.skip("espeak-ng not installed")
    p = model.new_project("Doc", 1920, 1080, 30)
    ids = {}
    for name in ("interview_a", "interview_b", "good", "good_copy", "other", "blurry", "shaky", "dark"):
        f, segs = clips[name]
        p, ids[name] = add(p, f)
        m = p["media"][ids[name]]
        if segs:
            analyze.set_transcript(m, segs)
        analyze.analyse(m)
    return p, ids
