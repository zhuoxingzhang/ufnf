"""Designs of the baselines for other elimination orders on the TPC-H lifecycle log.

usage: worstcase.py [N_TRAIN [R]]"""
import os, sys, json, time
HERE = os.path.dirname(os.path.abspath(__file__))
E = os.path.dirname(HERE)
sys.path.insert(0, E)
sys.path.insert(0, HERE)
import baselines as bl, e2e_modes as md
from rq3_query import load_txt, TXT
from tpch_life import Life, DATES, DATA, LS, SHIP

BASES = ("synthesis", "bccover", "conf", "iconf")
METRICS = ("hmax_train", "htot_train", "hmax_test", "htot_test", "touched_train", "touched_test")


def synthesize_worst(R, sigma_a, keys, mode, hot, prep):
    """The baseline `mode` with every choice its criterion leaves open broken against the hotness map `hot`."""
    proj, mkeys, nonkey = prep["proj"], prep["mkeys"], prep["nonkey"]
    crit, noncrit = prep["crit"], prep["noncrit"]
    memo = {}

    def heat(fd):                                     # schema 3NF-Hotness on the coolest mixed cover
        XA = fd[0] | fd[1]
        if XA not in memo:
            memo[XA] = sum(bl.fd_hot(g, hot) for g in bl.coolest_nonkey_fds(XA, proj[XA], mkeys[XA], hot))
        return memo[XA]

    hot_fds = [fd for fd, lv in hot.items() if lv > 1]
    host = lambda fd: not nonkey[fd[0] | fd[1]] and any(g[0] | g[1] <= fd[0] | fd[1] for g in hot_fds)
    adv = lambda fd: (heat(fd), not host(fd))
    f_count = lambda fd: len(nonkey[fd[0] | fd[1]])
    key_count = lambda fd: len(mkeys[fd[0] | fd[1]])
    if mode == "synthesis":
        order = sorted(sigma_a, key=adv)
    elif mode == "bccover":
        order = sorted(crit, key=adv) + sorted(noncrit, key=adv)
    elif mode == "conf":
        order = sorted(sigma_a, key=lambda fd: (-key_count(fd),) + adv(fd))
    elif mode == "iconf":
        order = (sorted(crit, key=lambda fd: (-f_count(fd),) + adv(fd))
                 + sorted(noncrit, key=lambda fd: (-key_count(fd),) + adv(fd)))
    else:
        raise ValueError(mode)
    sigma_work, D = list(sigma_a), []
    bl._eliminate(order, sigma_work, D, proj)
    D = [(XA, p) for XA, p in D if not any(XA < XA2 for XA2, _ in D)]
    if not any(any(k <= XA for k in keys) for XA, _ in D):
        K = frozenset(min(keys, key=len))
        bl._add(D, K, bl.projection(sigma_a, K))
    return D


def trapped(D, hot):
    """Critical schemata charged with a hot mode, and the fragments holding both shipdate and linestatus."""
    n = 0
    for XA, proj in D:
        nk = bl.coolest_nonkey_fds(XA, proj, bl.minimal_keys(XA, proj), hot)
        n += any(bl.fd_hot(fd, hot) > 1 for fd in nk)
    return n, sum(SHIP in XA and LS in XA for XA, _ in D)


def main():
    t0 = time.time()
    n_train = int(sys.argv[1]) if len(sys.argv) > 1 and int(sys.argv[1]) > 0 else len(DATES) // 2
    res_r = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    R, sigma, name = load_txt(TXT)
    rows = [l.rstrip("\n").split("\t") for l in open(DATA.format(f"_r{res_r}" if res_r else ""), encoding="utf-8")]
    win = Life(rows, DATES)
    train, test = list(range(1, n_train)), list(range(n_train, len(DATES)))
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    H = md.levels(md.mine(win, train, sigma, R)[0])
    H_te = md.levels(md.mine(win, test, sigma, R)[0])
    designs = {m: bl.synthesize(R, sigma, keys, m, hot=H if m == "ufnf" else None, prep=prep) for m in bl.MODES}
    for m in BASES:
        designs[m + "-worst"] = synthesize_worst(R, sigma, keys, m, H, prep)
    print(f"mined {len(H)} hot modes, designs ready ({time.time() - t0:.0f}s)", flush=True)
    frag = {nm: [XA for XA, _ in Dd] for nm, Dd in designs.items()}
    rp_tr, rp_te = md.replay(win, train, frag), md.replay(win, test, frag)
    info = {}
    for nm, Dd in designs.items():
        a, b = bl.decomp_metrics(Dd, H), bl.decomp_metrics(Dd, H_te)
        tr, sl = trapped(Dd, H)
        info[nm] = {"schemata": len(Dd), "critical": a["crit"], "hot_trapped": tr, "shipdate_linestatus_frags": sl,
                    "hmax_train": a["hmax"], "htot_train": a["htot"], "hmax_test": b["hmax"], "htot_test": b["htot"],
                    "touched_train": sum(rp_tr[nm]), "touched_test": sum(rp_te[nm])}
    order = ["ufnf"] + [x for m in BASES for x in (m, m + "-worst")]
    print(f"{'design':16s} {'schemata':>8s} {'crit':>5s} {'trapped':>7s} {'sd+ls':>5s} {'hmax_tr':>7s} {'htot_tr':>7s} "
          f"{'hmax_te':>7s} {'htot_te':>7s} {'touched_tr':>10s} {'touched_te':>10s}")
    for nm in order:
        d = info[nm]
        print(f"{nm:16s} {d['schemata']:8d} {d['critical']:5d} {d['hot_trapped']:7d} {d['shipdate_linestatus_frags']:5d} "
              f"{d['hmax_train']:7d} {d['htot_train']:7d} {d['hmax_test']:7d} {d['htot_test']:7d} "
              f"{d['touched_train']:10d} {d['touched_test']:10d}")
    for nm in order[1:]:
        print(f"UFNF vs {nm}: lower {[k for k in METRICS if info['ufnf'][k] < info[nm][k]]}, "
              f"higher {[k for k in METRICS if info['ufnf'][k] > info[nm][k]]}")
    with open(os.path.join(HERE, f"worst_t{n_train}_r{res_r}.json"), "w", encoding="utf-8") as fh:
        json.dump({"n_train": n_train, "sample": res_r, "designs": info,
                   "fragments": {nm: [sorted(name[a] for a in XA) for XA in frag[nm]] for nm in designs}}, fh)
    print(f"done ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
