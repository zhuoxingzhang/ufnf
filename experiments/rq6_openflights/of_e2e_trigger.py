"""The RQ6 replay: the designs of `of_e2e.py` with minimal keys declared UNIQUE and non-key FDs checked by
triggers, timing only the semantics-preserving updates of the test windows.

The designs are those of `of_e2e.designs`. The paper's
Setup enforces minimal keys by UNIQUE indices and non-key FDs by triggers; the tables of `of_e2e.py build` carry
neither. Each design can be replayed in three variants, interleaved in one session:

  plain  the tables `of_e2e.py build` loaded, without constraints, each statement naming its tuple by its full
         projection
  trig   copies in OF_E2E_TRIG_DB with the constraints below; as in the experiments of iConf, only minimal keys are
         indexed, so a non-key FD's left-hand side is not (the variant RQ6 reports)
  trigx  the same, with an index on that left-hand side (OF_E2E_TRIGX_DB)

What is declared. The keys and non-key FDs are the design's, mined on the opening dump, and later releases
violate many of them (two Rio Grande airports, in Argentina and Brazil, share name, city, DST and UTC). An offline
pass over the windows, their repeated edits included, keeps the minimal keys that no statement and no window end
violates, and the non-key FDs that no statement and no window end violates and whose refreshes rewrite whole
groups; only those are declared. Every fragment of these designs carries at most one non-key FD X -> A. Its check
is the trigger of iConf's experiments: after a row is inserted, or updated to a new X, a
row of the fragment with that X and another A rejects the statement. A refresh of A cannot be checked that way:
MySQL has row-level triggers only, and the first rewritten row of a group sees the rest of the group still holding
the old value. So A is refreshed through G(X, A), PRIMARY KEY (X), whose AFTER UPDATE trigger rewrites the group,
and a row whose A changes under the same X must agree with G. The replay admits a new group to G before a
statement moves a tuple into it.

What is recorded. The semantics-preserving updates of the test windows through a declared constraint of the
fragment, where `cols` are the attributes the airport's edits change in that difference:
  fd   A of the declared non-key FD X -> A, with X untouched; issued in trig and trigx as one UPDATE of G per group
  key  an attribute outside a declared minimal key K, with K untouched; issued as UPDATE ... WHERE K = k. An
       attribute of K itself would make the update trivial, so it is not a key-based update
Every other statement, and every statement of the mining windows, is issued untimed to keep the state; an
admission to G is charged to the statement it precedes. plain issues its full-projection statements under the same
classes.

Amplified logs. A cell prepared by `of_amplify.py` adds bands of repeated edits to each window, each a revert and
a restore (`of_amplify.bands`). A band leaves every fragment holding what it held before, so a fragment with no
recorded statement in a band skips it, and every recorded statement is issued. G is the one piece of state a band need not restore, since an admission outlives the tuples
that caused it; a band is therefore simulated twice, as its first issue and as the issue every later repetition
repeats, and the second must leave G where the first did.

How it is timed. Execution only, in the server: a timer around every run of consecutive recorded statements of one
class. Each variant's statements for each design are cut into slices of at most 400, one transaction each, issued
round-robin over variants and designs. Every fragment of every variant is verified by row count and CRC at the end
of every window, and every declared FD by a join against G.

usage: of_e2e_trigger.py TAG [WINDOWS] [plan | dry] [plain] [trig] [trigx]
       plan  the declared constraints (offline); dry  also generates every statement and counts the classes
       otherwise rebuilds the constrained tables, reloads the plain ones, runs the named variants (default all
       three) and writes e2e_trigger_TAG.json; `of_e2e.py build TAG` must have loaded the cell first. The buffer
       pool is raised to 1 GB for the run and restored to 128 MB afterwards (SET GLOBAL, so the MySQL user needs
       that privilege)

RQ6 replays the variant trig of the seven cells, and the observed cell twice more (rename its results to
e2e_trigger_2f2_geo_obs_oos1_run2.json and _run3.json); `of_rq6_figure.py` reads them.
"""
import itertools, json, math, os, sys, time, zlib
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import baselines as bl
import of_amplify as oa
import of_build as ob
import of_e2e as oe
NL = chr(10)
MARK = chr(0)                    # stands for the schema of a constrained variant in its statements
RECORDED = ("fd", "key")
POOL, DEFAULT_POOL = 1073741824, 134217728
SCHEMA = {"plain": oe.DB, "trig": os.environ.get("OF_E2E_TRIG_DB", "of_e2e_trig"),
          "trigx": os.environ.get("OF_E2E_TRIGX_DB", "of_e2e_trigx")}


def pred(S, t, attrs, P=None):
    return " AND ".join(f"`{attrs[S[p]]}` = {oe.q(t[p])}" for p in (range(len(S)) if P is None else P))


class Frag:
    """One fragment's stored tuples, minimal keys, non-key FD and G, advanced statement by statement.

    Offline (`strict` off) it notes which keys and whether the FD the replay violates. Strict, a violation of a
    declared constraint is an error, since the server would reject the statement."""

    def __init__(self, table, XA, pr, data, strict=False, ukeys=None, efd=None):
        self.table, self.strict = table, strict
        self.S = sorted(XA)
        self.pos = {a: i for i, a in enumerate(self.S)}
        ks = sorted(bl.minimal_keys(frozenset(XA), pr), key=lambda K: (len(K), sorted(K)))
        self.keys = [tuple(self.pos[a] for a in sorted(K)) for K in ks]
        fds = [(tuple(self.pos[a] for a in sorted(X)), self.pos[next(iter(A))])
               for X, A in bl.mixed_nonkey_fds(frozenset(XA), pr, ks)]
        assert len(fds) <= 1, f"{table}: more than one non-key FD, which this replay does not handle"
        self.fd = fds[0] if fds else None
        self.ukeys = list(range(len(self.keys))) if ukeys is None else list(ukeys)
        self.efd = self.fd is not None and (efd is None or efd)
        self.sup = Counter(tuple(r[a] for a in self.S) for r in data)
        self.kc = [Counter(tuple(t[p] for p in K) for t in self.sup) for K in self.keys]
        self.grp, self.G = {}, {}
        if self.fd:
            X, a = self.fd
            for t in self.sup:
                x = tuple(t[p] for p in X)
                self.grp.setdefault(x, Counter())[t[a]] += 1
                self.G[x] = t[a]
        self.bad_keys, self.bad_fd = set(), False
        assert all(v == 1 for c in self.kc for v in c.values()), f"{table}: a minimal key is violated when built"
        assert all(len(g) == 1 for g in self.grp.values()), f"{table}: the non-key FD is violated when built"

    def classify(self, pos, cols):
        """('fd', None) or ('key', index of the key) if moving attribute `pos` is a semantics-preserving update
        through a declared constraint of the fragment, else (None, None)."""
        untouched = lambda P: bool(P) and not any(self.S[p] in cols for p in P)
        if self.efd and self.fd[1] == pos and untouched(self.fd[0]):
            return "fd", None
        for i in self.ukeys:
            if pos not in self.keys[i] and untouched(self.keys[i]):
                return "key", i
        return None, None

    def add(self, t):
        for i, K in enumerate(self.keys):
            kv = tuple(t[p] for p in K)
            self.kc[i][kv] += 1
            if self.kc[i][kv] > 1:
                assert not (self.strict and i in self.ukeys), f"{self.table}: a declared key collides"
                self.bad_keys.add(i)
        if self.fd:
            X, a = self.fd
            self.grp.setdefault(tuple(t[p] for p in X), Counter())[t[a]] += 1

    def remove(self, t):
        for i, K in enumerate(self.keys):
            kv = tuple(t[p] for p in K)
            self.kc[i][kv] -= 1
            if not self.kc[i][kv]:
                del self.kc[i][kv]
        if self.fd:
            X, a = self.fd
            x = tuple(t[p] for p in X)
            g = self.grp[x]
            g[t[a]] -= 1
            if not g[t[a]]:
                del g[t[a]]
            if not g:
                del self.grp[x]

    def fd_broken(self):
        assert not (self.strict and self.efd), f"{self.table}: the declared non-key FD is violated"
        self.bad_fd = True

    def window_end(self):
        for i, c in enumerate(self.kc):
            if any(v > 1 for v in c.values()):
                assert not (self.strict and i in self.ukeys), f"{self.table}: a declared key is violated"
                self.bad_keys.add(i)
        if any(len(g) > 1 for g in self.grp.values()):
            self.fd_broken()


def event(F, cur, rows, col, new, cols, attrs, out):
    """One attribute move on one fragment: the full-projection statements for plain and the constrained statements
    beside them, as (class, statement, table, kind). `out` None only advances the state."""
    pos = F.pos[col]
    cls, ki = F.classify(pos, cols)
    fd = F.fd if F.efd else None
    moved = Counter(tuple(cur[i][a] for a in F.S) for i in rows)
    T, GT = f"`{MARK}`.`{F.table}`", f"`{MARK}`.`g_{F.table}`"
    groups = []

    def put(v, kind, sql):
        if out is not None:
            out[v].append((cls, sql, F.table, kind))

    for t in sorted(moved):
        t2 = t[:pos] + (new,) + t[pos + 1:]
        if t2 == t:
            continue
        assert moved[t] <= F.sup[t], f"{F.table}: the support of a stored tuple was undercounted"
        whole, held = moved[t] == F.sup[t], F.sup[t2] > 0
        F.sup[t] -= moved[t]
        if not F.sup[t]:
            del F.sup[t]
        F.sup[t2] += moved[t]
        kind = "delete" if whole and held else "update" if whole else None if held else "insert"
        if kind is None:
            continue
        if kind == "delete":
            put("plain", "delete", f"DELETE FROM `{F.table}` WHERE {pred(F.S, t, attrs)}")
        elif kind == "update":
            put("plain", "update", f"UPDATE `{F.table}` SET `{attrs[col]}` = {oe.q(new)} WHERE {pred(F.S, t, attrs)}")
        else:
            put("plain", "insert", f"INSERT INTO `{F.table}` ({', '.join(f'`{attrs[a]}`' for a in F.S)}) "
                                   f"VALUES ({', '.join(oe.q(v) for v in t2)})")
        if fd is not None and fd[1] == pos:
            if kind != "update":                   # a merge or split of A cannot move through G
                F.fd_broken()
            else:
                x = tuple(t[p] for p in fd[0])
                if x not in groups:
                    assert not F.strict or F.G.get(x) == t[fd[1]], f"{F.table}: G disagrees with a stored group"
                    groups.append(x)
                    put("trig", "g_update", f"UPDATE {GT} SET `{attrs[col]}` = {oe.q(new)} WHERE {pred(F.S, t, attrs, fd[0])}")
                F.remove(t)
                F.add(t2)
                continue
        if fd is not None and kind != "delete" and (kind == "insert" or pos in fd[0]):
            X, a = fd
            x2, v2 = tuple(t2[p] for p in X), t2[a]
            g = F.grp.get(x2)
            if g:
                if set(g) != {v2}:
                    F.fd_broken()
                elif F.strict:
                    assert F.G.get(x2) == v2, f"{F.table}: G disagrees with a stored group"
            elif F.G.get(x2) != v2:
                if x2 in F.G:                      # an empty group whose value G still holds
                    put("trig", "g_reset", f"DELETE FROM {GT} WHERE {pred(F.S, t2, attrs, X)}")
                put("trig", "g_admit", f"INSERT INTO {GT} ({', '.join(f'`{attrs[F.S[p]]}`' for p in X)}, "
                                       f"`{attrs[F.S[a]]}`) VALUES ({', '.join(oe.q(v) for v in x2)}, {oe.q(v2)})")
                F.G[x2] = v2
        if cls == "key" and out is not None:
            assert kind == "update", f"{F.table}: a key-based update that is not a single-row update"
            put("trig", "key_update", f"UPDATE {T} SET `{attrs[col]}` = {oe.q(new)} WHERE {pred(F.S, t, attrs, F.keys[ki])}")
        elif kind == "delete":
            put("trig", "delete", f"DELETE FROM {T} WHERE {pred(F.S, t, attrs)}")
        elif kind == "update":
            put("trig", "update", f"UPDATE {T} SET `{attrs[col]}` = {oe.q(new)} WHERE {pred(F.S, t, attrs)}")
        else:
            put("trig", "insert", f"INSERT INTO {T} ({', '.join(f'`{attrs[a]}`' for a in F.S)}) "
                                  f"VALUES ({', '.join(oe.q(v) for v in t2)})")
        if kind != "insert":
            F.remove(t)
        if kind != "delete":
            F.add(t2)
    for x in groups:
        if set(F.grp.get(x, {})) != {new}:        # the G update would rewrite tuples this edit leaves alone
            F.fd_broken()
        F.G[x] = new


def diff(frags, cur, ix, where, live, sides, b0, b1, keys, attrs, out):
    """One difference over the airports `keys`, airport by airport and attribute by attribute; every design's state
    carries forward in `frags` and `cur`. `out` collects the statements per design, or is None."""
    for k in keys:
        changed = [c for c in live if b0[k].get(c) != b1[k].get(c)]
        cols = {ix[f"{s}_{c}"] for s in sides for c in changed if f"{s}_{c}" in ix}
        for c in changed:
            new = b1[k].get(c)
            for s in sides:
                col = ix.get(f"{s}_{c}")
                rows = where[s].get(k, ()) if col is not None else ()
                if not rows:
                    continue
                for m, fl in frags.items():
                    for F in fl:
                        if col in F.pos:
                            event(F, cur, rows, col, new, cols, attrs, out[m] if out is not None else None)
                for i in rows:
                    cur[i][col] = new


def window(frags, cur, ix, where, live, sides, a0, a1, rounds, attrs, emit):
    """One window: its own difference, then every band of repeated edits. Returns [(statements per design and
    variant, repetitions)] when `emit`; see the module docstring for which fragments a band is issued to."""
    fresh_out = lambda: {m: {"plain": [], "trig": []} for m in frags}
    segs = []
    out = fresh_out() if emit else None
    diff(frags, cur, ix, where, live, sides, a0, a1, sorted(a0.keys() & a1.keys()), attrs, out)
    if emit:
        segs.append((out, 1))
    for reps, b, keys in oa.bands(a0, a1, rounds):
        if not emit:
            diff(frags, cur, ix, where, live, sides, a1, b, keys, attrs, None)
            diff(frags, cur, ix, where, live, sides, b, a1, keys, attrs, None)
            continue
        g0 = {F.table: dict(F.G) for fl in frags.values() for F in fl}
        runs = []
        for _ in range(min(reps, 2)):
            o = fresh_out()
            diff(frags, cur, ix, where, live, sides, a1, b, keys, attrs, o)
            diff(frags, cur, ix, where, live, sides, b, a1, keys, attrs, o)
            runs.append((o, {F.table: dict(F.G) for fl in frags.values() for F in fl}))
        hot = {x[2] for o, _ in runs for m in o for x in o[m]["trig"] if x[0] in RECORDED}
        for fl in frags.values():
            for F in fl:
                if F.table not in hot:
                    F.G = g0[F.table]
                elif len(runs) == 2:
                    assert runs[1][1][F.table] == runs[0][1][F.table], f"{F.table}: G does not settle across repetitions"
        keep = lambda o: {m: {v: [x for x in o[m][v] if x[2] in hot] for v in o[m]} for m in o}
        segs.append((keep(runs[0][0]), 1))
        if reps > 1:
            segs.append((keep(runs[1][0]), reps - 1))
    for fl in frags.values():
        for F in fl:
            assert set(F.sup) == {tuple(r[a] for a in F.S) for r in cur}, f"{F.table}: drifted from the projection"
            F.window_end()
    return segs


def stream(segs, v, m):
    """(number of statements, generator of (class, statement), counts per class and kind) of one variant's
    statements for one design, repetitions included."""
    src = "plain" if v == "plain" else "trig"
    size = sum(len(o[m][src]) * n for o, n in segs)
    counts = Counter()
    for o, n in segs:
        for x in o[m][src]:
            counts[x[0] or "other", x[3]] += n
    return size, ((x[0], x[1]) for o, n in segs for _ in range(n) for x in o[m][src]), counts


def interleave(fh, streams, sizes, order, timed, batch=400):
    live = [s for s in order if sizes[s]]
    rounds = max([math.ceil(sizes[s] / batch) for s in live] or [0])
    left = dict(sizes)
    for r in range(rounds):
        for s in live:
            k = math.ceil(left[s] / (rounds - r))
            if not k:
                continue
            left[s] -= k
            v, m = s
            fh.write("START TRANSACTION;" + NL)
            for cls, run in itertools.groupby(itertools.islice(streams[s], k), key=lambda z: z[0]):
                body = "".join(x.replace(MARK, SCHEMA[v]) + ";" + NL for _, x in run)
                if timed and cls in RECORDED:
                    body = (f"SET @p := NOW(6);{NL}{body}"
                            f"SET @x_{v}_{m}_{cls} := @x_{v}_{m}_{cls} + TIMESTAMPDIFF(MICROSECOND, @p, NOW(6));{NL}")
                fh.write(body)
            fh.write("COMMIT;" + NL)
    assert not any(left.values()) and all(next(streams[s], None) is None for s in order)


def query(sql):
    path = os.path.join(oe.SCRATCH, "trigger_query.sql")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(sql)
    return [l for l in oe.run_file(path).splitlines() if l.strip()]


def verify(frags, attrs, variants):
    """Row count and CRC of every fragment in every variant, and in a constrained one every row against G."""
    want, sel = {}, {v: [] for v in variants}
    for fl in frags.values():
        for F in fl:
            want[F.table] = (len(F.sup), sum(zlib.crc32(b"\x01".join(x.encode("utf-8") for x in t)) for t in F.sup))
            cols = ", ".join(f"`{attrs[a]}`" for a in F.S)
            for v in variants:
                db = SCHEMA[v]
                sel[v].append(f"SELECT '{F.table}', COUNT(*), COALESCE(SUM(CRC32(CONCAT_WS(0x01, {cols}))), 0) "
                              f"FROM `{db}`.`{F.table}`;")
                if v != "plain" and F.efd:
                    X, a = F.fd
                    on = " AND ".join(f"f.`{attrs[F.S[p]]}` = g.`{attrs[F.S[p]]}`" for p in X)
                    ac = attrs[F.S[a]]
                    sel[v].append(f"SELECT 'G {F.table}', COUNT(*), 0 FROM `{db}`.`{F.table}` f LEFT JOIN "
                                  f"`{db}`.`g_{F.table}` g ON {on} WHERE g.`{ac}` IS NULL OR g.`{ac}` <> f.`{ac}`;")
    bad = {v: [] for v in variants}
    for v in variants:
        for line in query(NL.join(sel[v]) + NL):
            name, n, crc = line.split("\t")
            if name.startswith("G "):
                if int(n):
                    bad[v].append((name, int(n)))
            elif (int(n), int(crc)) != want[name]:
                bad[v].append((name, int(n), want[name][0]))
    return bad


def build(v, frags, attrs):
    """A constrained variant: the plain tables' definitions, UNIQUE declared keys, G tables and iConf's triggers."""
    db = SCHEMA[v]
    oe.sh(f"CREATE DATABASE IF NOT EXISTS `{db}` CHARACTER SET utf8mb4;", db=None)
    for m, fl in frags.items():
        text = ["SET NAMES utf8mb4;"]
        for F in fl:
            T = F.table
            tsv = os.path.join(oe.SCRATCH, f"{T}.tsv").replace("\\", "/")
            text += [f"DROP TABLE IF EXISTS `g_{T}`;", f"DROP TABLE IF EXISTS `{T}`;",
                     f"CREATE TABLE `{T}` LIKE `{oe.DB}`.`{T}`;"]
            add = [f"ADD UNIQUE KEY `u{i}` ({', '.join(f'`{attrs[F.S[p]]}`' for p in F.keys[i])})" for i in F.ukeys]
            if F.efd and v == "trigx":
                add.append(f"ADD KEY `fx` ({', '.join(f'`{attrs[F.S[p]]}`' for p in F.fd[0])})")
            if add:
                text.append(f"ALTER TABLE `{T}` {', '.join(add)};")
            text.append(f"LOAD DATA LOCAL INFILE '{tsv}' INTO TABLE `{T}` CHARACTER SET utf8mb4 "
                        f"FIELDS TERMINATED BY '\\t' LINES TERMINATED BY '\\n';")
            if not F.efd:
                continue
            X, a = F.fd
            xc, ac = [attrs[F.S[p]] for p in X], attrs[F.S[a]]
            on = " AND ".join(f"`{c}` = NEW.`{c}`" for c in xc)
            same_x = " AND ".join(f"NEW.`{c}` <=> OLD.`{c}`" for c in xc)
            iconf = (f"IF EXISTS (SELECT * FROM `{T}` WHERE {on} AND `{ac}` <> NEW.`{ac}`) THEN "
                     f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'non-key FD violated'; END IF;")
            with_g = (f"IF NOT EXISTS (SELECT * FROM `g_{T}` WHERE {on} AND `{ac}` = NEW.`{ac}`) THEN "
                      f"SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'non-key FD disagrees with G'; END IF;")
            text += [f"CREATE TABLE `g_{T}` (PRIMARY KEY ({', '.join(f'`{c}`' for c in xc)})) ENGINE=InnoDB "
                     f"SELECT DISTINCT {', '.join(f'`{c}`' for c in xc + [ac])} FROM `{T}`;",
                     "DELIMITER //",
                     f"CREATE TRIGGER `{T}_ai` AFTER INSERT ON `{T}` FOR EACH ROW BEGIN {iconf} END//",
                     f"CREATE TRIGGER `{T}_au` AFTER UPDATE ON `{T}` FOR EACH ROW BEGIN IF NOT ({same_x}) THEN "
                     f"{iconf} ELSEIF NOT (NEW.`{ac}` <=> OLD.`{ac}`) THEN {with_g} END IF; END//",
                     f"CREATE TRIGGER `g_{T}_au` AFTER UPDATE ON `g_{T}` FOR EACH ROW BEGIN "
                     f"IF NOT (NEW.`{ac}` <=> OLD.`{ac}`) THEN UPDATE `{T}` SET `{ac}` = NEW.`{ac}` WHERE {on}; "
                     f"END IF; END//",
                     "DELIMITER ;"]
        path = os.path.join(oe.SCRATCH, f"trigger_build_{v}_{m}.sql")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(NL.join(text) + NL)
        oe.run_file(path, db=db)
        os.remove(path)
        print(f"  {v} {m}: {len(fl)} tables, {sum(len(F.ukeys) for F in fl)} UNIQUE keys, "
              f"{sum(F.efd for F in fl)} non-key FDs with G and triggers", flush=True)


def pool(size):
    """Set the buffer pool; return once the server reports that size twice, 2 s apart, with no resize running.
    A request refused while an earlier resize was still running is repeated."""
    seen = 0
    for _ in range(300):
        now = int(oe.sh("SELECT @@innodb_buffer_pool_size;", db=None).split()[0])
        status = oe.sh("SHOW STATUS LIKE 'Innodb_buffer_pool_resize_status';", db=None).split("\t", 1)[-1].strip()
        idle = not status or "Completed" in status or "did not change" in status
        if idle and now == size:
            seen += 1
            if seen == 2:
                print(f"== buffer pool {size} {time.strftime('%H:%M:%S')}", flush=True)
                return
        else:
            seen = 0
            if idle:
                oe.sh(f"SET GLOBAL innodb_buffer_pool_size = {size};", db=None)
        time.sleep(2)
    raise RuntimeError(f"buffer pool did not reach {size}: {status}")


def main():
    args = sys.argv[1:]
    variants = [v for v in SCHEMA if v in args] or list(SCHEMA)
    rest = [a for a in args if a not in SCHEMA and a not in ("plan", "dry")]
    if not rest:
        sys.exit(__doc__)
    tag0, windows = rest[0], int(rest[1]) if len(rest) > 1 else 12
    meta = json.load(open(os.path.join(HERE, f"meta_{tag0}.json")))
    tag = oe.label(tag0)
    designs, _ = oe.designs(tag0)
    attrs, data, where, live = ob.relation(meta["sha0"], meta["model"])
    sides = ob.MODELS[meta["model"]][2]
    ix = {a: i for i, a in enumerate(attrs)}
    vs = [v for v, _ in ob.versions() if len(ob.airports(v)) >= 5000]
    shas = vs[vs.index(meta["sha0"]):][:windows + 1]
    snaps = [ob.airports(s) for s in shas]
    test_from = meta.get("test_from", 0)
    amp = oa.spec(meta)
    rounds = [oa.edit_rounds(amp, snaps[w], snaps[w + 1], live, sides) if amp else {} for w in range(len(shas) - 1)]
    modes = list(oe.MODES)

    t0 = time.time()
    frags = {m: [Frag(f"{tag}_{m}_f{j}", XA, pr, data) for j, (XA, pr) in enumerate(designs[m])] for m in modes}
    cur = [list(r) for r in data]
    for w in range(len(shas) - 1):
        window(frags, cur, ix, where, live, sides, snaps[w], snaps[w + 1], rounds[w], attrs, False)
    keep = {m: [([i for i in range(len(F.keys)) if i not in F.bad_keys], F.fd is not None and not F.bad_fd)
                for F in frags[m]] for m in modes}
    declared = {m: {"minimal_keys": sum(len(F.keys) for F in frags[m]), "unique_keys": sum(len(k) for k, _ in keep[m]),
                    "nonkey_fds": sum(F.fd is not None for F in frags[m]), "declared_fds": sum(e for _, e in keep[m])}
                for m in modes}
    print(f"{tag}: {len(shas) - 1} windows, test windows {test_from + 1}-{len(shas) - 1}"
          + (f", log amplified by {amp[0]} ({sum(len(r) for r in rounds)} repeated edits)" if amp else "")
          + f", offline pass {time.time() - t0:.0f}s", flush=True)
    for m in modes:
        print(f"  {m:<10} {declared[m]}", flush=True)
    if "plan" in args:
        return

    def fresh():
        return ({m: [Frag(f"{tag}_{m}_f{j}", XA, pr, data, True, *keep[m][j]) for j, (XA, pr) in enumerate(designs[m])]
                 for m in modes}, [list(r) for r in data])

    if "dry" in args:
        frags, cur = fresh()
        tot = {(v, m): Counter() for v in ("plain", "trig") for m in modes}
        for w in range(len(shas) - 1):
            segs = window(frags, cur, ix, where, live, sides, snaps[w], snaps[w + 1], rounds[w], attrs, True)
            if w + 1 > test_from:
                for v, m in tot:
                    tot[v, m].update(stream(segs, v, m)[2])
        print(f"{NL}test windows, repetitions included: recorded statements per class and kind | statements issued")
        for m in modes:
            n = tot["trig", m]
            print(f"  {m:<10} " + ", ".join(f"{c}/{k} {x:,d}" for (c, k), x in sorted(n.items()) if c in RECORDED)
                  + f" | trig {sum(n.values()):,d}, plain {sum(tot['plain', m].values()):,d}", flush=True)
        return

    busy = int(oe.sh("SELECT COUNT(*) FROM information_schema.processlist WHERE command NOT IN ('Sleep', 'Daemon') "
                     "AND id <> CONNECTION_ID();", db=None).split()[0])
    assert busy == 0, f"{busy} other statements are running on the server"
    assert int(oe.sh("SELECT @@innodb_buffer_pool_size;", db=None).split()[0]) == DEFAULT_POOL, "unexpected pool"
    out_json = os.path.join(HERE, f"e2e_trigger_{tag0}.json")
    pool(POOL)
    rows = []
    try:
        frags, cur = fresh()
        for v in variants:
            if v != "plain":
                build(v, frags, attrs)
        if "plain" in variants:
            for m in modes:
                oe.reload_tables(tag, m, designs, attrs, data)
        bad = verify(frags, attrs, variants)
        assert not any(bad.values()), f"the tables do not hold the opening state: {bad}"
        order0 = [(v, m) for m in modes for v in variants]
        for w in range(len(shas) - 1):
            timed = w + 1 > test_from
            segs = window(frags, cur, ix, where, live, sides, snaps[w], snaps[w + 1], rounds[w], attrs, True)
            sizes, streams, counts = {}, {}, {}
            for s in order0:
                sizes[s], streams[s], counts[s] = stream(segs, *s)
            order = order0[w % len(order0):] + order0[:w % len(order0)]
            got = {}
            path = os.path.join(oe.SCRATCH, f"{tag}_trigger_w{w + 1}.sql")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("SET NAMES utf8mb4;" + NL)
                if timed:
                    fh.write("".join(f"SET @x_{v}_{m}_{c} := 0;" + NL for v, m in order0 for c in RECORDED))
                interleave(fh, streams, sizes, order, timed)
                if timed:
                    fh.write("".join(f"SELECT CONCAT('T {v} {m} {c} ', @x_{v}_{m}_{c});" + NL
                                     for v, m in order0 for c in RECORDED))
            t1 = time.time()
            for line in oe.run_file(path).splitlines():
                if line.startswith("T "):
                    _, v, m, c, us = line.split()
                    got[v, m, c] = int(us)
            os.remove(path)
            bad = verify(frags, attrs, variants)
            for v, m in order0:
                rows.append({"window": w + 1, "from": shas[w], "to": shas[w + 1], "variant": v, "mode": m,
                             "timed": timed, "exec_us": {c: got.get((v, m, c), 0) for c in RECORDED},
                             "statements": {f"{c}/{k}": x for (c, k), x in sorted(counts[v, m].items())},
                             "wrong": [list(b) for b in bad[v] if f"_{m}_f" in b[0]]})
            json.dump({"tag": tag0, "designs": "stored order of the FDs", "windows": shas, "test_from": test_from, "amplify": meta.get("amplify"),
                       "variants": variants, "schemas": {v: SCHEMA[v] for v in variants}, "declared": declared,
                       "keep": {m: [[k, e] for k, e in keep[m]] for m in modes}, "rows": rows},
                      open(out_json, "w"), indent=1)
            sp = {(v, m): sum(got.get((v, m, c), 0) for c in RECORDED) / 1e3 for v, m in order0}
            print(f"  w{w + 1} {shas[w]}->{shas[w + 1]} {sum(sizes.values()):,d} stmts {time.time() - t1:.0f}s "
                  + ("SP ms " + " | ".join(f"{m} " + "/".join(f"{sp[v, m]:.0f}" for v in variants) for m in modes)
                     if timed else "untimed")
                  + ("  ok" if not any(bad.values()) else f"  WRONG {str(bad)[:300]}"), flush=True)
            assert not any(bad.values()), "a fragment disagrees with the replay"
    finally:
        pool(DEFAULT_POOL)
    print(f"{NL}test windows: execution ms (statements) of the semantics-preserving updates, SP = fd + key")
    for v in variants:
        sp = {}
        for m in modes:
            r = [x for x in rows if x["variant"] == v and x["mode"] == m and x["timed"]]
            e = {c: sum(x["exec_us"][c] for x in r) / 1e3 for c in RECORDED}
            n = {c: sum(y for x in r for k, y in x["statements"].items() if k.split("/")[0] == c) for c in RECORDED}
            sp[m] = e["fd"] + e["key"]
            print(f"  {v:<6} {m:<10} SP {sp[m]:9.1f}  " + "  ".join(f"{c} {e[c]:9.1f} ({n[c]:,d})" for c in RECORDED))
        print(f"  {v:<6} baseline/UFNF " + ", ".join(f"{m} {sp[m] / sp['ufnf']:.2f}x" for m in modes if m != "ufnf"))
    print(f"{NL}-> {out_json}")


if __name__ == "__main__":
    main()
