"""RQ1 experiment harness. For a chosen non-key FD X->A (abstracted to a single
LHS column x with domain size D), synthesize a relation scaled to N rows where
each x repeats N/D times (x->a holds; x is not a key because z varies):
  Retained  rq1_ret(x,a,z)  -- N rows, A redundant, NO index on x (x not a key)
  Resolved  rq1_res(x,a)    -- D rows, UNIQUE index on x (x is a key)
Run semantics-preserving updates SET a=a+1 WHERE x IN (sample) at Low/Med/High
(10/50/100% of the D distinct x), timed in-server (NOW(6) delta, excludes client
startup). Reports T_Retained, T_Resolved per frequency.
"""
import subprocess, os, random, sys, tempfile, statistics as st

MYSQL = os.environ.get("MYSQL_BIN", "mysql")
SCRATCH = os.environ.get("UFNF_SCRATCH", tempfile.gettempdir())

def sh(sql):
    r = subprocess.run([MYSQL, "--local-infile=1", "-u", "root", "freeman", "-N", "-e", sql],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write("SQL ERR: " + r.stderr + "\n")
    return r.stdout.strip()

def gen_csv(D, N, M=3):
    # M = total columns in Retained (x, a, and M-2 filler z-columns making x non-key)
    rep = N // D
    nz = M - 2
    ret = os.path.join(SCRATCH, "rq1_ret.csv")
    res = os.path.join(SCRATCH, "rq1_res.csv")
    with open(ret, "w", newline="") as fr, open(res, "w", newline="") as fs:
        for x in range(D):
            a = x                      # x -> a
            fs.write(f"{x},{a}\n")
            for z in range(rep):
                fr.write(f"{x},{a}" + f",{z}" * nz + "\n")
    return ret.replace("\\", "/"), res.replace("\\", "/"), rep * D

def setup(D, N, M=3):
    ret, res, nrows = gen_csv(D, N, M)
    nz = M - 2
    zdefs = ", ".join(f"z{i} INT" for i in range(nz))
    zcols = ",".join(f"z{i}" for i in range(nz))
    sh("DROP TABLE IF EXISTS rq1_ret; DROP TABLE IF EXISTS rq1_res;")
    sh(f"CREATE TABLE rq1_ret(x INT, a INT, {zdefs}) ENGINE=InnoDB;")
    sh("CREATE TABLE rq1_res(x INT, a INT, UNIQUE KEY ux(x)) ENGINE=InnoDB;")
    sh(f"LOAD DATA LOCAL INFILE '{ret}' INTO TABLE rq1_ret FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' (x,a,{zcols});")
    sh(f"LOAD DATA LOCAL INFILE '{res}' INTO TABLE rq1_res FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' (x,a);")
    return nrows

def time_update(table, xlist):
    inlist = ",".join(str(x) for x in xlist)
    sql = (f"SET @t=NOW(6); UPDATE {table} SET a=a+1 WHERE x IN ({inlist}); "
           f"SELECT TIMESTAMPDIFF(MICROSECOND,@t,NOW(6));")
    out = sh(sql)
    return int(out) / 1e6 if out.lstrip("-").isdigit() else float("nan")

def run(D, N, M=3, seed=0, reps=1):
    nrows = setup(D, N, M)
    rnd = random.Random(seed)
    out = {}
    for label, frac in (("Low", 0.1), ("Med", 0.5), ("High", 1.0)):
        k = max(1, round(frac * D))
        tr, ts = [], []
        for _ in range(reps):
            sel = rnd.sample(range(D), k)
            tr.append(time_update("rq1_ret", sel))
            ts.append(time_update("rq1_res", sel))
        t_ret, t_res = st.median(tr), st.median(ts)
        out[label] = (t_ret, t_res)
        print(f"  {label:4s} k={k:4d}  Ret={t_ret*1000:9.1f}ms  Res={t_res*1000:8.2f}ms  "
              f"ratio={t_ret/t_res:8.1f}  save={ (t_ret-t_res)*1000:9.1f}ms")
    sh("DROP TABLE IF EXISTS rq1_ret; DROP TABLE IF EXISTS rq1_res;")
    return out

if __name__ == "__main__":
    D = int(sys.argv[1]) if len(sys.argv) > 1 else 25
    N = int(sys.argv[2]) if len(sys.argv) > 2 else 100000
    reps = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    M = int(sys.argv[4]) if len(sys.argv) > 4 else 3
    import time as _t
    print(f"# pilot  D={D}  N={N}  M={M}  rep_per_x={N//D}  reps={reps}")
    t0 = _t.perf_counter()
    run(D, N, M=M, reps=reps)
    print(f"# elapsed {_t.perf_counter()-t0:.1f}s")
