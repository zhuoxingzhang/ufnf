"""End-to-end case (RQ6) on OpenFlights: the route relation, its mined FDs, and the hotness of its modes.

The data are the releases of `data/airports.dat` and `data/routes.dat` in the OpenFlights repository
(https://github.com/jpatokal/openflights), whose commit history of `data/airports.dat` is the released update
log. They are read from a local clone (OF_REPO, default ./openflights) with `git show`.

A route is named by its endpoints' descriptions, not by their codes: `ap_id`, `iata` and `icao` are left out.
An identifier in the relation would key every schema that carries it and put every FD at a key. Without the
codes, an airport is recognised by `name`, `city`, `country`, `alt`, `utc`, `dst` and `tz`, none of which
identifies it alone, and several of which repeat across airports.

The log is the difference between two consecutive releases of `data/airports.dat`, and an edit to one airport
rewrites every route through it. Nulls are dropped, so the relation is complete. FDs are mined on the window's
starting state, the state the design stores, and then checked against other releases.

The cell of the paper is `2f2_geo`, mined on the release 2f2bd0d (2011-05-27) and graded on the window up to
3acb1aa (2011-11-28):
       python of_build.py build 2f2_geo 2f2bd0d 3acb1aa geo
       python of_build.py hot 2f2_geo

usage: of_build.py versions
       of_build.py events                        per-attribute edits in every consecutive window
       of_build.py build TAG SHA0 SHA1 [MODEL]   MODEL in full|noequip|bare|nocoord|geo|src|srcgeo
       of_build.py hot TAG
"""
import collections, csv, io, json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import e2e_tane as tn

REPO = os.environ.get("OF_REPO", os.path.join(HERE, "openflights"))
AP = ["ap_id", "name", "city", "country", "iata", "icao", "lat", "lon",
      "alt", "utc", "dst", "tz", "type", "source"]
GEO = ["name", "city", "country", "lat", "lon", "alt", "utc", "dst", "tz"]
NULLS = ("\\N", "", "N/A")
# The modellings an application could plausibly keep. Equipment and airline codes are near-keys, and so
# are the coordinates, so a relation carrying them has enough minimal keys to put every rule at a key.
MODELS = {"full": (["al", "stops", "equip"], GEO, "sd"),
          "noequip": (["al", "stops"], GEO, "sd"),
          "bare": ([], GEO, "sd"),
          "nocoord": (["al", "stops", "equip"], [c for c in GEO if c not in ("lat", "lon")], "sd"),
          "geo": ([], [c for c in GEO if c not in ("lat", "lon")], "sd"),
          "src": (["al", "stops", "equip"], GEO, "s"),
          "srcgeo": ([], [c for c in GEO if c not in ("lat", "lon")], "s")}


def git(*a):
    return subprocess.run(["git", "-C", REPO] + list(a), capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout


def norm(v):
    v = v.strip()
    return None if v in NULLS else v


def airports(sha):
    out = {}
    for rec in csv.reader(io.StringIO(git("show", f"{sha}:data/airports.dat"))):
        if not rec or not rec[0].strip().lstrip("-").isdigit():
            continue
        vals = [norm(x) for x in rec] + [None] * len(AP)
        out[rec[0].strip()] = dict(zip(AP, vals[:len(AP)]))
    return out


def routes(sha):
    for rec in csv.reader(io.StringIO(git("show", f"{sha}:data/routes.dat"))):
        if len(rec) >= 9:
            yield [norm(x) for x in rec[:9]]


def versions():
    """Every commit that changed the airport dump, oldest first."""
    out = git("log", "--reverse", "--format=%h %ad", "--date=short", "--", "data/airports.dat")
    return [l.split() for l in out.splitlines() if l.strip()]


def relation(sha, model, live=None):
    """The complete route relation at `sha` under one modelling, plus which rows each airport reaches.

    `live` pins the endpoint columns. A column absent from one dump and present in another would otherwise
    change the relation's width between the state and the dump it is checked against -- `tz` is introduced
    at 225455b and does exactly this -- and a validity check has to be run on the same attributes.
    """
    rc, geo, sides = MODELS[model]
    a = airports(sha)
    if live is None:
        live = [c for c in geo if any(r.get(c) is not None for r in a.values())]
    attrs = list(rc) + [f"{s}_{c}" for s in sides for c in live]
    index, data = {}, []
    where = {s: collections.defaultdict(set) for s in sides}
    for al, _ali, _s, sid, _d, did, _cs, stops, equip in routes(sha):
        x, y = a.get(sid or ""), a.get(did or "")
        if x is None or y is None:
            continue
        end, rt = {"s": (sid, x), "d": (did, y)}, {"al": al, "stops": stops, "equip": equip}
        t = tuple([rt[c] for c in rc] + [end[s][1].get(c) for s in sides for c in live])
        if any(v is None for v in t):
            continue                                  # complete relation: a blank is not a value
        i = index.get(t)
        if i is None:
            i = index[t] = len(data)
            data.append(t)
        for s in sides:
            where[s][end[s][0]].add(i)
    return attrs, data, where, live


def cmd_versions():
    for sha, d in versions():
        print(sha, d)


def cmd_events():
    vs = versions()
    snaps = [(s, airports(s)) for s, _ in vs]
    for (s0, r0), (s1, r1) in zip(snaps, snaps[1:]):
        common = r0.keys() & r1.keys()
        per = collections.Counter()
        for k in common:
            for c in GEO:
                if r0[k].get(c) != r1[k].get(c):
                    per[c] += 1
        if per:
            print(f"{s0}->{s1}  {len(common):,d} airports in both   " +
                  "  ".join(f"{c} {n:,d}" for c, n in per.most_common()), flush=True)


def cmd_build(tag, s0, s1, model="full"):
    t = time.time()
    attrs, data, where, live = relation(s0, model)
    print(f"{tag}: model {model}, {len(attrs)} attrs, {len(data):,d} distinct complete routes at {s0}",
          flush=True)
    fds, stats = tn.mine([data], len(attrs), verbose=True)
    out = os.path.join(HERE, f"fds_{tag}.json")
    tn.write_json(out, len(attrs), fds, attrs)
    print(f"\n{len(fds)} minimal FDs at {s0} -> {os.path.basename(out)} ({time.time() - t:.0f}s)",
          flush=True)
    # a dependency that holds only in the state it was mined on is a coincidence: check the others
    vs = [v for v, _ in versions()]
    checks = [v for v in (s1, vs[0], vs[len(vs) // 2], vs[-1]) if v != s0]
    surv = {}
    for v in checks:
        try:
            _, d2, _, _ = relation(v, model, live)
        except Exception:
            continue
        if not d2:
            continue
        ver = tn.Versions([d2], len(attrs))
        surv[v] = sum(1 for X, a in fds if ver.count(X | (1 << a)) == ver.count(X))
        print(f"  holds at {v}: {surv[v]} of {len(fds)} ({100 * surv[v] / len(fds):.0f}%), "
              f"{len(d2):,d} rows", flush=True)
    json.dump({"tag": tag, "model": model, "sha0": s0, "sha1": s1, "attrs": attrs, "live": live,
               "rows": len(data), "survival": surv},
              open(os.path.join(HERE, f"meta_{tag}.json"), "w"), indent=1)


def cmd_hot(tag):
    """Hotness per update mode X -> A, graded 1..10 from the window's own edits.

    An airport edit rewrites every route through that airport, so a mode's exercise count is the number of
    rows the window rewrites through it. A mode is counted only when its determinant is untouched by the
    same edit: an update that also moves the determinant is a different statement against a different
    group. Modes the window never exercises stay at the cold floor.
    """
    meta = json.load(open(os.path.join(HERE, f"meta_{tag}.json")))
    attrs, model, s0, s1, live = meta["attrs"], meta["model"], meta["sha0"], meta["sha1"], meta["live"]
    _, data, where, _ = relation(s0, model)
    a0, a1 = airports(s0), airports(s1)
    sides = MODELS[model][2]
    ix = {a: i for i, a in enumerate(attrs)}
    touch = collections.defaultdict(set)              # row -> the attribute positions the window moves
    for k in a0.keys() & a1.keys():
        moved = [c for c in live if a0[k].get(c) != a1[k].get(c)]
        if not moved:
            continue
        for s in sides:
            cols = [ix[f"{s}_{c}"] for c in moved if f"{s}_{c}" in ix]
            for i in where[s].get(k, ()):
                touch[i].update(cols)
    fd = json.load(open(os.path.join(HERE, f"fds_{tag}.json"), encoding="utf-8"))
    per, modes = collections.Counter(), collections.Counter()
    for cols in touch.values():
        for c in cols:
            per[c] += 1
        for f in fd["fds"]:
            lhs = frozenset(f["lhs"])
            if lhs & cols:
                continue
            for r in f["rhs"]:
                if r in cols:
                    modes[(lhs, r)] += 1
    print(f"{tag}: {s0}->{s1}, {len(touch):,d} of {len(data):,d} rows rewritten, "
          f"{sum(per.values()):,d} attribute rewrites, {len(modes)} modes exercised")
    print("\nper attribute (rows rewritten):")
    for c, n in per.most_common():
        print(f"  {attrs[c]:<14}{n:9d}")
    top = max(modes.values()) if modes else 1
    out = []
    for f in fd["fds"]:
        lhs = frozenset(f["lhs"])
        for r in f["rhs"]:
            n = modes.get((lhs, r), 0)
            out.append([",".join(attrs[x] for x in sorted(lhs)), attrs[r], n,
                        1 + min(9, int(9 * n / top)) if n else 1])
    out.sort(key=lambda r: -r[2])
    print("\nhottest modes:")
    for r in out[:12]:
        print(f"  lv{r[3]:3d} n={r[2]:8d}  {r[0]} -> {r[1]}")
    p = os.path.join(HERE, f"hot_{tag}.json")
    json.dump({"tag": tag, "names": attrs, "hot_modes": out}, open(p, "w"), indent=1)
    print(f"\n-> {os.path.basename(p)}")


def main():
    c = sys.argv[1] if len(sys.argv) > 1 else "versions"
    if c == "versions":
        cmd_versions()
    elif c == "events":
        cmd_events()
    elif c == "build":
        cmd_build(*sys.argv[2:6])
    elif c == "hot":
        cmd_hot(sys.argv[2])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
