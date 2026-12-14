"""RQ1 redundancy-isolation: give Retained.x a NON-UNIQUE index (fast locate),
and issue a SINGLE semantic update (one X value) -> Retained touches N/D redundant
rows, Resolved touches 1. With the scan removed, the pure redundancy factor shows:
ratio ~ rows_per_x = N/D. Sweep D x N. -> rq1_redund.json"""
import os, random, json, statistics as st
from rq1_run import sh, gen_csv

SCALES = [100_000, 1_000_000, 10_000_000]
OUT = os.path.join(os.path.dirname(__file__), "rq1_redund.json")

def setup_idx(D, N, M=3):
    ret, res, _ = gen_csv(D, N, M)
    nz = M - 2
    zdefs = ", ".join(f"z{i} INT" for i in range(nz))
    zcols = ",".join(f"z{i}" for i in range(nz))
    sh("DROP TABLE IF EXISTS rq1_ret; DROP TABLE IF EXISTS rq1_res;")
    sh(f"CREATE TABLE rq1_ret(x INT, a INT, {zdefs}, KEY kx(x)) ENGINE=InnoDB;")   # non-unique index
    sh("CREATE TABLE rq1_res(x INT, a INT, UNIQUE KEY ux(x)) ENGINE=InnoDB;")
    sh(f"LOAD DATA LOCAL INFILE '{ret}' INTO TABLE rq1_ret FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' (x,a,{zcols});")
    sh(f"LOAD DATA LOCAL INFILE '{res}' INTO TABLE rq1_res FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' (x,a);")

def time_one(table, xv):
    sql = (f"SET @t=NOW(6); UPDATE {table} SET a=a+1 WHERE x={xv}; "
           f"SELECT TIMESTAMPDIFF(MICROSECOND,@t,NOW(6));")
    o = sh(sql)
    return int(o) / 1e6 if o.lstrip("-").isdigit() else float("nan")

def run_redund(D, N, reps=5, seed=0):
    setup_idx(D, N)
    rnd = random.Random(seed)
    tr, ts = [], []
    for _ in range(reps):
        xv = rnd.randrange(D)
        tr.append(time_one("rq1_ret", xv))
        ts.append(time_one("rq1_res", xv))
    sh("DROP TABLE IF EXISTS rq1_ret; DROP TABLE IF EXISTS rq1_res;")
    return st.median(tr), st.median(ts)

def main():
    res = []
    for D in [16, 64, 256, 1024]:
        for N in SCALES:
            tr, ts = run_redund(D, N, reps=5, seed=D)
            r = {"D": D, "N": N, "rows_per_x": N // D, "t_ret": tr, "t_res": ts, "ratio": tr / ts}
            res.append(r)
            json.dump(res, open(OUT, "w"))
            print(f"D={D:4d} N={N:9d} rows/x={N//D:7d}  Ret={tr*1000:8.1f}ms  Res={ts*1000:6.2f}ms  ratio={tr/ts:7.0f}", flush=True)
    print("# DONE", flush=True)

if __name__ == "__main__":
    main()
