"""Natural-language brief -> structured settings. Deterministic, so it works without any language model."""
from __future__ import annotations
import re
from .scoring import CONCEPT_WORDS, content, stem

NUM = dict(a=1, an=1, one=1, two=2, three=3, four=4, five=5, six=6, seven=7, eight=8, nine=9, ten=10, twelve=12, fifteen=15, twenty=20, thirty=30, forty=40, sixty=60, ninety=90, half=0.5, couple=2)
STYLE_WORDS = {
    "cinematic": r"cinematic|filmic|movie|trailer", "documentary": r"documentar|docu\b", "emotional": r"emotional|moving|touching|heartfelt|powerful|storytelling", "travel": r"travel|holiday|vacation|trip",
    "tiktok": r"tik ?tok", "reels": r"\breels?\b|instagram", "shorts": r"youtube shorts?|\bshorts\b", "youtube": r"youtube(?! short)|long.?form|vlog", "podcast": r"podcast", "street_interview": r"street interview|interviews?\b|strangers|vox pop",
    "fitness": r"fitness|gym|workout|sports?\b|training", "nightlife": r"nightlife|party|club\b|night out", "luxury": r"luxury|premium|elegant", "funny": r"funn|humou?r|comed|hilarious|laugh",
    "educational": r"educational|tutorial|explain|lesson|teach", "business": r"business|advert|\bad\b|commercial|promo|corporate|product", "high_energy": r"high.?energy|energetic|fast.?paced|hype|action", "minimalist": r"minimal|simple|clean edit",
}
MOOD_WORDS = dict(ambient=r"ambient|calm|soft|subtle|gentle|peaceful", reflective=r"piano|reflective|emotional|sad|sombre|melanchol", cinematic=r"cinematic|epic|orchestral", uplifting=r"uplifting|hopeful|inspir|positive",
                  upbeat=r"upbeat|happy|pop\b|cheerful", energetic=r"energetic|electronic|edm|hype|workout", lofi=r"lo.?fi|chill|relaxed", tense=r"tense|suspense|dark", funky=r"funk|playful|quirky|comedy")
_n = r"(\d+(?:\.\d+)?|" + "|".join(NUM) + r")"


def number(s: str) -> float:
    return float(NUM[s]) if s in NUM else float(s)


def duration(t: str):
    """Seconds, or None. Understands '3 minutes', 'three-minute', '1:30', '90 seconds', 'half a minute'."""
    t = t.lower()
    if m := re.search(r"\b(\d{1,2}):(\d{2})\b", t):
        return int(m[1]) * 60 + int(m[2])
    if re.search(r"(?<!and a )half (?:a |an )?minute", t):
        return 30.0
    if re.search(r"(?<!and a )half (?:a |an )?hour", t):
        return 1800.0
    tot = 0.0
    for pat, k in ((r"(?:hours?|hrs?)", 3600), (r"(?:minutes?|mins?)", 60), (r"(?:seconds?|secs?|s\b)", 1)):
        if m := re.search(_n + r"(?: and a half)?[\s-]*" + pat, t):
            tot += (number(m[1]) + (0.5 if "and a half" in m[0] else 0)) * k
    return tot or None


def parse(prompt: str) -> dict:
    """Only keys that the text actually mentions are returned."""
    t, out = " " + prompt.lower().replace("\u2019", "'") + " ", {}
    extra = re.search(r"(?:and |also |plus |then )?(?:create|make|generate|add|with|and|plus)?\s*" + _n + r"\s+(?:additional |extra |more |separate |different |unique |short |vertical )*(instagram reels?|reels?|tik ?toks?|youtube shorts|shorts|short videos|clips)\b", t)
    main = t
    if extra and number(extra[1]) >= 1 and not re.search(r"\b(a|an|one)\s+(\d+[\s-]*second\s+)?(instagram )?(reel|tiktok)", extra[0]):
        out["shorts"] = int(number(extra[1]))
        main = t.replace(extra[0], " ")
    # "this hour of footage" describes the source, not the target
    tm = re.sub(r"(?:this|these|my|from|of|the)\s+(?:\w+\s+)?(?:" + _n + r"\s+)?(?:hours?|minutes?)\s+(?:of|long)\s+\w+", " ", main)
    tm = re.sub(r"(?:first|last|opening|final)\s+" + _n + r"\s+(?:seconds?|minutes?)", " ", tm)
    if d := duration(tm):
        out["duration"] = float(min(7200, max(5, d)))
    st = [k for k, p in STYLE_WORDS.items() if re.search(p, main)]
    if "documentary" in st and "emotional" in st and "emotional" not in main:
        st.remove("emotional")
    if st:
        out["styles"] = st
    if re.search(r"9[:x]16|vertical|portrait", main) or {"tiktok", "reels", "shorts"} & set(st):
        out["aspect"] = "9:16"
    for a in ("16:9", "1:1", "4:5", "21:9"):
        if a in main:
            out["aspect"] = a
    if re.search(r"\bsquare\b", main):
        out["aspect"] = "1:1"
    if re.search(r"(?:no|without|don't (?:add|use)(?: any)?) (?:background )?music", t):
        out["music"] = "none"
    elif re.search(r"music|soundtrack|\bbeat\b", t):
        near = " ".join(re.findall(r"(?:\S+\s+){0,4}(?:music|soundtrack)(?:\s+\S+){0,2}", t))
        out["music"] = next((k for k, p in MOOD_WORDS.items() if re.search(p, near)), "auto")
    if re.search(r"(?:no|without) (?:captions|subtitles)", t):
        out["captions"] = False
    elif re.search(r"caption|subtitle", t):
        out["captions"] = True
    if re.search(r"clean (?:up )?(?:the )?(?:audio|sound)|(?:remove|reduce) .*noise|enhance .*(?:audio|voice|speech)", t):
        out["clean_audio"] = True
    if re.search(r"colou?r", t):
        out["colour"] = True
    about = re.findall(r"(?:about|on the (?:topic|theme|subject) of|focus(?:ing|ed)? on|talks? about|related to|mention(?:s|ing)?)\s+([^.,;!?]+)", main)
    topic = " ".join(re.split(r"\s+(?:with|using|in (?:a|an|the) \w+ style|for (?:instagram|tiktok|youtube|reels)|and (?:add|use|include|make|create|clean|remove))\b", a)[0] for a in about)
    if not topic:
        s = {stem(w) for w in content(main)}
        topic = " ".join(k for k, v in CONCEPT_WORDS.items() if k in s or stem(k) in s and k not in ("work", "change", "home", "travel", "sport"))
    if topic.strip():
        out["topic"] = topic.strip()[:200]
    if re.search(r"chronolog|in order", t):
        out["order"] = "chronological"
    return out
