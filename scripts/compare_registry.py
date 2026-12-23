"""D6's content comparison for the registry (#33): the loaded caDSR state against the export it was built from.

Usage: python -m scripts.compare_registry <export.zip> <cases.txt> <report.json> [--drawn N]

Against the registry state of `<export.zip>` loaded in the database the libpq variables name. The design is the
comment on issue #33 (issuecomment-7989139622). Stub: it writes a report without failures and compares nothing yet.
"""

import argparse
import json
from pathlib import Path
import sys
from typing import TYPE_CHECKING
from typing import cast

if TYPE_CHECKING:
    from collections.abc import Sequence


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description="D6's comparison of the loaded registry state with its export.")
    _ = parser.add_argument('export', type=Path)
    _ = parser.add_argument('cases', type=Path)
    _ = parser.add_argument('report', type=Path)
    _ = parser.add_argument('--drawn', type=int, default=500)
    options = parser.parse_args(argv)
    report: dict[str, object] = {'failures': []}
    _ = cast('Path', options.report).write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
