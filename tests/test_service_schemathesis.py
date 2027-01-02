# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUntypedFunctionDecorator=false
# (schemathesis's checks and its pytest decorator are generic in a type the contract does not give)
"""The service against its contract, by property-based testing (schemathesis, X2, X3, X12): generated requests,
valid and invalid, sent to the app over the loaded fixture state and caDSR export, and every answer
checked against the contract.

The schema is loaded from `spec/openapi.yaml` and bound to the app, not read from `/openapi.json`: the served
document is compared with the file in test_contract.py, and a schema that cannot load from a service without that
route would fail with a loader error instead of the defect.
"""

import re
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

from hypothesis import settings
import pytest
import schemathesis
from schemathesis import checks
from schemathesis.python import asgi

from oncospec import search
from oncospec.service import create_app
from tests.service_support import CONTRACT
from tests.service_support import contract
from tests.service_support import load_registry_state
from tests.service_support import stored_documents

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from schemathesis.specs.openapi.schemas import OpenApiSchema

    from oncospec.store import State
    from tests.store_support import Database

CHECKS: Final[tuple[Any, ...]] = (
    checks.not_a_server_error,
    checks.status_code_conformance,
    checks.content_type_conformance,
    checks.response_schema_conformance,
    checks.response_headers_conformance,
    checks.negative_data_rejection,
    checks.unsupported_method,
)


PARAMETERS: Final = contract()['components']['parameters']
VALUE_SETS: Final = ('C126659', 'C116977', 'C118464')
"""Value sets of the fixture: flagged `Yes` with three members, without a flag with nine, flagged `Yes` with none."""
ITEMS: Final = (('2178126', '1'), ('2178126', '2'), ('2262145', '1'))
"""Data elements of the caDSR fixture: two versions of one id, and one with a derivation."""
DOMAINS: Final = (('3292828', '1'), ('6132681', '1'), ('2896868', '1'), ('2018550', '1'))
"""Value domains of the caDSR fixture: one with 47 values and concepts, one with unequal lists, one with a compound
code, one without a list."""
PARTS: Final = {
    'data-element-concepts': (('2178125', '1'), ('4337091', '1')),
    'object-classes': (('7318107', '1'), ('2009983', '2.31')),
    'properties': (('7318108', '1'), ('2234856', '1')),
    'value-meanings': (('4339094', '1'), ('6769010', '1')),
}
"""Data element concepts, object classes, properties and value meanings of the caDSR fixture."""


def _valid(value: object, name: str) -> bool:
    return isinstance(value, str) and re.fullmatch(PARAMETERS[name]['schema']['pattern'], value) is not None


def steer_text(query: dict[str, object]) -> dict[str, object]:
    """A search's text of the contract's form, replaced half the time by words the fixture's names hold, so that
    answers with hits are checked too; a text that breaks the form is left as generated."""
    text = query.get('q')
    if _valid(text, 'searchText') and len(str(text)) % 2:
        return query | {'q': 'cell neoplasm'}
    return query


def steer(values: dict[str, object], codes: list[str], version: str) -> dict[str, object]:
    """Generated path values that satisfy the contract's patterns, steered to the loaded state: `ncit`, its version or
    `current`, and for two codes in three a code it holds. Random ones would only ever reach 404 `unknown-state` and
    leave the 200 answers unchecked. Values that break a pattern are left as generated, so the negative cases stay;
    the unknown state, the unknown concept and the other problems are asserted in test_service_problems.py."""
    steered = dict(values)
    if _valid(steered.get('t'), 'terminology'):
        steered['t'] = 'ncit'
    if _valid(steered.get('v'), 'version'):
        steered['v'] = 'current' if len(str(steered['v'])) % 2 else version
    if _valid(steered.get('code'), 'code') and (number := int(str(steered['code'])[1:])) % 3:
        steered['code'] = codes[number % len(codes)]
    if _valid(steered.get('id'), 'valueSet') and (number := int(str(steered['id'])[1:])) % 3:
        steered['id'] = VALUE_SETS[number % len(VALUE_SETS)]
    return steered


def _steered_set(values: dict[str, object]) -> dict[str, object]:
    """A map set's id steered to one that is served, for two generated ids of the contract's form in three."""
    if _valid(values.get('id'), 'mapSet') and (length := len(str(values['id']))) % 3:
        return values | {'id': ('ncit-gdc', 'ncit-icdo3-3.2')[length % 2]}
    return values


def _steered_item(values: dict[str, object], items: tuple[tuple[str, str], ...]) -> dict[str, object]:
    """A registry route's id, and version where it takes one, steered to one of the export's `items`, two in three."""
    valid = _valid(values.get('id'), 'itemId') and ('v' not in values or _valid(values['v'], 'itemVersion'))
    if not valid or (number := int(str(values['id']))) % 3 == 0:
        return dict(values)
    held: dict[str, str] = dict(zip(('id', 'v'), items[number // 3 % len(items)], strict=True))
    return {name: held[name] for name in values}


def _steered_release(query: dict[str, object], version: str) -> dict[str, object]:
    """A `terminology=` of the form of a release steered to the loaded one, by its version or `current`; any other, the
    negative cases, is left as generated."""
    named = query.get('terminology')
    if not isinstance(named, str) or re.fullmatch(r'[a-z]+@[^@]+', named) is None or len(named) % 3 == 0:
        return query
    return query | {'terminology': f'ncit@{"current" if len(named) % 3 == 1 else version}'}


def _steered_concept(query: dict[str, object], codes: list[str]) -> dict[str, object]:
    """The concept whose uses are asked for, steered to one the release holds, for two codes of the form in three."""
    concept = query.get('concept')
    if not _valid(concept, 'usageConcept') or (number := int(str(concept)[1:])) % 3 == 0:
        return query
    return query | {'concept': codes[number % len(codes)]}


def _steered_query(query: dict[str, object] | None, codes: list[str], version: str) -> dict[str, object] | None:
    return None if query is None else _steered_concept(_steered_release(steer_text(query), version), codes)


@pytest.fixture
def api(database: Database, loaded: State, tmp_path: Path) -> Generator[OpenApiSchema]:
    """The contract, bound to the app over the loaded state and the current export, with generated path values steered
    to them; the lifespan schemathesis started is stopped at the end."""
    codes = sorted(stored_documents(database, loaded))
    _ = load_registry_state(database, tmp_path)
    schema = schemathesis.openapi.from_path(CONTRACT)
    schema.app = create_app(search=search.build(tmp_path / 'state', tmp_path / 'index').parent, search_processes=1)

    @schema.hook
    def map_path_parameters(
        context: schemathesis.HookContext, path_parameters: dict[str, object] | None
    ) -> dict[str, object] | None:
        if path_parameters is None or 't' in path_parameters:
            return path_parameters and steer(path_parameters, codes, loaded.version)
        assert context.operation is not None
        if context.operation.path.startswith('/terminology/maps/'):
            return _steered_set(steer(path_parameters, codes, loaded.version))
        items = {'data-elements': ITEMS, 'usage': ITEMS, 'value-domains': DOMAINS, **PARTS}
        return _steered_item(path_parameters, items[context.operation.path.split('/')[2]])

    @schema.hook
    def map_query(_context: object, query: dict[str, object] | None) -> dict[str, object] | None:
        return _steered_query(query, codes, loaded.version)

    try:
        yield schema
    finally:
        asgi.shutdown_lifespans()


schema = schemathesis.pytest.from_fixture('api')


@schema.parametrize()
@settings(
    derandomize=True,
    database=None,
    max_examples=50,
    deadline=None,
)
def test_every_answer_to_a_generated_request_conforms_to_the_contract(case: schemathesis.Case[Any]) -> None:
    """Given requests generated from the contract, valid ones and ones that break it (a bad code, a bad view, an
    unknown parameter, another method), when each is sent, then the service answers none with a server error, every
    status, media type, body and header is one the contract lists, an invalid request is rejected, and an unlisted
    method is refused."""
    _ = case.call_and_validate(checks=list(CHECKS))
