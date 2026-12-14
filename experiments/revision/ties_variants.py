"""Sec. 4 (Ties): which part of a tie rule moves the designs? V0 = the stable sort on the stored order
of Sigma (the rule of the paper); V1 = UFNF ties by non-key-FD count f, then stored order (iConf
unchanged); V2 = V1 plus key count before the stored order, for both UFNF and iConf. The second pass
is left as in the paper.

usage: ties_variants.py dataset [dataset ...]"""
import sys, os, json
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl

def synth(R, sigma, keys, mode, hot, prep, variant, memo):
    proj, mkeys, nonkey = prep["proj"], prep["mkeys"], prep["nonkey"]
    idx = {fd: i for i, fd in enumerate(sigma)}
    f = lambda fd: len(nonkey[fd[0] | fd[1]])
    k = lambda fd: len(mkeys[fd[0] | fd[1]])
    def h(fd):
        XA = fd[0] | fd[1]
        if XA not in memo:
            memo[XA] = sum(bl.fd_hot(g, hot) for g in bl.coolest_nonkey_fds(XA, proj[XA], mkeys[XA], hot))
        return memo[XA]
    if mode == "iconf":
        key = {0: lambda fd: (-f(fd), idx[fd]), 1: lambda fd: (-f(fd), idx[fd]), 2: lambda fd: (-f(fd), -k(fd), idx[fd])}[variant]
    else:
        key = {0: lambda fd: (-h(fd), idx[fd]), 1: lambda fd: (-h(fd), -f(fd), idx[fd]), 2: lambda fd: (-h(fd), -f(fd), -k(fd), idx[fd])}[variant]
    work, D = list(sigma), []
    bl._eliminate(sorted(prep["crit"], key=key), work, D, proj)
    bl._eliminate(sorted(prep["noncrit"], key=k, reverse=True), work, D, proj)
    D = [(XA, p) for XA, p in D if not any(XA < XA2 for XA2, _ in D)]
    if not any(any(key_ <= XA for key_ in keys) for XA, _ in D):
        K = frozenset(min(keys, key=len))
        bl._add(D, K, bl.projection(sigma, K))
    return D

for name in sys.argv[1:]:
    R, sigma, keys = bl.load(bl.DATASETS[name])
    prep = bl.prepare(sigma)
    res = {}
    for mode in ("iconf", "ufnf"):
        for v in (1, 2):
            d = m = t = 0; so = sn = to = tn = 0
            for p in (0.2, 0.5, 1.0):
                for seed in range(10):
                    hot = bl.levels(sigma, p, seed)
                    memo = {}
                    old = synth(R, sigma, keys, mode, hot, prep, 0, memo)
                    ref = bl.synthesize(R, sigma, keys, mode, hot=hot, prep=prep)
                    assert [XA for XA, _ in old] == [XA for XA, _ in ref], "V0 must reproduce baselines.synthesize"
                    new = synth(R, sigma, keys, mode, hot, prep, v, memo)
                    mo, mn = bl.decomp_metrics(old, hot), bl.decomp_metrics(new, hot)
                    d += {XA for XA, _ in old} != {XA for XA, _ in new}
                    m += mo["hmax"] != mn["hmax"]; t += mo["htot"] != mn["htot"]
                    so += mo["hmax"]; sn += mn["hmax"]; to += mo["htot"]; tn += mn["htot"]
            res[f"{mode}-V{v}"] = {"design": d, "max": m, "tot": t, "sum_max": [so, sn], "sum_tot": [to, tn]}
    print(json.dumps({"name": name, **res}), flush=True)
