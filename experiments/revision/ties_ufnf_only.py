"""Sec. 4 (Ties), UFNF-only part of ties_variants.py, for the large benchmarks: does a finer tie rule
(hotness, then non-key-FD count, then key count, then stored order) change the maximum
3NF-Hotness of UFNF's design against the stored order alone?

usage: ties_ufnf_only.py dataset [dataset ...]"""
import sys, json
names, sys.argv = sys.argv[1:], sys.argv[:1]      # ties_variants runs its own loop over sys.argv on import
from ties_variants import synth, bl

for name in names:
    R, sigma, keys = bl.load(bl.DATASETS[name])
    prep = bl.prepare(sigma)
    d = m = t = 0
    so = sn = 0
    for p in (0.2, 0.5, 1.0):
        for seed in range(10):
            hot = bl.levels(sigma, p, seed)
            memo = {}
            old = synth(R, sigma, keys, "ufnf", hot, prep, 0, memo)
            new = synth(R, sigma, keys, "ufnf", hot, prep, 2, memo)
            mo, mn = bl.decomp_metrics(old, hot), bl.decomp_metrics(new, hot)
            d += {XA for XA, _ in old} != {XA for XA, _ in new}
            m += mo["hmax"] != mn["hmax"]
            t += mo["htot"] != mn["htot"]
            so += mo["hmax"]; sn += mn["hmax"]
    print(json.dumps({"name": name, "ufnf-V2": {"design": d, "max": m, "tot": t, "sum_max": [so, sn]}}), flush=True)
print("finished")
