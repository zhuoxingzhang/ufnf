"""Algorithm 2 against iConf under a uniform map on the 24 FD sets (Sec. 4.3): the designs that
differ, the schemata they differ in, and their maximum and total levels.

Usage: python uniform_iconf.py [name ...]      -> uniform_iconf.json"""
import json, os, sys, time
import alg2 as a2
import baselines as b
import sets24

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "uniform_iconf.json")


def main():
    names = sys.argv[1:] or sets24.NAMES
    res = json.load(open(OUT)) if os.path.exists(OUT) else {}
    for name in names:
        t0 = time.perf_counter()
        R, sigma, keys = sets24.load(name)
        ctx = a2.Ctx(R, sigma, keys)
        hot = {fd: 1 for fd in sigma}
        Di = b.synthesize(R, sigma, keys, "iconf", hot=hot, prep=ctx.prep)
        rec = {"R": len(R), "sigma": len(sigma), "pool": len(ctx.pool), "critical_pool": len(ctx.critical)}
        mi = b.decomp_metrics(Di, hot)
        rec["iconf"] = {"max": mi["hmax"], "tot": mi["htot"], "size": len(Di), "crit": mi["crit"]}
        si = {S for S, _ in Di}
        for tag, tb in (("ufnf", True), ("ufnf_nt", False)):
            D, _ = a2.alg2(ctx, hot, tiebreak=tb)
            m = b.decomp_metrics(D, hot)
            s = {S for S, _ in D}
            only_i, only_u = si - s, s - si
            kind = lambda X: sorted("crit" if (S in ctx.critical or (S not in ctx.prep["nonkey"] and
                                                a2.Hot(ctx, hot)(S) > 0)) else "bcnf" for S in X)
            rec[tag] = {"max": m["hmax"], "tot": m["htot"], "size": len(D), "crit": m["crit"],
                        "identical": s == si, "only_iconf": kind(only_i), "only_ufnf": kind(only_u),
                        "valid": a2.check(D, ctx)}
        rec["s"] = time.perf_counter() - t0
        res[name] = rec
        json.dump(res, open(OUT, "w"), indent=1)
        u = rec["ufnf"]
        print(f"{name:14s} |S|={len(sigma):6d} identical={u['identical']!s:5s} "
              f"max {rec['iconf']['max']}->{u['max']} tot {rec['iconf']['tot']}->{u['tot']} "
              f"size {rec['iconf']['size']}->{u['size']} only_iconf={u['only_iconf']} only_ufnf={u['only_ufnf']} "
              f"| no tie-break identical={rec['ufnf_nt']['identical']} ({rec['s']:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
