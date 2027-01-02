# pyright: reportAny=false, reportExplicitAny=false
"""The check of the filters of A8 (#203): whether a narrowed search by words serves just the concepts that pass, as the
state's files tell it, in the order of the whole search, and how fast. Asked and compared as in `scripts.check_a8`.

Usage: python -m scripts.check_a8_filters <state-dir> <report.json> --base-url URL [--passes N] [--untimed]

The filters, taken from the state: each of the four stages; the three below active together; `status` and `property`
with the status the fewest concepts have; the widest property (held by the most concepts, equals by its code); the
largest value set (the most members); any value set; and the largest value set of active concepts.

Under each filter these lists are walked to their end: the three questions of `check_a8` with the most hits among those
of more than one page and at most 1,000, also walked without a filter; and the preferred name of a concept that passes,
the first in the order of the seed whose narrowed list has at most 1,000 hits.

Of each of these texts the first page and the total are asked with `match=all` too, and compared with the concepts
that pass and have every word in one name.

A failure is what `check_a8` says of a page and of a walk, and:
- a list that lacks a concept with a word of the question that passes, or serves another;
- one of the three lists in another order than the whole search has;
- an answer that does not repeat its filters;
- a filter that some concept passes but that has no question of its own; fewer than three questions to walk;
- unless `--untimed`, fewer than 95 of 100 answers within 1 s, four at once, judged apart for the longer questions and
  the texts of very common words, under the status as a property, the widest property and the largest value set.

The report gives `filters`, each with the number of `concepts` that pass and its `walks`; `speed`; and `failures`.
"""

import os
import random
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from typing import override
from urllib.parse import parse_qs
from urllib.parse import quote

from scripts import check_a8
from scripts.check_a4 import command
from scripts.check_a4 import report_head

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable
    from collections.abc import Sequence
    from pathlib import Path

_STAGES: Final = ('active', 'deprecated', 'obsolete', 'retired')


class Filters:
    """The filters asked, each the part of a query, with the concepts that pass by the files."""

    def __init__(self, state_dir: Path, state: check_a8.State) -> None:
        properties, statuses = _annotated(check_a8.lines_of(state_dir / 'concepts.jsonl'))
        sets = _sets(check_a8.lines_of(state_dir / 'associations.jsonl'))
        status, widest, largest = _least(statuses), _most(properties), _most(sets)
        stages = {one: {code for code, item in state.items.items() if item['stage'] == one} for one in _STAGES}
        below = _STAGES[1:]
        as_property = f'property={quote(f"P310:{status}", safe="")}'
        self.timed: Final = (as_property, f'property={widest}', f'valueSet={largest}')
        self.passing: Final[dict[str, set[str]]] = {
            **{f'stage={one}': codes for one, codes in stages.items()},
            '&'.join(f'stage={one}' for one in below): set().union(*(stages[one] for one in below)),
            f'status={status}': statuses[status],
            as_property: statuses[status],
            f'property={widest}': properties[widest],
            f'valueSet={largest}': sets[largest],
            'valueSet=*': set().union(*sets.values()),
            f'stage=active&valueSet={largest}': sets[largest] & stages['active'],
        }


def _annotated(concepts: Iterable[dict[str, Any]]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """The concepts of each property and of each status."""
    properties: dict[str, set[str]] = {}
    statuses: dict[str, set[str]] = {}
    for row in concepts:
        for one in row['annotations']:
            if one['code'].startswith('P'):
                properties.setdefault(one['code'], set()).add(row['code'])
            if one['code'] == 'P310':
                statuses.setdefault(one['value'], set()).add(row['code'])
    return properties, statuses


def _sets(associations: Iterable[dict[str, Any]]) -> dict[str, set[str]]:
    """The members of each value set."""
    sets: dict[str, set[str]] = {}
    for row in associations:
        if row['association'] == 'A8':
            sets.setdefault(row['target'], set()).add(row['code'])
    return sets


def _most(held: dict[str, set[str]]) -> str:
    return min(held, key=lambda one: (-len(held[one]), one))


def _least(held: dict[str, set[str]]) -> str:
    return min(held, key=lambda one: (len(held[one]), one))


def repeated(narrowed: str, page: dict[str, Any]) -> list[str]:
    """A failure where the page does not repeat the filters `narrowed`."""
    asked = {name: some if name == 'stage' else some[0] for name, some in parse_qs(narrowed).items()}
    return [] if page.get('filters') == asked else [f'its filters are {page.get("filters")}, asked {asked}']


class _Check(check_a8.Check):
    """The requests under the filter `narrowed`, '' for none."""

    narrowed: str = ''

    @override
    def path(self, text: str) -> str:
        return super().path(text) + (f'&{self.narrowed}' if self.narrowed else '')

    def under(self, narrowed: str) -> None:
        """Ask under this filter from now on."""
        self.narrowed = narrowed

    def order(self, text: str) -> list[str]:
        """The codes of the whole search for `text`, in its order."""
        pages, _ = self.pages(f'no filter: walk of {text!r}', text)
        return _served(pages)

    def narrowed_walk(self, text: str, passing: set[str], whole: list[str] | None) -> dict[str, Any]:
        """The list of `text` under the filter that the concepts `passing` pass; `whole`, the search without it."""
        name = f'{self.narrowed}: walk of {text!r}'
        before = len(self.failures)
        _ = self.first(text)
        self.failures[before:] = [f'{self.narrowed}: {failure}' for failure in self.failures[before:]]
        pages, ended = self.pages(name, text)
        if ended:
            failures = check_a8.walk_failures(pages, self.state.having(check_a8.words_of(text)) & passing)
            served = _served(pages)
            if whole is not None and served != [code for code in whole if code in passing]:
                failures.append('not in the order of the whole search')
            self.failures.extend(f'{name}: {failure}' for failure in failures)
        self.failures.extend(
            {f'{name}: {failure}': None for page in pages for failure in repeated(self.narrowed, page)}
        )
        before = len(self.failures)
        self.with_all(text, passing)
        self.failures[before:] = [f'{self.narrowed}: {failure}' for failure in self.failures[before:]]
        return check_a8.figures(text, pages)

    def own_question(self, passing: set[str]) -> str | None:
        """The preferred name of the first concept that passes, in the seed's order, whose list is walked."""
        codes = sorted(passing & self.state.names.keys())
        random.Random(check_a8.SEED).shuffle(codes)  # noqa: S311 - a fixed order, no secret
        for code in codes:
            name = self.state.items[code].get('name')
            if name and len(self.state.having(check_a8.words_of(name)) & passing) <= check_a8.WALK_MOST:
                return name
        return None

    def timed(self, texts: dict[str, list[str]], passes: int) -> dict[str, Any]:
        """The timed parts under the filter, each text asked once before."""
        speed: dict[str, Any] = {}
        for some, asked in texts.items():
            for text in asked:
                _ = self.first(text)
            name = f'{self.narrowed}, {some}, four at once'
            speed[name] = self._judged(name, self._at_once(asked * passes))
        return speed


def _served(pages: list[dict[str, Any]]) -> list[str]:
    return [hit['code'] for page in pages for hit in page['hits']]


def _long(state: check_a8.State, questions: Iterable[list[tuple[str, str]]]) -> list[str]:
    """The questions to walk under every filter: the most hits first, equals in the order drawn."""
    drawn = dict.fromkeys(text for some in questions for _, text in some)
    counts = {text: len(state.having(check_a8.words_of(text))) for text in drawn}
    fit = [text for text, count in counts.items() if check_a8.PAGE < count <= check_a8.WALK_MOST]
    return sorted(fit, key=lambda text: -counts[text])[: check_a8.WALKS]


def _walks(check: _Check, filters: Filters, long: list[str]) -> dict[str, Any]:
    whole = {text: check.order(text) for text in long}
    parts: dict[str, Any] = {}
    for narrowed, passing in filters.passing.items():
        check.under(narrowed)
        walks = [check.narrowed_walk(text, passing, whole[text]) for text in long]
        own = check.own_question(passing)
        if own is not None:
            walks.append(check.narrowed_walk(own, passing, None))
        elif passing:
            check.failures.append(f'{narrowed}: no question of its own')
        parts[narrowed] = {'concepts': len(passing), 'walks': walks}
    return parts


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work
    state_dir = cast('Path', options.state_dir)
    manifest = check_a8.manifest_of(state_dir)
    state = check_a8.State(state_dir)
    filters = Filters(state_dir, state)
    questions = check_a8.questions_of(state)
    long = _long(state, questions.values())
    check = _Check(cast('str', options.base_url), check_a8.root_of(manifest), state)
    if len(long) < check_a8.WALKS:
        check.failures.append(f'walks: {len(long)} questions to walk, {check_a8.WALKS} are asked')
    texts = {
        'longer questions': [text for _, text in questions[check_a8.THREE]],
        'very common words': state.common_texts(),
    }
    speed: dict[str, Any] = {}
    try:
        parts = _walks(check, filters, long)
        before = os.getloadavg()
        for narrowed in () if options.untimed else filters.timed:
            check.under(narrowed)
            speed |= check.timed(texts, options.passes)
    finally:
        check.client.connection.close()
    return {
        **report_head(manifest, options, (start, before, os.getloadavg()), check_a8.LIMIT_MS),
        'filters': parts,
        'speed': speed,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("The check of A8's filters through HTTP (#203).", argv, run, second=None)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
