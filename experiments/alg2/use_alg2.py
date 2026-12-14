"""Runs an RQ script of experiments/ with UFNF = Algorithm 2, on the shared engine of fastsyn.py.

Usage: python use_alg2.py SCRIPT [args]      e.g. python use_alg2.py ../rq4.py 50 breast
The output file of the script is written to this folder."""
import os, runpy, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import baselines as b
import fastsyn as fs

_eng, _last = {}, [None]
_metrics = b.decomp_metrics


def engine(R, sigma, keys, prep):
    e = _eng.get(id(sigma))
    if e is None or e.sigma is not sigma:
        e = _eng[id(sigma)] = fs.Engine(R, sigma, keys, prep)
    return e


def synthesize(R, sigma, keys, mode, hot=None, prep=None):
    e = engine(R, sigma, keys, prep)
    _last[0] = e
    D = e.ufnf(hot or {}) if mode == "ufnf" else e.synthesize(mode)
    return fs.as_design(e, D)


def decomp_metrics(D, hot):
    e = _last[0]
    if e is None or any(S not in e.prep["proj"] and not any(k <= S for k in e.keys) for S, _ in D):
        return _metrics(D, hot)
    return fs.metrics(e, [S for S, _ in D], hot or {})


b.synthesize, b.decomp_metrics = synthesize, decomp_metrics

if __name__ == "__main__":
    script = os.path.abspath(sys.argv[1])
    sys.argv = sys.argv[1:]
    sys.path.insert(0, os.path.dirname(script))
    main = runpy.run_path(script, run_name="rq_alg2").get("main")
    if main:                                               # a script without main() has run on loading
        g = main.__globals__
        if "OUT" in g:                                     # results go to this folder
            g["OUT"] = os.path.join(HERE, os.path.basename(g["OUT"]))
        main()
