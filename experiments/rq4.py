"""
RQ4 (sensitivity to update skew): sweep the hot-attribute fraction p from 0 to 1
and report each algorithm's average number of hot critical schemata, to show that
UFNF's advantage grows with skew and vanishes under uniform load. Emits pgfplots
\\addplot coordinate lines for the RQ4 figure.

Usage: python rq4.py [n_seeds] [dataset ...]
"""
import sys, statistics as st
import baselines as b

ALGOS = ["synthesis", "conf", "iconf", "ufnf"]
PS = [round(0.1 * i, 1) for i in range(11)]    # 0.0, 0.1, ..., 1.0

def sweep(name, seeds):
    R, sigma, keys = b.load(b.DATASETS[name])
    prep = b.prepare(sigma)
    out = {a: [] for a in ALGOS}
    for p in PS:
        per = {a: [] for a in ALGOS}
        for s in seeds:
            hot = b.levels(sigma, p, s)
            for a in ALGOS:
                D = b.synthesize(R, sigma, keys, a, hot=hot, prep=prep)
                per[a].append(b.decomp_metrics(D, hot)["htot"])   # total hotness-weighted non-key FD load
        for a in ALGOS:
            out[a].append(st.mean(per[a]))
    return out

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 50
    names = sys.argv[2:] or ["breast", "abalone", "ncvoter"]
    seeds = list(range(n))
    for name in names:
        out = sweep(name, seeds)
        print(f"%% {name}")
        for a in ALGOS:
            coords = " ".join(f"({p},{v:.2f})" for p, v in zip(PS, out[a]))
            print(f"\\addplot coordinates {{{coords}}};  %% {a}")
        print()

if __name__ == "__main__":
    main()
