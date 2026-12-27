"""report: result CSVs -> three-line tables in LaTeX / Word / PNG (written to a temp directory)."""
import os
import sys
import warnings

import pytest
from helpers import write_results

from econworkbench import report

ROWS = [("x", 1.5, 0.2, 0.005), ("y", -0.25, 0.1, 0.03), ("z", 0.0, 0.5, 0.07)]
EX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "examples", "cs2021_mpdta")


def csvs(tmp_path, second=ROWS):
    return [write_results(tmp_path / "a.csv", ROWS), write_results(tmp_path / "b.csv", second)]


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def test_tex_is_pure_stdlib_and_self_contained(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "docx", None)       # -> ImportError if touched
    monkeypatch.setitem(sys.modules, "matplotlib", None)
    out = str(tmp_path / "table")
    assert report.main(csvs(tmp_path) + ["--title", "Table 1: OLS", "--out", out, "--format", "tex"]) == 0
    tex = read(out + ".tex")
    assert tex.splitlines()[:3] == ["\\begin{table}[htbp]", "\\centering", "\\caption{Table 1: OLS}"]
    for needle in ("\\begin{tabular}{lcc}", "\\toprule", " & (1) & (2) \\\\", "\\midrule",
                   "x & 1.500*** & 1.500*** \\\\", " & (0.200) & (0.200) \\\\",
                   "y & -0.250** & -0.250** \\\\", "z & 0.000* & 0.000* \\\\",
                   " & a & b \\\\", "\\bottomrule", "\\end{tabular}",
                   "Standard errors in parentheses.  *** p$<$0.01, ** p$<$0.05, * p$<$0.1", "\\end{table}"):
        assert needle in tex, needle
    assert not os.path.exists(out + ".docx") and not os.path.exists(out + ".png")


def test_decimals_and_missing_terms(tmp_path):
    out = str(tmp_path / "t")
    second = [("x", 1.5, 0.2, 0.005), ("w", 2.0, 1.0, 0.5)]  # y, z missing; w is extra (ignored: terms come from CSV 1)
    assert report.main(csvs(tmp_path, second) + ["--out", out, "--format", "tex", "--decimals", "2"]) == 0
    tex = read(out + ".tex")
    assert "x & 1.50*** & 1.50*** \\\\" in tex and " & (0.20) & (0.20) \\\\" in tex
    assert "y & -0.25** &  \\\\" in tex and "z & 0.00* &  \\\\" in tex and "w" not in tex


def test_out_directory_is_created(tmp_path):
    out = str(tmp_path / "new" / "nested" / "table")  # neither directory exists
    assert report.main(csvs(tmp_path) + ["--out", out, "--format", "tex"]) == 0
    assert os.path.getsize(out + ".tex") > 0


def test_stars_follow_the_note():
    assert [report.stars(p) for p in (0.0, 0.0099, 0.01, 0.049, 0.05, 0.099, 0.1, 0.9)] == ["***", "***", "**", "**", "*", "*", "", ""]


def test_tex_escape_is_a_single_pass():
    assert report.tex_escape("g2004_t2004") == "g2004\\_t2004"
    assert report.tex_escape("a&b#c$d%e{f}") == "a\\&b\\#c\\$d\\%e\\{f\\}"
    assert report.tex_escape("x^2 ~ y \\ z") == "x\\textasciicircum{}2 \\textasciitilde{} y \\textbackslash{} z"
    assert report.tex_escape("plain text 1.5 (0.2)") == "plain text 1.5 (0.2)"


NAMES = [("ln_hp", 1.5, 0.2, 0.005), ("x#1", 2.0, 1.0, 0.05), ("a&b_c", 0.0, 1.0, 0.5)]


def test_tex_escapes_term_and_model_names_but_leaves_the_title_alone(tmp_path):
    files = [write_results(tmp_path / "r_ols.csv", NAMES), write_results(tmp_path / "py_ols.csv", NAMES)]
    out = str(tmp_path / "t")
    assert report.main(files + ["--title", "R&D", "--out", out, "--format", "tex"]) == 0
    tex = read(out + ".tex")
    assert "\\caption{R&D}" in tex  # the title is the author's LaTeX: inserted verbatim, escaping is up to you
    assert "ln\\_hp & 1.500*** & 1.500*** \\\\" in tex
    assert "x\\#1 & 2.000* & 2.000* \\\\" in tex and "a\\&b\\_c & 0.000 & 0.000 \\\\" in tex
    assert " & r\\_ols & py\\_ols \\\\" in tex
    assert "ln_hp" not in tex and "x#1" not in tex and "a&b" not in tex and "r_ols" not in tex


def test_docx_three_line_table(tmp_path):
    pytest.importorskip("docx", reason="python-docx missing (pip install econworkbench[report])")
    from docx import Document

    out = str(tmp_path / "table")
    assert report.main(csvs(tmp_path) + ["--title", "Main results", "--out", out, "--format", "docx"]) == 0
    doc = Document(out + ".docx")
    assert doc.paragraphs[0].text == "Main results" and doc.paragraphs[0].runs[0].font.bold
    (table,) = doc.tables
    assert len(table.rows) == 1 + 2 * len(ROWS) + 1  # header, estimate + SE per term, model names
    cell = lambda r, c: table.cell(r, c).text
    assert [cell(0, c) for c in range(3)] == ["", "(1)", "(2)"]
    assert [cell(1, c) for c in range(3)] == ["x", "1.500***", "1.500***"]
    assert [cell(2, c) for c in range(3)] == ["", "(0.200)", "(0.200)"]
    assert [cell(3, c) for c in range(3)] == ["y", "-0.250**", "-0.250**"]
    assert [cell(len(table.rows) - 1, c) for c in range(3)] == ["", "a", "b"]
    assert doc.styles["Normal"].font.name == "Times New Roman" and "Standard errors in parentheses" in doc.paragraphs[-1].text


def test_docx_keeps_names_verbatim(tmp_path):
    pytest.importorskip("docx", reason="python-docx missing (pip install econworkbench[report])")
    from docx import Document

    out = str(tmp_path / "t")
    files = [write_results(tmp_path / "r_ols.csv", NAMES)]  # escaping is for LaTeX only
    assert report.main(files + ["--title", "R&D", "--out", out, "--format", "docx"]) == 0
    doc = Document(out + ".docx")
    (table,) = doc.tables
    assert [table.cell(1 + 2 * i, 0).text for i in range(len(NAMES))] == [n[0] for n in NAMES]
    assert table.cell(len(table.rows) - 1, 1).text == "r_ols" and doc.paragraphs[0].text == "R&D"


def test_png_preview(tmp_path):
    pytest.importorskip("matplotlib", reason="matplotlib missing (pip install econworkbench[report])")
    pytest.importorskip("docx", reason="python-docx missing (pip install econworkbench[report])")
    out = str(tmp_path / "table")
    assert report.main(csvs(tmp_path) + ["--title", "Preview", "--out", out]) == 0  # default --format tex,docx,png
    for ext in ("tex", "docx", "png"):
        assert os.path.getsize(out + "." + ext) > 0, ext
    with open(out + ".png", "rb") as f:
        assert f.read(8) == b"\x89PNG\r\n\x1a\n"


def test_unusable_csv_is_reported_not_a_traceback(tmp_path, capsys):
    good = write_results(tmp_path / "good.csv", ROWS)
    wide = tmp_path / "wide.csv"
    wide.write_text("term,estimate,se\nx,1,0.1\n", encoding="utf-8")
    out = str(tmp_path / "t")
    for bad, why in ((tmp_path / "nope.csv", "No such file"), (wide, "missing column(s) pvalue")):
        assert report.main([str(good), str(bad), "--out", out, "--format", "tex"]) == 1, bad
        out_text = capsys.readouterr().out
        assert out_text.startswith(f"[FAIL] {bad}: not a usable result CSV (") and why in out_text, bad
    assert not os.path.exists(out + ".tex")  # nothing is written from a half-read input


def test_png_renders_cjk_text_when_a_cjk_font_is_installed(tmp_path):
    pytest.importorskip("matplotlib", reason="matplotlib missing (pip install econworkbench[report])")
    pytest.importorskip("docx", reason="python-docx missing (pip install econworkbench[report])")
    if report.cjk_fallback() is None:
        pytest.skip("no installed font carries CJK glyphs: the PNG preview would show empty boxes")
    files = [write_results(tmp_path / "r.csv", [("ln_房价", -0.103, 0.0936, 0.271), ("常数项", 1.5, 0.2, 0.005)])]
    out = str(tmp_path / "table1")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert report.main(files + ["--title", "表1 主回归", "--out", out, "--format", "png"]) == 0
    assert not [w for w in caught if "missing from font" in str(w.message)]  # the CN README's own example
    with open(out + ".png", "rb") as f:
        assert f.read(8) == b"\x89PNG\r\n\x1a\n"


def test_committed_example_table_tex_is_what_the_code_produces(root, tmp_path):
    """examples/cs2021_mpdta/table1.tex is a shipped artifact: it must not drift from econ-report."""
    ex = os.path.join(root, "examples", "cs2021_mpdta")
    files = [os.path.join(ex, n) for n in ("r_results.csv", "py_results.csv", "stata_results.csv")]
    out = str(tmp_path / "table1")
    title = "Minimum Wage and Teen Employment: CS(2021) Triple Estimates"
    assert report.main(files + ["--title", title, "--out", out, "--format", "tex"]) == 0
    shipped = read(os.path.join(ex, "table1.tex")).replace("\r\n", "\n")
    assert read(out + ".tex") == shipped
