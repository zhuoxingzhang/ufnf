"""RQ5, re-numbering of levels: per-case values behind
the means of rescale.py. For the RQ2 workload (p = 0.5, seeds 0-9) UFNF is
synthesized from g(H) for seven order-preserving maps g and evaluated under the true map H.
Per case: maximum of the design from H, of the design from g(H), and of iConf's design.

usage: renumber_cases.py [dataset ...]"""
import sys, os, json, math
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl

ORDER = ["breast", "pdbx", "abalone", "adult", "bridges", "echo", "letter", "ncvoter",
         "hepatitis", "lineitem", "weather"]
G = {"square": lambda l: l * l, "cube": lambda l: l ** 3, "exp2": lambda l: 2 ** l,
     "shift+5": lambda l: l + 5, "shift+50": lambda l: l + 50,
     "sqrt-ceil": lambda l: math.ceil(math.sqrt(l)), "log2-bucket": lambda l: int(math.log2(l)) + 1}

for name in sys.argv[1:] or ORDER:
    R, sigma, keys = bl.load(bl.DATASETS[name])
    prep = bl.prepare(sigma)
    out = {"name": name, "cases": 0, "above_iconf": [], "changed_max": 0, "mean_ratio": {}}
    ratios = {g: [] for g in G}
    for seed in range(10):
        H = bl.levels(sigma, 0.5, seed)
        m0 = bl.decomp_metrics(bl.synthesize(R, sigma, keys, "ufnf", hot=H, prep=prep), H)["hmax"]
        mic = bl.decomp_metrics(bl.synthesize(R, sigma, keys, "iconf", hot=H, prep=prep), H)["hmax"]
        for g, fn in G.items():
            Hg = {fd: fn(l) for fd, l in H.items()}
            mg = bl.decomp_metrics(bl.synthesize(R, sigma, keys, "ufnf", hot=Hg, prep=prep), H)["hmax"]
            out["cases"] += 1
            out["changed_max"] += mg != m0
            ratios[g].append(mg / m0 if m0 else 1.0)
            if mg > mic:
                out["above_iconf"].append({"seed": seed, "g": g, "from_H": m0, "from_gH": mg, "iconf": mic})
    out["mean_ratio"] = {g: round(sum(v) / len(v), 4) for g, v in ratios.items()}
    print(json.dumps(out), flush=True)
print("finished")
