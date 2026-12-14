"""Tab. 1 and the RQ2 counts from rq2_*.json.

Usage: python rq2_report.py [dataset ...]"""
import json, os, statistics as st, sys
import alg2 as a2
import baselines as b

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "lineitem", "letter", "weather",
         "ncvoter", "hepatitis"]
COLS = ["synthesis", "bccover", "conf", "iconf", "ufnf"]
ROWS = {"abalone": "4,177", "breast": "699", "bridges": "108", "echo": "132", "pdbx": "17.3M",
        "adult": "32.6K", "lineitem": "4.4M", "letter": "18.7K", "weather": "262.9K", "ncvoter": "1,000",
        "hepatitis": "155"}


def fmt_ms(x):
    return f"{x:.1f}" if x < 100 else f"{x:.0f}"


def main():
    names = [n for n in (sys.argv[1:] or ORDER) if os.path.exists(os.path.join(HERE, f"rq2_{n}.json"))]
    tex, tot, viol, diff = [], {"below": 0, "equal": 0, "above": 0}, [], []
    lower_max = {"fd": 0, "schema": 0}
    for name in names:
        d = json.load(open(os.path.join(HERE, f"rq2_{name}.json")))
        R, sigma, keys = b.load(b.DATASETS[name])
        crit = {frozenset(S) for S in a2.Ctx(R, sigma, keys).critical} if name not in ("weather",) else None
        ps = sorted({c["p"] for c in d["cases"]})
        allzero = all(c["alg"][m]["hmax"] == 0 for c in d["cases"] for m in COLS)
        lead = f"{name} & {d['R']} & {ROWS[name]} & {d['sigma']}"
        for p in (["all"] if allzero else ps):
            cs = [c for c in d["cases"] if allzero or c["p"] == p]
            cells = []
            for m in COLS:
                hm = st.mean(c["alg"][m]["hmax"] for c in cs)
                av = st.mean(c["alg"][m]["avg_sh"] for c in cs)
                cells.append(f"{hm:.1f}/{av:.2f}")
            best = min(range(len(COLS)), key=lambda i: tuple(map(float, cells[i].split("/"))))
            cells = [("\\textbf{" + c + "}" if c == cells[best] else c) for c in cells]
            tex.append(f"{lead} & {p} & " + " & ".join(cells) + " \\\\")
            lead = " &  &  & "
        ms = {m: st.median(c["alg"][m]["ms"] for c in d["cases"]) for m in COLS + ["ufnf_fd"]}
        tex.append(f" &  &  &  & Time (ms) & " + " & ".join(fmt_ms(ms[m]) for m in COLS) + " \\\\")
        tex.append("\\midrule")
        nd = 0
        for c in d["cases"]:
            A = c["alg"]
            u = A["ufnf"]
            base = min(A[m]["hmax"] for m in ["synthesis", "bccover", "conf", "iconf"])
            if u["hmax"] > base or u["hmax"] != c["theta_E"] or not u["valid"] or not A["ufnf_nt"]["valid"] \
                    or u["hmax"] > A["ufnf_fd"]["hmax"]:
                viol.append((name, c["p"], c["seed"], u["hmax"], base, c["theta_E"], A["ufnf_fd"]["hmax"]))
            k = "below" if u["htot"] < A["iconf"]["htot"] else "above" if u["htot"] > A["iconf"]["htot"] else "equal"
            tot[k] += 1
            lower_max["fd"] += A["ufnf_fd"]["hmax"] < A["iconf"]["hmax"]
            lower_max["schema"] += u["hmax"] < A["iconf"]["hmax"]
            if u["design"] != A["ufnf_fd"]["design"]:
                nd += 1
                new = {frozenset(S) for S in u["design"]} - {frozenset(S) for S in A["ufnf_fd"]["design"]}
                old = {frozenset(S) for S in A["ufnf_fd"]["design"]} - {frozenset(S) for S in u["design"]}
                kind = (lambda X: "?" if crit is None else
                        ("crit" if any(S in crit for S in X) else "bcnf"))
                diff.append((name, c["p"], c["seed"], len(old), len(new), kind(old | new),
                             A["ufnf_fd"]["hmax"], u["hmax"], A["ufnf_fd"]["htot"], u["htot"],
                             len(A["ufnf_fd"]["design"]), len(u["design"])))
        print(f"{name:10s} cases {len(d['cases'])}, designs differ from FD-level UFNF in {nd}; "
              f"median ms " + " ".join(f"{m}={fmt_ms(ms[m])}" for m in COLS + ["ufnf_fd"]))
    print("\n".join(tex))
    print("\nviolations (dataset, p, seed, ufnf, best baseline, theta_E, ufnf_fd):", viol or "none")
    print("total level of UFNF vs iConf:", tot)
    print("cases with max below iConf: FD-level", lower_max["fd"], " schema-level", lower_max["schema"])
    print("design differences (dataset, p, seed, #old-only, #new-only, kind, hmax fd/schema, htot fd/schema,"
          " size fd/schema):")
    for r in diff:
        print("  ", r)


if __name__ == "__main__":
    main()
