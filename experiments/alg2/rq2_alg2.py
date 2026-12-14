"""RQ2 (Tab. 1) with Algorithm 2: per dataset, p in {0.2, 0.5, 1.0} and seeds 0-9, the designs and
levels of all algorithms, theta*_E, and the propagation-aware load h+ of every design.

Usage: python rq2_alg2.py DATASET [n_seeds]      -> rq2_DATASET.json"""
import json, os, random, sys, time
import alg2 as a2
import baselines as b

PS = [0.2, 0.5, 1.0]
FD_ALGOS = ["synthesis", "bccover", "conf", "iconf"]
HERE = os.path.dirname(os.path.abspath(__file__))


def levels_active(sigma, p, seed, scale=b.SCALE):
    """The map of baselines.levels and the set of its active modes (same random sequence)."""
    rnd = random.Random(seed)
    key = lambda f: (tuple(sorted(f[0])), tuple(sorted(f[1])))
    hot, act = {}, set()
    for fd in sorted(sigma, key=key):
        if rnd.random() < p:
            hot[fd] = rnd.randint(1, scale)
            act.add(fd)
        else:
            hot[fd] = 1
    return hot, act


def enc(D):
    return sorted(sorted(S) for S, _ in D)


def plus_optimum(ctx, hot, used=None):
    """Cor. 4.11 over the elementary pool: max(theta+, kappa+)."""
    hp = {S: ctx.hplus(S, hot, used) for S in ctx.pool}
    theta = a2.theta_star(ctx, hot, hfun=lambda S: hp[S])
    sk = [hp[S] for S in ctx.pool if any(k <= S for k in ctx.keys)]
    sk += [ctx.hplus(frozenset(k), hot, used) for k in ctx.keys]
    return max(theta, min(sk))


def main():
    name = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    only_p = float(sys.argv[3]) if len(sys.argv) > 3 else None          # optional split for large sets
    seeds = range(*map(int, sys.argv[4].split("-"))) if len(sys.argv) > 4 else range(n)
    part = f"_p{only_p}_s{sys.argv[4]}" if len(sys.argv) > 4 else (f"_p{only_p}" if only_p else "")
    R, sigma, keys = b.load(b.DATASETS[name])
    t0 = time.perf_counter()
    prep = b.prepare(sigma)
    ctx = a2.Ctx(R, sigma, keys, prep)
    t_prep = time.perf_counter() - t0
    cases = []
    for p in ([only_p] if only_p else PS):
        for s in seeds:
            hot, act = levels_active(sigma, p, s)
            assert hot == b.levels(sigma, p, s)
            rec = {"p": p, "seed": s, "active": len(act), "alg": {}}
            designs = {}
            for m in FD_ALGOS + ["ufnf_fd"]:
                t = time.perf_counter()
                D = b.synthesize(R, sigma, keys, "ufnf" if m == "ufnf_fd" else m, hot=hot, prep=prep)
                designs[m] = (D, time.perf_counter() - t)
            for m, tb in (("ufnf", True), ("ufnf_nt", False)):
                t = time.perf_counter()
                D, _ = a2.alg2(ctx, hot, tiebreak=tb)
                designs[m] = (D, time.perf_counter() - t)
            for m, (D, dt) in designs.items():
                r = b.decomp_metrics(D, hot)
                r["ms"] = dt * 1000
                r["hplus_max"], r["hplus_tot"] = a2.design_hplus(ctx, D, hot)
                r["hplus_act_max"], r["hplus_act_tot"] = a2.design_hplus(ctx, D, hot, act)
                if m in ("iconf", "ufnf", "ufnf_nt", "ufnf_fd"):
                    r["design"] = enc(D)
                    r["valid"] = a2.check(D, ctx)
                rec["alg"][m] = r
            rec["theta_E"] = a2.theta_star(ctx, hot)
            rec["plus_opt"] = plus_optimum(ctx, hot)
            rec["plus_act_opt"] = plus_optimum(ctx, hot, act)
            cases.append(rec)
            u = rec["alg"]["ufnf"]
            print(f"{name} p={p} s={s}: hmax " + " ".join(f"{m}={rec['alg'][m]['hmax']}" for m in rec["alg"])
                  + f" theta_E={rec['theta_E']} valid={u['valid']}", flush=True)
    out = {"dataset": name, "R": len(R), "sigma": len(sigma), "pool": len(ctx.pool),
           "critical_pool": len(ctx.critical), "prep_s": t_prep, "cases": cases}
    with open(os.path.join(HERE, f"rq2_{name}{part}.json"), "w") as fh:
        json.dump(out, fh)
    print(f"done {name} in {time.perf_counter() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
