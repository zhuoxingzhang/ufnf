"""RQ6 on TPC-H: the order lifecycle of the specification (Clause 4.2.3) replayed on the designs, UFNF =
Algorithm 2 with l_shipdate -> l_linestatus at level 10 and every other mode cold.

usage: rq6_tpch.py export                the 5% order sample from the MySQL database tpch
       rq6_tpch.py worst [SHUFFLES [SURVIVORS]]   offline -> worst_designs.json
       rq6_tpch.py count                 semantics-preserving updates per design over the test window (offline)
       rq6_tpch.py hot [ROUNDS]          the daily linestatus refresh on the full table
       rq6_tpch.py gen|build|check|run   full maintenance on the 5% sample
TPCH_DESIGNS: stored (default) or worst; TPCH_WORST_BY: hot (default) or full. Data in TPCH_OUT."""
import collections, datetime as dt, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.dirname(HERE)
TPCH = os.path.join(EXP, "e2e_tpch")
sys.path[:0] = [HERE, EXP, TPCH]
import baselines as bl
import alg2 as a2
from rq3_query import load_txt, TXT
import tpch_life as TL
import tpch_update as U

WORST = os.environ.get("TPCH_DESIGNS", "stored") == "worst"
WORST_BY = os.environ.get("TPCH_WORST_BY", "hot")
assert WORST_BY in ("hot", "full"), "TPCH_WORST_BY must be hot or full"
SUF = ("f" if WORST_BY == "full" else "w") if WORST else ""
OUT = os.environ.get("TPCH_OUT", os.path.join(HERE, "data", "tpch_life" + SUF))
BASES = ["synthesis", "bccover", "conf", "iconf"]
MODES = HOT = FULL = ["ufnf"] + [m + "-worst" if WORST else m for m in BASES]
H = {(frozenset({TL.SHIP}), frozenset({TL.LS})): 10}        # the training window's hotness (life_t10.json)

_lifecycle = U.designs
WORST_JSON = OUT + "/worst_designs.json"
CNT = ("fd", "fd_ls", "fd_hot", "fd_rf", "key", "tuples")
U.OUT, U.DB = OUT, "tpch_upd_a2" + SUF
U.SAMPLE, U.OPS, U.MANIFEST = f"{OUT}/lineitem_s20.tsv", f"{OUT}/ops_all.tsv", f"{OUT}/update_full_manifest.json"
U.sql.__defaults__ = (U.DB,)
U.HOT, U.FULL = HOT, FULL
TL.DATA = OUT + "/lineitem_s20{}.tsv"


def rebuild(frags, sigma, prep):
    return [(XA, prep["proj"][XA] if XA in prep["proj"] else bl.projection(sigma, XA)) for XA in map(frozenset, frags)]


def designs():
    """The designs of every algorithm, UFNF = Algorithm 2."""
    R, sigma, name = load_txt(TXT)
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    W = json.load(open(WORST_JSON, encoding="utf-8"))["designs"] if WORST else {}
    if WORST:
        D = {m + "-worst": rebuild(W[m]["fragments"], sigma, prep) for m in BASES}
    else:
        D = {m: bl.synthesize(R, sigma, keys, m, hot=None, prep=prep) for m in BASES}
    ctx = a2.Ctx(R, sigma, keys)
    D["ufnf"] = rebuild(W["ufnf"]["fragments"], sigma, prep) if "ufnf" in W else a2.alg2(ctx, H)[0]
    assert a2.check(D["ufnf"], ctx)
    return name, {m: D[m] for m in MODES}


U.designs = designs


def cmd_export():
    os.makedirs(OUT, exist_ok=True)
    name = load_txt(TXT)[2]
    cols = ", ".join(f"l.{name[a]}" for a in range(1, 17))
    q = (f"SELECT {cols}, o.o_orderdate FROM tpch.lineitem l JOIN tpch.orders o ON o.o_orderkey = l.l_orderkey "
         "WHERE l.l_orderkey % 20 = 0;")
    p = subprocess.run([U.MYSQL, "-uroot"] + U.ARGS + ["--batch", "--raw", "-N", "tpch"], input=q, capture_output=True,
                       text=True, encoding="utf-8")
    if p.returncode:
        raise RuntimeError(p.stderr[-800:])
    rows = [l for l in p.stdout.split("\n") if l]
    assert all(len(l.split("\t")) == 17 for l in rows)
    with open(U.SAMPLE, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(rows) + "\n")
    print(f"{len(rows):,d} sampled line items -> {U.SAMPLE}")


def load_rows():
    """The sampled line items of the orders placed by the end of the test window."""
    rows = [l.rstrip("\n").split("\t") for l in open(U.SAMPLE, encoding="utf-8")]
    return [r for r in rows if r[16] <= str(U.END)]


def pricer(rows):
    """price(D) -> Counter over the test window 1994-09-02 .. 1995-06-16: the semantics-preserving updates on non-key
    FDs (fd: one per X-group of a fragment whose A a day changes, X untouched), the key-based ones (key: one per stored
    tuple whose A changes through a minimal key K of its fragment, A not in K), and the stored tuples they rewrite
    (tuples). fd is split by the updated attribute (fd_ls, fd_rf) and fd_hot counts the hot mode's share. A design's
    count is the sum over its fragments, so each fragment is priced once."""
    day = lambda s: dt.date.fromisoformat(s)
    ship = [day(r[TL.SHIP - 1]) for r in rows]
    rec = [day(r[TL.REC - 1]) for r in rows]
    by_day = collections.defaultdict(set)
    for i in range(len(rows)):
        by_day[ship[i]].add(i)
        by_day[rec[i]].add(i)
    days = [(d, d - dt.timedelta(1), sorted(by_day.get(d, ()))) for d in U.DAYS]

    def val(i, a, d):
        if a == TL.LS:
            return "F" if ship[i] <= d else "O"
        if a == TL.RF:
            return rows[i][TL.RF - 1] if rec[i] <= d else "N"
        return rows[i][a - 1]

    memo = {}

    def fragment(XA, proj):
        if XA in memo:
            return memo[XA]
        c = memo[XA] = collections.Counter()
        if TL.LS not in XA and TL.RF not in XA:
            return c
        S = tuple(sorted(XA))
        pos = {a: j for j, a in enumerate(S)}
        ks = bl.minimal_keys(frozenset(XA), proj)
        nk = [(tuple(sorted(X)), next(iter(A))) for X, A in bl.mixed_nonkey_fds(frozenset(XA), proj, ks)]
        ks = [tuple(sorted(K)) for K in ks]
        for d, prev, items in days:
            moved = {}
            for i in items:
                t0_ = tuple(val(i, a, prev) for a in S)
                t1_ = tuple(val(i, a, d) for a in S)
                if t0_ != t1_:
                    moved[t0_] = t1_
            if not moved:
                continue
            c["tuples"] += len(moved)
            for X, A in nk:
                g = {tuple(t[pos[x]] for x in X) for t, u in moved.items()
                     if t[pos[A]] != u[pos[A]] and all(t[pos[x]] == u[pos[x]] for x in X)}
                c["fd"] += len(g)
                c["fd_" + ("ls" if A == TL.LS else "rf" if A == TL.RF else "other")] += len(g)
                if bl.fd_hot((frozenset(X), frozenset({A})), H) > 1:
                    c["fd_hot"] += len(g)
            for A in (TL.LS, TL.RF):
                if A not in pos:
                    continue
                for t, u in moved.items():
                    if t[pos[A]] != u[pos[A]] and any(A not in K and all(t[pos[k]] == u[pos[k]] for k in K)
                                                      for K in ks):
                        c["key"] += 1
        return c

    def price(D):
        c = collections.Counter()
        for XA, proj in D:
            c.update(fragment(frozenset(XA), proj))
        return c
    return price


def hot_statement(rows):
    """rows(D): the rows the window's daily hot statements rewrite on the sample, one per distinct projection shipped
    that day on every fragment holding shipdate and linestatus (what `hot` times on the full table)."""
    days = {str(d) for d in U.DAYS}
    live = [r for r in rows if r[TL.SHIP - 1] in days]
    memo = {}

    def count(D):
        n = 0
        for XA, _ in D:
            if TL.SHIP in XA and TL.LS in XA:
                if XA not in memo:
                    S = sorted(XA)
                    memo[XA] = len({tuple(r[a - 1] for a in S) for r in live})
                n += memo[XA]
        return n
    return count


def cmd_worst(shuffles=8, survivors=8):
    """The gated classes (gated.py) of the baselines and of Algorithm 2, priced over the test window -> worst_designs.json."""
    from gated import gated_classes
    t0 = time.time()
    R, sigma, name = load_txt(TXT)
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    hot = {f: 1 for f in sigma}
    hot.update(H)
    _, life = _lifecycle()
    extra = {m: [("lifecycle" + s, life[m + s]) for s in ("-worst", "-fworst")] for m in BASES}
    cls = gated_classes(R, sigma, keys, hot, prep, BASES, extra, shuffles, survivors, rule="no_worse")
    print(f"classes enumerated ({time.time() - t0:.0f}s)", flush=True)
    rows_ = load_rows()
    price, hot_rows = pricer(rows_), hot_statement(rows_)
    ctx = a2.Ctx(R, sigma, keys)
    U_, _ = a2.alg2(ctx, H)
    cu = price(U_)
    print(f"UFNF (Alg. 2): {len(U_)} schemata, SP on non-key FDs {cu['fd']:,d} (ls {cu['fd_ls']:,d} hot {cu['fd_hot']:,d} "
          f"rf {cu['fd_rf']:,d}), key-based {cu['key']:,d}, "
          f"tuples {cu['tuples']:,d} ({time.time() - t0:.0f}s)", flush=True)
    first = ("hot_rows", "tuples") if WORST_BY == "hot" else ("tuples", "hot_rows")
    rank = lambda x: (x[first[0]], x[first[1]], x["fd"])
    out = {"rank": list(first) + ["fd"],
           "ufnf": {"schemata": len(U_), "hot_rows": hot_rows(U_), **{k: cu[k] for k in CNT}},
           "designs": {}, "members": {}}
    for m in BASES:
        rows = []
        for order, r, D in cls[m]:
            c = price(D)
            rows.append({"order": order, "schemata": len(D), "hmax": r["hmax"], "htot": r["htot"],
                         "hot_rows": hot_rows(D), **{k: c[k] for k in CNT}, "fragments": [sorted(XA) for XA, _ in D]})
        rows.sort(key=rank, reverse=True)
        out["designs"][m] = rows[0]
        out["members"][m] = [{k: v for k, v in x.items() if k != "fragments"} for x in rows]
        print(f"{m}: {len(rows)} gated designs ({time.time() - t0:.0f}s)")
        for x in rows:
            print(f"    {x['order']:<18}{x['schemata']:>5}{x['hmax']:>5}/{x['htot']:<5}hot rows {x['hot_rows']:>8,d}  SP {x['fd']:>9,d} (ls {x['fd_ls']:>9,d}"
                  f" hot {x['fd_hot']:>7,d} rf {x['fd_rf']:>9,d})  key {x['key']:>9,d}  tuples {x['tuples']:>9,d}")
    from gated import ufnf_class
    rows = []
    for order, r, D in ufnf_class(R, sigma, keys, H, prep, None, shuffles, survivors):
        c = price(D)
        rows.append({"order": order, "schemata": len(D), "hmax": r["hmax"], "htot": r["htot"],
                     "hot_rows": hot_rows(D), **{k: c[k] for k in CNT}, "fragments": [sorted(XA) for XA, _ in D]})
    rows.sort(key=rank)
    out["designs"]["ufnf"] = rows[0]
    out["members"]["ufnf"] = [{k: v for k, v in x.items() if k != "fragments"} for x in rows]
    print(f"ufnf: {len(rows)} designs of Alg. 2 ({time.time() - t0:.0f}s)")
    for x in rows:
        print(f"    {x['order']:<18}{x['schemata']:>5}{x['hmax']:>5}/{x['htot']:<5}hot rows {x['hot_rows']:>8,d}  SP {x['fd']:>9,d}"
              f"  key {x['key']:>10,d}  tuples {x['tuples']:>10,d}")
    os.makedirs(OUT, exist_ok=True)
    json.dump(out, open(WORST_JSON, "w"), indent=1)
    print(f"-> {WORST_JSON} ({time.time() - t0:.0f}s)")


def cmd_count():
    """Per design: the counts of pricer() over the test window and the orders placed by its end."""
    t0 = time.time()
    name, D = designs()
    rows = load_rows()
    price = pricer(rows)
    res = {m: price(D[m]) for m in MODES}
    print(f"{len(rows):,d} line items, {len(U.DAYS)} days ({time.time() - t0:.0f}s)")
    print(f"  {'design':<16}{'schemata':>9}{'critical':>9}{'hmax':>6}{'htot':>6}{'SP non-key':>12}{'(ls':>10}{'hot':>9}"
          f"{'rf)':>10}{'key-based':>11}{'tuples':>10}")
    out = {}
    for m in MODES:
        r, c = bl.decomp_metrics(D[m], H), res[m]
        out[m] = {"schemata": len(D[m]), "critical": r["crit"], "hmax": r["hmax"], "htot": r["htot"],
                  **{k: c[k] for k in CNT}}
        print(f"  {m:<16}{len(D[m]):>9}{r['crit']:>9}{r['hmax']:>6}{r['htot']:>6}{c['fd']:>12,d}{c['fd_ls']:>10,d}"
              f"{c['fd_hot']:>9,d}{c['fd_rf']:>10,d}{c['key']:>11,d}{c['tuples']:>10,d}")
    json.dump(out, open(os.path.join(OUT, "count.json"), "w"), indent=1)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "export":
        cmd_export()
    elif cmd == "worst":
        cmd_worst(*map(int, sys.argv[2:4]))
    elif cmd == "count":
        cmd_count()
    elif cmd == "hot":
        U.cmd_hot(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    elif cmd == "gen":
        U.cmd_gen(MODES)
    elif cmd == "build":
        U.cmd_build(int(sys.argv[2]) if len(sys.argv) > 2 else 1, "resume" in sys.argv[3:])
    elif cmd == "check":
        U.cmd_check()
    elif cmd == "run":
        U.cmd_run(int(sys.argv[2]) if len(sys.argv) > 2 else None)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
