"""RQ3 on TPC-H lineitem at four scale factors (Fig. 3c, d): iConf against UFNF under a random
(p = 0.5) and the expert map, tuples and in-server time, in the home schemata and with propagation. Needs the MySQL
databases tpch_sf_0.5, tpch_sf_1, tpch_sf_2 and tpch_sf_3 (TPC-H dbgen) and numpy.

usage: rq3_tpch_scale.py export [SF ...]      lineitem of tpch_sf_SF as integer codes -> DATA/sf{SF}.npy
       rq3_tpch_scale.py distinct [SF ...]    |pi_X| for every LHS X of the FDs -> DATA/distinct.json
       rq3_tpch_scale.py pick                 designs per map -> DATA/picks.json
       rq3_tpch_scale.py tuples               tuples UFNF/iConf -> DATA/tuples_MODE.json
       rq3_tpch_scale.py time [SF ...]        in-server time -> DATA/time_MODE.json
       rq3_tpch_scale.py report               the time ratios of time_MODE.json
DATA = TPCH_SCALE_DATA; MODE = SCALE_DESIGNS: stored (default) or time."""
import json, os, statistics as st, subprocess, sys, time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
from rq3_query import load_txt, TXT

DATA = os.environ.get("TPCH_SCALE_DATA", os.path.join(HERE, "data", "rq3_tpch_scale"))
SFS = ("0.5", "1", "2", "3")
MYSQL = os.environ.get("MYSQL_BIN", "mysql")


def columns():
    """The attribute ids of the FD file in ascending order and their column names."""
    _, _, name = load_txt(TXT)
    ids = sorted(name)
    return ids, [name[i] for i in ids]


def cmd_export(sfs):
    """One scan per scale factor; every column dictionary-encoded to int32 codes, rows in scan order."""
    os.makedirs(DATA, exist_ok=True)
    ids, cols = columns()
    for sf in sfs:
        t0 = time.time()
        p = subprocess.Popen([MYSQL, "-uroot", "--batch", "--raw", "-N", "--quick", "-e",
                              f"SELECT {', '.join(cols)} FROM `tpch_sf_{sf}`.lineitem"],
                             stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1 << 22)
        dicts = [{} for _ in cols]
        chunks, buf = [], []
        flush = lambda: chunks.append(np.array(buf, dtype=np.int32))
        for line in p.stdout:
            vals = line.rstrip("\n").split("\t")
            buf.append([d.setdefault(v, len(d)) for d, v in zip(dicts, vals)])
            if len(buf) == 1 << 20:
                flush()
                buf = []
        if buf:
            flush()
        assert p.wait() == 0, f"mysql failed on tpch_sf_{sf}"
        codes = np.concatenate(chunks)
        np.save(os.path.join(DATA, f"sf{sf}.npy"), codes)
        json.dump({"ids": ids, "columns": cols, "rows": int(codes.shape[0]),
                   "distinct": {c: len(d) for c, d in zip(cols, dicts)}},
                  open(os.path.join(DATA, f"sf{sf}.json"), "w"), indent=1)
        print(f"sf {sf}: {codes.shape[0]:,d} rows, {time.time() - t0:.0f}s", flush=True)


def load_codes(sf):
    meta = json.load(open(os.path.join(DATA, f"sf{sf}.json")))
    return np.load(os.path.join(DATA, f"sf{sf}.npy")), {a: j for j, a in enumerate(meta["ids"])}


_MULT = np.random.default_rng(20261024).integers(1, 1 << 63, size=64, dtype=np.uint64) | np.uint64(1)


def ndistinct(codes, col, attrs):
    """|pi_attrs| of the coded table: a 64-bit multiplicative hash of the attribute codes, then a sort."""
    h = np.zeros(codes.shape[0], dtype=np.uint64)
    for k, a in enumerate(sorted(attrs)):
        h += codes[:, col[a]].astype(np.uint64) * _MULT[k]
    return int(np.unique(h).size)


def lhs_key(X):
    return ",".join(map(str, sorted(X)))


_W = {}


def _init(sf):
    meta = json.load(open(os.path.join(DATA, f"sf{sf}.json")))
    _W["codes"] = np.load(os.path.join(DATA, f"sf{sf}.npy"), mmap_mode="r")
    _W["col"] = {a: j for j, a in enumerate(meta["ids"])}


def _count(X):
    return lhs_key(X), ndistinct(_W["codes"], _W["col"], X)


def cmd_distinct(sfs, workers=6):
    """|pi_X| for every LHS X of the FDs, per scale factor -> DATA/distinct.json."""
    from concurrent.futures import ProcessPoolExecutor
    R, sigma, _ = load_txt(TXT)
    path = os.path.join(DATA, "distinct.json")
    out = json.load(open(path)) if os.path.exists(path) else {}
    lhs = sorted({X for X, _ in sigma}, key=lambda X: (len(X), sorted(X)))
    for sf in sfs:
        t0 = time.time()
        rows = json.load(open(os.path.join(DATA, f"sf{sf}.json")))["rows"]
        with ProcessPoolExecutor(workers, initializer=_init, initargs=(sf,)) as ex:
            counts = dict(ex.map(_count, lhs, chunksize=8))
        out[sf] = {"rows": rows, "lhs": counts}
        json.dump(out, open(path, "w"), indent=1)
        print(f"sf {sf}: {len(lhs)} LHS, {time.time() - t0:.0f}s", flush=True)


class Setting:
    """The FDs, keys, preparation and hotness maps of lineitem."""

    def __init__(self):
        import baselines as bl
        from rq3_query import LEVEL
        self.R, self.sigma, self.name = load_txt(TXT)
        self.keys = bl.minimal_keys(self.R, self.sigma)
        self.prep = bl.prepare(self.sigma)
        self.fds = sorted(self.sigma, key=lambda f: (tuple(sorted(f[0])), tuple(sorted(f[1]))))
        self.expert = {f: 1 for f in self.sigma}
        for X, Y in self.sigma:
            lv = LEVEL.get(self.name[next(iter(Y))], 1)
            if len(X) <= 2 and lv > 1:
                self.expert[(X, Y)] = lv

    def random(self, seed, p=0.5, per="mode"):
        """Graded skew at p: per mode (baselines.levels), or per attribute (the June scheme, a mode inheriting the
        level of its RHS)."""
        import baselines as bl
        if per == "mode":
            return bl.levels(self.sigma, p, seed)
        rnd = __import__("random").Random(seed)
        lv = {a: (rnd.randint(1, 10) if rnd.random() < p else 1) for a in sorted(self.R)}
        return {f: lv[next(iter(f[1]))] for f in self.sigma}

    def workload(self, hot, seed=None, nops=3000, only=None):
        """Mode frequencies over all modes, or over the modes in `only`: the hotness itself (expectation), or nops
        draws in proportion to it."""
        fds = [f for f in self.fds if only is None or f in only]
        if seed is None:
            return {f: hot[f] for f in fds}
        from collections import Counter
        rnd = __import__("random").Random(seed)
        return Counter(rnd.choices(fds, weights=[hot[f] for f in fds], k=nops))


def redundancy(sf):
    """r[X] = N / |pi_X| on the data of scale factor sf."""
    d = json.load(open(os.path.join(DATA, "distinct.json")))[sf]
    return {k: d["rows"] / v for k, v in d["lhs"].items()}


def cost(charge, freq, r):
    """Tuples rewritten: every charged schema rewrites r[X] tuples of a mode X -> A, or one."""
    red, one = charge
    return sum(n * (red[f] * r[lhs_key(f[0])] + one[f]) for f, n in freq.items())


EXACT_MIN_R = 1.5


class Pricer:
    """Tuples a workload rewrites on a design, counted on the data. A mode X -> A is charged in every schema S that
    stores A (rq3_ctrl_alg2.charges): one tuple where X+ contains S or X -> A is key-implied in S (home), and otherwise the
    S-projections of the tuples with a given X value, on average |pi_{XS}| / |pi_X|. That average is counted exactly
    for every LHS whose redundancy N / |pi_X| reaches EXACT_MIN_R at some scale factor (on lineitem only {shipdate});
    for every other LHS it lies between 1 and N / |pi_X| < EXACT_MIN_R, and N / |pi_X| is charged."""

    def __init__(self, S, sfs=SFS):
        d = json.load(open(os.path.join(DATA, "distinct.json")))
        self.S, self.sfs = S, list(sfs)
        self.rows = {sf: d[sf]["rows"] for sf in self.sfs}
        self.nx = {sf: d[sf]["lhs"] for sf in self.sfs}
        self.r = {sf: {k: self.rows[sf] / v for k, v in self.nx[sf].items()} for sf in self.sfs}
        self.exact = {k for sf in self.sfs for k, v in self.r[sf].items() if v >= EXACT_MIN_R}
        self.path = os.path.join(DATA, "exact.json")
        self.cache = json.load(open(self.path)) if os.path.exists(self.path) else {}
        self.xplus = {}

    def charges(self, D):
        """{acc: (Counter red, Counter one, {fd: [S]} counted exactly)} for acc in home, home_prop."""
        import baselines as bl
        from collections import Counter, defaultdict
        out = {acc: (Counter(), Counter(), defaultdict(list)) for acc in ("home", "home_prop")}
        for S_, proj in D:
            nk = set(bl.mixed_nonkey_fds(S_, proj, bl.minimal_keys(S_, proj)))
            for fd in self.S.sigma:
                X, A = fd
                if not A <= S_:
                    continue
                if X not in self.xplus:
                    self.xplus[X] = frozenset(bl.closure(X, self.S.sigma))
                home = X | A <= S_
                single = (fd not in nk) if home else (S_ <= self.xplus[X])
                for acc in (("home", "home_prop") if home else ("home_prop",)):
                    red, one, ex = out[acc]
                    if single:
                        one[fd] += 1
                    elif lhs_key(X) in self.exact:
                        ex[fd].append(S_)
                    else:
                        red[fd] += 1
        return out

    @staticmethod
    def key(X, S_):
        return lhs_key(X) + "|" + lhs_key(X | S_)

    def fill(self, chs, sfs=None):
        """Counts |pi_{XS}| for the exact charges of the given charge sets that the cache lacks."""
        need = {(fd[0], S_) for ch in chs for acc in ch for fd, Ss in ch[acc][2].items() for S_ in Ss}
        for sf in sfs or self.sfs:
            have = self.cache.setdefault(sf, {})
            todo = sorted({self.key(X, S_): X | S_ for X, S_ in need if self.key(X, S_) not in have}.items())
            if not todo:
                continue
            t0 = time.time()
            codes, col = load_codes(sf)
            cols = {a: np.ascontiguousarray(codes[:, j]) for a, j in col.items()}
            del codes
            for k, attrs in todo:
                h = np.zeros(cols[next(iter(attrs))].shape[0], dtype=np.uint64)
                for i, a in enumerate(sorted(attrs)):
                    h += cols[a].astype(np.uint64) * _MULT[i]
                have[k] = int(np.unique(h).size)
            json.dump(self.cache, open(self.path, "w"))
            print(f"    sf {sf}: {len(todo)} exact counts ({time.time() - t0:.0f}s)", flush=True)

    def cost(self, ch, freq, sf):
        red, one, ex = ch
        r, nx, cache = self.r[sf], self.nx[sf], self.cache[sf]
        total = 0.0
        for f, n in freq.items():
            X = f[0]
            c = red[f] * r[lhs_key(X)] + one[f]
            for S_ in ex.get(f, ()):
                c += cache[self.key(X, S_)] / nx[lhs_key(X)]
            total += n * c
        return total


SEEDS = range(12)
NOPS = 3000
PICK_SF = "3"


def maps(S):
    """[(label, hotness map, [workload seeds])]: the expert map with twelve workloads, and twelve random maps at
    p = 0.5, each with the workload of its own seed."""
    return [("expert", S.expert, list(SEEDS))] + [(f"random{s}", S.random(s), [s]) for s in SEEDS]


def freq_of(S, hot, seeds):
    from collections import Counter
    out = Counter()
    for w in seeds:
        out.update(S.workload(hot, w, NOPS))
    return out


def design_of(S, frags):
    import baselines as bl
    return [(frozenset(XA), S.prep["proj"][frozenset(XA)] if frozenset(XA) in S.prep["proj"]
             else bl.projection(S.sigma, frozenset(XA))) for XA in frags]


def cmd_pick(shuffles=8, survivors=8):
    """Per map: the designs of iConf and Algorithm 2 over the orders of gated.py, priced in tuples at PICK_SF
    -> DATA/picks.json."""
    from gated import gated_classes, ufnf_class
    S = Setting()
    P = Pricer(S)
    path = os.path.join(DATA, "picks.json")
    out = json.load(open(path)) if os.path.exists(path) else {}
    t0 = time.time()
    for label, hot, seeds in maps(S):
        if label in out:
            continue
        freq = freq_of(S, hot, seeds)
        cls = {"iconf": gated_classes(S.R, S.sigma, S.keys, hot, S.prep, ["iconf"], None, shuffles, survivors,
                                      rule="no_worse", log=lambda *a: None)["iconf"],
               "ufnf": ufnf_class(S.R, S.sigma, S.keys, hot, S.prep, None, shuffles, survivors, log=lambda *a: None)}
        chs = {m: [P.charges(D) for _, _, D in cls[m]] for m in cls}
        P.fill([c for m in chs for c in chs[m]], [PICK_SF])
        rows = {m: [{"order": order, "schemata": len(D), "home": P.cost(ch["home"], freq, PICK_SF),
                     "prop": P.cost(ch["home_prop"], freq, PICK_SF), "fragments": [sorted(S_) for S_, _ in D]}
                    for (order, _, D), ch in zip(cls[m], chs[m])] for m in cls}
        worst = max(rows["iconf"], key=lambda x: (x["home"], x["prop"]))
        best = min(rows["ufnf"], key=lambda x: (x["home"], x["prop"]))
        stored = {"iconf": rows["iconf"][0], "ufnf": rows["ufnf"][0]}
        assert stored["iconf"]["order"] == "stored" and stored["ufnf"]["order"] == "stored"
        out[label] = {"time": {"iconf": worst, "ufnf": best}, "stored": stored,
                      "members": {m: [{k: v for k, v in x.items() if k != "fragments"} for x in rows[m]] for m in rows}}
        json.dump(out, open(path, "w"))
        print(f"{label}: iConf {len(rows['iconf'])} members, worst {worst['order']} home {worst['home']:,.0f} prop "
              f"{worst['prop']:,.0f} (stored {stored['iconf']['home']:,.0f}); UFNF {len(rows['ufnf'])} members, best "
              f"{best['order']} home {best['home']:,.0f} prop {best['prop']:,.0f} (stored {stored['ufnf']['home']:,.0f}) "
              f"({time.time() - t0:.0f}s)", flush=True)


MODE = os.environ.get("SCALE_DESIGNS", "stored")


def cmd_tuples():
    """Tuples UFNF/iConf per scale factor, home and with propagation, summed over the maps' workloads."""
    S = Setting()
    P = Pricer(S)
    picks = json.load(open(os.path.join(DATA, "picks.json")))
    out = {}
    for kind in ("expert", "random"):
        tot = {(sf, acc, m): 0.0 for sf in SFS for acc in ("home", "home_prop") for m in ("iconf", "ufnf")}
        for label, hot, seeds in maps(S):
            if not label.startswith(kind):
                continue
            freq = freq_of(S, hot, seeds)
            chs = {m: P.charges(design_of(S, picks[label][MODE][m]["fragments"])) for m in ("iconf", "ufnf")}
            P.fill(chs.values())
            for m, ch in chs.items():
                for sf in SFS:
                    for acc in ("home", "home_prop"):
                        tot[sf, acc, m] += P.cost(ch[acc], freq, sf)
        out[kind] = {acc: {sf: {"ufnf": tot[sf, acc, "ufnf"], "iconf": tot[sf, acc, "iconf"],
                                "ratio": tot[sf, acc, "ufnf"] / tot[sf, acc, "iconf"]} for sf in SFS}
                     for acc in ("home", "home_prop")}
        for acc in ("home", "home_prop"):
            print(f"{kind:<7}{acc:<10}" + "  ".join(f"{sf}: {out[kind][acc][sf]['ratio']:.3f} (saved "
                                                     f"{out[kind][acc][sf]['iconf'] - out[kind][acc][sf]['ufnf']:,.0f})"
                                                     for sf in SFS), flush=True)
    json.dump({"designs": MODE, **out}, open(os.path.join(DATA, f"tuples_{MODE}.json"), "w"), indent=1)


TABLE, GROUP = "scale_t", 8192
POOL, DEFAULT_POOL = 4294967296, 134217728
PROP_SFS = ("3",)
QUIET_HISTORY, QUIET_DIRTY = 1000, 0.01   # quiesce: undo history (transactions) and dirty share of the pool


def sql(text, db="freeman"):
    """One mysql call (MYSQL_PWD from the environment)."""
    p = subprocess.run([MYSQL, "--local-infile=1", "-uroot", "--batch", "-N", db], input=text, capture_output=True,
                       text=True, encoding="utf-8")
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[-600:])
    return p.stdout


def build_table(N):
    """The redundancy table: N rows, a group column whose groups of GROUP rows are spread
    over the whole clustered index (g = u mod G), so a statement WHERE g = v LIMIT k rewrites k scattered rows and
    one WHERE u = w a single row; then a scan of both indexes so that the table is memory-resident."""
    G = max(1, N // GROUP)
    path = os.path.join(DATA, "scale_t.csv").replace("\\", "/")
    with open(path, "w", newline="") as fh:
        for lo in range(0, N, 1 << 20):
            fh.write("".join(f"{u},{u % G}\n" for u in range(lo, min(N, lo + (1 << 20)))))
    sql(f"DROP TABLE IF EXISTS {TABLE};\nCREATE TABLE {TABLE}(u BIGINT PRIMARY KEY, g BIGINT NOT NULL, "
        f"pl BIGINT NOT NULL DEFAULT 0, KEY kg(g)) ENGINE=InnoDB;\n"
        f"LOAD DATA LOCAL INFILE '{path}' INTO TABLE {TABLE} FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' (u, g);")
    os.remove(path)
    sql(f"SELECT COUNT(*), SUM(pl) FROM {TABLE} FORCE INDEX (PRIMARY);\nSELECT COUNT(*) FROM {TABLE} FORCE INDEX (kg);")
    return G


def statements(P, ch, ops, sf, G, N, rnd):
    """One UPDATE per charged schema of every mode of the workload: WHERE u = w for one tuple, WHERE g = v LIMIT k
    for k tuples (the charge rounded)."""
    red, one, ex = ch
    r, nx = P.r[sf], P.nx[sf]
    out = []
    for f in ops:
        X = lhs_key(f[0])
        ks = [r[X]] * red[f] + [1] * one[f] + [P.cache[sf][P.key(f[0], S_)] / nx[X] for S_ in ex.get(f, ())]
        for k in ks:
            k = max(1, round(k))
            out.append(f"UPDATE {TABLE} SET pl = pl + 1 WHERE u = {rnd.randrange(N)};" if k == 1 else
                       f"UPDATE {TABLE} SET pl = pl + 1 WHERE g = {rnd.randrange(G)} LIMIT {k};")
    return out


def quiesce(limit=600):
    """Waits until InnoDB has purged the undo history and flushed the dirty pages that earlier replays left, so that
    no replay pays for the one before it."""
    t0 = time.time()
    while time.time() - t0 < limit:
        h, d, t = sql("SELECT (SELECT count FROM information_schema.innodb_metrics WHERE name = 'trx_rseg_history_len'),"
                      " (SELECT variable_value FROM performance_schema.global_status"
                      "  WHERE variable_name = 'Innodb_buffer_pool_pages_dirty'),"
                      " (SELECT variable_value FROM performance_schema.global_status"
                      "  WHERE variable_name = 'Innodb_buffer_pool_pages_total');").split()
        if int(h) < QUIET_HISTORY and int(d) < QUIET_DIRTY * int(t):
            return time.time() - t0
        time.sleep(2)
    return time.time() - t0


def replay(P, ch, ops, sf, G, N, seed):
    """Seconds of one timed transaction of the workload's statements, after an untimed warm-up of the same shape;
    both start on a quiet server."""
    import random
    quiesce()
    warm = (["SET autocommit = 0;", "SET unique_checks = 0;"]
            + statements(P, ch, ops, sf, G, N, random.Random(seed + 1)) + ["COMMIT;"])
    sql("\n".join(warm))
    quiesce()
    script = (["SET autocommit = 0;", "SET unique_checks = 0;", "SET @t = NOW(6);"]
              + statements(P, ch, ops, sf, G, N, random.Random(seed + 7))
              + ["COMMIT;", "SELECT TIMESTAMPDIFF(MICROSECOND, @t, NOW(6));"])
    return int(sql("\n".join(script)).split()[-1]) / 1e6


def cmd_time(sfs):
    """In-server time of every workload on both designs, home and with propagation, per scale factor; the designs
    alternate in order from one workload to the next -> DATA/time_MODE.json (resumable)."""
    import random
    S = Setting()
    P = Pricer(S)
    picks = json.load(open(os.path.join(DATA, "picks.json")))
    path = os.path.join(DATA, f"time_{MODE}.json")
    out = json.load(open(path)) if os.path.exists(path) else {"designs": MODE}
    runs = []
    for label, hot, seeds in maps(S):
        chs = {m: P.charges(design_of(S, picks[label][MODE][m]["fragments"])) for m in ("iconf", "ufnf")}
        P.fill(chs.values())
        fds = [f for f in S.fds]
        for w in seeds:
            ops = random.Random(w).choices(fds, weights=[hot[f] for f in fds], k=NOPS)
            runs.append((f"{label}/w{w}", chs, ops, w))
    busy = int(sql("SELECT COUNT(*) FROM information_schema.processlist WHERE command NOT IN ('Sleep', 'Daemon') "
                   "AND id <> CONNECTION_ID();").split()[0])
    assert busy == 0, f"{busy} other statements are running on the server"
    sql(f"SET GLOBAL innodb_buffer_pool_size = {POOL};")
    try:
        for sf in sfs:
            N = P.rows[sf]
            todo = [x for x in runs if x[0] not in out.get(sf, {})]
            if not todo:
                continue
            t0 = time.time()
            G = build_table(N)
            print(f"sf {sf}: {N:,d} rows, {G} groups, table ready ({time.time() - t0:.0f}s)", flush=True)
            for i, (name, chs, ops, w) in enumerate(todo):
                cell = {}
                for acc in ("home", "home_prop") if sf in PROP_SFS else ("home",):
                    for m in (("iconf", "ufnf") if i % 2 == 0 else ("ufnf", "iconf")):
                        cell.setdefault(acc, {})[m] = replay(P, chs[m][acc], ops, sf, G, N, w)
                out.setdefault(sf, {})[name] = cell
                json.dump(out, open(path, "w"), indent=1)
                print(f"  {name}: " + "  ".join(f"{acc} {cell[acc]['ufnf'] / cell[acc]['iconf']:.3f} "
                                               f"({cell[acc]['ufnf']:.2f}/{cell[acc]['iconf']:.2f}s)" for acc in cell)
                      + f" ({time.time() - t0:.0f}s)", flush=True)
        sql(f"DROP TABLE IF EXISTS {TABLE};")
    finally:
        sql(f"SET GLOBAL innodb_buffer_pool_size = {DEFAULT_POOL};")
    report_time(out)


def report_time(out):
    for kind in ("expert", "random"):
        for acc in ("home", "home_prop"):
            line = []
            for sf in SFS:
                cells = [c[acc] for name, c in out.get(sf, {}).items() if name.startswith(kind) and acc in c]
                if cells:
                    line.append(f"{sf}: {sum(c['ufnf'] for c in cells) / sum(c['iconf'] for c in cells):.3f}"
                                f" (n={len(cells)}, saved {sum(c['iconf'] - c['ufnf'] for c in cells):.1f}s)")
            print(f"{kind:<7}{acc:<10}" + "  ".join(line))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "export":
        cmd_export(sys.argv[2:] or SFS)
    elif cmd == "distinct":
        cmd_distinct(sys.argv[2:] or SFS)
    elif cmd == "pick":
        cmd_pick()
    elif cmd == "tuples":
        cmd_tuples()
    elif cmd == "time":
        cmd_time(sys.argv[2:] or SFS)
    elif cmd == "report":
        report_time(json.load(open(os.path.join(DATA, f"time_{MODE}.json"))))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
