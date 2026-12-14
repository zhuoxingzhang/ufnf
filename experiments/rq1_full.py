"""RQ1 full runner -> rq1_results.json.
  real-world (rw)  : ncvoter, K real redundancy-prone critical non-key FDs
                     (real LHS domain D0 in [10, rows/3]), scaled 0.1m/1m/10m.
  synthetic-A (synA): controlled D x N grid -> ratio ~ N/D scaling law.
  synthetic-B (synB): column-count M sweep (wider Retained table) at fixed D,N.
Armstrong-style: Retained has X->A as non-key FD (redundancy N/D); Resolved keeps X unique.
"""
import json, random, os, time
import baselines as b
from rq1_run import sh, run

TABLE = {"ncvoter": "ncvoter(nulluc)"}
SCALES = [100_000, 1_000_000, 10_000_000]
K = 5
OUT = os.path.join(os.path.dirname(__file__), "rq1_results.json")
RESULTS = []

def dump():
    with open(OUT, "w") as f:
        json.dump(RESULTS, f)

def reps_for(N):
    return 1 if N >= 10_000_000 else 3

def pick_fds(name, seed=0):
    R, sigma, keys = b.load(b.DATASETS[name])
    prep = b.prepare(sigma)
    pool = set()
    for XA, nk in prep["nonkey"].items():
        pool |= set(nk)
    table = TABLE[name]
    total = int(sh(f"SELECT COUNT(*) FROM `{table}`;"))
    cand = []
    for (lhs, rhs) in pool:
        cols = ",".join(f"`{i}`" for i in sorted(lhs))
        d = sh(f"SELECT COUNT(DISTINCT {cols}) FROM `{table}`;")
        try:
            d = int(d)
        except ValueError:
            continue
        if 10 <= d <= total // 3:                  # redundancy-prone + meaningful update fractions
            cand.append((d, sorted(lhs), sorted(rhs)[0]))
    cand.sort()
    return random.Random(seed).sample(cand, min(K, len(cand)))

def rec(kind, dataset, fd, D, N, M, res):
    for label, (tr, ts) in res.items():
        RESULTS.append({"kind": kind, "dataset": dataset, "fd": fd, "D": D, "N": N, "M": M,
                        "freq": label, "t_ret": tr, "t_res": ts})
    dump()

def main():
    t0 = time.time()
    # ---- real-world: ncvoter ----
    fds = pick_fds("ncvoter")
    print(f"## ncvoter chose: {[(d, '/'.join(map(str,l))+'->'+str(a)) for d,l,a in fds]}", flush=True)
    for (D0, lhs, a) in fds:
        fd = "/".join(map(str, lhs)) + "->" + str(a)
        for N in SCALES:
            print(f"# RW ncvoter D0={D0} {fd} N={N}", flush=True)
            res = run(D0, N, M=3, seed=D0, reps=reps_for(N))
            rec("rw", "ncvoter", fd, D0, N, 3, res)
    # ---- synthetic-A: D x N scaling law (M=4) ----
    for D in [16, 64, 256, 1024]:
        for N in SCALES:
            print(f"# SYN-A D={D} N={N}", flush=True)
            res = run(D, N, M=4, seed=D, reps=reps_for(N))
            rec("synA", "synthetic", f"D={D}", D, N, 4, res)
    # ---- synthetic-B: column-count M sweep (D=64, N=1m) ----
    for M in [4, 8, 16, 32]:
        N = 1_000_000
        print(f"# SYN-B M={M} N={N}", flush=True)
        res = run(64, N, M=M, seed=1000 + M, reps=3)
        rec("synB", "synthetic", f"M={M}", 64, N, M, res)
    print(f"# DONE {time.time()-t0:.0f}s, {len(RESULTS)} records -> {OUT}", flush=True)

if __name__ == "__main__":
    main()
