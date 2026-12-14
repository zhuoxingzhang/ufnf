"""RQ6 skew figure: the update frequency of every mode over all versions of the released OpenFlights log.

A mode X -> A counts one update for every route row whose A an airport edit rewrites while leaving X
untouched, the rule `of_build.py hot` applies to the mining window and `of_amplify.py grade` to the windows
after it. The counts of the mining window (hot_BASE.json) and of the later windows (hot_BASE_test1.json) are
added, so every window of the replay counts once. No mined FD has a key of the route relation as its
left-hand side, so the counts hold every semantics-preserving update of the log, whether a design later
maintains it through a key or a non-key FD. Prints the counts and shares per updated attribute and for the
busiest modes, and the pgfplots code of Figure 9.

usage: python of_rq6_skew.py
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = "2f2_geo"
# updated attribute (without its endpoint prefix) -> legend entry, bar colour
ATTRS = [("dst", "DST code", "blue!75"), ("utc", "UTC offset", "orange!90"), ("alt", "altitude", "teal!80"),
         ("city", "city", "brown!80"), ("country", "country", "gray!60")]



def counts(name):
    h = json.load(open(os.path.join(HERE, f"hot_{name}.json"), encoding="utf-8"))
    return h, {(lhs, rhs): n for lhs, rhs, n, _ in h["hot_modes"]}


meta = json.load(open(os.path.join(HERE, f"meta_{BASE}.json")))
mine_h, mine = counts(BASE)
test_h, test = counts(f"{BASE}_test1")
assert set(mine) == set(test), "the two gradings cover different modes"
assert test_h["graded_over"][0] == meta["sha1"], "the later windows do not start where the mining window ends"

names = mine_h["names"]
atomic = [(frozenset(f["lhs"]), r)
          for f in json.load(open(os.path.join(HERE, f"fds_{BASE}.json"), encoding="utf-8"))["fds"] for r in f["rhs"]]


def closure(attrs):
    attrs, grown = set(attrs), True
    while grown:
        grown = False
        for lhs, r in atomic:
            if lhs <= attrs and r not in attrs:
                attrs.add(r)
                grown = True
    return attrs


ix = {a: i for i, a in enumerate(names)}
assert all(len(closure(ix[a] for a in lhs.split(","))) < len(names) for lhs, _ in mine), "a determinant is a key of R"


def attr(rhs):
    return rhs.split("_", 1)[1]


ranked = sorted(((mine[m] + test[m], m) for m in mine), key=lambda t: (-t[0], t[1]))
total = sum(n for n, _ in ranked)
assert {attr(rhs) for _, (_, rhs) in ranked} == {a for a, _, _ in ATTRS}, "an updated attribute without a colour"
print(f"{len(ranked)} modes, {total:,d} semantics-preserving updates ({sum(mine.values()):,d} in the mining window, "
      f"{sum(test.values()):,d} in the later ones); per mode {ranked[-1][0]:,d} to {ranked[0][0]:,d}")
for a, label, _ in ATTRS:
    ns = [n for n, (_, rhs) in ranked if attr(rhs) == a]
    print(f"  {label:<11}{len(ns):3d} modes {sum(ns):8,d} updates {100 * sum(ns) / total:5.1f}%   "
          f"per mode {min(ns):,d} to {max(ns):,d}")
for share in (0.1, 0.2, 0.3, 0.5):
    k = round(share * len(ranked))
    print(f"  busiest {k} modes ({share:.0%}) receive {100 * sum(n for n, _ in ranked[:k]) / total:.1f}% of the updates")
hot = sum(n for n, (_, rhs) in ranked if attr(rhs) in ("dst", "utc"))
cold = sum(n for n, (_, rhs) in ranked if attr(rhs) == "country")
print(f"text: DST codes or UTC offsets {100 * hot / total:.1f}%, countries {100 * cold / total:.2f}%")

TOP = 1000 * -(-ranked[0][0] // 1000)
QUART = ",".join(str(k) for k in (1, len(ranked) // 4, len(ranked) // 2, 3 * len(ranked) // 4, len(ranked)))
AXIS = (r"\begin{axis}[width=\linewidth, height=3.4cm, ybar, bar width=1.4pt, bar shift=0pt, xmin=0, xmax="
        + str(len(ranked) + 1) + ", ymin=0, ymax=" + str(TOP) + ", xtick={" + QUART + "}, ytick={"
        + ",".join(str(y) for y in range(0, TOP + 1, 1000)) + "}," + "\n"
        + r"  scaled y ticks=false, xtick align=inside, xlabel={mode rank}, ylabel={update frequency},"
        + "\n"
        + r"  legend pos=north east, legend cell align=left, legend style={font=\tiny, inner xsep=2pt, inner ysep=1.5pt, nodes={inner sep=1.5pt, text depth=0.15em}}, legend image post style={scale=0.6},"
        + "\n"
        + r"  ymajorgrids, grid style={gray!18}, tick label style={font=\scriptsize}, label style={font=\footnotesize}]")
PLOTS = [r"\addplot[fill=" + colour + ", draw=none, area legend] coordinates {"
         + " ".join(f"({i + 1},{n})" for i, (n, (_, rhs)) in enumerate(ranked) if attr(rhs) == a)
         + r"}; \addlegendentry{" + label + "}" for a, label, colour in ATTRS]
# the country modes sit below half a point on this axis, so the caption says why they cannot be seen
LOW = max(n for n, (_, rhs) in ranked if attr(rhs) == "country")
assert LOW / TOP < 0.01, "the country modes would show; drop the caption's note"
FIG = ("\\begin{figure}[t]\n\\centering\n\\begin{tikzpicture}\n" + AXIS + "\n" + "\n".join(PLOTS)
       + "\n\\end{axis}\n\\end{tikzpicture}\n"
       + r"\caption{End-to-end efficacy (RQ6): Update frequency of each mode in OpenFlights (country modes, at most "
       + str(LOW) + r" each, too low to show)}"
       + "\n\\label{fig:rq6-skew}\n\\end{figure}")
print(FIG)
