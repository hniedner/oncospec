"""Cut the compared fields of nci-sip-mcp's recorded EVS concepts for the fixture's codes.

Usage: python scripts/cut_recordings.py <evs-recordings-dir> <codes.txt> <out.json>

Stub: the tests are written first.
"""

import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str]) -> int:
    """Write the cut; 0 on success, 1 with the reason on stderr."""
    del argv
    return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
