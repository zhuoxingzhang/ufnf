"""Introduction mini-study (fig:mini-study): under an update-skewed workload, the
update-frequency-aware decomposition D2 (UFNF) maintains the whole set of
semantics-preserving updates faster than the SOTA decomposition D1, and the
saving comes entirely from ONE hot dependency being a key update in D2 but a
non-key (redundant) update in D1. This also shows key/BCNF updates are cheap,
motivating why 3NF-Hotness counts only non-key FDs.

  D1 = R1(ESTV), R2(EMT),  R3(EMSV)     hot SV->M is a NON-KEY FD of R3  (k rows)
  D2 = R1(ESTV), R4(MSV),  R5(EMST)     hot SV->M is the KEY of R4       (1 row)

Sigma = {ESV->T, EST->V, EMS->V, SV->M, EMS->T, MT->E, ET->M} over R = EMSTV.

WORKLOAD (occ accounting: every update runs on its home schema only, no
cross-schema propagation). Each schema's semantics-preserving updates are its
atomic FD modes X->A, split into:
  * key updates      X a key of the schema -> refresh A under the full key,
                     one row, served by the key's UNIQUE index (BCNF-cheap).
  * non-key updates  X not a key -> refresh A under X, rewriting every row that
                     shares the X value (the redundancy a non-key FD carries).
Modes and their key/non-key status per schema come from the reduced-minimal
mixed cover (baselines.mixed_nonkey_fds / minimal_keys), so this matches the
model of Section 3.

HOTNESS. Only SV->M is hot; every other mode is cold. The hot mode fires on
10/50/100% (Low/Med/High) of its distinct condition value-combinations; each
cold mode fires on 1%. The ratio reported is the total forward-update time of
the whole workload on D1 over that on D2, at each hot-frequency level.

INDEXES are built to serve the updates: every minimal key is a PRIMARY/UNIQUE
index ordered S,V-first (so the hot SV condition is an index prefix), and every
non-key FD's left-hand side gets a secondary index. Both decompositions are
indexed the same way, so D1's residual cost is redundant rows rewritten, not
missing access paths.

Each update is made semantics-preserving without state drift by adding a large
constant to the refreshed attribute (moving it to a fresh value range that
cannot collide on any UNIQUE index), timing that forward statement in-server,
then applying the exact inverse untimed to restore the table.

DATA. An Armstrong relation for Sigma over EMSTV, scaled to N tuples and
projected onto the five subschemata. G = |S|*|V| SV-groups is held fixed as N
grows, so the hot FD's redundancy k = N/G grows with the data while R4 stays ~G.

Run:  python mini_study.py            # full run -> mini_study.json + .tex
      python mini_study.py --check    # Armstrong + mode enumeration, no MySQL
      python mini_study.py --quick    # 0.1m only
"""
import subprocess, os, sys, json, time, random, itertools, tempfile
import statistics as st
import baselines as bl

MYSQL = os.environ.get("MYSQL_BIN", "mysql")
DB = "mini_study"
SCRATCH = os.environ.get("MINI_SCRATCH", tempfile.gettempdir())

ATTRS = "EMSTV"
AID = {a: i for i, a in enumerate(ATTRS)}          # E,M,S,T,V -> 0..4
INV = {i: a for a, i in AID.items()}
SIGMA_S = [("ESV", "T"), ("EST", "V"), ("EMS", "V"), ("SV", "M"),
           ("EMS", "T"), ("MT", "E"), ("ET", "M")]
SCHEMA = {"r1": "ESTV", "r2": "EMT", "r3": "EMSV", "r4": "MSV", "r5": "EMST"}
D1, D2 = ("r1", "r2", "r3"), ("r1", "r4", "r5")
HOT = ("SV", "M")                                   # the only hot semantics-preserving update

N_STATUS, N_VENUE, N_MGR = 10, 10, 20
G = N_STATUS * N_VENUE                               # fixed number of SV conditions = ~|R4|
BASE = 10 ** 8                                       # core value domain, disjoint from bulk
STEP = 10 ** 12                                      # increment that moves a value to a fresh range

SCALES = [100_000, 1_000_000]
HOT_FREQ = [("Low", 0.1), ("Med", 0.5), ("High", 1.0)]
COLD_FRAC = 0.01
POOL_BIG = 8 * 1024 ** 3                             # holds all five tables in memory to <=10M rows
POOL_SMALL = 128 * 1024 ** 2                         # the server's configured default


# ---- FD / mode machinery (via baselines, on int attributes) -----------------
def _S(s):
    return frozenset(AID[c] for c in s)


def _name(X, a):
    return "".join(sorted((INV[i] for i in X), key=ATTRS.index)) + "->" + INV[a]


def atomic_closure():
    """Every minimal-LHS, single-RHS FD implied by Sigma over EMSTV (what load() builds)."""
    sigma = [(_S(l), _S(r)) for l, r in SIGMA_S]
    atoms = set()
    alla = sorted(AID.values())
    for r in range(1, len(alla)):
        for L in itertools.combinations(alla, r):
            Lf = frozenset(L)
            cl = bl.closure(Lf, sigma)
            for a in cl - Lf:
                if not any(a in bl.closure(frozenset(sub), sigma)
                           for sub in itertools.combinations(L, r - 1)):
                    atoms.add((Lf, frozenset({a})))
    return list(atoms)


ATOM = atomic_closure()


def schema_modes(tbl):
    """(keys, [(X,a,is_key)]) for schema tbl, from the mixed cover."""
    XA = _S(SCHEMA[tbl])
    proj = bl.projection(ATOM, XA)
    keys = bl.minimal_keys(XA, proj)
    nonkey = bl.mixed_nonkey_fds(XA, proj, keys)
    modes = {}                                       # (X, a) -> is_key, dedup
    for K in keys:                                   # key updates: K -> each other attr
        for a in XA - K:
            modes.setdefault((K, next(iter(frozenset({a})))), True)
    for X, rhs in nonkey:                            # non-key FD updates
        modes[(X, next(iter(rhs)))] = False
    return keys, [(X, a, modes[(X, a)]) for (X, a) in modes]


def is_hot(X, a):
    return X == _S(HOT[0]) and a == AID[HOT[1]]


def order_cols(cols):
    """Column order for an index: S,V first (so the hot SV condition is a prefix)."""
    return sorted(cols, key=lambda i: (INV[i] not in "SV", INV[i]))


def schema_indexes(tbl):
    """PRIMARY + UNIQUE (one per minimal key) + a secondary index per non-key LHS."""
    keys, modes = schema_modes(tbl)
    key_idx = [order_cols(K) for K in keys]
    pk = next((k for k in key_idx if INV[k[0]] in "SV"), key_idx[0])
    uniques = [k for k in key_idx if k != pk]
    secondary = []
    for X, a, isk in modes:
        if isk:
            continue
        xo = order_cols(X)
        if not any(idx[:len(xo)] == xo for idx in key_idx + secondary):
            secondary.append(xo)
    return pk, uniques, secondary


# ---- data (Armstrong relation for Sigma over EMSTV) -------------------------
def attr_val(a, e, j):
    """Bulk value of attribute a for event e in SV-group j."""
    return {"E": e, "M": j % N_MGR, "S": j // N_VENUE, "T": e * G + j, "V": j % N_VENUE}[a]


def bulk_rows(n):
    k = n // G
    for e in range(k):
        for j in range(G):
            yield tuple(attr_val(a, e, j) for a in ATTRS)   # (E,M,S,T,V)


def maximal_sets():
    sigma = [(_S(l), _S(r)) for l, r in SIGMA_S]
    gen = set()
    for a in AID.values():
        rest = [x for x in AID.values() if x != a]
        cands = [frozenset(c) for r in range(len(rest) + 1)
                 for c in itertools.combinations(rest, r)
                 if a not in bl.closure(frozenset(c), sigma)]
        gen.update(X for X in cands if not any(X < Y for Y in cands))
    return sorted(gen, key=lambda x: (-len(x), sorted(x)))


def core_rows():
    fresh = itertools.count(BASE + 1)
    rows = [{i: BASE for i in AID.values()}]
    for X in maximal_sets():
        rows.append({i: (BASE if i in X else next(fresh)) for i in AID.values()})
    return [tuple(r[AID[a]] for a in ATTRS) for r in rows]


def _violated(rows, X, a):
    seen = {}
    for t in rows:
        kx = tuple(t[i] for i in sorted(X))
        if seen.setdefault(kx, t[a]) != t[a]:
            return True
    return False


def _selfcheck():
    sigma = [(_S(l), _S(r)) for l, r in SIGMA_S]
    rows = core_rows() + list(bulk_rows(20 * G))
    for l, r in SIGMA_S:
        assert not _violated(rows, _S(l), AID[r]), f"instance breaks {l}->{r}"
    nh = nb = 0
    for r in range(1, len(ATTRS)):
        for L in itertools.combinations(AID.values(), r):
            for a in AID.values():
                if a in L:
                    continue
                if a in bl.closure(frozenset(L), sigma):
                    assert not _violated(rows, frozenset(L), a)
                    nh += 1
                else:
                    assert _violated(rows, frozenset(L), a)
                    nb += 1
    print(f"Armstrong OK: {nh} implied FDs hold, {nb} unimplied violated")
    print("\nWorkload modes (occ):")
    for t in ("r1", "r2", "r3", "r4", "r5"):
        pk, uq, sec = schema_indexes(t)
        keys, modes = schema_modes(t)
        hot = [_name(X, a) for X, a, k in modes if is_hot(X, a)]
        key = [_name(X, a) for X, a, k in modes if k and not is_hot(X, a)]
        nk = [_name(X, a) for X, a, k in modes if not k and not is_hot(X, a)]
        idx = f"PK({''.join(INV[i] for i in pk)})"
        idx += "".join(f" UQ({''.join(INV[i] for i in u)})" for u in uq)
        idx += "".join(f" IX({''.join(INV[i] for i in s)})" for s in sec)
        print(f"  {t}({SCHEMA[t]}): {idx}")
        print(f"       hot={hot or '-'}  key(cold)={key}  nonkey(cold)={nk}")


# ---- MySQL ------------------------------------------------------------------
def sh(sql, db=DB):
    args = [MYSQL, "--local-infile=1", "-u", "root", "-N", "-B"]
    if db:
        args.append(db)
    r = subprocess.run(args, input=sql, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(f"SQL ERR: {r.stderr}\nSQL: {sql[:400]}\n")
        raise SystemExit(1)
    return r.stdout.strip()


def _resize_idle():
    s = sh("SHOW STATUS LIKE 'Innodb_buffer_pool_resize_status';", db=None)
    payload = s.split("\t", 1)[1] if "\t" in s else ""
    return payload == "" or "Completed" in payload


def set_pool(size, timeout=600):
    for _ in range(timeout):                        # let any in-flight resize finish first
        if _resize_idle():
            break
        time.sleep(1)
    if int(sh("SELECT @@innodb_buffer_pool_size;", db=None)) == size:
        return
    sh(f"SET GLOBAL innodb_buffer_pool_size = {size};", db=None)
    for _ in range(timeout):
        if int(sh("SELECT @@innodb_buffer_pool_size;", db=None)) == size and _resize_idle():
            return
        time.sleep(1)
    raise SystemExit(f"buffer pool resize to {size} did not complete")


def quiesce(limit=4000, timeout=300):
    q = ("SELECT VARIABLE_VALUE FROM performance_schema.global_status "
         "WHERE VARIABLE_NAME='Innodb_buffer_pool_pages_dirty';")
    t0 = time.time()
    while time.time() - t0 < timeout:
        if int(sh(q, db=None) or 0) <= limit:
            return
        time.sleep(0.5)


def build(n):
    sh(f"CREATE DATABASE IF NOT EXISTS {DB};", db=None)
    # project the Armstrong relation onto the five subschemata (dedup)
    paths = {t: os.path.join(SCRATCH, f"mini_{t}.csv") for t in SCHEMA}
    fh = {t: open(p, "w", newline="") for t, p in paths.items()}
    seen = {t: set() for t in SCHEMA}
    try:
        for row in itertools.chain(bulk_rows(n), core_rows()):
            for t, cols in SCHEMA.items():
                v = tuple(row[AID[a]] for a in cols)
                if t in ("r4",) or row[0] >= BASE:      # dedup R4 (few distinct) and the core
                    if v in seen[t]:
                        continue
                    seen[t].add(v)
                fh[t].write(",".join(map(str, v)) + "\n")
    finally:
        for f in fh.values():
            f.close()

    stmts = ["DROP TABLE IF EXISTS " + t + ";" for t in SCHEMA]
    for t, cols in SCHEMA.items():
        pk, uq, sec = schema_indexes(t)
        defs = [f"{a} BIGINT NOT NULL" for a in cols]
        defs.append(f"PRIMARY KEY({','.join(INV[i] for i in pk)})")
        defs += [f"UNIQUE KEY u{i}({','.join(INV[c] for c in u)})" for i, u in enumerate(uq)]
        defs += [f"KEY s{i}({','.join(INV[c] for c in s)})" for i, s in enumerate(sec)]
        stmts.append(f"CREATE TABLE {t}({', '.join(defs)}) ENGINE=InnoDB;")
    sh("\n".join(stmts))
    for t, cols in SCHEMA.items():
        sh(f"LOAD DATA LOCAL INFILE '{paths[t].replace(chr(92),'/')}' INTO TABLE {t} "
           f"FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' ({','.join(cols)});")
        os.remove(paths[t])
    counts = {t: int(sh(f"SELECT COUNT(*) FROM {t};")) for t in SCHEMA}
    return counts


def sample_conditions(X, a, frac, n, seed):
    """Distinct X-value combinations to fire this mode on (frac of all present)."""
    xs = order_cols(X)
    k = n // G
    rnd = random.Random(seed)
    if X == _S("SV"):                                   # hot mode: G groups
        js = rnd.sample(range(G), max(1, round(frac * G)))
        return xs, [tuple(attr_val(INV[i], 0, j) for i in xs) for j in js]
    # cold modes: X value is unique per (e,j) here, so sample (e,j) pairs
    total = k * G
    m = max(1, round(frac * total))
    seen, out = set(), []
    while len(out) < m and len(seen) < total:
        e, j = rnd.randrange(k), rnd.randrange(G)
        if (e, j) in seen:
            continue
        seen.add((e, j))
        out.append(tuple(attr_val(INV[i], e, j) for i in xs))
    return xs, out


def load_worklist(xs, combos):
    p = os.path.join(SCRATCH, "mini_wl.csv")
    with open(p, "w", newline="") as f:
        for c in combos:
            f.write(",".join(map(str, c)) + "\n")
    cols = ",".join(INV[i] for i in xs)
    defs = ",".join(f"{INV[i]} BIGINT NOT NULL" for i in xs)
    sh(f"DROP TABLE IF EXISTS wl; CREATE TABLE wl({defs}) ENGINE=InnoDB;"
       f"LOAD DATA LOCAL INFILE '{p.replace(chr(92),'/')}' INTO TABLE wl "
       f"FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' ({cols});")
    os.remove(p)


def time_mode(t, xs, a, reps):
    """Median time (s) and rows to fire one mode over all worklist conditions.

    The mode runs as ONE index-driven `UPDATE t JOIN wl`, which rewrites every row
    that shares a fired condition value -- the redundant work the paper's cost
    model counts, with no cursor-interpreter overhead. Only the forward statement
    is timed; an untimed inverse (subtract the same @step) then restores the table.
    A large @step moves the attribute to a fresh value range, so the forward never
    hits a UNIQUE collision and the inverse recovers the exact original values.
    (An earlier version wrapped the forward in a rolled-back transaction; the
    million-row undo was heavy and occasionally left the next call reading empty.)
    """
    on = " AND ".join(f"{t}.{INV[i]}=wl.{INV[i]}" for i in xs)
    fwd = f"UPDATE {t} JOIN wl ON {on} SET {t}.{INV[a]}={t}.{INV[a]}+@step;"
    inv = f"UPDATE {t} JOIN wl ON {on} SET {t}.{INV[a]}={t}.{INV[a]}-@step;"
    sql = (f"SET @step={STEP};\nSET @t=NOW(6);\n{fwd}\n"
           f"SET @e=NOW(6), @rc=ROW_COUNT();\n{inv}\n"
           f"SELECT TIMESTAMPDIFF(MICROSECOND,@t,@e), @rc;\n")
    ts, rows = [], 0
    for _ in range(reps):
        quiesce()
        out = sh(sql).split()
        if len(out) < 2:                       # rare empty read: settle and retry once
            time.sleep(2)
            out = sh(sql).split()
        ts.append(int(out[0]) / 1e6)
        rows = int(out[1])
    return st.median(ts), rows


def run(n, seed=0):
    counts = build(n)
    reps = 3 if n < 1_000_000 else (2 if n < 10_000_000 else 1)
    print(f"  rows " + " ".join(f"{t}={c:,}" for t, c in counts.items())
          + f"  k={n//G}  reps={reps}", flush=True)

    # cold modes fire once (1%); their time does not depend on the hot level
    cold = {}     # (t,X,a) -> (time, rows, is_key)
    for t in SCHEMA:
        _, modes = schema_modes(t)
        for X, a, isk in modes:
            if is_hot(X, a):
                continue
            xs, combos = sample_conditions(X, a, COLD_FRAC, n, seed)
            load_worklist(xs, combos)
            cold[(t, X, a)] = time_mode(t, xs, a, reps) + (isk,)

    # hot mode SV->M at each level, in R3 (D1, non-key) and R4 (D2, key)
    hot = {}      # (t, level) -> (time, rows)
    for t in ("r3", "r4"):
        X, a = _S(HOT[0]), AID[HOT[1]]
        xs = order_cols(X)
        for lab, frac in HOT_FREQ:
            _, combos = sample_conditions(X, a, frac, n, seed)
            load_worklist(xs, combos)
            hot[(t, lab)] = time_mode(t, xs, a, reps)

    # occ totals: each schema's own modes; ratio D1/D2 per hot level
    def cold_sum(decomp):
        return sum(cold[k][0] for k in cold if k[0] in decomp)
    res = {"conditions": {lab: max(1, round(f * G)) for lab, f in HOT_FREQ}}
    for lab, _ in HOT_FREQ:
        d1 = cold_sum(D1) + hot[("r3", lab)][0]
        d2 = cold_sum(D2) + hot[("r4", lab)][0]
        res[lab] = {"d1_total": d1, "d2_total": d2, "ratio": d1 / d2,
                    "hot_d1": hot[("r3", lab)][0], "hot_d1_rows": hot[("r3", lab)][1],
                    "hot_d2": hot[("r4", lab)][0], "hot_d2_rows": hot[("r4", lab)][1]}
        print(f"  {lab:4s} hot: R3(non-key)={res[lab]['hot_d1']*1e3:8.1f}ms/"
              f"{res[lab]['hot_d1_rows']:>8,}r  R4(key)={res[lab]['hot_d2']*1e3:7.2f}ms/"
              f"{res[lab]['hot_d2_rows']:>4}r  | D1={d1*1e3:8.1f}ms D2={d2*1e3:7.1f}ms"
              f"  -> {res[lab]['ratio']:7.1f}x", flush=True)
    res["_cold"] = {f"{t}:{_name(X,a)}": {"ms": cold[(t, X, a)][0] * 1e3,
                                          "rows": cold[(t, X, a)][1],
                                          "key": cold[(t, X, a)][2]}
                    for (t, X, a) in cold}
    res["_counts"], res["_k"] = counts, n // G
    return res


def emit_tex(out, path):
    lines = ["%% D1(SOTA)/D2(UFNF) whole-workload update-time ratio (occ), by hot frequency"]
    for lab, _ in HOT_FREQ:
        pts = " ".join(f"({l},{out[str(n)][lab]['ratio']:.1f})"
                       for n, l in zip(out["_scales"], out["_labels"]))
        lines.append(f"\\addplot coordinates {{{pts}}};  % {lab}")
    open(path, "w").write("\n".join(lines) + "\n")


def main():
    _selfcheck()
    if "--check" in sys.argv:
        return
    scales = SCALES[:1] if "--quick" in sys.argv else SCALES
    labels = {100_000: "0.1m", 1_000_000: "1m", 10_000_000: "10m"}
    out = {"_scales": scales, "_labels": [labels[n] for n in scales], "_G": G}
    old = int(sh("SELECT @@innodb_buffer_pool_size;", db=None))
    if old >= POOL_BIG:
        old = POOL_SMALL
    print(f"buffer pool -> {POOL_BIG/1024**3:.0f}G (restore {old/1024**2:.0f}M)", flush=True)
    set_pool(POOL_BIG)
    try:
        for n in scales:
            print(f"[N={n:,}]", flush=True)
            out[str(n)] = run(n)
            json.dump(out, open("mini_study.json", "w"), indent=1)
    finally:
        if "--keep" not in sys.argv:
            sh(f"DROP DATABASE IF EXISTS {DB};", db=None)
        set_pool(old)
        print(f"buffer pool restored to {old/1024**2:.0f}M")
    emit_tex(out, "mini_study_coords.tex")
    print("\nwrote mini_study.json, mini_study_coords.tex")


if __name__ == "__main__":
    main()
