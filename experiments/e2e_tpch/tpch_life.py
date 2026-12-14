"""TPC-H lineitem order lifecycle: the status rules of Clause 4.2.3 over a 5% order sample, monthly
snapshots, and the update modes mined from them.

usage: tpch_life.py [N_TRAIN [R]]   (N_TRAIN 0 = half of the snapshots; R = order sample l_orderkey % 20 = R)"""
import os, sys, json, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
E = os.path.dirname(HERE)
sys.path.insert(0, E)
import baselines as bl, e2e_modes as md
from rq3_query import load_txt, TXT

DATA = os.path.join(os.environ.get("TPCH_LIFE_DIR", os.path.join(HERE, "data")), "lineitem_s20{}.tsv")    # lineitem JOIN orders WHERE l_orderkey % 20 = r
COLS = ["l_shipdate", "l_orderkey", "l_discount", "l_extendedprice", "l_suppkey", "l_quantity", "l_returnflag",
        "l_partkey", "l_linestatus", "l_tax", "l_commitdate", "l_receiptdate", "l_shipmode", "l_linenumber",
        "l_shipinstruct", "l_comment"]                     # attribute ids 1..16 of lineitem-fds.txt, then o_orderdate
RF, LS, SHIP, REC = 7, 9, 1, 12
DATES = [f"{y}-{m:02d}-01" for y, m in [(1993, 12)] + [(1994, k) for k in range(1, 13)] + [(1995, k) for k in range(1, 7)]]
DATES.append("1995-06-16")                                 # the table's current date: its final state
METRICS = ("hmax_train", "htot_train", "hmax_test", "htot_test", "touched_train", "touched_test")
BASES = ("synthesis", "bccover", "conf", "iconf")


class Life:
    """Snapshots of the sampled line items at the given dates, in the Window interface of e2e_modes.
    Column 0 is a constant placeholder so that attribute id a is column a."""

    def __init__(self, rows, dates):
        n, self.m = len(rows), 17
        codes = np.zeros((n, self.m), dtype=np.int64)
        self.card = [1] * self.m
        for a in range(1, 17):
            if a in (RF, LS):
                continue
            d = {}
            codes[:, a] = [d.setdefault(r[a - 1], len(d)) for r in rows]
            self.card[a] = len(d)
        self.card[LS], self.card[RF] = 2, 3                  # linestatus F/O, returnflag N/R/A
        ship = np.array([r[SHIP - 1] for r in rows], dtype="datetime64[D]")
        rec = np.array([r[REC - 1] for r in rows], dtype="datetime64[D]")
        odate = np.array([r[16] for r in rows], dtype="datetime64[D]")
        final_rf = np.array([{"N": 0, "R": 1, "A": 2}[r[RF - 1]] for r in rows], dtype=np.int64)
        self.ids, self.codes = [], []
        for c in dates:
            c = np.datetime64(c)
            live = np.flatnonzero(odate <= c)                 # the order has been placed
            M = codes[live].copy()
            M[:, LS] = np.where(ship[live] <= c, 0, 1)         # F once shipped, else O
            M[:, RF] = np.where(rec[live] <= c, final_rf[live], 0)   # final flag once received, else N
            self.ids.append(live)
            self.codes.append(M)
        self.null = np.full(self.m, -1, dtype=np.int64)
        self.T = len(dates)

    def step(self, t):
        a, b = self.ids[t - 1], self.ids[t]
        common, ia, ib = np.intersect1d(a, b, assume_unique=True, return_indices=True)
        return self.codes[t - 1][ia], self.codes[t][ib], len(b) - len(common), len(a) - len(common)


def hottest(D, hot, name):
    """The hottest critical schema of a design: (3NF-Hotness, attributes, non-key FDs with their levels)."""
    nm = lambda X: ",".join(name[a][2:] for a in sorted(X))
    best = (0, "", [])
    for XA, proj in D:
        ks = bl.minimal_keys(XA, proj)
        nk = bl.coolest_nonkey_fds(XA, proj, ks, hot)
        h = sum(bl.fd_hot(fd, hot) for fd in nk)
        if h > best[0]:
            best = (h, nm(XA), [f"{nm(l)}->{nm(r)}:{bl.fd_hot((l, r), hot)}" for l, r in nk])
    return best


def main():
    t0 = time.time()
    R, sigma, name = load_txt(TXT)
    assert [name[a] for a in range(1, 17)] == COLS
    res_r = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    rows = [l.rstrip("\n").split("\t") for l in open(DATA.format(f"_r{res_r}" if res_r else ""), encoding="utf-8")]
    assert all(len(r) == 17 for r in rows)
    win = Life(rows, DATES)
    n_train = int(sys.argv[1]) if len(sys.argv) > 1 and int(sys.argv[1]) > 0 else len(DATES) // 2
    train, test = list(range(1, n_train)), list(range(n_train, len(DATES)))
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    print(f"{len(rows)} sampled line items, {len(win.ids[-1])} placed by {DATES[-1]}; {len(DATES)} snapshots, "
          f"train {DATES[0]}..{DATES[n_train - 1]}, test ..{DATES[-1]}; {len(sigma)} FDs, {len(keys)} keys "
          f"({time.time() - t0:.0f}s)", flush=True)
    stm_tr, _, st_tr = md.mine(win, train, sigma, R)
    stm_te, _, st_te = md.mine(win, test, sigma, R)
    H, H_te = md.levels(stm_tr), md.levels(stm_te)
    designs = {mode: bl.synthesize(R, sigma, keys, mode, hot=H if mode == "ufnf" else None, prep=prep) for mode in bl.MODES}
    designs["ufnf-oracle"] = bl.synthesize(R, sigma, keys, "ufnf", hot=H_te, prep=prep)
    print(f"mined and synthesized ({time.time() - t0:.0f}s)", flush=True)
    frag = {nm: [XA for XA, _ in Dd] for nm, Dd in designs.items()}
    frag["unnormalized"] = [frozenset(R)]
    rp_tr, rp_te = md.replay(win, train, frag), md.replay(win, test, frag)
    info = {}
    for nm, Dd in designs.items():
        a, b = bl.decomp_metrics(Dd, H), bl.decomp_metrics(Dd, H_te)
        info[nm] = {"schemata": len(Dd), "critical": a["crit"], "hmax_train": a["hmax"], "htot_train": a["htot"],
                    "hmax_test": b["hmax"], "htot_test": b["htot"],
                    "touched_train": sum(rp_tr[nm]), "touched_test": sum(rp_te[nm]),
                    "hottest_train": hottest(Dd, H, name)}
    info["unnormalized"] = {"touched_train": sum(rp_tr["unnormalized"]), "touched_test": sum(rp_te["unnormalized"])}
    print(f"{'design':12s} {'schemata':>8s} {'crit':>5s} {'hmax_tr':>8s} {'htot_tr':>8s} {'hmax_te':>8s} {'htot_te':>8s} "
          f"{'touched_tr':>10s} {'touched_te':>10s}")
    for nm in list(bl.MODES) + ["ufnf-oracle"]:
        d = info[nm]
        print(f"{nm:12s} {d['schemata']:8d} {d['critical']:5d} {d['hmax_train']:8d} {d['htot_train']:8d} "
              f"{d['hmax_test']:8d} {d['htot_test']:8d} {d['touched_train']:10d} {d['touched_test']:10d}")
    u = info["unnormalized"]
    print(f"{'unnormalized':12s} {'':8s} {'':5s} {'':8s} {'':8s} {'':8s} {'':8s} {u['touched_train']:10d} {u['touched_test']:10d}")
    for b in BASES:
        print(f"UFNF vs {b}: lower {[k for k in METRICS if info['ufnf'][k] < info[b][k]]}, "
              f"higher {[k for k in METRICS if info['ufnf'][k] > info[b][k]]}")
    for nm in bl.MODES:
        print(f"hottest schema of {nm}: {info[nm]['hottest_train']}")
    nmX = lambda X: ",".join(name[a] for a in sorted(X))
    hot = lambda stm: sorted(([nmX(X), name[A], c, md.level(c)] for (X, A), c in stm.items()), key=lambda r: -r[2])
    print("hot modes (train):", hot(stm_tr)[:10])
    print("hot modes (test):", hot(stm_te)[:10])
    print("mining (train):", {k: int(v) for k, v in st_tr.items()})
    print("mining (test):", {k: int(v) for k, v in st_te.items()})
    res = {"sample": len(rows), "dates": DATES, "n_train": n_train, "designs": info,
           "hot_modes_train": hot(stm_tr), "hot_modes_test": hot(stm_te),
           "mining_train": {k: int(v) for k, v in st_tr.items()}, "mining_test": {k: int(v) for k, v in st_te.items()},
           "touched_per_step": {"train": rp_tr, "test": rp_te}, "secs": round(time.time() - t0, 1)}
    with open(os.path.join(HERE, f"life_t{n_train}_r{res_r}.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1, default=int)
    print(f"done ({time.time() - t0:.0f}s)", flush=True)


if __name__ == "__main__":
    main()
