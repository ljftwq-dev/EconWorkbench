# Example: Callaway & Sant'Anna (2021) on `mpdta`, three ways

The same estimand estimated in R, Python and Stata on the same data, exported to one CSV contract
each, then graded by `econ-crosscheck`. This is the example the README screenshot and
`table1.*` come from. The data is the `mpdta` panel shipped with the `did` package (county-level teen
employment, 2003–2007). What is checked here, and what is not:

| | Checked | Not checked |
|---|---|---|
| the three **stored** result files agree | yes — CI re-grades them on every push to `main` and in pull requests; `tests/test_crosscheck.py` pins the counts and `tests/test_docs.py` pins the committed `verdict.json` | the estimators are **not** re-run in CI (that needs R + `did`, Python + `StatsPAI`, Stata + `csdid`) |
| the R numbers reproduce a published table | yes — the seven post-treatment ATT(g,t) match the [`did` vignette](https://bcallaway11.github.io/did/articles/did-basics.html) to its 4 printed decimals (`test_example_cs2021_agrees_with_the_did_vignette`) | the vignette prints **bootstrap** SEs with simultaneous bands, the SEs here are analytical: SEs are not comparable |
| the simple-aggregation ATT | all three files round to −0.0399513 | no source for that number was available while writing this file — add the table reference if you have it |

## The contract

`term,estimate,se,pvalue`, one row per quantity. Seven post-treatment group-time effects named
`g{group}_t{year}` (rows with `t >= g`) plus one `overall_simple` row (`aggte(type = "simple")` /
`csdid_estat simple`). Rows with `t < g` are dropped before comparing so that all three files share
a term set; `econ-crosscheck` grades only the terms every file has.

| File | Produced by | Notes |
|---|---|---|
| `r_results.csv` | `cs_r.R` | `did::att_gt(xformla = ~1, control_group = "nevertreated", bstrap = FALSE, clustervars = "countyreal")`; p recomputed as `2 * pnorm(abs(att/se), lower.tail = FALSE)` |
| `py_results.csv` | `cs_py.py` | `statspai.callaway_santanna` + `aggte(type="simple", bstrap=False)` on `mpdta_data.csv` (the file `cs_r.R` exports from R's `mpdta`); p-values as StatsPAI reports them |
| `stata_results.csv` | `cs_stata.do` | `csdid ... , method(dripw)` + `csdid_estat simple`; p recomputed as `2 * normal(-abs(est/se))` |

All three read the same `mpdta_data.csv`. (StatsPAI's *bundled* `mpdta` is a simulated replica
according to its README, which is why this example reads the R export instead.)

## Result on the committed files

```console
$ econ-crosscheck r_results.csv py_results.csv stata_results.csv
reference: r_results | checking: ['py_results', 'stata_results']
term                    r_resultsvspy_results     r_resultsvsstata_results
----------------------------------------------------------------------------
g2004_t2004             bit-exact                 aligned
...
overall_simple          bit-exact                 aligned
----------------------------------------------------------------------------
r_results vs py_results: bit-exact 8 | aligned 0 | FAIL 0 (of 8) | max d_coef 2.4e-15, d_se/se 1.3e-14, d_p 3.7e-14
r_results vs stata_results: bit-exact 0 | aligned 8 | FAIL 0 (of 8) | max d_coef 4.6e-8, d_se/se 3.2e-7, d_p 1.1e-6

RESULT: PASS (aligned) — all implementations agree ...
```

`--json` prints the same verdict as one document (every value, every gap, the tolerances) for
programs; the exit code is unchanged (0 here). That document, for these files, is committed as
[`verdict.json`](verdict.json): `tests/test_docs.py` fails if a fresh `--json` run differs from it,
so the gaps quoted above cannot drift away from the committed CSVs.

R and Python agree to machine precision. Stata agrees to `4.6e-8` on the estimates, `7.4e-9`
absolute on the SEs and `1.1e-6` on the p-values: inside the `aligned` tolerance, not `bit-exact`.
The cause of that residual was not investigated. Its size is what optimiser-tolerance differences
between two implementations of one estimator usually look like — but that is a guess from the
magnitude; establish it before relying on it, and write it down here. (For what a traced cause looks
like, see the row-level register in StatsPAI's
[R/Stata parity tolerance registry](https://brycewang-stanford.github.io/StatsPAI/dev/r_parity_tolerances/),
where gaps of this size are tied to a named stopping rule of the reference implementation.)

## Reproduce

```bash
Rscript cs_r.R              # -> mpdta_data.csv, r_results.csv   (needs R + did)
python cs_py.py             # -> py_results.csv                  (needs pandas + statspai)
# Stata: run cs_stata.do    # -> stata_results.csv               (needs csdid)
econ-crosscheck r_results.csv py_results.csv stata_results.csv
econ-report r_results.csv py_results.csv stata_results.csv \
    --title "Minimum Wage and Teen Employment: CS(2021) Triple Estimates" --out table1
```

`cs_r.R` starts with a commented `.libPaths(...)` line — point it at your own R library if your
packages do not live in the default one.

## Provenance

The window titles in `assets/take_shot.py` say R 4.6.1, Python 3.14 and StataNow 19.5 SE. The
package versions that produced the committed CSVs (`did`, `csdid`, `statspai`) are not recorded
anywhere in this repository. If you regenerate the files, add them here:

| | version |
|---|---|
| R / `did` | |
| Stata / `csdid` | |
| Python / `statspai` | |

## `table1.tex` / `.docx` / `.png`

Rendered by the `econ-report` line above. `table1.tex` was regenerated after `econ-report` started
escaping LaTeX special characters in term and model names (`g2004\_t2004`, `r\_results`);
`tests/test_report.py` checks that it is exactly what the current code produces. `.docx` and `.png`
are from an earlier run with the same numbers.
