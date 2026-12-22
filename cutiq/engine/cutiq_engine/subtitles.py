"""SRT / VTT, EDL and Final Cut Pro 7 XML (readable by Premiere Pro and DaVinci Resolve)."""
from __future__ import annotations
import re
from pathlib import Path
from xml.sax.saxutils import escape
from .model import clip_media, end, seq_len, src_span


def _ts(t, sep=","):
    ms = max(0, int(round(t * 1000)))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{sep}{ms % 1000:03d}"


def dump(s, fmt="srt", offset=0) -> str:
    cs = sorted((c for t in s["tracks"] if t["role"] == "captions" and not t["hidden"] for c in t["clips"]), key=lambda c: c["start"])
    out = ["WEBVTT\n"] if fmt == "vtt" else []
    for i, c in enumerate(cs, 1):
        a, b = (c["start"] - offset) / s["fps"], (end(c) - offset) / s["fps"]
        if b <= 0:
            continue
        sp = "." if fmt == "vtt" else ","
        out.append(f"{i}\n{_ts(a, sp)} --> {_ts(b, sp)}\n{c['text']['content'].strip()}\n")
    return "\n".join(out) + "\n"


def parse(text: str) -> list[dict]:
    """SRT or VTT -> [{s, e, text}]"""
    out = []
    pat = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
    for block in re.split(r"\r?\n\s*\r?\n", text.lstrip("\ufeff")):
        m = pat.search(block)
        if not m:
            continue
        g = m.groups()
        t = lambda h, mi, s, ms: int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000
        body = re.sub(r"<[^>]+>|\{\\[^}]*\}", "", block[m.end():].split("\n", 1)[1] if "\n" in block[m.end():] else "").strip()
        a, b = t(*g[:4]), t(*g[4:])
        if body and b > a:
            out.append(dict(s=a, e=b, text=body))
    if not out:
        raise ValueError("No subtitles were found in this file.")
    return out


def to_clips(subs, fps, style, y) -> list[dict]:
    out, last = [], 0
    for q in sorted(subs, key=lambda q: q["s"]):
        a, b = max(last, round(q["s"] * fps)), round(q["e"] * fps)
        if b <= a:
            continue
        ws, d = q["text"].split(), (b - a) / fps
        out.append(dict(start=a, dur=b - a, transform=dict(y=y), text=dict(content=q["text"], style=style, words=[dict(w=w, s=d * i / len(ws), e=d * (i + 1) / len(ws)) for i, w in enumerate(ws)])))
        last = b
    return out


def _tc(f, fps):
    r = round(fps)
    f = int(f)
    return f"{f // (3600 * r):02d}:{f // (60 * r) % 60:02d}:{f // r % 60:02d}:{f % r:02d}"


def edl(p, s) -> str:
    out, n = [f"TITLE: {s['name']}", "FCM: NON-DROP FRAME", ""], 1
    for t in s["tracks"]:
        for c in t["clips"]:
            m = clip_media(p, c)
            if not m or t["kind"] == "text":
                continue
            a = c["in"] * s["fps"]
            out += [f"{n:03d}  AX       {'A' if t['kind'] == 'audio' else 'V'}     C        {_tc(a, s['fps'])} {_tc(a + src_span(c, s['fps']) * s['fps'], s['fps'])} {_tc(c['start'], s['fps'])} {_tc(end(c), s['fps'])}", f"* FROM CLIP NAME: {m['name']}", f"* SOURCE FILE: {m['path']}"]
            n += 1
    return "\n".join(out) + "\n"


def fcpxml7(p, s) -> str:
    r, ntsc = round(s["fps"]), "TRUE" if abs(s["fps"] - round(s["fps"])) > 0.01 else "FALSE"
    rate = f"<rate><timebase>{r}</timebase><ntsc>{ntsc}</ntsc></rate>"
    seen: set = set()

    def item(c, m, kind):
        a = round(c["in"] * s["fps"])
        d = round(src_span(c, s["fps"]) * s["fps"])
        if m["id"] in seen:
            fl = f'<file id="{m["id"]}"/>'
        else:
            seen.add(m["id"])
            v = f"<video><samplecharacteristics>{rate}<width>{m['width']}</width><height>{m['height']}</height></samplecharacteristics></video>" if m["kind"] != "audio" else ""
            au = "<audio><channelcount>2</channelcount></audio>" if m["has_audio"] else ""
            fl = f'<file id="{m["id"]}"><name>{escape(m["name"])}</name><pathurl>{escape(Path(m["path"]).as_uri())}</pathurl>{rate}<duration>{round(m["duration"] * s["fps"])}</duration><media>{v}{au}</media></file>'
        return f'<clipitem id="{c["id"]}"><name>{escape(c["name"] or m["name"])}</name>{rate}<duration>{round(m["duration"] * s["fps"]) or d}</duration><start>{c["start"]}</start><end>{end(c)}</end><in>{a}</in><out>{a + d}</out>{fl}' \
               + (f"<sourcetrack><mediatype>{kind}</mediatype><trackindex>1</trackindex></sourcetrack>" if kind == "audio" else "") + "</clipitem>"
    tr = {"video": [], "audio": []}
    for t in s["tracks"]:
        k = "audio" if t["kind"] == "audio" else "video"
        its = [item(c, m, k) for c in t["clips"] for m in [clip_media(p, c)] if m]
        if its:
            tr[k].append(f"<track>{''.join(its)}</track>")
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><sequence><name>{escape(s["name"])}</name><duration>{seq_len(s)}</duration>{rate}<media><video><format><samplecharacteristics>{rate}' \
           f'<width>{s["width"]}</width><height>{s["height"]}</height></samplecharacteristics></format>{"".join(tr["video"])}</video><audio>{"".join(tr["audio"])}</audio></media></sequence></xmeml>\n'
