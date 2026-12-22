"""Paths, persistent settings and hardware detection."""
from __future__ import annotations
import json, os, platform, shutil, subprocess, sys, threading
from functools import lru_cache
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"
SR = 48000  # audio sample rate used everywhere inside the engine


def default_data_dir() -> Path:
    if os.environ.get("CUTIQ_DATA"):
        return Path(os.environ["CUTIQ_DATA"])
    s = platform.system()
    if s == "Windows":
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CUTIQ"
    if s == "Darwin":
        return Path.home() / "Library" / "Application Support" / "CUTIQ"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "cutiq"


DATA = default_data_dir()

PERFORMANCE = {
    "light": dict(preview_height=360, proxy_height=360, auto_proxy=True, analysis_fps=2.0, whisper="tiny", workers=1),
    "balanced": dict(preview_height=540, proxy_height=540, auto_proxy=True, analysis_fps=4.0, whisper="small", workers=2),
    "max": dict(preview_height=720, proxy_height=720, auto_proxy=False, analysis_fps=6.0, whisper="medium", workers=4),
}

DEFAULTS = dict(
    setup_done=False, mode="beginner", performance="balanced", whisper_model="", language="auto",
    cache_dir="", projects_dir="", export_dir="", hw_encode=True, autosave_seconds=5, llm_enabled=True,
    ollama_url="http://127.0.0.1:11434", ollama_model="", shortcuts={}, effect_presets={}, user_templates=[],
    cache_limit_gb=30, accent="south_african",
)


def atomic_write(path: Path, text: str) -> None:
    """Write then rename, so a crash can never leave a half-written file behind."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.{threading.get_ident()}.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Settings:
    def __init__(self):
        self.lock = threading.Lock()
        self.d = dict(DEFAULTS)
        try:
            self.d.update(json.loads((DATA / "settings.json").read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self.d[k]

    def update(self, patch: dict):
        with self.lock:
            for k, v in patch.items():
                if k not in DEFAULTS:
                    raise ValueError(f"Unknown setting: {k}")
                if DEFAULTS[k] is not None and not isinstance(v, type(DEFAULTS[k])) and not (
                        isinstance(v, (int, float)) and isinstance(DEFAULTS[k], (int, float))):
                    raise ValueError(f"Wrong type for setting {k}")
            if "performance" in patch and patch["performance"] not in PERFORMANCE:
                raise ValueError("Unknown performance mode")
            if "ollama_url" in patch:
                from urllib.parse import urlparse
                if urlparse(patch["ollama_url"]).hostname not in ("127.0.0.1", "localhost", "::1"):
                    raise ValueError("For privacy, the language-model address must be on this computer (127.0.0.1).")
            self.d.update(patch)
            atomic_write(DATA / "settings.json", json.dumps(self.d, indent=1))

    @property
    def perf(self) -> dict:
        return PERFORMANCE[self.d["performance"]]

    @property
    def whisper(self) -> str:
        return self.d["whisper_model"] or self.perf["whisper"]

    def dir(self, kind: str) -> Path:
        fallback = {"cache_dir": DATA / "cache", "projects_dir": DATA / "projects",
                    "export_dir": (Path.home() / ("Movies" if platform.system() == "Darwin" else "Videos")) / "CUTIQ"}[kind]
        p = Path(self.d[kind]) if self.d[kind] else fallback
        p.mkdir(parents=True, exist_ok=True)
        return p


settings = Settings()


def cache(*parts: str) -> Path:
    p = settings.dir("cache_dir").joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def models_dir() -> Path:
    p = DATA / "models"
    p.mkdir(parents=True, exist_ok=True)
    return p


@lru_cache(1)
def ffmpeg() -> str:
    if os.environ.get("CUTIQ_FFMPEG"):
        return os.environ["CUTIQ_FFMPEG"]
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        raise RuntimeError("FFmpeg is missing. Run the CUTIQ installer again to repair the installation.")


NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def run_ffmpeg(args: list[str], cancel=None, on_time=None) -> str:
    """Run FFmpeg, reporting progress in seconds; raises with FFmpeg's own message on failure."""
    p = subprocess.Popen([ffmpeg(), "-hide_banner", "-nostdin", "-y", *args], stderr=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", **NO_WINDOW)
    tail: list[str] = []
    try:
        for line in p.stderr:  # text mode treats \r as newline, so progress lines arrive one by one
            tail.append(line.rstrip())
            if len(tail) > 400:
                del tail[:200]
            if on_time and "time=" in line:
                try:
                    h, m, s = line.split("time=")[1].split()[0].split(":")
                    on_time(int(h) * 3600 + int(m) * 60 + float(s))
                except ValueError:
                    pass
            if cancel and cancel.is_set():
                raise Cancelled()
        if p.wait() != 0:
            raise RuntimeError("FFmpeg failed: " + " | ".join(tail[-4:]))
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()
    return "\n".join(tail)


class Cancelled(Exception):
    pass


@lru_cache(1)
def hardware() -> dict:
    import psutil
    gpus, encoders = [], []
    try:
        o = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                           capture_output=True, text=True, timeout=5, **NO_WINDOW)
        if o.returncode == 0:
            gpus += [l.strip() for l in o.stdout.splitlines() if l.strip()]
    except (OSError, subprocess.TimeoutExpired):
        pass
    if platform.system() == "Darwin" and platform.machine() == "arm64":
        gpus.append("Apple Silicon GPU")
    cand = {"Windows": ["h264_nvenc", "h264_qsv", "h264_amf"], "Darwin": ["h264_videotoolbox"]}.get(
        platform.system(), ["h264_nvenc", "h264_vaapi", "h264_qsv"])
    for e in cand:  # a listed encoder may still not work on this machine, so do a real encode
        try:
            r = subprocess.run([ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:d=0.2", "-pix_fmt", "yuv420p",
                                "-c:v", e, "-f", "null", "-"], capture_output=True, timeout=15, **NO_WINDOW)
            if r.returncode == 0:
                encoders.append(e)
        except (OSError, subprocess.TimeoutExpired):
            pass
    ram = psutil.virtual_memory().total / 2**30
    cores = psutil.cpu_count(logical=False) or os.cpu_count() or 2
    rec = "light" if ram < 7.5 or cores <= 2 else "max" if ram >= 30 and cores >= 8 else "balanced"
    cuda = False
    try:
        import ctranslate2
        cuda = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        pass
    return dict(os=f"{platform.system()} {platform.release()}", arch=platform.machine(), cpu=platform.processor() or platform.machine(),
                cores=cores, threads=os.cpu_count(), ram_gb=round(ram, 1), gpus=gpus, hw_encoders=encoders, cuda=cuda,
                recommended=rec)


def disk_free_gb(path: Path) -> float:
    return shutil.disk_usage(path).free / 2**30
