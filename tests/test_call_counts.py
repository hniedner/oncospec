# pyright: reportAny=false, reportExplicitAny=false
"""How many SQL statements one request of each route sends: a fixed number, the same over N and over 2N rows of what
it lists. A change that means to alter a figure alters it in `SENT`. asyncpg's statements are counted, and for S1 also
those of pg8000, through which the index by meaning is read; the pool's reset of a returned connection is not."""

from functools import cache
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import asyncpg
from fastapi.testclient import TestClient
from pg8000 import dbapi

from oncospec import search
from oncospec import store
from oncospec.service import create_app
from tests import maps_support as maps
from tests import meaning_support as meaning
from tests import ncit_support as ncit
from tests.service_support import contract
from tests.service_support import made_role
from tests.store_support import made_database
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import part
from tests.test_service_permissible_values import value
from tests.test_service_registry import load_export

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

    from tests.store_support import Database

N: Final = 4
AT: Final = '/terminology/{t}@{v}'
ONE: Final = AT + '/concepts/{code}'
REG: Final = '/registry'
MAPS: Final = '/terminology/maps/{id}@{v}'
GDC: Final = f'ncit-gdc@{ncit.VERSION}'
# The contract's path: the statements, what stands for `{code}` or `{id}@{v}`, and the query or the first code posted.
# Of B6's 9, asyncpg sends 3 once for each connection, to learn the type of a list of statuses.
# S1's 54 are 4 of asyncpg and 50 that `terminology-semantic-index` sends through pg8000.
# fmt: off
SENT: Final[dict[str, tuple[int, str, str]]] = {
    '/openapi.json': (0, '', ''), '/platform/limits': (0, '', ''), '/terminology': (2, '', ''),
    '/terminology/{t}/versions': (2, '', ''), '/terminology/{t}/channels': (2, '', ''),
    f'{ONE}': (3, 'C2', 'view=full'), f'{ONE}/parents': (7, 'C2', ''), f'{ONE}/children': (4, 'C1', ''),
    f'{ONE}/ancestors': (4, 'C2', ''), f'{ONE}/descendants': (4, 'C1', ''), f'{AT}/concepts:batchGet': (6, '', '100'),
    f'{AT}/concepts:search': (6, '', 'q=heart&match=any'), f'{ONE}/paths': (4, 'C2', ''),
    f'{ONE}/relationships': (4, 'C2', ''), f'{ONE}/history': (4, 'C2', ''),
    f'{AT}/concepts:replacements': (4, '', '300'), f'{AT}/top-concepts': (9, '', ''),
    f'{AT}/concepts:nearby': (4, '', 'codes=C1,C2'), f'{AT}/relationship-kinds': (4, '', ''),
    f'{AT}/concept-statuses': (4, '', ''), f'{AT}/semantic-types': (4, '', ''),
    f'{AT}/value-sets/{{id}}': (4, 'C3000', ''), f'{AT}/value-sets/{{id}}/members': (4, 'C3000', ''),
    '/semantic/values:resolve': (7, '', ''),
    '/semantic/search': (54, '', 'q=heart&types=concept&mode=hybrid'),
    '/semantic/usage': (10, '', 'concept=C101&includeDescendants=true'),
    '/semantic/usage/{id}@{v}': (7, '9001@1', 'concept=C101&includeDescendants=true'),
    f'{REG}/data-elements/{{id}}@{{v}}': (3, '9001@1', 'view=full'),
    f'{REG}/data-elements/{{id}}/versions': (3, '9000@1', ''), f'{REG}/data-elements': (9, '', 'concept=C101'),
    f'{MAPS}': (4, GDC, ''), f'{MAPS}/maps': (5, GDC, 'target=field'), f'{ONE}/maps': (5, 'C1', ''),
    f'{REG}/data-elements/{{id}}@{{v}}/related': (11, '9001@1', ''),
    f'{REG}/data-elements/{{id}}@{{v}}/related-counts': (7, '9001@1', ''), f'{REG}/contexts': (7, '', ''),
    f'{REG}/workflow-statuses': (7, '', ''), f'{REG}/registration-statuses': (7, '', ''),
    f'{REG}/classification-schemes': (7, '', ''), f'{REG}/data-elements/{{id}}@{{v}}/related-groups': (7, '9001@1', ''),
    f'{REG}/value-domains/{{id}}@{{v}}/permissible-values': (7, '500@1', ''),
    f'{REG}/value-domains/{{id}}@{{v}}': (6, '500@1', ''),
    f'{REG}/value-domains/{{id}}@{{v}}/used-by': (4, '500@1', ''),
    f'{REG}/data-element-concepts/{{id}}@{{v}}': (3, '100@1', ''),
    f'{REG}/data-element-concepts/{{id}}@{{v}}/used-by': (4, '100@1', ''),
    f'{REG}/object-classes/{{id}}@{{v}}': (7, '200@1', ''),
    f'{REG}/object-classes/{{id}}@{{v}}/used-by': (4, '200@1', ''), f'{REG}/properties/{{id}}@{{v}}': (7, '300@1', ''),
    f'{REG}/properties/{{id}}@{{v}}/used-by': (4, '300@1', ''), f'{REG}/value-meanings/{{id}}@{{v}}': (6, '1@1', ''),
    f'{REG}/value-meanings/{{id}}@{{v}}/used-by': (4, '1@1', ''), '/platform/states': (3, '', ''),
}
# fmt: on
PER_STATE: Final = ('/terminology/{t}/versions', '/terminology/{t}/channels')
"""These send one statement more for each loaded state of the terminology: the release's date."""


_contract: Final = cache(contract)


def _release(directory: Path, n: int) -> Path:
    """C1 with `n` mappings and `n` children, which are all parents of C2; C2 with `n` relationships and
    history rows; `n` further roots, retired concepts, statuses, semantic types and relationship kinds; the value set
    C3000 of the children."""
    rows = range(1, n + 1)
    declared = ncit.closed_list(
        'Concept_Status-enum', *_contract()['components']['schemas']['ConceptStatus']['enum'][:n]
    )
    names = {'P108': 'Preferred_Name', 'P106': 'Semantic_Type', 'A8': 'Concept_In_Subset'}
    names |= {f'A{100 + i}': f'Kind_{i}' for i in rows}
    declared += ncit.closed_list('Semantic_Type-enum', *(f'type {i}' for i in rows))
    declared += ''.join(ncit.association(code, label) for code, label in names.items())
    declared += ''.join(ncit.declaration('owl:AnnotationProperty', f'P{i}', f'P{i}') for i in (375, *range(393, 398)))
    children = [
        ncit.klass(f'C{100 + i}', f'<P108>heart {i}</P108><P106>type {i}</P106>', ncit.parent('C1'),
                   ncit.link('A8', 'C3000'))
        for i in rows
    ]  # fmt: skip
    leaf = ''.join(ncit.parent(f'C{100 + i}') + ncit.link(f'A{100 + i}', f'C{100 + i}') for i in rows)
    others = [ncit.klass(f'C{200 + i}') + ncit.klass(f'C{300 + i}', ncit.DEPRECATED) for i in rows]
    body = [
        maps.concept('C1', 'heart', *(maps.mapping(f'value {i}', code='field') for i in rows)),
        ncit.klass('C2', leaf),
        ncit.klass('C3000'),
        *children,
        *others,
    ]
    history = [f'C2|split|{i:02}-Jan-20|C1' for i in rows] + [f'C{300 + i}|merge|01-Jan-20|C1' for i in rows]
    directory.mkdir()
    return ncit.build_document(
        directory, ncit.document(declared + ''.join(body)), history=ncit.write_history(directory, *history)
    )


def _export(n: int) -> list[str]:
    """`n` elements of one concept and one value domain of `n` values, `n` versions of element 9000, and `n` elements
    of concepts and domains of their own, which use the same object class, property and value meaning 1."""
    codes = [f'C{100 + i}' for i in range(1, n + 1)] + ['C301']
    details = ''.join(
        f'<ConceptDetails_ITEM><PREFERRED_NAME>{code}</PREFERRED_NAME><ORIGIN>NCI Thesaurus</ORIGIN>'
        + f'<PRIMARY_FLAG_IND>{"Yes" if code == "C101" else "No"}</PRIMARY_FLAG_IND></ConceptDetails_ITEM>'
        for code in codes
    )
    concepts = f'<ConceptDetails>{details}</ConceptDetails>'
    used = part('ObjectClass', '200', 'oc', concepts) + part('Property', '300', 'prop', concepts)
    values = ''.join(value(i, f'v{i}', (','.join(codes), 'NCI Thesaurus')) for i in range(1, n + 1))

    def element(key: tuple[str, str], concept: str, domain: str, *, held: str, i: int) -> str:
        scheme = part('ClassificationScheme', str(700 + i), f'scheme {i}')
        item = f'<CLASSIFICATIONSLIST_ITEM>{scheme}</CLASSIFICATIONSLIST_ITEM>'
        return bare_row(
            f'<LONGNAME>element {key[0]}</LONGNAME><CONTEXTNAME>context {i}</CONTEXTNAME>'
            + f'<CONTEXTVERSION>1</CONTEXTVERSION><WORKFLOWSTATUS>flow {i}</WORKFLOWSTATUS>'
            + f'<REGISTRATIONSTATUS>step {i}</REGISTRATIONSTATUS>'
            + part('DATAELEMENTCONCEPT', concept, 'dec', used)
            + part('VALUEDOMAIN', domain, 'vd', f'<PermissibleValues>{held}</PermissibleValues>')
            + f'<CLASSIFICATIONSLIST>{item}</CLASSIFICATIONSLIST>',
            *key,
        )

    rows, shared = range(1, n + 1), value(1, 'v1', (','.join(codes), 'NCI Thesaurus'))
    return [
        *(element((f'{9000 + i}', '1'), '100', '500', held=values, i=i) for i in rows),
        *(element(('9000', str(i)), '100', '500', held=values, i=i) for i in rows),
        *(element((f'{8000 + i}', '1'), f'{110 + i}', f'{600 + i}', held=shared, i=i) for i in rows),
    ]


def _loaded(database: Database, directory: Path, scale: int) -> Path:
    """Load `scale` releases and an export over `scale * N` rows, with both indexes; the words index's folder."""
    directory.mkdir()
    state_dir = _release(directory / 'ncit', scale * N)
    others = [meaning.small_release(directory / 'other')] if scale > 1 else []
    for each in [*others, state_dir]:
        database.run(lambda connection, path=each: store.load(connection, path))
    database.run(lambda connection: store.activate(connection, 'ncit', ncit.VERSION))
    load_export(database, directory / 'export', *_export(scale * N))
    meaning.make_index(database, state_dir, meaning.WordModel())
    return search.build(state_dir, directory / 'words').parent


def _asked(client: TestClient, path: str, rows: int) -> None:
    _, key, asked = SENT[path]
    url = path.replace('{t}@{v}', f'ncit@{ncit.VERSION}').replace('{t}', 'ncit').replace('{code}', key)
    url = url.replace('{id}@{v}', key).replace('{id}', key.partition('@')[0])
    if path == '/semantic/values:resolve':
        element = {'id': '9001', 'version': '1'}
        asks = [{'dataElement': element, 'value': f'v{i}'} for i in range(1, rows + 1)]
        answer = client.post(url, json={'questions': asks})
    elif 'post' in _contract()['paths'][path]:
        answer = client.post(url, json={'codes': [f'C{int(asked) + i}' for i in range(1, rows + 1)]})
    else:
        answer = client.get(f'{url}?{asked}' if asked else url)
    assert answer.status_code == 200, (path, answer.text)


def _counting(patch: pytest.MonkeyPatch) -> list[str]:
    """The statements sent from now on by a pool made after this and by pg8000."""
    sent: list[str] = []
    create_pool, execute = asyncpg.create_pool, dbapi.Cursor.execute

    async def logged(connection: asyncpg.Connection) -> None:
        connection.add_query_logger(lambda query: sent.append(query.query) if 'RESET ALL' not in query.query else None)

    def pooled(**options: Any) -> asyncpg.Pool:  # noqa: ANN401
        return create_pool(init=logged, max_size=1, **options)

    def executed(cursor: dbapi.Cursor, operation: str, *args: Any, **options: Any) -> Any:  # noqa: ANN401
        sent.append(operation)
        return execute(cursor, operation, *args, **options)

    patch.setattr(asyncpg, 'create_pool', pooled)
    patch.setattr(dbapi.Cursor, 'execute', executed)
    return sent


def _counted(directory: Path, scale: int, monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    """The statements of one request to each route, over `scale * N` rows and `scale` releases."""
    with made_database() as database, monkeypatch.context() as patch:
        patch.setenv('PGDATABASE', database.name)  # before the role: `Database.run` connects by it
        with made_role(database) as reader:
            patch.setenv('ONCOSPEC_READER_USER', reader.user)
            patch.setenv('ONCOSPEC_READER_PASSWORD', reader.password)
            index = _loaded(database, directory, scale)
            sent = _counting(patch)
            found: dict[str, int] = {}
            with TestClient(create_app(search=index, search_processes=1, model=meaning.WordModel())) as client:
                for path in SENT:
                    sent.clear()
                    _asked(client, path, scale * N)
                    found[path] = len(sent)
            return found


def test_each_route_sends_its_recorded_number_of_statements_however_many_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert sorted(set(_contract()['paths']) ^ set(SENT)) == [], 'routes of the contract and of `SENT` differ'
    for scale in (1, 2):
        expected = {path: count + scale * (path in PER_STATE) for path, (count, _, _) in SENT.items()}
        found = _counted(tmp_path / str(scale), scale, monkeypatch)
        wrong = {path: f'{found[path]}, recorded {expected[path]}' for path in SENT if found[path] != expected[path]}
        assert wrong == {}, f'statements over {scale} times {N} rows'
