"""Time column of Tab. 1: every algorithm on the shared engine of fastsyn.py, median over the 30 maps of
a dataset, the algorithms interleaved in every repetition.

Usage: python rq2_time.py [reps] [dataset ...]      -> rq2_time.json"""
import json, os, statistics as st, sys, time
import fastsyn as fs
import baselines as b

HERE = os.path.dirname(os.path.abspath(__file__))
ALGOS = ["synthesis", "bccover", "conf", "iconf", "ufnf"]
ORDER = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "lineitem", "letter", "weather", "ncvoter",
         "hepatitis"]
MKEYS = ("size", "bcnf", "crit", "hmax", "htot")


def run(eng, a, hot):
    return eng.ufnf(hot) if a == "ufnf" else eng.synthesize(a)


def measure(name, reps):
    R, sigma, keys = b.load(b.DATASETS[name])
    t0 = time.perf_counter()
    prep = b.prepare(sigma)
    eng = fs.Engine(R, sigma, keys, prep)                  # shared by all algorithms
    t_prep = time.perf_counter() - t0
    t0 = time.perf_counter()
    eng.ufnf_prep()
    t_uprep = time.perf_counter() - t0
    ref = {(c["p"], c["seed"]): c["alg"] for c in json.load(open(os.path.join(HERE, f"rq2_{name}.json")))["cases"]}
    per = {a: [] for a in ALGOS}
    bad = []
    for (p, s), alg in sorted(ref.items()):
        hot = b.levels(sigma, p, s)
        for a in ALGOS:                                    # correctness, untimed
            D = run(eng, a, hot)
            if a in ("iconf", "ufnf"):
                ok = sorted(sorted(S) for S in D) == alg[a]["design"]
            else:
                m = b.decomp_metrics(fs.as_design(eng, D), hot)
                ok = all(m[k] == alg[a][k] for k in MKEYS)
            if not ok:
                bad.append((p, s, a))
        ts = {a: [] for a in ALGOS}
        for r in range(reps):
            for a in ALGOS[r % len(ALGOS):] + ALGOS[:r % len(ALGOS)]:
                t = time.perf_counter()
                run(eng, a, hot)
                ts[a].append((time.perf_counter() - t) * 1000)
        for a in ALGOS:
            per[a].append(st.median(ts[a]))
    row = {a: st.median(per[a]) for a in ALGOS}
    return {"prep_ms": t_prep * 1000, "ufnf_prep_ms": t_uprep * 1000, "median_ms": row,
            "max_ms": {a: max(per[a]) for a in ALGOS}, "per_map_ms": per, "mismatches": bad}


def fmt(x):
    return f"{x:.2f}" if x < 1 else f"{x:.1f}" if x < 100 else f"{x:.0f}"


def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 9
    names = sys.argv[2:] or ORDER
    path = os.path.join(HERE, "rq2_time.json")
    out = json.load(open(path)) if os.path.exists(path) else {}
    for name in names:
        res = measure(name, reps)
        out[name] = res
        json.dump(out, open(path, "w"), indent=1)
        row = res["median_ms"]
        print(f"{name:10s} " + " ".join(f"{a}={fmt(row[a])}" for a in ALGOS)
              + f"  ufnf/iconf={row['ufnf'] / row['iconf']:.2f}  prep={fmt(res['prep_ms'])} "
              f"ufnf_prep={fmt(res['ufnf_prep_ms'])}  mismatches={res['mismatches'] or 0}", flush=True)


if __name__ == "__main__":
    main()
