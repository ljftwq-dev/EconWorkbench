"""Plain helpers shared by the test-suite (no fixtures, stdlib only)."""
import csv
import os

HEADER = ["term", "estimate", "se", "pvalue"]


def write_results(path, rows):
    """Write a crosscheck-contract CSV (term,estimate,se,pvalue); rows = [(term, est, se, p), ...]."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(rows)
    return str(path)


def write_card(path, **fields):
    """Write a spec card: markdown with one ```yaml block, one `key: value` line per field."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    body = "\n".join(f"{k}: {v}" for k, v in fields.items())
    with open(path, "w", encoding="utf-8") as f:
        f.write(f"# card\n\n```yaml\n{body}\n```\n")
    return str(path)
