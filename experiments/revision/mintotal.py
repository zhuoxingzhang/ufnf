"""RQ2, maximum versus total: an exact min-total variant, and where it disagrees with UFNF.

Among the decompositions synthesizable from the atomic closure Sigma, UFNF minimizes the MAXIMUM
3NF-Hotness. The variant here minimizes the TOTAL 3NF-Hotness exactly: FDs that generate BCNF
schemata cost nothing and are all kept, so a design is fixed by the set of critical schemata it
keeps; a kept schema S makes every critical FD inside S available; the design is dependency-
preserving iff the kept FDs imply every critical FD; its total is the sum of the hotness of the
kept schemata that are maximal. Branch and bound over the critical schemata that contribute an FD
the BCNF part does not imply. Exact, hence only for schemata where the search finishes.

RQ2 workload: p in {0.2, 0.5, 1.0}, seeds 0-9. Per case: UFNF (max, total), iConf (max, total),
min-total design (max, total).

usage: mintotal.py [--budget=NODES] dataset [dataset ...]"""
import sys, os, json, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl


class Budget(Exception):
    pass


def min_total(sigma, prep, hot, budget):
    proj, mkeys = prep["proj"], prep["mkeys"]
    crit, noncrit = prep["crit"], prep["noncrit"]
    heat = {}
    for fd in crit:
        XA = fd[0] | fd[1]
        if XA not in heat:
            heat[XA] = bl.schema_hot(XA, proj[XA], hot, bl.coolest_nonkey_fds(XA, proj[XA], mkeys[XA], hot))
    base = list(noncrit)
    need = [fd for fd in crit if not fd[1] <= bl.closure(fd[0], base)]      # not implied by the BCNF part
    if not need:
        return 0, 0, 0
    needset = set(need)
    schemata = sorted(heat, key=lambda S: (heat[S], sorted(S)))
    avail = {S: [fd for fd in need if (fd[0] | fd[1]) <= S] for S in schemata}
    schemata = [S for S in schemata if avail[S]]

    def feasible(chosen_fds):
        gen = base + chosen_fds
        return all(fd[1] <= bl.closure(fd[0], gen) for fd in need)
    allfds = [fd for S in schemata for fd in avail[S]]
    assert feasible(allfds)
    best = {"cost": sum(heat[S] for S in schemata) + 1, "set": None}
    nodes = [0]
    # suffix availability: FDs still obtainable from schemata[i:]
    suffix = [None] * (len(schemata) + 1)
    suffix[len(schemata)] = []
    for i in range(len(schemata) - 1, -1, -1):
        suffix[i] = avail[schemata[i]] + suffix[i + 1]

    def dfs(i, chosen, fds, cost):
        nodes[0] += 1
        if nodes[0] > budget:
            raise Budget()
        if cost >= best["cost"]:
            return
        if feasible(fds):
            best["cost"], best["set"] = cost, list(chosen)
            return
        if i == len(schemata) or not feasible(fds + suffix[i]):
            return
        S = schemata[i]
        dfs(i + 1, chosen + [S], fds + avail[S], cost + heat[S])     # keep S
        dfs(i + 1, chosen, fds, cost)                                 # drop S
    dfs(0, [], [], 0)
    kept = [S for S in best["set"] if not any(S < T for T in best["set"])]
    return sum(heat[S] for S in kept), max(heat[S] for S in kept), nodes[0]


def main(argv):
    budget = 2_000_000
    names = []
    for a in argv:
        if a.startswith("--budget="):
            budget = int(a.split("=")[1])
        else:
            names.append(a)
    for name in names:
        t0 = time.time()
        R, sigma, keys = bl.load(bl.DATASETS[name])
        prep = bl.prepare(sigma)
        rows, failed = [], 0
        for p in (0.2, 0.5, 1.0):
            for seed in range(10):
                hot = bl.levels(sigma, p, seed)
                mu = bl.decomp_metrics(bl.synthesize(R, sigma, keys, "ufnf", hot=hot, prep=prep), hot)
                mi = bl.decomp_metrics(bl.synthesize(R, sigma, keys, "iconf", hot=hot, prep=prep), hot)
                try:
                    tot, mx, n = min_total(sigma, prep, hot, budget)
                except Budget:
                    failed += 1
                    continue
                rows.append({"p": p, "seed": seed, "ufnf": [mu["hmax"], mu["htot"]], "iconf": [mi["hmax"], mi["htot"]],
                             "mintot": [mx, tot], "nodes": n})
                print(json.dumps({"name": name, **rows[-1]}), file=sys.stderr, flush=True)
        agree = lambda r: r["ufnf"][0] == r["mintot"][0] and r["ufnf"][1] == r["mintot"][1]
        out = {"name": name, "cases": len(rows), "budget_exceeded": failed,
               "ufnf_is_min_total": sum(r["ufnf"][1] == r["mintot"][1] for r in rows),
               "mintot_has_higher_max": sum(r["mintot"][0] > r["ufnf"][0] for r in rows),
               "both_optimal": sum(agree(r) for r in rows),
               "sum_ufnf_total": sum(r["ufnf"][1] for r in rows), "sum_min_total": sum(r["mintot"][1] for r in rows),
               "sum_iconf_total": sum(r["iconf"][1] for r in rows),
               "sum_ufnf_max": sum(r["ufnf"][0] for r in rows), "sum_mintot_max": sum(r["mintot"][0] for r in rows),
               "secs": round(time.time() - t0, 1)}
        print(json.dumps(out), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
