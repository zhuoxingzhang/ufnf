# RQ6: end-to-end case with hotness mined from a released update log

This folder reproduces RQ6 (Sec. 5.8 of the paper). The hotness map is mined from the released update log
of OpenFlights, the designs of all algorithms are synthesized from it, and the later updates are replayed
on every design in MySQL. The scripts produce Figure 9, Table 3, Figure 3a, and the share of
semantics-preserving updates that RQ6 and Appendix F report.

Every algorithm returns one design: `baselines.synthesize` with the mined FDs and the mined hotness map.
`../alg2/rq6_alg2.py` runs the same pipeline with UFNF = Algorithm 2.

## Requirements

- Python 3.12. The FD mining (`../e2e_tane.py`) needs numpy 2.0 or later; every other script uses the
  standard library only.
- A clone of the OpenFlights repository, at `./openflights` or at the path in `OF_REPO`:
  `git clone https://github.com/jpatokal/openflights`. The scripts read its releases of
  `data/airports.dat` and `data/routes.dat` with `git show`. This folder ships no OpenFlights data, only
  mined FDs, counts of updates per mode, and measurements.
- MySQL 8.0 for the replays (`of_e2e.py build`, `of_e2e_trigger.py`), reached through `MYSQL_BIN` (default
  `mysql`), `MYSQL_USER` (default `root`), and `MYSQL_PWD`. The replay raises `innodb_buffer_pool_size` to
  1 GB for its run and restores 128 MB afterwards. Generated tables and SQL go to `OF_E2E_DIR` (default
  `./scratch`).

## Files

| File | Role |
|---|---|
| `of_build.py` | route relation of a release, FDs mined on the opening release, hotness of every mode graded on the mining window |
| `of_amplify.py` | the cells of the paper: mining window and later windows split, edits repeated 3, 9, or 27 times, levels re-numbered by l^2, 2^l, l^3 |
| `of_e2e.py` | the design of every algorithm, and its tables in MySQL |
| `of_e2e_trigger.py` | replays the semantics-preserving updates with minimal keys declared UNIQUE and non-key FDs checked by triggers, timed in the server |
| `of_rq6_skew.py` | Figure 9 (update frequency of every mode) |
| `of_rq6_figure.py` | Figure 3a and the count rows of Table 3 |
| `rq6_share.py` | share of the observed updates that are semantics-preserving updates of some mined FD |
| `meta_*.json`, `fds_*.json`, `hot_*.json` | cell descriptions, mined FDs, graded modes of `2f2_geo` and its seven cells |
| `e2e_trigger_*.json` | measured replays (variant `trig`; the observed cell three times) |

## Cells

The FDs are mined on the release 2f2bd0d (2011-05-27), and hotness is graded on the window up to 3acb1aa
(2011-11-28). The later windows run over the eleven following releases up to 2019-05-13; the truncated
release 74e71d2 is skipped.

| Tag | Workload of the later windows | Paper |
|---|---|---|
| `2f2_geo_obs_oos1` | the released log | Table 3 (original), Figure 3a at x1 |
| `2f2_geo_x3_oos1`, `_x9_oos1`, `_x27_oos1` | every edit repeated 3, 9, 27 times | Figure 3a (left) |
| `2f2_geo_sq_oos1t`, `_exp2_oos1t`, `_cube_oos1t` | levels of the later windows re-numbered by l^2, 2^l, l^3 | Table 3, Figure 3a (right) |

## Reproducing

From the measured replays, without the clone or a database:

```bash
python of_rq6_skew.py        # Figure 9 and the shares that RQ6 quotes
python of_rq6_figure.py      # Figure 3a, the count rows of Table 3, the ratios that RQ6 quotes
```

The full pipeline (clone required; the last two steps require MySQL):

```bash
python of_build.py build 2f2_geo 2f2bd0d 3acb1aa geo
python of_build.py hot 2f2_geo
python of_amplify.py prepare 2f2_geo obs x3 x9 x27 --test-from=1
python of_amplify.py prepare 2f2_geo sq exp2 cube --test-from=1 --workload=test
python rq6_share.py
python of_e2e.py designs TAG                       # offline: the design of every algorithm
python of_e2e_trigger.py TAG dry                   # offline: declared constraints and statement counts
python of_e2e.py build TAG                         # per cell: load the designs
python of_e2e_trigger.py TAG trig                  # per cell: timed replay -> e2e_trigger_TAG.json
```
