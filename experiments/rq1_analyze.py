"""RQ1 dataset picker: for each candidate dataset, list its critical non-key FDs
and measure, on the real freeman table, rows and D=distinct(LHS) -> redundancy
rows/D. Small D (high redundancy) => big Retained-vs-Resolved gap at scale."""
import sys, subprocess, os
import baselines as b

MYSQL = os.environ.get("MYSQL_BIN", "mysql")
TABLE = {"abalone": "abalone", "breast": "breast(nulluc)", "bridges": "bridges(nulluc)",
         "echo": "echo(nulluc)", "hepatitis": "hepatitis(nulluc)", "ncvoter": "ncvoter(nulluc)",
         "pdbx": "pdbx(nulluc)", "weather": "china_weather(nulluc)",
         "diabetic": "diabetic(nulluc)", "uniprot": "uniprot(nulluc)", "fd-red": "fd-red",
         "lineitem": "lineitem"}

def q(table, sql):
    out = subprocess.run([MYSQL, "-u", "root", "freeman", "-N", "-e", sql],
                         capture_output=True, text=True)
    return out.stdout.strip()

def analyze(name, cap=40):
    R, sigma, keys = b.load(b.DATASETS[name])
    prep = b.prepare(sigma)
    pool = set()
    for XA, nk in prep["nonkey"].items():
        pool |= set(nk)
    pool = list(pool)[:cap]
    table = TABLE[name]
    total = int(q(table, f"SELECT COUNT(*) FROM `{table}`;") or 0)
    rows = []
    for (lhs, rhs) in pool:
        cols = ",".join(f"`{i}`" for i in sorted(lhs))
        d = q(table, f"SELECT COUNT(DISTINCT {cols}) FROM `{table}`;")
        try:
            d = int(d)
        except ValueError:
            continue
        red = total / d if d else 0
        rows.append((d, red, sorted(lhs), sorted(rhs)[0]))
    rows.sort(key=lambda r: r[0])  # smallest D first
    print(f"\n=== {name}  (table={table}, rows={total}, |crit non-key FDs|={len(pool)}) ===")
    print(f"  {'D':>6} {'rows/D':>8}  X -> A")
    for d, red, lhs, a in rows[:8]:
        print(f"  {d:>6} {red:>8.1f}  {lhs} -> {a}")

if __name__ == "__main__":
    names = sys.argv[1:] or ["bridges", "echo", "hepatitis", "breast", "ncvoter", "abalone"]
    for n in names:
        analyze(n)
