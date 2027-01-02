# pyright: reportAny=false, reportExplicitAny=false
"""A8's check (#42): how well the search route finds a concept by its names, through HTTP on a loaded state with its
index, whether its answers hold what the state's files hold, and its speed. The rule was fixed before the first run
(https://github.com/hniedner/oncospec/issues/42#issuecomment-8198940801). A later comment there corrects one thing: the
first run drew the plurals otherwise than the trial that gave their floors, and failed. No floor or limit was changed.

Usage: python -m scripts.check_a8 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]

Against `oncospec serve` at `--base-url`, serving the state `<state-dir>`'s manifest names, read pinned. The script
reads `concepts.jsonl`, `names.jsonl` and `parents.jsonl` itself; it compares with no code of the builder or service.

Asked: questions drawn from the concepts in use (all but those of status `Retired_Concept` and C28428, NCIt's own
`Retired Concept`), taken by code and shuffled with the seed 20261229. 200 of each kind, 145 of plurals:
its preferred name; another of its names (two words or more); a short form in capitals (3 to 6 characters); three of
the name's words of more than three letters, in any order (a name with four such words); the same, the last word only
begun (4 letters); the same, one word misspelled (two letters of the longest swapped); the plural of those of the 200
preferred names whose last word has four letters or more, letters alone, and does not end in s (-ies after a consonant
and y, -es after x, ch and sh, else -s). Six further texts are asked and reported without a floor (`REPORTED`). The
first page of each is read; the wanted concept is first, among the first ten, or neither. Two kinds are easier than
their names say, as in the trial their floors come from. In 26.09d 26 of the 200 last words "only begun" have four
letters and so stand whole, and 20 of the 200 other names differ from the preferred name only in case. Three questions
are walked to their end by `next`: those with the most hits among those with more than one page and at most 1,000
hits, ties in the order drawn.

A failure is:
- a kind with fewer questions than the rule asks, or with fewer concepts wanted first, or among the first ten, than its
  floor (`FLOORS`, percent of its questions);
- an answer that is not 200;
- a first page that does not hold the first 20 of its `total`, or serves a concept twice;
- a hit whose code is no concept of the state, whose item is not A4's as the files give it (`code`, `name`, `status`,
  `semanticTypes`, `deprecated`, `stage`), whose `childCount` is not the number of its children in `parents.jsonl`, or
  whose `matched` kind has no name with a word of the question (NFKD without combining marks, case folded, runs of
  letters and digits);
- a walk that serves a concept twice, does not serve its total, changes its total, serves other concepts than those with
  a word of the question in a name, or whose `next` goes on past the pages its total needs; fewer than three questions
  to walk (of the other questions only the first page is read, so their totals are not held against the files);
- with `match=all`, asked of the texts with a sign (`SIGNED`) and of the three-word questions: an answer that is not
  200; a first page that fails as above, where the `matched` kind must have a name with every word of the question; a
  `total` that is not the number of concepts with a name that holds every word; the texts with a sign walked to their
  end, where a walk fails as above, its concepts being those with a name that holds every word. Their speed is
  reported, never judged;
- unless `--untimed`, fewer than 95 of 100 answers within 1 s (D21), judged apart for the three-word questions and for
  20 texts of very common words (the 1 to 20 words that stand in the most names, joined), each asked `--passes` times
  by one client, and again over four connections at once, after each was asked once. A 503 counts as not answered
  within 1 s (the service searches only so many texts at once: D41); another status that is not 200, or a connection the
  server drops, is a failure by itself.

The report gives the machine with its load averages; the state, the passes, whether timed and the limit; `kinds`, each
with `n`, `first` and `in_ten` (counts), their percents and floors; `reported`, each text with the code wanted, its
`place` on the first page (from 1; none where not on it) and the `total`; `walks`, each with `q`, `total`, `pages` and
`served`; `speed` (empty if untimed), each part with the timed summary in milliseconds, `within` 1 s and `refused`
(503); `all_words`, with the number of `texts` asked with `match=all`, how many found `nothing`, the `walks` of those
with a sign and the `speed` (one client, each text once; empty if untimed); and every `failures`. Exit 1 if there is a
failure.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import cached_property
import http
import json
import math
import os
import random
import re
import sys
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
import unicodedata
from urllib.parse import quote

from scripts.check_a4 import Client
from scripts.check_a4 import command
from scripts.check_a4 import report_head
from scripts.check_a4 import timed_summary
from scripts.release_reader import stage

if TYPE_CHECKING:
    import argparse
    from collections.abc import Iterable
    from collections.abc import Iterator
    from collections.abc import Mapping
    from collections.abc import Sequence
    from pathlib import Path

SEED: Final = 20261229
SAMPLE: int = 200
"""The questions of each kind, but plurals."""
PLURALS: int = 145
LIMIT_MS: Final = 1000.0
_WITHIN: Final = 95
"""Of 100 answers, those that must take at most `LIMIT_MS`."""
AT_ONCE: Final = 4
_COMMON: Final = 20
PAGE: Final = 20
"""The hits of a page."""
_TEN: Final = 10
WALKS: Final = 3
WALK_MOST: Final = 1000
_RETIRED_ROOT: Final = 'C28428'

NAME: Final = 'its preferred name'
_OTHER: Final = 'another of its names'
_SHORT: Final = 'a short form in capitals'
THREE: Final = 'three words of the name, any order'
_BEGUN: Final = 'the same, last word only begun'
MISSPELT: Final = 'the same, one word misspelled'
_PLURAL: Final = 'a preferred name in the plural'
FLOORS: Final = {
    NAME: (95, 97),
    _OTHER: (93, 97),
    _SHORT: (72, 97),
    THREE: (35, 76),
    _BEGUN: (10, 50),
    MISSPELT: (7, 47),
    _PLURAL: (56, 81),
}
"""Per kind, the percent of its questions whose concept must be first, and among the first ten."""
REPORTED: Final = (
    ('malignant neoplasms', 'C9305'),
    ('sarcomas', 'C9118'),
    ('ewings sarcoma', 'C4817'),
    ('leukaemia', 'C3161'),
    ('cancer of the lung', 'C7377'),
    ('ewing sarcoma', 'C4817'),
)

SIGNED: Final = ('IL-2', 'IL-2 receptor', '5-FU', 'HER2/neu', 'CD8+ T-cell', 'non-small cell lung cancer')
"""Texts whose signs separate words, asked with `match=all`."""

type _Names = dict[str, list[dict[str, Any]]]
"""Each concept's rows of `names.jsonl`, in their order."""
type _Questions = dict[str, list[tuple[str, str]]]
"""Per kind, the questions: the code wanted and the text."""


def words_of(text: str) -> set[str]:
    unmarked = ''.join(char for char in unicodedata.normalize('NFKD', text) if not unicodedata.combining(char))
    return set(re.findall(r'[^\W_]+', unmarked.casefold()))


def lines_of(path: Path) -> Iterator[dict[str, Any]]:
    with path.open(encoding='utf-8') as lines:
        for line in lines:
            yield json.loads(line)


def _item(concept: dict[str, Any]) -> dict[str, Any]:
    """A4's item of a concept, without `childCount`."""
    values: dict[str, list[str]] = {}
    for annotation in concept['annotations']:
        values.setdefault(annotation['code'], []).append(annotation['value'])
    deprecated = 'owl:deprecated' in values
    return {
        'code': concept['code'],
        **({'name': values['P108'][0]} if 'P108' in values else {}),
        **({'status': values['P310']} if 'P310' in values else {}),
        **({'semanticTypes': values['P106']} if 'P106' in values else {}),
        **({'deprecated': True} if deprecated else {}),
        'stage': stage(values.get('P310', []), deprecated=deprecated),
    }


class State:
    """What the state's files hold of its concepts."""

    def __init__(self, state_dir: Path) -> None:
        self.items: Final = {row['code']: _item(row) for row in lines_of(state_dir / 'concepts.jsonl')}
        self.names: Final[_Names] = {}
        for row in lines_of(state_dir / 'names.jsonl'):
            self.names.setdefault(row['code'], []).append(row)
        below: dict[str, set[str]] = {}
        for row in lines_of(state_dir / 'parents.jsonl'):
            below.setdefault(row['parent'], set()).add(row['code'])
        self.children: Final = {code: len(codes) for code, codes in below.items()}

    def in_use(self) -> list[str]:
        """The codes with a name that are not retired, in the order of their text."""
        return sorted(
            code
            for code in self.names
            if code != _RETIRED_ROOT and 'Retired_Concept' not in self.items[code].get('status', ())
        )

    def having(self, asked: set[str]) -> set[str]:
        """The concepts with one of the words `asked` in a name."""
        return {code for word in asked for code in self._by_word.get(word, ())}

    def having_all(self, asked: set[str]) -> set[str]:
        """The concepts with one name that holds every word of `asked`."""
        return {code for code in self.having(asked) if any(asked <= words_of(row['text']) for row in self.names[code])}

    @cached_property
    def _by_word(self) -> dict[str, set[str]]:
        """The concepts of each word of a name."""
        found: dict[str, set[str]] = {}
        for code, rows in self.names.items():
            for word in {word for row in rows for word in words_of(row['text'])}:
                found.setdefault(word, set()).add(code)
        return found

    def common_texts(self) -> list[str]:
        """The 1 to 20 words that stand in the most names, joined; equals in the order of the words."""
        counts = Counter(word for rows in self.names.values() for row in rows for word in set(row['words']))
        most = sorted(counts, key=lambda word: (-counts[word], word))[:_COMMON]
        return [' '.join(most[:size]) for size in range(1, len(most) + 1)]


def _add(questions: _Questions, kind: str, code: str, text: str) -> None:
    if len(questions[kind]) < SAMPLE:
        questions[kind].append((code, text))


def _draw_names(questions: _Questions, draw: random.Random, code: str, preferred: str, rows: list[Any]) -> None:
    """The questions that are one of the concept's names."""
    synonyms = [row for row in rows if row['kind'] == 'P90' and row['text'] != preferred]
    longer = [row['text'] for row in synonyms if len(row['words']) > 1]
    short = [row['text'] for row in synonyms if row['text'].isupper() and 3 <= len(row['text']) <= 6]  # noqa: PLR2004
    _add(questions, NAME, code, preferred)
    if longer:
        _add(questions, _OTHER, code, draw.choice(longer))
    if short:
        _add(questions, _SHORT, code, draw.choice(short))


def _draw_words(questions: _Questions, draw: random.Random, code: str, words: list[str]) -> None:
    """The questions that are three words of the preferred name, in the order drawn."""
    distinct = [word for word in dict.fromkeys(words) if len(word) > 3]  # noqa: PLR2004
    if len(distinct) < 4:  # noqa: PLR2004
        return
    some = draw.sample(distinct, 3)
    _add(questions, THREE, code, ' '.join(some))
    _add(questions, _BEGUN, code, ' '.join([*some[:2], some[-1][:4]]))
    longest = max(some, key=len)
    at = draw.randrange(1, len(longest) - 2)
    swapped = longest[:at] + longest[at + 1] + longest[at] + longest[at + 2 :]
    if swapped != longest:
        _add(questions, MISSPELT, code, ' '.join(swapped if word == longest else word for word in some))


def _plural(name: str) -> str | None:
    """`name` with its last word in the plural, where the rule makes one."""
    last = name.rsplit(maxsplit=1)[-1].lower()
    if len(last) < 4 or not last.isalpha() or last.endswith('s'):  # noqa: PLR2004
        return None
    if last.endswith('y') and last[-2] not in 'aeiou':
        return f'{name.rstrip()[:-1]}ies'
    return f'{name.rstrip()}{"es" if last.endswith(("x", "ch", "sh")) else "s"}'


def questions_of(state: State) -> _Questions:
    """The questions, drawn by the rule."""
    draw = random.Random(SEED)  # noqa: S311 - a fixed order, no secret
    codes = state.in_use()
    draw.shuffle(codes)
    questions: _Questions = {kind: [] for kind in FLOORS}
    for code in codes:
        rows = state.names[code]
        preferred = next((row for row in rows if row['kind'] == 'P108'), None)
        if preferred is None:
            continue
        _draw_names(questions, draw, code, preferred['text'], rows)
        _draw_words(questions, draw, code, preferred['words'])
    plurals = [(code, plural) for code, name in questions[NAME] if (plural := _plural(name)) is not None]
    questions[_PLURAL] = plurals[:PLURALS]
    return questions


def _hit_failures(state: State, hit: dict[str, Any], asked: set[str], *, every: bool) -> list[str]:
    """Failures of one hit of a question of the words `asked`, of which a name must hold `every` one, or some."""
    code = hit['code']
    if code not in state.items:
        return [f'{code} is no concept of the state']
    failures: list[str] = []
    item = {key: value for key, value in hit.items() if key not in {'childCount', 'matched'}}
    if item != state.items[code]:
        failures.append(f'the item of {code} is {item}, expected {state.items[code]}')
    children = state.children.get(code, 0)
    if hit.get('childCount') != children:
        failures.append(f'{code}: childCount {hit.get("childCount")}, expected {children}')
    named = (row['text'] for row in state.names.get(code, ()) if row['kind'] == hit.get('matched'))
    if not any(asked <= words_of(name) if every else words_of(name) & asked for name in named):
        word = 'every word' if every else 'a word'
        failures.append(f'{code}: no {hit.get("matched")} name of it has {word} of the question')
    return failures


def _page_failures(state: State, body: dict[str, Any], text: str, *, every: bool) -> list[str]:
    """Failures of the first page of the question `text`."""
    failures: list[str] = []
    hits = body['hits']
    if len(hits) != min(PAGE, body['total']):
        failures.append(f'the first page holds {len(hits)} hits, total {body["total"]}')
    if len({hit['code'] for hit in hits}) != len(hits):
        failures.append('a concept is served twice on the first page')
    asked = words_of(text)
    for hit in hits:
        failures.extend(_hit_failures(state, hit, asked, every=every))
    return [f'{text!r}: {failure}' for failure in failures]


def walk_failures(pages: list[dict[str, Any]], expected: set[str]) -> list[str]:
    """Failures of a walked list in its total and in what it serves; `expected`, the concepts it should."""
    total = pages[0]['total']
    failures = [
        f'total {page["total"]} on page {number}, {total} on page 1'
        for number, page in enumerate(pages, 1)
        if page['total'] != total
    ]
    served = [hit['code'] for page in pages for hit in page['hits']]
    if len(served) != len(set(served)):
        failures.append('a concept is served twice')
    if len(served) != total:
        failures.append(f'{len(served)} served, total {total}')
    for codes, what in (
        (expected - set(served), 'concepts not served that the files give'),
        (set(served) - expected, 'served that the files do not give'),
    ):
        if codes:
            failures.append(f'{len(codes)} {what}, among them {", ".join(sorted(codes)[:3])}')
    return failures


def figures(text: str, pages: list[dict[str, Any]]) -> dict[str, Any]:
    """What the report gives of a walk."""
    return {
        'q': text,
        'total': pages[0]['total'] if pages else None,
        'pages': len(pages),
        'served': sum(len(page['hits']) for page in pages),
    }


class Check:
    """The requests of one run and their failures. S1's check (`check_s1`) asks, judges and times through this too: it
    says itself what `path` a question has, what `first` holds a first page to, what a timed answer must be, and its
    `floors`."""

    floors: Mapping[str, tuple[int, int]] = FLOORS
    match: str = 'any'
    """The `match` asked."""

    def __init__(self, base_url: str, root: str, state: State) -> None:
        self.base_url: Final = base_url
        self.client: Final = Client(base_url)
        self.root: Final = root
        self.state: Final = state
        self.failures: Final[list[str]] = []
        self.totals: Final[dict[str, int]] = {}
        """The total of each question answered, in the order asked."""

    def path(self, text: str) -> str:
        return f'{self.root}/concepts:search?q={quote(text, safe="")}&match={self.match}'

    def first(self, text: str) -> list[str]:
        """The codes of the first page of the question `text`, compared with the state."""
        status, body, _ = self.client.get(self.path(text))
        if status != http.HTTPStatus.OK:
            self.failures.append(f'{text!r}: HTTP {status}')
            return []
        self.totals[text] = body['total']
        self.failures.extend(_page_failures(self.state, body, text, every=self.match == 'all'))
        return [hit['code'] for hit in body['hits']]

    def kind(self, kind: str, questions: list[tuple[str, str]]) -> dict[str, Any]:
        """One kind's places, held to its floors."""
        asked = PLURALS if kind == _PLURAL else SAMPLE
        if len(questions) < asked:
            self.failures.append(f'{kind}: {len(questions)} questions, the rule asks {asked}')
        first = in_ten = 0
        for code, text in questions:
            codes = self.first(text)
            first += codes[:1] == [code]
            in_ten += code in codes[:_TEN]
        entry: dict[str, Any] = {'n': len(questions), 'first': first, 'in_ten': in_ten}
        for name, count, floor in zip(('first', 'in_ten'), (first, in_ten), self.floors[kind], strict=True):
            percent = round(100 * count / len(questions), 1) if questions else 0.0
            entry.update({f'{name}_percent': percent, f'floor_{name}_percent': floor})
            if count * 100 < floor * len(questions):
                self.failures.append(f'{kind}: {name} {count} of {len(questions)}, under the floor of {floor} %')
        return entry

    def reported(self, text: str, code: str) -> dict[str, Any]:
        codes = self.first(text)
        place = codes.index(code) + 1 if code in codes else None
        return {'q': text, 'code': code, 'place': place, 'total': self.totals.get(text)}

    def with_all(self, text: str, passing: set[str] | None = None) -> None:
        """The first page and the total of `text` with `match=all`, of the concepts `passing` a filter where given."""
        before = len(self.failures)
        _ = self.totals.pop(text, None)  # an answer that is not 200 leaves none
        self.match = 'all'
        try:
            _ = self.first(text)
        finally:
            self.match = 'any'
        expected = self.state.having_all(words_of(text))
        count = len(expected if passing is None else expected & passing)
        if text in self.totals and self.totals[text] != count:
            self.failures.append(f'{text!r}: total {self.totals[text]}, the files give {count}')
        self.failures[before:] = [f'all words: {failure}' for failure in self.failures[before:]]

    def all_words(self, texts: list[str], *, timed: bool) -> dict[str, Any]:
        """The texts asked with `match=all`, those with a sign walked whole, and then, where `timed`, all once more by
        one client for their times."""
        nothing = 0
        for text in texts:
            self.with_all(text)
            nothing += self.totals.get(text) == 0
        before = len(self.failures)
        self.match = 'all'
        try:
            walks = [self._walk(text) for text in SIGNED]
            self.failures[before:] = [f'all words: {failure}' for failure in self.failures[before:]]
            speed = self._timed('all words, one client', self._alone(texts)) if timed else {}
        finally:
            self.match = 'any'
        return {'texts': len(texts), 'nothing': nothing, 'walks': walks, 'speed': speed}

    def walks(self, questions: _Questions) -> list[dict[str, Any]]:
        drawn = dict.fromkeys(text for some in questions.values() for _, text in some)
        long = [text for text in drawn if PAGE < self.totals.get(text, 0) <= WALK_MOST]
        if len(long) < WALKS:
            self.failures.append(f'walks: {len(long)} questions have a list of more than one page, {WALKS} are walked')
        return [self._walk(text) for text in sorted(long, key=lambda text: -self.totals[text])[:WALKS]]

    def _walk(self, text: str) -> dict[str, Any]:
        """Every page of one question's list, held to the files."""
        name = f'walk of {text!r}'
        pages, ended = self.pages(name, text)
        if ended:
            concepts = self.state.having_all if self.match == 'all' else self.state.having
            expected = concepts(words_of(text))
            self.failures.extend(f'{name}: {failure}' for failure in walk_failures(pages, expected))
        return figures(text, pages)

    def pages(self, name: str, text: str) -> tuple[list[dict[str, Any]], bool]:
        """The pages of one question's list, by `next`, and whether they came to an end; `name` names it in a
        failure."""
        pages: list[dict[str, Any]] = []
        path: str | None = self.path(text)
        needed = 1
        while path is not None:
            if len(pages) >= needed:
                self.failures.append(f'{name}: next goes on past the {needed} pages of its total')
                return pages, False
            status, body, _ = self.client.get(path)
            if status != http.HTTPStatus.OK:
                self.failures.append(f'{name}: HTTP {status} for {path}')
                return pages, False
            pages.append(body)
            needed = max(1, math.ceil(pages[0]['total'] / PAGE))
            path = body['next']
        return pages, True

    def _ask(self, client: Client, texts: Iterable[str]) -> list[tuple[str, int, float]]:
        answers: list[tuple[str, int, float]] = []
        for text in texts:
            dropped = client.dropped
            status, body, seconds = client.get(self.path(text))
            self.answered(text, status, body)
            answers.append((text, status, seconds))
            if client.dropped > dropped:  # asked again, and timed from there
                self.failures.append(f'{text!r}: the server dropped the connection')
        return answers

    def answered(self, text: str, status: int, body: Any) -> None:  # noqa: ANN401 - an answer's JSON
        """A timed answer: only its status and time are judged here."""
        del text, status, body

    def _alone(self, texts: list[str]) -> list[tuple[str, int, float]]:
        """The texts asked by one client, on a new connection: the server closes one that lay idle for 5 s, as this
        client's does while four others ask."""
        self.client.connection.close()  # the first request opens it again
        return self._ask(self.client, texts)

    def _at_once(self, texts: list[str]) -> list[tuple[str, int, float]]:
        """The texts asked by four clients at the same time, each on a connection of its own; each takes the next one
        left, so that four ask until the end."""
        clients = [Client(self.base_url) for _ in range(AT_ONCE)]
        left = iter(texts)
        try:
            with ThreadPoolExecutor(AT_ONCE) as pool:
                return [answer for some in pool.map(self._ask, clients, [left] * AT_ONCE) for answer in some]
        finally:
            for client in clients:
                client.connection.close()

    def _timed(self, name: str, answers: list[tuple[str, int, float]], limit_ms: float = LIMIT_MS) -> dict[str, Any]:
        refused = sum(status == http.HTTPStatus.SERVICE_UNAVAILABLE for _, status, _ in answers)
        self.failures.extend(
            f'{name}: {text!r}: HTTP {status}'
            for text, status, _ in answers
            if status not in {http.HTTPStatus.OK, http.HTTPStatus.SERVICE_UNAVAILABLE}
        )
        within = sum(status == http.HTTPStatus.OK and seconds * 1000 <= limit_ms for _, status, seconds in answers)
        times = [seconds for _, _, seconds in answers]
        return {**timed_summary(times), 'within': within, 'refused': refused}

    def _judged(self, name: str, answers: list[tuple[str, int, float]], limit_ms: float = LIMIT_MS) -> dict[str, Any]:
        part = self._timed(name, answers, limit_ms)
        if part['within'] * 100 < _WITHIN * len(answers):
            within = f'{part["within"]} of {len(answers)} answered within {limit_ms / 1000:g} s'
            self.failures.append(f'{name}: {within}, under {_WITHIN} of 100')
        return part

    def speed(self, questions: list[str], common: list[str], passes: int) -> dict[str, Any]:
        """The timed parts. The questions were asked before; the common texts are warmed up and compared here."""
        for text in common:
            _ = self.first(text)
        texts = {'longer questions': questions, 'very common words': common}
        ways = (('one client', self._alone), ('four at once', self._at_once))
        return {
            f'{name}, {way}': self._judged(f'{name}, {way}', ask(some * passes))
            for name, some in texts.items()
            for way, ask in ways
        }


def manifest_of(state_dir: Path) -> dict[str, Any]:
    return json.loads((state_dir / 'manifest.json').read_text(encoding='utf-8'))


def root_of(manifest: dict[str, Any]) -> str:
    return f'/terminology/{manifest["terminology"]}@{manifest["version"]}'


def run(options: argparse.Namespace) -> dict[str, Any]:
    start = os.getloadavg()  # before this script's own work: reading the files, the questions
    state_dir = cast('Path', options.state_dir)
    manifest = manifest_of(state_dir)
    state = State(state_dir)
    questions = questions_of(state)
    check = Check(cast('str', options.base_url), root_of(manifest), state)
    try:
        kinds = {kind: check.kind(kind, some) for kind, some in questions.items()}
        reported = [check.reported(text, code) for text, code in REPORTED]
        walks = check.walks(questions)
        before = os.getloadavg()
        longer = [text for _, text in questions[THREE]]
        speed = {} if options.untimed else check.speed(longer, state.common_texts(), options.passes)
        all_words = check.all_words([*SIGNED, *longer], timed=not options.untimed)
    finally:
        check.client.connection.close()
    return {
        **report_head(manifest, options, (start, before, os.getloadavg()), LIMIT_MS),
        'kinds': kinds,
        'reported': reported,
        'walks': walks,
        'speed': speed,
        'all_words': all_words,
        'failures': check.failures,
    }


def main(argv: Sequence[str]) -> int:
    return command("A8's check of the search route through HTTP (#42).", argv, run, second=None)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
