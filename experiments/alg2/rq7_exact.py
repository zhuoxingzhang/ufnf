"""RQ7: decides theta*_F exactly by the search of App. D in the cases where the certificate fails.

Usage: python rq7_exact.py NAME:P:SEED ...      -> rq7_exact.json; RQ7_WORKERS processes (default 1)"""
import json, os, sys, time
import alg2 as a2
import baselines as b
import rq7_cert as e2
import sets24

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "rq7_exact.json")


class Bits:
    """Bitmask view of one FD set: global closures (cached) and the 3NF test of a subschema."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.F = [ctx.fdmask[fd] for fd in ctx.sigma]
        self.U = [l | r for l, r in self.F]
        self._cl = {}

    def closure(self, x):
        if x not in self._cl:
            y, changed = x, True
            while changed:
                changed = False
                for l, r in self.F:
                    if l & ~y == 0 and r & ~y:
                        y |= r
                        changed = True
            self._cl[x] = y
        return self._cl[x]

    def within(self, S):
        return [f for f, u in zip(self.F, self.U) if u & ~S == 0]

    def is_3nf(self, S):
        fds = self.within(S)
        sk = lambda K: S & ~self.closure(K) == 0
        need = 0
        for l, r in fds:
            if not sk(l):
                need |= r
        if not need:
            return True
        attrs = [1 << a for a in range(S.bit_length()) if S >> a & 1]

        def minimize(K):
            for a in attrs:
                if K & a and sk(K & ~a):
                    K &= ~a
            return K

        keys = [minimize(S)]
        primes, i = keys[0], 0
        while i < len(keys):
            if need & ~primes == 0:
                return True
            K = keys[i]
            i += 1
            for l, r in fds:
                K2 = l | (K & ~r)
                if not any(k & ~K2 == 0 for k in keys):
                    k = minimize(K2)
                    keys.append(k)
                    primes |= k
        return need & ~primes == 0


def frozen(mask):
    return frozenset(a for a in range(mask.bit_length()) if mask >> a & 1)


WORKERS = int(os.environ.get("RQ7_WORKERS", "1"))   # processes for the U enumeration (fork; 1 = sequential)
CHUNK = 1 << 12
_G = {}


def _scan(lo_hi):
    """Worker: the U with index in [lo, hi) of the current witness; (S, h) of the first cool 3NF schema or None."""
    lo, hi = lo_hi
    g = _G
    memo = {}
    for u in range(lo, hi):
        S = g["tm"]
        for i, a in enumerate(g["out"]):
            if u >> i & 1:
                S |= 1 << a
        if g["bits"].is_3nf(S):
            hs = e2.h_of(frozen(S), g["ctx"].sigma, g["hot"], memo)
            if hs < g["theta"]:
                return S, hs, hi - lo
    return None, None, hi - lo


def exact_cool(ctx, bits, iv, fd, theta, hot, memo, log):
    """A 3NF schema S >= XA with h(S) < theta, or None (exhaustive over witnesses and U <= R - X+)."""
    X, A = fd
    Xp = ctx.xplus(X)
    gen, _ = iv.members(fd)
    base = iv.sub_sigma(Xp)
    wit = sorted((e2.h_of(T, base, hot, memo), sorted(T)) for T in gen)
    wit = [(v, frozenset(T)) for v, T in wit if v < theta]
    out = sorted(ctx.R - Xp)
    tried, t0 = 0, time.perf_counter()
    for v, T in wit:
        _G.update(tm=sum(1 << a for a in T), out=out, bits=bits, ctx=ctx, hot=hot, theta=theta)
        n = 1 << len(out)
        chunks = [(lo, min(n, lo + CHUNK)) for lo in range(0, n, CHUNK)]
        if WORKERS > 1 and len(chunks) > 1:
            import multiprocessing as mp
            with mp.get_context("fork").Pool(WORKERS) as pool:
                for S, hs, k in pool.imap_unordered(_scan, chunks):
                    tried += k
                    if S is not None:
                        pool.terminate()
                        log.append({"witness_h": v, "S": sorted(frozen(S)), "h": hs, "tried": tried})
                        return frozen(S)
        else:
            for c in chunks:
                S, hs, k = _scan(c)
                tried += k
                if S is not None:
                    log.append({"witness_h": v, "S": sorted(frozen(S)), "h": hs, "tried": tried})
                    return frozen(S)
    log.append({"witnesses": len(wit), "outside": len(out), "tried": tried, "s": time.perf_counter() - t0})
    return None


def certify_exact(ctx, bits, wE, thE, iv, hot, memo):
    """rq7_cert.certify with the exact test: True iff the FDs with w_F < theta_E do not imply Sigma."""
    low = [fd for fd in ctx.sigma if wE[fd] < thE]
    cand = [fd for fd in ctx.sigma if wE[fd] >= thE]
    status, found, log = {}, {}, []

    def cool(fd):
        if fd not in status:
            v = e2.nu(fd, iv, hot, memo, below=thE)
            if v is None or v >= thE:
                status[fd] = False
            else:
                S = exact_cool(ctx, bits, iv, fd, thE, hot, memo, log)
                status[fd] = S is not None
                if S is not None:
                    found[fd] = S
        return status[fd]

    base = ctx.mask(low)
    targets = [fd for fd in ctx.sigma if not ctx.implies(low, [fd])]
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
            grown = False
            for fd in cand:
                if status.get(fd, True) is not False and ctx.fdmask[fd][0] & ~x == 0 and ctx.fdmask[fd][1] & ~x:
                    if cool(fd):
                        extra.append(ctx.fdmask[fd])
                        grown = True
            if not grown or x & B:
                break
        if not x & B:
            return True, status, found, log
    return False, status, found, log


def main():
    res = json.load(open(OUT)) if os.path.exists(OUT) else {}
    loaded = {}
    for arg in sys.argv[1:]:
        name, p, s = arg.split(":")
        p, s = float(p), int(s)
        if name not in loaded:
            e2.STRUCT.clear()                    # its cache is keyed by attribute set only, so one FD set at a time
            loaded.clear()
            R, sigma, keys = sets24.load(name)
            ctx = a2.Ctx(R, sigma, keys)
            loaded[name] = (ctx, e2.Interval(ctx), Bits(ctx))
        ctx, iv, bits = loaded[name]
        hot = b.levels(ctx.sigma, p, s)
        t0 = time.perf_counter()
        wE = a2.w_pool(ctx, a2.Hot(ctx, hot))
        thE = a2.fd_threshold(ctx, wE)
        memo = {}
        ok, status, found, log = certify_exact(ctx, bits, wE, thE, iv, hot, memo)
        rec = {"theta_E": thE, "optimal": ok, "checked": len(status), "cool": sum(status.values()),
               "found": {f"{sorted(fd[0])}->{sorted(fd[1])}": sorted(S) for fd, S in found.items()},
               "log": log, "s": time.perf_counter() - t0}
        res[arg] = rec
        json.dump(res, open(OUT, "w"), indent=1)
        print(f"{arg}: theta_E={thE} theta*_F {'=' if ok else '<'} theta_E, checked {len(status)} FDs, "
              f"{rec['cool']} cool in 3NF ({rec['s']:.1f}s) {log}", flush=True)


if __name__ == "__main__":
    main()
