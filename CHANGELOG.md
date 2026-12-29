# Changelog

Notable changes to EconWorkbench. Newest first; `ROADMAP.md` tells the per-version story,
this file records what changed between PyPI releases. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions are not bumped here — a release is the author's call.

## [Unreleased]

## [4.1.0] - 2026-12-29

### Added

- `econ-pipeline -h` / `--help` prints the usage text and exits 0 (before: it tried to read a card named
  `--help` and exited 1). The other three CLIs already took `--help` through argparse.
- `tests/` — a pytest suite (was: no unit tests, CI smoke steps only). It covers the crosscheck grading rules
  and term-set handling, the three design-lint rules and the chi-square critical values (checked against a
  numerically integrated chi-square), the pipeline's gates, persisted state, resume logic and three audits,
  and table rendering into a temp directory. CI runs it as a last step (`pip install pytest && python -m pytest -q`).
  `pytest` works straight from a checkout (`[tool.pytest.ini_options] pythonpath = ["src"]`); tests that need
  `pandas` / `python-docx` / `matplotlib` are skipped with a reason when those are missing.
- `econ-crosscheck --json` prints the verdict as one JSON document — tool version, tolerances, every value of
  every file, the per-term gaps and grades, each pair's counts and largest gaps, the terms that were not
  compared, `verdict` / `level` / `exit_code`. The exit code is the same as in text mode. The text summary
  line now carries the pair's largest gaps (`max d_coef 4.6e-8, d_se/se 3.2e-7, d_p 1.1e-6`), and the table
  header is aligned with its columns (long file names used to run into each other).
- Card field `number_check_exempt` (list of numbers): the number audit lets those numbers through and names
  them in its OK line. The FAIL message had been pointing at "an exemption on the card" that did not exist.
- `lint_config` on the card accepts `results` (event-study CSV) and `pre_pattern`, so the PRETREND rule can be
  reached from the pipeline; before, only `n_clusters` / `treatment` / `script` were passed on.
- `examples/cs2021_mpdta/README.md` — what the example compares, the measured gaps, which published table the
  numbers reproduce, what CI does and does not re-run, and which versions are not recorded.
- `examples/cs2021_mpdta/verdict.json` — the `--json` verdict for the committed example CSVs. `tests/test_docs.py`
  fails if a fresh run differs from it, and pins the exit-code rule of all four CLIs.
- `econ-report` PNG preview falls back to an installed CJK-capable font (Microsoft YaHei, SimSun, PingFang, Noto CJK,
  Source Han, ...) for glyphs matplotlib's default fonts lack. `--title "表1"` — the CN README's own example —
  rendered as empty boxes before. Without such a font the boxes are back; the `.tex` / `.docx` outputs never
  depended on it.
- `econ-report --out DIR/table` and `econ-design --out DIR/report.md` create a missing `DIR`
  (before: `FileNotFoundError` traceback). `econ-pipeline` no longer needs its own work-around for that.

### Changed

- `econ-pipeline` runs the package's own CLIs (crosscheck / lint / report) from an argument list without a
  shell, instead of one unquoted string handed to `shell=True`. A work directory, results path or script path
  with a space no longer ends in `[crosscheck] FAIL ✖ halt` / `[report] -> rc=2`; titles containing spaces,
  quotes, `&` or CJK characters reach `econ-report` intact. (`data_step` / `estimate_step` are still the
  author's own command lines and still run through the shell, as typed.)
- `econ-pipeline` rerun semantics. A rerun now runs every check again (crosscheck, lint, the three audits,
  the gates); only `data_step` / `estimate_step` are remembered, and `--reset` forgets them. Before, every
  passed step was skipped — including audits that had had nothing to look at (number check on a skeleton,
  format check with no final docx), so the filled draft and the final docx were never audited unless the
  author knew to run `--step` by hand.
- `econ-pipeline` draft step writes each skeleton only if the file does not exist. Before, the first run
  after a `--reset` overwrote `draft/初稿骨架.md` — the file the author fills in — with the empty template.
- `econ-pipeline` lint step: `lint_config.n_clusters` is optional. Before, a card without it produced
  `--n-clusters ` with no value, `econ-design` exited 2, and the pipeline reported that crash as
  `[lint] FLAG ✖ halt`; now the CLUSTER rule is simply skipped and any non-0/1 exit is reported as
  `[lint] ERROR (exit N) — check lint_config on the card`.
- `data_audit`: a CSV with a header but no rows is an anomaly (it used to pass every test vacuously).
- `econ-crosscheck`: NaN or infinite values on either side are a FAIL. Before, all comparisons with NaN are
  False, so two files holding NaN for the same term graded `aligned`.
- `econ-pipeline` reports `[FATAL] ...` instead of a traceback for a missing or unparsable card, a card whose
  YAML block is not a mapping, and an unreadable state file; it refuses unknown arguments (`--resum` used to
  be ignored silently) and `--step` without a name.
- `econ-crosscheck` prints `[FAIL] <file>: not a usable result CSV (...)` for a missing file, a missing
  column or a term that appears twice, instead of a traceback (a duplicate term used to be silently
  overwritten by its last row). `econ-report` does the same for a missing file or column (exit code 1).
- The README states the exit codes as the code has them: 0 pass, 1 FAIL / FLAG / halt or input the tool
  could not read, 2 only from `econ-design`'s own input errors and from `argparse` (the README used to
  say "Every CLI exits 0/1"). No code changed for this; `tests/test_docs.py` pins the rule.
- `format_check`: a final docx with no table fails the audit. The docstring and README already promised
  "table presence"; the table count was logged but never used.
- `design.chi2_95(df)` raises `ValueError` for `df < 1` (before: silently returned the last table entry).
- `econ-design` PRETREND wording: the joint statistic is now reported as
  `pre-trend chi2 (diagonal) = ... sum of squared t-ratios, covariances between pre-coefficients ignored`,
  and the suggested action is to confirm with the estimator's own joint Wald test. The number itself is
  unchanged; it was only ever labelled "joint Wald chi2", which it is not.
- `number_check`: the threshold-idiom exemption now also recognises `p < 0.05`, `p <= .05` and `p>=0.10`.
  Before, only the bare `.05` form matched; `p < 0.05` left `.05` behind and halted the pipeline as an orphan.

### Fixed

- `econ-report` LaTeX output escapes the special characters of term names and model names (`g2004\_t2004`,
  `r\_results`). Before, the shipped `examples/cs2021_mpdta/table1.tex` contained raw underscores, which
  LaTeX does not accept in text mode; the file is regenerated and a test keeps it equal to the code's
  output. `--title` is still inserted verbatim, so it may contain LaTeX of your own. The LaTeX draft
  skeleton escapes the paper title the same way.
- `econ-pipeline` draft step printed `\\input` in its log line (now `\input`, as the README shows).
- The spec-card template said `crosscheck_pairs: skip_crosscheck`; the driver only recognises `skip`, so a
  card filled in from the template ran the crosscheck step instead of skipping it. The template now states
  what each value does.
- `docs/funnel.md` and `docs/literature.md` pointed at `templates/...` files that do not exist; they now
  point at `examples/pipeline_demo/`.
- `examples/cs2021_mpdta/cs_r.R` hard-coded one machine's R library path; the line is kept as a comment.

### Docs

- README / README_CN:
  - the number audit is described as what it is — a membership test against a pool of values rounded to 2 or 3
    decimals — with an explicit list of what it does not check ("Fabricated numbers halt the pipeline" was too broad);
  - the PRETREND joint statistic is labelled a diagonal approximation that ignores covariances;
  - exit codes (0 / 1 / 2), the exact verdict formula, the `[WARN]`-only handling of differing term sets,
    NaN handling, `--json`, and the fact that the coefficient tolerance is absolute and therefore
    scale-dependent (unlike `atol + rtol·|reference|`);
  - what the gates do not verify, that `--step` bypasses them, that CI re-grades committed CSVs rather than
    re-running estimators, and what a rerun does and does not repeat;
  - a new **Status** section (tests, CI matrix, what was and was not verified, known limits);
  - the CS(2021) example bullet now states the measured gaps and a check that can be reproduced (the seven
    group-time ATTs vs. the `did` vignette) instead of "overall ATT matches the published paper".
- `docs/showcase.md` says which of its transcripts come from the prototype driver (`python driver.py`,
  `--resume`, Chinese prompts) and what the current CLI prints instead.
- `ROADMAP.md`: the v2.0 line calls the pre-trend statistic what it is (covariance-free "joint" chi2).
- `.gitignore`: `.pytest_cache/`.
