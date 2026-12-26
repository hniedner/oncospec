# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the contract and the recordings are read from YAML and JSON: their values are untyped)
"""The contract `spec/openapi.yaml` and the service that must match it (X7, X12): what the service serves is the
contract, its routes are the contract's, every operation it names is in scope, and the values the contract lists are
the values the code uses.
"""

import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final
from typing import cast
import zipfile

from hatchling.builders.wheel import WheelBuilder
import jsonschema_rs
import pytest
import yaml

from oncospec.service import create_app
from oncospec.store import VERSION_PATTERN
from tests.service_support import CONTRACT
from tests.service_support import ROOT
from tests.service_support import contract

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

OPERATIONS: Final = ROOT / 'spec' / 'operations.yaml'
METHODS: Final = ('get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace')


def contract_routes() -> set[tuple[str, str]]:
    return {
        (method.upper(), path) for path, item in contract()['paths'].items() for method in item if method in METHODS
    }


def operations() -> list[dict[str, Any]]:
    catalogue = yaml.safe_load(OPERATIONS.read_text(encoding='utf-8'))
    return [item for value in catalogue.values() if isinstance(value, list) for item in value if 'form' in item]


def test_the_service_serves_the_contract_it_was_written_from(client: TestClient) -> None:
    """Given the running service, when `/openapi.json` is read, then it is a 200 of JSON equal to the contract file as
    YAML reads it."""
    response = client.get('/openapi.json')

    assert response.status_code == 200
    assert response.headers['content-type'].split(';')[0] == 'application/json'
    assert response.json() == contract()


def test_the_wheel_ships_the_contract_file_as_the_package_resource_the_service_reads(tmp_path: Path) -> None:
    """Given the project built as a wheel by its build backend, then the wheel holds `oncospec/openapi.yaml` with the
    bytes of `spec/openapi.yaml`: an installed service reads the contract it was written from."""
    [wheel] = WheelBuilder(str(ROOT)).build(directory=str(tmp_path), versions=['standard'])

    with zipfile.ZipFile(wheel) as archive:
        assert archive.read('oncospec/openapi.yaml') == CONTRACT.read_bytes()


def app_routes() -> set[tuple[str, str]]:
    routes: set[tuple[str, str]] = set()
    for route in create_app().routes:
        path = getattr(route, 'path', None)
        routes |= {(str(method), str(path)) for method in getattr(route, 'methods', None) or {'*'}}
    return routes


def test_the_apps_routes_are_the_contracts_routes() -> None:
    """Given the app, when its routes are listed by method and path, then they equal the contract's, the contract
    document's own route (`/openapi.json`, P5) included."""
    assert app_routes() == contract_routes()


def example_values(held: dict[str, Any]) -> list[object]:
    """The values `held`'s own `example` and `examples` give."""
    listed = held.get('examples', [])
    if isinstance(listed, dict):
        listed = [item['value'] for item in cast('dict[str, dict[str, object]]', listed).values() if 'value' in item]
    return ([held['example']] if 'example' in held else []) + cast('list[object]', listed)


def examples_in(node: object) -> Iterator[tuple[dict[str, Any], object]]:
    """Each value an `example` or `examples` anywhere under `node` gives, with the schema it is an example of: the
    `schema` beside it (a parameter, header or media type, whose `examples` are Example Objects), else the object that
    holds it (a Schema Object). An `externalValue` is not fetched; a property of either name would be misread."""
    if isinstance(node, dict):
        held = cast('dict[str, Any]', node)
        yield from ((held.get('schema', held), value) for value in example_values(held))
        node = list(held.values())
    if isinstance(node, list):
        for item in cast('list[object]', node):
            yield from examples_in(item)


def test_every_example_the_contract_gives_is_valid_against_its_schema() -> None:
    """Given the contract, when each `example` and `examples` value is validated against its schema, then none is
    refused. The contract gives none today, so this holds the first one added."""
    document = contract()
    for schema, value in examples_in(document):
        jsonschema_rs.validate({**schema, 'components': document['components']}, value)


def test_every_operation_the_contract_names_is_in_scope_and_named_once() -> None:
    """Given the contract's `x-operation` and `operationId`, then each `x-operation` is an operation of
    `spec/operations.yaml` with `scope: in`, and no operationId occurs twice."""
    in_scope = {item['id'] for item in operations() if item['scope'] == 'in'}
    named = [
        (item.get('x-operation'), item.get('operationId'))
        for path in contract()['paths'].values()
        for method, item in path.items()
        if method in METHODS
    ]

    assert named
    assert {operation for operation, _ in named} <= in_scope
    identifiers = [identifier for _, identifier in named]
    assert len(identifiers) == len(set(identifiers))


@pytest.mark.xfail(strict=True, reason='fails until every operation in scope is built and in the contract')
def test_every_route_of_every_operation_in_scope_is_in_the_contract() -> None:
    """Given the catalogue's route lines of the operations with `scope: in` (query strings left off), then each is a
    method and path of the contract."""
    lines = {
        tuple(line.split('?')[0].split(' ', 1))
        for item in operations()
        if item['scope'] == 'in'
        for line in item['form']
    }

    assert lines <= contract_routes()


def _string_schema_values(schema: dict[str, Any], where: str) -> Iterator[tuple[str, object]]:
    for key in ('enum', 'const', 'default', 'pattern'):
        if key in schema:
            for value in schema[key] if key == 'enum' else [schema[key]]:
                yield f'{where}/{key}', value


def _children(node: object) -> Iterator[tuple[str, object]]:
    if isinstance(node, dict):
        yield from ((str(key), child) for key, child in cast('dict[str, Any]', node).items())
    elif isinstance(node, list):
        yield from ((str(index), child) for index, child in enumerate(cast('list[Any]', node)))


def _strings(node: object, where: str = '') -> Iterator[tuple[str, object]]:
    """The values the contract's own schemas type as strings: `enum`, `const`, `default` and `pattern` of every
    schema whose `type` is `string`, wherever it is."""
    if isinstance(node, dict) and cast('dict[str, Any]', node).get('type') == 'string':
        yield from _string_schema_values(cast('dict[str, Any]', node), where)
    for key, child in _children(node):
        yield from _strings(child, f'{where}/{key}')


def test_the_contracts_string_values_stay_strings_when_yaml_reads_them() -> None:
    """Given the contract read by a YAML 1.1 reader (`26.10` is a number there unless quoted), then `openapi`,
    `info.version` and every enum value, constant, default and pattern of a string schema are strings."""
    document = contract()
    values = list(_strings(document))

    assert isinstance(document['openapi'], str)
    assert isinstance(document['info']['version'], str)
    assert len(values) > 20
    assert [where for where, value in values if not isinstance(value, str)] == []


def test_the_contracts_version_pattern_is_the_one_the_loader_checks() -> None:
    """Given the contract's `v` pattern, then it is the loader's `VERSION_PATTERN`, so that every loaded state can be
    addressed."""
    assert contract()['components']['parameters']['version']['schema']['pattern'] == VERSION_PATTERN
    assert re.compile(VERSION_PATTERN).fullmatch('26.09d')


def test_the_contract_states_that_the_full_view_and_the_relationships_partition_a_classs_annotations() -> None:
    """Given the description's paragraph about the full view, then it names the relationships that hold the rest (the
    A-coded annotations) and `code` as the projection of the NHC0 entry. The wording is the spec's; only these names
    are pinned."""
    paragraph = next(p for p in contract()['info']['description'].split('\n') if 'full view' in p)

    assert [name for name in ('relationship', '`code`', 'NHC0') if name not in paragraph] == []


def _schema_of(schema: dict[str, Any]) -> dict[str, Any]:
    reference = schema.get('$ref')
    if reference is None:
        return schema
    return contract()['components']['schemas'][reference.rsplit('/', 1)[1]]


def _url_parameters() -> Iterator[tuple[str, dict[str, Any]]]:
    """Every path and query parameter of the contract, by name, its `$ref`s resolved."""
    named = contract()['components']['parameters']
    for item in contract()['paths'].values():
        for method in METHODS:
            for parameter in item.get(method, {}).get('parameters', []):
                found = named[parameter['$ref'].rsplit('/', 1)[1]] if '$ref' in parameter else parameter
                if found['in'] in {'path', 'query'}:
                    yield found['name'], _schema_of(found['schema'])


def test_every_text_a_url_carries_is_bounded_by_the_contract() -> None:
    """Every path and query parameter is a closed list (`enum`), or a pattern with a `maxLength`, or a number with a
    `maximum`: no request can ask for an answer of a value the contract does not bound."""
    unbounded = sorted(
        {
            name
            for name, schema in _url_parameters()
            if 'enum' not in schema
            and not ('pattern' in schema and 'maxLength' in schema)
            and not (schema.get('type') == 'integer' and 'maximum' in schema)
        }
    )

    assert unbounded == []


def _references(node: object, where: str = '') -> Iterator[tuple[str, str]]:
    for key, child in _children(node):
        if key == '$ref' and isinstance(child, str):
            yield where, child
        else:
            yield from _references(child, f'{where}/{key}')


def _names_a_part(document: dict[str, Any], reference: str) -> bool:
    """Whether a `$ref` is a pointer into `document` that something stands at."""
    found: object = document
    for step in reference.removeprefix('#/').split('/'):
        if not isinstance(found, dict) or step not in found:
            return False
        found = cast('dict[str, object]', found)[step]
    return reference.startswith('#/')


def test_every_reference_of_the_contract_names_a_part_it_holds() -> None:
    """Every `$ref` points at a part of the contract that is there: a reader's tool would otherwise fail on it, or
    leave what it names unchecked."""
    document = contract()

    dangling = [(where, name) for where, name in _references(document) if not _names_a_part(document, name)]

    assert dangling == []
