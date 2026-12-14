"""RQ2, beyond synthesis (Corollary 4.4, Appendix D): on the benchmarks that are small enough
to enumerate every subschema, how does the maximum 3NF-Hotness of Alg. 2 compare with the optimum
over ALL lossless, dependency-preserving 3NF decompositions?

For a level w the richest decomposition of maximum level <= w takes every subschema S of R that is
in 3NF with H_3NF(S) <= w, plus a minimal key of R; dependency preservation is monotone in the
collection, so the optimum is the least w for which these subschemata preserve Sigma.
RQ2 workload: p in {0.2, 0.5, 1.0}, seeds 0-9.

usage: opt_bench.py dataset [dataset ...]"""
import sys, os, json, time, itertools
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl


def main(names):
    for name in names:
        t0 = time.time()
        R, sigma, keys = bl.load(bl.DATASETS[name])
        prep = bl.prepare(sigma)
        attrs = sorted(R)
        full_cl = {}

        def cl(X):
            if X not in full_cl:
                full_cl[X] = frozenset(bl.closure(X, sigma))
            return full_cl[X]
        # every subschema that carries an FD and is in 3NF, with its FDs, keys, non-key FDs
        subs = []
        for r in range(1, len(attrs) + 1):             # r = 1 keeps the schemata of constant attributes
            for c in itertools.combinations(attrs, r):
                S = frozenset(c)
                proj = [fd for fd in sigma if (fd[0] | fd[1]) <= S]
                if not proj:
                    continue
                nonkey = [fd for fd in proj if not cl(fd[0]) >= S]
                if nonkey:
                    ks = bl.minimal_keys(S, proj)
                    prime = frozenset().union(*ks)
                    if not all(fd[1] <= prime for fd in nonkey):
                        continue                      # not in 3NF
                else:
                    ks = None
                subs.append((S, proj, ks, nonkey))
        bcnf = [s for s in subs if not s[3]]
        crit = [s for s in subs if s[3]]
        capped = {}                                     # schema index -> FDs of the classes beyond the exact budget
        for i, (S, proj, ks, nonkey) in enumerate(crit):
            xp = {}
            for fd in nonkey:
                xp.setdefault(cl(fd[0]) & S, set()).add(fd)
            big = [F for F in xp.values() if 2 ** len(F) > (1 << 18)]
            if big:
                capped[i] = set().union(*big)
        base = [fd for S, proj, _, _ in bcnf for fd in proj]
        rows = []
        for p in (0.2, 0.5, 1.0):
            for seed in range(10):
                hot = bl.levels(sigma, p, seed)
                D = bl.synthesize(R, sigma, keys, "ufnf", hot=hot, prep=prep)
                alg = bl.decomp_metrics(D, hot)["hmax"]
                # a class beyond the budget falls back to a greedy part, which may be hotter than the optimum;
                # leaving its FDs out gives a lower bound on H_3NF(S), hence a lower bound on the optimum
                heat = sorted(((sum(bl.fd_hot(fd, hot) for fd in bl.coolest_nonkey_fds(S, proj, ks, hot)
                                    if fd not in capped.get(i, ())), i)
                               for i, (S, proj, ks, _) in enumerate(crit)), key=lambda t: t[0])
                gen = list(base)
                opt = None
                if all(fd[1] <= bl.closure(fd[0], gen) for fd in sigma):
                    opt = 0
                i = 0
                while opt is None:
                    w = heat[i][0]
                    while i < len(heat) and heat[i][0] == w:
                        gen.extend(crit[heat[i][1]][1])
                        i += 1
                    if all(fd[1] <= bl.closure(fd[0], gen) for fd in sigma):
                        opt = w
                rows.append({"p": p, "seed": seed, "alg": alg, "opt": opt})
                print(json.dumps({"name": name, **rows[-1]}), file=sys.stderr, flush=True)
        print(json.dumps({"name": name, "attrs": len(R), "subschemata_3nf": len(subs), "critical": len(crit),
                          "capped": len(capped), "cases": len(rows),
                          "alg_equals_opt": sum(r["alg"] == r["opt"] for r in rows),
                          "alg_above_opt": [r for r in rows if r["alg"] > r["opt"]],
                          "secs": round(time.time() - t0, 1)}), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
