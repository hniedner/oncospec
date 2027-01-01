# pyright: reportAny=false, reportExplicitAny=false
"""The check of the filters of S1 (#203): whether a narrowed search by words and by meaning offers just concepts that
pass, as the state's files tell it, and how fast.

Usage: python -m scripts.check_s1_filters <state-dir> <report.json> --base-url URL [--untimed]

Asked as in `scripts.check_s1`, under each filter of `scripts.check_a8_filters`. Three questions are walked to their end
under each: the first drawn of the preferred names, of the three words and of the misspelled ones. A list of up to 100
concepts that pass must hold them all.

A failure is what `check_s1` says of a page and of a walk, where the concepts that pass stand for all concepts, and:
- a concept that does not pass;
- an answer that does not repeat its filters;
- unless `--untimed`, fewer than 95 of 100 answers in time to four people with pauses, as `check_s1` asks and judges
  them: three words of a name, and definitions of 8 to 19 and of 20 to 40 words, 40 of each, under the status as a
  property, the widest property and the largest value set.

Not seen: whether those offered are the nearest. The package compares every vector of the concepts that pass.

The report gives `filters`, each with the number of `concepts` that pass and its `walks`; `speed`; and `failures`.
"""

import os
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from typing import override

from scripts import check_a8
from scripts import check_s1
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a8_filters import Filters
from scripts.check_a8_filters import repeated

if TYPE_CHECKING:
    import argparse
    from collections.abc import Sequence
    from pathlib import Path

_LONGER: Final = ('definitions of 8 to 19 words', 'definitions of 20 to 40 words')
_EACH: Final = 40
"""The questions of each sort that four people ask under a filter."""


class _Check(check_s1.Check):
    """The requests under one filter, which the concepts `passing` pass."""

    def __init__(self, whole: check_s1.Check, narrowed: str, passing: set[str]) -> None:
        super().__init__(whole.base_url, whole.root, whole.state, whole.texts)
        self.narrowed: Final = narrowed
        self.passing: Final = passing
        self.offered: int = min(check_s1.OFFERED, sum(bool(whole.texts.get(code)) for code in passing))

    @override
    def path(self, text: str) -> str:
        return f'{super().path(text)}&{self.narrowed}'

    @override
    def walk_failures(self, pages: list[dict[str, Any]]) -> list[str]:
        codes = [hit['code'] for page in pages for hit in page['hits']]
        wrong = [f'{code} does not pass' for code in codes if code not in self.passing]
        unlike = [failure for page in pages for failure in repeated(self.narrowed, page)]
        return super().walk_failures(pages) + wrong + list(dict.fromkeys(unlike))


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work
    state_dir = cast('Path', options.state_dir)
    manifest = check_a8.manifest_of(state_dir)
    state = check_a8.State(state_dir)
    texts = check_s1.texts_of(check_a8.lines_of(state_dir / 'concepts.jsonl'))
    filters = Filters(state_dir, state)
    questions = check_a8.questions_of(state)
    release = f'{manifest["terminology"]}@{manifest["version"]}'
    whole = check_s1.Check(cast('str', options.base_url), release, state, texts)
    whole.client.connection.close()
    sorts = {check_a8.THREE: ([text for _, text in questions[check_a8.THREE]][:_EACH], check_a8.LIMIT_MS)}
    for sort in _LONGER:
        words, limit_ms = check_s1.DEFINITIONS[sort]
        sorts[sort] = (check_s1.definitions_of(texts, words, _EACH), limit_ms)
    parts: dict[str, Any] = {}
    speed: dict[str, Any] = {}
    failures: list[str] = []
    before = os.getloadavg()
    for narrowed, passing in filters.passing.items():
        check = _Check(whole, narrowed, passing)
        try:
            walks = check.walks(questions)
            parts[narrowed] = {'concepts': len(passing), 'walks': walks}
            if narrowed in filters.timed and not options.untimed:
                speed[narrowed] = check.people(sorts)
        finally:
            check.client.connection.close()
        failures += [f'{narrowed}: {failure}' for failure in check.failures]
    return {
        **report_head(manifest, options, (start, before, os.getloadavg()), check_a8.LIMIT_MS),
        'filters': parts,
        'speed': speed,
        'failures': failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("The check of S1's filters through HTTP (#203).", argv, run, second=None)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
