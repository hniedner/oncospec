# pyright: reportAny=false, reportExplicitAny=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
# (the answers are JSON)
"""One cache entry never serves two content states (#86, D26): every read of a state, its `current` and its pinned
URL, under two loaded states of `ncit` and across an activation between them, through the service.

The two states hold the same hierarchy, so whatever would tell a concept's answers apart by content cannot hide a
tag, a location or a cursor that is not bound to the release; their value sets, their declared kinds, their
semantic types and `RICH`'s history differ, so an answer of one release served for the other shows. The URLs are
listed here: a route added to the contract fails `test_every_path_of_the_contract_is_crawled` until it is listed here.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
import pytest

from oncospec import contract
from oncospec import search
from oncospec import store
from oncospec.service import create_app
from oncospec.service.reads import PASSWORD
from oncospec.service.reads import USER
from tests.hierarchy_support import EVEN
from tests.hierarchy_support import MANY
from tests.hierarchy_support import TOP
from tests.hierarchy_support import build_hierarchy_state
from tests.meaning_support import WordModel
from tests.meaning_support import make_index
from tests.meaning_support import semantic
from tests.ncit_support import closed_list
from tests.ncit_support import role
from tests.ncit_support import write_history
from tests.service_support import assert_problem
from tests.service_support import concept_path
from tests.service_support import made_role
from tests.service_support import with_query
from tests.store_support import FIXTURE_VERSION
from tests.store_support import SYNTHETIC_VERSION
from tests.store_support import load_current
from tests.store_support import made_database

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    from httpx2 import Response

    from tests.service_support import Reader
    from tests.store_support import Database

PINNED: Final = (FIXTURE_VERSION, SYNTHETIC_VERSION)
OTHER: Final = {FIXTURE_VERSION: SYNTHETIC_VERSION, SYNTHETIC_VERSION: FIXTURE_VERSION}
RICH: Final = 'C176985'  # the fixture's concept with more than a page of relationships, most of one kind (A31)

# Every read that names a state, as (code, what follows the code): A2's two views, A4's five lists, A5 and A7.
FIRST_PAGES: Final = (
    (TOP, ''),
    (RICH, '?view=full'),
    (MANY, '/parents'),
    (TOP, '/children'),
    (MANY, '/ancestors'),
    (TOP, '/descendants'),
    (TOP, '/descendants?maxDepth=1'),
    (EVEN, '/paths'),
    (RICH, '/relationships'),
    (RICH, '/relationships?kind=A31'),
    (RICH, '/relationships?direction=outgoing'),
    (RICH, '/relationships?kind=A31&direction=outgoing'),
    (RICH, '/history'),
)
ONE_PAGE: Final = frozenset({(TOP, ''), (RICH, '?view=full'), (RICH, '/history')})

VALUE_SET: Final = 'C700000'
MEMBERS: Final = {
    version: [f'C{number}' for number in range(700001, 700102 + (version == SYNTHETIC_VERSION))] for version in PINNED
}
"""A value set of more than a page of members in each state, one member more in the synthetic one, so that the two
states' answers of it differ. None of these classes has a parent, so they are top concepts (A17) too: more than a page
of them, one more in the synthetic state."""
VALUE_SET_READS: Final = ('', '/members')
"""A9's reads of `VALUE_SET`, as what follows its path; the members have a second page."""
_NS: Final = 'http://ncicb.nci.nih.gov/xml/owl/EVS/Thesaurus.owl#'


def _value_set(version: str) -> str:
    """`VALUE_SET` and its members of `version`, as OWL classes."""
    head = f'    <owl:Class rdf:about="{_NS}{VALUE_SET}">\n        <P372>Yes</P372>\n'
    lines = [head + f'        <NHC0>{VALUE_SET}</NHC0>\n    </owl:Class>\n']
    member = (
        '    <owl:Class rdf:about="{ns}{code}">\n        <A8 rdf:resource="{ns}{of}"/>\n        <NHC0>{code}</NHC0>\n'
    )
    lines += [member.format(ns=_NS, code=code, of=VALUE_SET) + '    </owl:Class>\n' for code in MEMBERS[version]]
    return ''.join(lines)


KINDS_PATH: Final = '/relationship-kinds'
ONLY_SYNTHETIC: Final = 'R901'
"""A role only the synthetic version declares."""


def _declarations(version: str) -> str:
    """R900, labelled after `version`, in the synthetic version `ONLY_SYNTHETIC`, and a list of one semantic type,
    named after `version`."""
    only = role(ONLY_SYNTHETIC, 'only synthetic') if version == SYNTHETIC_VERSION else ''
    return role('R900', f'kind of {version}') + only + closed_list('Semantic_Type-enum', f'type of {version}')


CLOSED_LISTS: Final = ('/concept-statuses', '/semantic-types')
"""A16's reads, as what follows the state."""


TOP_PATH: Final = '/top-concepts'
NEARBY_PATH: Final = '/concepts:nearby'
SEARCH_PATH: Final = '/concepts:search'
"""A8, searched for a word that the synthetic hierarchy's classes hold in their names: more than a page of them."""
SEMANTIC_PATH: Final = '/semantic/search'
"""S1, which names the release in its query."""


def search_path(version: str) -> str:
    return f'/terminology/ncit@{version}{SEARCH_PATH}?q=synthetic&match=any'


def top_path(version: str) -> str:
    return f'/terminology/ncit@{version}{TOP_PATH}'


def kinds_path(version: str) -> str:
    return f'/terminology/ncit@{version}{KINDS_PATH}'


def value_set_path(version: str, rest: str = '') -> str:
    return f'/terminology/ncit@{version}/value-sets/{VALUE_SET}{rest}'


# The reads that name no one state but say which is current, and those that say nothing of any state.
LISTINGS: Final = ('/terminology', '/terminology/ncit/versions', '/terminology/ncit/channels', '/platform/states')
STATELESS: Final = ('/platform/limits', '/openapi.json')

NOT_CRAWLED: Final = {
    '/terminology/{t}@{v}/concepts:batchGet': 'a POST, never stored; two states: tests/test_service_batch.py, '
    + 'test_the_answers_state_names_the_release_that_was_read',
    **dict.fromkeys(
        [
            f'/registry/{path}'
            for path in (
                'data-elements',
                'data-elements/{id}@{v}',
                'data-elements/{id}/versions',
                'data-elements/{id}@{v}/related',
                'data-elements/{id}@{v}/related-counts',
                'data-elements/{id}@{v}/related-groups',
                'value-domains/{id}@{v}/permissible-values',
                *(
                    f'{kind}/{{id}}@{{v}}{rest}'
                    for kind in (
                        'value-domains',
                        'data-element-concepts',
                        'object-classes',
                        'properties',
                        'value-meanings',
                    )
                    for rest in ('', '/used-by')
                ),
            )
        ],
        'read from an export, and some checked against a release; two of each: tests/test_service_registry_rules.py, '
        + 'test_no_tag_of_one_export_validates_a_read_of_another_that_holds_the_same_items and '
        + 'test_the_old_tag_gets_the_answer_in_full_once_another_ncit_release_is_activated',
    ),
    **dict.fromkeys(
        ['/semantic/usage', '/semantic/usage/{id}@{v}'],
        'read from an export and a release; two of each: tests/test_service_registry_rules.py, '
        + 'test_no_tag_of_one_export_validates_a_read_of_another_that_holds_the_same_items and '
        + 'test_the_old_tag_gets_the_answer_in_full_once_another_ncit_release_is_activated',
    ),
    **dict.fromkeys(
        [
            f'/registry/{name}'
            for name in ('contexts', 'workflow-statuses', 'registration-statuses', 'classification-schemes')
        ],
        'read from an export and kept in memory; two exports: tests/test_service_registry_lists.py, '
        + 'test_after_an_activation_each_list_is_the_new_exports_and_an_old_tag_gets_it_in_full',
    ),
    **dict.fromkeys(
        [
            '/terminology/maps/{id}@{v}',
            '/terminology/maps/{id}@{v}/maps',
            '/terminology/{t}@{v}/concepts/{code}/maps',
        ],
        'the hierarchy of this file maps no concept; two releases: tests/test_service_maps.py, '
        + 'test_no_tag_of_one_release_validates_a_read_of_the_maps_of_another',
    ),
    '/terminology/{t}@{v}/concepts:replacements': 'a POST, never stored; two states: '
    + 'tests/test_service_replacements.py, test_current_reads_the_current_releases_rows_and_names_it',
    '/semantic/values:resolve': 'a POST, never stored; two releases: tests/test_service_stored_values.py, '
    + 'test_the_stages_and_replacements_are_those_of_the_release_named_in_checked_against',
}
"""A contract path that the crawl of two releases cannot read, with the reason; its own pull request adds its two-states
case."""


@dataclass(frozen=True)
class Page:
    """A 200 read: its URL and its answer."""

    url: str
    answer: Response

    @property
    def tag(self) -> str:
        return self.answer.headers['etag']


def got(client: TestClient, url: str) -> Page:
    answer = client.get(url)
    assert answer.status_code == 200, f'{url}: {answer.text}'
    return Page(url, answer)


def crawl(client: TestClient, version: str) -> dict[str, Page]:
    """The first page of every read in `FIRST_PAGES` under `version`, and the second page of each list, by a name that
    does not depend on the version."""
    pages = {rest: got(client, f'/terminology/ncit@{version}{rest}') for rest in (KINDS_PATH, *CLOSED_LISTS)}
    for code, rest in FIRST_PAGES:
        url = concept_path(code, version) + rest
        first = pages[f'{code}{rest}'] = got(client, url)
        if (code, rest) in ONE_PAGE:
            continue
        cursor = first.answer.json()['nextCursor']
        assert cursor is not None, f'{url} has no second page'
        pages[f'{code}{rest} page 2'] = got(client, with_query(url, f'cursor={cursor}'))
    top = pages[TOP_PATH] = got(client, top_path(version))
    cursor = top.answer.json()['nextCursor']
    assert cursor is not None, f'{top.url} has no second page'
    pages[f'{TOP_PATH} page 2'] = got(client, with_query(top.url, f'cursor={cursor}'))
    pages[NEARBY_PATH] = got(client, f'/terminology/ncit@{version}{NEARBY_PATH}?codes={RICH}')
    found = pages[SEARCH_PATH] = got(client, search_path(version))
    cursor = found.answer.json()['nextCursor']
    assert cursor is not None, f'{found.url} has no second page'
    pages[f'{SEARCH_PATH} page 2'] = got(client, with_query(found.url, f'cursor={cursor}'))
    near = pages[SEMANTIC_PATH] = got(client, semantic('neoplasm', f'ncit@{version}'))
    cursor = near.answer.json()['nextCursor']
    assert cursor is not None, f'{near.url} has no second page'
    pages[f'{SEMANTIC_PATH} page 2'] = got(client, with_query(near.url, f'cursor={cursor}'))
    for rest in VALUE_SET_READS:
        url = value_set_path(version, rest)
        first = pages[f'{VALUE_SET}{rest}'] = got(client, url)
        if rest == '/members':
            cursor = first.answer.json()['nextCursor']
            assert cursor is not None, f'{url} has no second page'
            pages[f'{VALUE_SET}{rest} page 2'] = got(client, with_query(url, f'cursor={cursor}'))
    return pages


def conditional(client: TestClient, url: str, tag: str) -> list[tuple[str, Response]]:
    """`url` read by GET and by HEAD with `If-None-Match: tag`."""
    return [(method, client.request(method, url, headers={'If-None-Match': tag})) for method in ('GET', 'HEAD')]


def statuses(client: TestClient, url: str, tag: str) -> list[int]:
    return [answer.status_code for _method, answer in conditional(client, url, tag)]


def activate(database: Database, version: str) -> None:
    database.run(lambda connection: store.activate(connection, 'ncit', version))


@pytest.fixture
def client(database: Database, reader: Reader, tmp_path: Path) -> Iterator[TestClient]:
    """The service over the synthetic hierarchy as 26.09d (current) and as the synthetic version."""
    del reader
    # 26.09d takes the fixture's history, which has a create row of RICH; the synthetic version's own says more.
    own = write_history(tmp_path, f'{RICH}|retire|01-Jan-20|null', version=SYNTHETIC_VERSION)
    states = [
        build_hierarchy_state(
            tmp_path / version,
            version=version,
            even=True,
            extra=_value_set(version) + _declarations(version),
            history=own if version == SYNTHETIC_VERSION else None,
        )
        for version in PINNED
    ]
    _ = load_current(database, *states)
    for state in states:
        _ = search.build(state, tmp_path / 'index')
        make_index(database, state, WordModel())
    app = create_app(search=tmp_path / 'index', search_processes=1, model=WordModel())
    with TestClient(app, follow_redirects=False) as running:
        yield running


def test_no_tag_of_one_release_validates_a_read_of_the_other(client: TestClient) -> None:
    """Given two loaded states, when each read's tag, pinned or `current`, is sent in `If-None-Match` to the same read
    of the other release by GET and HEAD, then 200, never 304; sent to its own URL it is 304."""
    crawls = {version: crawl(client, version) for version in (*PINNED, 'current')}
    wrong: list[str] = []

    for version, pages in crawls.items():
        release = FIXTURE_VERSION if version == 'current' else version
        for name, page in pages.items():
            own = statuses(client, page.url, page.tag)
            if own != [304, 304]:
                wrong.append(f'{page.url} with its own tag: {own}')
            other = crawls[OTHER[release]][name]
            crossed = statuses(client, other.url, page.tag)
            if crossed != [200, 200]:
                wrong.append(f'{other.url} with the tag of {page.url}: {crossed}')

    assert not wrong, '\n'.join(wrong)


def test_each_release_answers_the_kinds_it_declares_and_holds_a5s_kind_to_them(client: TestClient) -> None:
    """Given two releases that label R900 differently and of which one alone declares R901, when the kinds of each are
    read and a concept's relationships are asked for R901, then each lists its own declarations, and R901 is an empty
    list where it is declared and `invalid-request` where it is not."""
    for version in (*PINNED, FIXTURE_VERSION):  # the first again, after the other was read
        labels = {
            entry['code']: entry.get('label') for entry in got(client, kinds_path(version)).answer.json()['kinds']
        }
        assert labels['R900'] == f'kind of {version}', version
        assert (ONLY_SYNTHETIC in labels) == (version == SYNTHETIC_VERSION), version
    asked = f'/relationships?kind={ONLY_SYNTHETIC}'

    assert got(client, concept_path(RICH, SYNTHETIC_VERSION) + asked).answer.json()['total'] == 0
    _ = assert_problem(client.get(concept_path(RICH, FIXTURE_VERSION) + asked), '/problems/invalid-request')


def test_each_release_answers_its_own_list_of_semantic_types(client: TestClient) -> None:
    """Given two releases whose lists of semantic types differ, when each is read, then it answers its own."""
    for version in (*PINNED, FIXTURE_VERSION):  # the first again, after the other was read
        body = got(client, f'/terminology/ncit@{version}/semantic-types').answer.json()
        assert body['semanticTypes'] == [f'type of {version}'], version


def test_current_names_the_current_release_and_its_pinned_url(client: TestClient, database: Database) -> None:
    """Given `current`, before and after an activation, then every read of it names the release current then, has the
    pinned URL of the same read as its `Content-Location` (that URL answers the same body and tag)."""
    for release in PINNED:
        activate(database, release)
        for page in crawl(client, 'current').values():
            assert page.answer.json()['state']['version'] == release, page.url
            location = page.url.replace('@current', f'@{release}')
            assert page.answer.headers.get('content-location') == location, page.url
            pinned = got(client, location)
            assert (pinned.answer.content, pinned.tag) == (page.answer.content, page.tag), page.url


def test_after_an_activation_no_tag_read_from_current_before_it_validates(
    client: TestClient, database: Database
) -> None:
    """Given answers read from `current`, each of which says `no-cache`, so none is used without asking, when the other
    release is made current and each tag is sent to the same read of `current` by GET and HEAD, then never 304: a first
    page is answered in full from the new release, and a later page,
    whose cursor is the old release's, is refused and not to be stored."""
    before = crawl(client, 'current')

    activate(database, SYNTHETIC_VERSION)

    for name, page in before.items():
        assert page.answer.headers['cache-control'] == 'no-cache', page.url
        for method, answer in conditional(client, page.url, page.tag):
            if name.endswith(' page 2'):
                assert answer.status_code == 400, f'{method} {page.url}'
                assert answer.headers['cache-control'] == 'no-store', f'{method} {page.url}'
            else:
                assert answer.status_code == 200, f'{method} {page.url}'
                assert answer.headers['etag'] != page.tag, f'{method} {page.url}'


def test_after_an_activation_the_listings_tags_no_longer_validate(client: TestClient, database: Database) -> None:
    """Given the tags of the reads that say which release is current, and of those that name no state, when the other
    release is made current, then by GET and HEAD the former are answered in full and the latter are still 304."""
    before = {url: got(client, url) for url in (*LISTINGS, *STATELESS)}
    for url, page in before.items():
        assert statuses(client, url, page.tag) == [304, 304], url

    activate(database, SYNTHETIC_VERSION)

    after = {url: statuses(client, url, page.tag) for url, page in before.items()}
    assert after == {url: [200, 200] for url in LISTINGS} | {url: [304, 304] for url in STATELESS}


@pytest.mark.parametrize('issued', [*PINNED, 'current'])
def test_a_cursor_of_one_release_is_refused_on_the_other(client: TestClient, database: Database, issued: str) -> None:
    """Given the cursor of every list's first page, read on one release or on `current`, when it is sent to the other
    release (its pinned URL, and `current` once that names it) with the tag of the page it continued, then 400
    `invalid-request` naming the release it continues, not to be stored."""
    release = FIXTURE_VERSION if issued == 'current' else issued
    second_pages = {name: page for name, page in crawl(client, issued).items() if name.endswith(' page 2')}
    activate(database, OTHER[release])

    for page in second_pages.values():
        for version in (OTHER[release], 'current'):
            url = page.url.replace(f'@{issued}', f'@{version}')  # in the path, or in S1's query
            refused = client.get(url, headers={'If-None-Match': page.tag})
            body = assert_problem(refused, '/problems/invalid-request')
            assert body['detail'].startswith(f'the cursor continues ncit@{release}, not '), url


def test_pinned_answers_are_the_same_before_and_after_an_activation(client: TestClient, database: Database) -> None:
    """Given every pinned read of both releases, when the other release is made current, then each answers the same
    body and tag."""
    before = {version: crawl(client, version) for version in PINNED}

    activate(database, SYNTHETIC_VERSION)

    for version, pages in before.items():
        for name, page in crawl(client, version).items():
            earlier = pages[name]
            assert (page.url, page.tag) == (earlier.url, earlier.tag), name
            assert page.answer.content == earlier.answer.content, page.url


def checked_against(rebuilt: TestClient, stored: list[Page]) -> tuple[set[str], list[str]]:
    """Each stored page's tag sent to `rebuilt` at its URL by GET and HEAD, held to what `rebuilt` answers there now:
    304 where that is the stored content, else its status and, by GET, its content. The URLs of the same content, and
    what was answered otherwise."""
    same: set[str] = set()
    wrong: list[str] = []
    for page in stored:
        fresh = rebuilt.get(page.url)
        if fresh.status_code == 200 and fresh.content == page.answer.content:
            same.add(page.url)
        status, content = (304, b'') if page.url in same else (fresh.status_code, fresh.content)
        for method, answer in conditional(rebuilt, page.url, page.tag):
            # `TestClient` keeps a HEAD's body; that the wire has none is test_service_http.py's claim.
            if answer.status_code != status or (method == 'GET' and answer.content != content):
                wrong.append(f'{method} {page.url}: {answer.status_code}, expected {status}')
    return same, wrong


def test_an_answer_of_one_build_of_a_version_is_checked_against_another_build_of_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Given every read's answer and tag from one build of 26.09d and of the synthetic version, when a corrected build
    of 26.09d (another release date, one value-set member more, another history) is served at the same addresses from a
    database of its own (D13), then no stored answer says it may be used without asking (`no-cache`), and each tag,
    by GET and HEAD, gets 200 with the corrected content where the content differs, and 304 where it is the same."""
    crawled = {version: crawl(client, version) for version in (*PINNED, 'current')}
    stored = [page for pages in crawled.values() for page in pages.values()]
    stored += [got(client, url) for url in (*LISTINGS, *STATELESS)]
    assert {page.url: page.answer.headers['cache-control'] for page in stored} == {
        page.url: 'no-cache' for page in stored
    }
    (tmp_path / 'corrected').mkdir()
    corrected = build_hierarchy_state(
        tmp_path / 'corrected' / FIXTURE_VERSION,
        even=True,
        dated='September 29, 2026',
        extra=_value_set(SYNTHETIC_VERSION) + _declarations(FIXTURE_VERSION),
        history=write_history(tmp_path / 'corrected', f'{RICH}|retire|02-Feb-21|null', version=FIXTURE_VERSION),
    )
    unchanged = tmp_path / SYNTHETIC_VERSION

    with made_database() as second, monkeypatch.context() as patch:
        patch.setenv('PGDATABASE', second.name)  # `Database.run` connects to the database this names
        with made_role(second) as role:
            patch.setenv(USER, role.user)
            patch.setenv(PASSWORD, role.password)
            _ = load_current(second, corrected, unchanged)
            for state in (corrected, unchanged):
                _ = search.build(state, tmp_path / 'corrected' / 'index')
                make_index(second, state, WordModel())
            app = create_app(search=tmp_path / 'corrected' / 'index', search_processes=1, model=WordModel())
            with TestClient(app, follow_redirects=False) as rebuilt:
                same, wrong = checked_against(rebuilt, stored)

    assert not wrong, '\n'.join(wrong)
    # Not vacuous: every read of the corrected release differs, none of the release built the same does.
    assert not same & {page.url for name in (FIXTURE_VERSION, 'current') for page in crawled[name].values()}
    # Its search is left out: an index made again names itself anew, in the answer and its cursor.
    unchanged_reads = {
        page.url
        for name, page in crawled[SYNTHETIC_VERSION].items()
        if not name.startswith((SEARCH_PATH, SEMANTIC_PATH))
    }
    assert same >= unchanged_reads | {'/terminology', *STATELESS}


_CONCEPT: Final = '/terminology/{t}@{v}/concepts/{code}'


def _missed(paths: list[str]) -> list[str]:
    """The paths of `paths` this file does not read: one naming a state counts only as the very template a read of
    `FIRST_PAGES` follows (a concept's read and its tail), every other only as a listing or a stateless read, unless
    it is named in `NOT_CRAWLED` with its reason."""
    templates = {_CONCEPT + urlsplit(rest).path for _, rest in FIRST_PAGES}
    templates |= {'/terminology/{t}@{v}/value-sets/{id}' + rest for rest in VALUE_SET_READS}
    templates |= {
        '/terminology/{t}@{v}' + rest for rest in (KINDS_PATH, TOP_PATH, NEARBY_PATH, SEARCH_PATH, *CLOSED_LISTS)
    }
    crawled = {*LISTINGS, *STATELESS, SEMANTIC_PATH}
    return [
        path
        for path in paths
        if path not in NOT_CRAWLED
        and (path not in templates if '@{v}' in path else path.replace('{t}', 'ncit') not in crawled)
    ]


def test_every_path_of_the_contract_is_crawled() -> None:
    """Every path of the contract is read above, or is named in `NOT_CRAWLED` with its reason."""
    assert _missed(list(cast('dict[str, object]', contract.document()['paths']))) == []


def test_a_path_naming_a_state_is_crawled_only_as_the_template_read() -> None:
    """Given a path naming a state that is no concept's read (no `{code}`), or a concept's read whose tail no first page
    follows, then it is not taken as crawled: only the very template a read follows counts."""
    assert _missed(['/terminology/{t}@{v}/subsets/{id}', f'{_CONCEPT}/siblings', _CONCEPT]) == [
        '/terminology/{t}@{v}/subsets/{id}',
        f'{_CONCEPT}/siblings',
    ]
