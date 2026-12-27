"""pipeline: the two gates, persisted state and resume, the three audits, shell-free command execution."""
import importlib.util
import json
import os
import shutil
import sys

import pytest
from helpers import write_card, write_results

from econworkbench import pipeline

pytest.importorskip("yaml", reason="spec cards are YAML (pip install econworkbench[pipeline])")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "examples", "pipeline_demo")
CS = os.path.join(ROOT, "examples", "cs2021_mpdta")

# a minimal card: G0 signed, every human step manual, both machine steps skipped
BASE = {"标题": "smoke", "workdir": "wd", "data_step": "manual", "estimate_step": "manual",
        "crosscheck_pairs": "skip", "lint_config": "{skip: true}", "G0_放行": "tester 2026", "G1_放行": "空"}
ROW = ("x", -0.103, 0.0936, 0.271)
ROWS = [ROW, ("y", 0.5, 0.25, 0.0455)]


def needs(*modules):
    missing = [m for m in modules if importlib.util.find_spec(m) is None]
    return pytest.mark.skipif(missing, reason="needs " + ", ".join(missing) + " (pip install econworkbench[report,pipeline])")


def fresh():
    return {"done": [], "failed": None, "waiting": None, "log": []}


def card(wd, **fields):
    return {"标题": "smoke", "workdir": str(wd), **fields}


def run(card_path, *flags):
    return pipeline.main([card_path, *flags])


def state(wd):
    with open(os.path.join(wd, ".pipeline_state.json"), encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def fake_cli(monkeypatch):
    """Intercept the package's own CLI subprocesses (argv lists): record them, return scripted exit codes.
    Author command lines (str) still run for real."""
    real = pipeline.run_cmd
    calls, rc = [], {}

    def fake(cmd, cwd):
        if isinstance(cmd, str):
            return real(cmd, cwd)
        calls.append([str(a) for a in cmd])
        return rc.get(cmd[2].rsplit(".", 1)[1], 0)

    monkeypatch.setattr(pipeline, "run_cmd", fake)
    return calls, rc


# ------------------------------------------------------------------ card and step registry
def test_every_step_has_a_runner_in_the_documented_order():
    assert list(pipeline.RUNNERS) == pipeline.STEPS == [
        "gate0", "data", "estimate", "crosscheck", "lint", "report", "draft",
        "data_audit", "number_check", "format_check", "gate1"]


@needs("pandas")
def test_a_relative_workdir_is_resolved_against_the_card(tmp_path, fake_cli):
    c = write_card(tmp_path / "proj" / "card.md", **BASE)
    loaded = pipeline.load_card(c)
    assert loaded["workdir"] == "wd" and loaded["_card_dir"] == str(tmp_path / "proj")
    assert loaded["标题"] == "smoke" and loaded["lint_config"] == {"skip": True}
    assert run(c) == 1  # pauses at gate1
    assert state(tmp_path / "proj" / "wd")["done"] == pipeline.STEPS[:-1]


@pytest.mark.parametrize("yaml_block, message", [
    ("workdir: wd\nG0_放行: a\n", "card missing required field: 标题"),
    ("标题: t\nG0_放行: a\n", "card missing required field: workdir"),
    ("标题: t\nworkdir: wd\n", "card missing required field: G0_放行"),
])
def test_load_card_refuses_an_incomplete_card(tmp_path, yaml_block, message):
    p = tmp_path / "card.md"
    p.write_text(f"# card\n\n```yaml\n{yaml_block}```\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        pipeline.load_card(str(p))
    assert message in str(e.value.code)


def test_load_card_requires_a_yaml_block(tmp_path):
    p = tmp_path / "card.md"
    p.write_text("# just prose, no contract\n", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        pipeline.load_card(str(p))
    assert "card has no ```yaml ...``` block" in str(e.value.code)


@pytest.mark.parametrize("name, text, message", [
    ("missing.md", None, "cannot read card"),
    ("broken.md", "```yaml\n标题: [unclosed\n```\n", "card YAML does not parse"),
    ("empty.md", "```yaml\n```\n", "card YAML block must be a mapping"),
    ("list.md", "```yaml\n- 标题: a\n- workdir: b\n```\n", "card YAML block must be a mapping"),
])
def test_load_card_reports_an_unusable_card_instead_of_a_traceback(tmp_path, name, text, message):
    p = tmp_path / name
    if text is not None:
        p.write_text(text, encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        pipeline.load_card(str(p))
    assert str(e.value.code).startswith(f"[FATAL] {message}"), name


def test_cli_rejects_unknown_arguments_and_a_dangling_step_flag(tmp_path):
    c = write_card(tmp_path / "card.md", **BASE)
    for flags, message in ((["--resum"], "unknown argument(s) ['--resum']"),
                           (["--step"], "--step needs a step name"),
                           (["--step", "nope"], "unknown step nope")):
        with pytest.raises(SystemExit) as e:
            run(c, *flags)
        assert message in str(e.value.code), flags
    assert not (tmp_path / "wd" / ".pipeline_state.json").exists()  # nothing ran


@needs("pandas")
def test_an_unreadable_state_file_is_reported(tmp_path):
    c = write_card(tmp_path / "card.md", **BASE)
    assert run(c) == 1
    (tmp_path / "wd" / ".pipeline_state.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        run(c)
    assert "is unreadable" in str(e.value.code) and "remove it or run with --reset" in str(e.value.code)
    assert run(c, "--reset") == 1  # the way out works
    (tmp_path / "wd" / ".pipeline_state.json").write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        run(c)
    assert "is not a JSON object" in str(e.value.code)


# ------------------------------------------------------------------ gates
@pytest.mark.parametrize("signature, signed", [
    ("空", False), ("", False), (None, False), ("   ", False), ("李雷 2026-09-12", True), ("signed-off", True)])
def test_gate_signature_rule(signature, signed):
    st = fresh()
    assert pipeline.gate({"G0_放行": signature}, st, 0, "topic sign-off") is signed
    assert (st["waiting"] == "gate0") is (not signed)
    assert st["log"] == [f"[gate0] signed off: {signature}" if signed else
                         "[gate0] PAUSED: waiting for author signature on G0_放行 (topic sign-off)"]


def test_gate0_unsigned_halts_before_any_work(tmp_path, capsys, fake_cli):
    calls, _ = fake_cli
    c = write_card(tmp_path / "card.md", **{**BASE, "G0_放行": "空", "data_step": "echo run >> count.txt"})
    assert run(c) == 1
    out = capsys.readouterr().out
    assert "[gate0] PAUSED: waiting for author signature on G0_放行 (topic sign-off)" in out
    assert "[STOP] pipeline halted at gate0 (state saved; rerun to resume)" in out
    assert calls == [] and not (tmp_path / "wd" / "count.txt").exists()
    st = state(tmp_path / "wd")
    assert st["done"] == [] and st["waiting"] == "gate0" and st["failed"] is None


@needs("pandas")
def test_ci_mode_treats_unsigned_gates_as_green_but_not_real_failures(tmp_path, capsys, fake_cli):
    _, rc = fake_cli
    c = write_card(tmp_path / "card.md", **{**BASE, "G0_放行": "空"})
    assert run(c, "--ci") == 0
    assert "[CI] stopped at gate0 (gate awaiting signature) — treated as green" in capsys.readouterr().out

    assert run(write_card(c, **BASE), "--ci", "--reset") == 0  # G0 signed, G1 still open
    assert "[CI] stopped at gate1 (gate awaiting signature) — treated as green" in capsys.readouterr().out

    rc["crosscheck"] = 1
    c = write_card(c, **{**BASE, "crosscheck_pairs": "r vs py"})
    write_results(tmp_path / "wd" / "results" / "r.csv", [ROW])
    write_results(tmp_path / "wd" / "results" / "py.csv", [ROW])
    assert run(c, "--ci", "--reset") == 1
    assert "[STOP] pipeline halted at crosscheck (state saved; rerun to resume)" in capsys.readouterr().out


# ------------------------------------------------------------------ state: run, pause, resume, reset
@needs("pandas")
def test_signed_card_runs_every_step_then_pauses_at_gate1(tmp_path, capsys, fake_cli):
    calls, _ = fake_cli
    c = write_card(tmp_path / "card.md", **BASE)
    assert run(c) == 1
    out = capsys.readouterr().out
    assert "[gate0] signed off: tester 2026" in out
    assert "[gate1] PAUSED: waiting for author signature on G1_放行 (final draft sign-off)" in out
    assert "[STOP] pipeline halted at gate1 (state saved; rerun to resume)" in out
    assert [l for l in out.splitlines() if l.startswith("===== ")] == [f"===== {s} =====" for s in pipeline.STEPS]
    st = state(tmp_path / "wd")
    assert st["done"] == pipeline.STEPS[:-1] and st["waiting"] == "gate1" and st["failed"] is None
    assert calls == []  # everything manual / skipped: no subprocess at all
    assert (tmp_path / "wd" / "draft" / "初稿骨架.md").exists()


@needs("pandas")
def test_rerun_resumes_at_the_gate_without_replaying_done_steps(tmp_path, capsys, fake_cli):
    c = write_card(tmp_path / "card.md", **{**BASE, "data_step": "echo run >> count.txt"})
    count = tmp_path / "wd" / "count.txt"
    assert run(c) == 1  # pauses at gate1
    assert len(count.read_text().splitlines()) == 1
    capsys.readouterr()

    assert run(c) == 1  # G1 still unsigned: the author's scripts are not replayed, every check runs again
    out = capsys.readouterr().out
    assert out.count("[skip] ") == len(pipeline.MEMOIZED) and "echo run" not in out
    assert "[gate0] signed off: tester 2026" in out and "[number_check]" in out and "[format_check]" in out

    assert run(write_card(c, **{**BASE, "data_step": "echo run >> count.txt", "G1_放行": "tester 2026"})) == 0
    out = capsys.readouterr().out
    assert "[gate1] signed off: tester 2026" in out and "[DONE] pipeline finished (or gate passed)" in out
    assert state(tmp_path / "wd")["done"] == pipeline.STEPS and state(tmp_path / "wd")["waiting"] is None
    assert len(count.read_text().splitlines()) == 1


@needs("pandas")
def test_reset_reruns_from_scratch(tmp_path, fake_cli):
    c = write_card(tmp_path / "card.md", **{**BASE, "data_step": "echo run >> count.txt"})
    count = tmp_path / "wd" / "count.txt"
    run(c)
    run(c)
    assert len(count.read_text().splitlines()) == 1
    assert run(c, "--reset") == 1  # state wiped: the scripts replay too, then it pauses at gate1 as before
    assert len(count.read_text().splitlines()) == 2
    assert state(tmp_path / "wd")["done"] == pipeline.STEPS[:-1]


@needs("pandas")
def test_reset_does_not_destroy_the_draft(tmp_path):
    c = write_card(tmp_path / "card.md", **BASE)
    assert run(c) == 1
    md = tmp_path / "wd" / "draft" / "初稿骨架.md"
    writing = "# my paper\n\nwritten by hand over the weekend\n"
    md.write_text(writing, encoding="utf-8")
    assert run(c, "--reset") == 1  # the HALT message itself suggests --reset
    assert md.read_text(encoding="utf-8") == writing


@needs("pandas", "docx", "matplotlib")
def test_checks_rerun_on_every_pass_so_nothing_reaches_g1_unaudited(tmp_path, capsys):
    """A check that had nothing to check (skeleton draft, no results, no final docx) must not be
    cached as done: once the files exist, the next pass has to look at them."""
    c = write_card(tmp_path / "card.md", **BASE)
    assert run(c) == 1  # first pass: skeleton draft, no results, no final docx
    out = capsys.readouterr().out
    assert "[number_check] draft is still a skeleton (GLM_FILL unfilled) — pass" in out
    assert "[report] no results/*.csv — skipped" in out

    draft = tmp_path / "wd" / "draft"  # the author now estimates, writes, and produces the final docx ...
    write_results(tmp_path / "wd" / "results" / "r.csv", [ROW])
    (draft / "draft.md").write_text("the coefficient is -0.103 (t = 1.1, p = 0.27)\n", encoding="utf-8")
    make_docx(draft / "final.docx", heading=False)
    assert run(c) == 1  # ... and reruns: the same checks now see all of it
    out = capsys.readouterr().out
    assert "[number_check] OK: all 3 numbers traceable" in out  # the filled draft, not the skeleton
    assert "[format_check] FAIL: 1 issue(s)" in out and "final.docx: no Heading styles" in out
    assert (draft / "table1.tex").exists() and "[report] -> rc=0" in out
    assert state(tmp_path / "wd")["failed"] == "format_check" and "===== gate1" not in out


def test_step_runs_one_step_and_bypasses_the_gates(tmp_path):
    c = write_card(tmp_path / "card.md", **{**BASE, "G0_放行": "空"})
    assert run(c, "--step", "draft") == 0  # G0 unsigned, yet the step runs: --step is an operator tool
    assert (tmp_path / "wd" / "draft" / "初稿骨架.md").exists() and state(tmp_path / "wd")["done"] == ["draft"]
    with pytest.raises(SystemExit) as e:
        run(c, "--step", "nope")
    assert f"[FATAL] unknown step nope; valid: {pipeline.STEPS}" in str(e.value.code)


# ------------------------------------------------------------------ state: failures
@needs("pandas")
def test_failing_step_halts_and_a_plain_rerun_retries_it(tmp_path, capsys, fake_cli):
    calls, rc = fake_cli
    rc["crosscheck"] = 1
    c = write_card(tmp_path / "card.md", **{**BASE, "crosscheck_pairs": "r vs py"})
    write_results(tmp_path / "wd" / "results" / "r.csv", [ROW])
    write_results(tmp_path / "wd" / "results" / "py.csv", [ROW])
    assert run(c) == 1
    out = capsys.readouterr().out
    assert "[crosscheck] FAIL ✖ halt — do not interpret results" in out
    assert "[STOP] pipeline halted at crosscheck (state saved; rerun to resume)" in out
    assert "===== report" not in out and not (tmp_path / "wd" / "draft").exists()
    st = state(tmp_path / "wd")
    assert st["done"] == pipeline.STEPS[:3] and st["failed"] is None
    assert [c[2] for c in calls] == ["econworkbench.crosscheck"]

    rc["crosscheck"] = 0  # fixed -> a plain rerun picks up where it stopped
    calls.clear()
    assert run(c) == 1  # ... runs the rest of the chain and pauses at gate1 as usual
    assert [c[2] for c in calls] == ["econworkbench.crosscheck", "econworkbench.report"]
    assert state(tmp_path / "wd")["done"] == pipeline.STEPS[:-1]


@needs("pandas")
def test_audit_failure_needs_an_explicit_retry(tmp_path, capsys, fake_cli):
    c = write_card(tmp_path / "card.md", **BASE)
    panel = tmp_path / "wd" / "data" / "panel.csv"
    panel.parent.mkdir(parents=True)
    panel.write_text("id,x\n1,\n2,\n", encoding="utf-8")  # x entirely missing
    assert run(c) == 1
    assert "[data_audit] FAIL: 1 anomalous file(s) — halting" in capsys.readouterr().out
    st = state(tmp_path / "wd")
    assert st["failed"] == "data_audit" and st["done"] == pipeline.STEPS[:7]

    assert run(c) == 1  # a plain rerun refuses to go past the audit...
    assert "[HALT] last run failed at data_audit — fix, then --reset or --step data_audit" in capsys.readouterr().out
    assert run(c, "--step", "draft") == 1  # ... and so does naming any other step
    assert "===== draft" not in capsys.readouterr().out

    panel.write_text("id,x\n1,2\n2,3\n", encoding="utf-8")
    assert run(c, "--step", "data_audit") == 0  # the named step may retry once the data is fixed
    st = state(tmp_path / "wd")
    assert st["failed"] is None and "data_audit" in st["done"]
    assert run(c) == 1  # the rest of the chain now runs up to gate1
    assert state(tmp_path / "wd")["done"] == pipeline.STEPS[:-1]


# ------------------------------------------------------------------ run_cmd
def test_run_cmd_passes_argv_through_without_a_shell(tmp_path, capsys):
    target = tmp_path / "a b" / "out & file.txt"
    code = "import os, sys; os.makedirs(os.path.dirname(sys.argv[1])); open(sys.argv[1], 'w').write(sys.argv[2])"
    payload = 'ok & ok "q" 100%'
    assert pipeline.run_cmd([sys.executable, "-c", code, str(target), payload], str(tmp_path)) == 0
    assert target.read_text() == payload  # spaces, &, quotes, % all literal: no shell touched them
    assert "$ " in capsys.readouterr().out


def test_run_cmd_returns_the_exit_code(capsys):
    assert pipeline.run_cmd([sys.executable, "-c", "import sys; sys.exit(3)"], os.getcwd()) == 3
    assert pipeline.run_cmd([sys.executable, "-c", "import sys; sys.exit(0)"], os.getcwd()) == 0
    capsys.readouterr()


def test_run_cmd_runs_a_card_command_line_through_the_shell(tmp_path):
    line = f'"{sys.executable}" -c "print(7 * 6)" > out.txt'  # the redirection needs a shell
    assert pipeline.run_cmd(line, str(tmp_path)) == 0
    assert (tmp_path / "out.txt").read_text().strip() == "42"


# ------------------------------------------------------------------ steps: data, estimate
@pytest.mark.parametrize("step, name", [(pipeline.step_data, "data"), (pipeline.step_estimate, "estimate")])
def test_data_and_estimate_steps(tmp_path, step, name):
    for value in (None, "manual", "skip"):
        st = fresh()
        assert step(card(tmp_path, **{f"{name}_step": value}), st) is True
        assert len(st["log"]) == 1 and st["log"][0].startswith(f"[{name}] {value or 'manual'} — ")
    (tmp_path / "done.txt").unlink(missing_ok=True)
    st = fresh()
    assert step(card(tmp_path, **{f"{name}_step": "echo hi > done.txt"}), st) is True
    assert (tmp_path / "done.txt").exists() and st["log"] == [f"[{name}] echo hi > done.txt -> rc=0"]
    st = fresh()
    assert step(card(tmp_path, **{f"{name}_step": "exit 1"}), st) is False
    assert st["log"] == [f"[{name}] exit 1 -> rc=1"]


# ------------------------------------------------------------------ steps: crosscheck, lint, report
def test_crosscheck_step_skip_or_too_few_csvs(tmp_path):
    for value in (None, "skip"):
        st = fresh()
        assert pipeline.step_crosscheck(card(tmp_path, crosscheck_pairs=value), st) is True
        assert st["log"] == ["[crosscheck] skip (declared on card)"]
    st = fresh()
    assert pipeline.step_crosscheck(card(tmp_path, crosscheck_pairs="r vs py"), st) is False  # no results/ at all
    write_results(tmp_path / "results" / "r.csv", [ROW])
    st = fresh()
    assert pipeline.step_crosscheck(card(tmp_path, crosscheck_pairs="r vs py"), st) is False
    assert st["failed"] == "crosscheck"
    assert st["log"] == ["[crosscheck] FAIL: fewer than 2 CSVs in results/ (['r.csv']) — halting"]


def test_lint_step(tmp_path, fake_cli):
    calls, rc = fake_cli
    st = fresh()
    assert pipeline.step_lint(card(tmp_path), st) is True and st["log"] == ["[lint] skip"]
    assert pipeline.step_lint(card(tmp_path, lint_config={"skip": True}), fresh()) is True

    def argv(cfg):  # lint_config as the card's YAML parses it (a mapping)
        st = fresh()
        ok = pipeline.step_lint(card(tmp_path, lint_config=cfg), st)
        return calls[-1], ok, st["log"][-1]

    rc["design"] = 1
    call, ok, last = argv({"n_clusters": 12, "treatment": "staggered"})
    assert ok is False and last == "[lint] FLAG ✖ halt"
    assert call == [sys.executable, "-m", "econworkbench.design", "--n-clusters", "12", "--treatment", "staggered"]
    rc["design"] = 2  # econ-design could not run: reported as an input error, not as a finding.
    call, ok, last = argv({"script": "missing.do"})  # (no n_clusters -> no --n-clusters flag; used to be a crash)
    assert ok is False and last.startswith("[lint] ERROR (exit 2)") and call[3:] == ["--script", "missing.do"]
    rc["design"] = 0
    call, ok, last = argv({"n_clusters": 70})
    assert ok is True and last == "[lint] CLEAN/WARN" and call[3:] == ["--n-clusters", "70"]
    cfg = {"n_clusters": 70, "results": "events.csv", "pre_pattern": r"t(?P<k>[+-]\d+)"}  # PRETREND from the pipeline
    argv(cfg)
    assert calls[-1][3:] == ["--n-clusters", "70", "--results", "events.csv", "--pre-pattern", r"t(?P<k>[+-]\d+)"]


def test_lint_step_runs_econ_design_for_real(tmp_path):
    demo = os.path.join(ROOT, "examples", "design_demo")
    scripts = tmp_path / "my scripts"
    scripts.mkdir()
    shutil.copy(os.path.join(demo, "good_study.do"), scripts / "good study.do")
    shutil.copy(os.path.join(demo, "bad_study.do"), scripts / "bad study.do")
    # script path with spaces, no n_clusters on the card (both used to end in an exit-2 crash, reported as "FLAG")
    st = fresh()
    assert pipeline.step_lint(card(tmp_path, lint_config={"treatment": "staggered", "script": "my scripts/good study.do"}), st)
    assert st["log"] == ["[lint] CLEAN/WARN"]
    st = fresh()
    cfg = {"n_clusters": 12, "treatment": "staggered", "script": "my scripts/bad study.do"}
    assert pipeline.step_lint(card(tmp_path, lint_config=cfg), st) is False
    assert st["log"] == ["[lint] FLAG ✖ halt"]
    for events, ok in (("events_clean.csv", True), ("events_bad.csv", False)):  # PRETREND needs --results
        shutil.copy(os.path.join(demo, events), scripts / "events.csv")
        cfg = {"n_clusters": 230, "treatment": "staggered", "script": "my scripts/good study.do", "results": "my scripts/events.csv"}
        st = fresh()
        assert pipeline.step_lint(card(tmp_path, lint_config=cfg), st) is ok, events
        assert st["log"] == ["[lint] CLEAN/WARN" if ok else "[lint] FLAG ✖ halt"]


def test_report_step(tmp_path, fake_cli):
    calls, rc = fake_cli
    st = fresh()
    assert pipeline.step_report(card(tmp_path, 标题="A B"), st) is True
    assert st["log"] == ["[report] no results/*.csv — skipped"]
    write_results(tmp_path / "results" / "r.csv", [ROW])
    st = fresh()
    assert pipeline.step_report(card(tmp_path, 标题="A B"), st) is True
    assert calls == [[sys.executable, "-m", "econworkbench.report", str(tmp_path / "results" / "r.csv"),
                      "--title", "A B", "--out", str(tmp_path / "draft" / "table1")]]
    assert st["log"] == ["[report] -> rc=0"]
    rc["report"] = 1
    assert pipeline.step_report(card(tmp_path), fresh()) is False


def test_draft_step_writes_both_skeletons(tmp_path):
    st = fresh()
    c = card(tmp_path, 标题="Housing & consumption (2003-2007)", 一句话发现="MPC out of housing wealth",
             识别策略="province by quarter FE")
    assert pipeline.step_draft(c, st) is True
    md = (tmp_path / "draft" / "初稿骨架.md").read_text(encoding="utf-8")
    tex = (tmp_path / "draft" / "初稿骨架.tex").read_text(encoding="utf-8")
    assert md.startswith("# Housing & consumption (2003-2007)\n")  # markdown needs no escaping
    assert "<!--GLM_FILL: 贡献陈述 MPC out of housing wealth；" in md
    assert "<!--GLM_FILL: province by quarter FE；变异来源；" in md
    assert "\\title{Housing \\& consumption (2003-2007)}" in tex  # LaTeX does
    assert "\\input{table1}" in tex and tex.rstrip().endswith("\\end{document}")
    assert st["log"][1].endswith("(compile on Overleaf; \\input embeds the table)")


def test_draft_step_never_overwrites_an_existing_draft(tmp_path):
    c = card(tmp_path)
    assert pipeline.step_draft(c, fresh()) is True
    md, tex = tmp_path / "draft" / "初稿骨架.md", tmp_path / "draft" / "初稿骨架.tex"
    md.write_text("# my paper\n\nwritten by hand\n", encoding="utf-8")
    before = tex.read_bytes()
    st = fresh()
    assert pipeline.step_draft(c, st) is True
    assert md.read_text(encoding="utf-8") == "# my paper\n\nwritten by hand\n"
    assert tex.read_bytes() == before
    assert st["log"] == [f"[draft] {md} already exists — kept (delete it to regenerate)",
                         f"[draft] {tex} already exists — kept (delete it to regenerate)"]


# ------------------------------------------------------------------ audit: data_audit
def audit(tmp_path, files=None, **fields):
    """Run data_audit on a fresh data/ directory holding `files` ({name: text})."""
    data = tmp_path / "data"
    shutil.rmtree(data, ignore_errors=True)
    data.mkdir()
    for name, text in (files or {}).items():
        (data / name).write_text(text, encoding="utf-8")
    st = fresh()
    ok = pipeline.step_data_audit(card(tmp_path, **fields), st)
    return ok, st


@needs("pandas")
def test_data_audit_skips_without_a_data_directory(tmp_path):
    st = fresh()
    assert pipeline.step_data_audit(card(tmp_path / "nowhere"), st) is True
    assert st["log"] == ["[data_audit] no data/ directory — skipped"]


@needs("pandas")
def test_data_audit_passes_clean_files_and_honours_the_exempt_list(tmp_path):
    ok, st = audit(tmp_path, {"panel.csv": "id,x\n1,2\n2,3\n3,4\n", "wide.csv": "a,b,c\n1,2,3\n"})
    assert ok is True and st["failed"] is None
    assert st["log"][-1] == "[data_audit] OK: 2 CSVs pass (0 exempt)"
    assert st["log"][0] == "    panel.csv                         3 rows x  2 cols"
    assert "wide.csv" in st["log"][1] and "1 rows x  3 cols" in st["log"][1]

    ok, st = audit(tmp_path, {"panel.csv": "id,x\n1,2\n", "raw.csv": "a,b,c\n1,,\n"}, data_audit_exempt=["raw.csv"])
    assert ok is True and "raw.csv" in st["log"][1] and "EXEMPT (card-declared, hand-verified)" in st["log"][1]
    assert st["log"][-1] == "[data_audit] OK: 2 CSVs pass (1 exempt)"


@needs("pandas")
def test_data_audit_thresholds_are_strict(tmp_path):
    # exactly 50% missing in a column and exactly 5% duplicate rows are inside the limits
    twenty = "id,x\n" + "".join(f"{i},{i}\n" for i in range(19)) + "0,0\n"
    ok, st = audit(tmp_path, {"edge.csv": "id,x\n1,\n2,3\n", "dups.csv": twenty})
    assert ok is True and st["log"][-1] == "[data_audit] OK: 2 CSVs pass (0 exempt)"


@needs("pandas")
def test_data_audit_halts_on_anomalies(tmp_path):
    cases = {
        "id,x\n1,\n2,\n": "max missing 100%",
        "id,x\n1,2\n1,2\n2,3\n": "dup rows 1",
        "id,x\n": "0 rows",  # a header-only file used to pass every test vacuously
    }
    for text, note in cases.items():
        ok, st = audit(tmp_path, {"bad.csv": text})
        assert ok is False and st["failed"] == "data_audit", note
        assert any(l.startswith(f"      - bad.csv: {note}") for l in st["log"]), note
        assert "[data_audit] FAIL: 1 anomalous file(s) — halting" in st["log"]
    (tmp_path / "data" / "bin.csv").write_bytes(b"\xff\xfe\x00\x81\x00\x9a")  # not text at all
    st = fresh()
    assert pipeline.step_data_audit(card(tmp_path), st) is False
    assert any(l.startswith("      - bin.csv: unreadable") for l in st["log"])
    ok, st = audit(tmp_path, {"a.csv": "x,y\n1,\n", "b.csv": "x\n1\n2\n1\n1\n"})  # both bad
    assert ok is False and "[data_audit] FAIL: 2 anomalous file(s) — halting" in st["log"]
    assert st["log"][-2:] == ["      - a.csv: max missing 100%", "      - b.csv: dup rows 2"]


# ------------------------------------------------------------------ audit: number_check
def numcheck(tmp_path, text, rows=None, name="draft.md", **fields):
    draft = tmp_path / "draft"
    draft.mkdir(exist_ok=True)
    (draft / name).write_text(text, encoding="utf-8")
    if rows is not None:
        write_results(tmp_path / "results" / "r.csv", rows)
    st = fresh()
    return pipeline.step_number_check(card(tmp_path, **fields), st), st


@needs("pandas")
def test_number_check_skips_when_there_is_nothing_to_read(tmp_path):
    st = fresh()
    assert pipeline.step_number_check(card(tmp_path / "nowhere"), st) is True
    assert st["log"] == ["[number_check] no draft/*.md — skipped"]
    (tmp_path / "draft").mkdir()
    (tmp_path / "draft" / "初稿骨架.tex").write_text("t = 9.99\n", encoding="utf-8")  # only *.md is scanned
    st = fresh()
    assert pipeline.step_number_check(card(tmp_path), st) is True
    assert st["log"] == ["[number_check] no draft/*.md — skipped"]


@needs("pandas")
def test_number_check_passes_an_unfilled_skeleton(tmp_path):
    text = "# 初稿骨架\n<!--GLM_FILL: 贡献陈述，例如 t = 9.99 -->\n## 三、结果\n<!--GLM_FILL: 主表解读-->\n"
    ok, st = numcheck(tmp_path, text)
    assert ok is True and st["log"] == ["[number_check] draft is still a skeleton (GLM_FILL unfilled) — pass"]


@needs("pandas")
def test_number_check_traces_values_and_recomputes_t_and_p(tmp_path):
    ok, st = numcheck(tmp_path, "系数 -0.103（t = 1.1，p 实为 0.27）", ROWS[:1])
    assert ok is True and st["failed"] is None
    assert st["log"] == ["[number_check] OK: all 3 numbers traceable (pool includes 2 recomputed t/p, statcheck-style)"]


@needs("pandas")
def test_number_check_halts_on_an_orphan_number(tmp_path):
    ok, st = numcheck(tmp_path, "系数 -0.103（t = 1.1）；另有个编造的 t = 9.99", ROWS[:1])
    assert ok is False and st["failed"] == "number_check"
    assert st["log"] == ["[number_check] FAIL: 1 number(s) not traceable — halting:",
                         "      orphans: 9.99",
                         "      (fix the numbers, or list them in number_check_exempt on the card and rerun)"]


@needs("pandas")
def test_number_check_honours_an_exemption_list_on_the_card(tmp_path):
    # the FAIL message used to point at a card exemption that did not exist
    text = "descriptives: mean income 3.5, R-squared 0.85; coefficient -0.103"
    ok, st = numcheck(tmp_path, text, ROWS[:1])
    assert ok is False and "orphans: 0.85, 3.5" in st["log"][1]
    ok, st = numcheck(tmp_path, text, ROWS[:1], number_check_exempt=[3.5, "0.85"])
    assert ok is True and st["failed"] is None
    # what the exemption let through is on record
    assert st["log"] == [("[number_check] OK: all 3 numbers traceable (2 exempted on the card [0.85, 3.5]; "
                          "pool includes 2 recomputed t/p, statcheck-style)")]
    ok, st = numcheck(tmp_path, text, ROWS[:1], number_check_exempt=[3.5])  # a partial list leaves the rest flagged
    assert ok is False and "orphans: 0.85" in st["log"][1]
    ok, st = numcheck(tmp_path, text, ROWS[:1], number_check_exempt="3.5")  # a bare string is iterated character by character
    assert ok is False and st["failed"] == "number_check"


@needs("pandas")
def test_number_check_exempts_threshold_idioms_and_ignores_integers(tmp_path):
    idioms = "p < .05, p<.10, P ≤ 0.01, p < 0.05, p <= .05, p>=0.10"
    ok, st = numcheck(tmp_path, f"significant ({idioms}); 1740 rows, 70 cities, 2026, 5%")
    assert ok is True and "all 0 numbers traceable" in st["log"][-1]
    ok, st = numcheck(tmp_path, "p = 0.03")  # a reported p-value is a number, not a threshold: it is checked
    assert ok is False and "orphans: 0.03" in st["log"][1]


@needs("pandas")
def test_number_check_matches_at_two_or_three_decimals_and_ignores_signs(tmp_path):
    for text in ("0.103, -0.103 and 0.1034", "0.1039"):  # 0.1034 -> "0.103"; 0.1039 -> "0.10" (two decimals)
        ok, _ = numcheck(tmp_path, text, ROWS[:1])
        assert ok is True, text
    ok, st = numcheck(tmp_path, "0.107", ROWS[:1])  # neither "0.107" nor "0.11" is in the pool
    assert ok is False and "orphans: 0.107" in st["log"][1]


@needs("pandas")
def test_number_check_limitation_pool_membership_is_enough(tmp_path):
    # A made-up number passes whenever some value in any numeric column of any results CSV rounds to it:
    # here 0.25 is the SE of row y and 0.50 its estimate. The check catches invented numbers, not misattributed ones.
    ok, st = numcheck(tmp_path, "the t-statistic is 0.25 and R-squared is 0.50", ROWS)
    assert ok is True and "all 2 numbers traceable" in st["log"][-1]


# ------------------------------------------------------------------ audit: format_check
def make_docx(path, fonts=("Times New Roman",), heading=True, table=True):
    from docx import Document
    doc = Document()
    if heading:
        doc.add_heading("一、引言", 1)
    for font in fonts:
        run = doc.add_paragraph("正文 body text").add_run(f"run in {font}")
        run.font.name = font
    if table:
        doc.add_table(rows=2, cols=2)
    doc.save(str(path))


def fmt(tmp_path, **docs):
    draft = tmp_path / "draft"
    draft.mkdir(exist_ok=True)
    for name, kwargs in docs.items():
        make_docx(draft / name, **kwargs)
    st = fresh()
    ok = pipeline.step_format_check(card(tmp_path), st)
    return ok, st


ROUGH = {"heading": False, "table": False, "fonts": ("Arial", "Calibri")}


@needs("docx")
def test_format_check_only_audits_final_docx_files(tmp_path):
    st = fresh()
    assert pipeline.step_format_check(card(tmp_path / "nowhere"), st) is True and st["log"] == ["[format_check] no draft/ — skipped"]
    ok, st = fmt(tmp_path, **{"初稿.docx": ROUGH})
    assert ok is True  # intermediate drafts are not nagged, however rough
    assert st["log"] == ["[format_check] no final docx (name must contain 成稿 or final) — skipped; rerun this step before submission"]


@needs("docx")
def test_format_check_passes_a_clean_final(tmp_path):
    ok, st = fmt(tmp_path, **{"final.docx": {}, "成稿_v2.docx": {}})
    assert ok is True and st["failed"] is None
    assert sorted(st["log"][:-1]) == [
        "    final.docx: fonts ['Times New Roman'] | 1 Heading paras | 1 tables",
        "    成稿_v2.docx: fonts ['Times New Roman'] | 1 Heading paras | 1 tables"]
    assert st["log"][-1] == "[format_check] OK: final docx format clean"


@needs("docx")
def test_format_check_lists_every_issue(tmp_path):
    ok, st = fmt(tmp_path, **{"final.docx": {}})
    assert ok is True
    for kwargs, issue in [({"fonts": ("Arial", "Calibri")}, "mixed fonts ['Arial', 'Calibri']"),
                          ({"heading": False}, "no Heading styles"),
                          ({"table": False}, "no tables (an empirical paper needs at least its main table)")]:
        ok, st = fmt(tmp_path, **{"final.docx": kwargs})
        assert ok is False and st["failed"] == "format_check", issue
        assert st["log"][-2:] == ["[format_check] FAIL: 1 issue(s) — halting", f"      - final.docx: {issue}"]
    ok, st = fmt(tmp_path, **{"final.docx": ROUGH})
    assert ok is False and st["log"][-4] == "[format_check] FAIL: 3 issue(s) — halting"
    assert st["log"][-2:] == ["      - final.docx: no Heading styles",
                              "      - final.docx: no tables (an empirical paper needs at least its main table)"]


# ------------------------------------------------------------------ end to end, real subprocesses
@needs("pandas", "docx", "matplotlib")
def test_examples_pipeline_demo_card(tmp_path, capsys):
    """Mirrors the CI smoke step: an unsigned card refuses; signed, the chain runs to gate1."""
    demo = tmp_path / "demo"
    shutil.copytree(DEMO, demo)
    c = str(demo / "demo_card.md")
    # CI 的冒烟步骤会就地签掉仓库里的卡片并留下 smoke_wd；拷贝过来后先还原，测试不依赖工作区的状态
    shutil.rmtree(demo / "smoke_wd", ignore_errors=True)
    unsigned = (demo / "demo_card.md").read_text(encoding="utf-8").replace("G0_放行: ci-bot 2026", "G0_放行: 空")
    (demo / "demo_card.md").write_text(unsigned, encoding="utf-8")
    assert run(c) == 1
    assert "[STOP] pipeline halted at gate0 (state saved; rerun to resume)" in capsys.readouterr().out
    text = (demo / "demo_card.md").read_text(encoding="utf-8")
    (demo / "demo_card.md").write_text(text.replace("G0_放行: 空", "G0_放行: ci-bot 2026"), encoding="utf-8")
    assert run(c, "--ci", "--reset") == 0
    assert "[CI] stopped at gate1 (gate awaiting signature) — treated as green" in capsys.readouterr().out
    for name in ("初稿骨架.md", "初稿骨架.tex"):
        assert (demo / "smoke_wd" / "draft" / name).stat().st_size > 0


@needs("pandas", "docx", "matplotlib")
def test_full_chain_in_a_workdir_with_spaces(tmp_path, capsys):
    wd = tmp_path / "my paper" / "work dir"
    results = wd / "results"
    results.mkdir(parents=True)
    for name in ("r_results.csv", "py_results.csv", "stata_results.csv"):
        shutil.copy(os.path.join(CS, name), results / name)
    shutil.copy(os.path.join(ROOT, "examples", "design_demo", "good_study.do"), wd / "good_study.do")
    fields = {**BASE, "标题": '房价 & "retail" test', "workdir": "work dir", "crosscheck_pairs": "r vs py",
              "lint_config": "{n_clusters: 230, treatment: staggered, script: good_study.do}"}
    c = write_card(tmp_path / "my paper" / "card.md", **fields)
    assert run(c) == 1  # everything ran; only G1 is missing
    out = capsys.readouterr().out
    assert "[crosscheck] PASS" in out and "[lint] CLEAN/WARN" in out and "[report] -> rc=0" in out
    assert "[number_check] draft is still a skeleton (GLM_FILL unfilled) — pass" in out
    assert "[STOP] pipeline halted at gate1 (state saved; rerun to resume)" in out
    tex = (wd / "draft" / "table1.tex").read_text(encoding="utf-8")
    assert "\\caption{房价 & \"retail\" test}" in tex  # spaces, quotes, `&` and CJK survive: no shell in between
    assert os.path.getsize(wd / "draft" / "table1.png") > 0
    assert run(write_card(c, **{**fields, "G1_放行": "tester 2026"})) == 0
    assert "[DONE] pipeline finished (or gate passed)" in capsys.readouterr().out
    assert state(wd)["done"] == pipeline.STEPS
