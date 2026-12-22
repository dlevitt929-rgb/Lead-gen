"""Titles and captions. Glyphs are drawn once per state and cached; animation is applied as a transform."""
from __future__ import annotations
import json, os, platform
from functools import lru_cache
from pathlib import Path
import cv2, numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from .config import ASSETS
from .model import TEXT_STYLE, ease

CAPTION_STYLES = {
    "Clean": dict(font="Inter-600", size=50, shadow=0.7, outline=0),
    "Documentary": dict(font="Inter-600", size=46, shadow=0.8, outline=0, max_width=0.7),
    "Boxed": dict(font="Inter-600", size=42, bg="#000000", bg_opacity=0.65, shadow=0),
    "Bold highlight": dict(font="Montserrat-800", size=70, outline=7, shadow=0.4, uppercase=True, karaoke="highlight", highlight="#ffd60a", anim="pop", anim_dur=0.15),
    "Karaoke": dict(font="Montserrat-800", size=62, outline=5, karaoke="fill", highlight="#3d8bff"),
    "Word box": dict(font="Inter-800", size=62, outline=0, shadow=0.5, karaoke="box", highlight="#3d8bff"),
    "Word by word": dict(font="Anton-400", size=88, outline=4, uppercase=True, karaoke="reveal"),
    "Elegant": dict(font="PlayfairDisplay-500", size=48, shadow=0.7, anim="fade", anim_dur=0.3),
    "Handwritten": dict(font="Caveat-600", size=70, shadow=0.7, outline=0),
}
TITLES = {
    "Simple title": dict(content="Your title", style=dict(font="Inter-800", size=110, anim="fade")),
    "Cinematic": dict(content="A film by you", style=dict(font="PlayfairDisplay-500", size=96, spacing=10, anim="fade", anim_dur=1.0)),
    "Impact": dict(content="BIG STATEMENT", style=dict(font="Anton-400", size=190, uppercase=True, anim="pop")),
    "Lower third": dict(content="Name\nDescription", style=dict(font="Inter-600", size=46, align="left", bg="#0b0f17", bg_opacity=0.75, shadow=0, anim="slide_right"), pos=(-0.28, 0.33)),
    "Typewriter": dict(content="It started with a question.", style=dict(font="Inter-400", size=64, anim="typewriter", anim_dur=1.5)),
    "Chapter": dict(content="Chapter one", style=dict(font="BebasNeue-400", size=150, spacing=12, anim="slide_up")),
    "Quote": dict(content="\u201cA memorable quote.\u201d", style=dict(font="PlayfairDisplay-700", size=78, max_width=0.65, anim="fade", anim_dur=0.8)),
    "Subscribe strip": dict(content="Follow for more", style=dict(font="Montserrat-800", size=54, bg="#3d8bff", bg_opacity=1, shadow=0, anim="slide_up"), pos=(0, 0.36)),
}
ANIMS = ["none", "fade", "pop", "slide_up", "slide_down", "slide_left", "slide_right", "zoom", "typewriter", "blur_in"]
KARAOKE = ["none", "highlight", "fill", "box", "reveal"]


@lru_cache(1)
def system_fonts() -> dict[str, str]:
    dirs = {"Windows": [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", Path(os.environ.get("LOCALAPPDATA", "C:/")) / "Microsoft/Windows/Fonts"],
            "Darwin": [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]}.get(
        platform.system(), [Path("/usr/share/fonts"), Path.home() / ".fonts", Path.home() / ".local/share/fonts"])
    out = {}
    for d in dirs:
        if d.exists():
            for f in list(d.rglob("*.[to]tf")) + list(d.rglob("*.ttc")) + list(d.rglob("*.TTF")):
                try:
                    n = ImageFont.truetype(str(f), 12).getname()
                    out.setdefault(" ".join(x for x in n if x and x != "Regular"), str(f))
                except Exception:
                    continue
    return out


def fonts() -> list[str]:
    return sorted(f.stem for f in (ASSETS / "fonts").glob("*.ttf")) + sorted(system_fonts())


@lru_cache(256)
def _font(name: str, size: int):
    p = ASSETS / "fonts" / f"{name}.ttf"
    if not p.exists():
        p = Path(system_fonts().get(name) or ASSETS / "fonts" / "Inter-600.ttf")
    return ImageFont.truetype(str(p), max(4, size))


@lru_cache(8)
def _cmap(path: str) -> frozenset:
    """Characters a font can draw, read from its cmap table (formats 4 and 12)."""
    import struct
    d = Path(path).read_bytes()
    if d[:4] == b"ttcf":
        d0 = struct.unpack(">I", d[12:16])[0]
    else:
        d0 = 0
    n, out = struct.unpack(">H", d[d0 + 4:d0 + 6])[0], set()
    for i in range(n):
        tag, _, off, _ = struct.unpack(">4sIII", d[d0 + 12 + i * 16:d0 + 28 + i * 16])
        if tag == b"cmap":
            for j in range(struct.unpack(">H", d[off + 2:off + 4])[0]):
                o = off + struct.unpack(">I", d[off + 8 + j * 8:off + 12 + j * 8])[0]
                fmt = struct.unpack(">H", d[o:o + 2])[0]
                if fmt == 4:
                    sc = struct.unpack(">H", d[o + 6:o + 8])[0] // 2
                    ends = struct.unpack(f">{sc}H", d[o + 14:o + 14 + sc * 2])
                    starts = struct.unpack(f">{sc}H", d[o + 16 + sc * 2:o + 16 + sc * 4])
                    for a, b in zip(starts, ends):
                        out.update(range(a, min(b, 0xFFFE) + 1))
                elif fmt == 12:
                    for g in range(struct.unpack(">I", d[o + 12:o + 16])[0]):
                        a, b = struct.unpack(">II", d[o + 16 + g * 12:o + 24 + g * 12])
                        out.update(range(a, b + 1))
    return frozenset(out)


def _pick_font(name: str, size: int, text: str):
    """Fall back to a system font when the chosen font lacks glyphs (e.g. non-Latin captions)."""
    f = _font(name, size)
    need = {ord(c) for c in text if not c.isspace()}
    try:
        if need <= _cmap(f.path):
            return f
        for n, p in system_fonts().items():
            if need <= _cmap(p):
                return _font(n, size)
    except Exception:
        pass
    return f


def _hex(c, a=1.0):
    return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16), int(255 * a))


def _wrap(tokens, font, max_w, space, spacing):
    lines, cur, w = [], [], 0.0
    for i, t in enumerate(tokens):
        if t == "\n":
            lines.append(cur)
            cur, w = [], 0.0
            continue
        tw = font.getlength(t) + spacing * len(t)
        if cur and w + space + tw > max_w:
            lines.append(cur)
            cur, w = [], 0.0
        cur.append((i, t, tw))
        w += tw + (space if len(cur) > 1 else 0)
    lines.append(cur)
    return lines


@lru_cache(96)
def _draw(key: str):
    """-> (rgb uint8, alpha float32) tightly cropped, plus its size on the canvas."""
    k = json.loads(key)
    st, W, px, active, frac, chars = k["st"], k["W"], k["px"], k["active"], k["frac"], k["chars"]
    toks, words = [], 0
    idx = []
    for li, line in enumerate(k["text"].split("\n")):
        if li:
            toks.append("\n")
            idx.append(-1)
        for w in line.split():
            for a in range(0, len(w), 28):  # break unreadably long words
                toks.append(w[a:a + 28].upper() if st["uppercase"] else w[a:a + 28])
                idx.append(words)
            words += 1
    size = max(4, round(st["size"] * px))
    font = _pick_font(st["font"], size, "".join(t for t in toks if t != "\n"))
    sp, space = st["spacing"] * px, font.getlength(" ") + st["spacing"] * px
    longest = max((font.getlength(t) + sp * len(t) for t in toks if t != "\n"), default=0)
    if longest > max(st["max_width"], 0.9) * W and size > 8:  # one word wider than the picture: shrink instead of running off the edge
        size = max(8, int(size * max(st["max_width"], 0.9) * W / longest))
        font = _pick_font(st["font"], size, "".join(t for t in toks if t != "\n"))
        space = font.getlength(" ") + sp
    lines = _wrap(toks, font, st["max_width"] * W, space, sp)
    asc, desc = font.getmetrics()
    lh = (asc + desc) * st["line"]
    ol = round(st["outline"] * px)
    pad = int(ol + size * 0.35 + (18 * px if st["bg"] else 0))
    lw = [sum(t[2] for t in l) + space * max(0, len(l) - 1) for l in lines]
    tw, th = max(lw or [1]), lh * len(lines)
    im = Image.new("RGBA", (int(tw + pad * 2), int(th + pad * 2)), (0, 0, 0, 0))
    base = ImageDraw.Draw(im)
    if st["bg"]:
        base.rounded_rectangle([pad * 0.35, pad * 0.45, im.width - pad * 0.35, im.height - pad * 0.45], round(st["bg_radius"] * px), _hex(st["bg"], st["bg_opacity"]))
    glyph = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(glyph)
    n = 0
    for li, l in enumerate(lines):
        x = pad + {"left": 0, "center": (tw - lw[li]) / 2, "right": tw - lw[li]}[st["align"]]
        y = pad + li * lh + (lh - asc - desc) / 2
        for ti, t, w in l:
            wi = idx[ti]
            on = wi == active
            if st["karaoke"] == "reveal" and wi > active:
                x += w + space
                continue
            if chars is not None:
                t = t[:max(0, chars - n)]
                n += len(toks[ti]) + 1
            if st["karaoke"] == "box" and on:
                d.rounded_rectangle([x - size * 0.16, y - size * 0.02, x + w - sp + size * 0.16, y + asc + desc + size * 0.02], size * 0.2, _hex(st["highlight"] or "#3d8bff"))
            fill = _hex(st["highlight"] or "#ffd60a") if st["karaoke"] in ("highlight", "fill") and (on if st["karaoke"] == "highlight" else wi < active) else _hex(st["color"])

            def put(dr, col):
                if sp:
                    cx = x
                    for ch in t:
                        dr.text((cx, y), ch, font=font, fill=col, stroke_width=ol, stroke_fill=_hex(st["outline_color"]) if ol else None)
                        cx += font.getlength(ch) + sp
                else:
                    dr.text((x, y), t, font=font, fill=col, stroke_width=ol, stroke_fill=_hex(st["outline_color"]) if ol else None)
            put(d, fill)
            if st["karaoke"] == "fill" and on and frac > 0:  # partly sung word: draw the highlight clipped to the sung part
                hi = Image.new("RGBA", im.size, (0, 0, 0, 0))
                put(ImageDraw.Draw(hi), _hex(st["highlight"] or "#3d8bff"))
                box = (0, 0, int(x + w * frac), im.height)
                left = hi.crop(box)
                glyph.paste(left, (0, 0), left)
            x += w + space
    if st["shadow"] and not st["bg"]:
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh.putalpha(glyph.getchannel("A").point(lambda v: int(v * st["shadow"])))
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(size * 0.08)), (0, max(1, int(size * 0.05))))
    im.alpha_composite(glyph)
    a = np.array(im)
    rgb = np.ascontiguousarray(a[..., :3])
    al = a[..., 3].astype(np.float32) / 255
    return rgb, al


def render(clip: dict, t: float, dur: float, W: int, H: int):
    """-> (rgb, alpha, (opacity, dx, dy, scale)) or None. Offsets are fractions of the canvas."""
    tx = clip["text"]
    st = dict(TEXT_STYLE, **tx.get("style", {}))
    content = tx.get("content", "")
    if not content.strip():
        return None
    px = min(W, H * 1.2) / 1080 if W < H else H / 1080
    active, frac, chars = -1, 0.0, None
    if st["karaoke"] != "none":
        ws = tx.get("words") or []
        toks = content.split()
        if len(ws) != len(toks):  # text was edited: spread the words evenly over the clip
            ws = [dict(s=dur * i / len(toks), e=dur * (i + 1) / len(toks)) for i in range(len(toks))]
        for i, w in enumerate(ws):
            if t >= w["s"] - 0.02:
                active = i
                frac = min(1.0, (t - w["s"]) / max(0.05, w["e"] - w["s"]))
        frac = round(frac * 12) / 12 if st["karaoke"] == "fill" else 0.0
    anim, ad = st["anim"], max(0.05, min(st["anim_dur"], dur / 2))
    if anim == "typewriter":
        chars = int(len(content) * min(1.0, max(0, t) / ad)) if t < ad else None
    rgb, al = _draw(json.dumps(dict(st=st, text=content, W=W, px=px, active=active, frac=frac, chars=chars), sort_keys=True))
    op, dx, dy, sc = 1.0, 0.0, 0.0, 1.0
    if anim not in ("none", "typewriter"):
        i, o = ease(t / ad, "out"), ease((dur - t) / ad, "out")
        if anim == "pop":
            op, sc = min(1, t / ad * 2.5 + 0.2), 0.75 + 0.25 * i + 0.07 * np.sin(np.pi * min(1, t / ad))
        else:
            op = min(i, o)
            k = (1 - i) * 0.06
            dx, dy = dict(slide_up=(0, k), slide_down=(0, -k), slide_left=(k, 0), slide_right=(-k, 0)).get(anim, (0, 0))
            if anim == "zoom":
                sc = 0.85 + 0.15 * i
            if anim == "blur_in" and i < 0.98:
                r = (1 - i) * 18 * px
                rgb, al = cv2.GaussianBlur(rgb, (0, 0), max(0.3, r)), cv2.GaussianBlur(al, (0, 0), max(0.3, r))
    return rgb, al, (float(op), float(dx), float(dy), float(sc))
