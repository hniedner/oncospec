# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# (the answers and the report are JSON)
"""`python -m scripts.check_s1 <state-dir> <report.json> --base-url URL [--passes N] [--untimed]` (#42): whether the
search by words and by meaning finds a concept by its names, whether its answers hold what the state's files hold, and
its speed.

The state is A8's check's (test_check_a8.py), with `COUNT` concepts in use, so that more than the 100 offered are there,
and definitions on two of them. The service is a fake: most words of the question among a concept's names and
definitions first, then every other concept by its code, 100 offered, 20 a page, served behind `check_support.Front`,
whose `change` plants each fault. Times are given by the test.

The draw takes `FEW` questions of each kind. Not seen: the real service, index, model and release (that run is recorded
by hand), and real durations.
"""

import json
import threading
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import override
from urllib.parse import parse_qs

import pytest
from starlette.responses import JSONResponse

from scripts import check_a4
from scripts import check_a8
from scripts import check_s1
from tests import test_check_a8 as a8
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

COUNT: Final = 110
MODEL: Final = {'name': 'a model', 'revision': 'r1'}
RANKING: Final = 'a ranking'
DEFINED: Final = {
    a8.EWING: ('P97', f'{a8.preferred(18)} of the bone'),
    'C700': ('P325', f'{a8.preferred(96)} elsewhere'),
}
"""Definitions that hold the words of the two names the seed draws first, so that their questions find these two
concepts by a definition alone."""


LONGER: Final = (' '.join(['u8'] * 8), ' '.join(['u20'] * 20))
"""A definition of each longer sort, so that a state has questions of every length; no question holds their words."""


def state(count: int = COUNT) -> list[tuple[Body, list[Body]]]:
    concepts = [*a8.state(count), a8.concept('C700', [('P108', 'Zinc Salt')])]
    for line, _ in concepts:
        if line['code'] in DEFINED:
            kind, text = DEFINED[line['code']]
            line['annotations'].append({'code': kind, 'value': text})
    concepts[-1][0]['annotations'] += [{'code': 'P97', 'value': text} for text in LONGER]
    return concepts


class Fake(a8.Fake):
    """S1 over the state written."""

    def __init__(self) -> None:
        super().__init__()
        self.held: dict[str, set[str]] = {}
        """The words of each concept's texts."""

    @override
    def state(self, directory: Path, concepts: list[tuple[Body, list[Body]]]) -> None:
        super().state(directory, concepts)
        texts = {code: self.texts(code) for code in self.lines}
        self.held = {code: a8.split(' '.join(value for _, value in some)) for code, some in texts.items() if some}

    def texts(self, code: str) -> list[tuple[str, str]]:
        entries = self.lines[code]['annotations']
        return [(e['code'], e['value']) for e in entries if e['code'] in {'P108', 'P90', 'P97', 'P325'}]

    def order(self, text: str) -> list[str]:
        """The concepts offered for `text`."""
        asked = a8.split(text)
        return sorted(self.held, key=lambda code: (-len(asked & self.held[code]), int(code[1:])))[:100]

    @override
    def hit(self, code: str, asked: set[str], *, every: bool = False) -> Body:
        texts = self.texts(code)
        held = [(kind, value) for kind, value in texts if a8.split(value) & asked]
        kind, value = max(held, key=lambda text: len(a8.split(text[1]) & asked)) if held else texts[0]
        found = 'words-and-meaning' if held else 'meaning'
        item = super().hit(code, asked, every=every)
        return {**item, 'type': 'concept', 'found': found, 'matched': kind, 'text': value}

    def page(self, text: str, codes: list[str], offset: int, path: str) -> Body:
        more = offset + 20 < len(codes)
        return {
            'model': dict(MODEL),
            'ranking': RANKING,
            'hits': [self.hit(code, a8.split(text)) for code in codes[offset : offset + 20]],
            'offered': len(codes),
            'next': f'{path}&cursor={offset + 20}' if more else None,
        }

    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            return
        query = scope['query_string'].decode()
        asked = parse_qs(query)
        offset = int(asked.get('cursor', ['0'])[0])
        text = asked['q'][0]
        body = self.page(text, self.order(text), offset, f'{scope["path"]}?{query.split("&cursor=")[0]}')
        await JSONResponse(body)(scope, receive, send)


class Run(a8.Run):
    @override
    def __call__(self, *extra: str) -> tuple[int, Body]:
        report = self.directory / 'report.json'
        status = check_s1.main([str(self.directory), str(report), '--base-url', self.url, *extra])
        return status, json.loads(report.read_text(encoding='utf-8'))


def _no_time(_seconds: float) -> None:
    pass


def front_of(fake: Fake, monkeypatch: pytest.MonkeyPatch) -> Front:
    """The service in front of `fake`, and a check that draws few questions and takes no pause."""
    front = Front(fake)
    front.MOST = 10_000  # pyright: ignore[reportAttributeAccessIssue] - a run here asks more than the other checks do
    monkeypatch.setattr(check_a8, 'SAMPLE', a8.FEW)
    monkeypatch.setattr(check_a8, 'PLURALS', a8.FEW)
    monkeypatch.setattr(check_s1, 'sleep', _no_time)
    return front


@pytest.fixture
def check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Run]:
    fake = Fake()
    fake.state(tmp_path, state())
    front = front_of(fake, monkeypatch)
    get = check_a4.Client.get

    def clocked(client: check_a4.Client, path: str) -> tuple[int, Any, float]:
        status, body, _ = get(client, path)
        beside = threading.current_thread() is not threading.main_thread()
        return status, body, run.seconds(a8.text_of(path), beside)

    with serving(front) as port, monkeypatch.context() as patch:
        patch.setattr(check_a4.Client, 'get', clocked)
        run = Run(tmp_path, front, fake, f'http://127.0.0.1:{port}', lambda _text, _beside: 0.002)
        yield run


def test_a_service_that_agrees_passes_and_the_report_holds_the_figures(check: Run) -> None:
    """Given a service that agrees with the files, when the check runs, then it exits 0 and reports the model, the
    ranking, the first question, each kind's places and three walks of 5 pages."""
    status, report = check('--untimed')

    assert (status, report['failures']) == (0, [])
    assert (report['model'], report['ranking']) == (MODEL, RANKING)
    assert report['state'] == {'terminology': 'ncit', 'version': '26.09d'}
    assert (report['timed'], report['speed'], report['limit_ms']) == (False, {}, 1000)
    places = {kind: (part['n'], part['first'], part['in_ten']) for kind, part in report['kinds'].items()}
    assert places == dict.fromkeys(a8.KINDS, (a8.FEW, a8.FEW, a8.FEW))
    assert report['first_after_start'] == {'q': check.asked()[0], 'status': 200, 'ms': 2.0}
    assert [(one['offered'], one['pages'], one['served']) for one in report['walks']] == [(100, 5, 100)] * 3
    assert [a8.wanted(one['q'])[0] for one in report['walks']] == [a8.KINDS[0], a8.KINDS[3], a8.KINDS[5]]
    assert all(
        url.startswith('/semantic/search?q=') and '&types=concept&mode=hybrid&terminology=ncit@26.09d' in url
        for url in check.front.urls()
    )


def test_a_state_of_fewer_than_100_concepts_is_offered_whole(check: Run) -> None:
    """Given 42 concepts in use, 10 retired and one without a searched text, when the check runs, then 52 are expected:
    three pages."""
    nothing: tuple[Body, list[Body]] = ({'code': 'C999', 'annotations': []}, [])
    check.fake.state(check.directory, [*state(40), nothing])

    status, report = check('--untimed')

    assert (status, report['failures']) == (0, [])
    assert [(one['offered'], one['pages'], one['served']) for one in report['walks']] == [(52, 3, 52)] * 3


def test_only_the_floors_of_three_words_in_any_order_are_lower_than_by_words() -> None:
    lower = {kind for kind, floors in check_s1.FLOORS.items() if floors != check_a8.FLOORS[kind]}

    assert lower == {check_a8.THREE}
    assert set(check_s1.FLOORS) == set(check_a8.FLOORS)


def test_a_concept_placed_second_fails_the_floor_of_its_kind(check: Run) -> None:
    """Given a service that puts the wanted concept of two preferred names second, when the check runs, then 18 of 20
    first is under A8's floor of 95 %."""
    missed: set[str] = set()

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        text = a8.text_of(url)
        preferred = 'cursor' not in url and text.startswith('thing quartz') and a8.wanted(text)[0] == a8.KINDS[0]
        if preferred and (len(missed) < 2 or text in missed):
            missed.add(text)
            body['hits'][:2] = body['hits'][1::-1]
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert f'{a8.KINDS[0]}: first 18 of 20, under the floor of 95 %' in report['failures']


def first_hit(body: Body) -> Body:
    return body['hits'][0]


def of_meaning(body: Body) -> Body:
    return next(hit for hit in body['hits'] if hit['found'] == 'meaning')


FAULTS: Final[dict[str, tuple[Callable[[Body], object], str]]] = {
    'another offered': (lambda body: body.update(offered=99), 'offered 99, expected 100'),
    'a short page': (lambda body: body['hits'].pop(), 'holds 19 hits, 100 can be offered'),
    'a concept twice': (
        lambda body: body['hits'].__setitem__(1, body['hits'][0]),
        'served twice on the first page',
    ),
    'a code the state has not': (lambda body: body['hits'][-1].update(code='C999999'), 'C999999 is no concept'),
    'another name': (lambda body: first_hit(body).update(name='x'), 'the item of C'),
    'a status the state has not': (lambda body: first_hit(body).update(status=['x']), 'the item of C'),
    'a member too many': (lambda body: first_hit(body).update(definition='x'), 'the item of C'),
    'another type': (lambda body: first_hit(body).update(type='valueSet'), 'type valueSet, expected concept'),
    'another childCount': (lambda body: first_hit(body).update(childCount=7), 'childCount 7, expected'),
    'a text the concept has not': (lambda body: first_hit(body).update(text='x'), "'x' is no P90 text of it"),
    'a text of another kind': (lambda body: first_hit(body).update(matched='P97'), 'is no P97 text of it'),
    'words said, none held': (
        lambda body: of_meaning(body).update(found='words-and-meaning'),
        'found words-and-meaning, expected meaning',
    ),
    'words held, none said': (
        lambda body: first_hit(body).update(found='meaning'),
        'found meaning, expected words-and-meaning',
    ),
}


@pytest.mark.parametrize(('edit', 'words'), list(FAULTS.values()), ids=list(FAULTS))
def test_a_fault_in_a_first_page_fails_naming_it(check: Run, edit: Callable[[Body], object], words: str) -> None:
    """Given the answer to one short form (which most concepts hold no word of) with one fault, every time it is asked,
    when the check runs, then it exits 1 and names the question and the fault."""
    target: list[str] = []

    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        text = a8.text_of(url)
        if 'cursor' not in url and text.startswith('QX') and (not target or target == [text]):
            target[:] = [text]
            _ = edit(body)
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert [failure for failure in report['failures'] if target[0] in failure and words in failure], report['failures']


@pytest.mark.parametrize(('code', 'kind'), [(a8.EWING, 'P97'), ('C700', 'P325')])
def test_a_word_in_a_definition_alone_counts(check: Run, code: str, kind: str) -> None:
    """Given a concept whose definition alone holds words of a question, when its hit is said to be found by meaning
    alone, then the check names it."""
    changed: list[str] = []

    def change(_url: str, _times: int, body: Body) -> tuple[int, Body]:
        for hit in body['hits']:
            if hit['code'] == code and hit['matched'] == kind and 'quartz' in hit['text']:
                changed.append(hit['found'])
                hit['found'] = 'meaning'
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert set(changed) == {'words-and-meaning'}
    assert [f for f in report['failures'] if f'{code}: found meaning, expected words-and-meaning' in f]


def lost(body: Body) -> None:
    _ = body['hits'].pop()


def repeated(body: Body) -> None:
    body['hits'][0] = {**body['hits'][0], 'code': 'C1'}


WALKS: Final[dict[str, tuple[str, Callable[[Body], object], str]]] = {
    'a concept lost': ('cursor=40', lost, '99 served, 100 offered'),
    'a concept twice': ('cursor=80', repeated, 'a concept is served twice'),
    'another offered': ('cursor=40', lambda body: body.update(offered=99), 'offered 99 on page 3, expected 100'),
    'an end too early': ('cursor=40', lambda body: body.update(next=None), '60 served, 100 offered'),
    'a sixth page': (
        'cursor=80',
        lambda body: body.update(next='/semantic/search?q=x'),
        'next goes on past the 5 pages of 100 offered',
    ),
    'another model': ('cursor=20', lambda body: body['model'].update(revision='r2'), 'the first answer named'),
    'another ranking': ('cursor=80', lambda body: body.update(ranking='x'), 'the first answer named'),
}


@pytest.mark.parametrize(('cursor', 'edit', 'words'), list(WALKS.values()), ids=list(WALKS))
def test_a_fault_in_a_walk_fails_naming_it(check: Run, cursor: str, edit: Callable[[Body], object], words: str) -> None:
    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if url.endswith(cursor):
            _ = edit(body)
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert [failure for failure in report['failures'] if words in failure], report['failures']
    assert all(one['pages'] <= 5 for one in report['walks'])  # a walk stops at the pages its concepts need


def test_a_page_of_a_walk_that_is_not_served_fails(check: Run) -> None:
    check.front.change = lambda url, _times, body: (503 if 'cursor=40' in url else 200, body)

    status, report = check('--untimed')

    assert status == 1
    assert len([f for f in report['failures'] if f.startswith('walk of') and 'HTTP 503' in f]) == 3
    assert [(one['pages'], one['served']) for one in report['walks']] == [(2, 40)] * 3


def test_a_kind_without_a_question_leaves_fewer_walks_and_fails(check: Run) -> None:
    check.fake.state(check.directory, [a8.concept('C1', [('P108', 'Lung')])])

    status, report = check('--untimed')

    assert status == 1
    assert 'walks: 1 kinds have a question, 3 are walked' in report['failures']


def test_an_answer_that_is_not_200_fails_naming_it(check: Run) -> None:
    check.front.change = lambda url, _times, body: (404 if 'QX' in url else 200, body)

    status, report = check('--untimed')

    assert status == 1
    assert [failure for failure in report['failures'] if failure.endswith("': HTTP 404")]


def test_the_same_question_answered_otherwise_the_second_time_fails(check: Run) -> None:
    """Given a service that swaps two hits the second time a question is asked, when the check runs, then it says so."""

    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        if times and 'cursor' not in url:
            body['hits'][-2:] = body['hits'][:-3:-1]
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert [failure for failure in report['failures'] if failure.endswith('asked again, another answer')]


def test_a_first_page_computed_by_another_model_fails(check: Run) -> None:
    def change(url: str, _times: int, body: Body) -> tuple[int, Body]:
        if 'QX' in url:
            body['model']['name'] = 'another'
        return 200, body

    check.front.change = change

    status, report = check('--untimed')

    assert status == 1
    assert all('the first answer named' in failure for failure in report['failures'])


def defined(check: Run, *definitions: str) -> None:
    """Write the definitions into the state's file, all to its first concept."""
    path = check.directory / 'concepts.jsonl'
    first, *others = path.read_text(encoding='utf-8').splitlines()
    concept = json.loads(first)
    concept['annotations'] += [{'code': 'P97', 'value': text, 'qualifiers': []} for text in definitions]
    _ = path.write_text('\n'.join([json.dumps(concept), *others]) + '\n', encoding='utf-8')


PEOPLE: Final = 'four people with pauses'
THREE: Final = f'three words of a name, {PEOPLE}'
OWN: Final = {
    f'definitions of 6 and 7 words, {PEOPLE}': ((6, 7), 1000),
    f'definitions of 8 to 19 words, {PEOPLE}': ((8, 19), 1500),
    f'definitions of 20 to 40 words, {PEOPLE}': ((20, 40), 1500),
}
"""The parts of the definitions, each with its shortest and longest and its limit in milliseconds."""


def made(words: int) -> str:
    """A definition of so many words that no other holds."""
    return ' '.join([f'w{words}'] * words)


def test_four_people_ask_questions_of_every_length_each_after_a_pause(
    check: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given a definition of each length in the state and others at and beside each limit, when the check is timed, then
    the 20 three-word questions and the definitions of 6 to 40 words are asked by four people, each question after a
    pause of 3 to 10 seconds and counted in the part of its length."""
    defined(check, *(made(words) for words in (5, 6, 7, 8, 19, 20, 40, 41)))
    done: list[tuple[int, str | float]] = []

    def paused(seconds: float) -> None:
        done.append((threading.get_ident(), seconds))

    monkeypatch.setattr(check_s1, 'sleep', paused)

    def seconds(text: str, beside: bool) -> float:
        if beside:
            done.append((threading.get_ident(), text))
        return 0.002

    check.seconds = seconds

    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    parts = {name: part for name, part in report['speed'].items() if name.endswith(PEOPLE)}
    wanted = {
        THREE: (a8.FEW, 1000),
        **{name: (3, limit) for name, (_, limit) in OWN.items()},
    }
    assert {name: (part['n'], part['limit_ms']) for name, part in parts.items()} == wanted
    assert all((part['within'], part['refused']) == (part['n'], 0) for part in parts.values())
    pauses = [what for _, what in done if isinstance(what, float)]
    assert len(pauses) == a8.FEW + 9
    assert all(3 <= pause <= 10 for pause in pauses)
    assert len(set(pauses)) == len(pauses)
    people = {who for who, what in done if isinstance(what, float)}
    assert len(people) == 4
    for who in people:
        mine = [what for one, what in done if one == who]
        assert [isinstance(what, float) for what in mine[:2]] == [True, False]
    asked = {text for _, text in done if text in {made(words) for words in range(42)}}
    assert asked == {made(words) for words in (6, 7, 8, 19, 20, 40)}


def test_short_and_long_questions_are_asked_beside_each_other(check: Run) -> None:
    """Given about as many long questions as short ones, when four people ask, then long ones are asked from the first
    third to the last, among the short ones: a short question must not be judged in the time of short ones alone."""
    defined(check, *(f'{made(25)} q{number}' for number in range(20)))
    asked: list[bool] = []

    def seconds(text: str, beside: bool) -> float:
        if beside:
            asked.append(len(text.split()) > 7)
        return 0.002

    check.seconds = seconds

    _ = check('--passes', '1')

    people = asked[: a8.FEW + 1 + 2 + 20]  # they ask before anything else is asked at once
    third = len(people) // 3
    for part in (people[:third], people[third:-third], people[-third:]):
        assert {True, False} == set(part)


@pytest.mark.parametrize('name', OWN)
def test_a_length_without_a_question_fails(check: Run, name: str) -> None:
    """Given a state without a definition of a part's length, when the check is timed, then it fails and says so:
    nothing was shown of that length."""
    shortest, longest = OWN[name][0]
    path = check.directory / 'concepts.jsonl'
    concepts = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    for concept in concepts:
        concept['annotations'] = [
            one
            for one in concept['annotations']
            if one['code'] != 'P97' or not shortest <= len(one['value'].split()) <= longest
        ]
    _ = path.write_text(''.join(f'{json.dumps(concept)}\n' for concept in concepts), encoding='utf-8')

    status, report = check('--passes', '1')

    assert status == 1
    assert f'{name}: no question' in report['failures']


@pytest.mark.parametrize(('name', 'lengths', 'limit'), [(name, *own) for name, own in OWN.items()], ids=list(OWN))
@pytest.mark.parametrize('over', [0, 1])
def test_definitions_are_judged_by_the_limit_of_their_length(
    check: Run, name: str, lengths: tuple[int, int], limit: int, over: int
) -> None:
    """Given the shortest and the longest definition of a part, when the longest takes as long as the part's limit, then
    the check passes, and a millisecond more is a failure of that part alone: 1 s up to 7 words, 1.5 s above (D44)."""
    shortest, longest = lengths
    defined(check, made(shortest), made(longest))
    check.seconds = lambda text, beside: (limit + over) / 1000 if beside and text == made(longest) else 0.002

    status, report = check('--passes', '1')

    said = f'{name}: 2 of 3 answered within {limit / 1000:g} s, under 95 of 100'
    assert (status, report['failures']) == ((1, [said]) if over else (0, []))


def test_both_parts_are_timed_alone_and_four_at_once(check: Run) -> None:
    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    common = len(check_a8.State(check.directory).common_texts())
    speed = {name: part for name, part in report['speed'].items() if 'sentences' not in name and PEOPLE not in name}
    assert {name: (part['n'], part['within']) for name, part in speed.items()} == {
        f'{name}, {way}': (count, count)
        for name, count in (('longer questions', 2 * a8.FEW), ('very common words', 2 * common))
        for way in ('one client', 'four at once')
    }


@pytest.mark.parametrize(
    ('words', 'length', 'asked'),
    [(19, 1, False), (20, 1, True), (40, 1, True), (41, 1, False), (40, 4, True), (40, 5, False)],
    ids=['19 words', '20 words', '40 words', '41 words', '199 characters', '239 characters'],
)
def test_sentences_are_asked_without_a_pause_too_and_that_time_is_not_judged(
    check: Run, words: int, length: int, asked: bool
) -> None:
    """Given a definition of 20 to 40 words that fits into a question, when the check is timed, then the definition is
    asked alone and four at once without a pause, and the time is reported and no failure, however long it is (D44).
    Any other is not asked."""
    sentence = ' '.join(['z' * length] * words)
    defined(check, sentence)
    people = iter([0.002])  # the first time it is asked beside others: by the four people
    check.seconds = lambda text, beside: (next(people, 9.0) if beside else 9.0) if text == sentence else 0.002

    status, report = check('--passes', '2')

    assert (status, report['failures']) == (0, [])
    for way in ('one client', 'four at once'):
        part = report['speed'][f'sentences, {way}']
        assert (part['n'], part['within'], part['refused']) == ((4, 2, 0) if asked else (2, 2, 0))


def test_a_timed_answer_that_differs_fails(check: Run) -> None:
    """Given a service that answers one three-word question otherwise from its second asking, when it is timed, then
    the check says so."""

    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        text = a8.text_of(url)
        if times and len(text.split()) == 3 and a8.wanted(text)[0] == a8.KINDS[3]:
            body['hits'].reverse()
        return 200, body

    check.front.change = change

    _, report = check('--passes', '1')

    assert [failure for failure in report['failures'] if failure.endswith('asked again, another answer')]


@pytest.mark.parametrize('slow', [1, 2])
def test_95_of_100_within_1_s_is_held_for_four_people_with_pauses(check: Run, slow: int) -> None:
    """Given one or two of the 20 questions of three words slower than 1 s when four ask, when the check runs, then
    only two are too many; the same questions asked without a pause are reported and no failure."""
    held: list[str] = []

    def seconds(text: str, beside: bool) -> float:
        if not beside or len(text.split()) != 3 or a8.wanted(text)[0] != a8.KINDS[3]:
            return 0.002
        if text not in held and len(held) < slow:
            held.append(text)
        return 1.001 if text in held else 1.0

    check.seconds = seconds

    status, report = check('--passes', '1')

    failed = [f'{THREE}: 18 of 20 answered within 1 s, under 95 of 100'] if slow == 2 else []
    assert (bool(status), report['failures']) == (bool(failed), failed)
    assert report['speed']['longer questions, four at once']['within'] == 20 - slow


def test_a_503_in_a_timed_part_counts_as_not_within(check: Run) -> None:
    def change(url: str, times: int, body: Body) -> tuple[int, Body]:
        text = a8.text_of(url)
        busy = times and len(text.split()) == 3 and a8.wanted(text)[0] == a8.KINDS[3]
        return (503 if busy else 200), body

    check.front.change = change

    _, report = check('--passes', '1')

    part = report['speed']['longer questions, one client']
    assert (part['within'], part['refused']) == (0, a8.FEW)
    failed = f'{THREE}: 0 of 20 answered within 1 s, under 95 of 100'
    assert failed in report['failures']
    assert not [failure for failure in report['failures'] if failure.startswith('longer questions')]


def test_the_first_question_after_the_start_is_reported_and_not_judged(check: Run) -> None:
    """Given a first answer of 30 s, when the check runs, then it passes and reports it."""
    asked: list[str] = []

    def seconds(text: str, _beside: bool) -> float:
        asked.append(text)
        return 30.0 if len(asked) == 1 else 0.002

    check.seconds = seconds

    status, report = check('--passes', '1')

    assert (status, report['failures']) == (0, [])
    assert report['first_after_start'] == {'q': asked[0], 'status': 200, 'ms': 30000.0}
