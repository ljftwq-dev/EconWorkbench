# -*- coding: utf-8 -*-
"""
pipeline.py — EconWorkbench v4.0: the spec2paper driver.
Deterministic 11-step orchestrator from a signed research spec card to a referee-ready
draft skeleton. Two human gates (G0 topic, G1 final); everything else runs, persists
state, resumes from breakpoints, and HALTS LOUDLY on any failure.

Steps: gate0, data, estimate, crosscheck, lint, report, draft,
       data_audit, number_check, format_check, gate1

CLI: econ-pipeline <spec_card.md> [--ci] [--step NAME] [--reset]
  --ci    gates waiting for signature exit 0 (green in CI); real failures still exit 1
Heavy deps (pandas/pyyaml) are imported lazily inside steps — install econworkbench[pipeline].
"""
import json
import os
import re
import subprocess
import sys

from econworkbench.report import tex_escape

STEPS = ["gate0", "data", "estimate", "crosscheck", "lint", "report", "draft",
         "data_audit", "number_check", "format_check", "gate1"]
MEMOIZED = {"data", "estimate"}  # the author's own scripts; every other step is a cheap check and re-runs on each pass

PY = (sys.executable, "-m")  # same-package CLI calls, PATH-independent: [*PY, "econworkbench.<module>", ...]


def _reconf():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_card(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        sys.exit(f"[FATAL] cannot read card {path}: {e.strerror or e}")
    m = re.search(r"```yaml\n(.*?)```", text, re.S)
    if not m:
        sys.exit("[FATAL] card has no ```yaml ...``` block")
    try:
        import yaml
    except ImportError:
        sys.exit("[FATAL] pyyaml required (pip install econworkbench[pipeline])")
    try:
        card = yaml.safe_load(m.group(1))
    except yaml.YAMLError as e:
        sys.exit(f"[FATAL] card YAML does not parse: {e}")
    if not isinstance(card, dict):
        sys.exit("[FATAL] card YAML block must be a mapping of `key: value` lines")
    for k in ("标题", "workdir", "G0_放行"):
        if not card.get(k):
            sys.exit(f"[FATAL] card missing required field: {k}")
    card["_card_path"] = os.path.abspath(path)
    card["_card_dir"] = os.path.dirname(os.path.abspath(path))
    return card


def state_load(workdir, reset):
    p = os.path.join(workdir, ".pipeline_state.json")
    if reset and os.path.exists(p):
        os.remove(p)
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError) as e:
            sys.exit(f"[FATAL] pipeline state {p} is unreadable ({e}) — remove it or run with --reset")
        if not isinstance(st, dict):
            sys.exit(f"[FATAL] pipeline state {p} is not a JSON object — remove it or run with --reset")
        for k, v in (("done", []), ("failed", None), ("waiting", None), ("log", [])):  # older states may lack keys
            st.setdefault(k, v)
        return st
    return {"done": [], "failed": None, "waiting": None, "log": []}


def state_save(workdir, st):
    with open(os.path.join(workdir, ".pipeline_state.json"), "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def log(st, msg):
    st["log"].append(msg)
    print(msg)


def run_cmd(cmd, cwd):
    """Run one command in cwd, return its exit code.
    cmd is a list -> argv, executed directly (no shell): paths with spaces, `&`, quotes
    and non-ASCII titles survive. cmd is a str -> an author-supplied command line from
    the card (data_step / estimate_step), run by the shell exactly as typed."""
    shell = isinstance(cmd, str)
    argv = cmd if shell else [str(a) for a in cmd]
    print("    $ " + (argv if shell else subprocess.list2cmdline(argv)))
    return subprocess.run(argv, shell=shell, cwd=cwd, check=False).returncode


def gate(card, st, which, label):
    ok = card.get(f"G{which}_放行")
    if ok and str(ok).strip() and "空" not in str(ok):
        log(st, f"[gate{which}] signed off: {ok}")
        return True
    st["waiting"] = f"gate{which}"
    log(st, f"[gate{which}] PAUSED: waiting for author signature on G{which}_放行 ({label})")
    return False


def step_data(card, st):
    ds = card.get("data_step") or "manual"
    if ds in ("manual", "skip"):
        log(st, f"[data] {ds} — fetch data by hand, then rerun (or point data_step at a script)")
        return True
    rc = run_cmd(ds, card["workdir"])
    log(st, f"[data] {ds} -> rc={rc}")
    return rc == 0


def step_estimate(card, st):
    es = card.get("estimate_step") or "manual"
    if es in ("manual", "skip"):
        log(st, f"[estimate] {es} — put result CSVs in workdir/results/")
        return True
    rc = run_cmd(es, card["workdir"])
    log(st, f"[estimate] {es} -> rc={rc}")
    return rc == 0


def step_crosscheck(card, st):
    if (card.get("crosscheck_pairs") or "skip") == "skip":
        log(st, "[crosscheck] skip (declared on card)")
        return True
    res = os.path.join(card["workdir"], "results")
    csvs = sorted(f for f in os.listdir(res) if f.endswith(".csv")) if os.path.isdir(res) else []
    if len(csvs) < 2:
        st["failed"] = "crosscheck"
        log(st, f"[crosscheck] FAIL: fewer than 2 CSVs in results/ ({csvs}) — halting")
        return False
    rc = run_cmd([*PY, "econworkbench.crosscheck", *(os.path.join(res, c) for c in csvs)],
                 card["workdir"])
    log(st, f"[crosscheck] {'PASS' if rc == 0 else 'FAIL ✖ halt — do not interpret results'}")
    return rc == 0


def step_lint(card, st):
    cfg = card.get("lint_config") or {}
    if not cfg or cfg.get("skip"):
        log(st, "[lint] skip")
        return True
    cmd = [*PY, "econworkbench.design"]
    if cfg.get("n_clusters") is not None:  # absent -> CLUSTER rule skipped (WARN if the script clusters)
        cmd += ["--n-clusters", str(cfg["n_clusters"])]
    for key, flag in (("treatment", "--treatment"), ("script", "--script"),
                      ("results", "--results"), ("pre_pattern", "--pre-pattern")):
        if cfg.get(key):
            cmd += [flag, str(cfg[key])]
    rc = run_cmd(cmd, card["workdir"])
    if rc == 0:
        log(st, "[lint] CLEAN/WARN")
    elif rc == 1:
        log(st, "[lint] FLAG ✖ halt")
    else:  # 2 = econ-design could not run (bad lint_config, unreadable script/CSV) — not a finding
        log(st, f"[lint] ERROR (exit {rc}) — check lint_config on the card ✖ halt")
    return rc == 0


def step_report(card, st):
    d = os.path.join(card["workdir"], "draft")
    res = os.path.join(card["workdir"], "results")
    csvs = sorted(f for f in os.listdir(res) if f.endswith(".csv")) if os.path.isdir(res) else []
    if not csvs:
        log(st, "[report] no results/*.csv — skipped")
        return True
    title = str(card.get("标题", "Table 1"))[:20]
    rc = run_cmd([*PY, "econworkbench.report", *(os.path.join(res, c) for c in csvs),
                  "--title", title, "--out", os.path.join(d, "table1")], card["workdir"])
    log(st, f"[report] -> rc={rc}")
    return rc == 0


DRAFT_TPL = """# {title}

## 一、引言
<!--GLM_FILL: 贡献陈述 {q}；对标文献；拒稿信防御-->

## 二、识别策略
<!--GLM_FILL: {ident}；变异来源；死穴与防御-->

## 三、结果
<!--GLM_FILL: 主表解读（见 draft/table1.*）；系数方向与量级；层级叙事-->

## 四、稳健性
<!--GLM_FILL: 按卡片「必做三件」逐条报告；honest point 单独一段-->

## 五、政策启示
<!--GLM_FILL: 3-4 条，每条=实证发现→机制→启示，不越识别边界-->
"""

DRAFT_TEX = """% {title} —— LaTeX draft skeleton (Overleaf: XeLaTeX + ctex)
\\documentclass[12pt]{{article}}
\\usepackage{{ctex}}
\\usepackage{{amsmath, amssymb}}
\\usepackage{{booktabs}}
\\usepackage{{graphicx}}
\\usepackage[margin=1in]{{geometry}}
\\title{{{title}}}
\\date{{}}
\\begin{{document}}
\\maketitle

\\section{{引言}}
% GLM_FILL: contribution; benchmark literature; referee-letter defense

\\section{{识别策略}}
% GLM_FILL: identification equation, e.g. TWFE:
% \\begin{{equation}}
%   y_{{it}} = \\beta \\, \\mathrm{{hp}}_{{it}} + \\alpha_i + \\lambda_{{prov \\times t}} + \\gamma' X_{{it}} + \\varepsilon_{{it}}
% \\end{{equation}}

\\section{{结果}}
% GLM_FILL: main-table interpretation
\\begin{{table}}[htbp]\\centering
\\caption{{Main table (auto-generated)}}
\\input{{table1}}
\\end{{table}}

\\section{{稳健性}}
% GLM_FILL: the three mandatory checks + honest point

\\section{{政策启示}}
% GLM_FILL: 3-4 items, finding -> mechanism -> implication, stay inside identification

\\end{{document}}
"""


def step_draft(card, st):
    """Write the two draft skeletons — unless they already exist: by then the file may hold
    the author's own writing (a rerun or --reset must never overwrite it)."""
    d = os.path.join(card["workdir"], "draft")
    os.makedirs(d, exist_ok=True)
    title = str(card.get("标题", ""))
    p = os.path.join(d, "初稿骨架.md")
    if os.path.exists(p):
        log(st, f"[draft] {p} already exists — kept (delete it to regenerate)")
    else:
        with open(p, "w", encoding="utf-8") as f:
            f.write(DRAFT_TPL.format(title=title, q=card.get("一句话发现", ""), ident=card.get("识别策略", "")))
        log(st, f"[draft] markdown skeleton -> {p}")
    tex = os.path.join(d, "初稿骨架.tex")
    if os.path.exists(tex):
        log(st, f"[draft] {tex} already exists — kept (delete it to regenerate)")
    else:
        with open(tex, "w", encoding="utf-8") as f:
            f.write(DRAFT_TEX.format(title=tex_escape(title)))
        log(st, f"[draft] LaTeX skeleton -> {tex} (compile on Overleaf; \\input embeds the table)")
    return True


def step_data_audit(card, st):
    """G2-style data audit: shape/missing/duplicates per CSV; halts on anomalies.
    Card field data_audit_exempt exempts hand-verified raw wide tables."""
    import pandas as pd
    ddir = os.path.join(card["workdir"], "data")
    if not os.path.isdir(ddir):
        log(st, "[data_audit] no data/ directory — skipped")
        return True
    exempt = set(card.get("data_audit_exempt") or [])
    bad = []
    files = sorted(f for f in os.listdir(ddir) if f.endswith(".csv"))
    for f in files:
        if f in exempt:
            log(st, f"    {f:<28} EXEMPT (card-declared, hand-verified)")
            continue
        try:
            d = pd.read_csv(os.path.join(ddir, f))
        except Exception as e:
            bad.append(f"{f}: unreadable {e}")
            continue
        miss = float(d.isna().mean().max())
        dup = int(d.duplicated().sum())
        note = []
        if not len(d):
            note.append("0 rows")
        if miss > 0.5:
            note.append(f"max missing {miss:.0%}")
        if dup > len(d) * 0.05:
            note.append(f"dup rows {dup}")
        flag = " WARN " + "; ".join(note) if note else ""
        log(st, f"    {f:<28} {d.shape[0]:>6} rows x {d.shape[1]:>2} cols{flag}")
        if flag:
            bad.append(f"{f}: {'; '.join(note)}")
    if bad:
        st["failed"] = "data_audit"
        log(st, f"[data_audit] FAIL: {len(bad)} anomalous file(s) — halting")
        for b in bad:
            log(st, f"      - {b}")
        return False
    log(st, f"[data_audit] OK: {len(files)} CSVs pass ({len(exempt)} exempt)")
    return True


def step_number_check(card, st):
    """statcheck-style number audit: every number in draft/*.md must trace back to
    results/*.csv — original values OR recomputed quantities (est/se -> t, normal -> p).
    Threshold idioms like p < .05 or p < 0.05 are exempted; numbers listed in the card field
    number_check_exempt are let through and reported (for descriptive statistics etc.)."""
    import math
    import pandas as pd
    try:
        exempt = {f"{abs(float(x)):.{nd}f}" for x in (card.get("number_check_exempt") or []) for nd in (2, 3)}
    except (TypeError, ValueError):
        st["failed"] = "number_check"
        log(st, "[number_check] FAIL: number_check_exempt on the card must be a list of numbers — halting")
        return False
    ddir = os.path.join(card["workdir"], "draft")
    rdir = os.path.join(card["workdir"], "results")
    mds = sorted(f for f in os.listdir(ddir) if f.endswith(".md")) if os.path.isdir(ddir) else []
    if not mds:
        log(st, "[number_check] no draft/*.md — skipped")
        return True
    text = "".join(open(os.path.join(ddir, f), encoding="utf-8").read() for f in mds)
    body = re.sub(r"<!--GLM_FILL.*?-->", "", text, flags=re.S)
    body = re.sub(r"[pP]\s*(?:<=|>=|[<>≤≥])\s*\d*\.?\d+", "", body)  # p<.05 / p < 0.05: threshold idioms
    nums_in_text = set(re.findall(r"-?\d*\.\d+", body))
    if not nums_in_text and "GLM_FILL" in text:
        log(st, "[number_check] draft is still a skeleton (GLM_FILL unfilled) — pass")
        return True
    csv_nums, recomputed = set(), 0
    if os.path.isdir(rdir):
        for f in os.listdir(rdir):
            if not f.endswith(".csv"):
                continue
            d = pd.read_csv(os.path.join(rdir, f))
            for c in d.columns:
                if pd.api.types.is_numeric_dtype(d[c]):
                    vals = d[c].dropna()
                    csv_nums |= {f"{abs(v):.3f}" for v in vals}
                    csv_nums |= {f"{abs(v):.2f}" for v in vals if abs(v) < 100}
            if {"estimate", "se"}.issubset(d.columns):  # statcheck layer
                for _, row in d.iterrows():
                    try:
                        if row["se"] and abs(row["se"]) > 1e-12:
                            t_hat = abs(row["estimate"] / row["se"])
                            csv_nums |= {f"{t_hat:.2f}", f"{t_hat:.1f}"}
                            p_hat = 2 * (1 - 0.5 * (1 + math.erf(t_hat / math.sqrt(2))))
                            csv_nums |= {f"{p_hat:.3f}", f"{p_hat:.2f}"}
                            recomputed += 2
                    except (TypeError, ValueError):
                        continue
    def pooled(n):  # a draft number matches the pool at 2 or 3 decimals, sign ignored
        return any(f"{abs(float(n)):.{nd}f}" in csv_nums for nd in (2, 3))

    def on_card(n):
        return any(f"{abs(float(n)):.{nd}f}" in exempt for nd in (2, 3))

    orphans = sorted(n for n in nums_in_text if not pooled(n) and not on_card(n))
    waived = sorted(n for n in nums_in_text if not pooled(n))  # passed only because the card lists them
    if orphans:
        st["failed"] = "number_check"
        log(st, f"[number_check] FAIL: {len(orphans)} number(s) not traceable — halting:")
        log(st, "      orphans: " + ", ".join(orphans[:20]))
        log(st, "      (fix the numbers, or list them in number_check_exempt on the card and rerun)")
        return False
    note = f"{len(waived)} exempted on the card [{', '.join(waived)}]; " if waived else ""
    log(st, f"[number_check] OK: all {len(nums_in_text)} numbers traceable "
            f"({note}pool includes {recomputed} recomputed t/p, statcheck-style)")
    return True


def step_format_check(card, st):
    """Final docx format lint: uniform fonts / Heading styles / tables present.
    Only files named 成稿* or final* are audited."""
    ddir = os.path.join(card["workdir"], "draft")
    if not os.path.isdir(ddir):
        log(st, "[format_check] no draft/ — skipped")
        return True
    finals = [f for f in os.listdir(ddir) if f.endswith(".docx")
              and ("成稿" in f or "final" in f.lower())]
    if not finals:
        log(st, "[format_check] no final docx (name must contain 成稿 or final) — "
                "skipped; rerun this step before submission")
        return True
    from docx import Document
    issues = []
    for f in finals:
        doc = Document(os.path.join(ddir, f))
        fonts = set()
        for p in doc.paragraphs:
            for r in p.runs:
                if r.font.name:
                    fonts.add(r.font.name)
        heads = sum(1 for p in doc.paragraphs if p.style.name.startswith("Heading"))
        tables = len(doc.tables)
        log(st, f"    {f}: fonts {sorted(fonts)} | {heads} Heading paras | {tables} tables")
        if len(fonts) > 1:
            issues.append(f"{f}: mixed fonts {sorted(fonts)}")
        if heads == 0:
            issues.append(f"{f}: no Heading styles")
        if tables == 0:
            issues.append(f"{f}: no tables (an empirical paper needs at least its main table)")
    if issues:
        st["failed"] = "format_check"
        log(st, f"[format_check] FAIL: {len(issues)} issue(s) — halting")
        for i in issues:
            log(st, f"      - {i}")
        return False
    log(st, "[format_check] OK: final docx format clean")
    return True


RUNNERS = {"gate0": lambda c, s: gate(c, s, 0, "topic sign-off"),
           "data": step_data, "estimate": step_estimate, "crosscheck": step_crosscheck,
           "lint": step_lint, "report": step_report, "draft": step_draft,
           "data_audit": step_data_audit, "number_check": step_number_check,
           "format_check": step_format_check,
           "gate1": lambda c, s: gate(c, s, 1, "final draft sign-off")}


def main(argv=None):
    _reconf()
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(__doc__)
        return 1
    if args[0] in ("-h", "--help"):                       # same text as with no arguments, but exit 0 (asked for it)
        print(__doc__)
        return 0
    ci = "--ci" in args
    if ci:
        args = [a for a in args if a != "--ci"]
    card = load_card(args[0])
    only = None
    if "--step" in args[1:]:
        at = args.index("--step")
        if at + 1 >= len(args):
            sys.exit(f"[FATAL] --step needs a step name; valid: {STEPS}")
        only, args = args[at + 1], args[:at] + args[at + 2:]
    reset = "--reset" in args
    unknown = [a for a in args[1:] if a != "--reset"]
    if unknown:
        sys.exit(f"[FATAL] unknown argument(s) {unknown}; "
                 "usage: econ-pipeline <card.md> [--ci] [--step NAME] [--reset]")
    wd = card["workdir"]
    if not os.path.isabs(wd):
        wd = os.path.join(card["_card_dir"], wd)
        card["workdir"] = wd
    os.makedirs(wd, exist_ok=True)
    st = state_load(wd, reset)
    if st.get("failed"):
        if only != st["failed"]:  # only --step <failed-step> may retry
            print(f"[HALT] last run failed at {st['failed']} — fix, then --reset or --step {st['failed']}")
            return 1
        st["failed"] = None
    for name in ([only] if only else STEPS):
        if name not in RUNNERS:
            sys.exit(f"[FATAL] unknown step {name}; valid: {STEPS}")
        if name in st["done"] and not only and name in MEMOIZED:
            print(f"[skip] {name} (done)")
            continue
        print(f"\n===== {name} =====")
        if not RUNNERS[name](card, st):
            state_save(wd, st)
            if ci and (st.get("waiting") or "").startswith("gate"):
                print(f"\n[CI] stopped at {name} (gate awaiting signature) — treated as green")
                return 0
            print(f"\n[STOP] pipeline halted at {name} (state saved; rerun to resume)")
            return 1
        if name not in st["done"]:
            st["done"].append(name)
        st["waiting"] = None
        state_save(wd, st)
    state_save(wd, st)
    print("\n[DONE] pipeline finished (or gate passed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
