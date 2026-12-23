# pyright: reportAny=false, reportExplicitAny=false
"""The end of a checking script's run: its JSON report written, its failures said, its exit status."""

import json
import sys
from typing import TYPE_CHECKING
from typing import Any

if TYPE_CHECKING:
    from pathlib import Path


def finish(path: Path, report: dict[str, Any]) -> int:
    """Write `report` to `path`, each of its `failures` to standard error; 1 if there is one, else 0."""
    _ = path.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    for failure in report['failures']:
        _ = sys.stderr.write(f'{failure}\n')
    return 1 if report['failures'] else 0
