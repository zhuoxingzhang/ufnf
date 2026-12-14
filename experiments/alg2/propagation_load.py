"""Propagation-aware load h+ of the RQ2 designs (Sec. 4.5, App. F): the optimum over the
synthesized designs, and the maximum and total h+ of UFNF against iConf.

Usage: python propagation_load.py [--active] [dataset ...]"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ORDER = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "lineitem", "letter", "weather",
         "ncvoter", "hepatitis"]


def main():
    args = sys.argv[1:]
    act = "--active" in args
    names = [a for a in args if not a.startswith("--")] or ORDER
    kmax, ktot, kopt = ("hplus_act_max", "hplus_act_tot", "plus_act_opt") if act else \
                       ("hplus_max", "hplus_tot", "plus_opt")
    T = {"cases": 0, "opt": 0, "opt_nt": 0, "max_le": 0, "max_lt": 0, "max_gt": 0,
         "tot": {"below": 0, "equal": 0, "above": 0}, "tot_nt": {"below": 0, "equal": 0, "above": 0},
         "rel": [], "rel_nt": []}
    for name in names:
        path = os.path.join(HERE, f"rq2_{name}.json")
        if not os.path.exists(path):
            continue
        cs = json.load(open(path))["cases"]
        row = {"opt": 0, "below": 0, "above": 0}
        for c in cs:
            A = c["alg"]
            u, n, i = A["ufnf"], A["ufnf_nt"], A["iconf"]
            T["cases"] += 1
            T["opt"] += u[kmax] == c[kopt]
            T["opt_nt"] += n[kmax] == c[kopt]
            row["opt"] += u[kmax] == c[kopt]
            T["max_le"] += u[kmax] <= i[kmax]
            T["max_lt"] += u[kmax] < i[kmax]
            T["max_gt"] += u[kmax] > i[kmax]
            for key, d, lst in (("tot", u, "rel"), ("tot_nt", n, "rel_nt")):
                k = "below" if d[ktot] < i[ktot] else "above" if d[ktot] > i[ktot] else "equal"
                T[key][k] += 1
                if i[ktot]:
                    T[lst].append(1 - d[ktot] / i[ktot])
            row["below"] += u[ktot] < i[ktot]
            row["above"] += u[ktot] > i[ktot]
        print(f"{name:10s} cases {len(cs)}: UFNF at the h+ optimum {row['opt']}, total h+ below iConf "
              f"{row['below']}, above {row['above']}")
    rel = sorted(T.pop("rel"))
    reln = sorted(T.pop("rel_nt"))
    q = lambda xs, f: xs[int(f * (len(xs) - 1))] if xs else None
    print(("active modes only; " if act else "all modes; ") + json.dumps(T))
    print(f"relative total-h+ saving vs iConf (with tie-break): min {q(rel, 0):.3f} median {q(rel, .5):.3f} "
          f"max {q(rel, 1):.3f}; without: min {q(reln, 0):.3f} median {q(reln, .5):.3f} max {q(reln, 1):.3f}")


if __name__ == "__main__":
    main()
