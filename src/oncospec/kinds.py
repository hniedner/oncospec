"""The read store's queries for the relationship kinds a release declares (A6) over a loaded state of
`store.TERMINOLOGY_LAYOUT`, beside `queries`. Each refuses a state of another table layout and is one round trip.
"""

import json
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec.queries import quoted
from oncospec.queries import readable

if TYPE_CHECKING:
    from oncospec.queries import Connection
    from oncospec.store import State

_KINDS: Final = """
select document from {schema}.kinds order by type <> 'role', length(code), code
"""
_DECLARED: Final = 'select exists (select from {schema}.kinds where code = $1)'


async def kinds(connection: Connection, state: State) -> list[dict[str, str]]:
    """Every kind the release declares, as the state stores it (`code`, `type`, and `label` where it has one): the
    roles, then the associations, each by code number."""
    readable(state, 1)
    rows = await connection.fetch(_KINDS.format(schema=quoted(state)))
    return [cast('dict[str, str]', json.loads(cast('str', row['document']))) for row in rows]


async def declared(connection: Connection, state: State, code: str) -> bool:
    """Whether the release declares a kind `code`."""
    readable(state, 1)
    return cast('bool', await connection.fetchval(_DECLARED.format(schema=quoted(state)), code))
