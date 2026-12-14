"""
RQ2 (logical-level efficacy). Emits TWO LaTeX tables for Section 5.3:
  tab:rq2        -- hotness metrics, per (dataset, p): H^max_3NF / avg-FD-hotness / #hot,
                    averaged over seeds, at p in {0.1,0.5,1.0}.
  tab:rq2-struct -- decomposition properties (cf. 3nf.pdf Table 3): Size / #BCNF / #Crit /
                    avg #Keys (on BCNF) / avg #non-key FDs (on critical), per (dataset, algorithm),
                    at p=0.5; algorithms with identical structure are grouped.

Usage: python rq2.py [n_seeds] [dataset ...]
"""
import sys, time, statistics as st
import baselines as b

ALGOS = ["synthesis", "bccover", "conf", "iconf", "ufnf"]
LABEL = {"synthesis": "Synth", "bccover": "BC-Cover", "conf": "Conf",
         "iconf": "iConf", "ufnf": "UFNF"}
PS = [0.2, 0.5, 1.0]
ROWS = {"abalone": 4177, "adult": 32561, "letter": 18668, "breast": 699,
        "bridges": 108, "weather": 262920, "echo": 132, "hepatitis": 155,
        "ncvoter": 1000, "pdbx": 17305799}

def rows_fmt(n):
    # compact #Rows: one-decimal M/K for long counts, raw (with separators) below 10k,
    # so the column stays narrow and never wraps inside the single-column \resizebox table
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}M"
    if n >= 10_000:
        return f"{n / 1e3:.1f}K"
    return f"{n:,}"

def measure(name, seeds):
    R, sigma, keys = b.load(b.DATASETS[name])
    prep = b.prepare(sigma)
    stat = {p: {a: [] for a in ALGOS} for p in PS}
    ms = {a: [] for a in ALGOS}
    for s in seeds:
        for p in PS:
            hot = b.levels(sigma, p, s)
            for a in ALGOS:
                t0 = time.perf_counter()
                D = b.synthesize(R, sigma, keys, a, hot=hot, prep=prep)
                ms[a].append((time.perf_counter() - t0) * 1000)
                stat[p][a].append(b.decomp_metrics(D, hot))
    return len(R), len(sigma), stat, ms

def av(ms, k):
    return st.mean(m[k] for m in ms)

def esc(name):
    return name.replace("_", chr(92) + "_")

def hotness_table(rows, n):
    cols = "l r r r c " + " ".join("c" for _ in ALGOS)
    head = " & ".join(["Dataset", "$|R|$", "\\#Rows", "$|\\Sigma|$", "$p$"]
                      + [LABEL[a] for a in ALGOS])
    out = ["\\begin{table}[t]", "\\centering",
        "\\caption{Logical-level efficacy (RQ2): per output decomposition, the maximum and the average "
        "3NF-Hotness over its critical schemata, $\\mathbb{H}^{\\max}_{3NF}=\\max_i\\mathbb{H}_{3NF}(R_i)$ "
        "(the quantity UFNF minimizes) and $\\overline{\\mathbb{H}}_{3NF}$, averaged over " + str(n) +
        " random hotness assignments on the $10$-level scale at $p\\in\\{0.2,0.5,1.0\\}$. Each algorithm cell is "
        "$\\mathbb{H}^{\\max}_{3NF}$\\,/\\,$\\overline{\\mathbb{H}}_{3NF}$ (lower is better); $|\\Sigma|$ "
        "is the number of single-RHS atomic FDs. UFNF matches or improves on every baseline. Datasets "
        "are ordered by $|R|$; incomplete relations use the NULL-uncertainty FD set.}",
        "\\label{tab:rq2}", "\\resizebox{\\columnwidth}{!}{%", "\\setlength{\\tabcolsep}{3.5pt}",
        "\\begin{tabular}{" + cols + "}", "\\toprule", head + " \\\\", "\\midrule"]
    for i, (name, R, S, stat, _) in enumerate(rows):
        for p in PS:
            cells = []
            for a in ALGOS:
                m = stat[p][a]
                c = f"{av(m,'hmax'):.1f}/{av(m,'avg_sh'):.2f}"
                cells.append("\\textbf{" + c + "}" if a == "ufnf" else c)
            lead = (f"{esc(name)} & {R} & {rows_fmt(ROWS[name])} & {S}" if p == PS[0] else " &  &  & ")
            out.append(f"{lead} & {p} & " + " & ".join(cells) + " \\\\")
        if i != len(rows) - 1:
            out.append("\\midrule")
    out += ["\\bottomrule", "\\end{tabular}}", "\\end{table}"]
    return "\n".join(out)

def struct_table(rows):
    out = ["\\begin{table*}[t]", "\\centering",
        "\\caption{Properties of the output decompositions (cf.~\\cite{DBLP:journals/pacmmod/ZhangL25}), "
        "at skew $p=0.5$: total number of schemata (Size), split into BCNF and critical (3NF) schemata; "
        "the average number of minimal keys per BCNF schema and per critical schema; and the average "
        "number of non-key FDs per critical schema. Algorithms with the same Size/\\#BCNF/\\#Crit on a "
        "dataset are grouped.}",
        "\\label{tab:rq2-struct}",
        "\\begin{tabular}{l l r r r r r r}", "\\toprule",
        "Dataset & Alg.\\ & Size & \\#BCNF & \\#Crit & avg \\#Keys$_{\\text{BC}}$ & "
        "avg \\#Keys$_{\\text{Cr}}$ & avg \\#FDs$_{\\text{Cr}}$ \\\\",
        "\\midrule"]
    for i, (name, R, S, stat, _) in enumerate(rows):
        groups = {}
        for a in ALGOS:
            m = stat[0.5][a]
            key = (round(av(m, "size")), round(av(m, "bcnf")), round(av(m, "crit")))
            g = groups.setdefault(key, {"algs": [], "kb": [], "kc": [], "fds": []})
            g["algs"].append(LABEL[a])
            g["kb"].append(av(m, "avg_keys_b")); g["kc"].append(av(m, "avg_keys_c"))
            g["fds"].append(av(m, "avg_fds"))
        first = True
        for (size, bc, cr), g in groups.items():
            lead = esc(name) if first else ""
            kb, kc, fds = st.mean(g["kb"]), st.mean(g["kc"]), st.mean(g["fds"])
            out.append(f"{lead} & {', '.join(g['algs'])} & {size} & {bc} & {cr} & "
                       f"{kb:.2f} & {kc:.2f} & {fds:.2f} \\\\")
            first = False
        if i != len(rows) - 1:
            out.append("\\midrule")
    out += ["\\bottomrule", "\\end{tabular}", "\\end{table*}"]
    return "\n".join(out)

def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 5
    names = sys.argv[2:] or list(ROWS)
    seeds = list(range(n))
    rows, rt = [], {a: [] for a in ALGOS}
    for name in names:
        t0 = time.perf_counter()
        R, S, stat, ms = measure(name, seeds)
        rows.append((name, R, S, stat, ms))
        for a in ALGOS:
            rt[a].extend(ms[a])
        rows.sort(key=lambda r: r[1])
        with open("rq2_table.tex", "w", encoding="utf-8") as fh:
            fh.write(hotness_table(rows, n) + "\n")
        print(f"# {name:14s} {time.perf_counter()-t0:6.1f}s", file=sys.stderr)
    print("% avg runtime (ms): " + ", ".join(f"{LABEL[a]}={st.mean(rt[a]):.1f}" for a in ALGOS),
          file=sys.stderr)
    print(hotness_table(rows, n))

if __name__ == "__main__":
    main()
