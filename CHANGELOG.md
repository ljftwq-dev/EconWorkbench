# Changelog

Notable changes to EconWorkbench. Newest first; `ROADMAP.md` tells the per-version story,
this file records what changed between PyPI releases. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions are not bumped here — a release is the author's call.

## [Unreleased]

### Added

- `tests/` — a pytest suite (was: no unit tests, CI smoke steps only). It covers the crosscheck grading rules
  and term-set handling, the three design-lint rules and the chi-square critical values (checked against a
  numerically integrated chi-square), the pipeline's gates, persisted state, resume logic and three audits,
  and table rendering into a temp directory. CI runs it as a last step (`pip install pytest && python -m pytest -q`).
  `pytest` works straight from a checkout (`[tool.pytest.ini_options] pythonpath = ["src"]`); tests that need
  `pandas` / `python-docx` / `matplotlib` are skipped with a reason when those are missing.
- `econ-report --out DIR/table` and `econ-design --out DIR/report.md` now create a missing `DIR`
  (before: `FileNotFoundError` traceback). `econ-pipeline` no longer needs its own work-around for that.

### Changed

- `econ-pipeline` runs the package's own CLIs (crosscheck / lint / report) from an argument list without a
  shell, instead of one unquoted string handed to `shell=True`. A work directory, results path or script path
  with a space no longer ends in `[crosscheck] FAIL ✖ halt` / `[report] -> rc=2`; titles containing spaces,
  quotes, `&` or CJK characters reach `econ-report` intact. (`data_step` / `estimate_step` are still the
  author's own command lines and still run through the shell, as typed.)
- `econ-pipeline` lint step: `lint_config.n_clusters` is optional. Before, a card without it produced
  `--n-clusters ` with no value, `econ-design` exited 2, and the pipeline reported that crash as
  `[lint] FLAG ✖ halt`; now the CLUSTER rule is simply skipped and any non-0/1 exit is reported as
  `[lint] ERROR (exit N) — check lint_config on the card`.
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

- `econ-pipeline` draft step printed `\\input` in its log line (now `\input`, as the README shows).

### Docs

- README / README_CN:
  - the number audit is described as what it is — a membership test against a pool of values rounded to 2 or 3
    decimals — with an explicit list of what it does not check ("Fabricated numbers halt the pipeline" was too broad);
  - the PRETREND joint statistic is labelled a diagonal approximation that ignores covariances;
  - exit codes (0 / 1 / 2), the exact verdict formula, and the `[WARN]`-only handling of differing term sets;
  - what the gates do not verify, that `--step` bypasses them, and that CI re-grades committed CSVs rather than
    re-running estimators;
  - a new **Status** section (tests, CI matrix, what was and was not verified);
  - the CS(2021) example bullet now states the measured gaps and a check that can be reproduced (the seven
    group-time ATTs vs. the `did` vignette) instead of "overall ATT matches the published paper".
- `.gitignore`: `.pytest_cache/`.
