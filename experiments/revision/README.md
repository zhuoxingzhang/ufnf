# Additional analyses

Scripts behind the analyses of Sections 3.4, 4, 5.4 (RQ2) and 5.7 (RQ5). All of them are offline
(standard library only, no database) and import `../baselines.py`. Unless stated otherwise they use
the RQ2 workload: skew `p` in {0.2, 0.5, 1.0}, seeds 0-9, that is, 30 hotness maps per benchmark and
330 cases over the eleven benchmarks.

| script | paper | what it computes | result |
|---|---|---|---|
| `classes_stats.py` | Sec. 3.4 | sizes of determinant classes over all critical candidate subschemata of an FD set: members and candidates per class, candidates per subschema, number of minimal covers to compare | over 24 FD sets: at most 9 members and 16 candidates per class, 41 candidates per subschema, 64 minimal covers; `diabetic` has 477 of 692,837 classes with more than 18 candidates |
| `example44_check.py` | Example D.1 | verifies every claim of the example | all hold |
| `opt_bruteforce.py` | Sec. 4 (Beyond synthesis) | on random schemata with 5 or 6 attributes: the maximum 3NF-Hotness of Alg. 2 against the optimum over all lossless, dependency-preserving 3NF decompositions | of 265,000 schemata, Alg. 2 returns a critical schema for 73,658, and a decomposition outside the synthesis space is cooler for 6; none within the synthesis space |
| `opt_bench.py` | RQ2 (Beyond synthesis) | the same comparison on the benchmarks whose subschemata can be enumerated (`abalone`, `breast`, `bridges`, `echo`, `pdbx`) | equal in 150 of 150 cases |
| `heuristic.py` | Sec. 4 (When can UFNF help?), RQ2 (Scope) | the designer's check on the 110 cases at `p = 0.5` | 20 cases in BCNF, UFNF lowers the maximum in 23, the check flags 31 |
| `maxtot_all.py` | RQ2 (Maximum versus total) | maximum and total level of UFNF and iConf on all 330 cases | total of UFNF lower in 182 cases, higher in 4 (all at `p = 1`) |
| `mintotal.py` | RQ2 (Maximum versus total) | designs of minimum total level, by branch and bound over the critical schemata | UFNF attains the minimum total in 147 of 150 cases on the five small benchmarks |
| `rescale.py`, `renumber_cases.py` | RQ5 (Re-numbering of levels), Table 5 | UFNF designs from re-numbered levels, evaluated under the true levels (means, and per-case values) | the maximum changes in 26 of 770 cases |
| `ties_variants.py`, `ties_ufnf_only.py` | Sec. 4 (Ties) | effect of finer tie rules on the designs of UFNF and iConf | the maximum of UFNF changes in none of the 330 cases |

```bash
cd experiments/revision
python example44_check.py
python opt_bruteforce.py 5 150000 11       # N_ATTRS N_INSTANCES [SEED] [LEVELS]
python opt_bench.py abalone breast bridges echo pdbx
python heuristic.py
python maxtot_all.py
python mintotal.py abalone breast bridges echo pdbx
python rescale.py && python renumber_cases.py
python ties_variants.py abalone breast bridges echo pdbx
python classes_stats.py routes tpch-part    # named FD sets; without names all of them (diabetic and fd-red take long)
```

The random-schema search of `opt_bruteforce.py` was run as `5 150000 11`, `5 100000 12 1,10` (levels 1 and 10
only) and `6 15000 13`, which gives the 265,000 schemata above.
