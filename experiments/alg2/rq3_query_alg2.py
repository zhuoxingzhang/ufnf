"""Setup of Tab. 2: the query study of ../rq3_query.py with UFNF = Algorithm 2 (expert map).

usage: rq3_query_alg2.py plan | drop_stale | build | run [QUERY ...]
MySQL access: MYSQL_BIN, MYSQL_USER, MYSQL_PWD."""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]
import baselines as bl
import alg2 as a2
import rq3_query as rq

_fd_level = rq.decompositions
rq.OUT = os.path.join(HERE, "rq3q", "rq3_query_alg2.json")


def decompositions():
    R, sigma, name, keys, D = _fd_level()
    hot = {}
    for lhs, rhs in sigma:
        if len(lhs) <= 2:
            lv = rq.LEVEL.get(name[next(iter(rhs))], 1)
            if lv > 1:
                hot[(lhs, rhs)] = lv
    D["ufnf"] = a2.alg2(a2.Ctx(R, sigma, keys, bl.prepare(sigma)), hot)[0]
    return R, sigma, name, keys, D


rq.decompositions = decompositions


def drop_stale():
    _, _, frag_sets = rq.cmd_plan(verbose=False)
    keep = {rq.frag_table(XA) for XA in frag_sets["iconf"] | frag_sets["ufnf"]}
    have = set(rq.mysql_run(f"SHOW TABLES IN {rq.EXP_DB};").split())
    for t in sorted(have - keep):
        rq.mysql_run(f"DROP TABLE {rq.EXP_DB}.{t};")
        print(f"dropped {t}")
    print(f"kept {len(have & keep)}, to build {len(keep - have)}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "plan"
    {"plan": rq.cmd_plan, "drop_stale": drop_stale, "build": rq.cmd_build, "run": rq.cmd_run}[cmd]()
