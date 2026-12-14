"""RQ6 figure and table rows: the semantics-preserving updates of the test windows, baseline design over UFNF's.

Reads the trigger replays of `of_e2e_trigger.py` (e2e_trigger_TAG.json), variant `trig`: minimal keys declared
UNIQUE, non-key FDs checked by triggers. Per design, the execution time of the recorded classes `fd` and
`key` is summed over the test windows (window > test_from); the updates on non-key FDs are the `fd/g_update`
statements and the updates on keys the `key/key_update` ones. A cell replayed more than once keeps its reruns beside
the main file as e2e_trigger_TAG_runN.json; each window's time is then the median over the replays, which must
issue the same statements, and the ratio of every replay is printed too. Two panels: (a) every edit repeated x1, x3,
x9, x27 with the levels left alone, (b) the levels of the test windows re-numbered by l^2, 2^l, l^3, whose counts of
updates on non-key FDs are the rows of the RQ6 table. Every replay must be complete and report no wrong fragment in
any variant, and every cell must declare the same constraints. Prints the times, the counts, the ratios, the pgfplots code
of Figure 10, the count rows of Table 4, and the numbers the RQ6 text quotes.

usage: python of_rq6_figure.py
"""
import glob, json, math, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
MODES = ["synthesis", "bccover", "conf", "iconf", "ufnf"]
# Synth, Conf and iConf take the default cycle colors and marks of fig:rq4 (blue *, red square*, brown triangle*);
# BC-Cover, absent there, is a teal ring drawn last, around iConf's marks, since both designs coincide here
SERIES = [("synthesis", "Synth", r"\addplot+[mark=*, thick]"), ("conf", "Conf", r"\addplot+[mark=square*, thick]"),
          ("iconf", "iConf", r"\addplot+[mark=triangle*, thick]"),
          ("bccover", "BC-Cover", r"\addplot[teal, mark=o, mark size=2.5pt, mark options={solid}, densely dashed, thick]")]
PANELS = [
    ("(a) edits repeated", True, [("x1", r"$\times1$", "2f2_geo_obs_oos1"), ("x3", r"$\times3$", "2f2_geo_x3_oos1"),
                                  ("x9", r"$\times9$", "2f2_geo_x9_oos1"), ("x27", r"$\times27$", "2f2_geo_x27_oos1")]),
    ("(b) levels re-numbered", False, [("x1", r"$\times1$", "2f2_geo_obs_oos1"), ("sq", r"$\ell^2$", "2f2_geo_sq_oos1t"),
                                       ("exp", r"$2^{\ell}$", "2f2_geo_exp2_oos1t"), ("cube", r"$\ell^3$", "2f2_geo_cube_oos1t")]),
]
ROWS = [("original", "2f2_geo_obs_oos1"), (r"$\ell^2$", "2f2_geo_sq_oos1t"), (r"$2^{\ell}$", "2f2_geo_exp2_oos1t"),
        (r"$\ell^3$", "2f2_geo_cube_oos1t")]


def load(tag):
    """(time per design, counts per design, declared constraints, time per design in each replay) of one cell."""
    paths = [os.path.join(HERE, f"e2e_trigger_{tag}.json")]
    paths += sorted(glob.glob(os.path.join(HERE, f"e2e_trigger_{tag}_run[0-9]*.json")))
    per, n, declared = [], None, None
    for path in paths:
        r = json.load(open(path))
        assert "trig" in r["variants"], f"{path}: the replay has no trig variant"
        assert not any(x["wrong"] for x in r["rows"]), f"{path}: wrong fragments"
        test = [x for x in r["rows"] if x["variant"] == "trig" and x["window"] > r["test_from"]]
        assert sorted({x["window"] for x in test}) == list(range(r["test_from"] + 1, len(r["windows"]))), f"{path}: unfinished"
        counts = {m: {c: sum(x["statements"].get(f"{c}/{k}", 0) for x in test if x["mode"] == m)
                      for c, k in (("fd", "g_update"), ("key", "key_update"))} for m in MODES}
        assert n in (None, counts) and declared in (None, r["declared"]), f"{path}: another replay than {paths[0]}"
        n, declared = counts, r["declared"]
        per.append({(x["mode"], x["window"]): (x["exec_us"]["fd"] + x["exec_us"]["key"]) / 1e6 for x in test})
    windows = sorted({w for _, w in per[0]})
    ex = {m: sum(statistics.median(p[m, w] for p in per) for w in windows) for m in MODES}
    return ex, n, declared, [{m: sum(p[m, w] for w in windows) for m in MODES} for p in per]


CELLS = {tag: load(tag) for _, _, cells in PANELS for _, _, tag in cells}
assert all(c[2] == CELLS["2f2_geo_obs_oos1"][2] for c in CELLS.values()), "the cells declare different constraints"


def ratio(tag, m):
    return CELLS[tag][0][m] / CELLS[tag][0]["ufnf"]


def saved(tag, m):
    return CELLS[tag][0][m] - CELLS[tag][0]["ufnf"]


# one linear scale for both panels, from parity (or below it, should a baseline beat UFNF) to the largest ratio, ticked
# every second unit
LO = min(1, math.floor(min(ratio(tag, m) for tag in CELLS for m in MODES)))
HI = LO + 2 * math.ceil((max(ratio(tag, m) for tag in CELLS for m in MODES) - LO) / 2)


def panel(sub, legend, cells):
    for key, _, tag in cells:
        ex, n = CELLS[tag][:2]
        print(f"{sub:<24} {key:<4} " + " | ".join(f"{m} {ex[m]:.3f} s ({n[m]['fd']:,d} fd, {n[m]['key']:,d} key)"
                                                 + (f" x{ratio(tag, m):.2f}" if m != "ufnf" else "") for m in MODES))
    keys = ",".join(k for k, _, _ in cells)
    opts = ("symbolic x coords={" + keys + "}, xtick={" + keys + "}, xticklabels={" + ",".join(l for _, l, _ in cells) + "}"
            + (", ylabel={time baseline/UFNF}, legend to name=rq6legend, legend columns=4" if legend else ""))
    plots = [cmd + " coordinates {" + " ".join(f"({k},{ratio(tag, m):.3g})" for k, _, tag in cells) + "};"
             + (r" \addlegendentry{" + name + "}" if legend else "") for m, name, cmd in SERIES]
    return "\\nextgroupplot[" + opts + "]\n" + "\n".join(plots)


def row(name, tag):
    n = CELLS[tag][1]
    best = min(n[m]["fd"] for m in MODES)
    return name + " & " + " & ".join(r"\textbf{" + f"{n[m]['fd']:,d}" + "}" if n[m]["fd"] == best else f"{n[m]['fd']:,d}"
                                     for m in MODES) + r" \\"


# both panels in one groupplot, so that the legend can run above the two plot areas and the sub-captions share one
# baseline; each axis takes the width and height keys of a fig:rq5 panel, so its rectangle has the same size, and only
# panel (a) carries the y label, as in fig:rq5. The legend has no frame and no fill (a fill would cover the tick label 9
# of panel (b) below it); the column sep spreads the entries so that the first starts at the left edge of panel (a) and
# the last ends at the right edge of panel (b), and their centre line sits 6pt above the plots, 3pt clear of the tick
# label 9 of panel (b) under the iConf entry
GROUP = (r"\begin{groupplot}[group style={group name=rq6, group size=2 by 1, horizontal sep=0.157\linewidth}, width=0.49\linewidth, height=3.4cm," + "\n"
         + r"  enlarge x limits=0.12, " + f"ymin={LO}, ymax={HI}, ytick={{{','.join(str(y) for y in range(LO, HI + 1, 2))}}}," + "\n"
         + r"  legend style={font=\tiny, inner sep=1pt, draw=none, fill=none, /tikz/every even column/.append style={column sep=21.28pt}}," + "\n"
         + r"  legend image code/.code={\draw[mark repeat=2, mark phase=2, #1] plot coordinates {(0cm,0cm) (0.22cm,0cm) (0.44cm,0cm)};}, legend image post style={mark size=1.6pt}," + "\n"
         + r"  grid=both, grid style={gray!18}, tick label style={font=\scriptsize}, label style={font=\footnotesize}]")
FIG = ("\\begin{figure}[t]\n\\centering\n\\begin{tikzpicture}\n" + GROUP + "\n" + panel(*PANELS[0]) + "\n" + panel(*PANELS[1])
       + "\n\\end{groupplot}\n"
       # the legend pads its last text 1.6pt more than its first image, so 0.8pt to the right centres the entries on the
       # plots; the node's centre is the entries' centre line
       + r"\path (rq6 c1r1.north west) -- (rq6 c2r1.north east) node[midway, xshift=0.8pt, yshift=6pt, inner sep=0pt, outer sep=0pt] {\pgfplotslegendfromname{rq6legend}};" + "\n"
       + "".join(r"\node[anchor=north] at ([yshift=-13pt]rq6 c" + str(i + 1) + r"r1.south) {\footnotesize " + sub + "};" + "\n"
                 for i, (sub, _, _) in enumerate(PANELS))
       + "\\end{tikzpicture}\n"
       + r"\caption{End-to-end efficacy (RQ6): Execution time of semantics-preserving updates in the later versions of OpenFlights, as ratio baseline/UFNF}"
       + "\n\\label{fig:rq6}\n\\end{figure}")
TABLE = [row(name, tag) for name, tag in ROWS]
print(FIG)
print("\n".join(TABLE))
for tag, (_, _, _, totals) in CELLS.items():
    if len(totals) > 1:
        print(f"{tag}: {len(totals)} replays, iConf/UFNF " + ", ".join(f"x{t['iconf'] / t['ufnf']:.2f}" for t in totals)
              + f", median per window x{ratio(tag, 'iconf'):.2f}")
obs, cube = CELLS["2f2_geo_obs_oos1"], CELLS["2f2_geo_cube_oos1t"]
print(f"text: observed, UFNF {obs[1]['ufnf']['fd']:,d} updates on non-key FDs and {obs[1]['ufnf']['key']:,d} on keys, "
      f"iConf {obs[1]['iconf']['fd']:,d} and {obs[1]['iconf']['key']:,d}")
for sub, _, cells in PANELS:
    print(f"text: {sub}, iConf/UFNF and time saved " + ", ".join(
        f"{k} x{ratio(tag, 'iconf'):.2f} {saved(tag, 'iconf'):.1f} s" for k, _, tag in cells))
print(f"text: under l^3 iConf {cube[1]['iconf']['fd']:,d} updates on non-key FDs against UFNF {cube[1]['ufnf']['fd']:,d} "
      f"({cube[1]['iconf']['fd'] / cube[1]['ufnf']['fd']:,.0f}x); time {cube[0]['iconf']:.1f} s against {cube[0]['ufnf']:.1f} s")
