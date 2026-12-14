"""RQ1 FREQUENCY-vs-REDUNDANCY ablation (both candidate layouts keep a NON-KEY FD).

Purpose (replaces the old "redundancy alone" panel, Fig. rq1-syn(d)).
The old panel varied redundancy and concluded that per-update cost tracks
redundancy -- which would argue for ordering non-key FDs by redundancy. But UFNF
orders them by update FREQUENCY (hotness, bound to the mode X->A), so we must show
that, BETWEEN two non-key layouts, it is frequency -- not redundancy -- that
decides which layout is cheaper to maintain.

Key observation. Two decompositions of the SAME relation see the SAME redundancy
structure: redundancy is a common factor that scales BOTH layouts equally, so it
cannot differentiate them. What differs is WHICH mode each layout leaves exposed
as a non-key FD. We therefore hold redundancy EQUAL for the two modes and let the
layouts differ only in which mode they keep non-key; any cost gap is then due to
update frequency alone.

Setting. A critical schema must retain exactly one of two atomic modes as a
non-key FD (the other is resolved onto a key: stored once, O(1) to refresh). Both
modes carry the SAME redundancy R (R duplicate RHS copies per LHS value):
  hot  mode  X_h -> A : updated frequently   (large share of the workload)
  cold mode  X_c -> B : updated rarely
Two layouts a 3NF synthesis may pick:
  Freq-blind (baseline, e.g. iConf): keeps the HOT mode non-key
  Freq-min   (UFNF)               : keeps the COLD mode non-key
We drive BOTH with the SAME workload of W updates split by the update skew
rho = f_hot : f_cold, and time the aggregate maintenance work in-server (one
transaction per workload, NOW(6) delta -- measures the update WORK the layout
induces, not client/commit latency). With equal redundancy R:
  aggregate(Freq-blind) ~ f_hot*R + f_cold*1
  aggregate(Freq-min/UFNF) ~ f_hot*1 + f_cold*R
At rho=1 the two tie (redundancy is symmetric); as skew grows the frequency-blind
layout pays R redundant writes on the many hot updates while UFNF pays 1, so the
gap widens toward R x -- entirely from frequency, since redundancy is identical.
-> rq1_freq.json
"""
import subprocess, os, random, sys, json, statistics as st

MYSQL = os.environ.get("MYSQL_BIN", "mysql")
SCRATCH = os.environ.get("RQ1_SCRATCH", os.path.dirname(__file__))
OUT = os.path.join(os.path.dirname(__file__), "rq1_freq.json")

# ---- geometry -------------------------------------------------------------
N   = int(os.environ.get("RQ1_N", 1_000_000))   # rows in each non-key (critical) table
R_H = int(os.environ.get("RQ1_RH", 200))        # redundancy of the HOT  mode (copies/LHS value)
R_C = int(os.environ.get("RQ1_RC", 200))        # redundancy of the COLD mode -- EQUAL by default
D_H = N // R_H         # distinct hot LHS values
D_C = N // R_C         # distinct cold LHS values
W   = int(os.environ.get("RQ1_W", 1500))        # total updates per workload
RHOS = [1, 3, 10, 30, 100, 300, 1000]   # update skew  f_hot : f_cold


def sh(sql):
    r = subprocess.run([MYSQL, "--local-infile=1", "-u", "root",
                        "freeman", "-N", "-e", sql], capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write("SQL ERR: " + r.stderr + "\n")
    return r.stdout.strip()


def sh_stdin(sql_text):
    """Run a large multi-statement script via stdin (no command-line length limit)."""
    r = subprocess.run([MYSQL, "--local-infile=1", "-u", "root", "freeman", "-N"],
                       input=sql_text, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write("SQL ERR: " + r.stderr + "\n")
    out = [ln for ln in r.stdout.splitlines() if ln.strip().lstrip("-").isdigit()]
    return int(out[-1]) if out else None


def gen_nonkey_csv(D, rep, tag):
    path = os.path.join(SCRATCH, f"rq1f_{tag}.csv")
    with open(path, "w", newline="") as f:
        for x in range(D):
            for _ in range(rep):
                f.write(f"{x},{x},0\n")          # x -> a ; z=0 filler keeps x non-key
    return path.replace("\\", "/")


def gen_key_csv(D, tag):
    path = os.path.join(SCRATCH, f"rq1f_{tag}.csv")
    with open(path, "w", newline="") as f:
        for x in range(D):
            f.write(f"{x},{x}\n")
    return path.replace("\\", "/")


def build():
    hot_nk  = gen_nonkey_csv(D_H, R_H, "hotnk")
    cold_nk = gen_nonkey_csv(D_C, R_C, "coldnk")
    hot_k   = gen_key_csv(D_H, "hotk")
    cold_k  = gen_key_csv(D_C, "coldk")
    sh("DROP TABLE IF EXISTS hot_nk; DROP TABLE IF EXISTS cold_nk;"
       "DROP TABLE IF EXISTS hot_k; DROP TABLE IF EXISTS cold_k;")
    # non-key layouts: non-unique secondary index on the LHS, x is NOT a key (z varies)
    sh("CREATE TABLE hot_nk (x INT, a INT, z INT, KEY kx(x)) ENGINE=InnoDB;")
    sh("CREATE TABLE cold_nk(x INT, a INT, z INT, KEY kx(x)) ENGINE=InnoDB;")
    # resolved layouts: the mode is a key FD, x unique, one copy of the RHS
    sh("CREATE TABLE hot_k (x INT, a INT, UNIQUE KEY ux(x)) ENGINE=InnoDB;")
    sh("CREATE TABLE cold_k(x INT, a INT, UNIQUE KEY ux(x)) ENGINE=InnoDB;")
    for tbl, path, cols in (("hot_nk", hot_nk, "(x,a,z)"), ("cold_nk", cold_nk, "(x,a,z)"),
                            ("hot_k", hot_k, "(x,a)"), ("cold_k", cold_k, "(x,a)")):
        sh(f"LOAD DATA LOCAL INFILE '{path}' INTO TABLE {tbl} "
           f"FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' {cols};")


def workload_sql(hot_tbl, hot_dom, cold_tbl, cold_dom, f_hot, f_cold, rnd):
    """A stream of f_hot updates on the hot mode + f_cold on the cold mode, shuffled,
    wrapped in one transaction and timed in-server."""
    ops = ([(hot_tbl, hot_dom)] * f_hot) + ([(cold_tbl, cold_dom)] * f_cold)
    rnd.shuffle(ops)
    lines = ["SET autocommit=0;", "START TRANSACTION;", "SET @t=NOW(6);"]
    for tbl, dom in ops:
        v = rnd.randrange(dom)
        lines.append(f"UPDATE {tbl} SET a=a+1 WHERE x={v};")
    lines.append("SELECT TIMESTAMPDIFF(MICROSECOND,@t,NOW(6));")
    lines.append("COMMIT;")
    return "\n".join(lines)


def time_layout(which, f_hot, f_cold, rnd):
    if which == "ufnf":      # keep COLD non-key, resolve HOT onto a key
        sql = workload_sql("hot_k", D_H, "cold_nk", D_C, f_hot, f_cold, rnd)
    else:                    # baseline: keep HOT non-key, resolve COLD onto a key
        sql = workload_sql("hot_nk", D_H, "cold_k", D_C, f_hot, f_cold, rnd)
    us = sh_stdin(sql)
    return (us / 1e6) if us is not None else float("nan")


def main():
    reps = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    print(f"# build N={N} r_h={R_H} r_c={R_C} D_h={D_H} D_c={D_C} W={W} reps={reps}", flush=True)
    build()
    res = []
    for rho in RHOS:
        f_hot = round(W * rho / (rho + 1))
        f_cold = W - f_hot
        tb, tu = [], []
        for k in range(reps):
            rnd = random.Random(1000 * k + rho)
            tb.append(time_layout("base", f_hot, f_cold, random.Random(7 * k + rho)))
            tu.append(time_layout("ufnf", f_hot, f_cold, random.Random(7 * k + rho)))
        base, ufnf = st.median(tb), st.median(tu)
        row = {"rho": rho, "f_hot": f_hot, "f_cold": f_cold,
               "t_base": base, "t_ufnf": ufnf, "ratio": base / ufnf if ufnf else None}
        res.append(row)
        json.dump({"cfg": {"N": N, "r_h": R_H, "r_c": R_C, "W": W, "reps": reps}, "rows": res},
                  open(OUT, "w"), indent=1)
        print(f"rho={rho:5d}  f_hot={f_hot:5d} f_cold={f_cold:5d}  "
              f"Freq-blind(base)={base*1000:8.1f}ms  Freq-min(UFNF)={ufnf*1000:8.1f}ms  "
              f"base/ufnf={row['ratio']:.2f}", flush=True)
    sh("DROP TABLE IF EXISTS hot_nk; DROP TABLE IF EXISTS cold_nk;"
       "DROP TABLE IF EXISTS hot_k; DROP TABLE IF EXISTS cold_k;")
    print("# DONE", flush=True)


if __name__ == "__main__":
    main()
