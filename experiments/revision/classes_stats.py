"""Sec. 3.4, class statistics: how large are determinant classes on schemas beyond the
paper's eleven benchmarks? For every critical candidate subschema XA of every dataset we
record the largest determinant class (members), the largest per-class candidate count
gamma (the exponent of Alg. CoolestCover), and the number of minimum-cardinality admissible
parts (ties the coolest-cover search must compare).

usage: classes_stats.py [name ...]   names as in JSON below, or tpch-TABLE; without names, every
FD set that classes_stats.json does not hold yet is processed, smallest file first (the 24 FD sets
of the paper take a few minutes; fd-red and diabetic take far longer)."""
import sys, os, json, time, itertools
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl
from rq3_query import load_txt

COMPLETE = os.path.join(ROOT, "FD", "FD on Complete", "FD")
NULLUC = os.path.join(ROOT, "FD", "FD on Incomplete", "FD on NULL UNCERTAINTY", "FD")
JSON = {
    # the paper's eleven
    "abalone": (COMPLETE, "abalone.json"), "adult": (COMPLETE, "adult.json"),
    "letter": (COMPLETE, "letter(non-dup).json"), "lineitem": (COMPLETE, "lineitem.json"),
    "breast": (NULLUC, "breast.json"), "bridges": (NULLUC, "bridges.json"),
    "weather": (NULLUC, "china_weather.json"), "echo": (NULLUC, "echo.json"),
    "hepatitis": (NULLUC, "hepatitis.json"), "ncvoter": (NULLUC, "ncvoter.json"),
    "pdbx": (NULLUC, "pdbx.json"),
    # beyond the suite
    "claims": (NULLUC, "claims.json"), "hospital": (NULLUC, "hospital.json"),
    "routes": (NULLUC, "routes.json"), "biocase": (NULLUC, "t_biocase_identification_r91800_c38.json"),
    "dblp10k": (NULLUC, "dblp10k.json"), "fd-red": (COMPLETE, "fd-red.json"),
    "uniprot": (NULLUC, "uniprot.json"), "diabetic": (NULLUC, "diabetic.json"),
}
TPCH = ["region", "nation", "supplier", "customer", "orders", "part", "partsupp"]
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "classes_stats.json")
CAP = 22   # enumerate min-cardinality admissible parts only when |F_C| <= CAP


def stats_for(R, sigma):
    t0 = time.time()
    subs = {fd[0] | fd[1] for fd in sigma}
    rec = {"attrs": len(R), "fds": len(sigma), "cands": len(subs), "crit": 0,
           "max_members": 0, "max_gamma": 0, "max_classes": 0, "max_F": 0,
           "max_ties": 1, "capped": 0, "gamma_hist": {}}
    for XA in subs:
        proj = bl.projection(sigma, XA)
        x_plus, F = {}, []
        for fd in proj:
            if fd[0] not in x_plus:
                x_plus[fd[0]] = bl.closure(fd[0], proj)
            if not x_plus[fd[0]] >= XA:
                F.append(fd)
        if not F:
            continue
        rec["crit"] += 1
        classes = {}
        for lhs in {fd[0] for fd in F}:
            classes.setdefault(frozenset(x_plus[lhs]), set()).add(lhs)
        rec["max_classes"] = max(rec["max_classes"], len(classes))
        rec["max_F"] = max(rec["max_F"], len(F))
        ties = 1
        for cl, members in classes.items():
            F_C = [fd for fd in F if fd[0] in members]
            ambient = [fd for fd in F if fd[0] not in members]
            g = len(F_C)
            rec["max_members"] = max(rec["max_members"], len(members))
            rec["max_gamma"] = max(rec["max_gamma"], g)
            rec["gamma_hist"][g] = rec["gamma_hist"].get(g, 0) + 1
            if g > CAP:
                rec["capped"] += 1
                continue
            def admissible(P):
                base = list(P) + ambient
                return all(x_plus[X] <= bl.closure(X, base) | X for X in members)
            n_min = 0
            for size in range(g + 1):
                n_min = sum(1 for P in itertools.combinations(F_C, size) if admissible(P))
                if n_min:
                    break
            ties *= max(n_min, 1)
        rec["max_ties"] = max(rec["max_ties"], ties)
    rec["secs"] = round(time.time() - t0, 1)
    return rec


def main():
    out = {}
    if os.path.exists(OUT):
        out = json.load(open(OUT))
    jobs = [(n, "json", os.path.join(d, f)) for n, (d, f) in JSON.items()]
    jobs += [(f"tpch-{t}", "txt", os.path.join(ROOT, "TPCH", "tpch-fds", f"{t}-fds.txt")) for t in TPCH]
    # small first so partial output is useful
    jobs.sort(key=lambda j: os.path.getsize(j[2]))
    wanted = set(sys.argv[1:])
    for name, kind, path in jobs:
        if (wanted and name not in wanted) or (not wanted and name in out):
            continue
        try:
            if kind == "json":
                R, sigma, keys = bl.load(path)
            else:
                R, sigma, _ = load_txt(path)
            rec = stats_for(R, sigma)
        except Exception as e:  # keep going
            rec = {"error": repr(e)}
        out[name] = rec
        json.dump(out, open(OUT, "w"), indent=1)
        print(name, json.dumps(rec), flush=True)


if __name__ == "__main__":
    main()
