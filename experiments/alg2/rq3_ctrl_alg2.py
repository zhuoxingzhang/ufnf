"""RQ3 under controlled redundancy r (Fig. 3a, b) with Algorithm 2: the tuples rewritten in the home
schemata and with propagation, and with --wall the MySQL time at r = 1000 (database freeman, table rq3_t). Workload and
replay as in ../rq3_ctrl.py.

Usage: python rq3_ctrl_alg2.py [--wall] [dataset ...]      -> rq3_ctrl_alg2.json"""
import json, os, random, statistics as st, sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import baselines as b
import fastsyn as fs
import rq3_ctrl as rc

ALGOS = ["synthesis", "bccover", "conf", "iconf", "ufnf"]
ACC = ["home", "home_b1", "home_prop", "home_b1_prop"]


def charges(eng, D):
    """Per mode: (#schemata charged r, #schemata charged 1) under each accounting."""
    sigma = eng.sigma
    xplus = {}
    out = {a: (Counter(), Counter()) for a in ACC}
    for S, proj in D:
        nk = set(b.mixed_nonkey_fds(S, proj, b.minimal_keys(S, proj)))
        for fd in sigma:
            X, A = fd
            if not A <= S:
                continue
            if X not in xplus:
                xplus[X] = frozenset(b.closure(X, sigma))
            one = S <= xplus[X]
            if X | A <= S:
                old = fd not in nk
                for acc in ("home", "home_prop"):
                    out[acc][1 if old else 0][fd] += 1
                for acc in ("home_b1", "home_b1_prop"):
                    out[acc][1 if one else 0][fd] += 1
            else:
                for acc in ("home_prop", "home_b1_prop"):
                    out[acc][1 if one else 0][fd] += 1
    return out


def run(names, wall, N=200000, rs=(1, 10, 100, 1000), ps=(0.2, 0.5, 1.0), nops=3000, nseeds=6):
    res = {"N": N, "nops": nops, "nseeds": nseeds, "cells": []}
    for name in names:
        R, sigma, keys = b.load(b.DATASETS[name])
        eng = fs.Engine(R, sigma, keys)
        fds = sorted(sigma, key=lambda f: (tuple(sorted(f[0])), tuple(sorted(f[1]))))
        jobs = {}
        for p in ps:
            for seed in range(nseeds):
                hot = b.levels(sigma, p, seed)
                wl = random.Random(seed).choices(fds, weights=[hot[fd] for fd in fds], k=nops)
                D = {a: fs.as_design(eng, eng.ufnf(hot) if a == "ufnf" else eng.synthesize(a)) for a in ALGOS}
                jobs[p, seed] = (Counter(wl), {a: charges(eng, D[a]) for a in ALGOS})
        for r in rs:
            do_wall = wall and r == 1000
            ng = rc.build_table(N, r) if do_wall else N // r
            for p in ps:
                rows = {acc: {a: [] for a in ALGOS} for acc in ACC}
                times = {acc: {a: [] for a in ALGOS} for acc in ("home", "home_b1_prop")}
                for seed in range(nseeds):
                    freq, ch = jobs[p, seed]
                    wl = list(freq.elements())
                    for a in ALGOS:
                        for acc in ACC:
                            red, one = ch[a][acc]
                            rows[acc][a].append(rc.analytic_cost(red, one, freq, r))
                        if do_wall:
                            for acc in times:
                                red, one = ch[a][acc]
                                times[acc][a].append(rc.replay(red, one, wl, ng, N, r, seed))
                cell = {"name": name, "r": r, "p": p,
                        "rows": {acc: {a: st.mean(v) for a, v in rows[acc].items()} for acc in ACC},
                        "t": {acc: {a: st.mean(v) for a, v in times[acc].items()} for acc in times} if do_wall else None}
                res["cells"].append(cell)
                ratio = lambda d: d["ufnf"] / d["iconf"] if d["iconf"] else float("nan")
                line = f"{name} r={r} p={p} tuples UFNF/iConf " + " ".join(
                    f"{acc}={ratio(cell['rows'][acc]):.3f}" for acc in ACC)
                line += " | saved (iConf-UFNF) " + " ".join(
                    f"{acc}={cell['rows'][acc]['iconf'] - cell['rows'][acc]['ufnf']:.0f}" for acc in ACC)
                if do_wall:
                    line += " | time " + " ".join(f"{acc}={ratio(cell['t'][acc]):.3f}" for acc in cell["t"])
                print(line, flush=True)
                json.dump(res, open(os.path.join(HERE, "rq3_ctrl_alg2.json"), "w"), indent=1)
        if wall:
            rc.sh(f"DROP TABLE IF EXISTS `{rc.T}`;")
    return res


if __name__ == "__main__":
    args = sys.argv[1:]
    run([a for a in args if not a.startswith("--")] or ["breast", "abalone"], "--wall" in args)
