"""Designs of the baselines for other elimination orders, priced by frequency x tuples (-> worstcost.json).

usage: worstcost.py [SAMPLES]"""
import os, sys, json, random, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
E = os.path.dirname(HERE)
sys.path.insert(0, E)
sys.path.insert(0, HERE)
import baselines as bl, e2e_modes as md
from rq3_query import load_txt, TXT
from tpch_life import Life, DATES, DATA
from worstcase import synthesize_worst, trapped
from e2e_tane import rowkey

BASES = ("synthesis", "bccover", "conf", "iconf")


def synth_order(R, sigma_a, keys, order, prep):
    """The synthesis engine of baselines.synthesize run on an explicit FD order."""
    sigma_work, D = list(sigma_a), []
    bl._eliminate(order, sigma_work, D, prep["proj"])
    D = [(XA, p) for XA, p in D if not any(XA < XA2 for XA2, _ in D)]
    if not any(any(k <= XA for k in keys) for XA, _ in D):
        K = frozenset(min(keys, key=len))
        bl._add(D, K, bl.projection(sigma_a, K))
    return D


def orders(mode, sigma_a, prep, hot, rng, biased):
    """A random FD order that keeps the baseline's criterion; with `biased`, by the hotness of its schema next."""
    proj, mkeys, nonkey = prep["proj"], prep["mkeys"], prep["nonkey"]
    cset = set(prep["crit"])
    memo = {}

    def heat(fd):
        XA = fd[0] | fd[1]
        if XA not in memo:
            memo[XA] = sum(bl.fd_hot(g, hot) for g in bl.coolest_nonkey_fds(XA, proj[XA], mkeys[XA], hot))
        return memo[XA]

    hot_fds = [fd for fd, lv in hot.items() if lv > 1]
    host = lambda fd: not nonkey[fd[0] | fd[1]] and any(g[0] | g[1] <= fd[0] | fd[1] for g in hot_fds)
    adv = (lambda fd: (heat(fd), not host(fd))) if biased else (lambda fd: ())
    crit = {"synthesis": lambda fd: (),
            "bccover": lambda fd: (fd not in cset,),
            "conf": lambda fd: (-len(mkeys[fd[0] | fd[1]]),),
            "iconf": lambda fd: (fd not in cset, -(len(nonkey[fd[0] | fd[1]]) if fd in cset else len(mkeys[fd[0] | fd[1]])))}[mode]
    tie = {fd: rng.random() for fd in sigma_a}
    return sorted(sigma_a, key=lambda fd: crit(fd) + adv(fd) + (tie[fd],))


class Cost:
    """frequency x tuples of the mined modes on a design, from the sample's final state."""

    def __init__(self, win, modes):
        self.M, self.card, self.modes, self.memo = win.codes[-1], win.card, modes, {}

    def fragment(self, XA):
        if XA not in self.memo:
            c, cols = 0.0, sorted(XA)
            for X, A, f in self.modes:
                if A in XA and X <= XA:
                    _, g = np.unique(rowkey(self.M, cols, self.card), return_index=True)
                    rows = self.M[g]
                    nx = np.unique(rowkey(rows, sorted(X), self.card)).size
                    c += f * len(rows) / nx                 # tuples per statement: the X-group in this fragment
            self.memo[XA] = c
        return self.memo[XA]

    def __call__(self, D):
        return sum(self.fragment(XA) for XA, _ in D)


def main():
    t0 = time.time()
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    R, sigma, name = load_txt(TXT)
    rows = [l.rstrip("\n").split("\t") for l in open(DATA.format(""), encoding="utf-8")]
    win = Life(rows, DATES)
    n_train = len(DATES) // 2
    stm = md.mine(win, list(range(1, n_train)), sigma, R)[0]
    H = md.levels(stm)
    modes = [(X, A, c) for (X, A), c in stm.items() if c > 0]
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    cost = Cost(win, modes)
    ufnf = bl.synthesize(R, sigma, keys, "ufnf", hot=H, prep=prep)
    print(f"modes {[(sorted(name[a] for a in X), name[A], c) for X, A, c in modes]}; UFNF cost {cost(ufnf):.0f} "
          f"({time.time() - t0:.0f}s)", flush=True)
    rng = random.Random(0)
    res = {"ufnf": {"cost": cost(ufnf), "trapped": trapped(ufnf, H)[0]}}
    for m in BASES:
        impl = bl.synthesize(R, sigma, keys, m, prep=prep)
        heur = synthesize_worst(R, sigma, keys, m, H, prep)
        best = max([("heuristic", heur)] + [(f"{'biased' if b else 'random'}-{s}", synth_order(
            R, sigma, keys, orders(m, sigma, prep, H, rng, b), prep)) for s in range(samples) for b in (True, False)],
            key=lambda x: cost(x[1]))
        a = bl.decomp_metrics(best[1], H)
        res[m] = {"implemented": cost(impl), "heuristic_worst": cost(heur), "searched_worst": cost(best[1]),
                  "found_by": best[0], "trapped": trapped(best[1], H)[0], "schemata": len(best[1]),
                  "hmax": a["hmax"], "htot": a["htot"],
                  "fragments": [sorted(name[a] for a in XA) for XA, _ in best[1]]}
        print(f"{m:10s} cost implemented {res[m]['implemented']:.0f}, heuristic worst {res[m]['heuristic_worst']:.0f}, "
              f"searched worst {res[m]['searched_worst']:.0f} ({best[0]}; {res[m]['trapped']} trapping schemata, "
              f"hmax {a['hmax']}, htot {a['htot']}) ({time.time() - t0:.0f}s)", flush=True)
    with open(os.path.join(HERE, "worstcost.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)


if __name__ == "__main__":
    main()
