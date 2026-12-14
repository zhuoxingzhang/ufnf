"""Tab. 4 from rq7_*.json.

The time column is the certificate test alone (`cert_s` where the certificate holds); where it fails,
`cert_s` also contains the exact theta_nu, which is reported separately as t_nu.

Usage: python rq7_report.py [name ...]"""
import json, os, sys
import sets24

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    names = sys.argv[1:] or sets24.NAMES + ["hub3", "hub4", "hub5", "hub6", "hub3n", "hub4n"]
    tot = {"cases": 0, "cert": 0, "undecided": 0, "bcnf": 0, "enum": 0, "agree": 0, "gap": 1.0, "t": 0.0}
    for name in names:
        path = os.path.join(HERE, f"rq7_{name}.json")
        if not os.path.exists(path):
            print(f"{name:14s} (missing)")
            continue
        d = json.load(open(path))
        cells, ratio, agree, enum, tmax, tnu = [], None, 0, 0, 0.0, 0.0
        for p in (0.2, 0.5, 1.0):
            cs = [c for c in d["cases"] if c["p"] == p]
            ok = sum(c["cert"] is True for c in cs)
            bc = sum(c["bcnf"] for c in cs)
            und = sum(c["cert"] is None for c in cs)
            cells.append(f"{ok}" + (f" ({bc})" if bc else "") + (f" [{und}?]" if und else ""))
        for c in d["cases"]:
            tot["cases"] += 1
            tot["cert"] += c["cert"] is True
            tot["undecided"] += c["cert"] is None
            tot["bcnf"] += c["bcnf"]
            if c["cert"] is False:
                tnu = max(tnu, c["cert_s"])     # the test plus the exact theta_nu, computed where it fails
            else:
                tmax = max(tmax, c["cert_s"])   # the certificate test (where it fails the test took < 1 s)
            if c["cert"] is False and c.get("theta_nu"):
                r = c["theta_E"] / c["theta_nu"]
                ratio = max(ratio or 1.0, r)
            if "theta_F" in c:
                enum += 1
                agree += c["theta_F"] == c["theta_E"]
        tot["enum"] += enum
        tot["agree"] += agree
        tot["gap"] = max(tot["gap"], ratio or 1.0)
        tot["t"] = max(tot["t"], tmax)
        tot["t_nu"] = max(tot.get("t_nu", 0.0), tnu)
        print(f"{name:14s} & " + " & ".join(cells) + f" & {('%.2f' % ratio) if ratio else '--'} & "
              f"{(f'{agree}/{enum}') if enum else '--'} & {tmax:.2f} \\\\")
    print("total:", tot)


if __name__ == "__main__":
    main()
