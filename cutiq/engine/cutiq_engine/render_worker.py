"""Render process used by export: writes raw frames of its share of the timeline to standard output."""
import json, sys


def main():
    from .compositor import Compositor
    from .export import pack
    with open(sys.argv[1], encoding="utf-8") as f:
        j = json.load(f)
    k, out = int(sys.argv[2]), sys.stdout.buffer
    c = Compositor(j["p"])
    for a in range(k * j["chunk"], j["total"], j["n"] * j["chunk"]):
        for i in range(a, min(a + j["chunk"], j["total"])):
            out.write(pack(c.frame(j["s"], j["start"] + i * j["step"], j["alpha"]), j["alpha"]))
    out.flush()
    c.close()


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        pass
