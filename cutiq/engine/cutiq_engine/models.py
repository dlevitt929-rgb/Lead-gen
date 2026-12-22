"""Local AI models: catalogue, download manager and thin wrappers. Nothing here ever sends footage anywhere."""
from __future__ import annotations
import atexit, hashlib, os, shutil, sys, threading, time, types, urllib.error, urllib.request
from functools import lru_cache
import numpy as np
from .config import Cancelled, disk_free_gb, models_dir

# MediaPipe imports a plotting library for one debugging function that CUTIQ never calls. Loading it indexes every font on
# the computer at first use, which takes long on a Mac, so an empty stand-in is given instead.
if "matplotlib" not in sys.modules:
    sys.modules["matplotlib"] = types.ModuleType("matplotlib")
    sys.modules["matplotlib.pyplot"] = sys.modules["matplotlib"].pyplot = types.ModuleType("matplotlib.pyplot")

GCS = "https://storage.googleapis.com/mediapipe-models/"
_mp = lambda id, label, path, mb, sha, use: dict(id=id, label=label, url=GCS + path, file=path.split("/")[-1], mb=mb, sha=sha, use=use, group="core", license="Apache-2.0")
CATALOG = [
    _mp("face", "Face detection", "face_detector/blaze_face_short_range/float16/1/blaze_face_short_range.tflite", 0.3,
        "b4578f35940bf5a1a655214a1cce5cab13eba73c1297cd78e1a04c2380b0152f", "Framing scores, automatic reframing, face blurring"),
    _mp("landmarks", "Face landmarks", "face_landmarker/face_landmarker/float16/1/face_landmarker.task", 3.8,
        "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff", "Visible smiles and open-mouth reactions"),
    _mp("segment", "Person segmentation", "image_segmenter/selfie_segmenter/float16/latest/selfie_segmenter.tflite", 0.3,
        "191ac9529ae506ee0beefa6b2c945a172dab9d07d1e802a290a4e4038226658b", "Background removal and background blur"),
    _mp("objects", "Object detection", "object_detector/efficientdet_lite0/int8/latest/efficientdet_lite0.tflite", 4.6,
        "0720bf247bd76e6594ea28fa9c6f7c5242be774818997dbbeffc4da460c723bb", "Finding people, vehicles, animals and objects"),
    _mp("image_embed", "Visual similarity", "image_embedder/mobilenet_v3_small/float32/latest/mobilenet_v3_small.tflite", 4.1,
        "bbbb4c51a55a53905af1daec995ca1aae355046f8839bb8c9f5ce9271394bc40", "Detecting near-duplicate shots"),
    _mp("text_embed", "Sentence meaning (basic)", "text_embedder/universal_sentence_encoder/float32/latest/universal_sentence_encoder.tflite", 6.1,
        "89ad3c74175dd8caa398cc22b657296d94302d20c525c12b58b29420f7249749", "Topic search and repetition detection"),
    _mp("audio_events", "Sound recognition (YAMNet)", "audio_classifier/yamnet/float32/latest/yamnet.tflite", 4.1,
        "4d8b4a53282dc83ef04e3e7dbc4fbc98082e34e44ed798e16c3a0cdd4c584faf", "Laughter, music, wind and traffic detection"),
    *[dict(id=f"whisper-{n}", label=f"Whisper {n}", repo=f"Systran/faster-whisper-{r}", mb=mb, use=u, group="speech", license="MIT")
      for n, r, mb, u in [("tiny", "tiny", 78, "Fastest transcription, lowest accuracy"), ("base", "base", 148, "Fast transcription"),
                          ("small", "small", 486, "Recommended: good accuracy with South African accents"),
                          ("medium", "medium", 1530, "High accuracy, slower on CPU"),
                          ("large-v3", "large-v3", 3090, "Best accuracy, needs a strong GPU or patience")]],
    dict(id="minilm", label="Sentence meaning (better)", repo="sentence-transformers/all-MiniLM-L6-v2", files=["onnx/model.onnx", "tokenizer.json"], mb=91,
         use="More precise topic search and theme grouping", group="optional", license="Apache-2.0"),
]
BY_ID = {m["id"]: m for m in CATALOG}


def path_of(mid: str):
    m = BY_ID[mid]
    return models_dir() / (m["file"] if "file" in m else mid)


def installed(mid: str) -> bool:
    p = path_of(mid)
    return p.is_file() if "file" in BY_ID[mid] else (p / ".complete").exists()


def catalog() -> list:
    return [dict({k: v for k, v in m.items() if k not in ("url", "sha", "repo", "files")}, installed=installed(m["id"])) for m in CATALOG]


def remove(mid: str):
    p = path_of(mid)
    if p.is_dir():
        shutil.rmtree(p)
    else:
        p.unlink(missing_ok=True)


def _fetch(url: str, dst, sha=None, cancel=None, progress=None):
    """Resumable, checksum-verified download."""
    part = dst.with_name(dst.name + ".part")
    dst.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "CUTIQ", **({"Range": f"bytes={have}-"} if have else {})})
    try:
        for wait in (2, 5, 15, 30, 0):  # busy servers answer 429 or 503 for a moment
            try:
                r = urllib.request.urlopen(req, timeout=30)
                break
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or not wait:
                    raise
            for _ in range(wait * 10):
                if cancel and cancel.is_set():
                    raise Cancelled()
                time.sleep(0.1)
    except urllib.error.HTTPError as e:
        if e.code != 416:
            raise RuntimeError(f"Download failed ({e.code}) from {url.split('/')[2]}. Check your internet connection and try again.")
        r = None
    except OSError as e:
        raise RuntimeError(f"Could not reach {url.split('/')[2]}: {getattr(e, 'reason', e)}. An internet connection is needed once, to download AI models.")
    if r:
        with r, open(part, "ab" if have and r.status == 206 else "wb") as f:
            have = have if r.status == 206 else 0
            total = have + int(r.headers.get("Content-Length") or 0)
            while b := r.read(1 << 18):
                if cancel and cancel.is_set():
                    raise Cancelled()
                f.write(b)
                have += len(b)
                if progress and total:
                    progress(have, total)
    if sha:
        h = hashlib.sha256()
        with open(part, "rb") as f:
            while b := f.read(1 << 20):
                h.update(b)
        if h.hexdigest() != sha:
            part.unlink()
            raise RuntimeError("The downloaded model failed its checksum and was discarded. Please try again.")
    os.replace(part, dst)


def download(mid: str, cancel=None, progress=None):
    m = BY_ID[mid]
    if installed(mid):
        return
    if disk_free_gb(models_dir()) * 1024 < m["mb"] * 1.2 + 200:
        raise RuntimeError(f"Not enough disk space: {m['label']} needs about {m['mb']} MB.")
    dst = path_of(mid)
    if "url" in m:
        return _fetch(m["url"], dst, m["sha"], cancel, lambda a, b: progress and progress(a / b))
    files, done = m.get("files") or ["config.json", "tokenizer.json", "vocabulary.txt", "model.bin"], [0]
    if mid == "whisper-large-v3":
        files = ["config.json", "tokenizer.json", "vocabulary.json", "preprocessor_config.json", "model.bin"]
    for f in files:
        out = dst / f.split("/")[-1]
        if not out.exists():
            _fetch(f"https://huggingface.co/{m['repo']}/resolve/main/{f}", out, None, cancel,
                   lambda a, b: progress and progress(min(0.999, a / max(b, m["mb"] * 1e6)) if f.endswith(("model.bin", ".onnx")) else 0.0))
    (dst / ".complete").write_text("ok")


# ---------------------------------------------------------------- wrappers
_locks: dict[str, threading.RLock] = {}
_guard = threading.Lock()


def _lock(k):
    with _guard:
        return _locks.setdefault(k, threading.RLock())


class ModelMissing(RuntimeError):
    pass


def _need(mid: str) -> str:
    if not installed(mid):
        raise ModelMissing(f"The \"{BY_ID[mid]['label']}\" AI model is not installed. Open Settings > AI models to download it (free, {BY_ID[mid]['mb']} MB).")
    try:
        import mediapipe  # noqa: F401
    except (ImportError, OSError) as e:
        raise ModelMissing(f"MediaPipe is not available on this computer ({e}).")
    return str(path_of(mid))


_inst: dict = {}


@atexit.register
def close_all():
    for x in _inst.values():
        try:
            x.close()
        except Exception:
            pass
    _inst.clear()


def _get(mid, make):
    with _lock(mid):
        if mid not in _inst:
            _inst[mid] = make(_need(mid))
        return _inst[mid]


def _opt(path):
    from mediapipe.tasks import python as P
    return P.BaseOptions(model_asset_buffer=open(path, "rb").read())  # a buffer avoids non-ASCII path problems on Windows


def _img(rgb):
    import mediapipe as mp
    return mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb[..., :3]))


def detect_faces(rgb: np.ndarray, thorough=False, conf=0.5) -> list[tuple]:
    """[(x, y, w, h, score)] normalised to the picture. Thorough mode also searches overlapping tiles for small, distant faces."""
    from mediapipe.tasks.python import vision
    d = _get("face", lambda p: vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(base_options=_opt(p), min_detection_confidence=0.4)))
    H, W = rgb.shape[:2]
    tiles = [(0, 0, W, H)]
    if thorough:
        s = int(min(H, W) * 0.6)
        n = max(2, round(W / s * 1.5))
        m = max(2, round(H / s * 1.5))
        tiles += [(int(x), int(y), s, s) for x in np.linspace(0, W - s, n) for y in np.linspace(0, H - s, m)]
    out = []
    with _lock("face"):
        for x, y, w, h in tiles:
            for q in d.detect(_img(rgb[y:y + h, x:x + w])).detections:
                b, sc = q.bounding_box, q.categories[0].score
                if sc >= conf:
                    out.append(((x + b.origin_x) / W, (y + b.origin_y) / H, b.width / W, b.height / H, float(sc)))
    return nms(out)


def nms(boxes, thr=0.35):
    out = []
    for b in sorted(boxes, key=lambda b: -b[4]):
        if all(iou(b, o) < thr for o in out):
            out.append(b)
    return out


def iou(a, b) -> float:
    ix = max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    iy = max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    i = ix * iy
    return i / max(1e-9, min(a[2] * a[3], b[2] * b[3]) * 0.5 + (a[2] * a[3] + b[2] * b[3] - i) * 0.5)


def expressions(rgb: np.ndarray) -> dict:
    """Visible facial movement only (smile, open mouth). Deliberately not an emotion classifier."""
    from mediapipe.tasks.python import vision
    d = _get("landmarks", lambda p: vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(base_options=_opt(p), output_face_blendshapes=True, num_faces=2)))
    with _lock("landmarks"):
        r = d.detect(_img(rgb))
    best = dict(smile=0.0, mouth_open=0.0)
    for f in r.face_blendshapes or []:
        v = {c.category_name: c.score for c in f}
        best["smile"] = max(best["smile"], (v.get("mouthSmileLeft", 0) + v.get("mouthSmileRight", 0)) / 2)
        best["mouth_open"] = max(best["mouth_open"], v.get("jawOpen", 0))
    return best


def person_mask(rgb: np.ndarray) -> np.ndarray:
    from mediapipe.tasks.python import vision
    import cv2
    d = _get("segment", lambda p: vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(base_options=_opt(p), output_confidence_masks=True)))
    small = cv2.resize(rgb[..., :3], (256, 256), interpolation=cv2.INTER_AREA)
    with _lock("segment"):
        m = d.segment(_img(small)).confidence_masks[-1].numpy_view().astype(np.float32).copy()
    return cv2.resize(m.reshape(m.shape[0], m.shape[1]), (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_CUBIC).clip(0, 1)


def detect_objects(rgb: np.ndarray, conf=0.4) -> list[tuple]:
    from mediapipe.tasks.python import vision
    d = _get("objects", lambda p: vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(base_options=_opt(p), score_threshold=conf, max_results=8)))
    H, W = rgb.shape[:2]
    with _lock("objects"):
        r = d.detect(_img(rgb))
    return [(q.categories[0].category_name, float(q.categories[0].score), q.bounding_box.origin_x / W, q.bounding_box.origin_y / H,
             q.bounding_box.width / W, q.bounding_box.height / H) for q in r.detections]


def embed_image(rgb: np.ndarray) -> np.ndarray:
    from mediapipe.tasks.python import vision
    d = _get("image_embed", lambda p: vision.ImageEmbedder.create_from_options(vision.ImageEmbedderOptions(base_options=_opt(p), l2_normalize=True)))
    with _lock("image_embed"):
        return np.array(d.embed(_img(rgb)).embeddings[0].embedding, np.float32)


def audio_events(mono16k: np.ndarray) -> list[dict]:
    """One dict of class scores per 0.975 s window."""
    from mediapipe.tasks.python import audio
    from mediapipe.tasks.python.components import containers
    d = _get("audio_events", lambda p: audio.AudioClassifier.create_from_options(audio.AudioClassifierOptions(base_options=_opt(p), max_results=12, score_threshold=0.05)))
    with _lock("audio_events"):
        r = d.classify(containers.AudioData.create_from_array(mono16k.astype(np.float32), 16000))
    return [{c.category_name: float(c.score) for c in w.classifications[0].categories} for w in r]


@lru_cache(1)
def _minilm():
    import onnxruntime as ort
    from tokenizers import Tokenizer
    d = path_of("minilm")
    tk = Tokenizer.from_file(str(d / "tokenizer.json"))
    tk.enable_truncation(256)
    tk.enable_padding()
    return ort.InferenceSession(str(d / "model.onnx"), providers=["CPUExecutionProvider"]), tk


def embed_texts(texts: list[str]) -> np.ndarray | None:
    """Unit vectors, or None when no text model is installed (callers fall back to word overlap)."""
    if not texts:
        return np.zeros((0, 1), np.float32)
    if installed("minilm"):
        s, tk = _minilm()
        out = []
        for i in range(0, len(texts), 32):
            e = tk.encode_batch(texts[i:i + 32])
            ids, att = np.array([x.ids for x in e], np.int64), np.array([x.attention_mask for x in e], np.int64)
            feed = dict(input_ids=ids, attention_mask=att, token_type_ids=np.zeros_like(ids))
            h = s.run(None, {k.name: feed[k.name] for k in s.get_inputs()})[0]
            v = (h * att[..., None]).sum(1) / att.sum(1, keepdims=True)
            out.append(v / np.linalg.norm(v, axis=1, keepdims=True))
        return np.concatenate(out).astype(np.float32)
    try:
        from mediapipe.tasks.python import text
        d = _get("text_embed", lambda p: text.TextEmbedder.create_from_options(text.TextEmbedderOptions(base_options=_opt(p), l2_normalize=True)))
    except (ModelMissing, ImportError):
        return None
    with _lock("text_embed"):
        return np.stack([np.array(d.embed(t[:1000] or " ").embeddings[0].embedding, np.float32) for t in texts])


@lru_cache(2)
def whisper(name: str):
    from faster_whisper import WhisperModel
    from .config import hardware
    if not installed(f"whisper-{name}"):
        raise ModelMissing(f"The speech model \"{name}\" is not installed. Open Settings > AI models to download it.")
    p = str(path_of(f"whisper-{name}"))
    if hardware()["cuda"]:
        try:
            return WhisperModel(p, device="cuda", compute_type="float16")
        except Exception:
            pass  # missing CUDA libraries: fall through to the CPU
    return WhisperModel(p, device="cpu", compute_type="int8", cpu_threads=max(2, (os.cpu_count() or 4) - 1))


def pick_whisper() -> str | None:
    from .config import settings
    order = ["large-v3", "medium", "small", "base", "tiny"]
    if installed(f"whisper-{settings.whisper}"):
        return settings.whisper
    return next((n for n in order if installed(f"whisper-{n}")), None)
