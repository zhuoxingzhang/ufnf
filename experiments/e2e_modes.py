"""Update modes and their frequencies from consecutive snapshots, and the exact replay of the observed
updates on a decomposition."""
import math
from collections import Counter
import numpy as np
import baselines as bl
from e2e_tane import rowkey


class Window:
    """Snapshots aligned by entity: global integer codes per attribute, rows sorted by entity id."""

    def __init__(self, snaps, m):
        self.m = m
        eid, dic = {}, [dict() for _ in range(m)]
        self.ids, self.codes = [], []
        for snap in snaps:
            ents = list(snap)
            ids = np.array([eid.setdefault(e, len(eid)) for e in ents], dtype=np.int64)
            M = np.zeros((len(ents), m), dtype=np.int64)
            for a in range(m):
                d = dic[a]
                M[:, a] = [d.setdefault(snap[e][a], len(d)) for e in ents]
            order = np.argsort(ids)
            self.ids.append(ids[order])
            self.codes.append(M[order])
        self.card = [max(len(d), 1) for d in dic]
        self.null = np.array([d.get(None, -1) for d in dic], dtype=np.int64)
        self.T = len(snaps)

    def step(self, t):
        """Old and new rows of the entities present in snapshots t-1 and t; #inserted, #deleted."""
        a, b = self.ids[t - 1], self.ids[t]
        common, ia, ib = np.intersect1d(a, b, assume_unique=True, return_indices=True)
        return self.codes[t - 1][ia], self.codes[t][ib], len(b) - len(common), len(a) - len(common)


def mine(win, steps, sigma, R, null_distinct=False, is_key=None):
    """Statements per mode (fewest-statement attribution) over the given steps. With null_distinct, a row
    whose X-value contains a null forms a group of its own, as under the null semantics of the FD benchmark.

    Returns (stm, stm_all, stats): stm[(lhs, A)] counts the statements attributed to mode lhs -> A,
    stm_all[(lhs, A)] counts every refreshed lhs-group, stats holds cell and statement totals."""
    det = {}
    for lhs, rhs in sigma:
        det.setdefault(next(iter(rhs)), []).append(lhs)
    if is_key is None:                                    # superkey test per determinant, reusable across calls
        is_key = {X: bl.is_superkey(X, R, sigma) for X in {lhs for lhs, _ in sigma}}
    stm, stm_all, st = Counter(), Counter(), Counter()
    for t in steps:
        O, N, ins, dele = win.step(t)
        n = len(O)
        st["steps"] += 1
        st["inserted"] += ins
        st["deleted"] += dele
        st["persisting"] += n
        if not n:
            continue
        cache = {}

        def groups(X):
            if X not in cache:
                cols = sorted(X)
                _, g = np.unique(rowkey(O, cols, win.card), return_inverse=True)
                g = g.ravel()
                if null_distinct:
                    nul = (O[:, cols] == win.null[cols]).any(axis=1)
                    if nul.any():
                        g = g.copy()
                        g[nul] = g.max() + 1 + np.arange(int(nul.sum()))
                cache[X] = (g, np.bincount(g), np.all(O[:, cols] == N[:, cols], axis=1))
            return cache[X]

        keycell = np.zeros(n, dtype=bool)
        for A in range(win.m):
            ch = O[:, A] != N[:, A]
            nch = int(ch.sum())
            if not nch:
                continue
            st["cells"] += nch
            best = np.zeros(n, dtype=np.int64)
            info = []
            for X in det.get(A, []):
                if is_key[X]:
                    continue
                g, size, unchanged = groups(X)
                cand = ch & unchanged
                if not cand.any():
                    continue
                refreshed = np.unique(g[cand])
                stale = np.unique(g[unchanged & ~ch])
                st["nonuniform_groups"] += np.intersect1d(refreshed, stale, assume_unique=True).size
                gs = size[g]
                best = np.maximum(best, np.where(cand, gs, 0))
                info.append((X, g, gs, cand))
                stm_all[(X, A)] += refreshed.size
            for X, g, gs, cand in info:
                sel = cand & (gs == best) & (best >= 2)
                if sel.any():
                    k = np.unique(g[sel]).size
                    stm[(X, A)] += k
                    st["statements_nonkey"] += k
            red = ch & (best >= 2)
            st["cells_nonkey"] += int(red.sum())
            keycell |= ch & ~red
        st["statements_key"] += int(keycell.sum())
        st["entities_changed"] += int((O != N).any(axis=1).sum())
    return stm, stm_all, st


def level(c, top=10):
    return min(top, 1 + math.ceil(math.log2(c + 1)))


def levels(stm, top=10):
    """Hotness map in the baselines format: {(lhs, frozenset({A})): level} for refreshed modes."""
    return {(X, frozenset({A})): level(c, top) for (X, A), c in stm.items() if c > 0}


def replay(win, steps, designs, detail=None):
    """Rows touched per design and step when every fragment tracks the updated relation.
    designs: {name: list of attribute sets (frozensets)}. A dict passed as detail receives,
    for every distinct fragment, its rows touched per step."""
    out = {name: [] for name in designs}
    for t in steps:
        O, N, _, _ = win.step(t)
        n = len(O)
        both = np.concatenate([O, N])
        changed = set(np.flatnonzero((O != N).any(axis=0)).tolist())
        memo = {}
        for name, D in designs.items():
            total = 0
            for S in D:
                if S not in memo and changed.isdisjoint(S):
                    memo[S] = 0                           # no column of S changed: its projection is unchanged
                if S not in memo:
                    k = rowkey(both, sorted(S), win.card)
                    ko, kn = np.unique(k[:n]), np.unique(k[n:])
                    memo[S] = max(np.setdiff1d(ko, kn, assume_unique=True).size,
                                  np.setdiff1d(kn, ko, assume_unique=True).size)
                total += memo[S]
            out[name].append(total)
        if detail is not None:
            for S, c in memo.items():
                detail.setdefault(S, []).append(c)
    return out
