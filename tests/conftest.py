"""Shared fixtures.

The pipeline shells out to `python -m econworkbench.<module>`; those children must import
THIS checkout (not some other econworkbench that happens to be pip-installed on the machine)."""
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")


@pytest.fixture(scope="session", autouse=True)
def _children_import_this_checkout():
    old = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = os.pathsep.join(p for p in (SRC, old) if p)
    yield
    if old is None:
        os.environ.pop("PYTHONPATH", None)
    else:
        os.environ["PYTHONPATH"] = old


@pytest.fixture
def root():
    """Repository root — for the example CSVs and the READMEs."""
    return ROOT
