"""
Verify coolest_nonkey_fds() (paper Sec 3: Alg CoolestCover) against exhaustive brute force,
over every subschema of every algorithm's output decompositions on the RQ2 workloads
(p in {0.2, 0.5, 1.0}, seeds 0..9, all five modes, all 11 datasets).

Per unique critical subschema, the family of ALL minimum-cardinality non-key covers is
enumerated once by exhaustive subset search (feasible: |F| <= 17 on every output subschema).
Per hotness map it then checks that the engine's (|Sigma_f|, hotness) equals the brute-force
optimum, and records where the SOTA's greedy nonredundant cover (mixed_nonkey_fds) deviates.

Also reports the structural maxima quoted in Sec 3 (class members, candidates per subschema,
number of minimal-reduced choices).
"""
import sys, itertools
import baselines as b

PS = [0.2, 0.5, 1.0]
SEEDS = list(range(10))
BF_LIMIT = 18                     # exhaustive for |F| <= this (max observed: 17)

def min_cover_family(XA, proj):
    # all minimum-cardinality non-key covers of the subschema, plus its class structure
    x_plus, F = {}, []
    for fd in proj:
        if fd[0] not in x_plus:
            x_plus[fd[0]] = b.closure(fd[0], proj)
        if not x_plus[fd[0]] >= XA:
            F.append(fd)
    classes = {}
    for lhs in {fd[0] for fd in F}:
        classes.setdefault(frozenset(x_plus[lhs]), set()).add(lhs)
    maxmem = max((len(m) for m in classes.values()), default=0)
    if len(F) > BF_LIMIT:
        return None, F, maxmem
    def cover(S):
        base = list(S)
        return all(fd[1] <= b.closure(fd[0], base) for fd in F)
    for size in range(len(F) + 1):
        fam = [S for S in itertools.combinations(F, size) if cover(S)]
        if fam:
            return fam, F, maxmem
    return [()], F, maxmem

PAPER_DATASETS = ["abalone", "adult", "letter", "breast", "bridges", "weather",
                  "echo", "hepatitis", "ncvoter", "pdbx", "lineitem"]

def main():
    names = sys.argv[1:] or PAPER_DATASETS
    grand = {"inst": 0, "mismatch": 0, "gdev": 0, "worst": 1.0}
    maxima = {"members": 0, "cands": 0, "choices": 0}
    for name in names:
        R, sigma, keys = b.load(b.DATASETS[name])
        prep = b.prepare(sigma)
        fixed = {a: b.synthesize(R, sigma, keys, a, hot=None, prep=prep)
                 for a in ("synthesis", "bccover", "conf", "iconf")}
        fam_cache = {}
        stats = {"inst": 0, "mismatch": 0, "gdev": 0, "worst": 1.0, "skipped": 0}
        for s in SEEDS:
            for p in PS:
                hot = b.levels(sigma, p, s)
                decos = dict(fixed)
                decos["ufnf"] = b.synthesize(R, sigma, keys, "ufnf", hot=hot, prep=prep)
                for a, D in decos.items():
                    for XA, proj in D:
                        ks = b.minimal_keys(XA, proj)
                        cool = b.coolest_nonkey_fds(XA, proj, ks, hot)
                        if not cool:
                            continue
                        stats["inst"] += 1
                        if XA not in fam_cache:
                            fam_cache[XA] = min_cover_family(XA, proj)
                            fam, F, maxmem = fam_cache[XA]
                            maxima["members"] = max(maxima["members"], maxmem)
                            maxima["cands"] = max(maxima["cands"], len(F))
                            if fam is not None:
                                maxima["choices"] = max(maxima["choices"], len(fam))
                        fam, F, _ = fam_cache[XA]
                        ch = sum(b.fd_hot(fd, hot) for fd in cool)
                        if fam is None:
                            stats["skipped"] += 1
                        else:
                            hstar = min(sum(b.fd_hot(fd, hot) for fd in S) for S in fam)
                            if (len(cool), ch) != (len(fam[0]), hstar):
                                stats["mismatch"] += 1
                                print(f"  MISMATCH {name} {sorted(XA)}: engine "
                                      f"({len(cool)},{ch}) vs brute ({len(fam[0])},{hstar})")
                        greedy = b.mixed_nonkey_fds(XA, proj, ks)
                        gh = sum(b.fd_hot(fd, hot) for fd in greedy)
                        if (len(greedy), gh) != (len(cool), ch):
                            stats["gdev"] += 1
                            stats["worst"] = max(stats["worst"], gh / ch if ch else 1.0)
        for k in ("inst", "mismatch", "gdev"):
            grand[k] += stats[k]
        grand["worst"] = max(grand["worst"], stats["worst"])
        print(f"{name:10s} critical-instances={stats['inst']:6d} mismatches={stats['mismatch']} "
              f"greedy-deviations={stats['gdev']} worst-greedy/coolest={stats['worst']:.2f} "
              f"bf-skipped={stats['skipped']}", flush=True)
    print(f"\nTOTAL      critical-instances={grand['inst']} mismatches={grand['mismatch']} "
          f"greedy-deviations={grand['gdev']} worst={grand['worst']:.2f}")
    print(f"structural maxima over unique output subschemata: "
          f"class-members={maxima['members']} candidates/subschema={maxima['cands']} "
          f"minimal-choices={maxima['choices']}")

if __name__ == "__main__":
    main()
