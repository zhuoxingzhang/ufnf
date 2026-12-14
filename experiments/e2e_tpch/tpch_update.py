"""Update timing on TPC-H lineitem over 1994-09-02 .. 1995-06-16 (288 days): the daily linestatus
refresh on the full table (hot) and full maintenance of the 5% order sample (gen, build, check, run). The server is
chosen by MYSQL_ARGS, e.g. "--host=127.0.0.1 --port=3310".

usage: tpch_update.py hot [ROUNDS] | gen [DESIGN,...] | build [WORKERS [resume]] | check | run [NDAYS]
(run: RUN_ORDER=design,... sets which designs go first; RUN_TAG=x writes update_full_x.json)"""
import os, sys, json, time, subprocess, datetime as dt
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
E = os.path.dirname(HERE)
sys.path.insert(0, E)
sys.path.insert(0, HERE)
import baselines as bl
from rq3_query import load_txt, TXT
from tpch_life import SHIP, LS, RF
from worstcase import synthesize_worst

MYSQL = os.environ.get("MYSQL_BIN", "mysql")
ARGS = os.environ.get("MYSQL_ARGS", "").split()
DB = "tpch_upd"
OUT = os.environ.get("TPCH_LIFE_DIR", os.path.join(HERE, "data")).replace("\\", "/")
C0, END = dt.date(1994, 9, 1), dt.date(1995, 6, 16)
DAYS = [C0 + dt.timedelta(k) for k in range(1, (END - C0).days + 1)]
BASES = ("synthesis", "bccover", "conf", "iconf")
HOT = ["ufnf"] + [m + "-worst" for m in BASES] + [m + "-fworst" for m in BASES]
FULL = ["ufnf"] + [m + "-fworst" for m in BASES]
TYPES = {"l_shipdate": "date", "l_orderkey": "bigint NOT NULL", "l_discount": "decimal(19,4) NOT NULL",
         "l_extendedprice": "decimal(19,4) NOT NULL", "l_suppkey": "int NOT NULL", "l_quantity": "bigint NOT NULL",
         "l_returnflag": "char(1)", "l_partkey": "bigint NOT NULL", "l_linestatus": "char(1)",
         "l_tax": "decimal(19,4) NOT NULL", "l_commitdate": "date", "l_receiptdate": "date", "l_shipmode": "char(10)",
         "l_linenumber": "bigint NOT NULL", "l_shipinstruct": "char(25)", "l_comment": "varchar(44)"}
STATE = {"l_linestatus": f"IF(l_shipdate <= '{C0}', 'F', 'O')",
         "l_returnflag": f"IF(l_receiptdate <= '{C0}', l_returnflag, 'N')"}   # the table's state at C0


def sql(text, db=DB):
    p = subprocess.run([MYSQL, "-uroot"] + ARGS + ["--batch", "--raw", "-N"] + ([db] if db else []), input=text,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[-800:])
    return p.stdout


def designs():
    """UFNF under the mined training hotness, the baselines, and their designs of worstcase.py and worstfull.json."""
    R, sigma, name = load_txt(TXT)
    keys = bl.minimal_keys(R, sigma)
    prep = bl.prepare(sigma)
    H = {(frozenset({SHIP}), frozenset({LS})): 10}                 # the mined training-window hotness
    D = {m: bl.synthesize(R, sigma, keys, m, hot=H if m == "ufnf" else None, prep=prep) for m in bl.MODES}
    wf = json.load(open(os.path.join(HERE, "worstfull.json"), encoding="utf-8"))["designs"]
    for m in BASES:
        D[m + "-worst"] = synthesize_worst(R, sigma, keys, m, H, prep)
        D[m + "-fworst"] = [(XA, prep["proj"][XA] if XA in prep["proj"] else bl.projection(sigma, XA))
                            for XA in map(frozenset, wf[m + "-fworst"]["fragments"])]
    return name, D


def index_ddl(table, XA, proj, name, unique):
    """ALTER TABLE adding one index per minimal key of the fragment, UNIQUE if unique(K), and nothing else: a design
    brings its key constraints, while indexes on non-key columns would be tuning outside the design."""
    parts = []
    for j, K in enumerate(bl.minimal_keys(XA, proj)):
        kc = ", ".join(f"`{name[a]}`" for a in sorted(K))      # columns in attribute-id order, as in rq3_query
        parts.append(f"ADD {'UNIQUE ' if unique(K) else ''}KEY k{j} ({kc})")
    return f"ALTER TABLE {table} {', '.join(parts)};"


_RKEYS = []


def distinct_needed(XA):
    """False when XA holds a key of lineitem free of the two status columns: then the projection has one row per line
    item in every state, and DISTINCT would only cost time."""
    if not _RKEYS:
        R, sigma, _ = load_txt(TXT)
        _RKEYS.extend(bl.minimal_keys(R, sigma))
    return not any(K <= XA and LS not in K and RF not in K for K in _RKEYS)


def build(table, XA, proj, name, unique, source, where=""):
    cols = [name[a] for a in sorted(XA)]
    sql(f"CREATE DATABASE IF NOT EXISTS {DB};", db="")
    sql(f"DROP TABLE IF EXISTS {table};\n"
        f"CREATE TABLE {table} ({', '.join(f'`{c}` {TYPES[c]}' for c in cols)}) "
        f"ENGINE=InnoDB DEFAULT CHARSET=utf8mb3 ROW_FORMAT=COMPACT;\n"
        f"INSERT INTO {table} SELECT {'DISTINCT ' if distinct_needed(XA) else ''}"
        f"{', '.join(STATE.get(c, c) for c in cols)} FROM {source} {where};\n"
        + index_ddl(table, XA, proj, name, unique) + f"\nANALYZE TABLE {table};")
    for _ in range(5):                       # a client run can come back empty when many run at once
        out = sql(f"SELECT COUNT(*) FROM {table};").strip()
        if out:
            return int(out)
        time.sleep(1)
    raise RuntimeError(f"no row count for {table}")


def digest_us(pattern):
    out = sql("SELECT COUNT_STAR, SUM_TIMER_WAIT DIV 1000000 FROM performance_schema.events_statements_summary_by_digest "
              f"WHERE DIGEST_TEXT LIKE '{pattern}';").split()
    return (int(out[0]), int(out[1])) if out else (0, 0)


def status(name):
    """An InnoDB counter from performance_schema.global_status."""
    return int(sql(f"SELECT variable_value FROM performance_schema.global_status WHERE variable_name = '{name}';").strip())


def drain(limit=500, timeout=1800):
    """Waits until InnoDB has purged old row versions and written back all but `limit` dirty pages, so that the next
    measurement starts clean; returns the seconds waited."""
    t0 = time.time()
    q = ("SELECT (SELECT variable_value FROM performance_schema.global_status WHERE variable_name = "
         "'Innodb_buffer_pool_pages_dirty'), COALESCE((SELECT `count` FROM information_schema.innodb_metrics "
         "WHERE name = 'trx_rseg_history_len'), 0);")
    while time.time() - t0 < timeout:
        dirty, hist = (int(x) for x in sql(q).split())
        if dirty <= limit and hist <= 1000:
            break
        time.sleep(2)
    return time.time() - t0


def cmd_hot(rounds):
    """Times the window's daily hot statements on every distinct fragment that holds shipdate and linestatus. The
    fragments run one at a time between two write-backs (see the module docstring). Rounds alternate the new value
    (F, O, F, ...), so every round rewrites the same rows without a reset; the fragment order rotates between rounds."""
    t0 = time.time()
    name, D = designs()
    frags = {}
    for m in HOT:
        for XA, proj in D[m]:
            if SHIP in XA and LS in XA:
                frags.setdefault(XA, [proj, []])[1].append(m)
    fr = [(XA, frags[XA][0], frags[XA][1]) for XA in sorted(frags, key=sorted)]
    info = []
    for k, (XA, proj, ms) in enumerate(fr):
        # shipdate fixes linestatus in every state, so only keys holding linestatus can break during the window
        n = build(f"hot_f{k}", XA, proj, name, lambda K: LS not in K, "tpch.lineitem")
        t = int(sql(f"SELECT COUNT(*) FROM hot_f{k} WHERE l_shipdate > '{C0}' AND l_shipdate <= '{END}';").strip())
        info.append({"table": f"hot_f{k}", "attributes": [name[a] for a in sorted(XA)], "rows": n, "rows_touched": t,
                     "keys": [[name[a] for a in sorted(K)] for K in bl.minimal_keys(XA, proj)], "designs": ms})
        print(f"hot_f{k}: {n} rows, {t} touched in the window, {len(info[-1]['keys'])} minimal keys, designs {ms} "
              f"({time.time() - t0:.0f}s)", flush=True)
    nf = len(fr)
    res = {"days": len(DAYS), "window": [str(DAYS[0]), str(END)], "fragments": info, "rounds": []}
    keys = ("wall_us", "server_us", "writeback_s", "pages_written")
    for r in range(1, rounds + 1):
        val = "F" if r % 2 else "O"
        row = {"value": val, **{x: [0] * nf for x in keys}}
        for k in [(r - 1 + i) % nf for i in range(nf)]:
            drain()
            p0 = status("Innodb_buffer_pool_pages_flushed")
            sql("TRUNCATE TABLE performance_schema.events_statements_summary_by_digest;")
            lines = (["SET @w = 0;"]
                     + [f"SET @t = NOW(6); UPDATE hot_f{k} SET l_linestatus = '{val}' WHERE l_shipdate = '{d}'; "
                        "SET @w = @w + TIMESTAMPDIFF(MICROSECOND, @t, NOW(6));" for d in DAYS] + ["SELECT @w;"])
            row["wall_us"][k] = int(sql("\n".join(lines)).strip())
            row["server_us"][k] = digest_us(f"UPDATE `hot\\_f{k}` SET%")[1]
            row["writeback_s"][k] = round(drain(), 1)
            row["pages_written"][k] = status("Innodb_buffer_pool_pages_flushed") - p0
            print(f"round {r} hot_f{k}: statements {row['wall_us'][k] / 1e6:.2f}s (server {row['server_us'][k] / 1e6:.2f}s), "
                  f"write-back {row['writeback_s'][k]}s, {row['pages_written'][k]} pages written "
                  f"({time.time() - t0:.0f}s)", flush=True)
        res["rounds"].append(row)
    med = lambda xs: sorted(xs)[len(xs) // 2]
    for k in range(nf):
        for x in keys:
            info[k]["median_" + x] = med([row[x][k] for row in res["rounds"]])
    res["designs"] = {}
    for m in HOT:
        fs = [f for f in info if m in f["designs"]]
        v = res["designs"][m] = {"fragments": [f["table"] for f in fs], "rows_touched": sum(f["rows_touched"] for f in fs),
                                 "statement_s": round(sum(f["median_wall_us"] for f in fs) / 1e6, 3),
                                 "server_s": round(sum(f["median_server_us"] for f in fs) / 1e6, 3),
                                 "writeback_s": round(sum(f["median_writeback_s"] for f in fs), 1),
                                 "pages_written": sum(f["median_pages_written"] for f in fs)}
        print(f"{m:16s} fragments {len(fs)}  rows touched {v['rows_touched']:9d}  statements {v['statement_s']:9.3f}s  "
              f"write-back {v['writeback_s']:7.1f}s  pages written {v['pages_written']:8d}", flush=True)
    with open(f"{OUT}/update_hot.json", "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)


# ---------- full maintenance on the 5% order sample ----------

SAMPLE = f"{OUT}/lineitem_s20.tsv"                          # lineitem JOIN orders WHERE l_orderkey % 20 = 0
OPS = f"{OUT}/ops_all.tsv"                                  # forward slashes: the path goes into a SQL literal
MANIFEST = f"{OUT}/update_full_manifest.json"
LSV, RFV = ("F", "O"), ("N", "R", "A")
OCOLS = [f"o{a}" for a in range(1, 17)]
tname = lambda m, fid: f"b_{m.replace('-', '_')}_{fid}"


def fragments(D, sel):
    """Distinct fragments that hold linestatus or returnflag in the chosen designs, numbered, with their designs."""
    frags = {}
    for m in sel:
        for XA, proj in D[m]:
            if LS in XA or RF in XA:
                frags.setdefault(XA, [proj, []])[1].append(m)
    return [(XA, frags[XA][0], frags[XA][1]) for XA in sorted(frags, key=sorted)]


def cmd_gen(sel):
    """Exact daily changes of every fragment holding linestatus or returnflag, by counting the line items behind each
    projection: DELETE for projections that vanish, INSERT for new ones, UPDATE for a vanishing and a new projection
    that agree off the two status columns. Also records which minimal keys hold in every state of the window,
    checking an UPDATE's new key before its old one is released."""
    t0 = time.time()
    name, D = designs()
    sig = lambda m: frozenset(XA for XA, _ in D[m])
    alias = {}
    for i, m in enumerate(sel):                         # a design identical to an earlier one is replayed once
        same = [m2 for m2 in sel[:i] if m2 not in alias and sig(m2) == sig(m)]
        if same:
            alias[m] = same[0]
    sel = [m for m in sel if m not in alias]
    rows = [l.rstrip("\r\n").split("\t") for l in open(SAMPLE, encoding="utf-8")]
    rows = [r for r in rows if r[16] <= str(END)]           # orders placed by the end of the window
    n = len(rows)
    codes = np.zeros((n, 17), dtype=np.int64)
    vals = [None] * 17
    for a in range(1, 17):
        if a in (LS, RF):
            continue
        d = {}
        codes[:, a] = [d.setdefault(r[a - 1], len(d)) for r in rows]
        vals[a] = list(d)
    vals[LS], vals[RF] = list(LSV), list(RFV)
    ship = np.array([r[SHIP - 1] for r in rows], dtype="datetime64[D]")
    rec = np.array([r[11] for r in rows], dtype="datetime64[D]")
    final_rf = np.array([RFV.index(r[RF - 1]) for r in rows], dtype=np.int64)
    c0 = np.datetime64(str(C0))
    codes[:, LS] = np.where(ship <= c0, 0, 1)
    codes[:, RF] = np.where(rec <= c0, final_rf, 0)
    sd, rd = (ship - c0).astype(np.int64) - 1, (rec - c0).astype(np.int64) - 1
    nd = len(DAYS)
    ls_day = [np.flatnonzero(sd == k) for k in range(nd)]
    rf_day = [np.flatnonzero(rd == k) for k in range(nd)]
    frags = fragments(D, sel)
    man = {"items": n, "days": [str(d) for d in DAYS], "designs": sel, "aliases": alias, "fragments": []}
    with open(OPS, "w", encoding="utf-8", newline="\n") as out:
        for fid, (XA, proj, used) in enumerate(frags):
            cols = sorted(XA)
            pls = cols.index(LS) if LS in XA else None
            prf = cols.index(RF) if RF in XA else None
            spos = [i for i, a in enumerate(cols) if a not in (LS, RF)]
            cur = codes[:, cols].copy()
            cnt = Counter(map(tuple, cur.tolist()))
            keys = bl.minimal_keys(XA, proj)
            kpos = [[cols.index(a) for a in sorted(K)] for K in keys]
            kcnt = [Counter(tuple(p[i] for i in kp) for p in cnt) for kp in kpos]
            valid = [max(c.values()) <= 1 for c in kcnt]
            rows0, ops = len(cnt), {}
            for k in range(nd):
                items = np.union1d(ls_day[k] if pls is not None else [], rf_day[k] if prf is not None else []).astype(np.int64)
                if not items.size:
                    continue
                old = cur[items].copy()
                if pls is not None:
                    cur[ls_day[k], pls] = 0
                if prf is not None:
                    cur[rf_day[k], prf] = final_rf[rf_day[k]]
                new = cur[items]
                delta = Counter()
                for o, w in zip(map(tuple, old.tolist()), map(tuple, new.tolist())):
                    if o != w:
                        delta[o] -= 1
                        delta[w] += 1
                gone, born = [], []
                for p, dv in delta.items():
                    before = cnt[p]
                    after = before + dv
                    if before > 0 and after == 0:
                        gone.append(p)
                    elif before == 0 and after > 0:
                        born.append(p)
                    if after:
                        cnt[p] = after
                    else:
                        del cnt[p]
                stat = lambda p: tuple(p[i] for i in spos)
                pool = {}
                for p in born:
                    pool.setdefault(stat(p), []).append(p)
                pairs, dels = [], []
                for p in gone:
                    q = pool.get(stat(p))
                    if q:
                        pairs.append((p, q.pop()))
                    else:
                        dels.append(p)
                ins = [p for q in pool.values() for p in q]
                for j, kp in enumerate(kpos):                  # DELETE, then UPDATE, then INSERT
                    kk = lambda p: tuple(p[i] for i in kp)
                    for p in dels:
                        kcnt[j][kk(p)] -= 1
                    for p, q in pairs:
                        kcnt[j][kk(q)] += 1
                        valid[j] &= kcnt[j][kk(q)] <= 1 or kk(q) == kk(p)
                    for p, q in pairs:
                        kcnt[j][kk(p)] -= 1
                    for p in ins:
                        kcnt[j][kk(p)] += 1
                        valid[j] &= kcnt[j][kk(p)] <= 1
                if not (pairs or dels or ins):
                    continue
                ops[k] = [len(dels), len(pairs), len(ins)]
                row = lambda op, p, q: "\t".join(
                    [str(k), str(fid), op]
                    + [vals[a][p[cols.index(a)]] if a in XA and not (op == "I" and a in (LS, RF)) else "\\N" for a in range(1, 17)]
                    + [vals[RF][q[prf]] if q is not None and prf is not None else "\\N",
                       vals[LS][q[pls]] if q is not None and pls is not None else "\\N"]) + "\n"
                out.writelines([row("D", p, None) for p in dels] + [row("U", p, q) for p, q in pairs]
                               + [row("I", p, p) for p in ins])
            man["fragments"].append({"fid": fid, "cols": [name[a] for a in cols], "designs": used,
                                     "keys": [[name[a] for a in sorted(K)] for K in keys], "unique": valid,
                                     "rows_initial": rows0, "rows_final": len(cnt), "ops": ops})
            if fid % 50 == 0:
                print(f"fragment {fid}/{len(frags)} ({time.time() - t0:.0f}s)", flush=True)
    with open(MANIFEST, "w", encoding="utf-8") as fh:
        json.dump(man, fh)
    tot, nfr = Counter(), Counter()
    for f in man["fragments"]:
        for m in f["designs"]:
            tot[m] += sum(sum(v) for v in f["ops"].values())
            nfr[m] += 1
    nk = sum(len(f["keys"]) for f in man["fragments"])
    nu = sum(sum(f["unique"]) for f in man["fragments"])
    print(f"{n} line items, {len(frags)} distinct fragments, {nu}/{nk} minimal keys hold in every state; aliases {alias}; "
          f"fragments per design {dict(nfr)}; rows written per design {dict(tot)} ({time.time() - t0:.0f}s)", flush=True)


def cmd_build(workers=1, resume=False):
    """One table per design and fragment in the state of 1994-09-01 (from u0), plus ops_all. With `resume`, u0 and
    ops_all are kept when complete, and so is every fragment table that already carries all its key indexes (they are
    added last); `workers` tables are built at a time. Building is not timed."""
    t0 = time.time()
    man = json.load(open(MANIFEST, encoding="utf-8"))
    name, D = designs()
    inv = {v: k for k, v in name.items()}
    sql(f"CREATE DATABASE IF NOT EXISTS {DB};", db="")
    nops = sum(sum(sum(v) for v in f["ops"].values()) for f in man["fragments"])
    try:
        have = sql("SELECT COUNT(*) FROM u0; SELECT COUNT(*) FROM ops_all;").split() if resume else []
    except RuntimeError:
        have = []
    if have != [str(man["items"]), str(nops)]:
        base = ", ".join(f"l.{name[a]}" for a in range(1, 17))
        sql(f"DROP TABLE IF EXISTS u0;\nCREATE TABLE u0 AS SELECT {base} FROM tpch.lineitem l JOIN tpch.orders o "
            f"ON o.o_orderkey = l.l_orderkey WHERE l.l_orderkey % 20 = 0 AND o.o_orderdate <= '{END}';")
        ocol = lambda a: f"`o{a}` {TYPES[name[a]].replace(' NOT NULL', '')}"
        sql("DROP TABLE IF EXISTS ops_all, stage;\n"
            f"CREATE TABLE ops_all (`day` smallint NOT NULL, `f` smallint NOT NULL, `op` char(1) NOT NULL, "
            f"{', '.join(ocol(a) for a in range(1, 17))}, `n7` char(1), `n9` char(1), `id` int NOT NULL AUTO_INCREMENT, "
            "PRIMARY KEY (`day`, `f`, `op`, `id`), KEY (`id`)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb3;")
        p = subprocess.run([MYSQL, "-uroot"] + ARGS + ["--local-infile=1", DB], input=
                           f"LOAD DATA LOCAL INFILE '{OPS}' INTO TABLE ops_all FIELDS TERMINATED BY '\\t' "
                           f"LINES TERMINATED BY '\\n' (`day`, `f`, `op`, {', '.join(OCOLS)}, `n7`, `n9`);",
                           capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(p.stderr[-800:])
    print(f"u0 and ops_all loaded: {sql('SELECT COUNT(*) FROM u0; SELECT COUNT(*) FROM ops_all;').split()} "
          f"({time.time() - t0:.0f}s)", flush=True)
    done = {}
    if resume:
        for line in sql("SELECT table_name, COUNT(DISTINCT index_name) FROM information_schema.statistics "
                        f"WHERE table_schema = '{DB}' GROUP BY table_name;").splitlines():
            t, c = line.split("\t")
            done[t.lower()] = int(c)
    allt = {}                                         # table -> (name, XA, projection, uniqueness, rows, keys)
    for f in man["fragments"]:
        XA = frozenset(inv[c] for c in f["cols"])
        proj = next(p for m in f["designs"] for X, p in D[m] if X == XA)
        uniq = {frozenset(inv[c] for c in K): u for K, u in zip(f["keys"], f["unique"])}
        for m in f["designs"]:
            allt[tname(m, f["fid"])] = (tname(m, f["fid"]), XA, proj, uniq, f["rows_initial"], len(f["keys"]))
    tasks = [v for t, v in allt.items() if done.get(t) != v[5]]
    print(f"{len(tasks)} of {len(allt)} fragment tables to build, {workers} at a time ({time.time() - t0:.0f}s)",
          flush=True)

    def one(t):
        for _ in range(3):
            try:
                return build(t[0], t[1], t[2], name, lambda K: t[3][K], "u0")
            except (RuntimeError, ValueError) as e:
                err = e
                time.sleep(2)
        raise err

    with ThreadPoolExecutor(workers) as ex:
        for i, _ in enumerate(ex.map(one, tasks)):
            if (i + 1) % 100 == 0:
                print(f"{i + 1}/{len(tasks)} tables built ({time.time() - t0:.0f}s)", flush=True)
    for rnd in range(3):                              # every table must hold its rows and all its key indexes
        have = set(sql(f"SELECT table_name FROM information_schema.tables WHERE table_schema = '{DB}';").lower().split())
        idx = {}
        for line in sql("SELECT table_name, COUNT(DISTINCT index_name) FROM information_schema.statistics "
                        f"WHERE table_schema = '{DB}' GROUP BY table_name;").splitlines():
            t, c = line.split("\t")
            idx[t.lower()] = int(c)
        present = [t for t in allt if t in have]
        got = dict(zip(present, (int(x) for x in sql("\n".join(f"SELECT COUNT(*) FROM {t};" for t in present)).split())))
        bad = [t for t, v in allt.items() if got.get(t) != v[4] or idx.get(t) != v[5]]
        print(f"verification {rnd + 1}: {len(bad)} of {len(allt)} tables incomplete ({time.time() - t0:.0f}s)", flush=True)
        if not bad:
            break
        for t in bad:
            one(allt[t])
    if bad:
        raise RuntimeError(f"{len(bad)} fragment tables still incomplete, e.g. {bad[:5]}")
    print(f"built; 0 tables differ from the expected initial row count ({time.time() - t0:.0f}s)", flush=True)


def day_statements(m, k, frags, inv):
    """The DELETE, UPDATE and INSERT statements that take design m's fragments from day k-1 to day k."""
    stm = []
    for f in frags:
        c = f["ops"].get(str(k))
        if not c:
            continue
        t = tname(m, f["fid"])
        on = " AND ".join(f"t.`{col}` = s.o{inv[col]}" for col in f["cols"])
        where = f"s.`day` = {k} AND s.f = {f['fid']} AND s.op ="
        if c[0]:
            stm.append(f"DELETE t FROM ops_all s STRAIGHT_JOIN {t} t ON {on} WHERE {where} 'D';")
        if c[1]:
            sets = ", ".join(f"t.`{col}` = s.n{inv[col]}" for col in f["cols"] if inv[col] in (LS, RF))
            stm.append(f"UPDATE ops_all s STRAIGHT_JOIN {t} t ON {on} SET {sets} WHERE {where} 'U';")
        if c[2]:
            sel = ", ".join(f"s.n{inv[col]}" if inv[col] in (LS, RF) else f"s.o{inv[col]}" for col in f["cols"])
            stm.append(f"INSERT INTO {t} ({', '.join(f'`{col}`' for col in f['cols'])}) SELECT {sel} FROM ops_all s "
                       f"WHERE {where} 'I';")
    return stm


def cmd_check(days=2):
    """Runs the first days of every design in transactions that roll back, and compares every statement's
    ROW_COUNT() with the rows the manifest expects."""
    man = json.load(open(MANIFEST, encoding="utf-8"))
    inv = {v: k for k, v in load_txt(TXT)[2].items()}
    bad = 0
    for m in man["designs"]:
        frags = [f for f in man["fragments"] if m in f["designs"]]
        stm, exp = [], []
        for k in range(days):                          # one transaction, so each day sees its predecessor
            stm += day_statements(m, k, frags, inv)
            exp += [x for f in frags for x in (f["ops"].get(str(k)) or []) if x]   # same order as the statements
        got = [int(x) for x in sql("START TRANSACTION;\n" + "\n".join(q + " SELECT ROW_COUNT();" for q in stm)
                                   + "\nROLLBACK;").split()]
        miss = sum(a != b for a, b in zip(got, exp)) + abs(len(got) - len(exp))
        bad += miss
        print(f"{m} days 0-{days - 1}: {len(stm)} statements, {sum(exp)} rows expected, {sum(got)} affected, "
              f"{miss} mismatches", flush=True)
    print(f"check done: {bad} mismatches in total", flush=True)


def cmd_run(ndays=None):
    """Replays the window one design at a time, between two write-backs (see the module docstring); each day's
    changes reach the design's fragments in one transaction, read straight from ops_all."""
    t0 = time.time()
    man = json.load(open(MANIFEST, encoding="utf-8"))
    inv = {v: k for k, v in load_txt(TXT)[2].items()}
    order = [m for m in os.environ.get("RUN_ORDER", "").split(",") if m in man["designs"]]
    modes = order + [m for m in man["designs"] if m not in order]   # RUN_ORDER: the designs that go first
    tag = os.environ.get("RUN_TAG", "")                             # RUN_TAG: names update_full_<tag>.json
    mine = {m: [f for f in man["fragments"] if m in f["designs"]] for m in modes}
    upto = len(DAYS) if ndays is None else ndays
    wall, written, wb, pages = {m: [] for m in modes}, {m: [] for m in modes}, {}, {}
    for m in modes:
        drain()
        p0 = status("Innodb_buffer_pool_pages_flushed")
        for k0 in range(0, upto, 12):
            text = []
            for k in range(k0, min(k0 + 12, upto)):
                written[m].append(sum(sum(f["ops"].get(str(k), [0])) for f in mine[m]))
                text.append("SET @t = NOW(6); START TRANSACTION;\n" + "\n".join(day_statements(m, k, mine[m], inv))
                            + "\nCOMMIT; SELECT TIMESTAMPDIFF(MICROSECOND, @t, NOW(6));")
            wall[m].extend(int(x) for x in sql("\n".join(text)).split())
            if k0 % 96 == 0:
                print(f"{m} day {k0 + 12}/{upto}: {sum(wall[m]) / 1e6:.1f}s so far ({time.time() - t0:.0f}s)", flush=True)
        wb[m] = round(drain(), 1)
        pages[m] = status("Innodb_buffer_pool_pages_flushed") - p0
        print(f"{m}: {upto} days, transactions {sum(wall[m]) / 1e6:.1f}s, write-back {wb[m]}s, {pages[m]} pages written, "
              f"{sum(written[m])} rows ({time.time() - t0:.0f}s)", flush=True)
    res = {"days": [str(d) for d in DAYS[:upto]], "wall_us": wall, "rows_written": written,
           "total_s": {m: round(sum(wall[m]) / 1e6, 2) for m in modes}, "writeback_s": wb, "pages_written": pages,
           "total_rows": {m: sum(written[m]) for m in modes}, "fragments": {m: len(mine[m]) for m in modes}}
    if upto == len(DAYS):
        chk = sql("\n".join(f"SELECT COUNT(*) FROM {tname(m, f['fid'])};" for m in modes for f in mine[m])).split()
        exp = [f["rows_final"] for m in modes for f in mine[m]]
        res["final_rowcount_mismatches"] = sum(int(a) != b for a, b in zip(chk, exp))
    with open(f"{OUT}/update_full{'' if upto == len(DAYS) else f'_d{upto}'}{'_' + tag if tag else ''}.json", "w",
              encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
    print(f"total seconds {res['total_s']}; write-back {wb}; pages written {pages}; rows written {res['total_rows']}; "
          f"fragments {res['fragments']}" + (f"; final row-count mismatches {res['final_rowcount_mismatches']}"
                                             if upto == len(DAYS) else ""), flush=True)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "hot"
    if cmd == "hot":
        cmd_hot(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    elif cmd == "gen":
        cmd_gen(sys.argv[2].split(",") if len(sys.argv) > 2 else FULL)
    elif cmd == "build":
        cmd_build(int(sys.argv[2]) if len(sys.argv) > 2 else 1, "resume" in sys.argv[3:])
    elif cmd == "check":
        cmd_check()
    elif cmd == "run":
        cmd_run(int(sys.argv[2]) if len(sys.argv) > 2 else None)
