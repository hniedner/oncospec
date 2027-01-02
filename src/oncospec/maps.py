"""What the loader derives from an NCIt state's concepts for the reads: the mappings that the release carries
(`Maps_To`, P375, with its qualifiers; A10, D51), what of them is left out, and the concepts that are past use (D45).

A *map set* is all mappings to one target. The first version stores two (D47, D50): to GDC and to ICD-O-3 in version
3.2; every other `Maps_To` row is counted by its terminology and version, with the reason it is left out. GDC has no
codes: a row's `target_code` is the field and `target_name` the value, a pair that is never joined into one text.
"""

from collections import Counter
from dataclasses import dataclass
from dataclasses import field
import json
from typing import TYPE_CHECKING
from typing import Final
from typing import cast

from oncospec.stages import STAGES
from oncospec.stages import stage

if TYPE_CHECKING:
    import asyncpg

_MAPS_TO: Final = 'P375'
_RELATION: Final = 'P393'
_TERM_TYPE: Final = 'P394'
_TARGET_CODE: Final = 'P395'
_TARGET: Final = 'P396'
_TARGET_VERSION: Final = 'P397'

GDC_SET: Final = 'ncit-gdc'
ICDO_SET: Final = 'ncit-icdo3-3.2'
SETS: Final = (GDC_SET, ICDO_SET)
"""The ids of the map sets, in the order they are listed."""
TARGETS: Final = {GDC_SET: 'GDC', ICDO_SET: 'ICDO3'}
"""The release's word for each set's target."""
_ICDO_VERSION: Final = '3.2'

_NO_TARGET: Final = 'the release states no terminology for the row'
_OTHER_VERSION: Final = 'this version of the terminology is not in the first version'
_OTHER_TARGET: Final = 'this terminology is not in the first version'
_REPEATED: Final = 'the row states a qualifier more than once'


class MapsError(Exception):
    """The concepts hold what no map set can be made from."""


def plain(text: str) -> str:
    """`text` trimmed, each run of blanks one space."""
    return ' '.join(text.split())


def key(text: str) -> str:
    """What a term is looked up by: `plain`, letter case apart."""
    return plain(text).casefold()


@dataclass(frozen=True)
class Mapping:
    """One row of a set: the NCIt concept, and the target code, term, relation and term type as the release writes
    them, each None where it states none."""

    source_code: str
    target_code: str | None
    target_name: str
    relation: str | None
    term_type: str | None


@dataclass
class Derived:
    """What one pass over the concepts gives: each set's mappings, the rows left out by (terminology, version, why),
    and each concept past use with its stage. The concepts are added in code-number order."""

    mappings: dict[str, list[Mapping]] = field(default_factory=lambda: {name: [] for name in SETS})
    left_out: Counter[tuple[str | None, str | None, str]] = field(default_factory=Counter)
    past: list[tuple[str, str]] = field(default_factory=list)
    _gdc_versions: set[str | None] = field(default_factory=set)

    def add(self, code: str, annotations: list[dict[str, object]]) -> None:
        reached = stage((str(entry['code']), str(entry['value'])) for entry in annotations)
        if reached != STAGES[0]:
            self.past.append((code, reached))
        for entry in annotations:
            if entry['code'] != _MAPS_TO:
                continue
            value = str(entry['value'])
            axioms = cast('list[list[dict[str, str]]] | None', entry.get('axioms')) or [[]]
            for qualifiers in axioms:
                self._row(code, value, qualifiers)

    def _row(self, code: str, term: str, qualifiers: list[dict[str, str]]) -> None:
        stated = {entry['code']: entry['value'] for entry in qualifiers}
        target, version = stated.get(_TARGET), stated.get(_TARGET_VERSION)
        if len(stated) != len(qualifiers):
            self.left_out[target, version, _REPEATED] += 1
            return
        if target == TARGETS[GDC_SET]:
            name = GDC_SET
            self._gdc_versions.add(version)
        elif target == TARGETS[ICDO_SET] and version == _ICDO_VERSION:
            name = ICDO_SET
        else:
            why = _NO_TARGET if target is None else _OTHER_VERSION if target == TARGETS[ICDO_SET] else _OTHER_TARGET
            self.left_out[target, version, why] += 1
            return
        row = Mapping(code, stated.get(_TARGET_CODE), term, stated.get(_RELATION), stated.get(_TERM_TYPE))
        self.mappings[name].append(row)

    def version_of(self, name: str) -> str | None:
        """The target's version that the set `name` stores: 3.2 for ICD-O-3, and for GDC the one version that all its
        rows state, if they state one. GDC rows that differ stop the load: the set's id would then lack a part."""
        if name == ICDO_SET:
            return _ICDO_VERSION
        if len(self._gdc_versions) > 1:
            stated = ', '.join(sorted('none' if version is None else version for version in self._gdc_versions))
            raise MapsError(f'the release holds GDC rows of more than one version ({stated})')
        return next(iter(self._gdc_versions), None)

    def empty(self) -> list[str]:
        """A line for each set without a row."""
        return [
            f'the map set {name} has no rows: the release states no mapping to {TARGETS[name]}'
            + (f' {_ICDO_VERSION}' if name == ICDO_SET else '')
            for name in SETS
            if not self.mappings[name]
        ]


_ANNOTATED: Final = """
select code, document->'annotations' from "{schema}".concepts
where document->'annotations' @? '$[*] ? (@.code == "P375" || @.code == "P310" || @.code == "owl:deprecated")'
order by length(code), code collate "C"
"""


async def _derived(connection: asyncpg.Connection, schema: str) -> tuple[Derived, dict[str, str | None]]:
    """What the concepts of the state in `schema` give, and each set's target version."""
    derived = Derived()
    try:
        async for row in connection.cursor(_ANNOTATED.format(schema=schema)):
            code, annotations = cast('tuple[str, str]', tuple(row))
            derived.add(code, cast('list[dict[str, object]]', json.loads(annotations)))
        return derived, {name: derived.version_of(name) for name in SETS}
    except (AttributeError, KeyError, TypeError) as error:
        raise MapsError("a concept's annotations are not as the builder writes them") from error


async def derive(connection: asyncpg.Connection, schema: str) -> list[str]:
    """Fill the derived tables of the terminology state in `schema` from its concepts; a line for each map set without a
    row. MapsError where no set can be made."""
    derived, versions = await _derived(connection, schema)
    sets = [(name, TARGETS[name], versions[name], len(derived.mappings[name])) for name in SETS]
    left = [(found, version, rows, why) for (found, version, why), rows in derived.left_out.items()]
    mappings = [
        (
            name,
            position,
            row.source_code,
            row.target_code,
            row.target_name,
            plain(row.target_name),
            key(row.target_name),
            row.relation,
            row.term_type,
        )
        for name in SETS
        for position, row in enumerate(derived.mappings[name], start=1)
    ]
    for table, records in (
        ('map_sets', sets),
        ('maps_left_out', left),
        ('mappings', mappings),
        ('past_concepts', derived.past),
    ):
        _ = await connection.copy_records_to_table(table, records=records, schema_name=schema)
    return derived.empty()
