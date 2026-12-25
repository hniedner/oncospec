"""The release-level checks of an NCIt build: the release's version and date, each stated at most once in the file
(the version exactly once), and a version a build accepts. The loader holds a state's manifest to the same rule
(`version_fault`), so no state carries a version its builder would refuse."""

import re

from oncospec import contract
from oncospec.sources import quoted
from oncospec.states import BuildError

MAX_VERSION_LENGTH = 32
"""The longest release version a build accepts, so no A5 cursor passes the contract's maxLength."""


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
