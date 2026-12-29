"""The release-level checks of an NCIt build: the release's version and date, each stated at most once in the file
(the version exactly once), and a version a build accepts. The loader holds a state's manifest to the same rule
(`version_fault`), so no state carries a version its builder would refuse. And the closed lists of values the release
declares (#49)."""

import re
from typing import TYPE_CHECKING

from oncospec import contract
from oncospec.ncit_elements import OWL
from oncospec.ncit_elements import RDF
from oncospec.ncit_elements import RDFS
from oncospec.ncit_elements import RESOURCE
from oncospec.ncit_elements import expect_attributes
from oncospec.ncit_elements import text_of
from oncospec.sources import quoted
from oncospec.states import BuildError

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element

MAX_VERSION_LENGTH = 32
"""The longest release version a build accepts, so no A5 cursor passes the contract's maxLength."""
_NODE = f'{RDF}Description'
_END = RDF.strip('{}') + 'nil'
MAX_LISTED = 1000
"""The most values a closed list may hold, and the most a release may write that its list lacks; past it the build
fails, so the answer that serves them (A16) is never cut. 26.09d lists 127 semantic types and writes 5 others."""


def check_version(name: str, versions: list[str], dates: list[str]) -> str:
    """The version of the release file `name`, which states `versions` (owl:versionInfo) and `dates` (dc:date)."""
    _check_stated(name, versions, dates)
    (version,) = versions
    if (fault := version_fault(version)) is not None:
        raise BuildError(f'{name}: the version {quoted(version)} {fault}')
    return version


def _check_stated(name: str, versions: list[str], dates: list[str]) -> None:
    """Refuse a version or date stated twice, no version, and a date stated empty (a missing date stays absent)."""
    for stated, what in ((versions, 'version (owl:versionInfo)'), (dates, 'date (dc:date)')):
        if len(stated) > 1:
            raise BuildError(f'{name}: states its {what} {len(stated)} times, so none of them is its own')
    if not ''.join(versions).strip():
        raise BuildError(f'{name}: the ontology has no owl:versionInfo')
    if any(not date.strip() for date in dates):
        raise BuildError(f'{name}: the ontology states an empty date (dc:date)')


def version_fault(version: str) -> str | None:
    """Why a build refuses the release version `version`, or None: it must be one the contract's `v` addresses, at
    most `MAX_VERSION_LENGTH` characters long, and not `current` in any case, the store's name for the current state."""
    if version.casefold() == 'current':
        return "is, in any case, the store's name 'current' for the state made current"
    if len(version) > MAX_VERSION_LENGTH or re.fullmatch(contract.pattern('version'), version) is None:
        return f'is not one the contract addresses (its `v` pattern, at most {MAX_VERSION_LENGTH} characters)'
    return None


def closed_list(name: str, datatype: Element, held: list[str] | None) -> list[str]:
    """The values the datatype `name` lists, in the release's order, each its text alone; `held` is the list an earlier
    declaration gave, with which neither would be the release's own. The datatype is equivalent to one of `owl:oneOf`
    and nothing else, whose list is followed value by value to its end (`rdf:nil`); stated otherwise it is refused, for
    a part of a list, or none, would be served as the whole."""
    if held is not None:
        raise BuildError(f"{name}: declared twice, so neither list is the release's own")
    stated = _only(name, _part(name, datatype, f'{OWL}equivalentClass'), f'{RDFS}Datatype')
    node: Element | None = _only(name, _only(name, stated, f'{OWL}oneOf'), _NODE)
    values: list[str] = []
    while node is not None:
        expect_attributes(name, node, frozenset())
        first = _part(name, node, f'{RDF}first')
        expect_attributes(name, first, frozenset())
        values.append(text_of(name, first))
        node = _next(name, _part(name, node, f'{RDF}rest'))
    seen = set(bounded(name, values, 'lists'))
    if len(seen) < len(values):
        twice = next(value for value in values if values.count(value) > 1)
        raise BuildError(f'{name}: lists {quoted(twice)} twice')
    return values


def _part(name: str, element: Element, tag: str) -> Element:
    """The one child `tag` of `element`, which may hold others beside it."""
    found = element.findall(tag)
    if len(found) != 1:
        raise BuildError(f'{name}: {element.tag} holds {len(found)} {tag}, where a list needs one')
    return found[0]


def _only(name: str, element: Element, tag: str) -> Element:
    """The one child of `element`, which is a `tag`."""
    tags = [child.tag for child in element]
    if tags != [tag]:
        raise BuildError(f'{name}: {element.tag} holds {", ".join(tags) or "nothing"}, where a list needs one {tag}')
    return element[0]


def _next(name: str, rest: Element) -> Element | None:
    """The node of the next value, or None at the list's end."""
    if len(rest):
        expect_attributes(name, rest, frozenset())
        return _only(name, rest, _NODE)
    expect_attributes(name, rest, frozenset({RESOURCE}))
    if rest.get(RESOURCE) != _END:
        raise BuildError(f'{name}: the list goes on at {quoted(rest.get(RESOURCE, "nothing"))}, not in its place')
    return None


def bounded(name: str, values: list[str], how: str) -> list[str]:
    """`values`, which the list `name` holds or lacks, if they are not more than an answer holds."""
    if len(values) > MAX_LISTED:
        raise BuildError(f'{name}: {how} {len(values)} values, more than {MAX_LISTED}')
    return values
