"""RQ1 real-world panel: run the Retained-vs-Resolved scaling on several real
benchmark schemas (ncvoter, echo, hepatitis). The schema-derived input is the
width M of each relation's critical schema (from its mined non-key FDs); the
categorical domain D is a forward-fill parameter modelling future data growth
over a bounded domain (the full-update Retained cost is D-independent, so D's
exact value is immaterial here -- it is swept separately in the synthetic panel).
-> rq1_realworld.json
"""
import json, os, time
from rq1_run import run

# representative UFNF critical-schema width per real schema (median of its critical
# subschema arities, measured from the mined FD sets via baselines.prepare)
DATASETS = [("echo", 5), ("ncvoter", 6), ("hepatitis", 8)]
D = 32                                  # forward-fill categorical domain
SCALES = [100_000, 1_000_000, 10_000_000]
OUT = os.path.join(os.path.dirname(__file__), "rq1_realworld.json")

def reps_for(N):
    return 3 if N <= 100_000 else (2 if N <= 1_000_000 else 1)

def main():
    res = []
    t0 = time.time()
    for name, M in DATASETS:
        for N in SCALES:
            print(f"# {name} M={M} N={N}", flush=True)
            out = run(D, N, M=M, seed=hash(name) % 9973, reps=reps_for(N))
            for label, (tr, ts) in out.items():
                res.append({"dataset": name, "M": M, "D": D, "N": N,
                            "freq": label, "t_ret": tr, "t_res": ts})
            json.dump(res, open(OUT, "w"))
    print(f"# DONE {time.time()-t0:.0f}s -> {OUT}", flush=True)

if __name__ == "__main__":
    main()
