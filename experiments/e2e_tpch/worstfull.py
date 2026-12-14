"""Designs of the baselines for other elimination orders, priced by full maintenance of the lifecycle
log (-> worstfull.json).

usage: worstfull.py [SAMPLES]"""
import os, sys, json, random, time
HERE = os.path.dirname(os.path.abspath(__file__))
E = os.path.dirname(HERE)
sys.path.insert(0, E)
sys.path.insert(0, HERE)
import baselines as bl, e2e_modes as md
from rq3_query import load_txt, TXT
from tpch_life import Life, DATES, DATA
from worstcase import synthesize_worst, trapped
from worstcost import synth_order

BASES = ("synthesis", "bccover", "conf", "iconf")
OUT = os.path.join(HERE, "worstfull.json")


def criterion(mode, prep):
    """The part of the elimination order that the criterion of a baseline fixes, as a sort key."""
    mkeys, nonkey, cset = prep["mkeys"], prep["nonkey"], set(prep["crit"])
    kc = lambda fd: len(mkeys[fd[0] | fd[1]])
    fc = lambda fd: len(nonkey[fd[0] | fd[1]])
    return {"synthesis": lambda fd: (),
            "bccover": lambda fd: (fd not in cset,),
            "conf": lambda fd: (-kc(fd),),
            "iconf": lambda fd: (fd not in cset, -(fc(fd) if fd in cset else kc(fd)))}[mode]


def main():
    t0 = time.time()
    samples = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    R, sigma, name = load_txt(TXT)
    rows = [l.rstrip("\n").split("\t") for l in open(DATA.format(""), encoding="utf-8")]
    win = Life(rows, DATES)
    n_train = len(DATES) // 2
    train, test = list(range(1, n_train)), list(range(n_train, len(DATES)))
    H = md.levels(md.mine(win, train, sigma, R)[0])
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    subs = sorted(prep["proj"], key=sorted)
    detail = {}
    md.replay(win, train, {"all": subs}, detail=detail)
    w = {S: sum(v) for S, v in detail.items()}
    print(f"{len(sigma)} atomic FDs, {len(subs)} schemata, {sum(v > 0 for v in w.values())} rewritten in the training "
          f"window ({time.time() - t0:.0f}s)", flush=True)

    def wt(S):
        if S not in w:
            d = {}
            md.replay(win, train, {"k": [S]}, detail=d)
            w[S] = sum(d[S])
        return w[S]

    cost = lambda D: sum(wt(XA) for XA, _ in D)
    proj, mkeys, nonkey = prep["proj"], prep["mkeys"], prep["nonkey"]
    heat_memo = {}

    def heat(fd):
        XA = fd[0] | fd[1]
        if XA not in heat_memo:
            heat_memo[XA] = sum(bl.fd_hot(g, H) for g in bl.coolest_nonkey_fds(XA, proj[XA], mkeys[XA], H))
        return heat_memo[XA]

    hot_fds = [fd for fd, lv in H.items() if lv > 1]
    host = lambda fd: not nonkey[fd[0] | fd[1]] and any(g[0] | g[1] <= fd[0] | fd[1] for g in hot_fds)
    adv = lambda fd: (heat(fd), not host(fd))
    full = lambda fd: (w[fd[0] | fd[1]],)
    rng = random.Random(0)
    designs = {"ufnf": bl.synthesize(R, sigma, keys, "ufnf", hot=H, prep=prep)}
    found = {}
    for m in BASES:
        crit = criterion(m, prep)
        by = lambda extra: synth_order(R, sigma, keys, sorted(sigma, key=lambda fd: crit(fd) + extra(fd)), prep)
        cands = [("implemented", bl.synthesize(R, sigma, keys, m, prep=prep)),
                 ("hot", synthesize_worst(R, sigma, keys, m, H, prep)),
                 ("full", by(full)), ("full+hot", by(lambda fd: full(fd) + adv(fd))),
                 ("hot+full", by(lambda fd: adv(fd) + full(fd)))]
        for s in range(samples):
            tie = {fd: rng.random() for fd in sigma}
            jit = {fd: w[fd[0] | fd[1]] * rng.uniform(0.5, 1.5) for fd in sigma}
            cands.append((f"random-{s}", by(lambda fd: (tie[fd],))))
            cands.append((f"jitter-{s}", by(lambda fd: (jit[fd],))))
        best = max(cands, key=lambda c: cost(c[1]))
        designs[m] = cands[0][1]
        designs[m + "-worst"] = cands[1][1]
        designs[m + "-fworst"] = best[1]
        found[m] = best[0]
        print(f"{m:10s} training rows: implemented {cost(cands[0][1])}, hot worst {cost(cands[1][1])}, "
              f"full worst {cost(best[1])} (found by {best[0]}; candidates span {min(cost(c[1]) for c in cands)}.."
              f"{cost(best[1])}) ({time.time() - t0:.0f}s)", flush=True)
    frag = {k: [XA for XA, _ in D] for k, D in designs.items()}
    rp_tr, rp_te = md.replay(win, train, frag), md.replay(win, test, frag)
    res = {"found_by": found, "designs": {}}
    print(f"{'design':18s} {'schemata':>8s} {'trapped':>7s} {'hmax':>5s} {'htot':>5s} {'train rows':>10s} {'test rows':>10s}")
    for k, D in designs.items():
        a = bl.decomp_metrics(D, H)
        tr = trapped(D, H)
        res["designs"][k] = {"schemata": len(D), "trapped": tr[0], "ship_ls_fragments": tr[1], "hmax": a["hmax"],
                             "htot": a["htot"], "train_rows": sum(rp_tr[k]), "test_rows": sum(rp_te[k]),
                             "fragments": [sorted(XA) for XA, _ in D]}
        print(f"{k:18s} {len(D):8d} {tr[0]:7d} {a['hmax']:5d} {a['htot']:5d} {sum(rp_tr[k]):10d} {sum(rp_te[k]):10d}", flush=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
    print(f"done ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
