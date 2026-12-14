"""Designs that each algorithm returns for other orders of the FDs, with the gates of admissibility (3NF)
and of the algorithm's own objective.

usage: classadv.py FD_FILE HOT_JSON [--shuffles N] [--survivors N]"""
import json, os, random, sys
from collections import defaultdict

import baselines as bl

MODES = ("synthesis", "bccover", "conf", "iconf", "ufnf")

# each algorithm's own objective, as keys of `report`
OBJECTIVE = {"synthesis": (),
             "bccover": ("ncrit",),
             "conf": ("kmax", "ktot"),
             "iconf": ("fmax", "ftot"),
             "ufnf": ("hmax", "htot")}


class Machinery:
    """The synthesis walk for a given order, the two gates, and the pool of orders."""

    def __init__(self, R, sigma, keys, hot, prep=None):
        self.R, self.sigma, self.keys, self.hot = R, list(sigma), keys, hot
        self.prep = prep if prep is not None else bl.prepare(self.sigma)
        self.proj, self.mkeys = self.prep["proj"], self.prep["mkeys"]
        self.crit_set, self.noncrit_set = set(self.prep["crit"]), set(self.prep["noncrit"])
        self.memo = {}
        heat = {}
        for fd in self.sigma:
            XA = fd[0] | fd[1]
            if XA not in heat:
                heat[XA] = sum(bl.fd_hot(g, hot)
                               for g in bl.coolest_nonkey_fds(XA, self.proj[XA], self.mkeys[XA], hot))
        self.heat = heat

    def H(self, fd):
        return self.heat[fd[0] | fd[1]]

    def reprep(self, order):
        """prep with the critical and non-critical rules relisted in `order`; the dicts are order-independent."""
        p = dict(self.prep)
        p["crit"] = [f for f in order if f in self.crit_set]
        p["noncrit"] = [f for f in order if f in self.noncrit_set]
        return p

    def run(self, order, mode):
        return bl.synthesize(self.R, order, self.keys, mode, hot=self.hot, prep=self.reprep(order))

    def hosts(self, XA, pr):
        """The non-key FDs of the reduced-minimal mixed cover, the prime attributes and the number of minimal keys."""
        if XA not in self.memo:
            ks = self.mkeys.get(XA) or bl.minimal_keys(XA, pr)
            self.memo[XA] = (bl.mixed_nonkey_fds(XA, pr, ks), set().union(*ks) if ks else set(), len(ks))
        return self.memo[XA]

    def admissible(self, D):
        for XA, pr in D:
            nk, prime, _ = self.hosts(XA, pr)
            if any(next(iter(fd[1])) not in prime for fd in nk):
                return False                        # an RHS neither prime nor key-determined: not a 3NF design
        return True

    def report(self, D):
        met = bl.decomp_metrics(D, self.hot)
        f, k = [], []
        charged = 0
        for XA, pr in D:
            nk, _, nkeys = self.hosts(XA, pr)
            f.append(len(nk))
            k.append(nkeys)
            charged += sum(bl.fd_hot(fd, self.hot) for fd in nk)
        return {"hmax": met["hmax"], "htot": met["htot"], "size": met["size"], "charged": charged,
                "fmax": max(f, default=0), "ftot": sum(f), "ncrit": sum(1 for x in f if x),
                "kmax": max(k, default=0), "ktot": sum(k), "ok": self.admissible(D)}

    def orders(self, shuffles=8, survivors=8):
        sigma = self.sigma
        warm = sorted(sigma, key=lambda f: -self.H(f))
        cold = sorted(sigma, key=self.H)
        lex = sorted(sigma, key=lambda f: (sorted(f[0]), sorted(f[1])))
        out = {"cold": cold,
               "lex": lex, "lex_rev": lex[::-1],
               "level": sorted(lex, key=lambda f: len(f[0])),
               "level_rev": sorted(lex, key=lambda f: -len(f[0]))}
        picks = [f for f in warm[:survivors] if self.H(f) > 0]
        for i, f in enumerate(picks):
            out[f"forced{i}"] = [g for g in warm if g is not f] + [f]
            out[f"cforced{i}"] = [g for g in cold if g is not f] + [f]
        for s in range(shuffles):
            o = list(sigma)
            random.Random(s).shuffle(o)
            out[f"rand{s}"] = o
        return warm, out


def classes(R, sigma, keys, hot, prep=None, shuffles=8, survivors=8, modes=MODES, mach=None):
    """{mode: [(order name, report, design)]}: the distinct admissible designs over the orders whose objective
    equals that of the first order."""
    m = mach or Machinery(R, sigma, keys, hot, prep)
    warm, orders = m.orders(shuffles, survivors)
    out = {}
    for mode in modes:
        fav = m.run(warm, mode)
        base = m.report(fav)
        assert base["ok"], f"{mode}: the first order gives no admissible design"
        seen = {frozenset(XA for XA, _ in fav)}
        pool = [("fav", base, fav)]
        for name, o in orders.items():
            D = m.run(o, mode)
            r = m.report(D)
            if not r["ok"] or not all(r[q] == base[q] for q in OBJECTIVE[mode]):
                continue
            sig = frozenset(XA for XA, _ in D)
            if sig in seen:
                continue                              # the same design reached by another order
            seen.add(sig)
            pool.append((name, r, D))
        out[mode] = pool
    return out


def spread(R, sigma, keys, hot, prep=None, shuffles=8, survivors=8, modes=MODES):
    """{mode: {"fav", "adv", "reach", "reach_any", "rand", ...}}: the reports of every mode over the orders, their
    maxima, and the designs that reach them."""
    m = Machinery(R, sigma, keys, hot, prep)
    warm, orders = m.orders(shuffles, survivors)
    out = {}
    for mode in modes:
        fav = m.run(warm, mode)
        base = m.report(fav)
        assert base["ok"], f"{mode}: the first order gives no admissible design"
        cand = []
        for name, o in orders.items():
            D = m.run(o, mode)
            r = m.report(D)
            if r["ok"]:
                cand.append((name, r, D))
        obj = OBJECTIVE[mode]
        same = [(n, r, D) for n, r, D in cand if all(r[q] == base[q] for q in obj)]
        pick = lambda pool, key: max(pool, key=lambda t: (t[1][key], t[1]["htot"], t[1]["charged"]))
        best = pick(same + [("fav", base, fav)], "hmax")
        best_any = pick(cand + [("fav", base, fav)], "hmax")
        out[mode] = {
            "fav": base,
            "adv": best[1], "adv_order": best[0], "adv_design": best[2],
            "any": best_any[1], "any_order": best_any[0], "any_design": best_any[2],
            "reach": {k: max(r[k] for _, r, _ in same + [("fav", base, fav)])
                      for k in ("hmax", "htot", "charged", "size")},
            "reach_any": {k: max(r[k] for _, r, _ in cand + [("fav", base, fav)])
                          for k in ("hmax", "htot", "charged", "size")},
            "orders": len(same) + 1, "orders_any": len(cand) + 1, "rejected": len(orders) - len(cand),
            "rand": sorted(r["hmax"] for n, r, _ in cand if n.startswith("rand")),
        }
    return out


def load_hot(fdfile, hotfile):
    """A mined hotness map, keyed by atomic FD, from any run output carrying hot_modes / hot_modes_train."""
    d = json.load(open(hotfile, encoding="utf-8"))
    names = d.get("names") or json.load(open(fdfile, encoding="utf-8")).get("names")
    ix = {n: i for i, n in enumerate(names)} if names else None
    H = {}
    for row in d.get("hot_modes") or d.get("hot_modes_train") or []:
        lhs, rhs, lv = row[0], row[1], row[-1]        # [lhs, rhs, level] or [lhs, rhs, count, level]
        part = [a for a in lhs.split(",") if a]       # a constant attribute has an empty determinant
        L = frozenset(ix[a] for a in part) if ix else frozenset(map(int, part))
        H[(L, frozenset({ix[rhs] if ix else int(rhs)}))] = lv
    return H, names


def show(res, modes=MODES):
    print(f"\n{'mode':>10s} | {'fav':>16s} | {'max in its class':>24s} | {'max admissible':>24s} |")
    print(f"{'':>10s} | {'hmax htot charg':>16s} | {'hmax htot charg orders':>24s} | "
          f"{'hmax htot charg  order':>24s} |")
    print("-" * 86)
    for m in modes:
        v = res[m]
        f, a, n = v["fav"], v["reach"], v["reach_any"]
        print(f"{m:>10s} | {f['hmax']:4d} {f['htot']:4d} {f['charged']:6d} | "
              f"{a['hmax']:4d} {a['htot']:4d} {a['charged']:6d} {v['orders']:6d} | "
              f"{n['hmax']:4d} {n['htot']:4d} {n['charged']:6d} {v['any_order']:>7s} |")
    u = res.get("ufnf")
    if u:
        print()
        for m in modes:
            if m == "ufnf":
                continue
            b = res[m]["reach"]
            verdict = ("UFNF strictly better" if (u["reach"]["hmax"], u["reach"]["htot"]) <
                       (b["hmax"], b["htot"]) else
                       "tie" if (u["reach"]["hmax"], u["reach"]["htot"]) == (b["hmax"], b["htot"]) else
                       "UFNF worse")
            print(f"  vs {m:>9s} max in class: hmax {u['reach']['hmax']} vs {b['hmax']}, "
                  f"htot {u['reach']['htot']} vs {b['htot']}  -> {verdict}")



def _control():
    """Running example with SV -> M at level 8: iConf returns hmax 8 for every order, UFNF hmax 2, and synthesis
    either."""
    R = frozenset(range(5))
    sigma = [(frozenset({0, 2, 3}), frozenset({4})), (frozenset({0, 2, 4}), frozenset({3})),
             (frozenset({0, 1, 2}), frozenset({3})), (frozenset({2, 3}), frozenset({1})),
             (frozenset({0, 1, 2}), frozenset({4})), (frozenset({1, 4}), frozenset({0})),
             (frozenset({0, 4}), frozenset({1}))]
    keys = bl.minimal_keys(R, sigma)
    hot = {fd: 1 for fd in sigma}
    hot[(frozenset({2, 3}), frozenset({1}))] = 8
    res = spread(R, sigma, keys, hot, shuffles=6, survivors=4)
    show(res)
    assert res["ufnf"]["reach"]["hmax"] == 2, "UFNF must be pinned at 2 by its own objective"
    assert res["iconf"]["fav"]["hmax"] == 8 and res["iconf"]["reach"]["hmax"] == 8, (
        "iConf's criterion is not tied here, so its whole class sits at 8")
    assert res["synthesis"]["reach_any"]["hmax"] == 8, "synthesis may return the hot design"
    assert res["ufnf"]["reach_any"]["hmax"] <= 8
    print(chr(10) + "control OK: iConf 8, UFNF 2")


def main():
    a = sys.argv[1:]
    if a[:1] == ["--control"]:
        return _control()
    kw = {}
    for k in ("shuffles", "survivors"):
        if f"--{k}" in a:
            i = a.index(f"--{k}")
            kw[k] = int(a[i + 1])
            del a[i:i + 2]
    fdfile, hotfile = a[0], a[1]
    R, sigma, keys = bl.load(fdfile)
    prep = bl.prepare(sigma)
    hot, names = load_hot(fdfile, hotfile)
    print(f"{os.path.basename(fdfile)}: {len(R)} attrs, {len(sigma)} atomic FDs, {len(keys)} keys, "
          f"{len(hot)} hot modes")
    res = spread(R, sigma, keys, hot, prep=prep, **kw)
    show(res)
    nm = lambda X: ",".join(sorted(names[a] for a in X)) if names else str(sorted(X))
    for m in MODES:
        v = res[m]
        if v["adv"]["hmax"] > v["fav"]["hmax"]:
            print(f"\n{m}: hmax {v['fav']['hmax']} -> {v['adv']['hmax']} (order '{v['adv_order']}')")
            for XA, pr in v["adv_design"]:
                h = sum(bl.fd_hot(g, hot)
                        for g in bl.coolest_nonkey_fds(XA, pr, bl.minimal_keys(XA, pr), hot))
                if h == v["adv"]["hmax"]:
                    print(f"    heat {h}: {nm(XA)}")
                    break


if __name__ == "__main__":
    main()
