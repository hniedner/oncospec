# pyright: reportAny=false, reportExplicitAny=false
"""Helpers for the tests of `oncospec.store`: a database of the test's own, built states, a snapshot of the store."""

import asyncio
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING
from typing import Any
from typing import Final

import asyncpg

from oncospec.ncit import build

if TYPE_CHECKING:
    from collections.abc import Awaitable
    from collections.abc import Callable

_RELEASE_DIGEST: Final = (
    "select md5(coalesce(string_agg(document::text, '' order by document::text), '')) from {schema}.release"
)

HERE: Final = Path(__file__).parent
FIXTURE: Final = HERE / 'fixtures' / 'ncit' / 'ncit-26.09d-fixture.owl'
VERSION_INFO: Final = '<owl:versionInfo>26.09d</owl:versionInfo>'
FIXTURE_VERSION: Final = '26.09d'
SYNTHETIC_VERSION: Final = '26.09d-synthetic'
STATE_FILES: Final = [
    'associations.jsonl',
    'closure.jsonl',
    'concepts.jsonl',
    'manifest.json',
    'names.jsonl',
    'parents.jsonl',
    'release.json',
    'roles.jsonl',
]
"""The files of a built NCIt state (format 2), in name order."""


@dataclass(frozen=True)
class Database:
    """A PostgreSQL database created for one test; `run` calls the coroutine function on a connection to it."""

    name: str

    def run[T](self, work: Callable[[asyncpg.Connection], Awaitable[T]]) -> T:
        async def connected() -> T:
            connection = await asyncpg.connect()
            try:
                return await work(connection)
            finally:
                await connection.close()

        return asyncio.run(connected())


def build_state(directory: Path, *, replace: tuple[str, str] | None = None) -> Path:
    """Build the fixture into `directory` (a state directory), after replacing `replace[0]` by `replace[1]` in it."""
    source = FIXTURE
    if replace is not None:
        text = FIXTURE.read_text(encoding='utf-8')
        assert replace[0] in text, 'the fixture lacks the text this test changes'
        source = directory.parent / f'{directory.name}.owl'
        _ = source.write_text(text.replace(replace[0], replace[1], 1), encoding='utf-8')
    build(source, directory)
    return directory


def build_synthetic_second_version(directory: Path) -> Path:
    """A synthetic second release: the fixture with its `owl:versionInfo` changed, so a state of version
    `SYNTHETIC_VERSION`. It does not exist as an NCIt release."""
    return build_state(directory, replace=(VERSION_INFO, VERSION_INFO.replace(FIXTURE_VERSION, SYNTHETIC_VERSION)))


def edit_manifest(state_dir: Path, change: Callable[[dict[str, Any]], None]) -> None:
    manifest = json.loads((state_dir / 'manifest.json').read_bytes())
    change(manifest)
    _ = (state_dir / 'manifest.json').write_text(json.dumps(manifest), encoding='utf-8')


def replace_file(state_dir: Path, name: str, data: bytes) -> None:
    """Replace a state file and write its new SHA-256 into the manifest, so that only the content is wrong."""
    _ = (state_dir / name).write_bytes(data)

    def seal(manifest: dict[str, Any]) -> None:
        manifest['files'][name] = hashlib.sha256(data).hexdigest()

    edit_manifest(state_dir, seal)


async def snapshot(connection: asyncpg.Connection) -> dict[str, Any]:
    """Everything the store holds that a refused load or switch must leave as it was: the catalogue rows, the
    `state_*` schemas and a digest of each one's tables."""
    catalogue: list[Any] = []
    current: list[Any] = []
    if await connection.fetchval("select to_regclass('oncospec.states')") is not None:
        catalogue = [
            tuple(row)
            for row in await connection.fetch(
                'select id, terminology, version, layout, manifest_sha256 from oncospec.states order by id'
            )
        ]
        current = [tuple(row) for row in await connection.fetch('select * from oncospec.current order by 1')]
    schemas = [
        row['nspname']
        for row in await connection.fetch(r"select nspname from pg_namespace where nspname like 'state\_%' order by 1")
    ]
    digests: dict[str, Any] = {}
    for schema in schemas:
        digests[schema] = (
            await connection.fetchval(
                f"select md5(coalesce(string_agg(code || document::text, '' order by code), '')) from {schema}.concepts"  # noqa: S608
            ),
            await connection.fetchval(_RELEASE_DIGEST.format(schema=schema)),
        )
    return {'states': catalogue, 'current': current, 'schemas': schemas, 'digests': digests}
