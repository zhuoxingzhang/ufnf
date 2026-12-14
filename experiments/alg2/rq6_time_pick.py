"""The designs of RQ6_DESIGNS=time: the candidates of gated.py for every algorithm, priced by the counts of the replay
of ../rq6_openflights/of_e2e_trigger.py over the test windows.

usage: rq6_time_pick.py price TAG ...     candidates and their counts -> results/rq6_pick/price_TAG.json
       rq6_time_pick.py pick TAG ...      -> rq6_designs/designs_TAG_time.json
OF_SHUFFLES (default 40) and OF_SURVIVORS (default 16) set the orders of classadv.py.
"""
import json, os, pickle, sys, time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
EXP = os.path.dirname(HERE)
RQ6 = os.path.join(EXP, "rq6_openflights")
OUT = os.path.join(HERE, "results", "rq6_pick")
DESIGNS = os.path.join(HERE, "rq6_designs")
sys.path[:0] = [HERE, EXP, RQ6]
import baselines as bl
import alg2 as a2
import of_amplify as oa
import of_build as ob
import of_e2e as oe
import of_e2e_trigger as ot
from gated import gated_classes, ufnf_class

BASES = ["synthesis", "bccover", "conf", "iconf"]
FEATURES = ("n_fd", "rows_fd", "fd_scan", "n_key", "n_admit")


def cell(tag, windows=12):
    meta = json.load(open(os.path.join(RQ6, f"meta_{tag}.json")))
    attrs, data, where, live = ob.relation(meta["sha0"], meta["model"])
    sides = ob.MODELS[meta["model"]][2]
    vs = [v for v, _ in ob.versions() if len(ob.airports(v)) >= 5000]
    shas = vs[vs.index(meta["sha0"]):][:windows + 1]
    snaps = [ob.airports(s) for s in shas]
    amp = oa.spec(meta)
    rounds = [oa.edit_rounds(amp, snaps[w], snaps[w + 1], live, sides) if amp else {} for w in range(len(shas) - 1)]
    return meta, attrs, data, where, live, sides, snaps, rounds, meta.get("test_from", 0)


def price_fragments(tag, frags):
    """{XA: Counter((variant, class, kind)) over the test windows, or None if the replay cannot hold XA}."""
    meta, attrs, data, where, live, sides, snaps, rounds, test_from = cell(tag)
    ix = {a: i for i, a in enumerate(attrs)}
    names, out = {}, {}
    ok = []
    for j, (XA, pr) in enumerate(frags):
        try:
            ot.Frag(f"F{j}", XA, pr, data)
            ok.append((j, XA, pr))
            names[f"F{j}"] = XA
        except AssertionError:
            out[XA] = None
    F0 = {"all": [ot.Frag(f"F{j}", XA, pr, data) for j, XA, pr in ok]}
    cur = [list(r) for r in data]
    for w in range(len(snaps) - 1):
        ot.window(F0, cur, ix, where, live, sides, snaps[w], snaps[w + 1], rounds[w], attrs, False)
    keep = [([i for i in range(len(F.keys)) if i not in F.bad_keys], F.fd is not None and not F.bad_fd) for F in F0["all"]]
    F1 = {"all": [ot.Frag(f"F{j}", XA, pr, data, True, *keep[k]) for k, (j, XA, pr) in enumerate(ok)]}
    cur = [list(r) for r in data]
    cnt = {t: Counter() for t in names}
    for w in range(len(snaps) - 1):
        segs = ot.window(F1, cur, ix, where, live, sides, snaps[w], snaps[w + 1], rounds[w], attrs, True)
        if w + 1 > test_from:
            for o, n in segs:
                for v in ("plain", "trig"):
                    for x in o["all"][v]:
                        cnt[x[2]][v, x[0] or "other", x[3]] += n
    size = {F.table: len(F.sup) for F in F1["all"]}
    for t, XA in names.items():
        cnt[t]["size", "", ""] = size[t]
        out[XA] = cnt[t]
    return out


def features(D, fp):
    f = Counter()
    for XA, _ in D:
        c = fp[frozenset(XA)]
        if c is None:
            return None
        f["n_fd"] += c["trig", "fd", "g_update"]
        f["fd_scan"] += c["trig", "fd", "g_update"] * c["size", "", ""]
        f["rows_fd"] += sum(n for (v, k, _), n in c.items() if v == "plain" and k == "fd")
        f["n_key"] += c["trig", "key", "key_update"]
        f["n_admit"] += c["trig", "key", "g_admit"]
    return {k: f[k] for k in FEATURES}


def load_designs(path):
    d = json.load(open(path))
    return {m: [(frozenset(XA), [(frozenset(X), frozenset(A)) for X, A in pr]) for XA, pr in v] for m, v in d.items()}


def dump_designs(D, path):
    json.dump({m: [[sorted(XA), [[sorted(X), sorted(A)] for X, A in pr]] for XA, pr in d] for m, d in D.items()},
              open(path, "w"), separators=(",", ":"))


def cmd_price(tag):
    t0 = time.time()
    sh, sv = int(os.environ.get("OF_SHUFFLES", 40)), int(os.environ.get("OF_SURVIVORS", 16))
    fdfile = os.path.join(RQ6, f"fds_{tag}.json")
    R, sigma, keys = bl.load(fdfile)
    prep = bl.prepare(sigma)
    hot = oe.load_hot(fdfile, os.path.join(RQ6, f"hot_{tag}.json"))
    p = os.path.join(DESIGNS, f"designs_{tag}_history.json")
    hist = load_designs(p) if os.path.exists(p) else {}
    extra = {m: [("history", hist[m])] for m in BASES if m in hist}
    cls = gated_classes(R, sigma, keys, hot, prep, BASES, extra, sh, sv, rule="no_worse")
    cls["ufnf"] = ufnf_class(R, sigma, keys, hot, prep, None, sh, sv)
    frags = {}
    for m in cls:
        for _, _, D in cls[m]:
            frags.update({frozenset(XA): pr for XA, pr in D})
    print(f"{tag}: " + ", ".join(f"{m} {len(cls[m])}" for m in cls) + f" candidates, {len(frags)} distinct fragments "
          f"({time.time() - t0:.0f}s)", flush=True)
    fp = price_fragments(tag, list(frags.items()))
    print(f"{tag}: fragments priced, {sum(v is None for v in fp.values())} not replayable ({time.time() - t0:.0f}s)",
          flush=True)
    res = {"tag": tag, "shuffles": sh, "survivors": sv, "candidates": {}}
    for m in cls:
        res["candidates"][m] = [{"order": n, "hmax": r["hmax"], "htot": r["htot"], "schemata": len(D),
                                 "features": features(D, fp)} for n, r, D in cls[m]]
    os.makedirs(OUT, exist_ok=True)
    json.dump(res, open(os.path.join(OUT, f"price_{tag}.json"), "w"), indent=1)
    pickle.dump({m: [(n, D) for n, _, D in cls[m]] for m in cls}, open(os.path.join(OUT, f"cands_{tag}.pkl"), "wb"))
    for m in cls:
        print(f"  {m}")
        for x in res["candidates"][m]:
            print(f"    {x['order']:<12}{x['hmax']:>4}/{x['htot']:<5}{x['features']}")
    print(f"-> results/rq6_pick/price_{tag}.json ({time.time() - t0:.0f}s)")


def cmd_pick(tag):
    res = json.load(open(os.path.join(OUT, f"price_{tag}.json")))
    cands = pickle.load(open(os.path.join(OUT, f"cands_{tag}.pkl"), "rb"))
    picks, summary = {}, {}
    for m, members in res["candidates"].items():
        ok = [(i, x) for i, x in enumerate(members) if x["features"]]
        key = lambda t: (t[1]["features"]["n_fd"], t[1]["features"]["fd_scan"], t[1]["features"]["rows_fd"])
        if m == "ufnf":
            i, x = min(ok, key=lambda t: key(t) + (t[1]["features"]["n_key"], t[0]))
        else:
            i, x = max(ok, key=lambda t: key(t) + (-t[0],))
        picks[m] = cands[m][i][1]
        st = next(y for _, y in ok if y["order"] == "stored")
        summary[m] = {"order": x["order"], "hmax": x["hmax"], "htot": x["htot"], "features": x["features"],
                      "stored_features": st["features"], "replayable": len(ok), "candidates": len(members)}
    print(f"{tag}: FD updates of the design | of the stored-order design")
    for m, s in summary.items():
        f = s["features"]
        print(f"  {m:<10}{s['order']:<12}{s['hmax']:>4}/{s['htot']:<5}{f['n_fd']:>8,d}{s['stored_features']['n_fd']:>8,d}"
              f"   key {f['n_key']:,d}")
    os.makedirs(DESIGNS, exist_ok=True)
    dump_designs(picks, os.path.join(DESIGNS, f"designs_{tag}_time.json"))
    json.dump(summary, open(os.path.join(OUT, f"pick_{tag}.json"), "w"), indent=1)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "price":
        for tag in sys.argv[2:]:
            cmd_price(tag)
    elif cmd == "pick":
        for tag in sys.argv[2:]:
            cmd_pick(tag)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
