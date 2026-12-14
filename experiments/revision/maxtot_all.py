"""RQ2, maximum versus total: maximum versus total 3NF-Hotness of UFNF and iConf on the whole RQ2
workload (p in {0.2, 0.5, 1.0}, seeds 0-9, 11 benchmarks = 330 cases)."""
import sys, os, json
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl
ORDER = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "letter", "ncvoter", "lineitem", "hepatitis", "weather"]
for name in sys.argv[1:] or ORDER:
    R, sigma, keys = bl.load(bl.DATASETS[name])
    prep = bl.prepare(sigma)
    rows = []
    for p in (0.2, 0.5, 1.0):
        for seed in range(10):
            hot = bl.levels(sigma, p, seed)
            mu = bl.decomp_metrics(bl.synthesize(R, sigma, keys, "ufnf", hot=hot, prep=prep), hot)
            mi = bl.decomp_metrics(bl.synthesize(R, sigma, keys, "iconf", hot=hot, prep=prep), hot)
            rows.append({"p": p, "seed": seed, "ufnf": [mu["hmax"], mu["htot"]], "iconf": [mi["hmax"], mi["htot"]]})
    out = {"name": name}
    for p in (0.2, 0.5, 1.0):
        rs = [r for r in rows if r["p"] == p]
        out[str(p)] = {"max_lower": sum(r["ufnf"][0] < r["iconf"][0] for r in rs),
                       "tot_lower": sum(r["ufnf"][1] < r["iconf"][1] for r in rs),
                       "tot_higher": sum(r["ufnf"][1] > r["iconf"][1] for r in rs),
                       "tot_ratio": round(sum(r["ufnf"][1] for r in rs) / max(1, sum(r["iconf"][1] for r in rs)), 4),
                       "higher_cases": [r for r in rs if r["ufnf"][1] > r["iconf"][1]]}
    print(json.dumps(out), flush=True)
