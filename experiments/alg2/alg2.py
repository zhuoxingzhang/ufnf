"""Algorithm 2 (UFNF synthesis over a pool of schemata) and the measures it uses: 3NF-Hotness h, the
propagation-aware load h+, the threshold theta*_P, and the checks of a design.

Usage: python alg2.py      (Algorithm 2 on the running example)"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import baselines as b


class Ctx:
    """Hotness-independent structure of one FD set (shared across maps)."""

    def __init__(self, R, sigma, keys, prep=None):
        self.R, self.sigma, self.keys = frozenset(R), sigma, keys
        self.prep = prep or b.prepare(sigma)
        self.proj, self.mkeys = self.prep["proj"], self.prep["mkeys"]
        seen, pool = set(), []
        for fd in sigma:                                  # stored order of Sigma
            S = fd[0] | fd[1]
            if S not in seen:
                seen.add(S)
                pool.append(S)
        self.pool = pool
        self.critical = {S for S in pool if self.prep["nonkey"][S]}
        self.projset = {S: set(self.proj[S]) for S in pool}
        self._xplus, self._plus = {}, {}
        self.by_rhs = {}
        for fd in sigma:
            self.by_rhs.setdefault(next(iter(fd[1])), []).append(fd)
        m = lambda X: sum(1 << a for a in X)
        self.fdmask = {fd: (m(fd[0]), m(fd[1])) for fd in sigma}

    def mask(self, fds):
        return [self.fdmask[f] if f in self.fdmask else
                (sum(1 << a for a in f[0]), sum(1 << a for a in f[1])) for f in fds]

    def implies(self, avail, targets):
        """Do the FDs `avail` imply every FD of `targets`? (bitmask closures, one per determinant)"""
        have = set(avail)
        need = {}
        for fd in targets:
            if fd not in have:
                l, r = self.fdmask[fd]
                need[l] = need.get(l, 0) | r
        if not need:
            return True
        F = self.mask(have)
        for l, r in need.items():
            x, changed = l, True
            while changed and x & r != r:
                changed = False
                for fl, fr in F:
                    if fl & ~x == 0 and fr & ~x:
                        x |= fr
                        changed = True
            if x & r != r:
                return False
        return True

    def schema(self, S):
        """(S, Sigma_S) for any subschema, pool member or not."""
        p = self.proj.get(S)
        return (S, p if p is not None else b.projection(self.sigma, S))

    def xplus(self, X):
        if X not in self._xplus:
            self._xplus[X] = frozenset(b.closure(X, self.sigma))
        return self._xplus[X]

    def plus_fds(self, S):
        """The update modes that may rewrite several tuples of S: A in S and X+ not a superset of S."""
        if S not in self._plus:
            self._plus[S] = [fd for a in S for fd in self.by_rhs.get(a, ())
                             if not S <= self.xplus(fd[0])]
        return self._plus[S]

    def hplus(self, S, hot, used=None):
        return sum(b.fd_hot(fd, hot) for fd in self.plus_fds(S) if used is None or fd in used)


class Hot:
    """h(S) under one hotness map, memoized."""

    def __init__(self, ctx, hot):
        self.ctx, self.hot, self._h = ctx, hot, {}

    def __call__(self, S):
        if S not in self._h:
            c = self.ctx
            if S in c.prep["nonkey"] and not c.prep["nonkey"][S]:     # BCNF schema
                self._h[S] = 0
                return 0
            S_, p = c.schema(S)
            mk = c.mkeys.get(S) or b.minimal_keys(S, p)
            self._h[S] = b.schema_hot(S, p, self.hot, b.coolest_nonkey_fds(S, p, mk, self.hot))
        return self._h[S]


def _redundant(S, cnt, projset, proj):
    """True if the FDs within the other schemata of D imply Sigma_S (cnt counts containing schemata)."""
    own = [fd for fd in proj[S] if cnt[fd] == 1]          # FDs that no other schema of D contains
    if not own:
        return True
    excl = set(own)
    avail = [fd for fd, n in cnt.items() if n > 0 and fd not in excl]
    return all(fd[1] <= b.closure(fd[0], avail) for fd in own)


def alg2(ctx, hot, tiebreak=True, used=None, first="hot", pool=None):
    """Algorithm 2 with the elementary pool (or `pool`). Returns D as [(S, Sigma_S)] and a trace.

    first = "hot": stage 1 by non-increasing h(S) (UFNF); "f": by the greedy non-key FD count of the SOTA
    (a schema-level iConf, for comparison only). tiebreak: h+ among equal key counts in stage 2.
    """
    h = Hot(ctx, hot)
    P = list(pool) if pool is not None else list(ctx.pool)
    proj = {S: ctx.schema(S)[1] for S in P}
    projset = {S: set(proj[S]) for S in P}
    cnt = {}
    for S in P:
        for fd in proj[S]:
            cnt[fd] = cnt.get(fd, 0) + 1
    D = set(P)

    def drop(S):
        D.discard(S)
        for fd in proj[S]:
            cnt[fd] -= 1

    crit = [S for S in P if (S in ctx.critical if S in ctx.prep["nonkey"] else h(S) > 0)]
    if first == "hot":
        key1 = h
    else:
        key1 = lambda S: len(ctx.prep["nonkey"][S])
    removed1 = []
    for S in sorted(crit, key=key1, reverse=True):        # stable: ties keep the pool order
        if _redundant(S, cnt, projset, proj):
            drop(S)
            removed1.append(S)
    nkeys = lambda S: len(ctx.mkeys[S]) if S in ctx.mkeys else len(b.minimal_keys(S, proj[S]))
    if tiebreak:
        key2 = lambda S: (nkeys(S), ctx.hplus(S, hot, used))
    else:
        key2 = nkeys
    removed2 = []
    for S in sorted([S for S in P if S in D], key=key2, reverse=True):
        if _redundant(S, cnt, projset, proj):
            drop(S)
            removed2.append(S)
    out = [(S, proj[S]) for S in P if S in D]
    added = None
    if not any(any(k <= S for k in ctx.keys) for S, _ in out):
        added = frozenset(min(ctx.keys, key=len))
        out.append(ctx.schema(added))
    return out, {"removed_hot": removed1, "removed_keys": removed2, "key_added": added}


def preserves(schemata, ctx):
    """Do the FDs within the given schemata imply Sigma?"""
    have = set()
    for S in schemata:
        have.update(ctx.schema(S)[1])
    return ctx.implies(have, ctx.sigma)


def fd_threshold(ctx, w):
    """Least theta for which {sigma | w(sigma) <= theta} implies Sigma (Lemma 'Thresholds over FDs')."""
    levels = sorted(set(w.values()))
    if not ctx.implies(list(w), ctx.sigma):                # every FD must lie in some pool schema
        raise ValueError("the pool does not preserve Sigma")
    lo, hi = 0, len(levels) - 1                            # implication is monotone in theta
    while lo < hi:
        mid = (lo + hi) // 2
        if ctx.implies([fd for fd, v in w.items() if v <= levels[mid]], ctx.sigma):
            hi = mid
        else:
            lo = mid + 1
    return levels[lo]


def w_pool(ctx, hfun, pool=None):
    """w_P(sigma) = least hotness of a pool schema containing XA."""
    w = {}
    for S in (pool if pool is not None else ctx.pool):
        v = hfun(S)
        for fd in ctx.schema(S)[1]:
            if v < w.get(fd, float("inf")):
                w[fd] = v
    return w


def theta_star(ctx, hot, pool=None, hfun=None):
    """Least theta at which the pool schemata of hotness <= theta preserve Sigma (Threshold Theorem)."""
    return fd_threshold(ctx, w_pool(ctx, hfun or Hot(ctx, hot), pool))


def design_hplus(ctx, D, hot, used=None):
    vals = [ctx.hplus(S, hot, used) for S, _ in D]
    return max(vals, default=0), sum(vals)


def check(D, ctx):
    """Lossless (a schema contains a key of R) and dependency-preserving."""
    lossless = any(any(k <= S for k in ctx.keys) for S, _ in D)
    return lossless and preserves([S for S, _ in D], ctx)


def atomic_closure(R, fds):
    """All non-trivial X -> A with X minimal, by brute force over the subsets of R (small R only)."""
    import itertools
    R = sorted(R)
    out = []
    for a in R:
        found = []
        for k in range(len(R)):
            for X in itertools.combinations([x for x in R if x != a], k):
                X = frozenset(X)
                if any(Y <= X for Y in found):
                    continue
                if a in b.closure(X, fds):
                    found.append(X)
        out += [(X, frozenset({a})) for X in found]
    return out


def _selfcheck():
    """Running example: UFNF returns D2 = {ESTV, MSV, EMST}; iConf's order returns D1."""
    E, M, S_, V, T = range(5)
    fs = lambda *a: frozenset(a)
    R = fs(E, M, S_, V, T)
    given = [(fs(E, S_, V), fs(T)), (fs(E, S_, T), fs(V)), (fs(E, M, S_), fs(V)), (fs(S_, V), fs(M)),
             (fs(E, M, S_), fs(T)), (fs(M, T), fs(E)), (fs(E, T), fs(M))]
    sigma = atomic_closure(R, given)
    keys = b.minimal_keys(R, sigma)
    ctx = Ctx(R, sigma, keys)
    hot = {fd: 1 for fd in sigma}
    hot[(fs(S_, V), fs(M))] = 8
    name = lambda S: "".join("EMSVT"[i] for i in sorted(S))
    D, tr = alg2(ctx, hot)
    got = sorted(name(S) for S, _ in D)
    print("atomic closure:", len(sigma), "FDs, pool:", sorted(name(S) for S in ctx.pool))
    print("UFNF (schema-level):", got, " removed:", [name(S) for S in tr["removed_hot"]],
          [name(S) for S in tr["removed_keys"]])
    Di = b.synthesize(R, sigma, keys, "iconf", hot=hot)
    print("iConf (FD-level):   ", sorted(name(S) for S, _ in Di))
    assert got == sorted(["ESVT", "MSV", "EMST"]), got
    assert check(D, ctx)
    assert b.decomp_max_hot(D, hot) == 2 == theta_star(ctx, hot)
    print("selfcheck ok")


if __name__ == "__main__":
    _selfcheck()
