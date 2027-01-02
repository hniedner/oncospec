# pyright: reportAny=false, reportExplicitAny=false
"""`python -m scripts.check_s4 <ncit-state-dir> <cadsr-state-dir> <report.json> [--passes N] [--page N]` (#34): S4's
join on the loaded states, its query set fixed by rule, checked against the reference and timed.

The states are the tests' own: the NCIt fixture with C3262 and C4817 added as concepts (they have closure rows and no
parent, so they are the only roots; the fixture has none), and the caDSR fixture with concept usage lines that make
each rule of the query set decide (`_lines` says how).

Contract with the script: it calls `oncospec.queries.usage` and `reference_queries.UsageReference.usage` through
those attributes (the store with `code` as the fourth positional argument, as the signature has it), and times a page
with `time.perf_counter`. Times here come from a clock the test makes, which moves only when the store is asked: no
real time is asserted.

Not seen: the full states (that run is recorded by hand), and real durations.
"""

from dataclasses import asdict
from dataclasses import replace
import json
import time
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import NamedTuple
from typing import final

import pytest

from oncospec import queries
from oncospec.store import ROLES
from scripts import check_s4
from scripts.reference_queries import UsageReference
from tests.service_support import sql
from tests.store_support import build_state
from tests.store_support import replace_file
from tests.usage_support import ALL
from tests.usage_support import OBJECT_CLASS
from tests.usage_support import PROPERTY
from tests.usage_support import REPRESENTATION
from tests.usage_support import VALUE_MEANING
from tests.usage_support import Line
from tests.usage_support import build_usage_state
from tests.usage_support import load_state
from tests.usage_support import use_line

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from oncospec.queries import UsagePage
    from tests.store_support import Database

WORST_ROOT: Final = 'C4817'
"""9 data elements below it; C3262, another root, has 4 (on 10 lines, and 7 more on lines not NCIt's)."""
TIED_ROOT: Final = 'C10000'
"""A root with the worst root's descendants, so its 9 data elements: first of the two as text, second by number."""
UNUSED_ROOT: Final = 'C99999'
"""A root no data element uses, the last of the roots as text."""
NEOPLASM: Final = 'C3262'
TEN: Final = (
    'C3263',
    'C3264',
    'C4835',
    'C6621',
    'C6622',
    'C8495',
    'C9292',
    'C13111',
    'C15368',
    'C8801',
)
"""Nine codes on 3 data elements each; the tenth place is a tie at 2 between C8801 and C12578, won by the number."""
NO_USE: Final = 'C3810'
"""The lowest concept no data element uses, with its descendants or without."""
USED_BELOW: Final = 'C100'
"""A root below C3810 that no data element uses directly, but one uses its descendant C2991: no code with no use."""
NO_DESCENDANTS: Final = 'C2991'
"""The lowest code with uses and no descendants (one data element)."""
UNKNOWN: Final = {'codes': 2, 'lines': 6}

type Query = tuple[str, bool, frozenset[str]]

FIXED: Final[set[Query]] = {
    (NO_USE, True, ALL),
    (NO_DESCENDANTS, True, ALL),
    (WORST_ROOT, True, ALL),
    (NEOPLASM, True, ALL),
    *((NEOPLASM, True, frozenset({role})) for role in ROLES),
    *((code, below, ALL) for code in TEN for below in (True, False)),
}
"""The whole query set."""


def _on(code: str, count: int, *, ncit: bool = True, first: int = 1) -> list[Line]:
    """`count` data elements, one line each, using `code` (a representation)."""
    return [
        use_line(code, REPRESENTATION, ('7', '1'), (f'{code.lstrip("C")}{first + place:02}', '1'), ncit=ncit)
        for place in range(count)
    ]


def _lines() -> list[Line]:
    """Data elements per code, so that: the worst root is decided by data elements (not lines, and not lines that are
    no NCIt reference); the ten by data elements with a tie broken by number; C27291, on 5 data elements but no NCIt
    reference, and the two codes the release lacks, on more than any other, are not among them."""
    plain = [
        line
        for code in ('C3264', 'C4835', 'C6621', 'C6622', 'C8495', 'C9292', 'C13111', 'C15368')
        for line in _on(code, 3)
    ]
    # C3263: three data elements with 2, 6 and 1 uses.
    roles = (OBJECT_CLASS, PROPERTY, VALUE_MEANING)
    many = [
        use_line('C3263', roles[place % 3], (str(10 + place), '1'), (element, '1'))
        for element, count in (('326301', 2), ('326302', 6), ('326303', 1))
        for place in range(count)
    ]
    # C12578: two data elements on 5 lines.
    tied = _on('C8801', 2) + _on('C12578', 2)
    tied += [use_line('C12578', PROPERTY, (str(20 + place), '1'), ('1257801', '1')) for place in range(3)]
    rare = _on(NEOPLASM, 1) + _on(NO_DESCENDANTS, 1)
    ignored = _on(NO_USE, 7, ncit=False) + _on('C27291', 5, ncit=False)
    unknown = _on('C888888', 1) + _on('C999999', 5)
    return plain + many + tied + rare + ignored + unknown


@pytest.fixture
def states(database: Database, tmp_path: Path) -> None:
    """The two states built into `tmp_path / 'ncit'` and `tmp_path / 'cadsr'`, loaded and current."""
    ncit = build_state(tmp_path / 'ncit')
    concepts = (ncit / 'concepts.jsonl').read_bytes()
    first = json.loads(concepts.splitlines()[0])
    roots = (NEOPLASM, WORST_ROOT, TIED_ROOT, UNUSED_ROOT, USED_BELOW)
    added = ''.join(json.dumps({**first, 'code': code}) + '\n' for code in roots)
    replace_file(ncit, 'concepts.jsonl', concepts + added.encode())
    closure = (ncit / 'closure.jsonl').read_bytes()
    rows = [json.loads(line) for line in closure.splitlines()]
    tied = ''.join(json.dumps({**row, 'ancestor': TIED_ROOT}) + '\n' for row in rows if row['ancestor'] == WORST_ROOT)
    below = json.dumps({'ancestor': USED_BELOW, 'descendant': NO_DESCENDANTS, 'depth': 1}) + '\n'
    replace_file(ncit, 'closure.jsonl', closure + tied.encode() + below.encode())
    _ = load_state(database, ncit)
    _ = load_state(database, build_usage_state(tmp_path / 'cadsr', _lines()))


def run(tmp_path: Path, *extra: str) -> tuple[int, dict[str, Any]]:
    """The script's exit status and its report."""
    report = tmp_path / 'report.json'
    status = check_s4.main([str(tmp_path / 'ncit'), str(tmp_path / 'cadsr'), str(report), *extra])
    written = json.loads(report.read_text(encoding='utf-8'))
    assert {'queries', 'all', 'failures', 'machine'} <= set(written), f'the report holds {sorted(written)}'
    return status, written


def asked_of(entry: dict[str, Any]) -> Query:
    return entry['code'], entry['descendants'], frozenset(entry['roles'])


def query(report: dict[str, Any], code: str, *, descendants: bool, roles: frozenset[str] = ALL) -> dict[str, Any]:
    found = [entry for entry in report['queries'] if asked_of(entry) == (code, descendants, roles)]
    assert len(found) == 1, f'{code} {descendants} {sorted(roles)}: {len(found)} entries'
    return found[0]


class Call(NamedTuple):
    code: str
    descendants: bool
    roles: frozenset[str]
    after: tuple[str, str] | None
    limit: int


@final
class Store:
    """`queries.usage` with each call recorded, moving a clock by `seconds(call, earlier)` for it (`earlier` the times
    the same call was made before), its answer passed through `tamper`."""

    MOST: Final = 2000
    """More calls than a run on these states needs (some hundred pages of one, 3 times each): a walk that does not end
    fails here instead of hanging."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[Call] = []
        self.now: float = 0.0
        self.seconds: Callable[[Call, int], float] = lambda _call, _earlier: 0.299
        self.tamper: Callable[[Call, UsagePage], UsagePage] = lambda _call, page: page
        original = queries.usage

        async def usage(*args: Any, **options: Any) -> UsagePage:  # noqa: ANN401
            call = Call(
                args[3],
                options['descendants'],
                options.get('roles', ALL),
                options.get('after'),
                options['limit'],
            )
            if len(self.calls) >= self.MOST:
                pytest.fail('the check keeps asking the store for pages: its walk does not end')
            self.now += self.seconds(call, self.calls.count(call))
            self.calls.append(call)
            return self.tamper(call, await original(*args, **options))

        monkeypatch.setattr(queries, 'usage', usage)
        monkeypatch.setattr(time, 'perf_counter', lambda: self.now)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch) -> Store:
    return Store(monkeypatch)


# --- the query set and the report ---


def test_the_check_asks_the_query_set_its_rules_fix_and_passes(states: None, tmp_path: Path) -> None:
    """Given the loaded states, when the check runs, then it asks: the root whose code and descendants the most data
    elements use (of two with as many, the lower code number), with descendants; C3262 with descendants for all roles
    and each; the ten codes on the most data elements directly, each with and without descendants; a code with no use
    and one with uses but no descendants, both with descendants. The report names the two states and the limit, lists
    the ten, counts the codes marked NCIt's that the release lacks and their lines, names the machine with its load
    averages (1, 5 and 15 minutes) at the start, before the passes and after them, and lists no failure."""
    del states
    status, report = run(tmp_path, '--passes', '1')

    assert report['failures'] == []
    assert {asked_of(entry) for entry in report['queries']} == FIXED
    assert report['states'] == {'ncit': '26.09d', 'cadsr': '2026-07-01'}
    assert report['limit_ms'] == 300.0
    assert sorted(report['most_used']) == sorted(TEN)
    assert report['unknown'] == UNKNOWN
    assert set(report['machine']) == {'platform', 'cpus', 'postgresql', 'load'}
    assert set(report['machine']['load']) == {'start', 'before', 'after'}
    assert all(len(load) == 3 and min(load) >= 0 for load in report['machine']['load'].values())
    assert report['machine']['postgresql'].startswith('PostgreSQL')
    assert status == 0


@pytest.mark.parametrize(('page', 'pages'), [(None, 1), (4, 3), (1, 9)])
def test_each_query_is_walked_to_the_end_once_to_warm_up_and_once_a_pass(
    states: None, tmp_path: Path, store: Store, page: int | None, pages: int
) -> None:
    """Given 9 data elements below the worst root, when the check runs, by default with 5 passes and pages of 100, then
    the report gives each query's pages and total, one time a page a pass, and the store is asked for each page once
    more than that."""
    del states
    options = [] if page is None else ['--page', str(page), '--passes', '2']
    passes, limit = (5, 100) if page is None else (2, page)

    status, report = run(tmp_path, *options)

    assert status == 0, report['failures']
    assert (report['passes'], report['page']) == (passes, limit)
    worst = query(report, WORST_ROOT, descendants=True)
    assert (worst['total'], worst['pages'], worst['n']) == (9, pages, pages * passes)
    assert {call.limit for call in store.calls} == {limit}
    assert {store.calls.count(call) for call in store.calls} == {passes + 1}
    assert report['all']['n'] == sum(entry['n'] for entry in report['queries'])


def test_the_report_gives_each_querys_largest_entry_by_its_uses_and_its_bytes_as_json(
    states: None, tmp_path: Path, store: Store
) -> None:
    """Given C3263 on three data elements with 2, 6 and 1 uses, then its largest entry has 6 uses and the bytes of
    that entry as JSON (compact or spaced); a query with no entry has 0 and 0."""
    del states
    sizes: dict[tuple[str, str], int] = {}
    spaced: dict[tuple[str, str], int] = {}

    def measure(call: Call, page: UsagePage) -> UsagePage:
        if (call.code, call.descendants) == ('C3263', False):
            for entry in page.entries:
                sizes[entry.data_element] = len(json.dumps(asdict(entry), separators=(',', ':')).encode())
                spaced[entry.data_element] = len(json.dumps(asdict(entry)).encode())
        return page

    store.tamper = measure
    _, report = run(tmp_path, '--passes', '1')

    largest = query(report, 'C3263', descendants=False)['largest']
    assert largest['uses'] == 6
    assert max(sizes.values()) <= largest['bytes'] <= max(spaced.values())
    unused = [entry['largest'] for entry in report['queries'] if entry['code'] == NO_USE]
    assert unused[0] == {'uses': 0, 'bytes': 0}


# --- what fails ---


def _one(call: Call, *, after_first: bool) -> bool:
    """A page of the worst root's query: the first, or a later one."""
    return call.code == WORST_ROOT and (call.after is not None) is after_first


def _entry_dropped(call: Call, page: UsagePage) -> UsagePage:
    return replace(page, entries=page.entries[1:]) if _one(call, after_first=True) else page


def _total_one_more(call: Call, page: UsagePage) -> UsagePage:
    return replace(page, total=page.total + 1) if call.code == WORST_ROOT else page


def _key_lost(call: Call, page: UsagePage) -> UsagePage:
    return replace(page, after=None) if _one(call, after_first=False) else page


DIFFERENCES: Final = {
    'an entry dropped': _entry_dropped,
    'the total one more': _total_one_more,
    'the next key lost': _key_lost,
}


@pytest.mark.parametrize('difference', DIFFERENCES)
def test_a_page_that_differs_from_the_reference_fails_naming_the_code(
    states: None, tmp_path: Path, store: Store, difference: str
) -> None:
    del states
    store.tamper = DIFFERENCES[difference]

    status, report = run(tmp_path, '--page', '4', '--passes', '1')

    assert any(WORST_ROOT in failure for failure in report['failures']), report['failures']
    assert status == 1


def test_a_differing_page_is_named_by_its_place_and_the_key_it_was_asked_after(
    states: None, tmp_path: Path, store: Store
) -> None:
    """Given the store dropping the uses of an entry on the worst root's second page of four, so the counts stay right,
    then the one failure names the query, page 2 and the key of the first page's last data element."""
    del states
    key = ('662101', '1')

    def uses_dropped(call: Call, page: UsagePage) -> UsagePage:
        if (call.code, call.after) != (WORST_ROOT, key):
            return page
        return replace(page, entries=[replace(page.entries[0], uses=[]), *page.entries[1:]])

    store.tamper = uses_dropped

    status, report = run(tmp_path, '--page', '4', '--passes', '1')

    assert report['failures'] == [
        f'{WORST_ROOT} with descendants, all roles: page 2 is not the reference page after {key}'
    ]
    assert status == 1


def test_a_walk_the_store_never_ends_is_given_up_and_fails_naming_the_code(
    states: None, tmp_path: Path, store: Store
) -> None:
    """Given the store answering the worst root's first page whatever key it is asked after, so no page is the last,
    then the check ends and fails, saying a data element came twice."""
    del states
    first: list[UsagePage] = []

    def first_page_always(call: Call, page: UsagePage) -> UsagePage:
        if call.code != WORST_ROOT:
            return page
        if call.after is None:
            first[:] = [page]
        return first[0]

    store.tamper = first_page_always

    status, report = run(tmp_path, '--page', '4', '--passes', '1')

    expected = f'{WORST_ROOT} with descendants, all roles: a data element is on more than one page'
    assert expected in report['failures'], report['failures']
    assert status == 1


def _first_again(first: list[Any]) -> Callable[[Call, UsagePage], UsagePage]:
    """The worst root's later pages begin with the first page's first entry again: the counts stay right."""

    def tamper(call: Call, page: UsagePage) -> UsagePage:
        if call.code != WORST_ROOT:
            return page
        if call.after is None:
            first[:] = page.entries[:1]
            return page
        return replace(page, entries=[*first, *page.entries[1:]])

    return tamper


@pytest.mark.parametrize('fault', ['the total is not the number of entries', 'a data element on two pages'])
def test_pages_that_do_not_add_up_or_repeat_a_data_element_fail_though_both_sides_agree(
    states: None, tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    """Given the store and the reference wrong alike, so no page differs, when the check runs, then it exits 1 and a
    failure names the code."""
    del states
    repeated = fault == 'a data element on two pages'
    store.tamper = _first_again([]) if repeated else _total_one_more
    reference_tamper = _first_again([]) if repeated else _total_one_more
    original = UsageReference.usage

    def usage(self: UsageReference, code: str, **options: Any) -> UsagePage:  # noqa: ANN401
        call = Call(code, options['descendants'], options.get('roles', ALL), options.get('after'), options['limit'])
        return reference_tamper(call, original(self, code, **options))

    monkeypatch.setattr(UsageReference, 'usage', usage)

    status, report = run(tmp_path, '--page', '4', '--passes', '1')

    assert any(WORST_ROOT in failure for failure in report['failures']), report['failures']
    assert status == 1


@pytest.mark.parametrize('milliseconds', [299, 300])
def test_pages_that_take_no_more_than_300_ms_pass_and_are_reported_in_milliseconds(
    states: None, tmp_path: Path, store: Store, milliseconds: int
) -> None:
    """Given every page taking 299 ms, or exactly 300 ms, then no failure, and each query and the whole report p50,
    p95, p99 and max of that: the limit fails only a p95 over it, as `check_d5` judges its own."""
    del states
    store.seconds = lambda _call, _earlier: milliseconds / 1000
    status, report = run(tmp_path)

    assert (status, report['failures']) == (0, [])
    for entry in [report['all'], *report['queries']]:
        assert [entry[name] for name in ('p50', 'p95', 'p99', 'max')] == [float(milliseconds)] * 4, entry


def test_a_querys_p95_over_300_ms_a_page_fails_naming_it_though_the_p95_of_all_pages_is_within(
    states: None, tmp_path: Path, store: Store
) -> None:
    """Given one query of the set taking 301 ms a page and every other 299 ms, then the run fails naming its code: the
    limit is each query's, not met by the many fast ones."""
    del states
    slow = (NEOPLASM, frozenset({PROPERTY}))
    store.seconds = lambda call, _earlier: 0.301 if (call.code, call.roles) == slow else 0.299

    status, report = run(tmp_path)

    assert report['all']['p95'] == 299.0
    assert [NEOPLASM in failure for failure in report['failures']] == [True], report['failures']
    assert status == 1


def test_the_warm_up_is_not_timed(states: None, tmp_path: Path, store: Store) -> None:
    """Given each page's first answer taking 2 s and the later ones 299 ms, then the run passes."""
    del states
    store.seconds = lambda _call, earlier: 0.299 if earlier else 2.0

    status, report = run(tmp_path, '--passes', '1')

    assert (status, report['failures']) == (0, [])
    assert report['all']['max'] == 299.0


def test_the_help_says_what_the_script_is_for(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv('COLUMNS', '200')

    with pytest.raises(SystemExit) as ended:
        _ = check_s4.main(['--help'])

    assert ended.value.code == 0
    assert "S4's check of the usage join on the loaded states (D5)." in capsys.readouterr().out.splitlines()


# --- the states to check ---


@pytest.mark.parametrize(('directory', 'source'), [('ncit', 'ncit'), ('cadsr', 'cadsr')])
def test_a_state_that_is_not_loaded_stops_the_check_naming_it(
    states: None, tmp_path: Path, directory: str, source: str
) -> None:
    del states
    for name in ('manifest.json', 'release.json'):
        path = tmp_path / directory / name
        if path.exists():
            _ = path.write_text(json.dumps({**json.loads(path.read_bytes()), 'version': '0.0'}), encoding='utf-8')

    with pytest.raises(SystemExit, match=rf'{source}@0\.0 is not loaded'):
        _ = run(tmp_path)


@pytest.mark.parametrize('source', ['ncit', 'cadsr'])
def test_a_state_of_another_table_layout_stops_the_check_naming_the_layout(
    states: None, database: Database, tmp_path: Path, source: str
) -> None:
    del states
    sql(database, f"update oncospec.states set layout = 1 where source = '{source}'")  # noqa: S608

    with pytest.raises(SystemExit, match=rf'{source}@\S+ has table layout 1'):
        _ = run(tmp_path)


@pytest.mark.parametrize('option', ['--passes', '--page'])
def test_a_count_below_one_is_refused_before_anything_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str
) -> None:
    """`--passes 0` would time nothing and `--page 0` is a page no query answers: argparse refuses both, naming the
    option, before a state is read."""
    with pytest.raises(SystemExit) as refused:
        _ = check_s4.main([str(tmp_path / 'ncit'), str(tmp_path / 'cadsr'), str(tmp_path / 'report.json'), option, '0'])

    assert refused.value.code == 2
    assert f'argument {option}: 0: at least 1' in capsys.readouterr().err
    assert not (tmp_path / 'report.json').exists()
