# pyright: reportAny=false, reportExplicitAny=false
"""The comparison of the registry routes with the export (#165).

The service here is the real one over the committed fixtures; a fake answer is one of its answers with a change planted
in it on the way to the script. The reader is held by literals read from the fixture and from the small export written
here.
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING
from typing import Any
from typing import cast
from typing import final
from typing import override
import zipfile

from defusedxml import DefusedXmlException
import pytest

from oncospec import service
from scripts import compare_registry_routes as cr
from scripts import registry_reader as rd
from tests.service_support import load_fixture_state
from tests.service_support import load_registry_state
from tests.service_support import serving
from tests.store_support import CADSR_FIXTURE

if TYPE_CHECKING:
    from collections.abc import Callable
    from collections.abc import Iterator
    from pathlib import Path

    from tests.service_support import Reader
    from tests.store_support import Database

type Change = Callable[[dict[str, Any]], None]
MEMBER = 'cde_xml_20260701000000_1.xml'


def zipped(path: Path, members: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, held in members.items():
            archive.writestr(name, held)
    return path


@pytest.fixture(scope='module')
def export_zip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    members = sorted(CADSR_FIXTURE.glob('*.xml'), key=lambda path: int(path.stem.rsplit('_', 1)[1]))
    return zipped(tmp_path_factory.mktemp('cadsr') / 'export.zip', {each.name: each.read_bytes() for each in members})


@pytest.fixture(scope='module')
def export(export_zip: Path) -> rd.Export:
    return rd.read(export_zip)


@pytest.fixture
def served(database: Database, reader: Reader, tmp_path: Path) -> Iterator[str]:
    """The service over the NCIt fixture and the caDSR fixture, both current."""
    del reader
    _ = load_fixture_state(database, tmp_path)
    _ = load_registry_state(database, tmp_path)
    with serving(service.create_app()) as port:
        yield f'http://127.0.0.1:{port}'


def run(export_zip: Path, served: str, tmp_path: Path, *options: str) -> tuple[int, dict[str, Any]]:
    report = tmp_path / 'report.json'
    code = cr.main([str(export_zip), str(report), '--base-url', served, *options])
    return code, json.loads(report.read_text(encoding='utf-8'))


def planted(monkeypatch: pytest.MonkeyPatch, path: str, change: Change) -> None:
    """Every answer to a request that holds `path` reaches the script changed."""
    get = cr.Service.get

    def changed(self: cr.Service, request: str) -> tuple[int, object]:
        status, body = get(self, request)
        if path in request:
            change(cast('dict[str, Any]', body))
        return status, body

    monkeypatch.setattr(cr.Service, 'get', changed)


# The reader against the fixture.


def test_the_reader_counts_the_fixtures_rows_and_its_repeated_pairs(export: rd.Export) -> None:
    assert export.version == '2026-07-01'
    assert (export.rows, export.repeated, len(export.entries['data elements'])) == (38, 2, 36)
    assert export.limits['repeated-row'] == ('6931104', '1')
    assert export.versions_of('2178126') == ['1', '2']
    assert export.limits['most-versions'] == ('2178126', '1')


def test_the_sample_holds_each_limit_case_of_the_fixture(export: rd.Export) -> None:
    assert export.limits['compound-code: value meaning'] == ('6762857', '1')
    assert export.limits['unequal-lists'] in export.sample
    assert set(export.limits.values()) <= set(export.sample)
    assert 'missing: /ORIGIN' in export.limits
    assert {f'longest-used-by: {kind}' for kind in rd.PARTS} <= set(export.limits)


def test_the_drawn_sample_is_the_data_elements_of_the_lowest_hash(export_zip: Path, export: rd.Export) -> None:
    every = sorted(export.entries['data elements'], key=rd.rank)
    assert rd.read(export_zip, 3).drawn == every[:3]


def test_every_field_of_a_row_is_served_the_schemes_name_and_context_by_b7_alone(export: rd.Export) -> None:
    found = cast('dict[str, Any]', rd.coverage(export))
    assert (found['served'], found['servedByNoRoute']) == (found['fields'], {})
    scheme = '/CLASSIFICATIONSLIST/ClassificationScheme'
    others = set[str]().union(*(paths for route, paths in rd.served_paths().items() if route != 'B7'))
    only = {f'{scheme}/{tag}' for tag in ('PreferredName', 'ContextName', 'ContextVersion')}
    assert only <= rd.served_paths()['B7'] - others


def scheme(public_id: str, version: str, name: str, context: str = 'NCI') -> str:
    held = f'<PublicId>{public_id}</PublicId><Version>{version}</Version><PreferredName>{name}</PreferredName>'
    held += f'<ContextName>{context}</ContextName>'
    return f'<CLASSIFICATIONSLIST_ITEM><ClassificationScheme>{held}</ClassificationScheme></CLASSIFICATIONSLIST_ITEM>'


def listed_row(public_id: str, extra: str) -> str:
    return f'<DataElement><PUBLICID>{public_id}</PUBLICID><VERSION>1</VERSION>{extra}</DataElement>'


def test_a_list_counts_each_data_element_once_in_the_contracts_order(tmp_path: Path) -> None:
    twice = scheme('5', '10', 'alpha') + scheme('5', '10', 'alpha') + scheme('5', '2.31', 'alpha')
    rows = listed_row(
        '1', f'<WORKFLOWSTATUS>b</WORKFLOWSTATUS><CLASSIFICATIONSLIST>{twice}</CLASSIFICATIONSLIST>'
    ) + listed_row('2', '<WORKFLOWSTATUS>B</WORKFLOWSTATUS><CONTEXTNAME> x </CONTEXTNAME>')
    rows += listed_row('3', f'<CLASSIFICATIONSLIST>{scheme("5", "10", "alpha")}</CLASSIFICATIONSLIST>')

    read = rd.read(zipped(tmp_path / 'lists.zip', {MEMBER: f'<DataElementsList>{rows}</DataElementsList>'.encode()}))

    assert read.listed('workflowStatuses') == [{'value': 'B', 'count': 1}, {'value': 'b', 'count': 1}]
    assert read.listed('contexts') == [{'name': ' x ', 'count': 1}]
    named = {'id': '5', 'name': 'alpha', 'context': {'name': 'NCI'}}
    assert read.listed('classificationSchemes') == [
        {**named, 'version': '2.31', 'count': 1},
        {**named, 'version': '10', 'count': 2},
    ]
    assert dict(read.without) == {
        'contexts': 2,
        'workflowStatuses': 1,
        'registrationStatuses': 3,
        'classificationSchemes': 1,
    }
    assert read.conflicts == {}


@pytest.mark.parametrize(('name', 'context'), [('beta', 'NCI'), ('alpha', 'CTEP')])
def test_a_scheme_written_with_two_names_or_contexts_is_reported(tmp_path: Path, name: str, context: str) -> None:
    rows = listed_row('1', f'<CLASSIFICATIONSLIST>{scheme("5", "1", "alpha")}</CLASSIFICATIONSLIST>')
    rows += listed_row('2', f'<CLASSIFICATIONSLIST>{scheme("5", "1", name, context)}</CLASSIFICATIONSLIST>')

    read = rd.read(zipped(tmp_path / 'twice.zip', {MEMBER: f'<DataElementsList>{rows}</DataElementsList>'.encode()}))

    assert read.conflicts == {'classification-schemes': 1}


ROWS = b"""<DataElementsList><DataElement num="1">
<PUBLICID>7</PUBLICID><VERSION>1</VERSION><LONGNAME> Seven </LONGNAME><CONTEXTNAME>NCI</CONTEXTNAME>
<VALUEDOMAIN><PublicId>8</PublicId><Version>2</Version><Datatype> </Datatype>
<PermissibleValues><PermissibleValues_ITEM>
<VALIDVALUE>yes</VALIDVALUE><VMPUBLICID>9</VMPUBLICID><VMVERSION>1</VMVERSION>
<MEANINGCONCEPTS>C1,C45255::22,free</MEANINGCONCEPTS><MEANINGCONCEPTORIGIN>NCI Thesaurus</MEANINGCONCEPTORIGIN>
<MEANINGCONCEPTDISPLAYORDER>2,1,0</MEANINGCONCEPTDISPLAYORDER>
</PermissibleValues_ITEM></PermissibleValues></VALUEDOMAIN>
</DataElement></DataElementsList>"""


def active(code: str) -> dict[str, object]:
    return {'status': 'active', 'of': code}


def test_the_reader_keeps_text_as_written_and_leaves_out_what_is_blank(tmp_path: Path) -> None:
    row = rd.read(zipped(tmp_path / 'small.zip', {MEMBER: ROWS})).sample['7', '1']
    assert rd.data_element(row, rd.SUMMARY) == {
        'id': '7',
        'version': '1',
        'longName': ' Seven ',
        'context': {'name': 'NCI'},
        'valueDomain': {'id': '8', 'version': '2'},
    }


def test_lists_of_unequal_length_are_not_paired_and_only_references_are_checked(tmp_path: Path) -> None:
    row = rd.read(zipped(tmp_path / 'small.zip', {MEMBER: ROWS})).sample['7', '1']
    value = rd.permissible_value(rd.values_of(row)[0], active)
    assert value['meaning'] == {
        'id': '9',
        'version': '1',
        'limits': ['unequal-lists'],
        'origins': 'NCI Thesaurus',
        'concepts': [
            {'system': 'unknown', 'code': 'C1', 'role': 'value meaning', 'order': '2', 'limits': ['no-origin']},
            {
                'system': 'unknown',
                'code': 'C45255::22',
                'role': 'value meaning',
                'order': '1',
                'limits': ['no-origin', 'compound'],
            },
            {'system': 'unknown', 'code': 'free', 'role': 'value meaning', 'order': '0', 'limits': ['no-origin']},
        ],
    }


def test_the_reader_refuses_an_entity(tmp_path: Path) -> None:
    hostile = b'<!DOCTYPE d [<!ENTITY a "aaaa">]><DataElementsList><DataElement>&a;</DataElement></DataElementsList>'
    with pytest.raises(DefusedXmlException):
        _ = rd.read(zipped(tmp_path / 'hostile.zip', {MEMBER: hostile}))


@pytest.mark.parametrize(
    ('members', 'said'),
    [
        ({'rows.xml': b'<DataElementsList/>'}, 'do not name one day'),
        ({MEMBER: b'<DataElementsList><Other/></DataElementsList>'}, 'a Other among the rows'),
    ],
)
def test_the_reader_stops_at_what_is_no_export(tmp_path: Path, members: dict[str, bytes], said: str) -> None:
    with pytest.raises(SystemExit, match=said):
        _ = rd.read(zipped(tmp_path / 'other.zip', members))


# The script against the service.


def test_a_service_that_answers_as_the_export_reads_passes(export_zip: Path, served: str, tmp_path: Path) -> None:
    code, report = run(export_zip, served, tmp_path)

    assert (code, report['failures']) == (0, [])
    routes = report['routes']
    for route in ('B2 versions', 'B2 summary', 'B2 full', 'B4', 'B14 related', 'B14 related-counts'):
        assert routes[route]['equal'] == routes[route]['compared'] > 0
    for kind in rd.PARTS:
        assert routes[f'B3 {kind}']['equal'] == routes[f'B3 {kind}']['compared'] > 0
        assert routes[f'B3 {kind} used-by']['compared'] > 0
    for name in rd.LISTS:
        assert routes[f'B7 {name}'] == {'compared': 1, 'equal': 1}
    assert report['sample']['limitCases']['repeated-row'] == '6931104@1'


def element(body: dict[str, Any]) -> dict[str, Any]:
    return body['dataElement']


def first_concept(body: dict[str, Any]) -> dict[str, Any] | None:
    return next((value['meaning']['concepts'][0] for value in body['values'] if 'concepts' in value['meaning']), None)


def checked_otherwise(body: dict[str, Any]) -> None:
    if (concept := first_concept(body)) is not None and 'check' in concept:
        concept['check'] = {'status': 'retired'}


def reversed_values(body: dict[str, Any]) -> None:
    body['values'].reverse()


def twice(body: dict[str, Any]) -> None:
    if 'related' in body:
        body['related'] = body['related'][:1] * len(body['related'])


def other_word(body: dict[str, Any]) -> None:
    for entry in body.get('related', []):
        entry['valueDomain']['word'] = 'not-a-word'


def one_more(body: dict[str, Any]) -> None:
    body['total'] += 1


def one_without(body: dict[str, Any]) -> None:
    body['without'] += 1


PLANTED: list[tuple[str, Change, str]] = [
    ('view=full', lambda body: element(body).update(invented='x'), 'B2 full .*invented'),
    ('view=summary', lambda body: element(body).pop('longName'), 'B2 summary .*longName'),
    ('view=summary', lambda body: element(body).update(version=1), 'B2 summary .*version'),
    ('/versions', lambda body: body['versions'].pop(), 'B2 versions .*length'),
    ('view=full', lambda body: body['state'].update(version='2000-01-01'), 'B2 full .*state.version'),
    ('view=full', lambda body: body['license'].update(attribution=''), 'B2 full .*attribution'),
    ('/permissible-values', checked_otherwise, 'B4 .*check'),
    ('/permissible-values', reversed_values, r'B4 .*values\[0\]'),
    ('/permissible-values', lambda body: body['checkedAgainst'].pop('license'), 'B4 .*checkedAgainst.license'),
    ('/permissible-values', lambda body: body.update(next='/elsewhere'), 'B4 paging '),
    ('/registry/object-classes/', lambda body: body.pop('checkedAgainst', None), 'B3 object-classes .*checkedAgainst'),
    ('/used-by', lambda body: body['usedBy'].pop(), 'used-by paging .*entries'),
    ('/used-by', one_more, 'used-by .*total'),
    ('/related-counts', one_more, 'B14 related-counts .*total'),
    ('/related', twice, 'B14 related .*entries'),
    ('/related', other_word, 'B14 related .*words'),
    ('/related', lambda body: body.pop('own', None), 'B14 related.*own'),
    ('/contexts', lambda body: body['contexts'][0].update(count=0), r'B7 contexts .*contexts\[0\].count'),
    ('/workflow-statuses', lambda body: body['workflowStatuses'].reverse(), r'B7 workflowStatuses .*\[0\].value'),
    ('/registration-statuses', one_without, 'B7 registrationStatuses .*without'),
    ('/classification-schemes', lambda body: body['classificationSchemes'][0].pop('context'), 'B7 .*context'),
    ('/classification-schemes', lambda body: body['classificationSchemes'].pop(), 'B7 classificationSchemes .*length'),
]


@pytest.mark.parametrize('fault', PLANTED, ids=[re.sub(r'[^A-Za-z0-9]+', '-', said) for _, _, said in PLANTED])
def test_a_planted_difference_is_named_and_fails_the_run(
    export_zip: Path,
    served: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fault: tuple[str, Change, str],
) -> None:
    path, change, named = fault
    planted(monkeypatch, path, change)

    code, report = run(export_zip, served, tmp_path)

    assert code == 1
    assert report['failureCount'] == len(report['failures'])
    assert any(re.search(named, failure) for failure in report['failures']), report['failures'][:5]


def test_an_answer_that_is_not_200_is_a_failure(
    export_zip: Path, served: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    get = cr.Service.get

    def failing(self: cr.Service, request: str) -> tuple[int, object]:
        return (500, None) if '/permissible-values' in request else get(self, request)

    monkeypatch.setattr(cr.Service, 'get', failing)

    code, report = run(export_zip, served, tmp_path)

    assert code == 1
    assert any(re.search('B4 .*status: expected 200, served 500', failure) for failure in report['failures'])


def test_the_times_of_every_route_are_measured_with_one_client_and_four(
    export_zip: Path, served: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cr, 'READ_LIMIT', 60_000.0)
    monkeypatch.setattr(cr, 'RELATED_LIMIT', 60_000.0)

    code, report = run(export_zip, served, tmp_path, '--time')

    assert (code, report['failures']) == (0, [])
    measured = report['milliseconds']
    assert {
        'B4, 1 at once',
        'B4, 4 at once',
        'B7 contexts, 4 at once',
        'B14 related, 1 at once',
        'B2 versions, 4 at once',
    } <= set(measured)
    assert 'routes' not in report


def test_a_percentile_over_the_limit_fails_the_run(
    export_zip: Path, served: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cr, 'READ_LIMIT', 0.0)
    monkeypatch.setattr(cr, 'RELATED_LIMIT', 60_000.0)

    code, report = run(export_zip, served, tmp_path, '--time')

    assert code == 1
    assert any(failure.startswith('B2 full, 1 at once: p95') for failure in report['failures'])
    assert not any(failure.startswith('B14') for failure in report['failures'])


# What a reference's check should say, asked of the terminology routes.

STATE = {'terminology': 'ncit', 'version': '99'}


@final
class Terminology(cr.Service):
    """The terminology routes, answered from what a test writes."""

    def __init__(self, concept: tuple[int, object], replacements: tuple[int, object]) -> None:
        super().__init__('http://127.0.0.1:1')
        self.concept: tuple[int, object] = concept
        self.replaced: tuple[int, object] = replacements

    @override
    def get(self, path: str) -> tuple[int, object]:
        if path == '/terminology':
            return 200, {'terminologies': [{'terminology': 'ncit', 'current': '99'}]}
        if path.endswith('/top-concepts'):
            return 200, {'state': STATE, 'license': 'plain'}
        return self.concept

    @override
    def post(self, path: str, body: dict[str, object]) -> tuple[int, object]:
        del path, body
        return self.replaced


RETIRED: tuple[int, object] = (200, {'concept': {'code': 'C1', 'deprecated': True}})
UNASKED: tuple[int, object] = (500, {})
UNAVAILABLE: tuple[int, object] = (503, {})


def test_a_retired_code_is_told_with_what_replaced_it_and_the_history_s_licence() -> None:
    answer = {'license': 'history', 'results': [{'replacements': [{'code': 'C2'}]}]}
    release = cr.Release(Terminology(RETIRED, (200, answer)))

    check = release.check('C1')

    assert check == {'status': 'retired', 'replacements': [{'code': 'C2'}]}
    assert release.against([{'check': check}])['license'] == 'history'
    assert release.against([{'check': {'status': 'active'}}])['license'] == 'plain'


def test_a_release_without_a_history_file_names_no_replacements() -> None:
    release = cr.Release(Terminology(RETIRED, (404, {'type': '/problems/history-not-published'})))

    assert release.check('C1') == {'status': 'retired'}


def test_a_code_the_release_lacks_is_absent_and_one_it_holds_is_active() -> None:
    absent = cr.Release(Terminology((404, {'type': '/problems/unknown-concept'}), UNASKED))
    held = cr.Release(Terminology((200, {'concept': {'code': 'C1'}}), UNASKED))

    assert (absent.check('C1'), held.check('C1')) == ({'status': 'absent'}, {'status': 'active'})


@pytest.mark.parametrize(
    ('concept', 'replacements', 'said'),
    [(UNAVAILABLE, UNAVAILABLE, 'answered 503'), (RETIRED, UNAVAILABLE, 'replacements of C1 answered 503')],
)
def test_a_terminology_route_that_fails_stops_the_run(
    concept: tuple[int, object], replacements: tuple[int, object], said: str
) -> None:
    release = cr.Release(Terminology(concept, replacements))

    with pytest.raises(SystemExit, match=said):
        _ = release.check('C1')


def test_without_a_current_release_nothing_can_be_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    def listed(self: Terminology, path: str) -> tuple[int, object]:
        del self, path
        return 200, {'terminologies': []}

    monkeypatch.setattr(Terminology, 'get', listed)

    with pytest.raises(SystemExit, match='no current NCIt release'):
        _ = cr.Release(Terminology(UNASKED, UNASKED))
