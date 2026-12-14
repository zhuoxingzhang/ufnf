"""RQ5, re-numbering of levels (Table 3): does a monotone re-numbering of the hotness
levels change UFNF's decisions? For the RQ2 workload (p=0.5, ten seeds) we synthesize UFNF
from the true map H and from g(H) for several strictly/weakly monotone g, and evaluate every
returned design under the TRUE map H (max and total 3NF-Hotness), relative to the design
synthesized from H itself and relative to iConf (hotness-blind)."""
import sys, os, json, math, statistics as st
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl

COMPLETE = os.path.join(ROOT, "FD", "FD on Complete", "FD")
NULLUC = os.path.join(ROOT, "FD", "FD on Incomplete", "FD on NULL UNCERTAINTY", "FD")
DS = {"abalone": (COMPLETE, "abalone.json"), "adult": (COMPLETE, "adult.json"),
      "letter": (COMPLETE, "letter(non-dup).json"), "lineitem": (COMPLETE, "lineitem.json"),
      "breast": (NULLUC, "breast.json"), "bridges": (NULLUC, "bridges.json"),
      "weather": (NULLUC, "china_weather.json"), "echo": (NULLUC, "echo.json"),
      "hepatitis": (NULLUC, "hepatitis.json"), "ncvoter": (NULLUC, "ncvoter.json"),
      "pdbx": (NULLUC, "pdbx.json")}
ORDER = ["breast", "pdbx", "abalone", "adult", "bridges", "echo", "letter", "ncvoter",
         "hepatitis", "lineitem", "weather"]
G = {"square": lambda l: l * l, "exp2": lambda l: 2 ** l, "cube": lambda l: l ** 3,
     "shift+5": lambda l: l + 5, "shift+50": lambda l: l + 50,
     "sqrt-ceil": lambda l: math.ceil(math.sqrt(l)), "log2-bucket": lambda l: int(math.log2(l)) + 1}
SEEDS = range(10)
P = 0.5
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rescale.json")


def sig(D):
    return frozenset(XA for XA, _ in D)


def main():
    out = json.load(open(OUT)) if os.path.exists(OUT) else {}
    for name in ORDER:
        if name in out:
            continue
        d, f = DS[name]
        R, sigma, keys = bl.load(os.path.join(d, f))
        prep = bl.prepare(sigma)
        rec = {g: {"same": 0, "hmax_vs_H": [], "htot_vs_H": [], "hmax_vs_ic": [], "htot_vs_ic": []} for g in G}
        rec["_n"] = 0
        for seed in SEEDS:
            H = bl.levels(sigma, P, seed)
            D0 = bl.synthesize(R, sigma, keys, "ufnf", hot=H, prep=prep)
            Dic = bl.synthesize(R, sigma, keys, "iconf", hot=None, prep=prep)
            m0, mic = bl.decomp_metrics(D0, H), bl.decomp_metrics(Dic, H)
            for g, fn in G.items():
                Hg = {fd: fn(l) for fd, l in H.items()}
                Dg = bl.synthesize(R, sigma, keys, "ufnf", hot=Hg, prep=prep)
                mg = bl.decomp_metrics(Dg, H)
                r = rec[g]
                r["same"] += int(sig(Dg) == sig(D0))
                r["hmax_vs_H"].append(mg["hmax"] / m0["hmax"] if m0["hmax"] else 1.0)
                r["htot_vs_H"].append(mg["htot"] / m0["htot"] if m0["htot"] else 1.0)
                r["hmax_vs_ic"].append(mg["hmax"] / mic["hmax"] if mic["hmax"] else 1.0)
                r["htot_vs_ic"].append(mg["htot"] / mic["htot"] if mic["htot"] else 1.0)
            rec["_n"] += 1
            rec["_ufnf_vs_ic"] = rec.get("_ufnf_vs_ic", []) + [
                (m0["hmax"] / mic["hmax"] if mic["hmax"] else 1.0, m0["htot"] / mic["htot"] if mic["htot"] else 1.0)]
        summary = {g: {"same_frac": rec[g]["same"] / rec["_n"],
                       "hmax_vs_H": round(st.mean(rec[g]["hmax_vs_H"]), 4),
                       "hmax_vs_H_max": round(max(rec[g]["hmax_vs_H"]), 4),
                       "htot_vs_H": round(st.mean(rec[g]["htot_vs_H"]), 4),
                       "hmax_vs_ic": round(st.mean(rec[g]["hmax_vs_ic"]), 4),
                       "htot_vs_ic": round(st.mean(rec[g]["htot_vs_ic"]), 4)} for g in G}
        summary["ufnf_vs_ic"] = {"hmax": round(st.mean(x for x, _ in rec["_ufnf_vs_ic"]), 4),
                                 "htot": round(st.mean(y for _, y in rec["_ufnf_vs_ic"]), 4)}
        out[name] = summary
        json.dump(out, open(OUT, "w"), indent=1)
        print(name, json.dumps(summary), flush=True)


if __name__ == "__main__":
    main()
