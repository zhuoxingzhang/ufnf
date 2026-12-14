"""RQ7, Time column of Tab. 4 in the cases where the certificate fails.

Usage: python rq7_failtime.py NAME ...      -> rq7_failtime.json"""
import json, os, sys, time
import alg2 as a2
import baselines as b
import rq7_cert as e2
import sets24

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "rq7_failtime.json")


def main():
    res = json.load(open(OUT)) if os.path.exists(OUT) else {}
    for name in sys.argv[1:]:
        d = json.load(open(os.path.join(HERE, f"rq7_{name}.json")))
        fails = [(c["p"], c["seed"]) for c in d["cases"] if c["cert"] is False]
        R, sigma, keys = sets24.load(name)
        ctx = a2.Ctx(R, sigma, keys)
        iv = e2.Interval(ctx)
        out = []
        for p, s in fails:
            hot = b.levels(sigma, p, s)
            t0 = time.perf_counter()
            h = a2.Hot(ctx, hot)
            wE = a2.w_pool(ctx, h)
            thE = a2.fd_threshold(ctx, wE)
            cert, _ = e2.certify(ctx, wE, thE, iv, hot, {})
            dt = time.perf_counter() - t0
            out.append({"p": p, "seed": s, "cert": cert, "s": dt})
            print(f"{name} p={p} s={s}: cert={cert} decided in {dt:.2f}s", flush=True)
        res[name] = out
        json.dump(res, open(OUT, "w"), indent=1)


if __name__ == "__main__":
    main()
