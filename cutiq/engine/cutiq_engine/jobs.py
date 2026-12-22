"""Background jobs with real progress, cancellation and one queue per kind of work."""
from __future__ import annotations
import threading, time, traceback, uuid
from concurrent.futures import ThreadPoolExecutor
from .config import Cancelled


class Jobs:
    def __init__(self, notify):
        self.notify, self.jobs, self.lock = notify, {}, threading.Lock()
        self.pools = {k: ThreadPoolExecutor(n, thread_name_prefix=k) for k, n in dict(analyse=1, proxy=1, export=1, ai=1, download=2, misc=2).items()}

    def add(self, kind, label, fn, pool="misc", key=None, on_done=None):
        """fn(cancel_event, progress(fraction, message, extra)) -> result"""
        with self.lock:
            if key:
                for j in self.jobs.values():
                    if j["key"] == key and j["state"] in ("queued", "running"):
                        return j["id"]
            j = dict(id=uuid.uuid4().hex[:10], kind=kind, label=label, state="queued", progress=0.0, message="", extra={}, error=None, result=None, key=key, cancel=threading.Event(), t=time.time(), sent=0.0)
            self.jobs[j["id"]] = j
            for old in [k for k, v in self.jobs.items() if v["state"] in ("done", "failed", "cancelled") and time.time() - v["t"] > 1800]:
                del self.jobs[old]
        self.pools[pool].submit(self._run, j, fn, on_done)
        self._push(j, True)
        return j["id"]

    def _push(self, j, force=False):
        if force or time.time() - j["sent"] > 0.12:
            j["sent"] = time.time()
            self.notify(dict(type="job", job=self.view(j)))

    def _run(self, j, fn, on_done):
        if j["cancel"].is_set():
            j["state"] = "cancelled"
            return self._push(j, True)
        j["state"] = "running"
        self._push(j, True)

        def progress(f, msg=None, extra=None):
            j["progress"] = float(min(1, max(0, f)))
            if msg is not None:
                j["message"] = msg
            if extra:
                j["extra"] = extra
            self._push(j)
        try:
            r = fn(j["cancel"], progress)
            if on_done:
                r = on_done(r) or r
            j.update(state="done", progress=1.0, result=r)
        except Cancelled:
            j["state"] = "cancelled"
        except Exception as e:
            j.update(state="failed", error=str(e) or type(e).__name__)
            if not isinstance(e, (ValueError, RuntimeError, OSError)):
                traceback.print_exc()
        j["t"] = time.time()
        self._push(j, True)

    @staticmethod
    def view(j):
        return {k: j[k] for k in ("id", "kind", "label", "state", "progress", "message", "extra", "error", "result")}

    def list(self):
        return [self.view(j) for j in sorted(self.jobs.values(), key=lambda j: j["t"])]

    def cancel(self, jid):
        if jid in self.jobs:
            self.jobs[jid]["cancel"].set()

    def busy(self):
        return any(j["state"] in ("queued", "running") and j["kind"] != "prerender" for j in self.jobs.values())

    def wait(self, jid, timeout=120):
        t = time.time()
        while time.time() - t < timeout:
            if self.jobs[jid]["state"] in ("done", "failed", "cancelled"):
                return self.jobs[jid]
            time.sleep(0.03)
        raise TimeoutError(self.jobs[jid]["label"])
