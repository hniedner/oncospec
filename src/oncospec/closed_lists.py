"""The read store's query for the closed lists of values a release declares (A16) over a loaded state of
`store.TERMINOLOGY_LAYOUT`, beside `queries`. It refuses a state of another table layout and is one round trip of one
row.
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

_LISTS: Final = """
select jsonb_strip_nulls(jsonb_build_object(
    'conceptStatuses', document->'conceptStatuses',
    'semanticTypes', document->'semanticTypes',
    'semanticTypesUnlisted', document->'semanticTypesUnlisted'
)) from {schema}.release
"""


async def closed_lists(connection: Connection, state: State) -> dict[str, list[str]]:
    """The lists the state's `release.json` holds, by their names there; one the release does not declare is absent."""
    readable(state, 1)
    held = cast('str', await connection.fetchval(_LISTS.format(schema=quoted(state))))
    return cast('dict[str, list[str]]', json.loads(held))
