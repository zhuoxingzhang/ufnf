"""Share of the observed OpenFlights updates that are semantics-preserving updates of some mined FD, per window of the RQ6 cell.
An edit of A exercises every mode X -> A whose determinant the edit leaves unchanged; the rule is applied to the mining window and to the eleven later versions.
The paper (RQ6, Appendix F) reports the events: an event is one updated attribute of one airport on one side of the route relation.
usage: rq6_share.py [TAG]   (default 2f2_geo_obs_oos1; needs the OpenFlights clone at OF_REPO)"""
import collections, json, os, sys

E2E = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, E2E)
sys.path.insert(0, os.path.dirname(E2E))
import of_build as ob

tag = sys.argv[1] if len(sys.argv) > 1 else "2f2_geo_obs_oos1"
meta = json.load(open(os.path.join(E2E, f"meta_{tag}.json")))
attrs, model, live = meta["attrs"], meta["model"], meta["live"]
test_from = meta.get("test_from", 0)
_, data, where, _ = ob.relation(meta["sha0"], model)
sides = ob.MODELS[model][2]
ix = {a: i for i, a in enumerate(attrs)}
fd = json.load(open(os.path.join(E2E, f"fds_{tag}.json"), encoding="utf-8"))
det = collections.defaultdict(list)
for f in fd["fds"]:
    for r in f["rhs"]:
        det[r].append(frozenset(f["lhs"]))
print("FDs:", len(fd["fds"]), " rows:", len(data))

vs = [v for v, _ in ob.versions() if len(ob.airports(v)) >= 5000]
shas = vs[vs.index(meta["sha0"]):]
snaps = [ob.airports(s) for s in shas]
print("versions:", len(shas), shas)

tot = collections.Counter()
for w in range(len(shas) - 1):
    a0, a1 = snaps[w], snaps[w + 1]
    c = collections.Counter()
    for k in sorted(a0.keys() & a1.keys()):
        moved = [x for x in live if a0[k].get(x) != a1[k].get(x)]
        if not moved:
            continue
        cols = {ix[f"{s}_{x}"] for s in sides for x in moved if f"{s}_{x}" in ix}
        inrel = any(where[s].get(k) for s in sides)      # the airport occurs in the route relation
        for x in moved:
            c["edits"] += 1
            c["edits_" + x] += 1
            if inrel:
                c["redits"] += 1
                c["redits_" + x] += 1
            hit = any(any(X and not (X & cols) for X in det.get(ix.get(f"{s}_{x}", -1), ()))
                      for s in sides if f"{s}_{x}" in ix)
            c["edits_cov"] += hit
            for s in sides:
                col = ix.get(f"{s}_{x}")
                n = len(where[s].get(k, ())) if col is not None else 0
                if col is None or not n:
                    continue
                c["events"] += 1
                c["events_" + x] += 1
                c["rows"] += n
                if any(X and not (X & cols) for X in det.get(col, ())):
                    c["events_cov"] += 1
                    c["rows_cov"] += n
    part = "mine" if w < test_from else "test"
    print(f"w{w:<2d} {shas[w]}..{shas[w+1]} {part}: edits {c['edits']:5d} cov {c['edits_cov']:5d} | events {c['events']:5d} "
          f"cov {c['events_cov']:5d} | rows {c['rows']:7d} cov {c['rows_cov']:7d} | renames {c['edits_name']:5d}")
    for k2, v in c.items():
        tot[(part, k2)] += v

for part in ("mine", "test"):
    g = lambda k: tot[(part, k)]
    if not g("edits"):
        continue
    print(f"\n{part}: edits {g('edits'):,d} covered {g('edits_cov'):,d} = {100*g('edits_cov')/g('edits'):.1f}%")
    print(f"{part}: events {g('events'):,d} covered {g('events_cov'):,d} = {100*g('events_cov')/g('events'):.1f}%")
    print(f"{part}: rows {g('rows'):,d} covered {g('rows_cov'):,d} = {100*g('rows_cov')/g('rows'):.1f}%")
    print(f"{part}: edits on airports of the relation {g('redits'):,d}, of which renames {g('redits_name'):,d}")
    print(f"{part}: edits by attribute:", {k[1][6:]: v for k, v in tot.items() if k[0] == part and k[1].startswith('edits_') and k[1] != 'edits_cov'})
    print(f"{part}: events by attribute:", {k[1][7:]: v for k, v in tot.items() if k[0] == part and k[1].startswith('events_') and k[1] != 'events_cov'})
