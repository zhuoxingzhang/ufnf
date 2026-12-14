"""Checks every claim of Example D.1 of the paper.

R = ABCDE, Sigma = atomic closure of {C->D, AD->B, BCE->A, ABE->C},
H[AC->B] = 10, H[AD->B] = 6, H[C->D] = 2, every other non-key FD at level 1.
Claims: the minimal keys are ABE, ACE, ADE, BCE; the non-key FDs of Sigma are AC->B, AD->B, C->D;
BCE->A is the only FD with RHS A; every decomposition synthesizable from Sigma has maximum at least 10;
Alg. 2 returns ABCE (10), ABDE (6), ACDE (2); the 3NF-Hotness of R itself is 8."""
import sys, os, itertools
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "experiments"))
import baselines as bl

NAMES = "ABCDE"
A = {c: i for i, c in enumerate(NAMES)}
fs = lambda s: frozenset(A[c] for c in s)
show = lambda X: "".join(NAMES[i] for i in sorted(X))
R = fs(NAMES)
base = [(fs("C"), fs("D")), (fs("AD"), fs("B")), (fs("BCE"), fs("A")), (fs("ABE"), fs("C"))]

# atomic closure: all non-trivial X -> A with X reduced
sigma = []
for k in range(1, len(R)):
    for X in map(frozenset, itertools.combinations(sorted(R), k)):
        for a in bl.closure(X, base) - X:
            if not any(a in bl.closure(X - {b}, base) for b in X):
                sigma.append((X, frozenset([a])))
print("Sigma:", ", ".join(f"{show(l)}->{show(r)}" for l, r in sigma))

keys = bl.minimal_keys(R, sigma)
print("minimal keys:", sorted(show(k) for k in keys))
assert sorted(show(k) for k in keys) == ["ABE", "ACE", "ADE", "BCE"]

nonkey = [fd for fd in sigma if bl.closure(fd[0], sigma) != R]
print("non-key FDs:", [f"{show(l)}->{show(r)}" for l, r in nonkey])
assert sorted(f"{show(l)}->{show(r)}" for l, r in nonkey) == ["AC->B", "AD->B", "C->D"]
assert [show(l) for l, r in sigma if r == fs("A")] == ["BCE"]

hot = {fd: 1 for fd in sigma}
hot[(fs("AC"), fs("B"))] = 10
hot[(fs("AD"), fs("B"))] = 6
hot[(fs("C"), fs("D"))] = 2

# R is in 3NF: every attribute is prime
assert frozenset().union(*keys) == R

D = bl.synthesize(R, sigma, keys, "ufnf", hot)
out = sorted((show(XA), bl.schema_hot(XA, p, hot)) for XA, p in D)
print("Alg. 2 returns:", out)
assert out == [("ABCE", 10), ("ABDE", 6), ("ACDE", 2)]

# every synthesizable decomposition: covers Sigma' of Sigma within Sigma
M = {fd: bl.schema_hot(fd[0] | fd[1], bl.projection(sigma, fd[0] | fd[1]), hot) for fd in sigma}
best = None
for k in range(len(sigma) + 1):
    for S in itertools.combinations(sigma, k):
        if all(fd[1] <= bl.closure(fd[0], list(S)) for fd in sigma):
            w = max((M[fd] for fd in S), default=0)
            best = w if best is None else min(best, w)
print("minimum of the maximum across all synthesizable decompositions:", best)
assert best == 10

hR = bl.schema_hot(R, bl.projection(sigma, R), hot)
print("3NF-Hotness of R itself:", hR)
assert hR == 8
print("all claims of Example D.1 hold")
