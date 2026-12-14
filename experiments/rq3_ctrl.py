"""RQ3 (operational efficacy), controlled-redundancy instantiation.

The end-to-end counterpart of RQ2. Each algorithm's decomposition is instantiated with
a CONTROLLED redundancy factor r on its non-key FDs: every critical subschema is a
physical table in which each non-key-FD left-hand-side value recurs r times, so firing an
update MODE X->A that a decomposition leaves as a non-key FD rewrites r redundant tuples,
whereas a mode enforced by a key rewrites one. The workload is a stream of update modes,
each atomic FD X->A drawn in proportion to its hotness (bound to the MODE, not to the RHS
attribute -- two FDs with the same RHS may differ). All algorithms face the SAME r and the
SAME workload; they differ only in which hot modes their decomposition leaves in redundant
positions. UFNF minimizes the max 3NF-Hotness (RQ2); RQ3 asks whether that yields the lowest
end-to-end workload cost, and how the gain scales with redundancy r and skew p. This isolates
the decomposition effect on every dataset (unlike a single shared synthetic relation, which
degenerates on the dense mined FD sets), directly bridging RQ1's redundancy knob and RQ2's
structure.

Metrics: tuples touched (deterministic write amplification) and in-server wall-clock time on
a canonical redundancy table T(g,u,pl): WHERE g=v rewrites r rows (redundant), WHERE u=w one.
-> rq3.json
"""
import os, sys, random, json, statistics as st, subprocess
from collections import Counter
import baselines as b
from rq1_run import sh, MYSQL, SCRATCH

ALGOS = ["synthesis", "bccover", "conf", "iconf", "ufnf"]
DATASETS = ["abalone", "ncvoter", "weather", "hepatitis"]
T = "rq3_t"


def sh_script(sql):
    r = subprocess.run([MYSQL, "-u", "root", "freeman", "-N"],
                       input=sql, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write("SQL ERR: " + r.stderr[:300] + "\n")
    return r.stdout.strip()


def build_table(N, r):
    """T(g,u,pl): N rows, g=u//r so every g value recurs exactly r times (redundancy r);
    u unique. Index g and u. WHERE g=v rewrites r rows; WHERE u=w rewrites one."""
    path = os.path.join(SCRATCH, "rq3_t.csv")
    with open(path, "w", newline="") as fh:
        for u in range(N):
            fh.write(f"{u // r},{u}\n")
    sh(f"DROP TABLE IF EXISTS `{T}`;")
    sh(f"CREATE TABLE `{T}`(g BIGINT, u BIGINT, pl BIGINT NOT NULL DEFAULT 0, "
       f"KEY kg(g), KEY ku(u)) ENGINE=InnoDB;")
    sh(f"LOAD DATA LOCAL INFILE '{path.replace(chr(92), '/')}' INTO TABLE `{T}` "
       f"FIELDS TERMINATED BY ',' LINES TERMINATED BY '\\n' (g,u);")
    return N // r


def occ(D):
    """Per update MODE (atomic FD X->A), keyed by the FD itself (hotness is bound to the
    mode, not to its RHS attribute): red[fd] = #subschemata where fd is a non-key FD of the
    mixed cover -- firing it there rewrites r redundant tuples; one[fd] = #subschemata where
    fd holds but is key-implied (X a superkey), so firing it rewrites a single tuple."""
    red, one = Counter(), Counter()
    for XA, proj in D:
        nk = set(b.mixed_nonkey_fds(XA, proj, b.minimal_keys(XA, proj)))
        for fd in proj:
            (red if fd in nk else one)[fd] += 1
    return red, one


def analytic_cost(red, one, freq, r):
    return sum(freq[a] * (red[a] * r + one[a]) for a in freq)


def replay(red, one, wl, ngroups, N, r, seed):
    """One timed transaction (payload bumps, warm-up first) realizing the workload: each
    mode fd issues red[fd] redundant (WHERE g=rand, r rows) + one[fd] keyed (WHERE u=rand,
    1 row) updates."""
    def stmts(salt):
        rnd = random.Random(seed + salt); out = []
        for fd in wl:
            for _ in range(red[fd]):
                out.append(f"UPDATE `{T}` SET pl=pl+1 WHERE g={rnd.randrange(ngroups)};")
            for _ in range(one[fd]):
                out.append(f"UPDATE `{T}` SET pl=pl+1 WHERE u={rnd.randrange(N)};")
        return out
    script = (["SET autocommit=0;", "SET unique_checks=0;"] + stmts(1) + ["COMMIT;",
               "SET @t=NOW(6);"] + stmts(7) + ["COMMIT;",
               "SELECT TIMESTAMPDIFF(MICROSECOND,@t,NOW(6));"])
    out = sh_script("\n".join(script))
    last = out.splitlines()[-1] if out else ""
    return int(last) / 1e6 if last.lstrip("-").isdigit() else float("nan")


def run(names=DATASETS, N=200000, rs=(1, 10, 100, 1000), ps=(0.2, 0.5, 1.0),
        nops=3000, nseeds=6, wall_rs=(1000,), wall_names=None):
    """Tuples touched (deterministic) over the full r grid; in-server wall-clock only for
    r in `wall_rs` and datasets in `wall_names` (default: all) -- the expensive corroboration."""
    wall_names = set(wall_names) if wall_names is not None else set(names)
    out = {"N": N, "nops": nops, "nseeds": nseeds, "cells": []}
    for name in names:
        R, sigma, keys = b.load(b.DATASETS[name]); prep = b.prepare(sigma)
        fds = sorted(sigma, key=lambda f: (tuple(sorted(f[0])), tuple(sorted(f[1]))))
        jobs = {}
        for p in ps:
            for seed in range(nseeds):
                hot = b.levels(sigma, p, seed)   # {fd: level}; workload draws MODES ~ hotness
                wl = random.Random(seed).choices(fds, weights=[hot[fd] for fd in fds], k=nops)
                jobs[(p, seed)] = (Counter(wl), {a: occ(b.synthesize(R, sigma, keys, a, hot=hot, prep=prep))
                                                 for a in ALGOS})
        for r in rs:
            do_wall = (r in wall_rs) and (name in wall_names) and r > 1
            ng = build_table(N, r) if do_wall else N // r
            for p in ps:
                rows = {a: [] for a in ALGOS}; times = {a: [] for a in ALGOS}
                for seed in range(nseeds):
                    freq, occs = jobs[(p, seed)]
                    wl = list(freq.elements())
                    for a in ALGOS:
                        red, one = occs[a]
                        rows[a].append(analytic_cost(red, one, freq, r))
                        if do_wall:
                            times[a].append(replay(red, one, wl, ng, N, r, seed))
                cell = {"name": name, "N": N, "r": r, "p": p,
                        "rows": {a: st.mean(rows[a]) for a in ALGOS},
                        "t": {a: st.mean(times[a]) for a in ALGOS} if do_wall else None}
                out["cells"].append(cell)
                base = st.mean([cell["rows"][a] for a in ("synthesis", "bccover", "conf", "iconf")])
                line = (f"# {name} r={r} p={p}  rows ufnf/base={cell['rows']['ufnf']/base:.3f}")
                if cell["t"]:
                    tb = st.mean([cell["t"][a] for a in ("synthesis", "bccover", "conf", "iconf")])
                    line += f"  time ufnf/base={cell['t']['ufnf']/tb:.3f} (ufnf={cell['t']['ufnf']*1000:.0f}ms)"
                print(line, flush=True)
                json.dump(out, open(os.path.join(os.path.dirname(__file__), "rq3.json"), "w"), indent=1)
        sh(f"DROP TABLE IF EXISTS `{T}`;")
    return out


if __name__ == "__main__":
    names = sys.argv[1:] or DATASETS
    run(names)
