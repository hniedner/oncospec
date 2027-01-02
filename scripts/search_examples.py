# pyright: reportAny=false, reportExplicitAny=false
"""The examples of docs/ANSWERS.md, asked of a running service (#233; CRh-EVS-15 of the harmonization milestone).

Usage: python -m scripts.search_examples --base-url URL

Each row of the table is one search by words of NCIt 26.09d: how many concepts it finds, which comes first, which are
found too and which are not. Every difference is printed, and the exit status is then 1.
"""

import argparse
import json
from pathlib import Path
import re
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple
from urllib.parse import urlencode
from urllib.request import urlopen

if TYPE_CHECKING:
    from collections.abc import Sequence

DOCUMENT: Final = Path(__file__).resolve().parents[1] / 'docs' / 'ANSWERS.md'
_ROW: Final = re.compile(r'\| `([^`]+)` \| `(any|all)` \| (\d+) \| (C\d+) \|([C\d, ]*)\|([C\d, ]*)\|.*\|')
_RELEASE: Final = '26.09d'


class Example(NamedTuple):
    """One row of the table."""

    text: str
    match: str
    total: int
    first: str
    found: list[str]
    absent: list[str]

    def differences(self, total: int, codes: list[str]) -> list[str]:
        """What `codes`, all that a search found in its order, and its `total` do not have as the row says."""
        said = f'{self.text!r} with {self.match}'
        return [
            *([] if total == self.total else [f'{said}: {total} concepts, not {self.total}']),
            *([] if codes[:1] == [self.first] else [f'{said}: first {codes[:1]}, not {self.first}']),
            *(f'{said}: {code} is not found' for code in self.found if code not in codes),
            *(f'{said}: {code} is found' for code in self.absent if code in codes),
        ]


def examples() -> list[Example]:
    """The rows of the document's table."""
    rows = [_ROW.fullmatch(line) for line in DOCUMENT.read_text(encoding='utf-8').splitlines()]
    return [
        Example(row[1], row[2], int(row[3]), row[4], row[5].replace(',', ' ').split(), row[6].replace(',', ' ').split())
        for row in rows
        if row
    ]


def _asked(base_url: str, example: Example) -> tuple[int, list[str]]:
    query = urlencode({'q': example.text, 'match': example.match})
    path: str | None = f'/terminology/ncit@{_RELEASE}/concepts:search?{query}'
    total, codes = 0, list[str]()
    while path is not None:
        with urlopen(base_url + path, timeout=30) as answer:  # noqa: S310 (the service that the caller names)
            body: dict[str, Any] = json.load(answer)
        total, path = body['total'], body['next']
        codes += [item['code'] for item in body['hits']]
    return total, codes


def main(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(description='Asks a service the searches of docs/ANSWERS.md and compares.')
    _ = parser.add_argument('--base-url', required=True)
    base_url = str(parser.parse_args(argv).base_url)
    asked = examples()
    differences = [each for example in asked for each in example.differences(*_asked(base_url, example))]
    _ = sys.stdout.write('\n'.join([*differences, f'{len(asked)} examples, {len(differences)} differences\n']))
    return 1 if differences or not asked else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
