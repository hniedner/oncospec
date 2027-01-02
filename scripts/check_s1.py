# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""S1's check (#42): whether the search by words and by meaning still finds a concept by its names as well as the search
by names must, whether its answers hold what the state's files hold, and its speed, through HTTP on a loaded state with
its index by meaning.

Usage: python -m scripts.check_s1 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve --meaning` at `--base-url`, just started, serving the state `<state-dir>`'s manifest names, read
pinned. The script reads `concepts.jsonl`, `names.jsonl` and `parents.jsonl` itself; it compares with no code of the
builder, the index or the service. The questions, their drawing by the seed, most floors and the judgement of the speed
are A8's (`check_a8`), asked here of `/semantic/search`.

A failure is:
- a kind with fewer questions than A8's rule asks, or with fewer concepts wanted first, or among the first ten, than
  its floor (`FLOORS`);
- an answer that is not 200;
- a first page that does not offer 100 concepts (or all the state has with a name or a definition), does not hold 20
  hits (or all offered), or serves a concept twice;
- a hit that is no concept of the state, is not of type `concept`, whose item is not A4's as the files give it, whose
  `childCount` is not the number of its children, whose `matched` and `text` are no text of that kind of that concept
  (`P108`, `P90`, `P97`, `P325` in `concepts.jsonl`), or whose `found` does not say whether any of those texts holds a
  word of the question (words as in A8: NFKD without combining marks, case folded, runs of letters and digits);
- a walk by `next` that does not take the pages its offered concepts need (5 for 100), serves a concept twice or not as
  many as offered, or changes `offered`; three questions are walked, the first drawn of the preferred names, of the
  three words and of the misspelled ones;
- the same question answered twice with two answers, the timed ones included;
- an answer that names another model or ranking than the first did;
- unless `--untimed`, fewer than 95 of 100 answers in time to what four people ask at the same time, each with a pause
  of 3 to 10 s before each question (D44): within 1 s, the owner's goal, for questions of up to 7 words, which are three
  words of a name and definitions of 6 and 7 words, and within 1.5 s, for the first version, for longer ones, which are
  definitions of 8 to 19 and of 20 to 40 words. Up to 100 of each sort are drawn by the seed and asked mixed, and each
  sort is judged by itself; a sort without a question is a failure. A 503 counts as not in time. This holds for a
  computer that is not otherwise busy: `machine` has its load.

Timed and reported, not judged, each `--passes` times by one client and over four connections at once, without a pause:
the three-word questions, A8's 20 texts of very common words, and 20 of the definitions of 20 to 40 words.

The first question after the start is asked once before all others, and its status and time are reported without being
judged. The report gives A8's head, the `model` and `ranking` of the answers, `first_after_start`, `kinds`, `walks`,
`speed` (empty if untimed) and every `failures`. Exit 1 if there is a failure.
"""

from concurrent.futures import ThreadPoolExecutor
import http
import json
import math
import os
import random
import sys
from time import sleep
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
from typing import override
from urllib.parse import quote

from scripts import check_a8
from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import report_head

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable
    from collections.abc import Mapping
    from collections.abc import Sequence
    from pathlib import Path

FLOORS: Final = {**check_a8.FLOORS, check_a8.THREE: (29, 66)}
"""A8's floors but one: three words of a name in any order are found a little less often than by words alone, as the
meaning of the whole text counts for more than each word. Measured on 26.09d on 31 December 2026: 34.5 and 71 percent,
by words 38.5 and 79; less five points, as the floors of `check_s1_meaning`. The other six kinds are as good or better
(D44)."""
TEXTS: Final = ('P108', 'P90', 'P97', 'P325')
"""The properties whose values are searched: a concept's names and its definitions."""
OFFERED: Final = 100
_WALKED: Final = (check_a8.NAME, check_a8.THREE, check_a8.MISSPELT)
"""The kinds whose first question is walked to its end."""
_LONGEST: Final = 200
"""The characters a question may have (`searchText` in the contract)."""
_SENTENCE: Final = range(20, 41)
_SENTENCES: Final = 20
_LONGER_MS: Final = 1500.0
DEFINITIONS: Final = {
    'definitions of 6 and 7 words': (range(6, 8), check_a8.LIMIT_MS),
    'definitions of 8 to 19 words': (range(8, 20), _LONGER_MS),
    'definitions of 20 to 40 words': (_SENTENCE, _LONGER_MS),
}
"""The sorts of definitions that four people ask, each with its limit: with 8 words the owner's goal of 1 s was missed
(D44)."""
_EACH: Final = 100
"""The questions of each sort that four people ask."""
_PAUSE: Final = (3.0, 10.0)
"""The shortest and the longest time in seconds a person takes before the next question."""
_BESIDE_THE_ITEM: Final = frozenset({'type', 'childCount', 'found', 'matched', 'text'})

type Texts = dict[str, list[tuple[str, str]]]
"""Each concept's searched texts, as (property, text), in the file's order; none for a concept without."""


def texts_of(concepts: Iterable[dict[str, Any]]) -> Texts:
    return {
        concept['code']: [(one['code'], one['value']) for one in concept['annotations'] if one['code'] in TEXTS]
        for concept in concepts
    }


class Check(check_a8.Check):
    """The requests of one run of S1 and their failures. The check of the filters (`check_s1_filters`) asks through this
    too."""

    floors: Mapping[str, tuple[int, int]] = FLOORS

    def __init__(self, base_url: str, release: str, state: check_a8.State, texts: Texts) -> None:
        super().__init__(base_url, release, state)
        self.texts: Final = texts
        self.offered: int = min(OFFERED, sum(bool(some) for some in texts.values()))
        self.named: dict[str, Any] = {}
        """The model and ranking of the first answer."""
        self.answers: Final[dict[str, Any]] = {}
        """The first answer to each question."""

    @override
    def path(self, text: str) -> str:
        asked = f'q={quote(text, safe="")}&types=concept&mode=hybrid'
        return f'/semantic/search?{asked}&terminology={self.root}'

    def _fail(self, failure: str) -> None:
        if failure not in self.failures:  # a timed question is asked many times
            self.failures.append(failure)

    def _computed_by(self, text: str, body: dict[str, Any]) -> None:
        named = {key: body.get(key) for key in ('model', 'ranking')}
        self.named = self.named or named
        if named != self.named:
            self._fail(f'{text!r}: model and ranking {named}, the first answer named {self.named}')

    @override
    def answered(self, text: str, status: int, body: Any) -> None:
        """What every answer to a question's first page must be: the same each time, by the same model."""
        if status != http.HTTPStatus.OK:
            return
        self._computed_by(text, body)
        if self.answers.setdefault(text, body) != body:
            self._fail(f'{text!r}: asked again, another answer')

    @override
    def first(self, text: str) -> list[str]:
        status, body, _ = self.client.get(self.path(text))
        if status != http.HTTPStatus.OK:
            self.failures.append(f'{text!r}: HTTP {status}')
            return []
        self.answered(text, status, body)
        self.failures.extend(f'{text!r}: {failure}' for failure in self._page_failures(body, text))
        return [hit['code'] for hit in body['hits']]

    def _page_failures(self, body: dict[str, Any], text: str) -> list[str]:
        failures: list[str] = []
        hits = body['hits']
        if body['offered'] != self.offered:
            failures.append(f'offered {body["offered"]}, expected {self.offered}')
        if len(hits) != min(check_a8.PAGE, self.offered):
            failures.append(f'the first page holds {len(hits)} hits, {self.offered} can be offered')
        if len({hit['code'] for hit in hits}) != len(hits):
            failures.append('a concept is served twice on the first page')
        asked = check_a8.words_of(text)
        for hit in hits:
            failures.extend(self._hit_failures(hit, asked))
        return failures

    def _hit_failures(self, hit: dict[str, Any], asked: set[str]) -> list[str]:
        """Failures of one hit of a question of the words `asked`."""
        code = hit['code']
        if code not in self.state.items:
            return [f'{code} is no concept of the state']
        failures: list[str] = []
        item = {key: value for key, value in hit.items() if key not in _BESIDE_THE_ITEM}
        if item != self.state.items[code]:
            failures.append(f'the item of {code} is {item}, expected {self.state.items[code]}')
        children = self.state.children.get(code, 0)
        for member, expected in (('type', 'concept'), ('childCount', children)):
            if hit.get(member) != expected:
                failures.append(f'{code}: {member} {hit.get(member)}, expected {expected}')
        return failures + self._match_failures(hit, asked)

    def _match_failures(self, hit: dict[str, Any], asked: set[str]) -> list[str]:
        """Failures in what brought a hit of the state here."""
        code = hit['code']
        texts = self.texts[code]
        failures: list[str] = []
        if (hit.get('matched'), hit.get('text')) not in texts:
            failures.append(f'{code}: {hit.get("text")!r} is no {hit.get("matched")} text of it')
        held = any(check_a8.words_of(text) & asked for _, text in texts)
        found = 'words-and-meaning' if held else 'meaning'
        if hit.get('found') != found:
            failures.append(f'{code}: found {hit.get("found")}, expected {found}')
        return failures

    def start(self, text: str) -> dict[str, Any]:
        """The first question after the start: timed and reported, not judged."""
        status, _, seconds = self.client.get(self.path(text))
        return {'q': text, 'status': status, 'ms': round(seconds * 1000, 1)}

    @override
    def walks(self, questions: dict[str, list[tuple[str, str]]]) -> list[dict[str, Any]]:
        texts = [questions[kind][0][1] for kind in _WALKED if questions[kind]]
        if len(texts) < len(_WALKED):
            self.failures.append(f'walks: {len(texts)} kinds have a question, {len(_WALKED)} are walked')
        return [self._walked(text) for text in texts]

    def _walked(self, text: str) -> dict[str, Any]:
        """Every page of one question's list, by `next`."""
        name = f'walk of {text!r}'
        needed = max(1, math.ceil(self.offered / check_a8.PAGE))
        pages: list[dict[str, Any]] = []
        path: str | None = self.path(text)
        while path is not None:
            if len(pages) >= needed:
                self.failures.append(f'{name}: next goes on past the {needed} pages of {self.offered} offered')
                break
            status, body, _ = self.client.get(path)
            if status != http.HTTPStatus.OK:
                self.failures.append(f'{name}: HTTP {status} for {path}')
                break
            if pages:
                self._computed_by(text, body)
            else:
                self.answered(text, status, body)
            pages.append(body)
            path = body['next']
        else:
            self.failures.extend(f'{name}: {failure}' for failure in self.walk_failures(pages))
        served = [hit['code'] for page in pages for hit in page['hits']]
        offered = pages[0]['offered'] if pages else None
        return {'q': text, 'offered': offered, 'pages': len(pages), 'served': len(served)}

    @override
    def _judged(
        self, name: str, answers: list[tuple[str, int, float]], limit_ms: float = check_a8.LIMIT_MS
    ) -> dict[str, Any]:
        """What A8 judges is asked without a pause, which the goal does not speak of: reported only."""
        return self._timed(name, answers, limit_ms)

    def people(self, sorts: dict[str, tuple[list[str], float]]) -> dict[str, Any]:
        """The part that is judged: the questions of every sort, mixed, as four people ask them, so that a short one is
        also asked while a long one is being answered; each sort by its own limit."""
        mixed = [text for some, _ in sorts.values() for text in some]
        random.Random(check_a8.SEED).shuffle(mixed)  # noqa: S311 - an order, no secret
        answers = self._with_pauses(mixed)
        speed: dict[str, Any] = {}
        for sort, (some, limit_ms) in sorts.items():
            name = f'{sort}, four people with pauses'
            if not some:
                self.failures.append(f'{name}: no question')
            own = [answer for answer in answers if answer[0] in some]
            speed[name] = {**super()._judged(name, own, limit_ms), 'limit_ms': limit_ms}
        return speed

    def _with_pauses(self, asked: list[str]) -> list[tuple[str, int, float]]:
        left = iter(asked)

        def person(number: int) -> list[tuple[str, int, float]]:
            draw = random.Random(f'{check_a8.SEED} {number}')  # noqa: S311 - a length of time, nothing secret
            client = Client(self.base_url)
            answers: list[tuple[str, int, float]] = []
            for text in left:
                sleep(draw.uniform(*_PAUSE))
                client.connection.close()  # the server has closed it by now; the request opens it again
                answers += self._ask(client, [text])
            client.connection.close()
            return answers

        with ThreadPoolExecutor(check_a8.AT_ONCE) as pool:
            return [answer for some in pool.map(person, range(check_a8.AT_ONCE)) for answer in some]

    def sentences(self, asked: list[str]) -> dict[str, Any]:
        ways = (('one client', self._alone), ('four at once', self._at_once))
        return {f'sentences, {way}': self._timed(f'sentences, {way}', ask(asked)) for way, ask in ways}

    def walk_failures(self, pages: list[dict[str, Any]]) -> list[str]:
        """Failures of a list walked to its end."""
        failures = [
            f'offered {page["offered"]} on page {number}, expected {self.offered}'
            for number, page in enumerate(pages, 1)
            if page['offered'] != self.offered
        ]
        served = [hit['code'] for page in pages for hit in page['hits']]
        if len(served) != len(set(served)):
            failures.append('a concept is served twice')
        if len(served) != self.offered:
            failures.append(f'{len(served)} served, {self.offered} offered')
        return failures


def definitions_of(texts: Texts, words: range, most: int) -> list[str]:
    """Up to `most` definitions of so many words that fit into the 200 characters a question may have."""
    fit = sorted(
        text
        for some in texts.values()
        for kind, text in some
        if kind == 'P97' and len(text) <= _LONGEST and len(text.split()) in words
    )
    return random.Random(check_a8.SEED).sample(fit, min(most, len(fit)))  # noqa: S311 - a sample, no secret


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the questions
    state_dir = cast('Path', options.state_dir)
    manifest = json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))
    state = check_a8.State(state_dir)
    texts = texts_of(check_a8.lines_of(state_dir / 'concepts.jsonl'))
    questions = check_a8.questions_of(state)
    release = f'{manifest["terminology"]}@{manifest["version"]}'
    check = Check(cast('str', options.base_url), release, state, texts)
    try:
        drawn = [text for some in questions.values() for _, text in some]
        first_after_start = check.start(drawn[0]) if drawn else None
        kinds = {kind: check.kind(kind, some) for kind, some in questions.items()}
        walks = check.walks(questions)
        before = os.getloadavg()
        longer = [text for _, text in questions[check_a8.THREE]]
        speed: dict[str, Any] = {}
        if not options.untimed:
            definitions = {
                sort: (definitions_of(texts, words, _EACH), limit_ms) for sort, (words, limit_ms) in DEFINITIONS.items()
            }
            speed |= check.people({'three words of a name': (longer[:_EACH], check_a8.LIMIT_MS), **definitions})
            speed |= check.speed(longer, state.common_texts(), options.passes)
            speed |= check.sentences(definitions_of(texts, _SENTENCE, _SENTENCES) * options.passes)
    finally:
        check.client.connection.close()
    return {
        **report_head(manifest, options, (start, before, os.getloadavg()), check_a8.LIMIT_MS),
        'model': check.named.get('model'),
        'ranking': check.named.get('ranking'),
        'first_after_start': first_after_start,
        'kinds': kinds,
        'walks': walks,
        'speed': speed,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("S1's check of the search by words and by meaning through HTTP (#42).", argv, run, second=None)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
