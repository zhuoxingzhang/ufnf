"""RQ6 on OpenFlights with UFNF = Algorithm 2: the pipeline of ../rq6_openflights on the designs of every algorithm.

usage: rq6_alg2.py designs TAG            designs and their levels (offline)
       rq6_alg2.py build TAG              load the designs into MySQL (of_e2e.py build)
       rq6_alg2.py trigger TAG [args]     of_e2e_trigger.py TAG [args], e.g. `dry` or `trig`
RQ6_DESIGNS: stored (default), time or history. Results go to results/rq6_MODE/; RQ6_RUN (e.g. `_run2`) is appended
to the name of a replay's result.
"""
import json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.dirname(HERE)
RQ6 = os.path.join(EXP, "rq6_openflights")
MODE = os.environ.get("RQ6_DESIGNS", "stored")
assert MODE in ("stored", "time", "history"), "RQ6_DESIGNS must be stored, time or history"
OUT = os.path.join(HERE, "results", f"rq6_{MODE}")
sys.path[:0] = [HERE, EXP, RQ6]
import baselines as bl
import alg2 as a2
import of_e2e as oe

_designs = oe.designs


def load_designs(path):
    d = json.load(open(path))
    return {m: [(frozenset(XA), [(frozenset(X), frozenset(A)) for X, A in pr]) for XA, pr in v] for m, v in d.items()}


def designs(tag):
    D, hot = _designs(tag)
    R, sigma, keys = bl.load(os.path.join(RQ6, f"fds_{tag}.json"))
    ctx = a2.Ctx(R, sigma, keys)
    if MODE == "time":
        D = load_designs(os.path.join(HERE, "rq6_designs", f"designs_{tag}_time.json"))
    else:
        if MODE == "history":
            D.update(load_designs(os.path.join(HERE, "rq6_designs", f"designs_{tag}_history.json")))
        D["ufnf"], _ = a2.alg2(ctx, hot)
    assert a2.check(D["ufnf"], ctx)
    return {m: D[m] for m in oe.MODES}, hot


oe.designs = designs
oe.label = lambda tag: f"{tag}_a2{MODE[0]}"


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    os.makedirs(OUT, exist_ok=True)
    cmd, tag = sys.argv[1], sys.argv[2]
    if cmd == "designs":
        D, hot = designs(tag)
        out = {}
        print(f"  {'algorithm':<10}{'fragments':>10}{'critical':>10}{'hmax':>6}{'htot':>6}")
        for m, d in D.items():
            r = bl.decomp_metrics(d, hot)
            out[m] = {"fragments": len(d), "critical": r["crit"], "hmax": r["hmax"], "htot": r["htot"],
                      "schemata": sorted(sorted(S) for S, _ in d)}
            print(f"  {m:<10}{len(d):>10}{r['crit']:>10}{r['hmax']:>6}{r['htot']:>6}")
        json.dump(out, open(os.path.join(OUT, f"designs_{tag}.json"), "w"), indent=1)
    elif cmd == "build":
        oe.cmd_build(tag)
    elif cmd == "trigger":
        import of_e2e_trigger as ot
        sys.argv = ["of_e2e_trigger.py", tag] + sys.argv[3:]
        try:
            ot.main()
        finally:
            src = os.path.join(RQ6, f"e2e_trigger_{tag}.json")
            if os.path.exists(src):
                shutil.move(src, os.path.join(OUT, f"e2e_trigger_{tag}{os.environ.get('RQ6_RUN', '')}.json"))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
