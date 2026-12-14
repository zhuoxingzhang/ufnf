"""Classes of designs that an algorithm returns for other orders of the FDs (classadv.py), gated on the
algorithm's own criterion."""
import baselines as bl
import classadv as ca


def gated_classes(R, sigma, keys, hot, prep, modes, extra=None, shuffles=8, survivors=8, log=print, rule="equal"):
    """{mode: [(name, report, design)]}; `extra` maps a mode to further [(name, design)]."""
    mach = ca.Machinery(R, sigma, keys, hot, prep)
    warm, orders = mach.orders(shuffles, survivors)
    orders = {"fav": warm, **orders}
    out = {}
    for m in modes:
        stored = bl.synthesize(R, sigma, keys, m, hot=None, prep=prep)
        base = mach.report(stored)
        assert base["ok"], f"{m}: the stored-order design is not admissible"
        assert {XA for XA, _ in mach.run(list(sigma), m)} == {XA for XA, _ in stored}
        pool, seen = [("stored", base, stored)], {frozenset(XA for XA, _ in stored)}
        cand = [(n, mach.run(o, m)) for n, o in orders.items()] + list((extra or {}).get(m, []))
        rejected = 0
        obj = lambda r: tuple(r[q] for q in ca.OBJECTIVE[m])
        fits = (lambda r: obj(r) == obj(base)) if rule == "equal" else (lambda r: obj(r) <= obj(base))
        for name, D in cand:
            r = mach.report(D)
            if not r["ok"] or not fits(r):
                rejected += 1
                continue
            sig = frozenset(XA for XA, _ in D)
            if sig not in seen:
                seen.add(sig)
                pool.append((name, r, D))
        log(f"  {m}: objective {', '.join(f'{q} {base[q]}' for q in ca.OBJECTIVE[m]) or 'none'} ({rule}); "
            f"{len(pool)} gated designs, {rejected} of {len(cand)} candidates fail the gates")
        out[m] = pool
    return out


def ufnf_class(R, sigma, keys, hot, prep, extra=None, shuffles=8, survivors=8, log=print):
    """[(name, metrics, design)] for Algorithm 2 over the orders of classadv.py and `extra`."""
    import alg2 as a2
    mach = ca.Machinery(R, sigma, keys, hot, prep)
    warm, orders = mach.orders(shuffles, survivors)
    orders = {"fav": warm, **orders}
    ctx = a2.Ctx(R, sigma, keys, prep=prep)
    stored, _ = a2.alg2(ctx, hot)
    obj = lambda D: (lambda r: (r["hmax"], r["htot"], r))(bl.decomp_metrics(D, hot))
    bh, bt, base = obj(stored)
    pool, seen = [("stored", base, stored)], {frozenset(S for S, _ in stored)}
    cand = [(n, a2.alg2(ctx, hot, pool=list(dict.fromkeys(fd[0] | fd[1] for fd in o)))[0]) for n, o in orders.items()]
    cand += list(extra or [])
    rejected = 0
    for name, D in cand:
        h, t, r = obj(D)
        if not mach.admissible(D) or not a2.check(D, ctx) or (h, t) > (bh, bt):
            rejected += 1
            continue
        sig = frozenset(S for S, _ in D)
        if sig not in seen:
            seen.add(sig)
            pool.append((name, r, D))
    log(f"  ufnf (Alg. 2): stored-order output {bh}/{bt}; {len(pool)} designs no hotter, {rejected} of {len(cand)} "
        f"candidates rejected")
    return pool
