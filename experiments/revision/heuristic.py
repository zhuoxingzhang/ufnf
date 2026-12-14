"""Sec. 4 (When can UFNF help?) and RQ2 (Scope), the designer's check: if the SOTA
(iConf) design is in BCNF there is nothing to do; otherwise walk its critical schemata from
hottest to coolest and check whether the critical FDs X->A that generate the schema XA are
redundant in the atomic closure Sigma. Per (benchmark, seed) of the RQ2 workload (p=0.5,
seeds 0-9): the hotness of every critical schema of iConf's design, whether all of its
generating FDs are redundant in Sigma, the hottest such schema, and UFNF's max versus iConf's."""
import sys, os, json
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import baselines as bl
from rescale import DS, ORDER


def main():
    for name in ORDER:
        d, f = DS[name]
        R, sigma, keys = bl.load(os.path.join(d, f))
        prep = bl.prepare(sigma)
        mkeys = prep["mkeys"]
        gens = {}                                    # subschema XA -> the FDs of Sigma generating it
        for fd in sigma:
            gens.setdefault(fd[0] | fd[1], []).append(fd)
        red_cache = {}

        def all_red(XA):                             # every generating FD of XA is redundant in Sigma
            if XA not in red_cache:
                red_cache[XA] = all(bl.is_redundant(g, sigma) for g in gens.get(XA, []))
            return red_cache[XA]

        Dic = bl.synthesize(R, sigma, keys, "iconf", hot=None, prep=prep)
        rows = []
        for seed in range(10):
            H = bl.levels(sigma, 0.5, seed)
            crit = []                                # (hotness, redundant, #generators) per critical schema
            for XA, p in Dic:
                ks = mkeys.get(XA) or bl.minimal_keys(XA, p)
                nk = bl.schema_nonkey(XA, p, ks, H)
                if nk:
                    crit.append((sum(bl.fd_hot(g, H) for g in nk), all_red(XA), len(gens.get(XA, []))))
            crit.sort(key=lambda t: -t[0])
            Duf = bl.synthesize(R, sigma, keys, "ufnf", hot=H, prep=prep)
            m_uf = bl.decomp_metrics(Duf, H)["hmax"]
            m_ic = crit[0][0] if crit else 0
            first_red = next(((i, h) for i, (h, r, _) in enumerate(crit) if r), None)
            rows.append({"seed": seed, "bcnf": not crit, "m_ic": m_ic, "m_uf": m_uf, "gain": m_ic - m_uf,
                         "n_crit": len(crit), "n_red": sum(1 for _, r, _ in crit if r),
                         "top_red": bool(crit) and crit[0][1],
                         "top_all_red": all(r for h, r, _ in crit if h == m_ic) if crit else None,
                         "first_red_rank": first_red[0] + 1 if first_red else None,
                         "first_red_hot": first_red[1] if first_red else None,
                         "crit": crit})
            print(json.dumps({"name": name, **{k: v for k, v in rows[-1].items() if k != "crit"}}), file=sys.stderr, flush=True)
        print(json.dumps({"name": name, "rows": rows}), flush=True)


if __name__ == "__main__":
    main()
