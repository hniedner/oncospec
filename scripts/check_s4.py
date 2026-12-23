"""S4's timing check (docs/DECISIONS.md, D5; #34). Not implemented yet.

Usage: python -m scripts.check_s4 <ncit-state-dir> <cadsr-state-dir> <report.json> [--passes N] [--page N]
"""

import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str]) -> int:
    """Not implemented yet."""
    del argv
    raise NotImplementedError


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
