"""The 24 FD sets of App. C: the eleven benchmarks, six further public FD sets and the seven other TPC-H
tables; hub3 .. hub6 are the relay family of Sec. 4.4 (suffix n: without Z).
load(name) -> (R, atomic closure, minimal keys of R)."""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import baselines as b
from rq3_query import load_txt

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_NULLUC = b._NULLUC
BENCH = ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "lineitem", "letter", "weather",
         "ncvoter", "hepatitis"]
FURTHER = {"claims": "claims.json", "hospital": "hospital.json", "routes": "routes.json",
           "biocase": "t_biocase_identification_r91800_c38.json", "dblp10k": "dblp10k.json",
           "uniprot": "uniprot.json"}
TPCH = ["region", "nation", "supplier", "customer", "orders", "part", "partsupp"]
NAMES = BENCH + list(FURTHER) + [f"tpch-{t}" for t in TPCH]


def hub(k, with_z=True):
    """Relay family of Sec. 4.4: W = w1..wk, B = b1..bk, A, H, Z; WB -> A, w_i A -> H, H A -> b_j, HZ -> A."""
    import alg2 as a2
    W, B = list(range(k)), list(range(k, 2 * k))
    A, H, Z = 2 * k, 2 * k + 1, 2 * k + 2
    fs = frozenset
    fds = [(fs(W + B), fs({A}))] + [(fs({w, A}), fs({H})) for w in W] + [(fs({H, A}), fs({x})) for x in B]
    R = fs(W + B + [A, H])
    if with_z:
        fds.append((fs({H, Z}), fs({A})))
        R = R | {Z}
    sigma = a2.atomic_closure(R, fds)
    return R, sigma, b.minimal_keys(R, sigma)


def load(name):
    if name.startswith("hub"):
        return hub(int(name[3:].rstrip("n")), not name.endswith("n"))
    if name in b.DATASETS:
        return b.load(b.DATASETS[name])
    if name in FURTHER:
        return b.load(os.path.join(_NULLUC, FURTHER[name]))
    if name.startswith("tpch-"):
        R, sigma, _ = load_txt(os.path.join(_ROOT, "TPCH", "tpch-fds", f"{name[5:]}-fds.txt"))
        return R, sigma, b.minimal_keys(R, sigma)
    raise KeyError(name)
