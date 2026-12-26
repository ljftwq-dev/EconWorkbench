"""design: script scan, the three rules (CLUSTER / STAGGER / PRETREND), chi2 critical values, CLI exit codes."""
import math
import os
import re

import pytest
from helpers import write_results

from econworkbench import design


# ------------------------------------------------------------------ helpers
def findings(lines):
    """[(level, rule, message)] from a rule's output list (continuation lines dropped)."""
    return [m.groups() for m in (re.match(r"\[\s*(\w+)\]\s+(\w+)\s+(.*)", l) for l in lines) if m]


def run_rule(rule, *args):
    lines = []
    rule(*args, lines)
    return lines


def event_rows(ests, ses=None, ps=None):
    """Pre-period rows rel_-k (k = n..1) with the given estimates; se / p default to 0.01 / 0.5."""
    n = len(ests)
    return [(f"rel_-{n - i}", e, s, p)
            for i, (e, s, p) in enumerate(zip(ests, ses or [0.01] * n, ps or [0.5] * n))]


def lint(tmp_path=None, rows=None, pattern=None, csv=None):
    """Run rule_pretrend on rows written to a temp CSV (or on an existing `csv` path)."""
    lines = []
    design.rule_pretrend(csv or write_results(tmp_path / "events.csv", rows), pattern, lines)
    return lines


def _chi2_cdf(x, k):
    """Chi-square CDF = regularized lower incomplete gamma P(k/2, x/2): series + continued fraction."""
    a, z = k / 2, x / 2
    if x <= 0:
        return 0.0
    log = -z + a * math.log(z) - math.lgamma(a)
    if z < a + 1:  # series for P
        ap, term, total = a, 1 / a, 1 / a
        for _ in range(10000):
            ap += 1
            term *= z / ap
            total += term
            if abs(term) < abs(total) * 1e-16:
                break
        return total * math.exp(log)
    tiny = 1e-300  # modified Lentz continued fraction for Q
    b, c, d, h = z + 1 - a, 1 / tiny, 1 / (z + 1 - a), 1 / (z + 1 - a)
    for i in range(1, 10000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-16:
            break
    return 1 - math.exp(log) * h


def _chi2_quantile(k, p):
    """Quantile by bisection — an independent reference for the shipped table / approximation."""
    lo, hi = 0.0, k + 50.0
    while _chi2_cdf(hi, k) < p:
        hi *= 2
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if _chi2_cdf(mid, k) < p else (lo, mid)
    return (lo + hi) / 2


# ------------------------------------------------------------------ script scan
def test_scan_script_detects_language_specific_commands(tmp_path):
    def scan(name, text):
        p = tmp_path / name
        p.write_text(text, encoding="utf-8")
        return design.scan_script(str(p))

    assert scan("a.do", "* not reghdfe\nreghdfe y x, absorb(id year) vce(cluster state)\n") == {
        "twfe": {"stata"}, "cluster": {"stata"}, "modern": set(), "ext": ".do"}
    # several patterns sit under more than one language (`csdid`, `att_gt`, `cluster =`): only the
    # presence of a hit matters to the rules, the language label is informational
    assert scan("b.do", "csdid y x, ivar(i) time(t) gvar(g)\n")["modern"] == {"stata", "python"}
    r = scan("a.R", "att_gt(...)  # modern estimator\nfeols(y ~ x | id + t, data = d, cluster = ~state)\n")
    assert r == {"twfe": {"R"}, "cluster": {"R", "python"}, "modern": {"R", "python"}, "ext": ".r"}
    py = scan("a.py", "m = PanelOLS(y, X, entity_cols=['i']).fit(cov_type='clustered')\n")
    assert py == {"twfe": {"python"}, "cluster": {"python"}, "modern": set(), "ext": ".py"}
    assert "error" in design.scan_script(str(tmp_path / "missing.do"))


# ------------------------------------------------------------------ CLUSTER
def test_rule_cluster_thresholds():
    (level, rule, msg), = findings(run_rule(design.rule_cluster, 50, False))
    assert (level, rule, msg) == ("OK", "CLUSTER", "n_clusters=50 >= 50 — asymptotic CRVE acceptable")
    for n in (30, 49):
        lines = run_rule(design.rule_cluster, n, False)
        (level, rule, msg), = findings(lines)
        assert (level, rule) == ("WARN", "CLUSTER") and f"n_clusters={n} in 30-49" in msg
        assert "boottest" in lines[0] and "Cameron, Gelbach & Miller (2008)" in lines[0]
    lines = run_rule(design.rule_cluster, 29, False)
    (level, rule, msg), = findings(lines)
    assert (level, rule) == ("FLAG", "CLUSTER") and "n_clusters=29 < 30" in msg and "boottest" in lines[0]


def test_rule_cluster_without_a_count():
    assert run_rule(design.rule_cluster, None, False) == []  # nothing supplied, nothing to say
    lines = run_rule(design.rule_cluster, None, True)
    assert [(l, r) for l, r, _ in findings(lines)] == [("WARN", "CLUSTER")] and "pass --n-clusters N" in lines[0]


# ------------------------------------------------------------------ STAGGER
def scan(twfe=(), modern=()):
    return {"twfe": set(twfe), "cluster": set(), "modern": set(modern), "ext": ".do"}


def test_rule_stagger():
    assert run_rule(design.rule_stagger, None, "staggered") == []  # no script -> rule silent
    lines = run_rule(design.rule_stagger, scan(modern=["stata"]), "staggered")
    (level, rule, msg), = findings(lines)
    assert (level, rule) == ("OK", "STAGGER") and "csdid" in msg and "Callaway & Sant'Anna (2021)" in lines[0]

    (level, rule, msg), = findings(run_rule(design.rule_stagger, scan(), "staggered"))
    assert (level, rule) == ("WARN", "STAGGER") and "no regression command recognized" in msg

    lines = run_rule(design.rule_stagger, scan(twfe=["stata"]), "staggered")
    (level, rule, msg), = findings(lines)
    assert (level, rule) == ("FLAG", "STAGGER") and "already-treated units act as controls" in msg
    assert "Sun-Abraham" in lines[0] and "Goodman-Bacon (2021)" in lines[0]

    lines = run_rule(design.rule_stagger, scan(twfe=["stata"]), "unknown")
    assert [(l, r) for l, r, _ in findings(lines)] == [("WARN", "STAGGER")] and "pass --treatment staggered" in lines[0]
    assert [(l, r) for l, r, _ in findings(run_rule(design.rule_stagger, scan(twfe=["stata"]), "common"))] == [("OK", "STAGGER")]


# ------------------------------------------------------------------ chi2_95
def test_chi2_95_table_matches_numerically_integrated_quantiles():
    for df in range(1, 16):
        assert design.chi2_95(df) == pytest.approx(_chi2_quantile(df, 0.95), rel=2.5e-4), df
    assert design.chi2_95(1) == 3.841 and design.chi2_95(4) == 9.488 and design.chi2_95(15) == 25.000


def test_chi2_95_wilson_hilferty_tail_stays_close_and_monotone():
    for df in (16, 17, 20, 30, 50, 100, 500):
        assert design.chi2_95(df) == pytest.approx(_chi2_quantile(df, 0.95), rel=1e-3), df
    crits = [design.chi2_95(df) for df in range(1, 40)]
    assert crits == sorted(crits) and crits[15] > crits[14]


def test_chi2_95_rejects_non_positive_df():
    for df in (0, -3):
        with pytest.raises(ValueError):
            design.chi2_95(df)


# ------------------------------------------------------------------ PRETREND parsing
def test_parse_pre_terms_default_notations():
    rows = {"rel_-2": (0.0, 0.1, 0.9), "rel_-1": (0.1, 0.1, 0.3), "rel_0": (0.5, 0.1, 0.0),
            "lead_3": (0.5, 0.1, 0.0), "PRE_-4": (0.0, 0.1, 0.9), "x": (1.0, 0.1, 0.0)}
    pre = design.parse_pre_terms(rows, None)
    assert [(k, t) for k, t, *_ in pre] == [(-4.0, "PRE_-4"), (-2.0, "rel_-2"), (-1.0, "rel_-1")]  # k < 0 only, sorted


def test_parse_pre_terms_group_time_notation():
    rows = {"g2004_t2003": (0.0, 0.1, 0.9), "g2004_t2002": (0.0, 0.1, 0.9), "g2003_t2002": (0.0, 0.1, 0.9),
            "g2004_t2004": (0.5, 0.1, 0.0), "g2003_t2004": (0.5, 0.1, 0.0)}
    pre = design.parse_pre_terms(rows, None)
    assert [(k, t) for k, t, *_ in pre] == [(-2.0, "g2004_t2002"), (-1.0, "g2003_t2002"), (-1.0, "g2004_t2003")]


def test_parse_pre_terms_custom_pattern():
    rows = {"t-2": (0.0, 0.1, 0.9), "t-1": (0.0, 0.1, 0.9), "t+1": (0.5, 0.1, 0.0), "t+2": (0.5, 0.1, 0.0)}
    pre = design.parse_pre_terms(rows, r"t(?P<k>[+-]\d+)")
    assert [(k, t) for k, t, *_ in pre] == [(-2.0, "t-2"), (-1.0, "t-1")]
    assert design.parse_pre_terms(rows, r"(?P<k>\d+)") == []  # no minus sign captured -> nothing is pre


# ------------------------------------------------------------------ PRETREND rule
def test_pretrend_rule_on_the_example_files(root):
    demo = os.path.join(root, "examples", "design_demo")
    bad = findings(lint(csv=os.path.join(demo, "events_bad.csv")))
    assert [(lvl, rule) for lvl, rule, _ in bad] == [("FLAG", "PRETREND")] * 2 + [("WARN", "PRETREND")]
    assert "2/4 pre-period coefficients individually significant at 5% (rel_-2, rel_-1)" in bad[0][2]
    assert "pre-trend chi2 (diagonal) = 25.87 > 95% critical 9.49 (df=4)" in bad[1][2]
    assert "covariances between pre-coefficients ignored" in bad[1][2]
    assert "monotone drift" in bad[2][2]

    clean = findings(lint(csv=os.path.join(demo, "events_clean.csv")))
    assert [(lvl, rule) for lvl, rule, _ in clean] == [("OK", "PRETREND")]
    assert "none individually significant, pre-trend chi2 (diagonal) = 0.34 <= 9.49" in clean[0][2]


def test_pretrend_joint_statistic_is_the_sum_of_squared_t_ratios(tmp_path):
    # every |t| is below 2 -> nothing individually significant; the diagonal statistic still rejects
    ests, ses = [0.002, -0.010, 0.028, -0.045], [0.008, 0.009, 0.010, 0.011]
    (level, rule, msg), = findings(lint(tmp_path, event_rows(ests, ses)))
    W = sum((e / s) ** 2 for e, s in zip(ests, ses))
    assert (level, rule) == ("FLAG", "PRETREND")
    assert msg == (f"pre-trend chi2 (diagonal) = {W:.2f} > 95% critical {design.chi2_95(4):.2f} (df=4) — "
                   "sum of squared t-ratios, covariances between pre-coefficients ignored; parallel trends rejected")


def test_pretrend_individual_significance_needs_two_coefficients(tmp_path):
    def run(n, sig):
        rows = event_rows([0.001] * n, ps=[0.01 if i in sig else 0.5 for i in range(n)])
        return findings(lint(tmp_path, rows))

    assert [l for l, _, _ in run(4, {1})] == ["OK"]
    (level, rule, msg), = run(4, {1, 2})
    assert (level, rule) == ("FLAG", "PRETREND")
    assert msg.startswith("2/4 pre-period coefficients individually significant at 5% (rel_-3, rel_-2)")
    assert [l for l, _, _ in run(8, {3})] == ["OK"]
    # the "> 25%" clause never binds on its own: 2 of 8 is flagged by the ">= 2" clause
    (level, rule, msg), = run(8, {3, 6})
    assert (level, rule) == ("FLAG", "PRETREND") and msg.startswith("2/8 pre-period coefficients")
    (level, rule, msg), = run(8, {0, 7})
    assert msg.startswith("2/8 pre-period coefficients individually significant at 5% (rel_-8, rel_-1)")


def test_pretrend_monotone_drift_warns_at_three_steps(tmp_path):
    # a drift WARN does not count as "flagged": the OK line (no FLAG) is still appended
    lines = lint(tmp_path, event_rows([0.001, 0.002, 0.003, 0.004]))
    assert [(l, r) for l, r, _ in findings(lines)] == [("WARN", "PRETREND"), ("OK", "PRETREND")]
    assert "move in one direction for 3 consecutive steps" in lines[0]
    assert [l for l, _, _ in findings(lint(tmp_path, event_rows([0.004, 0.003, 0.002, 0.001])))] == ["WARN", "OK"]
    assert [l for l, _, _ in findings(lint(tmp_path, event_rows([0.001, 0.002, 0.003])))] == ["OK"]  # only 2 steps
    assert [l for l, _, _ in findings(lint(tmp_path, event_rows([0.001, -0.001] * 3)))] == ["OK"]  # zig-zag


def test_pretrend_rule_needs_two_pre_periods(tmp_path):
    for rows in (event_rows([0.1], ps=[0.01]), [("rel_0", 0.1, 0.01, 0.01)]):
        lines = lint(tmp_path, rows)
        (level, rule, msg), = findings(lines)
        assert (level, rule) == ("WARN", "PRETREND") and "pre-period coefficient(s) recognized — pre-trend not testable" in msg
        assert "or pass --pre-pattern with a named group (?P<k>...)" in lines[0]


# ------------------------------------------------------------------ CLI
def run_cli(*flags):
    return design.main([str(f) for f in flags])


def test_cli_bad_study_is_flagged_good_study_is_clean(tmp_path, capsys, root):
    demo = os.path.join(root, "examples", "design_demo")
    out = tmp_path / "new dir" / "lint.md"  # --out may name a directory that does not exist yet
    assert run_cli("--script", os.path.join(demo, "bad_study.do"), "--n-clusters", "12", "--treatment", "staggered",
                   "--results", os.path.join(demo, "events_bad.csv"), "--out", out) == 1
    text = capsys.readouterr().out
    assert "RESULT: FLAG" in text and "[FLAG] CLUSTER" in text and "[FLAG] STAGGER" in text and "[FLAG] PRETREND" in text
    assert "# EconWorkbench design lint" in out.read_text(encoding="utf-8") and "[FLAG] PRETREND" in out.read_text(encoding="utf-8")

    assert run_cli("--script", os.path.join(demo, "good_study.do"), "--n-clusters", "230", "--treatment", "staggered",
                   "--results", os.path.join(demo, "events_clean.csv")) == 0
    assert "RESULT: CLEAN" in capsys.readouterr().out


def test_cli_input_errors_exit_2(tmp_path, capsys):
    assert run_cli() == 2 and "[FAIL] nothing to lint" in capsys.readouterr().out
    assert run_cli("--script", tmp_path / "nope.do") == 2 and "[FAIL] cannot read script" in capsys.readouterr().out
    bad = tmp_path / "bad.csv"
    bad.write_text("term,estimate\nx,1\n", encoding="utf-8")
    assert run_cli("--results", bad) == 2 and "[FAIL] cannot parse results CSV" in capsys.readouterr().out
