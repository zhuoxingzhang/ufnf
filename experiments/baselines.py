"""
Python reimplementation of the normalization baselines from the iCONF codebase
(Java), for the UFNF experiments. Ported faithfully from iCONF.java / Utils.java.

Algorithms (see the paper / 3nf.pdf for the reference mapping):
  - synthesis : classical lossless, dependency-preserving 3NF synthesis  [Biskup-Dayal-Bernstein 1979]
  - bccover   : BCNF whenever one exists                                  [Osborn 1979]
  - conf      : 3NF, redundant schemata removed by decreasing #min keys   [Zhang-Chen-Link 2023]
  - iconf     : 3NF, critical removed by decreasing #non-key FDs (f),      [Zhang-Link 2025, basic iConf-f]
                then non-critical removed by decreasing #min keys

Input: a dataset's atomic cover (the `fds` of a reduced-keyfd JSON) plus its
minimal keys. A dataset is (R, Sigma_a, keys), Sigma_a is single-RHS atomic FDs.

# ponytail: attribute = int, attr set = frozenset, FD = (lhs frozenset, rhs frozenset, single attr).
"""
import json, sys, time, random, os

# ---------- FD primitives (ported from Utils.java) ----------

def closure(X, sigma):
    c = set(X)
    changed = True
    while changed:
        changed = False
        for lhs, rhs in sigma:
            if lhs <= c and not rhs <= c:
                c |= rhs
                changed = True
    return c

def is_superkey(X, R, sigma):
    return R <= closure(X, sigma)

def refine_min_key(sigma, key, R):
    # greedily drop attributes while the rest still determines R (Utils.getRefinedMinKey)
    k = set(key)
    for a in list(key):
        if R <= closure(k - {a}, sigma):
            k.discard(a)
    return frozenset(k)

def minimal_keys(R, sigma):
    # Lucchesi-Osborn, ported from Utils.getMinimalKeys
    keys = [refine_min_key(sigma, R, R)]
    i = 0
    while i < len(keys):
        cur = keys[i]
        for lhs, rhs in sigma:
            S = set(lhs) | (cur - rhs)
            if not any(mk <= S for mk in keys):       # non-redundant candidate
                mk = refine_min_key(sigma, S, R)
                if mk not in keys:
                    keys.append(mk)
        i += 1
    return keys

def projection(sigma, XA):
    # Projection of Sigma onto the subschema XA: keep the atomic FDs that fall entirely within XA.
    # This is EXACT -- it induces the true projected closure closure_Sigma(Y) & XA for every
    # Y subset XA -- PROVIDED `sigma` is a complete atomic closure (every minimal-LHS, single-RHS
    # FD implied by the data), which is exactly what load() supplies. Proof: if B in
    # closure_Sigma(Y) & XA, some minimal X subset Y has X->B in the atomic closure with X,B subset
    # XA, so X->B is kept here; hence closure over the kept FDs recovers B. On a NON-closure cover
    # this may undercount keys / overcount non-key FDs for subschemata whose keys route through
    # attributes outside XA (e.g. the 7-FD running example, where ESTV needs STV->E, derivable only
    # via M, absent from that cover). _check_projection() guards this invariant on real data.
    return [(lhs, rhs) for lhs, rhs in sigma if (lhs | rhs) <= XA]

def is_redundant(fd, sigma):
    lhs, rhs = fd
    rest = [f for f in sigma if f is not fd]
    return rhs <= closure(lhs, rest)

def is_bcnf(XA, proj):
    keys = minimal_keys(XA, proj)
    for lhs, rhs in proj:
        if rhs <= lhs:                      # trivial
            continue
        if not any(k <= lhs for k in keys): # lhs not a superkey
            return False
    return True

# ---------- hotness / UFNF ----------

SCALE = 10            # FD-Hotness is a 10-level ordinal scale {1,...,10}

def fd_hot(fd, hot):
    # hotness of an atomic FD = the update frequency of its MODE X->A, bound to the FD itself and
    # NOT to its RHS attribute: two FDs with the same RHS but different LHS (e.g. SV->M vs ET->M)
    # may carry different hotness. `fd` is the (lhs, rhs) pair; `hot` maps an FD (lhs, rhs) -> level
    # in {1..SCALE}, or is None (all modes cold, level 1).
    if hot is None:
        return 1
    return hot.get(fd, 1)

def mixed_nonkey_fds(XA, proj_XA, keys_XA):
    # GREEDY nonredundant non-key FD set (Java compKeyFDCover): keep the FDs not implied by the
    # minimal keys together with the other FDs; superkey-LHS FDs, being implied by the keys
    # (mixed cover.pdf Lemma 4.2), are dropped. This single greedy pass yields a NONREDUNDANT set,
    # not necessarily one of minimum cardinality, and ignores hotness. It is retained verbatim as
    # the SOTA-faithful baseline (iConf ranks critical schemata by len() of this set). The paper's
    # 3NF-Hotness is defined on the COOLEST mixed cover instead -- see coolest_nonkey_fds().
    sigma_k = [(k, XA - k) for k in keys_XA]          # key FDs  K -> XA\K
    sigma_f = list(proj_XA)
    for fd in list(proj_XA):
        sigma_f.remove(fd)
        if not fd[1] <= closure(fd[0], sigma_k + sigma_f):   # keys + others do NOT imply fd
            sigma_f.append(fd)
    return sigma_f

def coolest_nonkey_fds(XA, proj_XA, keys_XA, hot=None, cap=1 << 18):
    # Non-key FDs of a COOLEST mixed cover (paper Sec 3, Thm Localization / Alg CoolestCover):
    # among the minimum-cardinality reduced non-key covers, one of minimum total hotness.
    # Exact per determinant class: candidates F_C of a class are optimized independently, with
    # admissibility of P <= F_C checked against the candidates of all other classes as ambient
    # axioms (key FDs are inert in closures of non-superkey determinants, so they are omitted).
    # Budgeted variant (paper Sec 3.4): at most `cap` subsets are examined per class, in ascending
    # cardinality. If the budget is spent after an admissible part has been found, the coolest part
    # found so far is returned; it has minimum cardinality and is within factor L of the class optimum
    # (Proposition Approximation). If the budget is spent before any admissible part is found, the
    # class falls back to the greedy cover's class part (admissible, since the greedy result is a
    # cover; no guarantee). A class with at most log2(cap) = 18 candidates is always solved exactly,
    # which covers every subschema of the benchmarks.
    import itertools
    x_plus = {}
    F = []
    for fd in proj_XA:
        lhs = fd[0]
        if lhs not in x_plus:
            x_plus[lhs] = closure(lhs, proj_XA)
        if not x_plus[lhs] >= XA:                     # non-key candidate
            F.append(fd)
    if not F:
        return []
    classes = {}                                      # closure -> member determinants
    for lhs in {fd[0] for fd in F}:
        classes.setdefault(frozenset(x_plus[lhs]), set()).add(lhs)
    greedy = None
    result = []
    for cl, members in sorted(classes.items(), key=lambda kv: sorted(map(sorted, kv[1]))):
        F_C = sorted((fd for fd in F if fd[0] in members),
                     key=lambda fd: (sorted(fd[0]), sorted(fd[1])))
        ambient = [fd for fd in F if fd[0] not in members]
        def admissible(P):
            base = list(P) + ambient
            return all(x_plus[X] <= closure(X, base) | X for X in members)
        best, examined = None, 0
        for size in range(len(F_C) + 1):              # minimum cardinality first ...
            for P in itertools.combinations(F_C, size):
                examined += 1
                if examined > cap:                    # budget spent
                    break
                if admissible(P):
                    h = sum(fd_hot(fd, hot) for fd in P)
                    if best is None or h < best[0]:   # ... then minimum hotness
                        best = (h, P)
            if best is not None or examined > cap:
                break
        if best is None:                              # fallback: greedy class part (admissible)
            if greedy is None:
                greedy = mixed_nonkey_fds(XA, proj_XA, keys_XA)
            result.extend(fd for fd in greedy if fd[0] in members)
            continue
        result.extend(best[1])
    return result

def schema_hot(XA, proj_XA, hot, nonkey=None):
    # 3NF-Hotness = SUM of hotness over the non-key FDs of a COOLEST mixed cover
    # (= the SOTA parameter f when every FD is cold). BCNF -> 0 (empty sum).
    if nonkey is None:
        nonkey = coolest_nonkey_fds(XA, proj_XA, minimal_keys(XA, proj_XA), hot)
    return sum(fd_hot(fd, hot) for fd in nonkey)

def decomp_max_hot(D, hot):
    return max((schema_hot(XA, p, hot) for XA, p in D), default=0)

def decomp_metrics(D, hot):
    # one pass over the output decomposition: structural + hotness metrics
    nbcnf = ncrit = 0
    keyc_b, keyc_c, fdc, shot = [], [], [], []
    for XA, proj in D:
        ks = minimal_keys(XA, proj)
        nk = coolest_nonkey_fds(XA, proj, ks, hot)   # coolest-mixed-cover non-key FDs (len = f*)
        if nk:                                        # critical schema
            ncrit += 1
            fdc.append(len(nk))
            keyc_c.append(len(ks))                    # minimal keys on critical schemata
            shot.append(sum(fd_hot(fd, hot) for fd in nk))     # schema 3NF-Hotness (sum)
        else:                                         # BCNF schema
            nbcnf += 1
            keyc_b.append(len(ks))
    mean = lambda xs: sum(xs) / len(xs) if xs else 0.0
    return {"size": len(D), "bcnf": nbcnf, "crit": ncrit,
            "avg_keys_b": mean(keyc_b), "avg_keys_c": mean(keyc_c), "avg_fds": mean(fdc),
            "hmax": max(shot) if shot else 0,         # max per-schema 3NF-Hotness (UFNF objective)
            "htot": sum(shot),                         # total hotness-weighted non-key FDs
            "avg_sh": mean(shot)}                      # avg per-critical 3NF-Hotness

# ---------- synthesis skeleton (one engine, five modes) ----------

def _add(D, XA, proj_XA):
    if not any(s == XA for s, _ in D):
        D.append((XA, proj_XA))

def _eliminate(order, sigma_work, D, proj):
    # walk FDs in `order`; drop redundant ones from sigma_work, otherwise keep their schema
    for fd in order:
        if is_redundant(fd, sigma_work):
            sigma_work.remove(fd)
        else:
            XA = fd[0] | fd[1]
            _add(D, XA, proj[XA])

def prepare(sigma_a):
    # hot-independent precompute, shared across all modes and seeds for one dataset
    subs = {fd[0] | fd[1] for fd in sigma_a}
    proj = {XA: projection(sigma_a, XA) for XA in subs}
    mkeys = {XA: minimal_keys(XA, proj[XA]) for XA in subs}
    nonkey = {XA: mixed_nonkey_fds(XA, proj[XA], mkeys[XA]) for XA in subs}
    crit = [fd for fd in sigma_a if nonkey[fd[0] | fd[1]]]   # critical iff its mixed cover has a non-key FD
    cset = set(crit)
    noncrit = [fd for fd in sigma_a if fd not in cset]
    return {"proj": proj, "mkeys": mkeys, "nonkey": nonkey, "crit": crit, "noncrit": noncrit}

def synthesize(R, sigma_a, keys, mode, hot=None, prep=None):
    R = frozenset(R)
    if prep is None:
        prep = prepare(sigma_a)
    proj, mkeys, nonkey = prep["proj"], prep["mkeys"], prep["nonkey"]
    crit, noncrit = prep["crit"], prep["noncrit"]
    sigma_work = list(sigma_a)
    D = []

    f_count = lambda fd: len(nonkey[fd[0] | fd[1]])      # SOTA f: greedy non-key FD count (iConf-faithful)
    key_count = lambda fd: len(mkeys[fd[0] | fd[1]])
    cool_memo = {}
    def hotness(fd):                                  # schema 3NF-Hotness on the coolest mixed cover
        XA = fd[0] | fd[1]
        if XA not in cool_memo:
            cool_memo[XA] = coolest_nonkey_fds(XA, proj[XA], mkeys[XA], hot)
        return sum(fd_hot(g, hot) for g in cool_memo[XA])

    if mode == "synthesis":
        _eliminate(list(sigma_a), sigma_work, D, proj)
    elif mode == "bccover":
        _eliminate(crit, sigma_work, D, proj)         # strip removable critical first
        _eliminate(noncrit, sigma_work, D, proj)
    elif mode == "conf":
        _eliminate(sorted(sigma_a, key=key_count, reverse=True), sigma_work, D, proj)
    elif mode == "iconf":
        _eliminate(sorted(crit, key=f_count, reverse=True), sigma_work, D, proj)
        _eliminate(sorted(noncrit, key=key_count, reverse=True), sigma_work, D, proj)
    elif mode == "ufnf":                              # critical removed hottest-first (ours)
        _eliminate(sorted(crit, key=hotness, reverse=True), sigma_work, D, proj)
        _eliminate(sorted(noncrit, key=key_count, reverse=True), sigma_work, D, proj)
    else:
        raise ValueError(mode)

    # subset removal
    D = [(XA, p) for XA, p in D if not any(XA < XA2 for XA2, _ in D)]
    # losslessness: ensure some schema contains a candidate key of R
    if not any(any(k <= XA for k in keys) for XA, _ in D):
        K = frozenset(min(keys, key=len))
        _add(D, K, projection(sigma_a, K))
    return D

# ---------- metrics ----------

def classify(D):
    bcnf = crit = 0
    for XA, proj in D:
        if is_bcnf(XA, proj):
            bcnf += 1
        else:
            crit += 1
    return {"schemata": len(D), "bcnf": bcnf, "critical": crit}

# ---------- loader ----------

def load(path):
    # FD-folder files store the atomic closure as multi-RHS FDs (keys encoded as
    # FDs with large RHS). Split every FD into single-RHS atomic FDs (cf. Utils.splitFDs).
    with open(path, encoding="utf-8") as fh:
        d = json.load(fh)
    R = frozenset(range(d["R"]))
    sigma = set()
    for fd in d["fds"]:
        lhs = frozenset(fd["lhs"])
        for a in fd["rhs"]:
            if a not in lhs:                       # drop trivial
                sigma.add((lhs, frozenset({a})))
    sigma = list(sigma)
    keys = [frozenset(k) for k in d.get("keys", [])] or minimal_keys(R, sigma)
    return R, sigma, keys

MODES = ["synthesis", "bccover", "conf", "iconf", "ufnf"]

# 14 benchmark datasets used by 3nf.pdf / bcnf.pdf (atomic closures, nulluc where applicable)
_BASE = os.environ.get("UFNF_FD_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "FD"))
_COMPLETE = _BASE + "/FD on Complete/FD"
_NULLUC = _BASE + "/FD on Incomplete/FD on NULL UNCERTAINTY/FD"
DATASETS = {
    "abalone":  _COMPLETE + "/abalone.json",
    "adult":    _COMPLETE + "/adult.json",
    "fd-red":   _COMPLETE + "/fd-red.json",
    "letter":   _COMPLETE + "/letter(non-dup).json",
    "lineitem": _COMPLETE + "/lineitem.json",
    "breast":        _NULLUC + "/breast.json",
    "bridges":       _NULLUC + "/bridges.json",
    "weather":       _NULLUC + "/china_weather.json",
    "diabetic":      _NULLUC + "/diabetic.json",
    "echo":          _NULLUC + "/echo.json",
    "hepatitis":     _NULLUC + "/hepatitis.json",
    "ncvoter":       _NULLUC + "/ncvoter.json",
    "pdbx":          _NULLUC + "/pdbx.json",
    "uniprot":       _NULLUC + "/uniprot.json",
}

def levels(sigma_a, p, seed=0, scale=SCALE):
    # graded update-MODE skew on the 10-level scale: each atomic FD X->A is an update mode that is
    # "active" (subject to skewed, heavier update load) with probability p and then draws a hotness
    # level uniformly from {1..scale}; inactive modes stay cold (level 1). Hotness is bound to the
    # mode X->A, NOT to the attribute A, so two FDs sharing an RHS may differ. p=0 -> all cold
    # (uniform load, so UFNF == iConf); p=1 -> every mode graded over the full scale.
    rnd = random.Random(seed)
    key = lambda f: (tuple(sorted(f[0])), tuple(sorted(f[1]))) if isinstance(f, tuple) else (f,)
    return {fd: (rnd.randint(1, scale) if rnd.random() < p else 1) for fd in sorted(sigma_a, key=key)}

def exp(names, ps=(0.25, 0.5, 0.75), seed=0):
    # debug helper: report each algorithm's output max 3NF-Hotness and #(critical schemata)
    for name in names:
        R, sigma, keys = load(DATASETS[name])
        print(f"{name}  R={len(R)} atomic_fds={len(sigma)}")
        for p in ps:
            hot = levels(sigma, p, seed)
            cells = []
            for m in MODES:
                D = synthesize(R, sigma, keys, m, hot=hot)
                mx = decomp_max_hot(D, hot)
                ncrit = sum(1 for XA, pr in D if schema_hot(XA, pr, hot) > 0)
                cells.append(f"{m[:4]}={mx}/{ncrit}")
            active = sum(1 for v in hot.values() if v > 1)
            print(f"  p={p:.2f} active_modes={active:3d}/{len(sigma):3d}  maxHot/#crit:  " + "  ".join(cells))

def run(path):
    R, sigma, keys = load(path)
    print(f"  R={len(R)} atomic_fds={len(sigma)} keys={len(keys)}")
    for mode in MODES:
        t0 = time.perf_counter()
        D = synthesize(R, sigma, keys, mode)
        ms = (time.perf_counter() - t0) * 1000
        m = classify(D)
        lossless = any(any(k <= XA for k in keys) for XA, _ in D)
        print(f"  {mode:10s} schemata={m['schemata']:3d} bcnf={m['bcnf']:3d} "
              f"critical={m['critical']:3d} lossless={lossless} {ms:7.1f}ms")

# ---------- self-check ----------

def _check_projection(name="breast"):
    # Guard the projection invariant: on a complete atomic closure (what load() supplies), the
    # syntactic projection() is EXACT, so code minimal keys and mixed-cover non-key FDs match those
    # of the TRUE projected closure closure_Sigma(K) & XA (brute-forced over subsets of XA, empty
    # set included for constant attributes). A failure means the input file is not a full atomic
    # closure and projection() would undercount keys / overcount non-key FDs.
    from itertools import combinations
    R, sigma, _ = load(DATASETS[name])
    def true_keys(XA):
        ks = []
        for r in range(len(XA) + 1):                     # r=0 covers constant-attribute subschemata
            for c in combinations(sorted(XA), r):
                K = frozenset(c)
                if any(k <= K for k in ks):
                    continue
                if XA <= closure(K, sigma):
                    ks.append(K)
        return ks
    for XA in {fd[0] | fd[1] for fd in sigma}:
        if len(XA) > 12:                                 # brute force is 2^|XA|; cap subschema arity
            continue
        proj = projection(sigma, XA)
        ck, tk = minimal_keys(XA, proj), true_keys(XA)
        assert set(ck) == set(tk), f"{name}: projection key mismatch on {sorted(XA)}"
        assert set(mixed_nonkey_fds(XA, proj, ck)) == set(mixed_nonkey_fds(XA, proj, tk)), \
            f"{name}: projection non-key FD mismatch on {sorted(XA)}"

def _selfcheck():
    # Running example Event_Mgr: E=0,M=1,S=2,V=3,T=4
    R = frozenset(range(5))
    sigma = [
        (frozenset({0,2,3}), frozenset({4})),  # ESV->T
        (frozenset({0,2,4}), frozenset({3})),  # EST->V
        (frozenset({0,1,2}), frozenset({3})),  # EMS->V
        (frozenset({2,3}),   frozenset({1})),  # SV->M
        (frozenset({0,1,2}), frozenset({4})),  # EMS->T
        (frozenset({1,4}),   frozenset({0})),  # MT->E
        (frozenset({0,4}),   frozenset({1})),  # ET->M
    ]
    keys = minimal_keys(R, sigma)
    print("Event_Mgr minimal keys:", [sorted(k) for k in keys])
    for mode in MODES:
        D = synthesize(R, sigma, keys, mode)
        lossless = any(any(k <= XA for k in keys) for XA, _ in D)
        # dependency preservation: union of projected FDs must imply every original FD
        union = [fd for _, proj in D for fd in proj]
        dep_pres = all(rhs <= closure(lhs, union) for lhs, rhs in sigma)
        assert lossless, f"{mode}: not lossless"
        assert dep_pres, f"{mode}: not dependency-preserving"
        print(f"  {mode:10s} schemata={len(D)} lossless=OK dep_preserving=OK")

    # mode-bound hotness regression (see paper Sec. 4.1 running example): with the reassignment
    # SV->M hot (level 8) and every other mode cold (level 1), UFNF must relocate SV->M onto a key
    # and return D2 with maximum 3NF-Hotness 2, whereas iConf -- ordering critical schemata by the
    # NUMBER of non-key FDs -- keeps the hot EMSV and returns D1 with maximum 3NF-Hotness 8. This
    # separation exists ONLY because hotness is bound to the mode X->A, not to the attribute M.
    SV_M = (frozenset({2, 3}), frozenset({1}))
    hot = {fd: (8 if fd == SV_M else 1) for fd in sigma}
    mx_ufnf = decomp_max_hot(synthesize(R, sigma, keys, "ufnf", hot=hot), hot)
    mx_iconf = decomp_max_hot(synthesize(R, sigma, keys, "iconf", hot=hot), hot)
    assert mx_ufnf == 2, f"UFNF max 3NF-Hotness expected 2, got {mx_ufnf}"
    assert mx_iconf == 8, f"iConf max 3NF-Hotness expected 8, got {mx_iconf}"
    print(f"  mode-bound hotness  UFNF maxHot={mx_ufnf}  iConf maxHot={mx_iconf}  OK")

    # projection exactness on a real atomic-closure dataset (guards load()'s inputs are closures)
    try:
        _check_projection("breast")
        print("  projection exact vs. true projected closure (breast)  OK")
    except (FileNotFoundError, KeyError, OSError):
        print("  projection check skipped (dataset files unavailable)")
    print("self-check passed.\n")

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "exp":
        names = sys.argv[2:] or ["pdbx", "breast", "bridges", "echo"]
        exp(names)
    else:
        _selfcheck()
        for path in sys.argv[1:]:
            print(path)
            run(path)
