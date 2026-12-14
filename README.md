# 3NF Synthesis Optimized for Distributions of Update Frequencies

Reproducibility artifact for the paper *"3NF Synthesis Optimized for Distributions of Update Frequencies"* by Zhuoxing Zhang and Sebastian Link (SIGMOD 2027), which introduces the **Update-Frequency-Aware Normal Form
(UFNF)** and an accompanying normalization algorithm suite.

UFNF characterizes lossless, dependency-preserving 3NF decompositions by the
*update hotness* of the attributes refreshed by their non-key functional
dependencies (FDs), and selects the decomposition that minimizes the worst-case
difficulty of semantics-preserving updates. This repository contains a
self-contained Python reimplementation of the normalization baselines
(classical 3NF synthesis, BCNF cover, `conf`, the state-of-the-art `iConf`) and
of UFNF, together with the benchmark FD datasets and the scripts that produce
the tables and figures of the experimental section.

## Full version of the paper

[UFNF-full.pdf](UFNF-full.pdf) is the full version of the paper. Its appendix holds all proofs (App. A), the rules for
obtaining hotness maps (App. B), the class statistics (App. C), the search beyond synthesis (App. D), the check for the
designer (App. E), and the additional experimental results (App. F). Figure and table numbers in this repository refer to it.

## Requirements

- **Python 3.12** for the experiments; numpy 2.0 or later only for the FD
  mining of the end-to-end case (RQ6).
- *(Optional)* **MySQL 8.0** for the operational experiments (RQ1, RQ3, RQ6), which
  time real update statements. These require a local server populated with the
  benchmark tables and are not runnable from this repository alone (see below).

## Layout

```
experiments/          Python suite (stdlib only, except the FD mining of RQ6)
  baselines.py          FD primitives + one synthesis engine, five modes
                        (synthesis, bccover, conf, iconf, UFNF); run directly
                        for a self-check on the running example. 3NF-Hotness is
                        computed on exact coolest covers (coolest_nonkey_fds,
                        per-determinant-class search); the SOTA's greedy
                        nonredundant cover is kept as mixed_nonkey_fds. The search
                        runs under a budget of 2^18 subsets per class (Sec. 3.4),
                        which is never exhausted on the FD sets of the paper.
  verify_coolest.py     Brute-force verification of the coolest-cover engine on
                        every subschema synthesized by any mode over the RQ2
                        workloads, plus greedy-vs-coolest deviation statistics.
  rq2.py, rq2_time.py   RQ2: logical 3NF-Hotness metrics table + decomposition times.
  rq4.py                RQ4: scaling coordinates.
  rq1_*.py              RQ1: end-to-end update-cost experiments (require MySQL).
  rq3_ctrl.py           RQ3: operational UFNF-vs-iConf comparison (requires MySQL).
  rq3_query.py          RQ3 (query side): rewrites the TPC-H queries onto the
                        iConf and UFNF decompositions of lineitem and times them
                        (requires MySQL with a populated TPC-H database);
                        `plan` mode runs offline and prints the rewrite plans.
  rq5_robust.py         RQ5: robustness to mis-estimated hotness (noise,
                        inversion, and one-sided under-/overestimation
                        corruption models; no database needed).
  mini_study.py         Introduction mini-study (Fig. 4): whole-workload update
                        cost of two decompositions D1 vs D2 (requires MySQL).
  revision/             Additional offline analyses (Secs. 3.4, 4, 5.4, 5.7): sizes of
                        determinant classes, Example D.1, optimality beyond the
                        synthesis space, the designer's check, maximum versus total
                        level, re-numbering of levels, tie rules. See its README.
  rq6_openflights/      RQ6: hotness mined from the released update log of
                        OpenFlights, the design of every algorithm synthesized
                        from it, and the later updates replayed in MySQL
                        (Figures 3a and 9, Table 3). Needs a clone of the
                        OpenFlights repository; the measured replays regenerate
                        the figures offline. See its README.
  e2e_tane.py           FD mining over snapshots (TANE; used by rq6_openflights/).
  alg2/                 The experiments with UFNF = Algorithm 2 (Tables 1-4 and 6,
                        Figures 2, 3, 7, 8). See its README.
  e2e_tpch/             TPC-H order lifecycle and its update timing (used by
                        alg2/rq6_tpch.py).
  e2e_modes.py          Update modes from consecutive snapshots (used by e2e_tpch/).
  classadv.py           Designs for other orders of the FDs (used by alg2/gated.py).
FD/                   Mined FDs (atomic closures, JSON) for 19 relations: the benchmarks
                      of the paper and the further FD sets of the class statistics.
  FD on Complete/FD/                              complete-data relations
  FD on Incomplete/FD on NULL UNCERTAINTY/FD/     incomplete-data (null-uncertainty) relations
TPCH/                 TPC-H assets:
  tpch-fds/*-fds.txt           FDs mined from the eight TPC-H tables; lineitem-fds.txt
                               drives rq3_query.py (1-based column ids in the
                               COLUMN section)
  tpch-query-sql/q*.sql        the 22 TPC-H queries
```

## Reproducing the logical results (no database needed)

```bash
cd experiments
python baselines.py        # self-check: losslessness, dependency preservation,
                           # and the mode-bound hotness separation (UFNF=2 vs iConf=8)
python rq2.py              # RQ2 metrics table (LaTeX)
python rq2_time.py         # RQ2 per-dataset decomposition times
python rq4.py              # RQ4 coordinates
python rq5_robust.py       # RQ5 robustness curves (fig coordinates)
python rq3_query.py plan   # RQ3 query-side rewrite plans (offline part)
python verify_coolest.py   # brute-force check of the coolest-cover engine
```

The figures of RQ6 are regenerated offline from the measured replays by
`python of_rq6_skew.py` and `python of_rq6_figure.py` in
`experiments/rq6_openflights/`; its [README](experiments/rq6_openflights/README.md)
gives the full pipeline.

The additional analyses of `experiments/revision/` are offline as well; its
[README](experiments/revision/README.md) lists every script with the section of
the paper it supports, the command, and the result.


The benchmark datasets are discovered relative to the repository root. To point
the code at a different dataset directory, set `UFNF_FD_DIR`.

## Reproducing the operational results (MySQL required)

The RQ1 and RQ3 scripts build/load tables and time update statements against a
MySQL database. Configure access through environment variables:

```bash
export MYSQL_BIN=/path/to/mysql      # defaults to `mysql` on PATH
export MYSQL_USER=root               # optional; scripts default to root
export MYSQL_PWD=your_password       # read natively by the mysql client
python rq1_run.py                    # etc.
```

`rq3_query.py` additionally expects a database `tpch` holding the eight TPC-H
tables (it reads them and materializes fragments into a scratch schema
`tpch_qx`): run `plan` / `build` / `run` in that order.

Because these experiments depend on a locally populated database, they
are provided for transparency and are not expected to run out of the box in a
fresh environment.

## Data

The `FD/` directory contains the mined functional dependencies of 19
relations, encoded as atomic closures in JSON (attributes are integers; each
file lists the schema arity `R`, the FDs `fds`, and the minimal `keys`). The
algorithms split every multi-RHS FD into single-RHS atomic FDs on load. Only the
atomic closures under `FD/` are used; non-redundant cover variants are omitted
because all algorithms coincide on them.

## License

Released under the MIT License; see [LICENSE](LICENSE).
