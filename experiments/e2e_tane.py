"""FD mining for the end-to-end case (RQ6): the minimal FDs that hold in EVERY snapshot of a window.

An FD belongs to the design's constraints only if it held throughout the window, so we mine the
minimal non-trivial FDs X -> A that are valid in every snapshot. The search is TANE's levelwise
lattice traversal with rhs+ candidate pruning [Huhtala et al., The Computer Journal 42(2), 1999].
TANE's key-pruning shortcut is omitted: key FDs are then output by the ordinary dependency step,
which keeps the search complete at the price of also visiting supersets of keys.

Validity: X -> A holds in every snapshot iff  sum_s |pi_X(R_s)| = sum_s |pi_XA(R_s)|,  since each
summand satisfies |pi_X(R_s)| <= |pi_XA(R_s)| with equality iff X -> A holds in R_s. Rows that recur
unchanged across snapshots are stored once with a snapshot-presence bitmask, so every count is one
sort of the distinct rows followed by a bitwise OR per group. Requires numpy 2.0 or later.
"""
import json, time
import numpy as np


def rowkey(M, cols, card):
    """int64 labels of the rows of M restricted to cols: equal restricted rows, equal labels."""
    k = M[:, cols[0]].astype(np.int64)
    bound = card[cols[0]]
    for a in cols[1:]:
        if bound * card[a] >= 1 << 62:
            _, k = np.unique(k, return_inverse=True)
            k = k.astype(np.int64).ravel()
            bound = int(k.max()) + 1
        k = k * card[a] + M[:, a]
        bound *= card[a]
    return k


class Versions:
    """The distinct rows of all snapshots, integer-coded per column, with presence bitmasks."""

    def __init__(self, snapshots, m):
        if len(snapshots) > 63:
            raise ValueError("at most 63 snapshots")
        pres = {}
        for s, rows in enumerate(snapshots):
            bit = 1 << s
            for r in rows:
                pres[r] = pres.get(r, 0) | bit
        rows = list(pres)
        self.m, self.n = m, len(rows)
        self.codes = np.zeros((self.n, m), dtype=np.int64)
        self.card = []
        for a in range(m):
            dic = {}
            self.codes[:, a] = [dic.setdefault(r[a], len(dic)) for r in rows]
            self.card.append(max(len(dic), 1))
        self.pres = np.array([pres[r] for r in rows], dtype=np.uint64)
        self.nonempty = bin(int(np.bitwise_or.reduce(self.pres))).count("1") if self.n else 0
        self._cache = {}

    def count(self, X):
        """sum over snapshots of the number of distinct X-values (X is an attribute bitmask)."""
        c = self._cache.get(X)
        if c is None:
            c = self._count(X)
            self._cache[X] = c
        return c

    def _count(self, X):
        cols = [a for a in range(self.m) if X >> a & 1]
        if not cols:
            return self.nonempty
        k = rowkey(self.codes, cols, self.card)
        order = np.argsort(k)
        ks = k[order]
        starts = np.flatnonzero(np.concatenate(([True], ks[1:] != ks[:-1])))
        ored = np.bitwise_or.reduceat(self.pres[order], starts)
        return int(np.bitwise_count(ored).sum())

    def keep_only(self, keep):
        self._cache = {X: c for X, c in self._cache.items() if X in keep or X == 0}


def tane(vers, verbose=False):
    """All minimal non-trivial FDs valid in every snapshot, as (lhs bitmask, rhs attribute)."""
    m = vers.m
    full = (1 << m) - 1
    cplus_prev = {0: full}
    fds, level, size, stats = [], [1 << a for a in range(m)], 1, []
    while level:
        t0 = time.time()
        cplus = {}
        for X in level:                                   # C+(X) = intersection over X \ {B}
            cp, Y = full, X
            while Y:
                b = Y & -Y
                Y ^= b
                cp &= cplus_prev[X ^ b]
            cplus[X] = cp
        for X in level:                                   # COMPUTE_DEPENDENCIES
            cp = cplus[X]
            cand = X & cp
            if cand:
                cx = vers.count(X)
                while cand:
                    b = cand & -cand
                    cand ^= b
                    if vers.count(X ^ b) == cx:           # X \ {A} -> A holds in every snapshot
                        fds.append((X ^ b, b.bit_length() - 1))
                        cp &= ~b & X
            cplus[X] = cp
        alive = [X for X in level if cplus[X]]            # PRUNE (rhs+ candidates only)
        aset = set(alive)
        blocks = {}
        for X in alive:
            blocks.setdefault(X & ~(1 << (X.bit_length() - 1)), []).append(X)
        nxt = []
        for Xs in blocks.values():                        # GENERATE_NEXT_LEVEL (prefix blocks)
            Xs.sort()
            for i, X in enumerate(Xs):
                for Y in Xs[i + 1:]:
                    Z = W = X | Y
                    ok = True
                    while W:
                        b = W & -W
                        W ^= b
                        if Z ^ b not in aset:
                            ok = False
                            break
                    if ok:
                        nxt.append(Z)
        stats.append({"level": size, "nodes": len(level), "alive": len(alive),
                      "fds": len(fds), "secs": round(time.time() - t0, 2)})
        if verbose:
            print("  TANE", stats[-1], flush=True)
        vers.keep_only(aset)
        cplus_prev = {X: cplus[X] for X in alive}
        level, size = nxt, size + 1
    return fds, stats


def bits(X):
    return [a for a in range(X.bit_length()) if X >> a & 1]


def to_sigma(fds):
    """baselines format: single-RHS atomic FDs (frozenset lhs, frozenset {rhs})."""
    return [(frozenset(bits(l)), frozenset({a})) for l, a in fds]


def write_json(path, m, fds, names=None):
    """The FD-folder format read by baselines.load (multi-RHS, grouped by LHS)."""
    by = {}
    for l, a in fds:
        by.setdefault(l, []).append(a)
    out = {"R": m, "fds": [{"lhs": bits(l), "rhs": sorted(r)} for l, r in sorted(by.items())]}
    if names:
        out["names"] = names
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)


def mine(snapshots, m, verbose=False):
    """Minimal FDs valid in every snapshot (a list of lists of m-tuples).

    Shortcut for a surrogate key: if attribute k is unique in every snapshot and the other
    attributes do not form a key in some snapshot, then k -> A holds for every A, no FD has k on
    its right-hand side, and the FDs among the other attributes are those of their projection.
    Those are mined on the deduplicated projected rows, which is exact and much faster."""
    total = sum(len(rows) for rows in snapshots)
    for k in range(m):
        if all(len({r[k] for r in rows}) == len(rows) for rows in snapshots):
            rest = [a for a in range(m) if a != k]
            vers = Versions([[tuple(r[a] for a in rest) for r in rows] for rows in snapshots], m - 1)
            if vers.count((1 << (m - 1)) - 1) == total:
                break                                     # the others form a key: no shortcut
            fds, stats = tane(vers, verbose)
            back = lambda X: sum(1 << rest[i] for i in range(m - 1) if X >> i & 1)
            const = {a for X, a in fds if X == 0}             # constant: k -> A is not minimal
            return ([(back(X), rest[a]) for X, a in fds]
                    + [(1 << k, rest[a]) for a in range(m - 1) if a not in const]), stats
    return tane(Versions(snapshots, m), verbose)
