"""Tab. 2: the TPC-H queries that reference lineitem, rewritten onto the iConf and UFNF designs over
the covers of rq3_query_alg2.py. The reported times are medians of five interleaved rounds after a warm-up round.

usage: rq3_query_cost.py plan | pick | build | run | report
MySQL access: MYSQL_BIN, MYSQL_USER, MYSQL_PWD."""
import os, sys, re, json, time, math, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import baselines as bl
import rq3_query_alg2 as qa

rq = qa.rq
OUT_DIR = os.path.join(HERE, "rq3qc")
PICK = os.path.join(OUT_DIR, "pick.json")
rq.OUT = os.path.join(OUT_DIR, "rq3_query_cost.json")
POOL_BIG, POOL_DEFAULT = 17179869184, 134217728
LOW_GB, STOP_GB = 60, 25        # prune candidate fragments below LOW_GB free; never build below STOP_GB


def free_gb():
    return shutil.disk_usage(HERE).free / 1e9


def ref_columns(sql, name):
    """[(start, end, alias, needed columns)] per lineitem occurrence, as rq3_query.rewrite computes them"""
    unqual, byalias = rq.needed_columns(sql, name)
    out = []
    for start, end, alias in rq.lineitem_refs(sql):
        cols = set(unqual) | byalias.get(alias, set()) if alias else \
               set(unqual) | set().union(*byalias.values()) if byalias else set(unqual)
        out.append((start, end, alias, cols or {"l_orderkey", "l_linenumber"}))
    return out


def rewrite_with(sql, name, frags, fkeys, plans):
    out, pos = [], 0
    for (start, end, alias, cols), plan in zip(ref_columns(sql, name), plans):
        out.append(sql[pos:start])
        out.append(rq.derived_sql(cols, plan, frags, fkeys, name) + " " + (alias if alias else "lineitem"))
        pos = end
    out.append(sql[pos:])
    return "".join(out)


def plan_all():
    """state of rq3_query.prepare_all and {(tag, q): (candidates per occurrence, default cover per occurrence)}"""
    state = rq.prepare_all()
    R, sigma, name, keys, layouts, queries = state
    id_of = {v: k for k, v in name.items()}
    cand = {}
    for q, sql in queries.items():
        refs = ref_columns(sql, name)
        if not refs:
            continue
        for tag, (frags, fkeys, anchors) in layouts.items():
            cands, default = [], []
            for *_, cols in refs:
                need = frozenset(id_of[c] for c in cols)
                d = tuple(rq.plan_cover(need, frags, fkeys, anchors))
                covers = []
                for a in anchors:
                    try:
                        c = tuple(rq.plan_cover(need, frags, fkeys, [a]))
                    except RuntimeError:
                        continue
                    if c not in covers:
                        covers.append(c)
                m = min(map(len, covers))
                cands.append([d] + [c for c in covers if len(c) == m and c != d])
                default.append(d)
            cand[tag, q] = (cands, default)
    return state, cand


def cmd_plan():
    state, cand = plan_all()
    R, sigma, name, keys, layouts, queries = state
    tabs = set()
    for (tag, q), (cands, default) in cand.items():
        frags = layouts[tag][0]
        tabs |= {rq.frag_table(frags[i]) for cs in cands for c in cs for i in c}
        print(f"{q:4s} {tag:5s} " + " | ".join(f"{len(cs)} covers, default {len(cs[0])} fragments, smallest "
                                               f"{min(map(len, cs))}" for cs in cands))
    print(f"candidate fragments: {len(tabs)}")
    return state, cand


def build_frag(XA, sigma, name):
    """the DDL of rq3_query.cmd_build for one fragment, without binary logging"""
    t = rq.frag_table(XA)
    cols = ", ".join(name[a] for a in sorted(XA))
    fkeys = bl.minimal_keys(XA, bl.projection(sigma, XA))
    ddl = ["SET SESSION sql_log_bin = 0;",
           f"CREATE TABLE {rq.EXP_DB}.{t} AS SELECT DISTINCT {cols} FROM {rq.BASE_DB}.lineitem;"]
    for j, k in enumerate(fkeys):
        kcols = ", ".join(name[a] for a in sorted(k))
        ddl.append(f"ALTER TABLE {rq.EXP_DB}.{t} ADD UNIQUE KEY uk{j} ({kcols});")
    ids = {name[a] for a in XA}
    if {"l_orderkey", "l_linenumber"} <= ids:
        ddl.append(f"ALTER TABLE {rq.EXP_DB}.{t} ADD KEY pk_par (l_orderkey, l_linenumber);")
    elif "l_orderkey" in ids:
        ddl.append(f"ALTER TABLE {rq.EXP_DB}.{t} ADD KEY pk_par (l_orderkey);")
    if "l_partkey" in ids:
        cols2 = "l_partkey, l_suppkey" if "l_suppkey" in ids else "l_partkey"
        ddl.append(f"ALTER TABLE {rq.EXP_DB}.{t} ADD KEY ps_par ({cols2});")
    if "l_suppkey" in ids:
        cols2 = "l_suppkey, l_partkey" if "l_partkey" in ids else "l_suppkey"
        ddl.append(f"ALTER TABLE {rq.EXP_DB}.{t} ADD KEY sp_par ({cols2});")
    ddl.append(f"ANALYZE TABLE {rq.EXP_DB}.{t};")
    t0 = time.time()
    try:
        rq.mysql_run("\n".join(ddl))
    except Exception:
        rq.mysql_run(f"SET SESSION sql_log_bin = 0; DROP TABLE IF EXISTS {rq.EXP_DB}.{t};")
        raise
    print(f"  built {t} ({time.time() - t0:.0f}s, {free_gb():.0f} GB free)", flush=True)


def tables():
    return set(rq.mysql_run(f"SHOW TABLES IN {rq.EXP_DB};").split())


def ensure_built(XAs, sigma, name):
    have = tables()
    for XA in sorted(XAs, key=len):
        if rq.frag_table(XA) in have:
            continue
        if free_gb() < STOP_GB:
            raise RuntimeError(f"only {free_gb():.0f} GB free on C:")
        build_frag(XA, sigma, name)


def time_once(sql_text, guard_ms):
    """seconds of one run after a warm-up run in the same session, or None when a run exceeds guard_ms"""
    script = [f"SET SESSION max_execution_time={guard_ms};"]
    for _ in range(2):
        script.append("SET @t0 = NOW(6);")
        for st in (x.strip() for x in sql_text.split(";")):
            if not st:
                continue
            m = re.match(r"create\s+view\s+(\w+)", st, re.I)
            if m:
                script.append(f"DROP VIEW IF EXISTS {m.group(1)};")
            script.append(st + ";")
        script.append("SELECT CONCAT('TIMING ', TIMESTAMPDIFF(MICROSECOND, @t0, NOW(6)));")
    try:
        outp = rq.mysql_run("\n".join(script))
    except RuntimeError as e:
        if "maximum statement execution time exceeded" in str(e).lower() or "3024" in str(e):
            return None
        raise
    ts = [int(line.split()[1]) / 1e6 for line in outp.splitlines() if line.startswith("TIMING ")]
    return ts[1]


def load_res():
    return json.load(open(PICK)) if os.path.exists(PICK) else {}


def chosen_plans(state, cand, res):
    """{tag: {q: plans}} of the chosen covers (the default where a query is not picked yet)"""
    layouts = state[4]
    out = {tag: {} for tag in layouts}
    for (tag, q), (cands, default) in cand.items():
        idx = {rq.frag_table(F): i for i, F in enumerate(layouts[tag][0])}
        r = res.get(f"{tag} {q}")
        out[tag][q] = [tuple(idx[t] for t in c) for c in r["chosen"]] if r else list(default)
    return out


def prune(state, cand, res, upcoming):
    """drops candidate fragments that no default cover, no chosen cover and no upcoming query needs"""
    layouts = state[4]
    keep = set()
    for (tag, q), (cands, default) in cand.items():
        frags = layouts[tag][0]
        keep |= {rq.frag_table(frags[i]) for c in default for i in c}
        if (tag, q) in upcoming:
            keep |= {rq.frag_table(frags[i]) for cs in cands for c in cs for i in c}
    for tag, plans in chosen_plans(state, cand, res).items():
        frags = layouts[tag][0]
        keep |= {rq.frag_table(frags[i]) for pl in plans.values() for c in pl for i in c}
    for t in sorted(tables() - keep):
        rq.mysql_run(f"SET SESSION sql_log_bin = 0; DROP TABLE {rq.EXP_DB}.{t};")
        print(f"  dropped {t}", flush=True)


def cmd_pick():
    os.makedirs(OUT_DIR, exist_ok=True)
    state, cand = plan_all()
    R, sigma, name, keys, layouts, queries = state
    res = load_res()
    order = [k for k in cand if f"{k[0]} {k[1]}" not in res]
    rq.mysql_run(f"SET GLOBAL innodb_buffer_pool_size = {POOL_BIG};", db="")
    try:
        for n, (tag, q) in enumerate(order):
            frags, fkeys, anchors = layouts[tag]
            cands, default = cand[tag, q]
            if free_gb() < LOW_GB:
                prune(state, cand, res, set(order[n:n + 1]))
            ensure_built({frags[i] for cs in cands for c in cs for i in c}, sigma, name)
            t0 = time.time()
            chosen, tried = list(default), []
            for j, cs in enumerate(cands):
                best = None
                for c in cs:                    # the default cover first: it sets the guard for the others
                    plans = chosen[:j] + [c] + list(default[j + 1:])
                    guard = rq.MAX_MS if best is None else min(rq.MAX_MS, max(2000, int(3000 * best[0])))
                    s = time_once(rewrite_with(queries[q], name, frags, fkeys, plans), guard)
                    tried.append({"ref": j, "cover": [rq.frag_table(frags[i]) for i in c], "seconds": s,
                                  "guard_ms": guard})
                    if s is not None and (best is None or s < best[0]):
                        best = (s, c)
                chosen[j] = best[1]
            res[f"{tag} {q}"] = {
                "default": [[rq.frag_table(frags[i]) for i in c] for c in default],
                "chosen": [[rq.frag_table(frags[i]) for i in c] for c in chosen],
                "tried": tried}
            json.dump(res, open(PICK, "w"), indent=1)
            r = res[f"{tag} {q}"]
            d = next(x["seconds"] for x in tried if x["ref"] == 0 and x["cover"] == r["default"][0])
            print(f"{q:4s} {tag:5s} {len(tried):3d} covers, default {d}s, fastest {best[0]:.3f}s"
                  f"{'' if r['chosen'] == r['default'] else ' (changed)'} ({time.time() - t0:.0f}s, "
                  f"{free_gb():.0f} GB free)", flush=True)
    finally:
        rq.mysql_run(f"SET GLOBAL innodb_buffer_pool_size = {POOL_DEFAULT};", db="")


def cmd_build():
    state, cand = plan_all()
    R, sigma, name, keys, layouts, queries = state
    res = load_res()
    assert all(f"{k[0]} {k[1]}" in res for k in cand), "run pick first"
    need = set()
    for tag, plans in chosen_plans(state, cand, res).items():
        frags = layouts[tag][0]
        need |= {frags[i] for pl in plans.values() for c in pl for i in c}
    rq.mysql_run(f"SET GLOBAL innodb_buffer_pool_size = {POOL_BIG};", db="")
    try:
        ensure_built(need, sigma, name)
    finally:
        rq.mysql_run(f"SET GLOBAL innodb_buffer_pool_size = {POOL_DEFAULT};", db="")
    print(f"{len(need)} fragments of the chosen covers are in {rq.EXP_DB}")


def cmd_run():
    state, cand = plan_all()
    R, sigma, name, keys, layouts, queries = state
    res = load_res()
    assert all(f"{k[0]} {k[1]}" in res for k in cand), "run pick first"
    rewritten = {tag: {} for tag in layouts}
    for tag, plans in chosen_plans(state, cand, res).items():
        frags, fkeys, _ = layouts[tag]
        for q, pl in plans.items():
            rewritten[tag][q] = rewrite_with(queries[q], name, frags, fkeys, pl)
    rq.cmd_plan = lambda state_=None, verbose=False: (state, rewritten, None)
    rq.cmd_run()


def cmd_report():
    res = load_res()
    times = json.load(open(rq.OUT)) if os.path.exists(rq.OUT) else {}
    old = json.load(open(os.path.join(HERE, "rq3q", "rq3_query_alg2.json")))
    print("query  design  covers  changed  pick run: default -> fastest   timed: rq3_query_alg2 -> chosen")
    for key in sorted(res, key=lambda k: (int(k.split()[1][1:]), k)):
        tag, q = key.split()
        r = res[key]
        sec = lambda cover: next(x["seconds"] for x in r["tried"] if x["ref"] == 0 and x["cover"] == cover)
        fmt = lambda x: f"{x:7.3f}" if isinstance(x, float) else f"{str(x):>7s}"
        print(f"{q:5s}  {tag:5s}  {len(r['tried']):6d}  {'yes' if r['chosen'] != r['default'] else 'no ':7s}"
              f"  {fmt(sec(r['default'][0]))} -> {fmt(sec(r['chosen'][0]))}           "
              f"{fmt(old[q][tag])} -> {fmt(times.get(q, {}).get(tag))}")
    rat = [times[q]["ufnf"] / times[q]["iconf"] for q in times
           if all(isinstance(times[q].get(t), float) for t in ("iconf", "ufnf"))]
    if rat:
        gm = math.exp(sum(map(math.log, rat)) / len(rat))
        tot = sum(times[q]["ufnf"] for q in times) / sum(times[q]["iconf"] for q in times)
        print(f"ufnf/iconf: geometric mean {gm:.3f} over {len(rat)} queries, total time {tot:.3f}, "
              f"faster on {sum(x < 1 for x in rat)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    {"plan": cmd_plan, "pick": cmd_pick, "build": cmd_build, "run": cmd_run, "report": cmd_report}[cmd]()
