"""The relationship kinds route (A6): every role and association the release declares, each marked excluding,
hierarchical or ordinary, after one entry for the terminology's own parents, over both edges A4 walks.

The marks are this project's classification (docs/DECISIONS.md, D22), for the release publishes none. They are keyed
by code: a label is compared with the one the classification was decided on, and never decides a mark. A code of the
classification the release does not declare or labels otherwise is reported as unmatched.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Final

from fastapi import Request  # noqa: TC002 (FastAPI resolves a route's annotations at run time)
from fastapi.responses import Response  # noqa: TC002 (as above)

from oncospec import hierarchy
from oncospec import kinds
from oncospec.service.answers import TerminologyParam
from oncospec.service.answers import VersionParam
from oncospec.service.answers import check_query
from oncospec.service.answers import read_headers
from oncospec.service.answers import tagged
from oncospec.service.hierarchy import resolved
from oncospec.service.reads import within
from oncospec.service.terminology import license_of

if TYPE_CHECKING:
    from oncospec.service.reads import Store


@dataclass(frozen=True)
class _Classed:
    """A code D22 classifies: the label it was decided on, and for a hierarchical kind the hierarchy it belongs to
    (None for an excluding one)."""

    label: str
    hierarchy: dict[str, str] | None = None

    @property
    def mark(self) -> dict[str, object]:
        if self.hierarchy is None:
            return {'mark': 'excluding'}
        return {'mark': 'hierarchical', 'hierarchy': self.hierarchy}


def _source(name: str) -> dict[str, str]:
    return {'of': 'source', 'source': name}


_CLASSIFICATION: Final = {'by': 'oncospec', 'decision': 'D22', 'decided': '2026-12-23'}
_OWN_PARENTS: Final[dict[str, object]] = {
    'code': 'rdfs:subClassOf',
    'type': 'parent',
    'mark': 'hierarchical',
    'hierarchy': {'of': 'terminology'},
    'edges': hierarchy.EDGES,
}
_CLASSED: Final = {
    'R135': _Classed('Disease_Excludes_Primary_Anatomic_Site'),
    'R136': _Classed('Disease_Excludes_Metastatic_Anatomic_Site'),
    'R137': _Classed('Disease_Excludes_Normal_Tissue_Origin'),
    'R138': _Classed('Disease_Excludes_Normal_Cell_Origin'),
    'R139': _Classed('Disease_Excludes_Abnormal_Cell'),
    'R140': _Classed('Disease_Excludes_Molecular_Abnormality'),
    'R141': _Classed('Disease_Excludes_Cytogenetic_Abnormality'),
    'R142': _Classed('Disease_Excludes_Finding'),
    'R156': _Classed('Allele_Absent_From_Wild-type_Chromosomal_Location'),
    'A3': _Classed('Role_Has_Parent', {'of': 'role'}),
    'A10': _Classed('Has_CDRH_Parent', _source('CDRH')),
    'A11': _Classed('Has_NICHD_Parent', _source('NICHD')),
    'A15': _Classed('Has_CTCAE_5_Parent', _source('CTCAE_5')),
    'A16': _Classed('Has_INC_Parent', _source('INC')),
    'A53': _Classed('Has_PRO-CTCAE_Parent', _source('PRO-CTCAE')),
    'A54': _Classed('Has_Ped-PRO-CTCAE_Parent', _source('Ped-PRO-CTCAE')),
}
"""D22's list, roles then associations, by code number. It is extended only by the owner's decision."""


def _item(kind: dict[str, str]) -> dict[str, object]:
    classed = _CLASSED.get(kind['code'])
    return {**kind, **({'mark': 'ordinary'} if classed is None else classed.mark)}


def _unmatched(declared: list[dict[str, str]]) -> list[dict[str, str]]:
    """The codes of the classification `declared` lacks or labels otherwise, in the classification's order."""
    by_code = {kind['code']: kind for kind in declared}
    found: list[dict[str, str]] = []
    for code, classed in _CLASSED.items():
        kind = by_code.get(code)
        if kind is None:
            found.append({'code': code, 'expected': classed.label, 'reason': 'undeclared'})
        elif kind.get('label') != classed.label:
            label = {'label': kind['label']} if 'label' in kind else {}
            found.append({'code': code, 'expected': classed.label, 'reason': 'label', **label})
    return found


class Kinds:
    """The relationship kinds route over the reader's store."""

    def __init__(self, reads: Store) -> None:
        self.reads: Final = reads

    async def get_relationship_kinds(self, request: Request, t: TerminologyParam, v: VersionParam) -> Response:
        """A6: the relationship kinds of the state `t@v`, marked by D22's classification."""
        check_query(request, frozenset())
        async with within(self.reads, 'A6') as read:
            state, answer = await resolved(read, t, v)
            declared = await kinds.kinds(read.connection, state)
        body = {
            'state': answer,
            'license': license_of(answer),
            'classification': _CLASSIFICATION,
            'kinds': [_OWN_PARENTS, *(_item(kind) for kind in declared)],
            'unmatched': _unmatched(declared),
        }
        return tagged(request, body, read_headers(request, v, f'/terminology/{t}@{state.version}/relationship-kinds'))
