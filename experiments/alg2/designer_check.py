"""The designer's check of Sec. 4.6 (App. E) on the 110 cases at p = 0.5: Osborn's test, the
schemata every synthesized design contains, and the cases where UFNF lowers the maximum of iConf.

Usage: python designer_check.py [dataset ...]      -> designer_check.json"""
import json, os, sys
import alg2 as a2
import baselines as b

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "lineitem", "letter", "weather",
         "ncvoter", "hepatitis"]


def nonredundant_slow(ctx):
    out = []
    for fd in ctx.sigma:
        rest = [g for g in ctx.sigma if g is not fd]
        if not ctx.implies(rest, [fd]):
            out.append(fd)
    return out


def nonredundant(ctx):
    """The FDs of Sigma that the other FDs do not imply (fastsyn's essential FDs; same as nonredundant_slow)."""
    import fastsyn as fs
    e = fs.Engine(ctx.R, ctx.sigma, ctx.keys, ctx.prep)
    return [fd for i, fd in enumerate(ctx.sigma) if e.ess >> i & 1]


def main():
    names = sys.argv[1:] or ORDER
    out, tot = {}, {"cases": 0, "bcnf": 0, "lower": 0, "tie": 0, "settled_map": 0, "settled_free": 0}
    for name in names:
        path = os.path.join(HERE, f"rq2_{name}.json")
        if not os.path.exists(path):
            print("missing", path)
            continue
        R, sigma, keys = b.load(b.DATASETS[name])
        ctx = a2.Ctx(R, sigma, keys)
        osborn = a2.preserves([S for S in ctx.pool if S not in ctx.critical], ctx)
        nr = nonredundant(ctx)
        forced = set()
        for fd in nr:
            XA = fd[0] | fd[1]
            cont = [S for S in ctx.pool if XA <= S]
            if len(cont) == 1:
                forced.add(cont[0])
        rec = {"osborn": osborn, "nonredundant": len(nr), "forced": len(forced),
               "forced_critical": len(forced & ctx.critical), "cases": []}
        d = json.load(open(path))
        for c in d["cases"]:
            if c["p"] != 0.5:
                continue
            hot = b.levels(sigma, 0.5, c["seed"])
            h = a2.Hot(ctx, hot)
            Di = [frozenset(S) for S in c["alg"]["iconf"]["design"]]
            hs = {S: h(S) for S in Di}
            smax = max(hs.values(), default=0)
            u = c["alg"]["ufnf"]["hmax"]
            crit = [S for S in Di if hs[S] > 0]
            r = {"seed": c["seed"], "sota_max": smax, "ufnf_max": u, "theta_E": c["theta_E"],
                 "bcnf": smax == 0, "lower": u < smax,
                 "settled_map": smax > 0 and u == smax and any(hs[S] == smax and S in forced for S in Di),
                 "settled_free": smax > 0 and u == smax and all(S in forced for S in crit)}
            rec["cases"].append(r)
            tot["cases"] += 1
            tot["bcnf"] += r["bcnf"]
            tot["lower"] += r["lower"]
            tot["tie"] += smax > 0 and u == smax
            tot["settled_map"] += r["settled_map"]
            tot["settled_free"] += r["settled_free"]
        out[name] = rec
        cs = rec["cases"]
        print(f"{name:10s} osborn={osborn!s:5s} nonredundant={len(nr):5d} forced={len(forced):4d} "
              f"(critical {rec['forced_critical']:3d}) | p=0.5: bcnf {sum(x['bcnf'] for x in cs)}, "
              f"lower {sum(x['lower'] for x in cs)}, tie {sum(x['sota_max'] > 0 and not x['lower'] for x in cs)}, "
              f"settled with map {sum(x['settled_map'] for x in cs)}, hotness-free {sum(x['settled_free'] for x in cs)}",
              flush=True)
    print("total:", tot)
    json.dump(out, open(os.path.join(HERE, "designer_check.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
