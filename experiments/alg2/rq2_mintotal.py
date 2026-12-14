"""Synthesized designs of minimum total level (branch and bound of ../revision/mintotal.py) against
UFNF, on the five benchmarks whose search completes (App. F).

Usage: python rq2_mintotal.py [dataset ...]"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "revision"))
sys.path.insert(0, os.path.dirname(HERE))
import baselines as b
import mintotal as mt


def main():
    names = sys.argv[1:] or ["abalone", "breast", "bridges", "echo", "pdbx"]
    allc = {"cases": 0, "ufnf_min_total": 0, "disagree": []}
    for name in names:
        R, sigma, keys = b.load(b.DATASETS[name])
        prep = b.prepare(sigma)
        d = json.load(open(os.path.join(HERE, f"rq2_{name}.json")))
        n = hit = 0
        for c in d["cases"]:
            hot = b.levels(sigma, c["p"], c["seed"])
            tot, mx, nodes = mt.min_total(sigma, prep, hot, 2_000_000)
            u = c["alg"]["ufnf"]
            n += 1
            if u["htot"] == tot:
                hit += 1
            else:
                allc["disagree"].append((name, c["p"], c["seed"], u["hmax"], u["htot"], mx, tot))
        allc["cases"] += n
        allc["ufnf_min_total"] += hit
        print(f"{name:8s} UFNF attains the minimum total in {hit} of {n}", flush=True)
    print("total:", allc["ufnf_min_total"], "of", allc["cases"])
    print("disagreements (dataset, p, seed, ufnf max, ufnf total, min-total max, min total):")
    for r in allc["disagree"]:
        print("  ", r)


if __name__ == "__main__":
    main()
