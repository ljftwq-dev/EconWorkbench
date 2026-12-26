# -*- coding: utf-8 -*-
"""
crosscheck.py — EconWorkbench core: cross-language validation engine
One estimator, independent implementations, one verdict.
Supports 2~N implementations (R / Python / Stata / ...); first CSV is the reference.
Grades (StatsPAI-style names, this package's thresholds): bit-exact (<=1e-10) / aligned (tolerance) / FAIL.
Exit code 0 = PASS, 1 = FAIL (gate-able in CI / Makefile / SDD pipelines).
--json prints the whole verdict as one JSON document (values, gaps, tolerances) instead of the table.
"""
import sys, csv, argparse, os, json, math

try:
    from econworkbench import __version__
except ImportError:  # run as a bare script rather than `python -m econworkbench.crosscheck`
    __version__ = "unknown"

COLUMNS = ("term", "estimate", "se", "pvalue")
GAPS = ("d_coef", "d_se_rel", "d_p")


def build_parser():
    ap = argparse.ArgumentParser(
        prog="econ-crosscheck",
        description="Cross-validate 2~N result CSVs (columns: term,estimate,se,pvalue). First CSV is the reference.")
    ap.add_argument("csvs", nargs="+", help="2~N result CSVs, first is the reference")
    ap.add_argument("--tol-coef", type=float, default=1e-6)
    ap.add_argument("--tol-se", type=float, default=1e-4)
    ap.add_argument("--tol-p", type=float, default=1e-4)
    ap.add_argument("--tol-exact", type=float, default=1e-10, help="bit-exact threshold (machine precision)")
    ap.add_argument("--json", action="store_true",
                    help="print the verdict as one JSON document instead of the text table (exit code unchanged)")
    return ap


GRADES = {"bit-exact": 0, "aligned": 1, "FAIL": 2}


def load(path):
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"missing column(s) {', '.join(missing)}")
        for r in reader:
            t = r["term"].strip()
            if t in rows:
                raise ValueError(f"term {t!r} appears twice")
            rows[t] = (float(r["estimate"]), float(r["se"]), float(r["pvalue"]))
    return rows


def grade(er, sr, pr, ep, sp, pp, args):
    dc = abs(er - ep)
    ds = abs(sr - sp) / max(sr, 1e-12)
    dp = abs(pr - pp)
    if not all(map(math.isfinite, (er, sr, pr, ep, sp, pp))):
        return "FAIL", dc, ds, dp  # NaN / inf on either side never counts as agreement
    if not (pr < 0.05) == (pp < 0.05):
        return "FAIL", dc, ds, dp
    if dc > args.tol_coef or dp > args.tol_p:
        return "FAIL", dc, ds, dp
    if dc <= args.tol_exact and ds <= args.tol_exact and dp <= args.tol_exact:
        return "bit-exact", dc, ds, dp
    if ds > args.tol_se:
        return "FAIL", dc, ds, dp
    return "aligned", dc, ds, dp


def assess(data, names, args):
    """Grade every file against the reference (first file) on the terms all files share."""
    common = sorted(set(data[0]).intersection(*map(set, data[1:])))
    pairs = []
    for i in range(1, len(data)):
        terms = []
        for t in common:
            g, dc, ds, dp = grade(*data[0][t], *data[i][t], args)
            terms.append({"term": t, "grade": g, **dict(zip(GAPS, (dc, ds, dp)))})
        pairs.append({"other": names[i], "terms": terms,
                      "counts": {g: sum(x["grade"] == g for x in terms) for g in GRADES},
                      "max_gap": {k: max(x[k] for x in terms) for k in GAPS} if terms else {}})
    worst = max((GRADES[x["grade"]] for p in pairs for x in p["terms"]), default=GRADES["FAIL"])
    return {"reference": names[0], "common": common, "pairs": pairs, "verdict": "PASS" if worst < GRADES["FAIL"] else "FAIL",
            "level": next(g for g, rank in GRADES.items() if rank == worst)}


def sci(x):
    """4.6e-08 -> 4.6e-8: one decimal, no leading zero in the exponent (the README's style)."""
    if not math.isfinite(x):
        return str(x)
    mantissa, exponent = f"{x:.1e}".split("e")
    return f"{mantissa}e{int(exponent)}"


def print_table(rep):
    ref, pairs = rep["reference"], rep["pairs"]
    w = max(20, *(len(ref + "vs" + p["other"]) + 2 for p in pairs))  # a header cell is as wide as a grade cell
    print(f"reference: {ref} | checking: {[p['other'] for p in pairs]}")
    print(f"{'term':<24}" + "".join(f"{ref + 'vs' + p['other']:<{w}}" for p in pairs))
    print("-" * (24 + w * len(pairs)))
    for j, t in enumerate(rep["common"]):
        print(f"{t:<24}" + "".join(f"{p['terms'][j]['grade']:<{w}}" for p in pairs))
    print("-" * (24 + w * len(pairs)))
    for p in pairs:
        c, g = p["counts"], p["max_gap"]
        print(f"{ref} vs {p['other']}: bit-exact {c['bit-exact']} | aligned {c['aligned']} | FAIL {c['FAIL']} "
              f"(of {len(p['terms'])})"
              + (f" | max d_coef {sci(g['d_coef'])}, d_se/se {sci(g['d_se_rel'])}, d_p {sci(g['d_p'])}" if g else ""))


def to_json(rep, data, names, paths, args):
    def clean(x):  # NaN / inf are not valid JSON: report them as null
        if isinstance(x, float):
            return x if math.isfinite(x) else None
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x
    common = set(rep["common"])
    doc = {"tool": "econ-crosscheck", "version": __version__,
           "tolerances": {k: getattr(args, k) for k in ("tol_coef", "tol_se", "tol_p", "tol_exact")},
           "files": [{"name": names[i], "path": paths[i], "not_compared": sorted(set(d) - common),
                      "values": {t: dict(zip(COLUMNS[1:], v)) for t, v in d.items()}} for i, d in enumerate(data)],
           **rep, "exit_code": 0 if rep["verdict"] == "PASS" else 1}
    print(json.dumps(clean(doc), indent=1, ensure_ascii=False))


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = build_parser()
    args = ap.parse_args(argv)

    if len(args.csvs) < 2:
        print("[FAIL] at least two CSVs are required")
        return 1

    names = [os.path.splitext(os.path.basename(p))[0] for p in args.csvs]
    data = []
    for p in args.csvs:
        try:
            data.append(load(p))
        except (OSError, ValueError) as e:
            print(f"[FAIL] {p}: not a usable result CSV ({e})")
            return 1

    rep = assess(data, names, args)
    if args.json:
        to_json(rep, data, names, args.csvs, args)
        return 0 if rep["verdict"] == "PASS" else 1
    for i in range(1, len(data)):
        extra = set(data[i]) ^ set(data[0])
        if extra:
            print(f"[WARN] {names[0]} vs {names[i]} term sets differ: "
                  f"ref-only {sorted(set(data[0]) - set(data[i]))} | {names[i]}-only {sorted(set(data[i]) - set(data[0]))}")
    if not rep["common"]:
        print("[FAIL] no common terms")
        return 1
    print_table(rep)
    if rep["verdict"] == "FAIL":
        print("\nRESULT: FAIL — stop interpreting; debug sample filters / weights / cluster level / vcov first")
        return 1
    print(f"\nRESULT: PASS ({rep['level']}) — all implementations agree "
          f"(bit-exact = machine precision, aligned = within tolerance); "
          f"identification strategy still needs human review")
    return 0


if __name__ == "__main__":
    sys.exit(main())
