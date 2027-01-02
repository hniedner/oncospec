# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_a8 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]` (#42): how well the
search route finds a concept by its names, whether its answers hold what the state's files hold, and its speed.

The state is written here: `CONCEPTS` concepts in use, each with a preferred name, a synonym and a short form of words
no other concept has (but `thing`, which all share), Ewing Sarcoma, and ten retired concepts that hold the names of all
of them, so that every question has other hits to put before the one wanted. The service is a fake that finds by any
word, served on a port behind `check_support.Front`, whose `change` plants each fault. Times are given by the test for
each request, by its text and whether it was asked alone or beside others.

The draw takes `FEW` questions of each kind here, so a run is short; one test draws the rule's 200 and 145. The floors'
counts are stated by hand. Not seen: the real service, index and release (that run is recorded by hand), and real
durations.
"""

from collections import Counter
from dataclasses import dataclass
import json
import random
import re
import socket
import threading
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from urllib.parse import parse_qs
from urllib.parse import unquote_plus

import pytest
from starlette.responses import JSONResponse

from scripts import check_a4
from scripts import check_a8
from tests.check_support import Front
from tests.service_support import serving

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from starlette.types import Receive
    from starlette.types import Scope
    from starlette.types import Send

type Body = dict[str, Any]

ROOT: Final = '/terminology/ncit@26.09d'
CONCEPTS: Final = 60
"""Enough for the draws of `FEW`; the test of the rule's counts writes `ALL`."""
ALL: Final = 230
FEW: Final = 20
EWING: Final = 'C4817'
DECOYS: Final = ('C28428', *(f'C{number}' for number in range(30001, 30010)))
"""Retired: C28428 by its code alone, as NCIt's own header `Retired Concept`, the others by their status."""
KINDS: Final = (
    'its preferred name',
    'another of its names',
    'a short form in capitals',
    'three words of the name, any order',
    'the same, last word only begun',
    'the same, one word misspelled',
    'a preferred name in the plural',
)


def letters(number: int) -> str:
    """Three letters for `number`, never an s among them."""
    return ''.join('abcdefghij'[int(digit)] for digit in f'{number:03d}')


def own(number: int) -> str:
    """The end of the concept's words: no two letters of it swapped give another concept's."""
    return ''.join(f'{letter}k' for letter in letters(number))


def preferred(number: int) -> str:
    return f'thing quartz{own(number)} basalt{own(number)} marble{own(number)}'


def synonym(number: int) -> str:
    return f'thing gneiss{own(number)}'


def short(number: int) -> str:
    return f'QX{letters(number).upper()}'


def split(text: str) -> set[str]:
    return set(re.findall(r'[a-z0-9]+', text.lower()))


def concept(code: str, names: list[tuple[str, str]], *more: tuple[str, str]) -> tuple[Body, list[Body]]:
    """A concept's line and the lines of its names."""
    annotations = [{'code': kind, 'value': text} for kind, text in (*names, *more)]
    rows = [{'code': code, 'kind': kind, 'text': text, 'words': text.lower().split()} for kind, text in names]
    return {'code': code, 'annotations': annotations}, rows


def state(count: int = CONCEPTS) -> list[tuple[Body, list[Body]]]:
    used = [
        concept(f'C{n}', [('P108', preferred(n)), ('P90', preferred(n)), ('P90', synonym(n)), ('P90', short(n))])
        for n in range(1, count + 1)
    ]
    types = (('P106', 'Neoplastic Process'), ('P106', 'Finding'))
    used.append(concept(EWING, [('P108', 'Ewing Sarcoma')], ('P310', 'Provisional_Concept'), *types))
    held = [('P90', row['text']) for _, rows in used for row in rows]
    for code in DECOYS:
        status = () if code == 'C28428' else (('P310', 'Retired_Concept'), ('owl:deprecated', 'true'))
        used.append(concept(code, [('P108', f'Old {code}'), *held], *status))
    return used


class Fake:
    """Search by any word over the state written: most words of the text first, then by code number, 20 a page."""

    def __init__(self) -> None:
        self.lines: dict[str, Body] = {}
        self.names: dict[str, list[Body]] = {}
        self.index: dict[str, set[str]] = {}
        self.below: dict[str, int] = {'C1': 2}

    def state(self, directory: Path, concepts: list[tuple[Body, list[Body]]]) -> None:
        self.lines = {line['code']: line for line, _ in concepts}
        self.names = {line['code']: rows for line, rows in concepts}
        self.index = {}
        for _, rows in concepts:
            for row in rows:
                for word in split(row['text']):
                    self.index.setdefault(word, set()).add(row['code'])
        parents = [{'code': code, 'parent': 'C1', 'defining': d} for code in ('C2', 'C3') for d in (False, True)]
        manifest = {'terminology': 'ncit', 'version': '26.09d'}
        _ = (directory / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')
        files = {
            'concepts': [line for line, _ in concepts],
            'names': [row for _, rows in concepts for row in rows],
            'parents': parents,
        }
        for name, lines in files.items():
            text = ''.join(f'{json.dumps(line)}\n' for line in lines)
            _ = (directory / f'{name}.jsonl').write_text(text, encoding='utf-8')

    def hit(self, code: str, asked: set[str], *, every: bool = False) -> Body:
        entries = self.lines[code]['annotations']
        values = {
            kind: [e['value'] for e in entries if e['code'] == kind]
            for kind in ('P108', 'P310', 'P106', 'owl:deprecated')
        }
        preferred_names = (row['text'] for row in self.names[code] if row['kind'] == 'P108')
        named = any(asked <= split(name) if every else split(name) & asked for name in preferred_names)
        return {
            'code': code,
            'name': values['P108'][0],
            **({'status': values['P310']} if values['P310'] else {}),
            **({'semanticTypes': values['P106']} if values['P106'] else {}),
            **({'deprecated': True} if values['owl:deprecated'] else {}),
            'stage': self.stage(code),
            'childCount': self.below.get(code, 0),
            'matched': 'P108' if named else 'P90',
        }

    def stage(self, code: str) -> str:
        held = {(entry['code'], entry['value']) for entry in self.lines[code]['annotations']}
        if {('owl:deprecated', 'true'), ('P310', 'Retired_Concept')} & held:
            return 'retired'
        return 'obsolete' if ('P310', 'Obsolete_Concept') in held else 'active'

    def filtered(self, codes: list[str], _query: dict[str, list[str]]) -> tuple[list[str], Body]:
        """The codes that pass the filters of the query, and the filters as the answer repeats them."""
        return codes, {}

    def holding(self, code: str, text: str) -> bool:
        """Whether one name of the concept holds every word of `text`."""
        return any(split(text) <= split(row['text']) for row in self.names[code])

    def found(self, text: str) -> list[str]:
        counts: dict[str, int] = {}
        for word in split(text):
            for code in self.index.get(word, ()):
                counts[code] = counts.get(code, 0) + 1
        return sorted(counts, key=lambda code: (-counts[code], int(code[1:])))

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            return
        query = parse_qs(scope['query_string'].decode())
        text, offset = query['q'][0], int(query.get('cursor', ['0'])[0])
        every = query['match'] == ['all']
        found = self.found(text)
        codes, filters = self.filtered([code for code in found if not every or self.holding(code, text)], query)
        more = offset + 20 < len(codes)
        following = f'{scope["path"]}?{scope["query_string"].decode().split("&cursor=")[0]}&cursor={offset + 20}'
        body = {
            'hits': [self.hit(code, split(text), every=every) for code in codes[offset : offset + 20]],
            'total': len(codes),
            'filters': filters,
            'next': following if more else None,
            'nextCursor': str(offset + 20) if more else None,
        }
        await JSONResponse(body)(scope, receive, send)


def text_of(url: str) -> str:
    return unquote_plus(url.split('q=')[1].split('&', maxsplit=1)[0])


def names_it(number: int, text: str) -> bool:
    """Whether a word of `text` is one of the concept `number`'s own."""
    return any(word.endswith(own(number)) or word == short(number).lower() for word in split(text))


def wanted(text: str) -> tuple[str, str]:
    """The kind of a question of this state and the code it wants."""
    number = next(n for n in range(1, ALL + 1) if names_it(n, text))
    names = {preferred(number): 0, synonym(number): 1, short(number): 2, f'{preferred(number)}s': 6}
    return KINDS[names[text] if text in names else drawn_from_words(number, text)], f'C{number}'


def drawn_from_words(number: int, text: str) -> int:
    """The kind of a question of three words of the concept's name."""
    words = text.split()
    if len(words[-1]) == 4:
        return 4
    return 3 if set(words) <= set(preferred(number).split()) else 5


@dataclass
class Run:
    directory: Path
    front: Front
    fake: Fake
    url: str
    seconds: Callable[[str, bool], float]
    """The duration of a request: its text, and whether it was asked beside others."""

    def __call__(self, *extra: str) -> tuple[int, Body]:
        """The script's exit status and its report."""
        report = self.directory / 'report.json'
        status = check_a8.main([str(self.directory), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))

    def asked(self) -> list[str]:
        return [text_of(url) for url in self.front.urls()]


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    fake = Fake()
    fake.state(tmp_path, state())
    front = Front(fake)
    front.MOST = 10_000  # pyright: ignore[reportAttributeAccessIssue] - a run here asks more than the other checks do
    monkeypatch.setattr(check_a8, 'SAMPLE', FEW)
    monkeypatch.setattr(check_a8, 'PLURALS', FEW)
    get = check_a4.Client.get

    def timed(client: check_a4.Client, path: str) -> tuple[int, Any, float]:
        status, body, _ = get(client, path)
        return status, body, run.seconds(text_of(path), threading.current_thread() is not threading.main_thread())

    monkeypatch.setattr(check_a4.Client, 'get', timed)
    with serving(front) as port:
        run = Run(tmp_path, front, fake, f'http://127.0.0.1:{port}', lambda _text, _beside: 0.002)
        yield run


def test_a_service_that_agrees_passes_and_the_report_holds_the_figures(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a service that agrees with the files, when the check draws the rule's 200 and 145 questions, then it exits
    0 and reports each kind's places, the six texts without a floor and the three walks."""
    monkeypatch.setattr(check_a8, 'SAMPLE', 200)
    monkeypatch.setattr(check_a8, 'PLURALS', 145)
    check.fake.state(check.directory, state(ALL))

    status, report = check('--untimed')

    assert (status, report['failures']) == (0, [])
    assert {name: (part['n'], part['first'], part['in_ten']) for name, part in report['kinds'].items()} == {
        name: (145, 145, 145) if name == KINDS[6] else (200, 200, 200) for name in KINDS
    }
    assert report['state'] == {'terminology': 'ncit', 'version': '26.09d'}
    assert (report['limit_ms'], report['timed'], report['speed']) == (1000, False, {})
    assert [(one['q'], one['code']) for one in report['reported']] == [
        ('malignant neoplasms', 'C9305'),
        ('sarcomas', 'C9118'),
        ('ewings sarcoma', 'C4817'),
        ('leukaemia', 'C3161'),
        ('cancer of the lung', 'C7377'),
        ('ewing sarcoma', 'C4817'),
    ]
    assert [one['place'] for one in report['reported']] == [None, None, 1, None, None, 1]
    assert [one['total'] for one in report['reported']] == [0, 0, 11, 0, 0, 11]
    assert all(url.startswith(f'{ROOT}/concepts:search?') for url in check.front.urls())
    assert [(one['total'], one['pages'], one['served']) for one in report['walks']] == [(240, 12, 240)] * 3


def test_the_questions_are_drawn_from_concepts_in_use_in_the_seeds_order(check: Run) -> None:
    """Given retired concepts in the state, when the check runs, then none is asked for, and the preferred names are
    those of the concepts in use in the order the seed 20261229 shuffles them into."""
    _ = check('--untimed')

    codes = sorted([f'C{n}' for n in range(1, CONCEPTS + 1)] + [EWING])
    random.Random(20261229).shuffle(codes)  # noqa: S311 - the rule's order, no secret
    names = [check.fake.names[code][0]['text'] for code in codes]
    assert check.asked()[:FEW] == names[:FEW]
    assert not [text for text in check.asked() if text.startswith('Old ')]


def drawn(directory: Path) -> dict[str, list[tuple[str, str]]]:
    return check_a8.questions_of(check_a8.State(directory))


def one_swap(word: str) -> set[str]:
    """`word` with two neighbouring inner letters swapped: the first and the last stay."""
    return {word[:at] + word[at + 1] + word[at] + word[at + 2 :] for at in range(1, len(word) - 2)} - {word}


def test_the_begun_and_the_misspelled_question_are_made_of_the_three_words(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given concepts in use, some of them without a preferred name, when the questions are drawn, then every other one
    is still drawn from; three words are three of its name's; "begun" is the first two and four letters of the third;
    "misspelled" is the three in their order, the longest with two neighbouring inner letters swapped."""
    monkeypatch.setattr(check_a8, 'SAMPLE', ALL)
    nameless = [concept(f'C{n}', [('P90', 'some name without preference')]) for n in range(101, 111)]
    check.fake.state(check.directory, [*state(), *nameless])

    questions = {kind: dict(some) for kind, some in drawn(check.directory).items()}

    assert set(questions[KINDS[0]]) == {EWING, *(f'C{n}' for n in range(1, CONCEPTS + 1))}
    three = {code: text.split() for code, text in questions[KINDS[3]].items()}
    assert len(three) == CONCEPTS
    for code, words in three.items():
        assert len(set(words)) == len(words) == 3
        assert set(words) <= set(preferred(int(code[1:])).split())
        assert questions[KINDS[4]][code].split() == [*words[:2], words[2][:4]]
        misspelt = questions[KINDS[5]][code].split()
        ((word, wrong),) = [(a, b) for a, b in zip(words, misspelt, strict=True) if a != b]
        assert len(word) == max(map(len, words))
        assert wrong in one_swap(word)


def test_the_seed_draws_these_words_and_this_swap(check: Run) -> None:
    """Given three concepts, when the questions are drawn, then they are these, on which the committed evidence
    depends."""
    names = {
        'C1': 'Recurrent Childhood Kidney Wilms Tumor',
        'C2': 'Malignant Pancreatic Ductal Adenocarcinoma Cell',
        'C3': 'Bone Skin Lung Neck Pain',
    }
    check.fake.state(check.directory, [concept(code, [('P108', name)]) for code, name in names.items()])

    questions = drawn(check.directory)

    assert [questions[kind] for kind in KINDS[3:6]] == [
        [('C2', 'ductal pancreatic cell'), ('C1', 'childhood recurrent kidney'), ('C3', 'pain neck bone')],
        [('C2', 'ductal pancreatic cell'), ('C1', 'childhood recurrent kidn'), ('C3', 'pain neck bone')],
        [('C2', 'ductal panceratic cell'), ('C1', 'cihldhood recurrent kidney'), ('C3', 'pian neck bone')],
    ]


def test_two_runs_ask_the_same_in_the_same_order(check: Run) -> None:
    _ = check('--untimed')
    first = check.asked()
    _ = check('--untimed')

    assert check.asked() == first * 2


def test_a_question_is_drawn_only_from_a_name_of_the_length_its_kind_asks(check: Run) -> None:
    """Given synonyms just inside and just outside the rule, when the check runs, then only those inside are asked: a
    short form of 3 to 6 capitals, another name of two words or more, and words of a name with four of more than three
    letters."""
    names = {
        'C1': ['Alpha', 'QA', 'word'],
        'C2': ['Beta', 'QBB'],
        'C3': ['Gamma', 'QCCCCC'],
        'C4': ['Delta', 'QDDDDDD'],
        'C5': ['Epsilon', 'two words'],
        'C6': ['Three Long Words Now'],
        'C7': ['Four Long Words Here'],
    }
    check.fake.state(
        check.directory,
        [concept(code, [('P108', first), *(('P90', text) for text in more)]) for code, (first, *more) in names.items()],
    )

    _ = check('--untimed')

    reported = {text for text, _ in check_a8.REPORTED}
    preferred_names = {first for first, *_ in names.values()}
    reported |= set(check_a8.SIGNED)
    others = [text for text in dict.fromkeys(check.asked()) if text not in reported | preferred_names]
    from_words = [text for text in others if split(text) & split('four long words here')]
    assert {text for text in others if text not in from_words and not text.endswith('s')} == {'QBB', 'QCCCCC'}
    assert 'two words' in others
    assert not any('now' in split(text) for text in others)
    assert [text for text in from_words if split(text) < split('four long words here') and len(text.split()) == 3]


@pytest.mark.parametrize(
    ('name', 'plural'),
    [
        ('Kidney Biopsy', 'Kidney Biopsies'),
        ('Spinal Assay', 'Spinal Assays'),
        ('Bone Matrix', 'Bone Matrixes'),
        ('Skin Patch', 'Skin Patches'),
        ('Tooth Brush', 'Tooth Brushes'),
        ('Lung', 'Lungs'),
        ('Kidney Biopsy ', 'Kidney Biopsies'),
        ('Lung ', 'Lungs'),
        ('one two three four Lobe', 'one two three four Lobes'),
        ('one two three four five Lobe', 'one two three four five Lobes'),
        ('Big Toe', None),
        ('Sinus', None),
        ('Stage 4', None),
        ('Lymph (Node)', None),
    ],
)
def test_a_plural_is_made_of_the_last_word_by_the_rule(check: Run, name: str, plural: str | None) -> None:
    """Given a preferred name, when the check draws, then it asks for its plural only where the name's last word
    is of four letters or more, letters alone, and does not end in s."""
    check.fake.state(check.directory, [concept('C1', [('P108', name)])])

    _, report = check('--untimed')

    assert report['kinds'][KINDS[6]]['n'] == int(plural is not None)
    assert plural is None or plural in check.asked()


def test_a_state_with_fewer_questions_than_the_rule_asks_fails(check: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given a state of one concept, when the check runs, then each kind is named with the number the rule asks of it:
    its own one for plurals."""
    monkeypatch.setattr(check_a8, 'PLURALS', 15)
    check.fake.state(check.directory, [concept('C1', [('P108', 'Lung')])])

    status, report = check('--untimed')

    assert status == 1
    assert f'{KINDS[1]}: 0 questions, the rule asks {FEW}' in report['failures']
    assert f'{KINDS[6]}: 1 questions, the rule asks 15' in report['failures']


FLOORS: Final = [
    (kind, measure, floor)
    for kind, counts in zip(KINDS, [(19, 20), (19, 20), (15, 20), (7, 16), (2, 10), (2, 10), (12, 17)], strict=True)
    for measure, floor in zip(('first', 'in_ten'), counts, strict=True)
]
"""Of 20 questions, the fewest that reach each floor."""


@pytest.mark.parametrize(('kind', 'measure', 'floor'), FLOORS, ids=[f'{k}, {m}' for k, m, _ in FLOORS])
@pytest.mark.parametrize('short_by', [0, 1], ids=['at the floor', 'one under'])
def test_each_floor_is_held_to_one_question(check: Run, kind: str, measure: str, floor: int, short_by: int) -> None:
    """Given a service that puts the wanted concept of some questions of one kind second, or eleventh, when the check
    runs, then it fails only where fewer than the floor's share are first, or among the first ten."""
    behind = 1 if measure == 'first' else 10
    missed: set[str] = set()

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        text = text_of(url)
        if 'cursor' in url or 'match=all' in url or not any(names_it(n, text) for n in range(1, ALL + 1)):
            return 200, body
        asked, code = wanted(text)
        if asked == kind and (text in missed or len(missed) < FEW - floor + short_by):
            missed.add(text)
            decoys = [check.fake.hit(decoy, split(text)) for decoy in DECOYS[:behind]]
            body['hits'] = [*decoys, check.fake.hit(code, split(text))]
            body.update(total=len(body['hits']), next=None, nextCursor=None)
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    under = [failure for failure in report['failures'] if failure.startswith(f'{kind}: ')]
    assert report['failures'] == under
    assert (status, len(under)) == (short_by, short_by)
    assert report['kinds'][kind][measure] == floor - short_by


def first_hit(body: Body) -> Body:
    return body['hits'][0]


FAULTS: Final[dict[str, tuple[int, Callable[[Body], object], str]]] = {
    'another name': (0, lambda body: first_hit(body).update(name='x'), 'the item of C'),
    'a status the state has not': (0, lambda body: first_hit(body).update(status=['x']), 'the item of C'),
    'a semantic type the state has not': (
        0,
        lambda body: first_hit(body).update(semanticTypes=['x']),
        'the item of C',
    ),
    'another stage': (0, lambda body: first_hit(body).update(stage='obsolete'), 'the item of C'),
    'a member too many': (0, lambda body: first_hit(body).update(definition='x'), 'the item of C'),
    'another childCount': (0, lambda body: first_hit(body).update(childCount=7), 'childCount 7, expected'),
    'a code the state has not': (0, lambda body: body['hits'][-1].update(code='C999999'), 'C999999 is no concept'),
    'a hit without a word': (
        2,
        lambda body: body['hits'].__setitem__(-1, {**body['hits'][-1], 'matched': 'P108'}),
        'no P108 name of it has a word of the question',
    ),
    'a wrong kind': (2, lambda body: first_hit(body).update(matched='P108'), 'no P108 name of it has a word'),
    'a kind that is none': (0, lambda body: first_hit(body).update(matched='P99'), 'no P99 name of it has a word'),
    'a concept twice on the page': (
        0,
        lambda body: body['hits'].__setitem__(1, body['hits'][0]),
        'served twice on the first page',
    ),
    'a short page': (0, lambda body: body['hits'].pop(), 'holds 19 hits, total 70'),
}


@pytest.mark.parametrize(('kind', 'edit', 'words'), list(FAULTS.values()), ids=list(FAULTS))
def test_a_fault_in_a_first_page_fails_naming_it(
    check: Run, kind: int, edit: Callable[[Body], object], words: str
) -> None:
    """Given the first page of one question answered with one fault, when the check runs, then it exits 1 and names the
    question and the fault."""
    target: list[str] = []

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        text = text_of(url)
        if 'cursor' not in url and text.startswith(('thing', 'QX')) and wanted(text)[0] == KINDS[kind]:
            target[:] = target or [url]
            if url == target[0]:
                _ = edit(body)
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert all(text_of(target[0]) in failure for failure in report['failures']), report['failures']
    assert words in report['failures'][0], report['failures']


def repeated(body: Body) -> None:
    body['hits'][0] = {**body['hits'][0], 'code': 'C2'}


def lost(body: Body) -> None:
    _ = body['hits'].pop()


WALKS: Final[dict[str, tuple[str, Callable[[Body], object], list[str]]]] = {
    'a concept twice': ('cursor=40', repeated, ['a concept is served twice']),
    'a concept lost': ('cursor=40', lost, ['69 served, total 70']),
    'another total': ('cursor=40', lambda body: body.update(total=71), ['total 71 on page 3, 70 on page 1']),
    'an end too early': (
        'cursor=40',
        lambda body: body.update(next=None, nextCursor=None),
        ['60 served, total 70'],
    ),
}


@pytest.mark.parametrize(('cursor', 'edit', 'words'), list(WALKS.values()), ids=list(WALKS))
def test_a_fault_in_a_walk_fails_naming_it(
    check: Run, cursor: str, edit: Callable[[Body], object], words: list[str]
) -> None:
    """Given a page of one walk answered with one fault, when the check runs, then it names the walk and the fault."""
    target: list[str] = []

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url.endswith(cursor):
            target[:] = target or [url]
            if url == target[0]:
                _ = edit(body)
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert [failure for failure in report['failures'] if words[0] in failure], report['failures']
    assert all(f'walk of {text_of(target[0])!r}' in failure for failure in report['failures']), report['failures']


def test_a_concept_no_page_of_a_walk_serves_is_named(check: Run) -> None:
    """Given a service that never finds one concept by a word it has, with a total to match, when the check runs, then
    the walks name it."""
    check.fake.index['thing'].discard('C59')

    status, report = check('--untimed')

    assert status == 1
    missing = [failure for failure in report['failures'] if '1 concepts not served that the files give' in failure]
    assert len(missing) == 3
    assert all('C59' in failure for failure in missing)


def test_a_concept_a_walk_serves_without_a_word_of_the_question_is_named(check: Run) -> None:
    """Given a service that finds one concept by a word none of its names has, with a total to match, when the check
    runs, then the walks name it."""
    check.fake.index['thing'].add(EWING)

    status, report = check('--untimed')

    assert status == 1
    beyond = [failure for failure in report['failures'] if '1 served that the files do not give' in failure]
    assert len(beyond) == 3
    assert all(EWING in failure for failure in beyond)


def test_a_walk_that_does_not_end_is_stopped(check: Run) -> None:
    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url.endswith('cursor=60'):
            body.update(next=f'{ROOT}/concepts:search?q={url.split("q=")[1]}', nextCursor='60')
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert any('next goes on past the 4 pages' in failure for failure in report['failures'])


def test_fewer_than_three_long_lists_to_walk_fails(check: Run) -> None:
    check.fake.state(check.directory, [concept('C1', [('P108', 'Lung')])])

    _, report = check('--untimed')

    assert 'walks: 0 questions have a list of more than one page, 3 are walked' in report['failures']


BROKEN: Final[dict[str, tuple[str, int, Body, tuple[int | None, int, int], str]]] = {
    'no page at all': ('', 503, {}, (None, 0, 0), 'HTTP 503'),
    'an HTTP failure on the third page': ('cursor=40', 503, {}, (70, 2, 40), 'HTTP 503'),
    "next goes on past one page's total": ('', 200, {'total': 20}, (20, 1, 20), 'past the 1 pages of its total'),
    'an end after the first page': ('', 200, {'next': None}, (70, 1, 20), '20 served, total 70'),
}


@pytest.mark.parametrize('broken', list(BROKEN.values()), ids=list(BROKEN))
def test_a_walk_that_breaks_off_still_reports_what_it_got(
    check: Run, broken: tuple[str, int, Body, tuple[int | None, int, int], str]
) -> None:
    """Given one page of each walk at fault (the first is the second asking of its question), when the check runs, then
    each walk is named and still reported with its text, total, pages and hits served."""
    cursor, status, edit, figures, words = broken

    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        at_fault = url.endswith(cursor) if cursor else times == 1 and 'cursor' not in url
        if not at_fault:
            return 200, body
        body.update(edit)
        return status, body

    check.front.change = change

    _, report = check('--untimed')

    total, pages, served = figures
    texts = [one.get('q') for one in report['walks']]
    assert report['walks'] == [{'q': text, 'total': total, 'pages': pages, 'served': served} for text in texts]
    assert len(set(texts) & set(check.asked())) == 3
    assert len([failure for failure in report['failures'] if failure.startswith('walk of') and words in failure]) == 3


@pytest.mark.parametrize(
    ('totals', 'walked'),
    [
        ((20, 21, 300, 1001, 1000, 500), (1000, 500, 300)),
        ((20, 21, 1001, 1000, 500), (1000, 500, 21)),
        ((20, 21, 1001, 1000), (1000, 21)),
    ],
    ids=['four to walk', 'three', 'two'],
)
def test_the_three_longest_lists_of_21_to_1000_hits_are_walked(
    check: Run, totals: tuple[int, ...], walked: tuple[int, ...]
) -> None:
    """Given questions of these totals and all others of one page, when the check runs, then it walks those of more
    than 20 and at most 1,000 hits, the most first, three of them, and fails where there are fewer."""
    given: dict[str, int] = {}

    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        text = text_of(url)
        if times == 0 and 'cursor' not in url:
            if text.startswith('thing') and len(given) < len(totals):
                given[text] = totals[len(given)]
            body['total'] = given.get(text, 5)
        return 200, body

    check.front.change = change

    _, report = check('--untimed')

    by_total = {total: text for text, total in given.items()}
    assert [one['q'] for one in report['walks']] == [by_total[total] for total in walked]
    few = f'walks: {len(walked)} questions have a list of more than one page, 3 are walked'
    assert (few in report['failures']) == (len(walked) < 3)


def test_a_kind_just_under_its_floor_fails_and_its_shares_are_given_to_one_decimal(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given 33 preferred names, one answered second and one eleventh, when the check runs, then 31 first and 32 among
    the first ten are both under their floors (32 of 33 is 96.97 %, the floor 97 %)."""
    monkeypatch.setattr(check_a8, 'SAMPLE', 33)
    behind: dict[str, int] = {}

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        text = text_of(url)
        if 'cursor' in url or not any(names_it(n, text) for n in range(1, ALL + 1)):
            return 200, body
        asked, code = wanted(text)
        if asked == KINDS[0] and (text in behind or len(behind) < 2):
            before = behind.setdefault(text, (1, 10)[len(behind)])
            body['hits'] = [check.fake.hit(one, split(text)) for one in (*DECOYS[:before], code)]
            body.update(total=before + 1, next=None, nextCursor=None)
        return 200, body

    check.front.change = change

    _, report = check('--untimed')

    assert report['kinds'][KINDS[0]] == {
        'n': 33,
        'first': 31,
        'first_percent': 93.9,
        'floor_first_percent': 95,
        'in_ten': 32,
        'in_ten_percent': 97.0,
        'floor_in_ten_percent': 97,
    }
    assert [failure for failure in report['failures'] if failure.startswith(f'{KINDS[0]}: ')] == [
        f'{KINDS[0]}: first 31 of 33, under the floor of 95 %',
        f'{KINDS[0]}: in_ten 32 of 33, under the floor of 97 %',
    ]


def test_113_of_120_within_1_s_is_under_95_of_100(check: Run) -> None:
    """Given 7 of the 120 timed answers of the common texts over 1 s, when the check runs, then it fails: 94.2 %."""
    always, once = common(check)[:2]
    seen: list[str] = []

    def seconds(text: str, beside: bool) -> float:
        if not beside and text == once:
            seen.append(text)
        return 5.0 if not beside and (text == always or (text == once and len(seen) == 2)) else 0.001

    check.seconds = seconds

    _, report = check('--passes', '6')

    assert report['failures'] == [f'{COMMON}, one client: 113 of 120 answered within 1 s, under 95 of 100']


@pytest.mark.parametrize(
    'target', ['?q=thing', '?q=sarcomas', 'cursor=20'], ids=['a question', 'a reported text', 'a walk']
)
def test_an_unavailable_answer_fails_naming_it(check: Run, target: str) -> None:
    check.front.change = lambda url, _times, body: (503 if target in url else 200, body)

    status, report = check('--untimed')

    assert status == 1
    assert any('HTTP 503' in failure for failure in report['failures'])


def common(run: Run) -> list[str]:
    """The 20 texts of very common words: the 1 to 20 words that stand in the most names, equals by the word."""
    counts = Counter(word for rows in run.fake.names.values() for row in rows for word in set(row['words']))
    most = sorted(counts, key=lambda word: (-counts[word], word))
    return [' '.join(most[:size]) for size in range(1, 21)]


def speeds(report: Body) -> dict[str, tuple[int, int]]:
    return {name: (part['n'], part['within']) for name, part in report['speed'].items()}


LONGER: Final = 'longer questions'
COMMON: Final = 'very common words'
PARTS: Final = [f'{texts}, {way}' for texts in (LONGER, COMMON) for way in ('one client', 'four at once')]


def test_the_timed_parts_ask_each_text_alone_and_four_at_once(check: Run) -> None:
    """Given a quick service, when the check runs, then it times the longer questions and, apart, 20 texts of the most
    common words, each at one client and over four connections, `--passes` times each."""
    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    assert speeds(report) == dict.fromkeys(PARTS, (40, 40))
    texts = common(check)
    asked = Counter(check.asked())
    assert [asked[text] for text in texts[1:]] == [5] * 19  # once to warm up, twice alone, twice beside others
    assert len({port for url, port in check.front.seen if text_of(url) in texts}) == 6  # warm-up, one client, four


def test_four_at_once_are_four_at_the_same_time(check: Run) -> None:
    """Given a service whose first four answers beside others wait for each other, when the check runs, then all four
    are asked for before one has come."""
    together = threading.Barrier(4, timeout=10)
    waited: list[str] = []

    def seconds(text: str, beside: bool) -> float:
        if beside and len(waited) < 4:
            waited.append(text)
            _ = together.wait()
        return 0.001

    check.seconds = seconds

    status, _ = check('--passes', '1')

    assert (status, len(waited)) == (0, 4)


def test_a_connection_that_lay_idle_while_four_asked_is_no_failure(check: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given a server that closes a connection left idle while four others ask, as uvicorn does after 5 s, when the
    check runs, then the next part begins on a new connection and nothing is counted as dropped."""
    at_once = check_a8.Check._at_once  # pyright: ignore[reportPrivateUsage]

    def and_close(self: check_a8.Check, texts: list[str]) -> list[tuple[str, int, float]]:
        answers = at_once(self, texts)
        if (idle := self.client.connection.sock) is not None:
            _ = idle.shutdown(socket.SHUT_RDWR)
        return answers

    monkeypatch.setattr(check_a8.Check, '_at_once', and_close)

    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])


def test_a_connection_the_server_drops_in_a_timed_part_is_a_failure(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given one request of a timed part whose connection is dropped and which is answered when asked again, when the
    check runs, then it is named: only the second asking was timed."""
    text = common(check)[1]
    ask = check_a4.Client._get  # pyright: ignore[reportPrivateUsage]
    seen: list[str] = []

    def get(client: check_a4.Client, path: str) -> tuple[int, Any, float]:
        if text_of(path) == text:
            seen.append(path)
            if len(seen) == 2:  # the first is the warm-up
                raise ConnectionResetError
        return ask(client, path)

    monkeypatch.setattr(check_a4.Client, '_get', get)

    status, report = check('--passes', '1')

    assert (status, report['failures']) == (1, [f'{text!r}: the server dropped the connection'])


@pytest.mark.parametrize('beside', [False, True], ids=['one client', 'four at once'])
@pytest.mark.parametrize(('slow', 'seconds'), [(1, 5.0), (2, 1.0), (2, 1.001)], ids=['one', 'at 1 s', 'two'])
def test_95_of_100_answer_within_1_s(check: Run, beside: bool, slow: int, seconds: float) -> None:
    """Given some of the 20 common texts slow, alone or four at once, when the check runs, then only two of 20 over 1 s
    fail, naming the part."""
    texts = common(check)[:slow]
    check.seconds = lambda text, at_once: seconds if at_once == beside and text in texts else 0.001
    over = slow == 2 and seconds > 1

    status, report = check('--passes', '1')

    way = 'four at once' if beside else 'one client'
    assert status == int(over)
    assert report['failures'] == ([f'{COMMON}, {way}: 18 of 20 answered within 1 s, under 95 of 100'] if over else [])


@pytest.mark.parametrize(('refused', 'status_wanted'), [(1, 0), (2, 1)], ids=['one', 'two'])
def test_a_503_among_four_at_once_counts_as_not_answered(check: Run, refused: int, status_wanted: int) -> None:
    """Given common texts refused with 503 when asked beside others, when the check runs, then each is
    one not answered within 1 s, and no failure of its own."""
    texts = common(check)
    refusals: list[str] = []

    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        text = text_of(url)
        if times == 2 and text in texts and len(refusals) < refused:
            refusals.append(text)
            return 503, body
        return 200, body

    check.front.change = change

    status, report = check('--passes', '1')

    assert status == status_wanted
    assert report['speed'][f'{COMMON}, four at once']['within'] == 20 - refused
    assert report['speed'][f'{COMMON}, four at once']['refused'] == refused
    assert len(report['failures']) == status_wanted


def test_another_status_in_a_timed_part_is_a_failure(check: Run) -> None:
    check.front.change = lambda url, times, body: (
        500 if times == 1 and text_of(url) == common(check)[1] else 200,
        body,
    )

    status, report = check('--passes', '1')

    assert status == 1
    assert [failure for failure in report['failures'] if 'HTTP 500' in failure]


def test_the_signed_texts_and_the_three_word_questions_are_asked_with_all_too(check: Run) -> None:
    """Given a service that agrees with the files, when the check runs, then it asks with `match=all` the texts with a
    sign and the questions of three words, and reports how many found nothing."""
    status, report = check('--untimed')

    asked = [text_of(url) for url in check.front.urls() if 'match=all' in url]
    three = [text for _, text in drawn(check.directory)[KINDS[3]]]
    assert (status, report['failures']) == (0, [])
    assert asked == [*check_a8.SIGNED, *three, *check_a8.SIGNED]  # the last ones are walked
    walks = [{'q': text, 'total': 0, 'pages': 1, 'served': 0} for text in check_a8.SIGNED]
    assert report['all_words'] == {
        'texts': len(check_a8.SIGNED) + len(three),
        'nothing': len(check_a8.SIGNED),
        'walks': walks,
        'speed': {},
    }


@pytest.mark.parametrize(
    ('fault', 'said'), [(None, ''), (repeated, 'a concept is served twice'), (lost, 'served, total')]
)
def test_a_text_with_a_sign_is_walked_to_its_end_with_all_words(
    check: Run, monkeypatch: pytest.MonkeyPatch, fault: Callable[[Body], object] | None, said: str
) -> None:
    """Given a text that every concept holds whole, when a page after the first is at fault, then the walk names it."""
    monkeypatch.setattr(check_a8, 'SIGNED', ('thing',))

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if fault and text_of(url) == 'thing' and 'match=all' in url and 'cursor=40' in url:
            _ = fault(body)
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    [walk] = report['all_words']['walks']
    assert walk['pages'] > 2
    assert status == bool(fault), report['failures']
    assert all(failure.startswith("all words: walk of 'thing': ") for failure in report['failures'])
    assert any(said in failure for failure in report['failures']) is bool(fault)


def _every_concept(code: str, text: str) -> bool:
    """A fake that keeps, where all words are asked, what any of them found."""
    return bool(code and text)


def test_a_service_that_finds_by_any_word_where_all_are_asked_fails(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(check.fake, 'holding', _every_concept)

    status, report = check('--untimed')

    three = [text for _, text in drawn(check.directory)[KINDS[3]]]
    assert status == 1
    assert all(failure.startswith('all words: ') for failure in report['failures'])
    shared = next(text for text in three if 'thing' in text.split())  # the word that every concept has
    assert any(f'{shared!r}: total ' in failure for failure in report['failures'])


def test_a_hit_with_all_words_must_name_a_name_that_holds_them_all(check: Run) -> None:
    """Given hits of `match=all` whose `matched` kind has no name that holds every word, when the check runs, then each
    is named."""

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if 'match=all' in url and body['hits']:
            body['hits'][0]['matched'] = 'P99'
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert all(failure.startswith('all words: ') for failure in report['failures'])
    assert 'no P99 name of it has every word of the question' in report['failures'][0]


def test_the_speed_with_all_words_is_reported_and_never_judged(check: Run) -> None:
    check.seconds = lambda text, _beside: 5.0 if text in check_a8.SIGNED else 0.001

    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    part = report['all_words']['speed']
    assert (part['n'], part['within']) == (report['all_words']['texts'], report['all_words']['texts'] - 6)
