"""RQ2 decomposition-time measurement (companion to the tab:rq2 hotness table).

Decomposition time is essentially independent of the skew p and of the hotness VALUES: every mode
runs the same structural elimination and differs only in the sort key over critical subschemata.
So we time synthesize() per (dataset, algorithm) at a single hotness assignment, over several reps
(median), with the shared structural precomputation prepare() amortized exactly as in rq2.py.
Emits one "Time (ms)" LaTeX row per dataset for splicing into tab:rq2.

Usage: python rq2_time.py [reps] [dataset ...]
"""
import sys, time, statistics as st
import baselines as b

ALGOS = ["synthesis", "bccover", "conf", "iconf", "ufnf"]
ORDER = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "letter",
         "weather", "ncvoter", "hepatitis"]

def measure(name, reps):
    R, sigma, keys = b.load(b.DATASETS[name])
    prep = b.prepare(sigma)
    hot = b.levels(sigma, 0.5, 0)                      # time is hotness-value-independent
    ms = {}
    for a in ALGOS:
        b.synthesize(R, sigma, keys, a, hot=hot, prep=prep)   # warm up
        ts = []
        for _ in range(reps):
            t0 = time.perf_counter()
            b.synthesize(R, sigma, keys, a, hot=hot, prep=prep)
            ts.append((time.perf_counter() - t0) * 1000)
        ms[a] = st.median(ts)
    return ms

def fmt(x):
    return f"{x:.1f}" if x < 100 else f"{x:.0f}"

def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    names = sys.argv[2:] or ORDER
    for name in names:
        r = 3 if name in ("weather", "hepatitis") else reps
        ms = measure(name, r)
        cell = " & ".join(fmt(ms[a]) for a in ALGOS)
        print(f" &  &  &  & Time (ms) & {cell} \\\\    %% {name}", flush=True)

if __name__ == "__main__":
    main()
