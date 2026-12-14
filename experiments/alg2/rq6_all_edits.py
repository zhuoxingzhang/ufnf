"""RQ6 on OpenFlights: the replay of rq6_alg2.py with every statement of the later versions timed,
by class: fd and key (the semantics-preserving updates), prop (their propagation to other copies), and out (all
other edits).

usage: rq6_all_edits.py dry TAG          statements per class (offline)
       rq6_all_edits.py build TAG        rq6_alg2.py build TAG
       rq6_all_edits.py run TAG          the replay -> results/rq6_MODE/all_edits/e2e_trigger_TAG{RQ6_RUN}.json
       rq6_all_edits.py report FILE ...  ratios baseline/UFNF per class
RQ6_DESIGNS as in rq6_alg2.py."""
import json, os, statistics as st, sys

HERE = os.path.dirname(os.path.abspath(__file__))
import rq6_alg2 as rat                                  # its import sets of_e2e's designs and table prefix
import baselines as bl
import of_e2e_trigger as ot

OUT = os.path.join(rat.OUT, "all_edits")
SP_CLASSES, ALL_CLASSES = ("fd", "key"), ("fd", "key", "prop", "out")
MODES = []                                               # the cell's mined FDs as (X, A), set by setup()


def setup(tag):
    R, sigma, _ = bl.load(os.path.join(rat.RQ6, f"fds_{tag}.json"))
    names = json.load(open(os.path.join(rat.RQ6, f"fds_{tag}.json")))["names"]
    MODES[:] = [(frozenset(X), a) for X, Y in sigma for a in Y]
    meta = json.load(open(os.path.join(rat.RQ6, f"meta_{tag}.json")))
    attrs = ot.ob.relation(meta["sha0"], meta["model"])[0]
    assert list(attrs) == names, "the FDs and the replayed relation number the attributes differently"


_classify = ot.Frag.classify


def classify(self, pos, cols):
    cls, ki = _classify(self, pos, cols)
    if cls is not None:
        return cls, ki
    a = self.S[pos]
    return ("prop" if any(A == a and not (X & cols) for X, A in MODES) else "out"), None


_window = ot.window


def window(*args):
    ot.RECORDED = SP_CLASSES                             # bands go to the fragments of the SP replay
    try:
        return _window(*args)
    finally:
        ot.RECORDED = ALL_CLASSES                        # every class is timed and reported


ot.Frag.classify = classify
ot.window = window
ot.RECORDED = ALL_CLASSES


def report(paths):
    runs = [json.load(open(p)) for p in paths]
    acc = {"SP (fd+key)": SP_CLASSES, "with propagation": ("fd", "key", "prop"), "all later edits": ALL_CLASSES}
    modes = runs[0]["keep"].keys()
    for name, cls in acc.items():
        ratios = {m: [] for m in modes}
        for r in runs:
            t = {m: sum(x["exec_us"].get(c, 0) for x in r["rows"] if x["mode"] == m and x["timed"] for c in cls)
                 for m in modes}
            for m in modes:
                ratios[m].append(t[m] / t["ufnf"])
        print(f"  {name:<18} " + ", ".join(f"{m} {st.median(v):.2f}x ({'/'.join(f'{x:.2f}' for x in v)})"
                                         for m, v in ratios.items() if m != "ufnf"))


def main():
    cmd, tags = sys.argv[1], sys.argv[2:]
    if cmd == "report":
        return report(tags)
    tag = tags[0]
    setup(tag)
    os.makedirs(OUT, exist_ok=True)
    if cmd == "build":
        sys.argv = ["rq6_alg2.py", "build", tag]
        return rat.main()
    sys.argv = ["of_e2e_trigger.py", tag, "trig"] + (["dry"] if cmd == "dry" else [])
    try:
        ot.main()
    finally:
        src = os.path.join(rat.RQ6, f"e2e_trigger_{tag}.json")
        if os.path.exists(src):
            d = json.load(open(src))
            d["designs"] = rat.MODE
            d["classes"] = {"timed": list(ALL_CLASSES), "SP": list(SP_CLASSES)}
            dst = os.path.join(OUT, f"e2e_trigger_{tag}{os.environ.get('RQ6_RUN', '')}.json")
            json.dump(d, open(dst, "w"), indent=1)
            os.remove(src)
            report([dst])


if __name__ == "__main__":
    main()
