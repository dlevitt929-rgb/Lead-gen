"""Prepares footage and its analysis for the interface tests: python tests/seed.py. Quick when nothing changed."""
import conftest as C
from cutiq_engine import analyze, media, models

for m in models.CATALOG:
    if m["group"] == "core":
        models.download(m["id"])
import footage
for f, words in footage.build(C.CACHE / "footage").values():
    m = dict(media.probe(str(f)), id="seed")
    if words:
        analyze.set_transcript(m, words)
    analyze.analyse(m)
C.pytest_sessionfinish()
