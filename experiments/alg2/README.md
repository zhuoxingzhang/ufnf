# Experiments with Algorithm 2

UFNF in these scripts is Algorithm 2 (Sec. 4.3) over the elementary pool; the baselines are those of
`../baselines.py`. Run every command from this folder with Python 3.12. numpy is needed by `rq3_tpch_scale.py`
and `../e2e_tpch/`. MySQL is reached through `MYSQL_BIN`, `MYSQL_USER` and `MYSQL_PWD`.

| Result | Commands |
|---|---|
| Tab. 1 (RQ2) | `python rq2_alg2.py DATASET` for each dataset, then `python rq2_report.py`; Time rows: `python rq2_time.py`, `python rq2_prep_time.py` |
| Uniform map (Sec. 4.3) | `python uniform_iconf.py` |
| Propagation-aware load (Sec. 4.5, App. F) | `python propagation_load.py` |
| Designer's check (Sec. 4.6, App. E) | `python designer_check.py` |
| Minimum total level (App. F) | `python rq2_mintotal.py` |
| Fig. 2a, b (RQ3) | `python rq3_ctrl_alg2.py`, with `--wall` for the MySQL times |
| Fig. 2c, d (RQ3) | `python rq3_tpch_scale.py export`, `distinct`, `pick`, `tuples`, `time`, `report` |
| Tab. 2 (RQ3, queries) | `python rq3_query_alg2.py plan`, `build`; `python rq3_query_cost.py plan`, `pick`, `build`, `run`, `report` |
| Fig. 5 (RQ4) | `python use_alg2.py ../rq4.py 50 DATASET` |
| Fig. 6 (RQ5) | `python use_alg2.py ../rq5_robust.py` |
| Tab. 5 (re-numbering) | `python use_alg2.py ../revision/renumber_cases.py` |
| Tab. 3, Fig. 3a (RQ6, OpenFlights) | `python rq6_alg2.py designs TAG`, `build TAG`, `trigger TAG trig`; all later edits: `python rq6_all_edits.py dry TAG`, `run TAG`, `report FILE ...` |
| Fig. 3b (RQ6, TPC-H) | `python rq6_tpch.py export`, `count`, `hot`, `gen`, `build`, `check`, `run` |
| Tab. 4 (RQ7) | `python rq7_cert.py NAME` for each FD set of `sets24.py`, `python rq7_exact.py NAME:P:SEED ...`, `python rq7_relay.py`, `python rq7_failtime.py NAME ...`, then `python rq7_report.py` |

The cells `TAG` of RQ6 are those of `../rq6_openflights/` (`2f2_geo_obs_oos1`, `2f2_geo_x3_oos1`, ...), whose
README describes the OpenFlights data and the replay.

Design switches:

- `RQ6_DESIGNS`: `stored` (default), `time` or `history`; the designs of `time` and `history` are in `rq6_designs/`,
  and `rq6_time_pick.py` recomputes those of `time`.
- `SCALE_DESIGNS` (`rq3_tpch_scale.py`): `stored` (default) or `time`.
- `TPCH_DESIGNS` (`rq6_tpch.py`): `stored` (default) or `worst`, with `python rq6_tpch.py worst` before `count`.

Other files: `alg2.py` (Algorithm 2 and its measures; `python alg2.py` runs the running example), `fastsyn.py` (all
algorithms on one engine, for timing), `use_alg2.py` (runs a script of `../` with UFNF = Algorithm 2), `sets24.py`
(the FD sets of App. C and the relay family), `gated.py` with `../classadv.py` (designs for other orders of the FDs).
