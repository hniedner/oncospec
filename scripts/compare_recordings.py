"""Stub (PR F): the reds are written against this; the implementation replaces it."""

import json
from pathlib import Path
import sys


def main(argv: list[str]) -> int:
    _ = Path(argv[-1]).write_text(json.dumps({}), encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
