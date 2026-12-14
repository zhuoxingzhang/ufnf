"""RQ3 (query side): read cost of the iConf vs UFNF decompositions of TPC-H lineitem
under the real TPC-H query workload.

Both decompositions are synthesized from the mined FDs of the live 4.4M-row lineitem
(TPCH/tpch-fds/lineitem-fds.txt; expert mode-level hotness as in the RQ3 scale study).
Every TPC-H query that references lineitem is rewritten onto each layout: each
lineitem occurrence becomes the join of an anchor fragment (one containing a minimal
key of lineitem, so tuple multiplicity is preserved) with the fewest further fragments
covering the columns the query touches, each joined via a UNIQUE minimal key of the
fragment (a 1:1 lookup). Fragments shared by both layouts are materialized once.
Fragments carry UNIQUE indexes on their minimal keys plus the secondary indexes of the
base table restricted to their columns, so both layouts and the base table expose the
same access paths.

Usage:
  python rq3_query.py plan      # offline: decompositions, per-query plans, no DB
  python rq3_query.py build     # materialize the fragments used by the plans
  python rq3_query.py run       # time all variants (orig / iconf / ufnf), emit JSON+LaTeX

MySQL access: MYSQL_BIN (default "mysql"), MYSQL_USER (default root), MYSQL_PWD.
"""
import sys, os, re, json, time, subprocess, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baselines as bl

HERE = os.path.dirname(os.path.abspath(__file__))
TXT = os.environ.get("UFNF_LINEITEM_FDS",
                     os.path.join(HERE, "..", "TPCH", "tpch-fds", "lineitem-fds.txt"))
QDIR = os.environ.get("UFNF_TPCH_QUERIES",
                      os.path.join(HERE, "..", "TPCH", "tpch-query-sql"))
OUT = os.path.join(HERE, "rq3_query.json")

MYSQL = os.environ.get("MYSQL_BIN", "mysql")
USER = os.environ.get("MYSQL_USER", "root")
BASE_DB = "tpch"          # real TPC-H tables (read-only here)
EXP_DB = "tpch_qx"        # scratch schema for the materialized fragments

WARMUP, REPS = 1, 5
MAX_MS = 1_200_000        # per-statement guard (20 min)

# ---------- FDs and decompositions ----------

def load_txt(path):
    name, fds, section = {}, [], None
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        if line.startswith("#"):
            section = line
            continue
        if section == "# COLUMN":
            col, cid = line.split("\t")
            name[int(cid)] = col.split(".", 1)[1]
        elif section == "# RESULTS":
            lhs, rhs = line.split("->")
            fds.append((frozenset(int(x) for x in lhs.split(",") if x),
                        frozenset({int(rhs)})))
    return frozenset(name), fds, name

# expert mode-level hotness (as in the RQ3 scale study): only interpretable modes
# (|X|<=2) are active, levels by the updated attribute; artifacts stay cold.
LEVEL = {"l_linestatus": 10, "l_returnflag": 8,
         "l_shipdate": 7, "l_commitdate": 6, "l_receiptdate": 5,
         "l_extendedprice": 2, "l_discount": 2, "l_tax": 2}

def decompositions():
    R, sigma, name = load_txt(TXT)
    hot = {}
    for lhs, rhs in sigma:
        if len(lhs) <= 2:
            lv = LEVEL.get(name[next(iter(rhs))], 1)
            if lv > 1:
                hot[(lhs, rhs)] = lv
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    D_ic = bl.synthesize(R, sigma, keys, "iconf", hot=None, prep=prep)
    D_uf = bl.synthesize(R, sigma, keys, "ufnf", hot=hot, prep=prep)
    return R, sigma, name, keys, {"iconf": D_ic, "ufnf": D_uf}

# ---------- query parsing ----------

KEYWORDS = {"where", "group", "order", "on", "inner", "left", "right", "join",
            "limit", "having", "and", "or", "as", "straight_join", "union", "set"}

def lineitem_refs(sql):
    """[(start, end, alias or None)] for each lineitem table reference."""
    refs = []
    for m in re.finditer(r"\blineitem\b", sql, re.I):
        tail = sql[m.end():]
        am = re.match(r"\s+(?:as\s+)?([A-Za-z_]\w*)", tail)
        alias = None
        if am and am.group(1).lower() not in KEYWORDS:
            alias = am.group(1)
            refs.append((m.start(), m.end() + am.end(), alias))
        else:
            refs.append((m.start(), m.end(), None))
    return refs

def needed_columns(sql, name):
    """columns per alias; unqualified l_* columns count for every reference."""
    cols = set(name.values())
    unqual, byalias = set(), {}
    for m in re.finditer(r"(?:([A-Za-z_]\w*)\.)?(l_[a-z]+)\b", sql):
        al, c = m.group(1), m.group(2)
        if c not in cols:
            continue
        if al:
            byalias.setdefault(al, set()).add(c)
        else:
            unqual.add(c)
    return unqual, byalias

# ---------- fragment cover (rewrite planning) ----------

def plan_cover(needed_ids, frags, frag_keys, anchor_ids):
    """Greedy: anchor fragment containing a key of R, then fragments joined via a
    minimal key already available, until the needed attributes are covered.
    When no joinable fragment provides a needed attribute directly, a bridge
    fragment is joined first (one-step lookahead: prefer the bridge that unlocks
    the most needed-attribute providers)."""
    best = max(anchor_ids, key=lambda i: (len(frags[i] & needed_ids), -len(frags[i])))
    plan, have = [best], set(frags[best])
    while not needed_ids <= have:
        joinable = [i for i in range(len(frags))
                    if i not in plan and frags[i] - have
                    and any(k <= have for k in frag_keys[i])]
        if not joinable:
            raise RuntimeError("cover failed: no joinable fragment extends "
                               + str(sorted(have)))
        gainers = [i for i in joinable if (frags[i] & needed_ids) - have]
        if gainers:
            i = max(gainers, key=lambda i: (len((frags[i] & needed_ids) - have),
                                            -len(frags[i])))
        else:
            def unlocks(i):
                h2 = have | frags[i]
                return sum(1 for j in range(len(frags))
                           if j != i and (frags[j] & needed_ids) - h2
                           and any(k <= h2 for k in frag_keys[j]))
            i = max(joinable, key=lambda i: (unlocks(i), len(frags[i] - have),
                                             -len(frags[i])))
        plan.append(i)
        have |= frags[i]
    return plan

# ---------- SQL generation ----------

def frag_table(XA):
    return "fr_" + "_".join(str(a) for a in sorted(XA))

def derived_sql(needed_cols, plan, frags, frag_keys, name):
    """(SELECT needed FROM f0 JOIN f1 ON ... ) — one row per lineitem tuple."""
    id_of = {v: k for k, v in name.items()}
    need_ids = {id_of[c] for c in needed_cols}
    src = {}                                    # attr id -> fragment alias index
    parts = []
    for j, i in enumerate(plan):
        F = frags[i]
        if j == 0:
            parts.append(f"{EXP_DB}.{frag_table(F)} f0")
        else:
            k = next(k for k in frag_keys[i]
                     if all(a in src for a in k))
            conds = " AND ".join(f"f{j}.{name[a]} = f{src[a]}.{name[a]}" for a in sorted(k))
            parts.append(f"JOIN {EXP_DB}.{frag_table(F)} f{j} ON {conds}")
        for a in F:
            src.setdefault(a, j)
    sel = ", ".join(f"f{src[id_of[c]]}.{c} AS {c}" for c in sorted(needed_cols))
    return "(SELECT " + sel + " FROM " + " ".join(parts) + ")"

def rewrite(sql, name, frags, frag_keys, anchor_ids, plans_used):
    refs = lineitem_refs(sql)
    if not refs:
        return None
    unqual, byalias = needed_columns(sql, name)
    id_of = {v: k for k, v in name.items()}
    out, pos = [], 0
    for start, end, alias in refs:
        cols = set(unqual) | byalias.get(alias, set()) if alias else \
               set(unqual) | set().union(*byalias.values()) if byalias else set(unqual)
        if not cols:                            # safety: count(*)-only reference
            cols = {"l_orderkey", "l_linenumber"}
        need_ids = frozenset(id_of[c] for c in cols)
        plan = plan_cover(need_ids, frags, frag_keys, anchor_ids)
        plans_used.append(plan)
        d = derived_sql(cols, plan, frags, frag_keys, name)
        out.append(sql[pos:start])
        out.append(d + " " + (alias if alias else "lineitem"))
        pos = end
    out.append(sql[pos:])
    return "".join(out)

# ---------- MySQL helpers ----------

def mysql_run(sql_text, db=BASE_DB, timeout=None):
    cmd = [MYSQL, f"-u{USER}", "--batch", "--raw", "-N"] + ([db] if db else [])
    p = subprocess.run(cmd, input=sql_text, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[:500])
    return p.stdout

# ---------- driver ----------

def prepare_all():
    R, sigma, name, keys, decos = decompositions()
    layouts = {}
    for tag, D in decos.items():
        frags = [XA for XA, _ in D]
        fkeys = [bl.minimal_keys(XA, p) for XA, p in D]
        anchors = [i for i, F in enumerate(frags) if any(k <= F for k in keys)]
        layouts[tag] = (frags, fkeys, anchors)
    queries = {}
    for fn in sorted(os.listdir(QDIR), key=lambda s: int(re.sub(r"\D", "", s))):
        if fn.endswith(".sql"):
            queries[fn[:-4]] = open(os.path.join(QDIR, fn), encoding="utf-8").read()
    return R, sigma, name, keys, layouts, queries

def cmd_plan(state=None, verbose=True):
    R, sigma, name, keys, layouts, queries = state or prepare_all()
    used = {tag: set() for tag in layouts}
    rewritten = {tag: {} for tag in layouts}
    for q, sql in queries.items():
        if not lineitem_refs(sql):
            if verbose:
                print(f"{q}: no lineitem reference -- unchanged in every layout")
            continue
        for tag, (frags, fkeys, anchors) in layouts.items():
            plans = []
            rewritten[tag][q] = rewrite(sql, name, frags, fkeys, anchors, plans)
            for pl in plans:
                used[tag].update(pl)
            if verbose:
                pdesc = " | ".join(
                    "+".join(",".join(sorted(name[a][2:] for a in frags[i])[:99])
                             for i in pl) for pl in plans)
                print(f"{q} [{tag}] {len(plans)} ref(s): {pdesc}")
    frag_sets = {tag: {frozenset(layouts[tag][0][i]) for i in used[tag]} for tag in layouts}
    if verbose:
        both = frag_sets["iconf"] | frag_sets["ufnf"]
        print(f"\nfragments to materialize: {len(both)} "
              f"(iconf {len(frag_sets['iconf'])}, ufnf {len(frag_sets['ufnf'])}, "
              f"shared {len(frag_sets['iconf'] & frag_sets['ufnf'])})")
    return (R, sigma, name, keys, layouts, queries), rewritten, frag_sets

def cmd_build():
    state, rewritten, frag_sets = cmd_plan(verbose=False)
    R, sigma, name, keys, layouts, queries = state
    todo = sorted(frag_sets["iconf"] | frag_sets["ufnf"], key=len)
    mysql_run(f"CREATE DATABASE IF NOT EXISTS {EXP_DB};", db="")
    have = set(mysql_run(f"SHOW TABLES IN {EXP_DB};").split())
    for XA in todo:
        t = frag_table(XA)
        cols = ", ".join(name[a] for a in sorted(XA))
        if t in have:
            print(f"{t}: exists, skipped")
            continue
        t0 = time.time()
        fkeys = bl.minimal_keys(XA, bl.projection(sigma, XA))
        ddl = [f"CREATE TABLE {EXP_DB}.{t} AS SELECT DISTINCT {cols} FROM {BASE_DB}.lineitem;"]
        for j, k in enumerate(fkeys):
            kcols = ", ".join(name[a] for a in sorted(k))
            ddl.append(f"ALTER TABLE {EXP_DB}.{t} ADD UNIQUE KEY uk{j} ({kcols});")
        # parity: the base table's physical indexes (their leading columns),
        # restricted to this fragment
        ids = {name[a] for a in XA}
        if {"l_orderkey", "l_linenumber"} <= ids:
            ddl.append(f"ALTER TABLE {EXP_DB}.{t} ADD KEY pk_par (l_orderkey, l_linenumber);")
        elif "l_orderkey" in ids:
            ddl.append(f"ALTER TABLE {EXP_DB}.{t} ADD KEY pk_par (l_orderkey);")
        if "l_partkey" in ids:
            cols2 = "l_partkey, l_suppkey" if "l_suppkey" in ids else "l_partkey"
            ddl.append(f"ALTER TABLE {EXP_DB}.{t} ADD KEY ps_par ({cols2});")
        if "l_suppkey" in ids:
            cols2 = "l_suppkey, l_partkey" if "l_partkey" in ids else "l_suppkey"
            ddl.append(f"ALTER TABLE {EXP_DB}.{t} ADD KEY sp_par ({cols2});")
        ddl.append(f"ANALYZE TABLE {EXP_DB}.{t};")
        mysql_run("\n".join(ddl))
        n = mysql_run(f"SELECT COUNT(*) FROM {EXP_DB}.{t};").strip()
        print(f"{t}: {n} rows, {len(fkeys)} unique keys ({time.time()-t0:.0f}s)")

def time_query_interleaved(variants, db, reps):
    """One mysql session per query. Round 0 warms every variant; the timed rounds
    then interleave the variants (orig, iconf, ufnf, orig, ...) so that no variant
    systematically inherits a warmer cache than another. Per variant: median of reps."""
    script = [f"SET SESSION max_execution_time={MAX_MS};"]
    for r in range(1 + reps):
        for tag, s in variants:
            stmts = [x.strip() for x in s.split(";") if x.strip()]
            script.append("SET @t0 = NOW(6);")
            for st in stmts:
                script.append(st + ";")
            script.append(f"SELECT CONCAT('TIMING {tag} ', "
                          f"TIMESTAMPDIFF(MICROSECOND, @t0, NOW(6)));")
    outp = mysql_run("\n".join(script), db=db)
    res = {}
    for line in outp.splitlines():
        if line.startswith("TIMING "):
            _, tag, us = line.split()
            res.setdefault(tag, []).append(int(us) / 1e6)
    return {tag: round(statistics.median(ts[1:]), 3) for tag, ts in res.items()}

def cmd_run():
    state, rewritten, frag_sets = cmd_plan(verbose=False)
    R, sigma, name, keys, layouts, queries = state
    mysql_run("SET GLOBAL innodb_buffer_pool_size = 17179869184;", db="")
    try:
        only = set(sys.argv[2:])
        results = json.load(open(OUT)) if only and os.path.exists(OUT) else {}
        for q, sql in queries.items():
            if not lineitem_refs(sql) or (only and q not in only):
                continue
            variants = [("orig", sql), ("iconf", rewritten["iconf"][q]),
                        ("ufnf", rewritten["ufnf"][q])]
            try:
                results[q] = time_query_interleaved(variants, BASE_DB, REPS)
            except Exception as e:
                results[q] = {"error": str(e)[:300]}
            print(f"{q}: {results[q]}", flush=True)
            json.dump(results, open(OUT, "w"), indent=1)
    finally:
        mysql_run("SET GLOBAL innodb_buffer_pool_size = 134217728;", db="")
    # summary
    print("\nquery  orig  iconf  ufnf  ufnf/iconf")
    ratios = []
    for q, r in results.items():
        if all(isinstance(r.get(t), float) for t in ("orig", "iconf", "ufnf")):
            rat = r["ufnf"] / r["iconf"]
            ratios.append(rat)
            print(f"{q:5s} {r['orig']:8.3f} {r['iconf']:8.3f} {r['ufnf']:8.3f}  {rat:.3f}")
    if ratios:
        gm = 1.0
        for x in ratios:
            gm *= x
        gm **= 1.0 / len(ratios)
        print(f"geometric mean ufnf/iconf over {len(ratios)} queries: {gm:.3f}")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    {"plan": cmd_plan, "build": cmd_build, "run": cmd_run}[cmd]()
