"""crosscheck: the three verdicts, tolerance handling, term-set mismatches, CLI exit codes."""
import os
import re

import pytest
from helpers import write_results

from econworkbench import crosscheck


def defaults(**override):
    """argparse namespace with the parser's defaults, overridden by `override`."""
    ns = crosscheck.build_parser().parse_args(["a.csv", "b.csv"])
    vars(ns).update(override)
    return ns


def grade(ref, other, **override):
    """ref / other = (estimate, se, pvalue) -> verdict only."""
    return crosscheck.grade(*ref, *other, defaults(**override))[0]


# ------------------------------------------------------------------ grade()
def test_grade_identical_rows_are_bit_exact():
    assert grade((1.5, 0.2, 0.03), (1.5, 0.2, 0.03)) == "bit-exact"


def test_grade_three_levels_follow_the_three_tolerances():
    ref = (-0.103, 0.0936, 0.27)
    # estimate: inside 1e-10 -> bit-exact; inside 1e-6 -> aligned; outside -> FAIL
    assert grade(ref, (-0.103 + 5e-11, 0.0936, 0.27)) == "bit-exact"
    assert grade(ref, (-0.103 + 5e-9, 0.0936, 0.27)) == "aligned"
    assert grade(ref, (-0.103 + 2e-6, 0.0936, 0.27)) == "FAIL"
    # SE: relative to the reference SE, tolerance 1e-4 (here 9.36e-6 absolute)
    assert grade(ref, (-0.103, 0.0936 + 5e-6, 0.27)) == "aligned"
    assert grade(ref, (-0.103, 0.0936 + 1e-5, 0.27)) == "FAIL"
    # p-value: absolute tolerance 1e-4
    assert grade(ref, (-0.103, 0.0936, 0.27 + 5e-5)) == "aligned"
    assert grade(ref, (-0.103, 0.0936, 0.27 + 2e-4)) == "FAIL"


def test_grade_significance_flip_fails_even_inside_tolerance():
    # |dp| = 2e-5 is inside tol_p, but one side is significant at 5% and the other is not
    assert grade((0.5, 1.0, 0.04999), (0.5, 1.0, 0.05001)) == "FAIL"
    assert grade((0.5, 1.0, 0.05001), (0.5, 1.0, 0.04999)) == "FAIL"
    assert grade((0.5, 1.0, 0.04999), (0.5, 1.0, 0.04999)) == "bit-exact"
    # a flipped coefficient sign shows up as magnitude: FAIL
    assert grade((0.103, 0.0936, 0.27), (-0.103, 0.0936, 0.27)) == "FAIL"


def test_grade_relative_se_is_guarded_against_a_zero_reference():
    assert grade((0.5, 0.0, 0.5), (0.5, 1e-9, 0.5)) == "FAIL"
    assert grade((0.5, 0.0, 0.5), (0.5, 0.0, 0.5)) == "bit-exact"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_grade_non_finite_values_fail_instead_of_passing(bad):
    # NaN comparisons are all False, so identical NaNs used to fall through every test and grade "aligned"
    assert grade((bad, bad, bad), (bad, bad, bad)) == "FAIL"
    assert grade((1.0, 0.5, 0.5), (bad, 0.5, 0.5)) == "FAIL"
    assert grade((1.0, 0.5, 0.5), (1.0, 0.5, bad)) == "FAIL"


def test_grade_returns_the_three_gaps():
    g, dc, ds, dp = crosscheck.grade(1.0, 0.5, 0.25, 1.1, 0.6, 0.35, defaults())
    assert (g, dc, ds, dp) == ("FAIL", pytest.approx(0.1), pytest.approx(0.2), pytest.approx(0.1))


def test_grade_honours_custom_tolerances():
    ref, other = (1.0, 0.5, 0.5), (1.0 + 5e-6, 0.5, 0.5)
    assert grade(ref, other) == "FAIL"
    assert grade(ref, other, tol_coef=1e-5) == "aligned"
    assert grade(ref, other, tol_coef=1e-5, tol_exact=1e-5) == "bit-exact"


# ------------------------------------------------------------------ CLI
def run_cli(tmp_path, name_rows, *flags):
    paths = [write_results(tmp_path / f"{name}.csv", rows) for name, rows in name_rows.items()]
    return crosscheck.main([*paths, *flags])


def test_cli_exit_codes_and_result_lines(tmp_path, capsys):
    rows = [("x", -0.103, 0.0936, 0.27), ("y", 0.5, 0.25, 0.046)]
    assert run_cli(tmp_path, {"ref": rows, "py": rows}) == 0
    out = capsys.readouterr().out
    assert "RESULT: PASS (bit-exact)" in out and "ref vs py: bit-exact 2 | aligned 0 | FAIL 0 (of 2)" in out

    shifted = [("x", -0.103 + 0.01, 0.0936, 0.27), ("y", 0.5, 0.25, 0.046)]
    assert run_cli(tmp_path, {"ref": rows, "py": shifted}) == 1
    assert "RESULT: FAIL" in capsys.readouterr().out

    slightly = [("x", -0.103 + 1e-8, 0.0936, 0.27), ("y", 0.5, 0.25, 0.046)]
    assert run_cli(tmp_path, {"ref": rows, "py": slightly}) == 0
    assert "RESULT: PASS (aligned)" in capsys.readouterr().out


def test_cli_term_sets_differ_warns_and_grades_the_common_terms(tmp_path, capsys):
    ref = [("a", 1.0, 0.1, 0.0), ("b", 2.0, 0.1, 0.0), ("c", 3.0, 0.1, 0.0)]
    other = [("b", 2.0, 0.1, 0.0), ("c", 3.0, 0.1, 0.0), ("d", 4.0, 0.1, 0.0)]
    assert run_cli(tmp_path, {"ref": ref, "py": other}) == 0
    out = capsys.readouterr().out
    assert "[WARN] ref vs py term sets differ: ref-only ['a'] | py-only ['d']" in out
    assert "ref vs py: bit-exact 2 | aligned 0 | FAIL 0 (of 2)" in out  # only b and c compared
    table = [l.split()[0] for l in out.splitlines() if l[:1] in "abcd" and l[1:2] == " "]
    assert table == ["b", "c"]


def test_cli_no_common_terms_fails(tmp_path, capsys):
    assert run_cli(tmp_path, {"ref": [("a", 1.0, 0.1, 0.0)], "py": [("z", 1.0, 0.1, 0.0)]}) == 1
    assert "[FAIL] no common terms" in capsys.readouterr().out


def test_cli_needs_at_least_two_csvs(tmp_path, capsys):
    write_results(tmp_path / "ref.csv", [("a", 1.0, 0.1, 0.0)])
    assert crosscheck.main([str(tmp_path / "ref.csv")]) == 1
    assert "[FAIL] at least two CSVs are required" in capsys.readouterr().out


def test_cli_reports_unusable_input_instead_of_a_traceback(tmp_path, capsys):
    good = write_results(tmp_path / "good.csv", [("x", 1.0, 0.1, 0.3)])
    (tmp_path / "wide.csv").write_text("term,estimate,se\nx,1,0.1\n", encoding="utf-8")
    (tmp_path / "dup.csv").write_text("term,estimate,se,pvalue\nx,1,0.1,0.3\nx,2,0.2,0.6\n", encoding="utf-8")
    for bad, why in ((tmp_path / "missing.csv", "No such file"),
                     (tmp_path / "wide.csv", "missing column(s) pvalue"),
                     (tmp_path / "dup.csv", "term 'x' appears twice")):
        assert crosscheck.main([good, str(bad)]) == 1, bad
        out = capsys.readouterr().out
        assert out.startswith(f"[FAIL] {bad}: not a usable result CSV (") and why in out, bad
    assert crosscheck.load(good) == {"x": (1.0, 0.1, 0.3)}


def test_cli_summary_line_carries_the_measured_gaps(tmp_path, capsys):
    rows = [("x", -0.103, 0.0936, 0.27), ("y", 0.5, 0.25, 0.046)]
    run_cli(tmp_path, {"r_results": rows, "stata_results": [("x", -0.103 + 4.6e-8, 0.0936, 0.27), rows[1]]})
    out = capsys.readouterr().out
    assert "r_results vs stata_results: bit-exact 1 | aligned 1 | FAIL 0 (of 2) | " \
           "max d_coef 4.6e-8, d_se/se 0.0e0, d_p 0.0e0" in out
    header = next(l for l in out.splitlines() if l.startswith("term"))
    stata_col = header.index("r_resultsvsstata_results")
    row = next(l for l in out.splitlines() if l.startswith("x "))
    assert row.index("aligned") == stata_col  # the header sits exactly above its column


def test_cli_json_reports_values_gaps_and_tolerances(tmp_path, capsys):
    import json

    rows = [("x", -0.103, 0.0936, 0.27), ("y", 0.5, 0.25, 0.046)]
    paths = [write_results(tmp_path / "r.csv", rows),
             write_results(tmp_path / "py.csv", rows + [("extra", 1.0, 1.0, 0.5)]),
             write_results(tmp_path / "stata.csv", [("x", -0.103 + 4.6e-8, 0.0936, 0.27), ("y", 0.5, 0.25, 0.046)])]
    assert crosscheck.main([*paths, "--json"]) == 0
    out = capsys.readouterr().out
    doc = json.loads(out)  # nothing but JSON on stdout
    assert out.lstrip().startswith("{") and "RESULT" not in out
    p = crosscheck.build_parser().parse_args(["a", "b"])
    assert doc["tool"] == "econ-crosscheck" and doc["version"] == crosscheck.__version__
    assert doc["tolerances"] == {"tol_coef": p.tol_coef, "tol_se": p.tol_se, "tol_p": p.tol_p, "tol_exact": p.tol_exact}
    assert doc["reference"] == "r" and doc["common"] == ["x", "y"] and doc["verdict"] == "PASS"
    assert doc["level"] == "aligned" and doc["exit_code"] == 0
    assert [f["name"] for f in doc["files"]] == ["r", "py", "stata"]
    assert [f["not_compared"] for f in doc["files"]] == [[], ["extra"], []]  # py's extra term is not compared
    assert doc["files"][2]["values"]["x"] == {"estimate": pytest.approx(-0.103 + 4.6e-8), "se": 0.0936, "pvalue": 0.27}
    r_py, r_stata = doc["pairs"]
    assert r_py["other"] == "py" and r_py["counts"] == {"bit-exact": 2, "aligned": 0, "FAIL": 0}
    assert r_stata["counts"] == {"bit-exact": 1, "aligned": 1, "FAIL": 0}  # x is off by 4.6e-8, y is identical
    assert r_stata["terms"][0] == {"term": "x", "grade": "aligned", "d_coef": pytest.approx(4.6e-8),
                                   "d_se_rel": 0.0, "d_p": 0.0}
    assert r_stata["max_gap"] == {"d_coef": pytest.approx(4.6e-8), "d_se_rel": 0.0, "d_p": 0.0}

    assert crosscheck.main([*paths[:2], str(tmp_path / "stata.csv"), "--json", "--tol-coef", "1e-9"]) == 1
    doc = json.loads(capsys.readouterr().out)
    assert doc["verdict"] == "FAIL" and doc["level"] == "FAIL" and doc["exit_code"] == 1
    assert doc["pairs"][1]["terms"][0]["grade"] == "FAIL"


def test_cli_json_turns_non_finite_values_into_null_and_fails(tmp_path, capsys):
    import json

    nan = write_results(tmp_path / "nan.csv", [("x", "nan", "nan", "nan")])
    ref = write_results(tmp_path / "ref.csv", [("x", 1.0, 0.5, 0.3)])
    assert crosscheck.main([ref, nan, "--json"]) == 1
    doc = json.loads(capsys.readouterr().out)
    assert doc["files"][1]["values"]["x"] == {"estimate": None, "se": None, "pvalue": None}
    assert doc["pairs"][0]["terms"][0]["grade"] == "FAIL" and doc["pairs"][0]["max_gap"]["d_coef"] is None
    assert crosscheck.main([ref, nan]) == 1 and "RESULT: FAIL" in capsys.readouterr().out


def test_cli_worst_pair_decides(tmp_path, capsys):
    rows = [("x", -0.103, 0.0936, 0.27)]
    aligned = [("x", -0.103 + 1e-8, 0.0936, 0.27)]
    broken = [("x", -0.103 + 0.5, 0.0936, 0.27)]
    assert run_cli(tmp_path, {"ref": rows, "py": rows, "stata": aligned}) == 0
    assert "RESULT: PASS (aligned)" in capsys.readouterr().out
    assert run_cli(tmp_path, {"ref": rows, "py": rows, "stata": broken}) == 1
    assert "ref vs stata: bit-exact 0 | aligned 0 | FAIL 1 (of 1)" in capsys.readouterr().out


# ------------------------------------------------------------------ shipped example + README
def test_example_cs2021_grades_as_the_readme_says(tmp_path, capsys, root):
    ex = os.path.join(root, "examples", "cs2021_mpdta")
    files = [os.path.join(ex, n) for n in ("r_results.csv", "py_results.csv", "stata_results.csv")]
    assert crosscheck.main(files) == 0
    out = capsys.readouterr().out
    assert "r_results vs py_results: bit-exact 8 | aligned 0 | FAIL 0 (of 8)" in out
    assert "r_results vs stata_results: bit-exact 0 | aligned 8 | FAIL 0 (of 8)" in out

    r, py, stata = (crosscheck.load(f) for f in files)
    assert [round(d["overall_simple"][0], 7) for d in (r, py, stata)] == [-0.0399513] * 3
    gap = max(abs(r[t][i] - stata[t][i]) for t in r for i in (0, 1))
    assert 1e-10 < gap < 1e-6  # not machine precision, but well inside the "aligned" tolerance


# post-treatment ATT(g,t), doubly robust, no covariates, as printed by the `did` package vignette
# https://bcallaway11.github.io/did/articles/did-basics.html (opened 2026-12-26)
VIGNETTE = {"g2004_t2004": -0.0105, "g2004_t2005": -0.0704, "g2004_t2006": -0.1373, "g2004_t2007": -0.1008,
            "g2006_t2006": -0.0046, "g2006_t2007": -0.0412, "g2007_t2007": -0.0261}


def test_example_cs2021_agrees_with_the_did_vignette(root):
    """External reference: the committed R results reproduce a published table to its 4 printed decimals."""
    r = crosscheck.load(os.path.join(root, "examples", "cs2021_mpdta", "r_results.csv"))
    assert {t: round(v[0], 4) for t, v in r.items() if t in VIGNETTE} == VIGNETTE
    assert set(r) - set(VIGNETTE) == {"overall_simple"}


def test_readme_verdict_table_matches_the_parser_defaults(root):
    p = crosscheck.build_parser().parse_args(["a.csv", "b.csv"])
    fmt = lambda x: f"{x:.0e}".replace("e-0", "e-")  # 1e-6, not 1e-06
    for name in ("README.md", "README_CN.md"):
        with open(os.path.join(root, name), encoding="utf-8") as f:
            lines = f.read().splitlines()
        row = next(l for l in lines if l.startswith("| `aligned`"))
        assert set(re.findall(r"\d+e-\d+", row)) == {fmt(p.tol_coef), fmt(p.tol_se), fmt(p.tol_p)}, name
        row = next(l for l in lines if l.startswith("| `bit-exact`"))
        assert re.findall(r"\d+e-\d+", row) == [fmt(p.tol_exact)], name
