# pyright: reportAny=false, reportExplicitAny=false
"""What the checking scripts share: the summary of a timed part, and the end of a run (the JSON report written, its
failures said, its exit status)."""

import json
import math
import os
import platform
import statistics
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


def machine(start: tuple[float, ...], before: tuple[float, ...]) -> dict[str, Any]:
    """The machine of a run, with its load averages at the start, before the timed part and now."""
    load = {'start': list(start), 'before': list(before), 'after': list(os.getloadavg())}
    return {'platform': platform.platform(), 'cpus': os.cpu_count(), 'load': load}


def percentile(times: list[float], share: float) -> float:
    """The nearest-rank percentile."""
    ordered = sorted(times)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def summary(times: list[float]) -> dict[str, float]:
    """The count of `times` (seconds) and their p50, p95, p99 and max in milliseconds."""
    return {
        'n': len(times),
        'p50': round(statistics.median(times) * 1000, 2),
        'p95': round(percentile(times, 0.95) * 1000, 2),
        'p99': round(percentile(times, 0.99) * 1000, 2),
        'max': round(max(times) * 1000, 2),
    }
