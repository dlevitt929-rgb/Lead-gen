"""Projects on disk, undo history, backups and crash recovery."""
import json, subprocess, sys, os, time
import pytest
from cutiq_engine import store
from cutiq_engine.config import DATA


def strip(p):
    return {k: v for k, v in p.items() if k != "modified"}


def test_undo_redo_round_trip():
    s = store.Session()
    s.new("U", 1280, 720, 30)
    states = [json.dumps(strip(s.p))]
    for i in range(6):
        s.apply([dict(op="add_clip", clip=dict(kind="text", start=i * 40, dur=30, text=dict(content=f"T{i}")))], f"Add {i}")
        states.append(json.dumps(strip(s.p)))
    for st in reversed(states[:-1]):
        assert s.undo() and json.dumps(strip(s.p)) == st
    assert s.undo() is None
    for st in states[1:]:
        s.redo()
        assert json.dumps(strip(s.p)) == st
    s.close()


def test_slider_drags_are_one_undo_step():
    s = store.Session()
    s.new("U", 1280, 720, 30)
    s.apply([dict(op="add_clip", clip=dict(kind="text", start=0, dur=30))], "Add")
    c = next(c for t in s.p["sequences"][s.p["active"]]["tracks"] for c in t["clips"])["id"]
    for i in range(20):
        s.apply([dict(op="update", ids=[c], patch=dict(transform=dict(x=i / 100)))], "Move", merge=True)
    s.undo()
    from cutiq_engine.model import find
    assert find(s.p, c)[2]["transform"]["x"] == 0
    s.close()


def test_undo_ai_returns_to_before_the_ai_edit():
    s = store.Session()
    s.new("U", 1280, 720, 30)
    s.apply([dict(op="add_marker", f=1)], "mine")
    s.apply([dict(op="add_marker", f=2)], "ai", "ai")
    s.apply([dict(op="add_marker", f=3)], "mine 2")
    assert s.undo_ai() == "ai" and [m["f"] for m in s.p["sequences"][s.p["active"]]["markers"]] == [1]
    s.close()


def test_crash_is_detected_and_work_recovered():
    """Kill a session without warning, then reopen it."""
    code = """
import sys,time,os
from cutiq_engine import store
from cutiq_engine.config import settings
settings.update(dict(autosave_seconds=1))
s=store.Session(); p=s.new('Crashy',1280,720,30)
s.apply([dict(op='add_marker',f=77,name='keep me')],'x')
print(p['id'],flush=True); time.sleep(60)
"""
    q = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, env=dict(os.environ, PYTHONPATH=os.path.dirname(os.path.dirname(__file__))))
    pid = q.stdout.readline().strip()
    time.sleep(2.8)
    q.kill()
    q.wait()
    s = store.Session()
    assert s.crashed and s.crashed["project"] == pid
    s.open(pid)
    assert s.p["sequences"][s.p["active"]]["markers"][0]["name"] == "keep me"
    s.close()
    assert not store.LOCK.exists() and store.Session().crashed is None


def test_damaged_project_is_restorable():
    s = store.Session()
    pid = s.new("D", 1280, 720, 30)["id"]
    s.apply([dict(op="add_marker", f=5)], "x")
    s.last_backup = 0
    s.save()
    s.close()
    f = DATA / "projects" / f"{pid}.cutiq"
    if not f.exists():
        f = store._path(pid)
    f.write_text("{broken")
    it = next(x for x in store.listing() if x["id"] == pid)
    assert it["damaged"] and it["backups"] >= 1
    s = store.Session()
    s.restore(pid, store.backups(pid)[0]["file"])
    assert s.p["id"] == pid and not next(x for x in store.listing() if x["id"] == pid).get("damaged")
    s.close()


def test_delete_goes_to_trash_and_paths_are_validated():
    s = store.Session()
    pid = s.new("X", 1280, 720, 30)["id"]
    s.close()
    store.delete(pid)
    assert not store._path(pid).exists() and list((store._dir() / "trash").glob(f"*{pid}*"))
    for bad in ("../x", "p123", "/etc/passwd"):
        with pytest.raises(ValueError):
            store._path(bad)
