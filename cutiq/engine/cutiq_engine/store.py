"""Projects on disk: atomic saves, rolling backups, undo history and crash recovery."""
from __future__ import annotations
import json, os, re, shutil, threading, time, zlib
from pathlib import Path
from . import ops as O
from .config import DATA, atomic_write, settings
from .model import new_project

ID = re.compile(r"^p[0-9a-f]{10}$")
LOCK = DATA / "session.lock"


def _dir() -> Path:
    return settings.dir("projects_dir")


def _path(pid) -> Path:
    if not ID.match(pid):
        raise ValueError("Invalid project.")
    return _dir() / f"{pid}.cutiq"


def listing() -> list[dict]:
    out = []
    for f in _dir().glob("*.cutiq"):
        try:
            p = json.loads(f.read_text("utf-8"))
            s = p["sequences"][p["active"]]
            first = next((m["id"] for m in p["media"].values() if m["kind"] in ("video", "image")), None)
            out.append(dict(id=p["id"], name=p["name"], modified=p["modified"], media=len(p["media"]), seconds=max((c["start"] + c["dur"] for t in s["tracks"] for c in t["clips"]), default=0) / s["fps"], size=[s["width"], s["height"]], poster=first))
        except (ValueError, KeyError, OSError):
            out.append(dict(id=f.stem, name=f"{f.stem} (damaged)", modified=f.stat().st_mtime, damaged=True, backups=len(backups(f.stem)) if ID.match(f.stem) else 0, media=0, seconds=0, size=[0, 0]))
    return sorted(out, key=lambda p: -p["modified"])


def backups(pid) -> list[dict]:
    d = _dir() / "backups" / pid
    return [dict(file=f.name, time=f.stat().st_mtime) for f in sorted(d.glob("*.cutiq"), reverse=True)] if d.exists() else []


def read(pid) -> dict:
    p = json.loads(_path(pid).read_text("utf-8"))
    if p.get("version", 0) > 1:
        raise ValueError("This project was made with a newer version of CUTIQ.")
    from .model import check
    check(p)
    return p


class Session:
    """The open project."""

    def __init__(self):
        self.lock = threading.RLock()
        self.p: dict | None = None
        self.rev = 0
        self.undo_: list = []
        self.redo_: list = []
        self.dirty = False
        self.last_backup = 0.0
        self.crashed = None
        if LOCK.exists():
            try:
                self.crashed = json.loads(LOCK.read_text())
            except ValueError:
                pass
        self._stop = threading.Event()
        threading.Thread(target=self._auto, daemon=True, name="autosave").start()

    def _auto(self):
        while not self._stop.wait(max(1, settings["autosave_seconds"])):
            try:
                self.save()
            except OSError:
                pass  # disk full or folder unplugged: keep the project in memory and try again

    def _mark(self):
        atomic_write(LOCK, json.dumps(dict(project=self.p["id"] if self.p else None, name=self.p["name"] if self.p else "", time=time.time())))

    def close(self):
        self._stop.set()
        self.save()
        LOCK.unlink(missing_ok=True)

    def save(self, force=False):
        with self.lock:
            if not self.p or not (self.dirty or force):
                return
            f = _path(self.p["id"])
            if f.exists() and time.time() - self.last_backup > 300:
                b = _dir() / "backups" / self.p["id"]
                b.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, b / f"{time.strftime('%Y%m%d-%H%M%S')}.cutiq")
                for old in sorted(b.glob("*.cutiq"))[:-20]:
                    old.unlink()
                self.last_backup = time.time()
            self.p["modified"] = time.time()
            atomic_write(f, json.dumps(self.p))
            self.dirty = False

    def _load(self, p):
        self.save()
        self.p, self.undo_, self.redo_, self.last_backup = p, [], [], 0.0
        self.rev += 1
        self._mark()
        return p

    def new(self, name, w, h, fps):
        with self.lock:
            p = new_project(name or "Untitled project", int(w) // 2 * 2, int(h) // 2 * 2, float(fps))
            p["created"] = time.time()
            from .model import check
            check(p)
            self._load(p)
            self.save(True)
            return p

    def open(self, pid):
        with self.lock:
            return self._load(read(pid))

    def restore(self, pid, file):
        if not re.fullmatch(r"\d{8}-\d{6}\.cutiq", file):
            raise ValueError("Invalid backup.")
        with self.lock:
            p = json.loads((_dir() / "backups" / pid / file).read_text("utf-8"))
            cur = _path(pid)
            if cur.exists():
                shutil.copy2(cur, _dir() / "backups" / pid / f"{time.strftime('%Y%m%d-%H%M%S')}.cutiq")
            self.p = None
            self._load(p)
            self.dirty = True
            self.save()
            return p

    def need(self) -> dict:
        if not self.p:
            raise ValueError("Open a project first.")
        return self.p

    def _pack(self):
        return zlib.compress(json.dumps(self.p).encode(), 1)

    def apply(self, ops: list, label="Edit", source="user", merge=False):
        """Run operations as one undo step. `merge` folds slider drags into the previous step."""
        with self.lock:
            q, res = O.apply(self.need(), ops)
            if not (merge and self.undo_ and self.undo_[-1][1] == label and time.time() - self.undo_[-1][3] < 1.5):
                self.undo_.append([self._pack(), label, source, time.time()])
                del self.undo_[:-150]
            else:
                self.undo_[-1][3] = time.time()
            self.redo_.clear()
            self.p, self.dirty = q, True
            self.rev += 1
            return res

    def _swap(self, a, b):
        if not a:
            return None
        blob, label, src, _ = a.pop()
        b.append([self._pack(), label, src, 0])
        self.p, self.dirty = json.loads(zlib.decompress(blob)), True
        self.rev += 1
        return label

    def undo(self):
        with self.lock:
            return self._swap(self.undo_, self.redo_)

    def redo(self):
        with self.lock:
            return self._swap(self.redo_, self.undo_)

    def undo_ai(self):
        """Step back to just before the most recent AI edit."""
        with self.lock:
            if not any(u[2] == "ai" for u in self.undo_):
                return None
            while self.undo_:
                src = self.undo_[-1][2]
                label = self._swap(self.undo_, self.redo_)
                if src == "ai":
                    return label

    def info(self) -> dict:
        return dict(rev=self.rev, can_undo=self.undo_[-1][1] if self.undo_ else None, can_redo=self.redo_[-1][1] if self.redo_ else None, history=[[u[1], u[2]] for u in self.undo_[-40:]], saved=not self.dirty)


def delete(pid):
    """Projects go to a trash folder, never straight to deletion."""
    f, t = _path(pid), _dir() / "trash"
    t.mkdir(exist_ok=True)
    os.replace(f, t / f"{int(time.time())}-{f.name}")


def duplicate(pid) -> str:
    from .model import nid
    p = read(pid)
    p["id"], p["name"], p["modified"] = nid("p"), p["name"] + " copy", time.time()
    atomic_write(_path(p["id"]), json.dumps(p))
    return p["id"]
