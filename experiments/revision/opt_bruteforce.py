"""Sec. 4, beyond synthesis (Corollary 4.4, Appendix D): is the maximum 3NF-Hotness that Alg. 2
returns minimal over ALL lossless, dependency-preserving 3NF decompositions of (R, Sigma), not only
over those synthesizable from the atomic closure?

Exact on small schemata. For a level w, the richest decomposition with maximum level <= w takes
every subschema S of R that is in 3NF with H_3NF(S) <= w (plus a minimal key of R, which is in
BCNF, for losslessness). Dependency preservation is monotone in the collection, so
    w_opt = min { w : the union of Sigma[S] over all 3NF subschemata S with H_3NF(S) <= w covers Sigma }
is the optimum over all lossless, dependency-preserving 3NF decompositions. The script compares
w_opt with the maximum level of the decomposition Alg. 2 returns, on random FD sets with random
hotness maps, and prints every instance where they differ.

Attribute sets are bit masks; an FD is (lhs_mask, rhs_bit_index).
usage: opt_bruteforce.py N_ATTRS N_INSTANCES [SEED] [LEVELS]"""
import sys, random, itertools


def closure(x, fds):
    c = x
    changed = True
    while changed:
        changed = False
        for l, a in fds:
            if l & ~c == 0 and not c >> a & 1:
                c |= 1 << a
                changed = True
    return c


def atomic_closure(n, fds):
    full = (1 << n) - 1
    cl = [closure(x, fds) for x in range(full + 1)]
    sigma = []
    for a in range(n):
        for x in range(1, full + 1):
            if x >> a & 1 or not cl[x] >> a & 1:
                continue
            reduced = True
            b = x
            while b:
                low = b & -b
                if cl[x ^ low] >> a & 1:
                    reduced = False
                    break
                b ^= low
            if reduced:
                sigma.append((x, a))
    return sigma, cl


def bits(x):
    return [i for i in range(x.bit_length()) if x >> i & 1]


class Schema:
    """Subschema S of R under the atomic closure: keys, 3NF test, non-key FDs, 3NF-Hotness."""

    def __init__(self, s, sigma, cl, hot):
        self.s = s
        self.fds = [(l, a) for l, a in sigma if (l | 1 << a) & ~s == 0]
        sup = lambda x: cl[x] & s == s
        subs = [x for x in range(1, s + 1) if x & ~s == 0]
        keys = [x for x in subs if sup(x) and all(not sup(x ^ (1 << i)) for i in bits(x))]
        self.keys = keys
        prime = 0
        for k in keys:
            prime |= k
        self.nonkey = [(l, a) for l, a in self.fds if not sup(l)]
        self.is3nf = all(prime >> a & 1 for l, a in self.nonkey)
        self.hot = self._coolest(hot) if self.is3nf else None

    def _coolest(self, hot):
        F = self.nonkey
        if not F:
            return 0
        best = None
        for size in range(1, len(F) + 1):
            for P in itertools.combinations(F, size):
                if all(closure(l, P) >> a & 1 for l, a in F):
                    h = sum(hot[f] for f in P)
                    if best is None or h < best:
                        best = h
            if best is not None:
                return best
        raise AssertionError


def implies_all(gen, sigma):
    return all(closure(l, gen) >> a & 1 for l, a in sigma)


def alg2(n, sigma, cl, hot, schema):
    full = (1 << n) - 1
    M = {f: schema[f[0] | 1 << f[1]].hot for f in sigma}
    work = list(sigma)
    crit = sorted((f for f in sigma if M[f] > 0), key=lambda f: -M[f])
    for f in crit:
        rest = [g for g in work if g != f]
        if closure(f[0], rest) >> f[1] & 1:
            work = rest
    D = []
    order = sorted(work, key=lambda f: -len(schema[f[0] | 1 << f[1]].keys))
    for f in order:
        rest = [g for g in work if g != f]
        if closure(f[0], rest) >> f[1] & 1:
            work = rest
        else:
            xa = f[0] | 1 << f[1]
            if xa not in D:
                D.append(xa)
    D = [s for s in D if not any(s != t and s & ~t == 0 for t in D)]
    if not any(cl[s] == full for s in D):
        D.append(schema[full].keys[0] if full in schema else min(
            (x for x in range(1, full + 1) if cl[x] == full), key=lambda x: bin(x).count("1")))
    wstar = None
    for w in sorted(set(M.values())):
        if implies_all([f for f in sigma if M[f] <= w], sigma):
            wstar = w
            break
    return D, max((schema[s].hot if s in schema else 0) for s in D), wstar


def run(n, count, seed, levels):
    rnd = random.Random(seed)
    full = (1 << n) - 1
    found = tested = strict = nontriv = hotter = synbad = 0
    while tested < count:
        k = rnd.randint(2, 2 * n)
        fds = []
        for _ in range(k):
            a = rnd.randrange(n)
            size = rnd.choice((1, 1, 2, 2, 3))
            lhs = 0
            for i in rnd.sample([i for i in range(n) if i != a], min(size, n - 1)):
                lhs |= 1 << i
            fds.append((lhs, a))
        sigma, cl = atomic_closure(n, fds)
        if not sigma or len(sigma) > 28:
            continue
        hot = {}
        for f in sigma:
            key_fd = cl[f[0]] == full
            hot[f] = 0 if key_fd else rnd.choice(levels)
        schema = {}
        ok = True
        for s in range(3, full + 1):
            if bin(s).count("1") < 2:
                continue
            inside = [f for f in sigma if (f[0] | 1 << f[1]) & ~s == 0]
            if len(inside) > 16:
                ok = False
                break
            schema[s] = Schema(s, sigma, cl, hot)
        if not ok:
            continue
        tested += 1
        D, alg_max, wstar = alg2(n, sigma, cl, hot, schema)
        cand = sorted((sc.hot, s) for s, sc in schema.items() if sc.is3nf)
        w_opt = None
        gen = []
        i = 0
        for w in sorted({h for h, _ in cand}):
            while i < len(cand) and cand[i][0] <= w:
                gen.extend(schema[cand[i][1]].fds)
                i += 1
            if implies_all(gen, sigma):
                w_opt = w
                break
        nontriv += alg_max > 0
        gens = {f[0] | 1 << f[1] for f in sigma}
        nonmono_gen = [(t, s2) for t in gens for s2 in gens if t != s2 and t & ~s2 == 0 and schema[t].hot > schema[s2].hot]
        w_syn = None
        for w in sorted({schema[g].hot for g in gens}):
            cool = [g for g in gens if schema[g].hot <= w]
            sub = [f for f in sigma if any((f[0] | 1 << f[1]) & ~g == 0 for g in cool)]
            if implies_all(sub, sigma):
                w_syn = w
                break
        if nonmono_gen or w_syn < alg_max:
            synbad += 1
            if synbad <= 3:
                print("SYNTH-SPACE", {"fds": [(bits(l), a) for l, a in fds], "hot": {(tuple(bits(l)), a): h for (l, a), h in hot.items()},
                                      "nonmono_gen": [(bits(t), schema[t].hot, bits(s2), schema[s2].hot) for t, s2 in nonmono_gen][:3],
                                      "alg_max": alg_max, "wstar": wstar, "w_syn": w_syn}, flush=True)
        hotter += any(sc.is3nf and any(schema[t].is3nf and t & ~s2 == 0 and schema[t].hot > sc.hot for t in schema) for s2, sc in schema.items())
        if alg_max > 0 and w_opt is not None and w_opt < wstar:
            strict += 1
        if w_opt is None or w_opt < alg_max:
            found += 1
            print("COUNTEREXAMPLE", {"n": n, "fds": [(bits(l), a) for l, a in fds],
                                     "hot": {(tuple(bits(l)), a): h for (l, a), h in hot.items()},
                                     "alg_max": alg_max, "wstar": wstar, "w_opt": w_opt,
                                     "D": [bits(s) for s in D]}, flush=True)
            if found >= 5:
                break
    print(f"n={n} tested={tested} with critical output={nontriv} non-monotone hotness={hotter} counterexamples={found} (w_opt < w*: {strict}) synth-space anomalies={synbad}")


if __name__ == "__main__":
    n = int(sys.argv[1])
    count = int(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    levels = [int(x) for x in sys.argv[4].split(",")] if len(sys.argv) > 4 else list(range(1, 11))
    run(n, count, seed, levels)
