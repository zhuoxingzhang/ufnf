"""RQ5: robustness of UFNF to mis-estimated hotness.

The designer synthesizes with an ESTIMATED hotness map; the workload follows the
TRUE map. The true map is the graded mode-level skew of RQ2/RQ4 (p=0.5). The
estimate is corrupted per mode with probability eps under four models:
  noise     -- the mode's level is re-drawn from the same marginal process
               (unbiased estimation error),
  inversion -- the mode's level is flipped L -> 11-L (adversarial: hot modes
               reported cold AND cold modes reported hot),
  under     -- one-sided systematic underestimation: the mode is reported cold
               (L -> 1); at eps=1 the estimate is uniform and UFNF's
               elimination order collapses onto iConf's,
  over      -- one-sided systematic overestimation: the mode is reported hot
               (L -> 10); likewise uniform at eps=1.
For each eps we synthesize UFNF from the estimate, evaluate the result under the
TRUE map, and compare against iConf (hotness-blind, hence unaffected by eps).
Reported: max and total 3NF-Hotness of UFNF's decomposition under the true map,
relative to iConf's, averaged over SEEDS true/estimate draws.

Output: pgfplots coordinates for fig:rq5, a 2x2 panel grid with one panel per
error model (noise, under, over, inversion) and four dataset curves each; the
one-sided envelope (worst under/over ratio across datasets at each eps) is
printed for reference.
"""
import sys, os, random, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baselines as bl

NAMES = ["breast", "abalone", "ncvoter", "lineitem"]
# fine grid where synthesis is cheap; lineitem (~2 s per synthesis) stays coarse
GRID = {"breast": 20, "abalone": 20, "ncvoter": 20, "lineitem": 10}
SEEDS = 50
P = 0.5
MODELS = ("noise", "inversion", "under", "over")
OFFSET = {"noise": 0, "inversion": 500, "under": 1000, "over": 1500}
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rq5_robust.json")

def corruption_plan(true_hot, model, rnd):
    """Common random numbers across eps: each mode draws one corruption threshold u
    and one replacement level; at estimate quality eps the modes with u < eps are
    corrupted, so growing eps corrupts a growing superset of modes."""
    plan = {}
    for fd in sorted(true_hot, key=lambda f: (tuple(sorted(f[0])), tuple(sorted(f[1])))):
        u = rnd.random()
        if model == "noise":
            repl = rnd.randint(1, 10) if rnd.random() < P else 1
        elif model == "inversion":
            repl = 11 - true_hot[fd]
        elif model == "under":
            repl = 1
        else:                          # over
            repl = 10
        plan[fd] = (u, repl)
    return plan

def corrupt(true_hot, plan, eps):
    return {fd: (repl if u < eps else true_hot[fd])
            for fd, (u, repl) in plan.items()}

def main():
    res = {}
    for name in NAMES:
        steps = GRID[name]
        eps_grid = [i / steps for i in range(steps + 1)]
        R, sigma, keys = bl.load(bl.DATASETS[name])
        prep = bl.prepare(sigma)
        D_ic = bl.synthesize(R, sigma, keys, "iconf", hot=None, prep=prep)
        rows = {m: {e: [] for e in eps_grid} for m in MODELS}
        for s in range(SEEDS):
            true_hot = bl.levels(sigma, P, seed=1000 + s)
            m_ic = bl.decomp_metrics(D_ic, true_hot)
            for model in MODELS:
                plan = corruption_plan(true_hot, model,
                                       random.Random(7000 + 97 * s + OFFSET[model]))
                for e in eps_grid:
                    est = corrupt(true_hot, plan, e)
                    D = bl.synthesize(R, sigma, keys, "ufnf", hot=est, prep=prep)
                    m_uf = bl.decomp_metrics(D, true_hot)
                    rows[model][e].append((m_uf["hmax"], m_ic["hmax"],
                                           m_uf["htot"], m_ic["htot"]))
        res[name] = {}
        for model in MODELS:
            pts = []
            for e in eps_grid:
                rmax = [a / b for a, b, _, _ in rows[model][e] if b > 0]
                rtot = [c / d for _, _, c, d in rows[model][e] if d > 0]
                pts.append((e, sum(rmax) / len(rmax), sum(rtot) / len(rtot)))
            res[name][model] = pts
        json.dump(res, open(OUT, "w"), indent=1)
        print(f"== {name} ==  (eps, max-ratio, total-ratio)")
        for model in MODELS:
            coords = " ".join(f"({e:.2f},{m:.3f},{t:.3f})" for e, m, t in res[name][model])
            print(f"  {model:9s}: {coords}", flush=True)

    for metric, idx in (("max", 1), ("total", 2)):
        print(f"\n%% pgfplots [{metric}]: W_true(UFNF(est)) / W_true(iConf) vs eps")
        for name in NAMES:
            print(f"% --- {name} ---")
            for model in MODELS:
                coords = " ".join(f"({p[0]:.2f},{p[idx]:.4f})" for p in res[name][model])
                print(f"\\addplot+[] coordinates {{{coords}}}; % {model}")
        # one-sided envelope: worst under/over ratio across all datasets per eps
        env = {}
        for name in NAMES:
            for model in ("under", "over"):
                for p in res[name][model]:
                    e = round(p[0], 2)
                    env[e] = max(env.get(e, 0.0), p[idx])
        coords = " ".join(f"({e:.2f},{v:.4f})" for e, v in sorted(env.items()))
        print(f"% --- one-sided envelope (max over under/over, all datasets) ---")
        print(f"\\addplot+[] coordinates {{{coords}}};")

if __name__ == "__main__":
    main()
