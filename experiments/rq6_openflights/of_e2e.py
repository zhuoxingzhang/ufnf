"""The designs of the RQ6 replay and their tables in MySQL.

Every algorithm returns one design per cell: `baselines.synthesize` with the FDs mined on the opening release and
the hotness map graded on the mining window.

`build` loads every fragment of every design as one table holding the distinct projection of the route relation
at the opening release, indexed on one of the fragment's minimal keys and without constraints. The index is not
declared UNIQUE, since a release applied one statement at a time passes through states that violate a key it
satisfies at the end. `of_e2e_trigger.py` copies these tables into constrained variants and replays the updates.

usage: of_e2e.py designs TAG     the design of every algorithm, its fragments and its 3NF-Hotness (offline)
       of_e2e.py build TAG       load the designs into OF_E2E_DB (default of_e2e) and their TSVs into OF_E2E_DIR
       of_e2e.py drop            drop the scratch schema

MySQL is reached through MYSQL_BIN (default `mysql`), MYSQL_USER (default root) and MYSQL_PWD.
"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import baselines as bl
import of_build as ob

MODES = tuple(bl.MODES)
MYSQL = os.environ.get("MYSQL_BIN", "mysql")
USER = os.environ.get("MYSQL_USER", "root")
DB = os.environ.get("OF_E2E_DB", "of_e2e")
# the loaded TSVs and the generated SQL
SCRATCH = os.environ.get("OF_E2E_DIR", os.path.join(HERE, "scratch"))


def sh(sql, db=DB, infile=False):
    """One mysql invocation. The password comes from MYSQL_PWD in the environment, never on the line."""
    cmd = [MYSQL] + (["--local-infile=1"] if infile else []) + ["-u", USER, "-N"]
    if db:
        cmd += ["-D", db]
    for attempt in (1, 2, 3):
        r = subprocess.run(cmd + ["-e", sql], capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
        if r.returncode:
            raise RuntimeError((r.stderr or "").strip()[-400:])
        if r.stdout.strip() or not sql.lstrip().upper().startswith("SELECT"):
            return r.stdout
    raise RuntimeError(f"three empty results for: {sql[:160]}")


def run_file(path, db=DB):
    with open(path, encoding="utf-8") as fh:
        r = subprocess.run([MYSQL, "--local-infile=1", "-u", USER, "-N", "-D", db],
                           stdin=fh, capture_output=True, text=True, encoding="utf-8",
                           errors="replace")
    if r.returncode:
        raise RuntimeError((r.stderr or "").strip()[-400:])
    return r.stdout


def q(v):
    """A string literal for MySQL: backslash and quote escaped, nothing else touched."""
    return "'" + v.replace("\\", "\\\\").replace("'", "\\'") + "'"


def label(tag):
    """Prefix of the cell's tables."""
    return f"{tag}_stored"


def load_hot(fdfile, hotfile):
    """The mined hotness map, keyed by atomic FD, from `hot_TAG.json` (rows [lhs, rhs, count, level])."""
    d = json.load(open(hotfile, encoding="utf-8"))
    names = d.get("names") or json.load(open(fdfile, encoding="utf-8")).get("names")
    ix = {n: i for i, n in enumerate(names)} if names else None
    H = {}
    for row in d.get("hot_modes") or d.get("hot_modes_train") or []:
        lhs, rhs, lv = row[0], row[1], row[-1]
        part = [a for a in lhs.split(",") if a]       # a constant attribute has an empty determinant
        L = frozenset(ix[a] for a in part) if ix else frozenset(map(int, part))
        H[(L, frozenset({ix[rhs] if ix else int(rhs)}))] = lv
    return H


def designs(tag):
    """The design of every algorithm for the cell, and the cell's hotness map."""
    fdfile = os.path.join(HERE, f"fds_{tag}.json")
    R, sigma, keys = bl.load(fdfile)
    prep = bl.prepare(sigma)
    hot = load_hot(fdfile, os.path.join(HERE, f"hot_{tag}.json"))
    return {m: bl.synthesize(R, sigma, keys, m, hot=hot, prep=prep) for m in MODES}, hot


def cmd_designs(tag):
    D, hot = designs(tag)
    print(f"{tag}: the design of every algorithm for the stored order of the FDs")
    print(f"  {'algorithm':<10}{'fragments':>10}{'critical':>10}{'hmax':>6}{'htot':>6}")
    out = {}
    for m in MODES:
        r = bl.decomp_metrics(D[m], hot)
        out[m] = {"fragments": len(D[m]), "critical": r["crit"], "hmax": r["hmax"], "htot": r["htot"],
                  "schemata": [sorted(XA) for XA, _ in D[m]]}
        print(f"  {m:<10}{len(D[m]):>10}{r['crit']:>10}{r['hmax']:>6}{r['htot']:>6}")
    return out


def cmd_build(tag):
    os.makedirs(SCRATCH, exist_ok=True)
    meta = json.load(open(os.path.join(HERE, f"meta_{tag}.json")))
    D, _ = designs(tag)
    attrs, data, where, live = ob.relation(meta["sha0"], meta["model"])
    sides = ob.MODELS[meta["model"]][2]
    prefix = label(tag)
    # Every value the replay will write, not only the opening release's: later releases lengthen names, cities
    # and UTC offsets, and a column sized to the first release rejects them.
    width = {a: max(1, max(len(r[i]) for r in data)) for i, a in enumerate(attrs)}
    vs = [v for v, _ in ob.versions() if len(ob.airports(v)) >= 5000]
    for sha in vs[vs.index(meta["sha0"]):]:
        for rec in ob.airports(sha).values():
            for c in live:
                for sd in sides:
                    col = f"{sd}_{c}"
                    if col in width and rec.get(c) is not None:
                        width[col] = max(width[col], len(rec[c]))
    sh(f"CREATE DATABASE IF NOT EXISTS `{DB}` CHARACTER SET utf8mb4;", db=None)
    print(f"{prefix}: {len(attrs)} attrs, {len(data):,d} rows, schema `{DB}`", flush=True)
    for mode in MODES:
        tot = 0
        for j, (XA, pr) in enumerate(D[mode]):
            S = sorted(XA)
            table = f"{prefix}_{mode}_f{j}"
            cols = ", ".join(f"`{attrs[a]}` VARCHAR({width[attrs[a]]}) "
                             f"CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL" for a in S)
            ks = sorted(bl.minimal_keys(frozenset(XA), pr), key=lambda K: (len(K), sorted(K)))
            key = ", ".join(f"`{attrs[a]}`" for a in sorted(ks[0])) if ks else None
            uk = f", KEY `uk` ({key})" if key else ""
            sh(f"DROP TABLE IF EXISTS `{table}`; CREATE TABLE `{table}` ({cols}{uk}) ENGINE=InnoDB;")
            csv = os.path.join(SCRATCH, f"{table}.tsv")
            seen, n = set(), 0
            with open(csv, "w", encoding="utf-8", newline="\n") as fh:
                for r in data:
                    t = tuple(r[a] for a in S)
                    if t in seen:
                        continue
                    seen.add(t)
                    fh.write("\t".join(v.replace("\\", "\\\\").replace("\t", " ") for v in t) + "\n")
                    n += 1
            sh(f"LOAD DATA LOCAL INFILE '{csv.replace(chr(92), '/')}' INTO TABLE `{table}` "
               f"CHARACTER SET utf8mb4 FIELDS TERMINATED BY '\\t' LINES TERMINATED BY '\\n';",
               infile=True)
            tot += n
        print(f"  {mode:<10} {len(D[mode]):3d} fragments, {tot:>9,d} stored rows", flush=True)


def reload_tables(prefix, mode, D, attrs, data):
    """Restore one design's tables to the opening state, outside any timed region."""
    for j, (XA, _) in enumerate(D[mode]):
        table = f"{prefix}_{mode}_f{j}"
        csv = os.path.join(SCRATCH, f"{table}.tsv").replace("\\", "/")
        sh(f"TRUNCATE TABLE `{table}`; LOAD DATA LOCAL INFILE '{csv}' INTO TABLE `{table}` "
           f"CHARACTER SET utf8mb4 FIELDS TERMINATED BY '\\t' LINES TERMINATED BY '\\n';", infile=True)


def main():
    c = sys.argv[1] if len(sys.argv) > 1 else ""
    if c == "drop":
        sh(f"DROP DATABASE IF EXISTS `{DB}`;", db=None)
        print(f"dropped `{DB}`")
    elif c == "designs" and len(sys.argv) > 2:
        cmd_designs(sys.argv[2])
    elif c == "build" and len(sys.argv) > 2:
        cmd_build(sys.argv[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
