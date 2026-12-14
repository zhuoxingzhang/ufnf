"""RQ7, relay family of Sec. 4.4 under the uniform map, k = 3-6, with and without Z: theta*_E, theta_nu,
theta*_F (|R| <= 13) and h(R).

Usage: python rq7_relay.py"""
import alg2 as a2
import baselines as b
import rq7_cert as e2
import sets24


def main():
    for z in (True, False):
        for k in (3, 4, 5, 6):
            name = f"hub{k}" + ("" if z else "n")
            R, sigma, keys = sets24.load(name)
            ctx = a2.Ctx(R, sigma, keys)
            hot = {fd: 1 for fd in sigma}
            h = a2.Hot(ctx, hot)
            thE = a2.fd_threshold(ctx, a2.w_pool(ctx, h))
            iv, memo = e2.Interval(ctx), {}
            nu = {fd: e2.nu(fd, iv, hot, memo) for fd in sigma}
            thnu = a2.fd_threshold(ctx, {f: (v if v is not None else 0) for f, v in nu.items()})
            thF = None
            if len(R) <= e2.EXH:
                wF = {}
                for S, P, mk, crit in e2.full_pool(ctx):
                    v = b.schema_hot(S, P, hot, b.coolest_nonkey_fds(S, P, mk, hot)) if crit else 0
                    for fd in P:
                        wF[fd] = min(wF.get(fd, v), v)
                thF = a2.fd_threshold(ctx, wF)
            hR = h(frozenset(R))
            print(f"{name:6s} |R|={len(R):2d} |Sigma|={len(sigma):3d} theta_E={thE:3d} theta_nu={thnu:3d} "
                  f"theta_F={thF} h(R)={hR} 3NF(R)={e2.is_3nf(frozenset(R), sigma)} "
                  f"undecided_nu={sum(v is None for v in nu.values())}", flush=True)


if __name__ == "__main__":
    main()
