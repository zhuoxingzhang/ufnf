"""Preparation times of Tab. 1 (shared and UFNF's own), median of `reps` runs; updates rq2_time.json.

Usage: python rq2_prep_time.py [reps] [dataset ...]"""
import json, os, statistics as st, sys, time
import fastsyn as fs
import baselines as b

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "lineitem", "letter", "weather", "ncvoter",
         "hepatitis"]


def old_plus(eng):
    clos = {l: eng.closure(l, eng.full) for l in set(eng.lm)}
    bycl = {}
    for i, l in enumerate(eng.lm):
        bycl[clos[l]] = bycl.get(clos[l], 0) | eng.bit[i]
    out = []
    for s in eng.u["smask"]:
        covered = 0
        for c, fds in bycl.items():
            if c & s == s:
                covered |= fds
        rhs = 0
        for a in eng.attrs:
            if s >> a & 1:
                rhs |= eng.rhsof[a]
        out.append(rhs & ~covered)
    return out


def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    names = sys.argv[2:] or ORDER
    path = os.path.join(HERE, "rq2_time.json")
    out = json.load(open(path))
    for name in names:
        R, sigma, keys = b.load(b.DATASETS[name])
        tp, tu = [], []
        for _ in range(reps):
            t0 = time.perf_counter()
            eng = fs.Engine(R, sigma, keys, b.prepare(sigma))
            tp.append((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            eng.ufnf_prep()
            tu.append((time.perf_counter() - t0) * 1000)
        same = eng.u["plus"] == old_plus(eng)
        rec = out[name]
        rec.setdefault("ufnf_prep_ms_v1", rec["ufnf_prep_ms"])
        rec.setdefault("prep_ms_v1", rec["prep_ms"])
        rec["prep_ms"], rec["ufnf_prep_ms"] = st.median(tp), st.median(tu)
        json.dump(out, open(path, "w"), indent=1)
        m = rec["median_ms"]
        tot_i, tot_u = rec["prep_ms"] + m["iconf"], rec["prep_ms"] + rec["ufnf_prep_ms"] + m["ufnf"]
        print(f"{name:10s} prep={rec['prep_ms']:.1f} ufnf_prep={rec['ufnf_prep_ms']:.1f} (was "
              f"{rec['ufnf_prep_ms_v1']:.1f})  one run: iconf={tot_i:.1f} ufnf={tot_u:.1f} "
              f"ratio={tot_u / tot_i:.3f}  h+ masks unchanged: {same}", flush=True)


if __name__ == "__main__":
    main()
