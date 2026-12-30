"""The ids of this suite's tests, by which mutmut asks for them."""

from pathlib import Path
import subprocess
import sys
from typing import Final

COLLECTED_TWICE: Final = """
import pytest

class Ids:
    def pytest_collection_modifyitems(self, items):
        self.held = [item.nodeid for item in items]

runs = [Ids(), Ids()]
for run in runs:
    assert pytest.main(['--collect-only', '-qq', 'tests'], plugins=[run]) == 0
first, second = (run.held for run in runs)
print('\\n', len(first), 'tests; other ids:', [one for one, other in zip(first, second, strict=True) if one != other])
"""


def test_the_ids_are_the_same_when_one_process_collects_twice() -> None:
    """Given two collections in one process, then every test has the same id in both. Where `ids=` gives them,
    pytest escapes a character that is not ASCII anew each time. mutmut collects once to warm up and then asks for the
    tests by the first ids: one that has changed is not found, no test runs, and every mutant that test covers is
    reported as suspicious (#50)."""
    root = Path(__file__).parent.parent

    # S603: this interpreter with a fixed script.
    ran = subprocess.run(  # noqa: S603
        [sys.executable, '-c', COLLECTED_TWICE], cwd=root, capture_output=True, text=True, check=False
    )

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.endswith('tests; other ids: []\n'), ran.stdout[-2000:]
