"""The observed log amplified by a monotone re-numbering of its hotness levels.

Levels are frequency buckets, so re-numbering them by a monotone map phi -- l^2, l^3 and 2^l of the paper's
re-numbering study, the three that raise the counts -- describes a workload in which a mode's frequency is proportional to
phi(l) rather than to l. This module builds that workload from the observed one without inventing an
update.

Design input. A cell `BASE_MAP` carries the levels phi(l) / phi(1) -- a positive rescaling of phi, which
changes no comparison between designs, chosen so that a cold mode stays at level 1, the default every
unrated mode already has.

Workload. An observed edit of attribute A of one airport is an instance of every mode X -> A whose
determinant the same edit leaves untouched (the paper's statement-to-mode rule, applied to version differences). If the hottest of
those modes has level l, the edit is issued g = phi(l) / (l * phi(1)) times: the edit itself, then
floor(g / 2) round trips back to the old value and forward again. So a mode's frequency becomes its observed
frequency times phi(l) / (l * phi(1)), proportional to its mapped level; the coldest modes keep their
observed counts; and every window still ends in the released state, which is what lets the next window
start from the next release. Each round trip is a pair of semantics-preserving updates of real values on a
real airport, and the replay issues it against every fragment, priced or not.

With --test-from=N the cell becomes BASE_MAP_oosN, a train/test split: the dependencies and the levels
come from BASE's own mining window, and windows 1..N of the replay are left out of every total, so the
design, the map's repetitions and the priced counts are all fixed before the windows they are tested on.
MAP obs is the identity: nothing repeats, which is the observed log under the same split.

With --workload=test as well (tag BASE_MAP_oosNt) the repetitions follow the test windows' own frequencies
instead of the mining window's: every mode is graded 1..10 over windows N+1.. by the rule `of_build.py hot`
applies to a mining window (`grade`), and an edit is repeated by the gain of that level. The design input
still comes from the mining window alone.

The cells of the paper:
       python of_amplify.py prepare 2f2_geo obs x3 x9 x27 --test-from=1
       python of_amplify.py prepare 2f2_geo sq exp2 cube --test-from=1 --workload=test

usage: of_amplify.py prepare BASE MAP ... [--test-from=N [--workload=test]]
                                             write meta/fds/hot for BASE_MAP[_oosN[t]] (MAP in obs | sq | cube | exp2 | x3 | x9 | x27)
       of_amplify.py report BASE MAP ...                    repeated edits and issue counts per window
"""
import collections, json, os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))

MAPS = {
    "obs": lambda l: l,
    "sq": lambda l: l ** 2,
    "cube": lambda l: l ** 3,
    "exp2": lambda l: 2 ** l,
}

# Uniform factors: every edit of a window issued this many times whatever its mode (odd, so the window still
# ends in its release), with the design levels left as mined. They scale the workload's volume, not its skew.
FACTORS = {"x3": 3, "x9": 9, "x27": 27}
MAPS.update({name: (lambda l: l) for name in FACTORS})


def gain(name, level):
    """How many times the map asks an edit of a level-`level` mode to be issued, before rounding."""
    if name in FACTORS:
        return float(FACTORS[name])
    phi = MAPS[name]
    return phi(level) / (level * phi(1))


def issues(g):
    """The edit plus floor(g / 2) round trips: always odd, so the window still ends in the released state."""
    return 1 + 2 * int(g // 2)


def base_modes(base):
    h = json.load(open(os.path.join(HERE, f"hot_{base}.json"), encoding="utf-8"))
    return [([a for a in lhs.split(",") if a], rhs, lv) for lhs, rhs, _, lv in h["hot_modes"]]


def spec(meta):
    """(map, modes with the levels that set the repetitions) if the cell amplifies its log, else None.

    The levels are the base cell's mined ones, or the test windows' own if the cell was prepared with
    --workload=test.
    """
    a = meta.get("amplify")
    return (a["map"], base_modes(a.get("workload", a["base"]))) if a else None


def edit_rounds(amp, a0, a1, live, sides):
    """{(airport, attribute): round trips} for the edits of one window that the map repeats."""
    name, modes = amp
    by_rhs = collections.defaultdict(list)
    for lhs, rhs, lv in modes:
        by_rhs[rhs].append((set(lhs), lv))
    out = {}
    for k in a0.keys() & a1.keys():
        moved = [c for c in live if a0[k].get(c) != a1[k].get(c)]
        for c in moved:
            g = float(FACTORS.get(name, 1))
            for s in sides:
                touched = {f"{s}_{x}" for x in moved}
                for lhs, lv in by_rhs.get(f"{s}_{c}", ()):
                    if not lhs & touched:
                        g = max(g, gain(name, lv))
            t = int(g // 2)
            if t:
                out[(k, c)] = t
    return out


def bands(a0, a1, rounds):
    """[(repetitions, snapshot, airports)]: the window's end state with one band of repeated edits reverted.

    An edit with t round trips belongs to every band up to t, so band i reverts the edits with t >= t_i and
    is issued t_i - t_(i-1) times, each time as a revert followed by a restore. `airports` are the ones the
    band touches, so a caller need not scan the whole dump to find them.
    """
    out, prev = [], 0
    for t in sorted(set(rounds.values())):
        b, keys = dict(a1), set()
        for (k, c), tk in rounds.items():
            if tk >= t:
                if b[k] is a1[k]:
                    b[k] = dict(a1[k])
                b[k][c] = a0[k].get(c)
                keys.add(k)
        out.append((t - prev, b, sorted(keys)))
        prev = t
    return out


def grade(base, test_from):
    """hot_BASE_testN.json: every mode of BASE graded 1..10 over the replayed windows after the first N.

    The rule is `of_build.py hot`'s, summed over the windows: a mode's count is the number of rows the windows
    rewrite through it, an edit counting for X -> A only if it leaves X untouched, and the busiest mode is 10.
    """
    import of_build as ob
    meta = json.load(open(os.path.join(HERE, f"meta_{base}.json")))
    attrs, live, sides = meta["attrs"], meta["live"], ob.MODELS[meta["model"]][2]
    where = ob.relation(meta["sha0"], meta["model"])[2]
    ix = {a: i for i, a in enumerate(attrs)}
    fds = json.load(open(os.path.join(HERE, f"fds_{base}.json"), encoding="utf-8"))["fds"]
    vs = [v for v, _ in ob.versions() if len(ob.airports(v)) >= 5000]
    shas = vs[vs.index(meta["sha0"]):]
    modes = collections.Counter()
    for w in range(test_from, len(shas) - 1):
        a0, a1 = ob.airports(shas[w]), ob.airports(shas[w + 1])
        touch = collections.defaultdict(set)
        for k in a0.keys() & a1.keys():
            moved = [c for c in live if a0[k].get(c) != a1[k].get(c)]
            if not moved:
                continue
            for s in sides:
                cols = [ix[f"{s}_{c}"] for c in moved if f"{s}_{c}" in ix]
                for i in where[s].get(k, ()):
                    touch[i].update(cols)
        for cols in touch.values():
            for f in fds:
                lhs = frozenset(f["lhs"])
                if lhs & cols:
                    continue
                for r in f["rhs"]:
                    if r in cols:
                        modes[(lhs, r)] += 1
    top = max(modes.values()) if modes else 1
    out = []
    for f in fds:
        for r in f["rhs"]:
            n = modes.get((frozenset(f["lhs"]), r), 0)
            out.append([",".join(attrs[x] for x in sorted(f["lhs"])), attrs[r], n,
                        1 + min(9, int(9 * n / top)) if n else 1])
    out.sort(key=lambda r: -r[2])
    name = f"{base}_test{test_from}"
    json.dump({"tag": name, "names": attrs, "graded_over": shas[test_from:], "hot_modes": out},
              open(os.path.join(HERE, f"hot_{name}.json"), "w"), indent=1)
    print(f"{name}: windows {test_from + 1}..{len(shas) - 1} graded, levels "
          f"{dict(sorted(collections.Counter(r[-1] for r in out).items()))}; hottest: " +
          "; ".join(f"{l} -> {r} n={n} l{lv}" for l, r, n, lv in out[:8]))
    return name


def prepare(base, name, test_from=0, workload=None):
    tag = f"{base}_{name}" + (f"_oos{test_from}" if test_from else "") + ("t" if workload == "test" else "")
    meta = json.load(open(os.path.join(HERE, f"meta_{base}.json")))
    amplify = {"map": name, "base": base}
    if workload == "test":
        amplify["workload"] = grade(base, test_from)
    meta = dict(meta, tag=tag, amplify=amplify, test_from=test_from)
    json.dump(meta, open(os.path.join(HERE, f"meta_{tag}.json"), "w"), indent=1)
    shutil.copyfile(os.path.join(HERE, f"fds_{base}.json"), os.path.join(HERE, f"fds_{tag}.json"))
    h = json.load(open(os.path.join(HERE, f"hot_{base}.json"), encoding="utf-8"))
    phi = MAPS[name]
    h = dict(h, tag=tag, map=name,
             hot_modes=[[lhs, rhs, n, phi(lv) // phi(1)] for lhs, rhs, n, lv in h["hot_modes"]])
    json.dump(h, open(os.path.join(HERE, f"hot_{tag}.json"), "w"), indent=1)
    lv = collections.Counter(r[-1] for r in h["hot_modes"])
    print(f"{tag}: levels {dict(sorted(lv.items()))}")
    return tag


def report(base, name):
    import of_build as ob
    meta = json.load(open(os.path.join(HERE, f"meta_{base}.json")))
    amp = (name, base_modes(base))
    sides = ob.MODELS[meta["model"]][2]
    where = ob.relation(meta["sha0"], meta["model"])[2]
    stored = set().union(*(where[s].keys() for s in sides))   # airports the relation carries at all
    vs = [v for v, _ in ob.versions() if len(ob.airports(v)) >= 5000]
    shas = vs[vs.index(meta["sha0"]):]
    snaps = [ob.airports(s) for s in shas]
    live = meta["live"]
    tot = collections.Counter()
    print(f"{base} under {name}: gain by level " +
          ", ".join(f"l{l} x{issues(gain(name, l))}" for l in (1, 5, 9, 10)))
    for w in range(len(shas) - 1):
        r = {e: t for e, t in edit_rounds(amp, snaps[w], snaps[w + 1], live, sides).items() if e[0] in stored}
        by = collections.Counter()
        for (k, c), t in r.items():
            by[(c, 1 + 2 * t)] += 1
            tot[(c, 1 + 2 * t)] += 1
        print(f"  w{w + 1} {shas[w]}->{shas[w + 1]}: {len(r)} repeated edits " +
              ", ".join(f"{c} x{m}: {n}" for (c, m), n in sorted(by.items())))
    print("  whole history: " + ", ".join(f"{c} x{m}: {n}" for (c, m), n in sorted(tot.items())))


def main():
    cmd, base = sys.argv[1], sys.argv[2]
    names = [a for a in sys.argv[3:] if not a.startswith("--")]
    test_from = next((int(a.split("=", 1)[1]) for a in sys.argv[3:] if a.startswith("--test-from=")), 0)
    workload = next((a.split("=", 1)[1] for a in sys.argv[3:] if a.startswith("--workload=")), None)
    assert workload in (None, "test"), workload
    for name in names:
        assert name in MAPS, name
        if cmd == "prepare":
            prepare(base, name, test_from, workload)
        else:
            report(base, name)


if __name__ == "__main__":
    main()
