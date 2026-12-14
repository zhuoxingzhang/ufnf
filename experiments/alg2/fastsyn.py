"""All five algorithms on one shared engine, for timing them (Tab. 1). The engine returns the designs of
baselines.synthesize and alg2.alg2.

Usage: python fastsyn.py [dataset ...]      (checks the designs against baselines.synthesize and alg2.alg2)"""
import itertools, os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import baselines as b

FD_MODES = ["synthesis", "bccover", "conf", "iconf"]


class Engine:
    def __init__(self, R, sigma, keys, prep=None):
        self.R, self.sigma, self.keys = frozenset(R), sigma, keys
        self.prep = prep if prep is not None else b.prepare(sigma)
        self.idx = {fd: i for i, fd in enumerate(sigma)}
        self.attrs = sorted(self.R)
        n = max(self.attrs) + 1
        self.lm = [sum(1 << a for a in fd[0]) for fd in sigma]
        self.ra = [next(iter(fd[1])) for fd in sigma]
        self.bit = [1 << i for i in range(len(sigma))]
        self.cont, self.rhsof = [0] * n, [0] * n                 # FDs whose LHS contains a / whose RHS is a
        for i, (l, a) in enumerate(zip(self.lm, self.ra)):
            self.rhsof[a] |= self.bit[i]
            for x in self.attrs:
                if l >> x & 1:
                    self.cont[x] |= self.bit[i]
        self.full = (1 << len(sigma)) - 1
        self.amask = lambda S: sum(1 << a for a in S)
        p = self.prep
        self.f = [len(p["nonkey"][fd[0] | fd[1]]) for fd in sigma]      # SOTA's non-key FD count
        self.nk = [len(p["mkeys"][fd[0] | fd[1]]) for fd in sigma]      # number of minimal keys
        self.crit = [self.idx[fd] for fd in p["crit"]]
        self.noncrit = [self.idx[fd] for fd in p["noncrit"]]
        self.u = None
        self._xc = {}
        self.ess = 0                                       # FDs not implied by the other FDs: never redundant
        for i in range(len(sigma)):
            if not self.reach(self.lm[i], self.full & ~self.bit[i], 1 << self.ra[i]):
                self.ess |= self.bit[i]

    def reach(self, x, avail, target):
        """Does the closure of the attribute mask x under the FDs `avail` contain the attribute mask `target`?"""
        cache = self._xc
        while x & target != target:
            e = cache.get(x)
            if e is None:                                  # FDs blocked by an attribute outside x, and the outside
                blocked, outs = 0, []
                for a in self.attrs:
                    if not x >> a & 1:
                        blocked |= self.cont[a]
                        outs.append((1 << a, self.rhsof[a]))
                e = cache[x] = (blocked, outs)
            app = avail & ~e[0]
            new = 0
            for abit, rm in e[1]:
                if app & rm:
                    new |= abit
            if not new:
                return False
            x |= new
        return True

    def closure(self, x, avail):
        """Closure of the attribute mask x under the FDs `avail`."""
        cont, rhsof, attrs = self.cont, self.rhsof, self.attrs
        while True:
            blocked = 0
            for a in attrs:
                if not x >> a & 1:
                    blocked |= cont[a]
            app = avail & ~blocked
            new = 0
            for a in attrs:
                if not x >> a & 1 and app & rhsof[a]:
                    new |= 1 << a
            if not new:
                return x
            x |= new

    # ---- the four FD-level baselines (baselines.synthesize) ----

    def synthesize(self, mode):
        lm, ra, bit, sigma, ess = self.lm, self.ra, self.bit, self.sigma, self.ess
        if mode == "synthesis":
            orders = [range(len(sigma))]
        elif mode == "bccover":
            orders = [self.crit, self.noncrit]
        elif mode == "conf":
            orders = [sorted(range(len(sigma)), key=self.nk.__getitem__, reverse=True)]
        elif mode == "iconf":
            orders = [sorted(self.crit, key=self.f.__getitem__, reverse=True),
                      sorted(self.noncrit, key=self.nk.__getitem__, reverse=True)]
        else:
            raise ValueError(mode)
        avail, D, seen = self.full, [], set()
        for order in orders:
            for i in order:
                if not bit[i] & ess and self.reach(lm[i], avail & ~bit[i], 1 << ra[i]):
                    avail &= ~bit[i]
                else:
                    s = lm[i] | 1 << ra[i]
                    if s not in seen:
                        seen.add(s)
                        D.append(s)
        D = [s for s in D if not any(s & t == s and s != t for t in D)]          # subset removal
        return self._finish(D)

    def _finish(self, D):
        out = [frozenset(a for a in self.attrs if s >> a & 1) for s in D]
        if not any(any(k <= S for k in self.keys) for S in out):
            out.append(frozenset(min(self.keys, key=len)))
        return out

    # ---- UFNF: Alg. 2 over the elementary pool (alg2.alg2) ----

    def ufnf_prep(self):
        """Hotness-independent structure of Alg. 2 (pool, counts, h+ masks, coolest-cover candidates)."""
        sigma, p, idx = self.sigma, self.prep, self.idx
        seen, pool = set(), []
        for fd in sigma:
            S = fd[0] | fd[1]
            if S not in seen:
                seen.add(S)
                pool.append(S)
        smask = [self.amask(S) for S in pool]
        projl = [[idx[fd] for fd in p["proj"][S]] for S in pool]
        cnt0 = [0] * len(sigma)
        for lst in projl:
            for i in lst:
                cnt0[i] += 1
        crit = [j for j, S in enumerate(pool) if p["nonkey"][S]]
        nkeys = [len(p["mkeys"][S]) for S in pool]
        # FDs that may rewrite several tuples of S: A in S and X+ not a superset of S
        clos = {}
        for l in self.lm:
            if l not in clos:
                clos[l] = self.closure(l, self.full)
        incl = {a: 0 for a in self.attrs}                  # FDs whose LHS closure contains a
        for i, l in enumerate(self.lm):
            c = clos[l]
            for a in self.attrs:
                if c >> a & 1:
                    incl[a] |= self.bit[i]
        plus = []
        for s in smask:
            covered, rhs = self.full, 0
            for a in self.attrs:
                if s >> a & 1:
                    covered &= incl[a]
                    rhs |= self.rhsof[a]
            plus.append(rhs & ~covered)
        # admissible class parts of minimum cardinality (Alg. 1 with the budget of baselines.coolest_nonkey_fds)
        cool = {j: self._cool_struct(pool[j]) for j in crit}
        single = 0                                         # FDs that exactly one pool schema contains
        for i, c in enumerate(cnt0):
            if c == 1:
                single |= self.bit[i]
        critset = set(crit)
        noncrit = [j for j in range(len(pool)) if j not in critset]
        self.u = {"pool": pool, "smask": smask, "projl": projl, "cnt0": cnt0, "crit": crit, "noncrit": noncrit,
                  "nkeys": nkeys, "nkey32": [n << 32 for n in nkeys], "plus": plus, "cool": cool, "single": single,
                  "pm": [sum(self.bit[i] for i in lst) for lst in projl]}

    def _cool_struct(self, XA, cap=1 << 18):
        p, idx = self.prep, self.idx
        proj, keys = p["proj"][XA], p["mkeys"][XA]
        x_plus, F = {}, []
        for fd in proj:
            if fd[0] not in x_plus:
                x_plus[fd[0]] = b.closure(fd[0], proj)
            if not x_plus[fd[0]] >= XA:
                F.append(fd)
        classes = {}
        for lhs in {fd[0] for fd in F}:
            classes.setdefault(frozenset(x_plus[lhs]), set()).add(lhs)
        fixed, choices = [], []
        for cl, members in sorted(classes.items(), key=lambda kv: sorted(map(sorted, kv[1]))):
            F_C = sorted((fd for fd in F if fd[0] in members), key=lambda fd: (sorted(fd[0]), sorted(fd[1])))
            ambient = [fd for fd in F if fd[0] not in members]
            found, examined = [], 0
            for size in range(len(F_C) + 1):
                for P in itertools.combinations(F_C, size):
                    examined += 1
                    if examined > cap:
                        break
                    base = list(P) + ambient
                    if all(x_plus[X] <= b.closure(X, base) | X for X in members):
                        found.append(tuple(idx[fd] for fd in P))
                if found or examined > cap:
                    break
            if not found:                                   # budget fallback: the greedy cover's class part
                fixed += [idx[fd] for fd in p["nonkey"][XA] if fd[0] in members]
            elif len(found) == 1:
                fixed += found[0]
            else:
                choices.append(found)
        return fixed, choices

    def ufnf(self, hot, tiebreak=True):
        if self.u is None:
            self.ufnf_prep()
        u, lm, ra, bit, reach, ess = self.u, self.lm, self.ra, self.bit, self.reach, self.ess
        hv = [hot.get(fd, 1) for fd in self.sigma]
        get = hv.__getitem__
        h = {}
        for j in u["crit"]:
            fixed, choices = u["cool"][j]
            h[j] = sum(map(get, fixed)) + sum(min(sum(map(get, P)) for P in c) for c in choices)
        cnt, projl, pm = list(u["cnt0"]), u["projl"], u["pm"]
        alive = [True] * len(u["pool"])
        avail, single = self.full, u["single"]

        def redundant(j):
            own = pm[j] & single                           # FDs that no other schema of D contains
            if not own:
                return True
            if own & ess:
                return False
            rest = avail ^ own
            if not own & (own - 1):                        # a single own FD
                i = own.bit_length() - 1
                return reach(lm[i], rest, 1 << ra[i])
            groups = {}
            while own:
                low = own & -own
                i = low.bit_length() - 1
                groups[lm[i]] = groups.get(lm[i], 0) | 1 << ra[i]
                own ^= low
            for l, t in groups.items():
                if not reach(l, rest, t):
                    return False
            return True

        def drop(j):
            nonlocal avail, single
            alive[j] = False
            for i in projl[j]:
                c = cnt[i] - 1
                cnt[i] = c
                if c == 1:
                    single |= bit[i]
                elif not c:
                    single ^= bit[i]
                    avail ^= bit[i]

        for j in sorted(u["crit"], key=h.__getitem__, reverse=True):         # stable: ties keep the pool order
            if redundant(j):
                drop(j)
        # stage 2: every schema kept in stage 1 stays needed, so only the untested (non-critical) ones are visited
        if tiebreak and max(hv, default=0) > 15:           # levels beyond the bit planes (re-numbered maps)
            plus, K = u["plus"], u["nkey32"]

            def key(j):
                s, x = 0, plus[j]
                while x:
                    low = x & -x
                    s += hv[low.bit_length() - 1]
                    x ^= low
                return K[j] + s
        elif tiebreak:                                     # key = n(S) * 2^32 + h+(S), h+ from four bit planes
            hb = bytes(hv)[::-1]
            m0, m1, m2, m3 = (int(hb.translate(_PLANE[k]), 2) for k in range(4))
            plus, K = u["plus"], u["nkey32"]
            key = lambda j: (K[j] + (plus[j] & m0).bit_count() + ((plus[j] & m1).bit_count() << 1)
                             + ((plus[j] & m2).bit_count() << 2) + ((plus[j] & m3).bit_count() << 3))
        else:
            key = u["nkeys"].__getitem__
        for j in sorted(u["noncrit"], key=key, reverse=True):
            if redundant(j):
                drop(j)
        return self._finish([u["smask"][j] for j in range(len(u["pool"])) if alive[j]])


_PLANE = [bytes(ord("1") if v >> k & 1 else ord("0") for v in range(256)) for k in range(4)]   # levels <= 15


def metrics(eng, D, hot):
    """baselines.decomp_metrics(as_design(eng, D), hot), from the structure of ufnf_prep for pool schemata."""
    if eng.u is None:
        eng.ufnf_prep()
    u, prep = eng.u, eng.prep
    if "pos" not in u:
        u["pos"] = {S: j for j, S in enumerate(u["pool"])}
    nbcnf = ncrit = 0
    keyc_b, keyc_c, fdc, shot = [], [], [], []
    for S in D:
        j = u["pos"].get(S)
        if j is None:                                      # e.g. the added key schema
            p = b.projection(eng.sigma, S)
            ks = b.minimal_keys(S, p)
            nk = b.coolest_nonkey_fds(S, p, ks, hot)
            n, crit, h = len(ks), bool(nk), sum(b.fd_hot(fd, hot) for fd in nk)
            size = len(nk)
        else:
            n = u["nkeys"][j]
            crit = j in u["cool"]
            if crit:
                fixed, choices = u["cool"][j]
                hv = lambda i: hot.get(eng.sigma[i], 1)
                h = sum(map(hv, fixed)) + sum(min(sum(map(hv, P)) for P in c) for c in choices)
                size = len(fixed) + sum(len(c[0]) for c in choices)
        if crit:
            ncrit += 1
            fdc.append(size)
            keyc_c.append(n)
            shot.append(h)
        else:
            nbcnf += 1
            keyc_b.append(n)
    mean = lambda xs: sum(xs) / len(xs) if xs else 0.0
    return {"size": len(D), "bcnf": nbcnf, "crit": ncrit, "avg_keys_b": mean(keyc_b), "avg_keys_c": mean(keyc_c),
            "avg_fds": mean(fdc), "hmax": max(shot) if shot else 0, "htot": sum(shot), "avg_sh": mean(shot)}


def as_design(eng, D):
    """[(S, Sigma_S)] for the metrics of baselines.decomp_metrics."""
    proj = eng.prep["proj"]
    return [(S, proj[S] if S in proj else b.projection(eng.sigma, S)) for S in D]


def _check(names):
    import alg2 as a2
    for name in names:
        R, sigma, keys = b.load(b.DATASETS[name])
        eng = Engine(R, sigma, keys)
        ctx = a2.Ctx(R, sigma, keys, eng.prep)
        bad = 0
        for p in (0.2, 0.5, 1.0):
            for s in range(10):
                hot = b.levels(sigma, p, s)
                for m in FD_MODES:
                    ref = sorted(sorted(S) for S, _ in b.synthesize(R, sigma, keys, m, hot=hot, prep=eng.prep))
                    got = sorted(sorted(S) for S in eng.synthesize(m))
                    bad += ref != got
                for tb in (True, False):
                    ref = sorted(sorted(S) for S, _ in a2.alg2(ctx, hot, tiebreak=tb)[0])
                    got = sorted(sorted(S) for S in eng.ufnf(hot, tiebreak=tb))
                    bad += ref != got
        print(f"{name}: {'identical designs' if not bad else f'{bad} DIFFERENT designs'} in 30 maps x 6 algorithms",
              flush=True)


if __name__ == "__main__":
    _check(sys.argv[1:] or ["abalone", "breast", "bridges", "echo", "pdbx", "adult", "letter", "ncvoter"])
