"""Documentation that makes claims about behaviour keeps them honest: README statements and shipped artifacts
are pinned against the code (exit codes, the committed example verdict and table)."""
import json
import os
import re
import subprocess
import sys

from helpers import write_card, write_results

from econworkbench import crosscheck

EX = ("r_results.csv", "py_results.csv", "stata_results.csv")


def exit_code(module, *argv):
    """Run a CLI in a subprocess, the way a shell or CI sees it (sys.exit(msg) -> status 1, argparse -> 2)."""
    r = subprocess.run([sys.executable, "-m", "econworkbench." + module, *argv],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return r.returncode


def test_exit_codes_follow_the_documented_rule(tmp_path, root):
    """0 = pass; 1 = FAIL / FLAG / halt, or input the tool could not read; 2 = could not run at all
    (econ-design's own input errors, and argparse in every CLI)."""
    good = write_results(tmp_path / "a.csv", [("x", 1.0, 0.1, 0.5)])
    same = write_results(tmp_path / "b.csv", [("x", 1.0, 0.1, 0.5)])
    off = write_results(tmp_path / "c.csv", [("x", 2.0, 0.1, 0.5)])
    wide = tmp_path / "wide.csv"
    wide.write_text("term,estimate,se\nx,1,0.1\n", encoding="utf-8")
    card = write_card(tmp_path / "card.md", 标题="t", workdir="wd", G0_放行="空", G1_放行="空")

    assert exit_code("crosscheck", good, same) == 0
    assert exit_code("crosscheck", good, off) == 1  # FAIL
    assert exit_code("crosscheck", good) == 1  # one CSV
    assert exit_code("crosscheck", good, str(wide)) == 1  # input it cannot read
    assert exit_code("crosscheck", good, same, "--nope") == 2  # argparse
    assert exit_code("design", "--n-clusters", "70") == 0
    assert exit_code("design", "--n-clusters", "12", "--treatment", "staggered") == 1  # FLAG
    assert exit_code("design") == 2  # nothing to lint
    assert exit_code("design", "--results", str(wide)) == 2  # input it cannot read
    assert exit_code("report", good, "--out", str(tmp_path / "t"), "--format", "tex") == 0
    assert exit_code("report", good, str(wide), "--out", str(tmp_path / "t"), "--format", "tex") == 1
    assert exit_code("report", "--nope") == 2
    assert exit_code("pipeline") == 1  # no card
    assert exit_code("pipeline", "--help") == 0  # usage
    assert exit_code("pipeline", str(tmp_path / "nope.md")) == 1  # [FATAL] cannot read card
    assert exit_code("pipeline", card) == 1  # halted at gate0
    assert exit_code("pipeline", card, "--ci") == 0  # a gate waiting for a signature is green in CI
    assert exit_code("pipeline", card, "--resum") == 1  # [FATAL] unknown argument


def test_readme_states_the_exit_code_rule(root):
    with open(os.path.join(root, "README.md"), encoding="utf-8") as f:
        text = f.read()
    assert "exits 0 on pass and 1 on FAIL / FLAG / halt" in text and "uses 2 for" in text


def test_readme_states_the_number_of_tests(root):
    """The Status section quotes a test count: it has to be what this checkout collects, in both languages.
    (Counted in a fresh `pytest --collect-only`, so a `-k` or single-file run of this suite still passes.)"""
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
                       cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    n = int(re.search(r"(\d+) tests? collected", r.stdout).group(1))
    with open(os.path.join(root, "README.md"), encoding="utf-8") as f:
        en = f.read()
    with open(os.path.join(root, "README_CN.md"), encoding="utf-8") as f:
        cn = f.read()
    assert f"holds {n} pytest tests" in en, "README.md Status section"
    assert f"共 {n} 个 pytest 测试" in cn, "README_CN.md 状态一节"


def test_committed_example_verdict_is_what_the_code_prints(root):
    """examples/cs2021_mpdta/verdict.json is `econ-crosscheck --json` on the committed CSVs: it must not drift."""
    ex = os.path.join(root, "examples", "cs2021_mpdta")
    r = subprocess.run([sys.executable, "-m", "econworkbench.crosscheck", *EX, "--json"], cwd=ex,
                       capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 0
    with open(os.path.join(ex, "verdict.json"), encoding="utf-8") as f:
        committed = json.load(f)
    assert json.loads(r.stdout) == committed
    assert committed["tool"] == "econ-crosscheck" and committed["version"] == crosscheck.__version__
    assert committed["verdict"] == "PASS" and committed["level"] == "aligned" and committed["exit_code"] == 0
    assert [p["other"] for p in committed["pairs"]] == ["py_results", "stata_results"]
    assert committed["pairs"][1]["max_gap"]["d_coef"] == 4.6388171803801725e-08  # the "4.6e-8" quoted in the READMEs
