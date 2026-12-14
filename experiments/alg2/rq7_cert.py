"""RQ7 (Tab. 4): per FD set and RQ2 map, theta*_E, the certificate theta_nu = theta*_E (Cor. 4.10),
theta_nu where it fails, and theta*_F by enumeration where |R| <= 13.

Usage: python rq7_cert.py NAME [n_seeds]      -> rq7_NAME.json"""
import itertools, json, os, sys, time
import alg2 as a2
import baselines as b
import sets24

HERE = os.path.dirname(os.path.abspath(__file__))
PS = [0.2, 0.5, 1.0]
CAP = 16
EXACT_NU = True                                  # theta_nu where the certificate fails
CAP_NU = 12                                      # enumeration cap for theta_nu; larger intervals count as cool
EXH = 13


class Interval:
    """Hotness of the subschemata T with XA <= T <= X+, with Sigma_T projected from Sigma_{X+}."""

    def __init__(self, ctx):
        self.ctx, self._sx = ctx, {}

    def sub_sigma(self, Xp):
        if Xp not in self._sx:
            self._sx[Xp] = [fd for fd in self.ctx.sigma if (fd[0] | fd[1]) <= Xp]
        return self._sx[Xp]

    def members(self, fd):
        X, A = fd
        Xp = self.ctx.xplus(X)
        rest = sorted(Xp - X - A)
        if len(rest) > CAP:
            return None, Xp
        XA = X | A
        return (XA | frozenset(U) for k in range(len(rest) + 1) for U in itertools.combinations(rest, k)), Xp


STRUCT = {}                                               # T -> (Sigma_T, minimal keys, critical?), all maps


def h_of(T, base, hot, memo):
    if T not in memo:
        if T not in STRUCT:
            p = [fd for fd in base if (fd[0] | fd[1]) <= T]
            mk = b.minimal_keys(T, p)
            STRUCT[T] = (p, mk, bool(b.mixed_nonkey_fds(T, p, mk)))
        p, mk, crit = STRUCT[T]
        memo[T] = b.schema_hot(T, p, hot, b.coolest_nonkey_fds(T, p, mk, hot)) if crit else 0
    return memo[T]


def nu(fd, iv, hot, memo, below=None):
    """nu(fd); with `below`, stop at the first member cooler than `below` and return its hotness."""
    gen, Xp = iv.members(fd)
    if gen is None:
        return None
    base = iv.sub_sigma(Xp)
    best = None
    for T in gen:
        v = h_of(T, base, hot, memo)
        if best is None or v < best:
            best = v
            if below is not None and v < below:
                return v
    return best


def certify(ctx, wE, thE, iv, hot, memo):
    """Does theta_nu = theta*_E hold, i.e. do the FDs with nu < theta*_E fail to imply Sigma?

    FDs with w_E < theta*_E have nu < theta*_E (Lemma 4.8), the others are decided lazily: for a target FD
    Y -> B not implied by the former, the closure of Y grows only through FDs whose determinant it reaches,
    so only those need nu. An undecided FD (interval above the cap) is treated as cool, so a certificate
    found is sound; a failure that used an undecided FD is reported as undecided (None).
    Returns (True | False | None, {fd: cool? or None}).
    """
    low = [fd for fd in ctx.sigma if wE[fd] < thE]
    cand = [fd for fd in ctx.sigma if wE[fd] >= thE]
    status = {}

    def cool(fd):
        if fd not in status:
            v = nu(fd, iv, hot, memo, below=thE)
            status[fd] = None if v is None else v < thE
        return status[fd]

    base = ctx.mask(low)
    targets = [fd for fd in ctx.sigma if not ctx.implies(low, [fd])]
    used_undecided = False
    for tau in sorted(targets, key=lambda f: len(ctx.xplus(f[0]))):
        Y, B = ctx.fdmask[tau]
        extra, x = [], Y
        while True:
            changed = True
            while changed:
                changed = False
                for fl, fr in base + extra:
                    if fl & ~x == 0 and fr & ~x:
                        x |= fr
                        changed = True
            frontier = [fd for fd in cand if status.get(fd, True) is not False
                        and ctx.fdmask[fd][0] & ~x == 0 and ctx.fdmask[fd][1] & ~x]
            grown = False
            for fd in frontier:
                c = cool(fd)
                if c is None:
                    used_undecided = True
                if c is not False:
                    extra.append(ctx.fdmask[fd])
                    grown = True
            if not grown or x & B:
                break
        if not x & B:
            return True, status                              # tau is not implied: certificate holds
    return (None if used_undecided else False), status


def implied_at(ctx, wE, theta, iv, hot, memo, info):
    """Do the FDs with nu <= theta imply Sigma? Lazy, as in certify: an FD's interval is enumerated only when the
    closure of a target reaches its determinant, and at most once over all theta (info keeps the least hotness
    found and whether the enumeration was complete). An interval above CAP_NU counts as cool, so the least such
    theta stays a lower bound on theta*_F. Returns (implied?, an undecided FD was used?)."""
    low = [fd for fd in ctx.sigma if wE[fd] <= theta]
    cand = [fd for fd in ctx.sigma if wE[fd] > theta]
    used = [False]

    def cool(fd):
        if fd in info:
            best, done = info[fd]
            if best is None:                                # undecided
                used[0] = True
                return True
            if best <= theta:
                return True
            if done:
                return False
        X, A = fd
        if len(ctx.xplus(X) - X - A) > CAP_NU:
            info[fd] = (None, True)                         # undecided: treated as cool
            used[0] = True
            return True
        v = nu(fd, iv, hot, memo, below=theta + 1)
        info[fd] = (v, v > theta)                           # complete unless it stopped at a member <= theta
        return v <= theta

    base = ctx.mask(low)
    for tau in [fd for fd in ctx.sigma if not ctx.implies(low, [fd])]:
        Y, B = ctx.fdmask[tau]
        extra, x, added = [], Y, set()
        while True:
            changed = True
            while changed:
                changed = False
                for fl, fr in base + extra:
                    if fl & ~x == 0 and fr & ~x:
                        x |= fr
                        changed = True
            if x & B:
                break
            grown = False
            for fd in cand:
                if fd not in added and ctx.fdmask[fd][0] & ~x == 0 and ctx.fdmask[fd][1] & ~x:
                    added.add(fd)
                    if cool(fd):
                        extra.append(ctx.fdmask[fd])
                        grown = True
            if not grown:
                break
        if not x & B:
            return False, used[0]
    return True, used[0]


def theta_nu(ctx, wE, thE, iv, hot, memo):
    """Least theta < theta*_E at which the FDs with nu <= theta imply Sigma (binary search; implication is
    monotone in theta). Called when the certificate fails, i.e. when theta*_E - 1 already qualifies."""
    info, lo, hi, und = {}, 0, thE - 1, False
    while lo < hi:
        mid = (lo + hi) // 2
        ok, u = implied_at(ctx, wE, mid, iv, hot, memo, info)
        und |= u
        if ok:
            hi = mid
        else:
            lo = mid + 1
    return lo, und


def is_3nf(S, p):
    keys = b.minimal_keys(S, p)
    prime = set().union(*keys) if keys else set()
    for X, A in p:
        if not (A <= X or any(k <= X for k in keys) or A <= prime):
            return False
    return True


def full_pool(ctx):
    """All 3NF subschemata of R that contain at least one FD of Sigma (others cannot preserve anything),
    as (S, Sigma_S, minimal keys, critical?)."""
    R = sorted(ctx.R)
    out = []
    for k in range(1, len(R) + 1):
        for S in itertools.combinations(R, k):
            S = frozenset(S)
            p = b.projection(ctx.sigma, S)
            if p and is_3nf(S, p):
                mk = b.minimal_keys(S, p)
                out.append((S, p, mk, bool(b.mixed_nonkey_fds(S, p, mk))))
    return out


def main():
    name = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    R, sigma, keys = sets24.load(name)
    ctx = a2.Ctx(R, sigma, keys)
    iv = Interval(ctx)
    F = full_pool(ctx) if len(R) <= EXH else None
    res = {"name": name, "R": len(R), "sigma": len(sigma), "full_pool": len(F) if F else None, "cases": []}
    t_all = time.perf_counter()
    for p in PS:
        for s in range(n):
            hot = b.levels(sigma, p, s)
            t0 = time.perf_counter()
            h = a2.Hot(ctx, hot)
            wE = a2.w_pool(ctx, h)
            thE = a2.fd_threshold(ctx, wE)
            memo = {}
            rec = {"p": p, "seed": s, "theta_E": thE}
            if thE == 0:
                rec.update(cert=True, bcnf=True, theta_nu=0)
            else:
                cert, status = certify(ctx, wE, thE, iv, hot, memo)
                fails = cert is False
                rec.update(bcnf=False, cert=cert, checked=len(status),
                           undecided=sum(v is None for v in status.values()))
                if fails and EXACT_NU:
                    rec["theta_nu"], rec["theta_nu_undecided"] = theta_nu(ctx, wE, thE, iv, hot, memo)
                elif rec["cert"]:
                    rec["theta_nu"] = thE
            rec["cert_s"] = time.perf_counter() - t0
            if F is not None and thE == 0:
                rec["theta_F"] = 0
            elif F is not None:
                hF = {S: (0 if not crit else h(S) if S in ctx.prep["nonkey"] else
                          b.schema_hot(S, P, hot, b.coolest_nonkey_fds(S, P, mk, hot)))
                      for S, P, mk, crit in F}
                wF = {}
                for S, P, _, _ in F:
                    for fd in P:
                        if hF[S] < wF.get(fd, float("inf")):
                            wF[fd] = hF[S]
                rec["theta_F"] = a2.fd_threshold(ctx, wF)
            res["cases"].append(rec)
            print(f"{name} p={p} s={s}: theta_E={thE} cert={rec['cert']} theta_nu={rec.get('theta_nu')} "
                  f"theta_F={rec.get('theta_F')} undecided={rec.get('undecided')} ({rec['cert_s']:.2f}s)",
                  flush=True)
    res["s"] = time.perf_counter() - t_all
    json.dump(res, open(os.path.join(HERE, f"rq7_{name}.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
