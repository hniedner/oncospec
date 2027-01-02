# pyright: reportAny=false, reportExplicitAny=false
"""The comparison of the registry routes with the export (#165).

The service here is the real one over the committed fixtures; a fake answer is one of its answers with a change planted
in it on the way to the script. The reader is held by literals read from the fixture and from the small export written
here.
"""

from __future__ import annotations

import hashlib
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
from tests.store_support import FIXTURE_VERSION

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
    assert found['byRoute'] == {'B2 full': 45, 'B3': 80, 'B4': 10, 'B7': 9}
    assert found['textsServed'] == found['textsOfAllRows'] == export.fields.total() > 0
    assert found['writtenTwiceDifferently'] == {}
    for tag in ('WORKFLOWSTATUS', 'REGISTRATIONSTATUS', 'CONTEXTNAME', 'CONTEXTVERSION'):
        assert f'/{tag}' in rd.served_paths()['B7']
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


# --- the special cases, chosen from a small export whose every choice can be read off ---


def tag(name: str, *held: str) -> str:
    return f'<{name}>{"".join(held)}</{name}>'


def fact(**held: str) -> str:
    return ''.join(tag(name, value) for name, value in held.items())


def concept(code: str, origin: str = 'NCI Thesaurus', source: str = 'NCI_CONCEPT_CODE') -> str:
    return tag('ConceptDetails_ITEM', fact(PREFERRED_NAME=code, ORIGIN=origin, EVS_SOURCE=source))


def thing(name: str, public_id: str, *concepts: str, title: str = 'thing') -> str:
    """An object class, property or representation."""
    return tag(
        name,
        fact(PublicId=public_id, Version='1', LongName=title),
        tag('ConceptDetails', *concepts) if concepts else '',
    )


def value(meaning: str, codes: str = '', origins: str = '', orders: str = '') -> str:
    held = fact(VALIDVALUE='v', VMPUBLICID=meaning, VMVERSION='1')
    held += fact(MEANINGCONCEPTS=codes, MEANINGCONCEPTORIGIN=origins, MEANINGCONCEPTDISPLAYORDER=orders)
    return tag('PermissibleValues_ITEM', held)


def domain(public_id: str, *held: str) -> str:
    """A value domain with its representation, if any, and its values."""
    others = [each for each in held if not each.startswith('<PermissibleValues_ITEM')]
    values = [each for each in held if each.startswith('<PermissibleValues_ITEM')]
    return tag('VALUEDOMAIN', fact(PublicId=public_id, Version='1'), *others, tag('PermissibleValues', *values))


def data_concept(public_id: str, *held: str) -> str:
    return tag('DATAELEMENTCONCEPT', fact(PublicId=public_id, Version='1'), *held)


def data_row(public_id: str, *held: str, version: str = '1') -> str:
    return tag('DataElement', fact(PUBLICID=public_id, VERSION=version), *held)


def read_rows(tmp_path: Path, *rows: str, drawn: int = 0) -> rd.Export:
    path = tmp_path / f'made-{len(list(tmp_path.iterdir()))}.zip'
    return rd.read(zipped(path, {MEMBER: tag('DataElementsList', *rows).encode()}), drawn)


def test_the_sample_holds_the_data_element_that_shows_each_limit_most(tmp_path: Path) -> None:
    """Given a small export in which one data element has the most, or the only one, of each thing, and another has the
    lowest hash, then that data element stands in the sample for the limit."""
    one, two = concept('C1'), concept('C2')
    nci = 'NCI Thesaurus'
    parts = (thing('ObjectClass', '400', one), thing('Property', '410', one))
    export = read_rows(
        tmp_path,
        # One of each thing, and the lowest hash of all: it stands for no limit.
        data_row(
            '10',
            data_concept('300', *parts),
            domain('200', thing('Representation', '420', one), value('500', 'C1', nci, '0')),
        ),
        data_row('2', data_concept('301', thing('ObjectClass', '401', one, two))),
        data_row('3', data_concept('302', thing('Property', '412', one, two))),
        data_row('4', domain('201', thing('Representation', '421', one, two))),
        data_row('5', domain('202', value('502', 'C1,C2', nci, '1,0'))),
        data_row('6', data_concept('303', thing('Property', '413', concept('C3', source='UMLS_CUI')))),
        data_row('7', data_concept('304', thing('Property', '414', concept('C4', origin='MedDRA', source='MEDDRA')))),
        data_row('8', domain('203', value('503', 'C1', 'MedDRA', '0'))),
        data_row('9', data_concept('305', thing('Property', '415', concept('C5:C6')))),
        data_row('11', data_concept('306', thing('Property', '416', concept('no code')))),
        data_row('13', fact(PREFERREDDEFINITION='long ' * 900)),
    )

    limits = {name: pair[0] for name, pair in export.limits.items() if not name.startswith(('missing', 'longest'))}
    assert limits == {
        'largest-row': '13',
        'most-concepts: object class': '2',
        'most-concepts: property': '3',
        'most-concepts: representation': '4',
        'most-concepts: value meaning': '5',
        'unequal-lists': '5',
        'code-of-another-source: structured': '6',
        'code-of-another-source: value meaning': '8',
        'compound-code: structured': '9',
        'free-text-code: structured': '11',
        'most-versions': '2',
    }
    assert {('6', '1'), ('8', '1'), ('13', '1')} <= set(export.sample)


def test_the_longest_lists_are_of_the_first_part_by_number_and_every_version_of_an_id_is_in_the_sample(
    tmp_path: Path,
) -> None:
    """Given two value domains with equally many values, two parts used equally often and an id in three versions,
    then the lower number stands for the limit, not the lower text, and all three versions are compared."""
    both = (value('500'), value('501'))
    export = read_rows(
        tmp_path,
        data_row('21', domain('100', *both), data_concept('30', thing('ObjectClass', '10'))),
        data_row('22', domain('99', *both), data_concept('31', thing('ObjectClass', '10'))),
        data_row('23', data_concept('32', thing('ObjectClass', '9'))),
        data_row('24', data_concept('8', thing('ObjectClass', '9'))),
        data_row('25', data_concept('33', thing('ObjectClass', '999'))),
        *(data_row('20', version=version) for version in ('10', '2', '1')),
    )

    assert export.limits['longest-value-list'] == ('22', '1')
    assert export.limits['longest-used-by: object-classes'][0] in {'23', '24'}
    assert [entry['id'] for entry in export.used('object-classes', ('9', '1'))] == ['8', '32']
    assert export.used('object-classes', ('77', '1')) == []
    assert export.limits['most-versions'] == ('20', '1')
    assert export.versions_of('20') == ['1', '2', '10']
    assert [pair[1] for pair in export.chosen() if pair[0] == '20'] == ['1', '2', '10']
    assert {('20', '1'), ('20', '2'), ('20', '10')} <= set(export.sample)


def test_the_fields_of_a_row_are_counted_where_they_hold_a_text(tmp_path: Path) -> None:
    held = domain('200', value('500', 'C1', 'NCI Thesaurus', '0'), value('501'))

    export = read_rows(tmp_path, data_row('1', fact(LONGNAME=' ', ORIGIN='x'), held))

    values = '/VALUEDOMAIN/PermissibleValues'
    lists = ('MEANINGCONCEPTS', 'MEANINGCONCEPTORIGIN', 'MEANINGCONCEPTDISPLAYORDER')
    assert export.fields == {
        **dict.fromkeys(('/PUBLICID', '/VERSION', '/ORIGIN', '/VALUEDOMAIN/PublicId', '/VALUEDOMAIN/Version'), 1),
        **dict.fromkeys((f'{values}/{each}' for each in ('VALIDVALUE', 'VMPUBLICID', 'VMVERSION')), 2),
        **dict.fromkeys((f'{values}/{each}' for each in lists), 1),
    }


def test_lists_that_no_answer_can_pair_are_counted(tmp_path: Path) -> None:
    export = read_rows(
        tmp_path,
        data_row(
            '1',
            domain(
                '200',
                value('500', '', 'NCI Thesaurus'),
                value('501', 'C1,C2', 'a,b', '1'),
                value('502', 'C1', 'a', '0'),
                value('503', 'C1', 'a'),
                value('504'),
                value('505', 'C1,C2', 'a,b', '1'),
                value('506', '', 'NCI Thesaurus'),
            ),
        ),
    )

    assert export.unpaired == {
        'lists of origins or orders without codes': 2,
        'lists of display orders of another length than the codes': 2,
    }


def test_a_part_written_otherwise_in_another_row_is_reported_by_its_kind(tmp_path: Path) -> None:
    """Given an object class with two titles, and a property with the object class's id, then the object class alone is
    reported; an element of the export that holds nothing is no part."""
    export = read_rows(
        tmp_path,
        data_row('1', data_concept('30', thing('ObjectClass', '10'), thing('Property', '10', title='property'))),
        data_row('2', data_concept('31', thing('ObjectClass', '10', title='another'))),
        data_row('3', data_concept('32', '<ObjectClass><PublicId/></ObjectClass>')),
    )

    assert export.conflicts == {'object-classes': 1}
    assert set(export.users['object-classes']) == {('10', '1')}


@pytest.mark.parametrize('field', ['VALUEMEANING', 'MEANINGDESCRIPTION', 'MEANINGCONCEPTS'])
def test_a_meaning_written_otherwise_in_another_value_domain_is_reported(tmp_path: Path, field: str) -> None:
    def worded(text: str) -> str:
        return tag('PermissibleValues_ITEM', fact(VALIDVALUE='v', VMPUBLICID='500', VMVERSION='1', **{field: text}))

    rows = (data_row('1', domain('200', worded('one'))), data_row('2', domain('201', worded('one'))))

    assert read_rows(tmp_path, *rows).conflicts == {}
    otherwise = read_rows(tmp_path, *rows, data_row('3', domain('202', worded('two'))))
    assert otherwise.conflicts == {'value-meanings': 1}
    assert cast('dict[str, Any]', rd.coverage(otherwise))['writtenTwiceDifferently'] == {'value-meanings': 1}


def test_the_sample_holds_an_element_that_lacks_what_others_hold_and_the_longest_list_whatever_its_number(
    tmp_path: Path,
) -> None:
    export = read_rows(
        tmp_path,
        data_row('1', fact(LONGNAME='name'), domain('100', value('500'), value('501'))),
        data_row('2', domain('900', value('500'))),
    )

    assert export.limits['missing: /LONGNAME'] == ('2', '1')
    assert export.limits['longest-value-list'] == ('1', '1')


def test_a_scheme_a_row_names_twice_counts_once_and_one_without_a_name_stands_last(tmp_path: Path) -> None:
    nameless = scheme('4', '1', '')
    row = tag('CLASSIFICATIONSLIST', nameless, scheme('5', '1', 'alpha'), scheme('5', '1', 'beta'))

    entries = read_rows(tmp_path, data_row('1', row)).listed('classificationSchemes')

    assert [(entry['id'], entry['count']) for entry in entries] == [('5', 1), ('4', 1)]


def active(code: str) -> dict[str, object]:
    return {'stage': 'active', 'of': code}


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
        ({MEMBER: b'<DataElementsList><Other/></DataElementsList>'}, f'{MEMBER}: a Other among the rows'),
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
    assert report['release'] == f'ncit@{FIXTURE_VERSION}'
    assert report['notCompared'] == list(cr.NOT_COMPARED)
    assert report['references'] == {'absent': 456, 'active': 2}
    parts = {'value-domains': 31, 'data-element-concepts': 36, 'object-classes': 33, 'properties': 33}
    assert report['sample']['parts'] == {**parts, 'value-meanings': 110}
    assert (report['sample']['dataElements'], report['rows'], report['repeatedPairs']) == (36, 38, 2)
    assert set(report['sample']) == {'rule', 'drawn', 'limitCases', 'dataElements', 'parts'}
    digest = hashlib.sha256(export_zip.read_bytes()).hexdigest()
    assert report['export'] == {'file': str(export_zip), 'version': '2026-07-01', 'sha256': digest}
    assert report['service'] == served
    assert report['coverage']['fields'] == 132
    # 36 data elements, two of them versions of one id.
    assert (routes['B2 full']['compared'], routes['B2 versions']['compared']) == (36, 35)
    assert report['sample']['limitCases']['repeated-row'] == '6931104@1'


def element(body: dict[str, Any]) -> dict[str, Any]:
    return body['dataElement']


def first_concept(body: dict[str, Any]) -> dict[str, Any] | None:
    return next((value['meaning']['concepts'][0] for value in body['values'] if 'concepts' in value['meaning']), None)


def checked_otherwise(body: dict[str, Any]) -> None:
    if (concept := first_concept(body)) is not None and 'check' in concept:
        concept['check'] = {'stage': 'retired'}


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
    ('view=full', lambda body: body['license'].update(attribution='another source'), 'B2 full .*attribution'),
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


@pytest.mark.parametrize('body', [None, {'type': 'about:blank'}], ids=['nothing', 'a problem'])
def test_an_answer_that_is_not_200_is_a_failure(
    export_zip: Path, served: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: object
) -> None:
    get = cr.Service.get

    def failing(self: cr.Service, request: str) -> tuple[int, object]:
        return (500, body) if '/permissible-values' in request else get(self, request)

    monkeypatch.setattr(cr.Service, 'get', failing)

    code, report = run(export_zip, served, tmp_path)

    assert code == 1
    assert any(re.search('B4 .*status: expected 200, served 500', failure) for failure in report['failures'])


# --- a list of several pages ---

STATE = {'terminology': 'ncit', 'version': '99'}
LIST = '/registry/object-classes/1@1/used-by'
type Pages = dict[str, dict[str, Any]]


@final
class Paged(cr.Service):
    """The terminology routes the run needs at its start, and a list's pages by their request."""

    def __init__(self, pages: Pages) -> None:
        super().__init__('http://127.0.0.1:1')
        self.listed: Pages = pages

    @override
    def get(self, path: str) -> tuple[int, object]:
        if path == '/terminology':
            return 200, {'terminologies': [{'terminology': 'ncit', 'current': '99'}]}
        return 200, {'state': STATE, 'license': 'plain'} if path.endswith('/top-concepts') else self.listed[path]


ENTRIES: list[dict[str, object]] = [{'id': str(number)} for number in range(250)]


def three_pages() -> Pages:
    """The list as the service should answer it: 100, 100 and 50 entries."""
    requests = [LIST, f'{LIST}?cursor=c1', f'{LIST}?cursor=c2']
    license_ = {'stated': False, 'attribution': 'caDSR 2026-07-01', 'lookedAt': 'x', 'lookedOn': 'y'}
    head = {'state': {'registry': 'cadsr', 'version': '2026-07-01'}, 'license': license_, 'total': 250}
    return {
        request: head
        | {'usedBy': ENTRIES[100 * place : 100 * place + 100]}
        | {'next': [*requests, None][place + 1], 'nextCursor': ['c1', 'c2', None][place]}
        for place, request in enumerate(requests)
    }


def compared(pages: Pages) -> cr.Report:
    service_ = Paged(pages)
    run_ = cr.Run(rd.Export(version='2026-07-01'), service_, cr.Release(service_))
    run_.listed('B3', LIST, 'usedBy', ENTRIES, lambda _: {})
    return run_.report


def test_a_list_of_three_pages_is_walked_to_its_end() -> None:
    report = compared(three_pages())

    assert report.failures == []
    assert report.compared == {'B3': 3, 'B3 paging': 5}


def one_later(pages: Pages) -> None:
    pages[f'{LIST}?cursor=c1']['usedBy'] = ENTRIES[101:201]


def ends_early(pages: Pages) -> None:
    pages[f'{LIST}?cursor=c1'].update(next=None, nextCursor=None)


def never_ends(pages: Pages) -> None:
    pages[f'{LIST}?cursor=c2'].update(next=f'{LIST}?cursor=c2', nextCursor='c2')


def empty_last(pages: Pages) -> None:
    pages[f'{LIST}?cursor=c3'] = pages[f'{LIST}?cursor=c2'] | {'usedBy': []}
    pages[f'{LIST}?cursor=c2'].update(next=f'{LIST}?cursor=c3', nextCursor='c3')


def turned(**changed: object) -> Callable[[Pages], None]:
    """The second page's `next` and `nextCursor`, changed."""
    return lambda pages: pages[f'{LIST}?cursor=c1'].update(changed)


def without_a(name: str) -> Callable[[Pages], None]:
    return lambda pages: pages[f'{LIST}?cursor=c2'].pop(name)


@pytest.mark.parametrize(
    ('change', 'said'),
    [
        (one_later, r'B3 .*used-by page 2 \.usedBy\[0\]\.id: expected "100", served "101"'),
        (ends_early, r'B3 paging .*\.entries: expected 250, served 200'),
        (never_ends, r'B3 paging .*\.entries: expected 250'),
        (empty_last, r'B3 paging .*\.pages: expected 3, served 4'),
        (turned(nextCursor='c3'), r'B3 paging .*\.next of page 2'),
        (turned(nextCursor=None), r'B3 paging .*\.next of page 2'),
        (without_a('next'), r'B3 paging .*\.next of page 3'),
        (without_a('nextCursor'), r'B3 paging .*\.next of page 3'),
    ],
    ids=[
        'shifted',
        'ends early',
        'never ends',
        'an empty last page',
        'another cursor',
        'no cursor',
        'next left out',
        'cursor left out',
    ],
)
def test_a_fault_in_the_pages_of_a_list_is_named(change: Callable[[Pages], None], said: str) -> None:
    pages = three_pages()
    change(pages)

    failures = compared(pages).failures

    assert any(re.search(said, failure) for failure in failures), failures[:5]


def test_a_next_page_that_belongs_to_another_list_is_named() -> None:
    pages = three_pages()
    other = '/registry/object-classes/2@1/used-by?cursor=c2'
    pages[other] = pages[f'{LIST}?cursor=c2']
    pages[f'{LIST}?cursor=c1']['next'] = other

    [failure] = compared(pages).failures

    assert '.next of page 2' in failure


RELATED = '/registry/data-elements/1@1/related'
WORDS = {'objectClass': {'word': 'same'}, 'property': {'word': 'same'}, 'valueDomain': {'word': 'other'}}


def related_pages() -> Pages:
    """The related data elements as the service should answer them: 100, 100 and 50 of them, all with one wording."""
    entries = [{'id': str(number), 'version': '1', **WORDS} for number in range(250)]
    head = {
        'state': {'registry': 'cadsr', 'version': '2026-07-01'},
        'license': {'stated': False, 'attribution': 'caDSR 2026-07-01', 'lookedAt': 'x', 'lookedOn': 'y'},
        'own': {'rule': 'x', 'version': '1', 'note': 'y'},
        'hierarchyOf': {**STATE, 'license': 'plain'},
        'dataElement': {'id': '1', 'version': '1'},
        'total': 250,
    }
    requests = [RELATED, f'{RELATED}?cursor=c1', f'{RELATED}?cursor=c2']
    words = {name: held['word'] for name, held in WORDS.items()}
    return {
        f'{RELATED}-counts': head | {'counts': [words | {'count': 250}]},
        **{
            request: head
            | {'related': entries[100 * place : 100 * place + 100]}
            | {'next': [*requests, None][place + 1], 'nextCursor': ['c1', 'c2', None][place]}
            for place, request in enumerate(requests)
        },
    }


def related(pages: Pages) -> cr.Report:
    service_ = Paged(pages)
    export = rd.Export(version='2026-07-01')
    export.entries['data elements'] = {('1', '1'): {'id': '1', 'version': '1'}}
    release = cr.Release(service_)
    release.history_license = 'with the history file'
    run_ = cr.Run(export, service_, release)
    cr.check_related(run_, ('1', '1'), '')
    return run_.report


def test_the_related_data_elements_of_three_pages_agree_with_their_counts() -> None:
    report = related(related_pages())

    assert report.failures == []
    assert set(report.compared) == {'B14 related', 'B14 related paging', 'B14 related-counts'}


def test_a_page_of_related_data_elements_that_gives_replacements_names_the_history_file() -> None:
    pages = related_pages()
    second = pages[f'{RELATED}?cursor=c1']
    second['related'][0]['concepts'] = [{'code': 'C1', 'replacements': []}]

    [failure] = related(pages).failures
    assert 'page 2 .hierarchyOf.license' in failure

    second['hierarchyOf'] = {**second['hierarchyOf'], 'license': 'with the history file'}
    assert related(pages).failures == []


def test_a_wording_counted_otherwise_than_listed_is_told_with_both_numbers() -> None:
    pages = related_pages()
    pages[f'{RELATED}?cursor=c2']['related'][0]['property'] = {'word': 'broader'}

    [failure] = related(pages).failures

    assert '.words' in failure
    expected, served = failure.split('served')
    assert ('broader' in expected, 'broader' in served) == (False, True)
    assert served.count('same') == 1


def test_a_number_is_no_truth_value_and_no_text() -> None:
    assert cr.differences([1, 1, 1], [True, 1.0, '1']) == [('[0]', 1, True), ('[1]', 1, 1.0), ('[2]', 1, '1')]


def test_every_differing_field_is_told_and_only_the_limits_have_no_order() -> None:
    """Given an answer that lacks a field, holds one more and differs in a later one, then each is told by its name."""
    expected = {'a': 1, 'limits': ['z', 'y', 'x'], 'list': ['x', 'y'], 'z': 1}
    served = {'b': 2, 'limits': ['y', 'z', 'x'], 'list': ['y', 'x'], 'z': 2}

    assert cr.differences(expected, served) == [
        ('.a', 1, cr.ABSENT),
        ('.b', cr.ABSENT, 2),
        ('.list[0]', 'x', 'y'),
        ('.list[1]', 'y', 'x'),
        ('.z', 1, 2),
    ]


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
    assert all(0 < times['p50'] <= times['p95'] for times in measured.values())


def test_a_percentile_over_the_limit_fails_the_run(
    export_zip: Path, served: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cr, 'READ_LIMIT', 0.0)
    monkeypatch.setattr(cr, 'RELATED_LIMIT', 60_000.0)

    code, report = run(export_zip, served, tmp_path, '--time')

    assert code == 1
    assert any(failure.startswith('B2 full, 1 at once: p95') for failure in report['failures'])
    assert not any(failure.startswith('B14') for failure in report['failures'])
    said = capsys.readouterr()
    assert report['failures'][0] in said.err
    assert f'{report["failureCount"]} failures' in said.out


# What a reference's check should say, asked of the terminology routes.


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


RETIRED: tuple[int, object] = (200, {'concept': {'code': 'C1', 'deprecated': True, 'stage': 'retired'}})
UNASKED: tuple[int, object] = (500, {})
UNAVAILABLE: tuple[int, object] = (503, {})


def test_a_retired_code_is_told_with_what_replaced_it_and_the_history_s_licence() -> None:
    answer = {'license': 'history', 'results': [{'replacements': [{'code': 'C2'}]}]}
    release = cr.Release(Terminology(RETIRED, (200, answer)))

    check = release.check('C1')

    assert check == {'stage': 'retired', 'replacements': [{'code': 'C2'}]}
    assert release.against([{'check': check}])['license'] == 'history'
    assert release.against([{'check': {'stage': 'active'}}])['license'] == 'plain'


def test_the_replacements_of_a_retired_code_are_asked_of_the_service_itself(served: str) -> None:
    """Given the fixture release with its history file, then the service's own answer to the question is understood, and
    an answer that names a replacement is expected with the file's licence."""
    release = cr.Release(cr.Service(served))

    check = release.check('C15368')

    merged = {'code': 'C49236', 'action': 'merge', 'date': '2006-02-24'}
    assert check == {'name': 'Treatment', 'stage': 'retired', 'replacements': [merged]}
    assert release.against(check)['license'] == release.history_license != release.license


def test_a_release_without_a_history_file_names_no_replacements() -> None:
    release = cr.Release(Terminology(RETIRED, (404, {'type': '/problems/history-not-published'})))

    assert release.check('C1') == {'stage': 'retired'}


def test_a_code_the_release_lacks_is_absent_and_one_it_holds_is_active() -> None:
    absent = cr.Release(Terminology((404, {'type': '/problems/unknown-concept'}), UNASKED))
    held = cr.Release(Terminology((200, {'concept': {'code': 'C1', 'stage': 'active'}}), UNASKED))

    assert (absent.check('C1'), held.check('C1')) == ({'stage': 'absent'}, {'stage': 'active'})


@pytest.mark.parametrize(
    ('concept', 'replacements', 'said'),
    [
        (UNAVAILABLE, UNAVAILABLE, 'concepts/C1 answered 503'),
        ((404, {'type': '/problems/state-not-loaded'}), UNASKED, 'concepts/C1 answered 404'),
        (RETIRED, UNAVAILABLE, 'replacements of C1 answered 503'),
    ],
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
