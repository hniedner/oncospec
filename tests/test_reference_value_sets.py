# pyright: reportAny=false, reportExplicitAny=false
"""`scripts.reference_value_sets.ValueSets` (#45): A9's reference reading over a built state's files, on the synthetic
state of `tests/check_a9_support.py`, whose answers are stated there by hand."""

from typing import TYPE_CHECKING

import pytest

from scripts.reference_value_sets import ValueSets
from tests.check_a9_support import ABSENT
from tests.check_a9_support import DEPRECATED
from tests.check_a9_support import EMPTY
from tests.check_a9_support import FIXED
from tests.check_a9_support import GHOST
from tests.check_a9_support import LARGEST
from tests.check_a9_support import NO_EMPTY
from tests.check_a9_support import NO_WITH
from tests.check_a9_support import PLAIN
from tests.check_a9_support import SETS
from tests.check_a9_support import STATE
from tests.check_a9_support import TEN
from tests.check_a9_support import TWICE
from tests.check_a9_support import summary
from tests.check_a9_support import write_sets
from tests.check_a9_support import write_state

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def sets(tmp_path: Path) -> ValueSets:
    return ValueSets(write_state(tmp_path))


def test_a_value_set_is_a_concept_an_a8_row_targets_or_one_marked_publish_yes(sets: ValueSets) -> None:
    """Given A8 rows, P372 marks and an A32 row, then the value sets are the concepts an A8 row targets (one marked
    `No` among them) and the one marked `Yes` without members; not a concept marked `No` without members, nor the
    target of another association, nor a target the state holds no concept of."""
    assert sets.codes == frozenset(SETS)
    assert {NO_WITH, EMPTY} <= sets.codes
    assert not {NO_EMPTY, PLAIN, GHOST} & sets.codes


@pytest.mark.parametrize(
    ('code', 'members', 'publish'),
    [
        (FIXED, 205, {'publish': 'Yes'}),
        (LARGEST, 230, {}),
        (NO_WITH, 1, {'publish': 'No'}),
        (EMPTY, 0, {'publish': 'Yes'}),
    ],
    ids=['marked yes', 'unmarked', 'marked no', 'yes without members'],
)
def test_a_value_sets_answer_holds_its_state_concept_member_count_and_publish_as_held(
    sets: ValueSets, code: str, members: int, publish: dict[str, str]
) -> None:
    """Given a value set, then its answer is the state with the release's date, its concept as A4's item, the number of
    its distinct direct members (`TWICE`'s two rows count once), and `publish` as the release spells it, absent where
    the concept holds no P372."""
    assert sets.answer(code) == {'state': STATE, 'concept': summary(code), 'members': members, **publish}


@pytest.mark.parametrize('code', [NO_EMPTY, PLAIN, GHOST, 'C999999'])
def test_a_code_that_is_no_value_set_has_no_answer(sets: ValueSets, code: str) -> None:
    """Given a concept that is no value set, or a code that is no concept, then no answer."""
    assert sets.answer(code) is None


def test_a_release_without_a_date_gives_a_state_without_one(tmp_path: Path) -> None:
    """Given a release whose `date` is null, then the state names its terminology and version alone."""
    sets = ValueSets(write_state(tmp_path, date=None))

    assert sets.state == {'terminology': 'ncit', 'version': '26.09d'}


def test_the_members_are_paged_by_number_after_the_last_code_served(sets: ValueSets) -> None:
    """Given `FIXED`'s 205 members, written in the file in no order, then pages of 100 by code number (C99 before
    C100), each after the last code of the one before, `total` 205 on each, and the key only while more follow."""
    first = sets.members(FIXED)
    second = sets.members(FIXED, after=first.after)
    third = sets.members(FIXED, after=second.after)

    assert [item['code'] for item in first.members] == [f'C{n}' for n in range(50, 150)]
    assert (first.total, first.after, second.after) == (205, 'C149', 'C249')
    assert [item['code'] for item in second.members] == [f'C{n}' for n in range(150, 250)]
    assert [item['code'] for item in third.members] == [f'C{n}' for n in range(250, 255)]
    assert (third.total, third.after) == (205, None)


def test_each_member_is_a4s_item_retired_where_deprecated_and_its_code_alone_where_no_concept(
    sets: ValueSets,
) -> None:
    """Given a deprecated member and one the state holds no concept of, then each member is the item `summary` states:
    A2's summary with the stage `retired` for the deprecated, the code alone for the absent one."""
    items = [item for page in (sets.members(FIXED), sets.members(FIXED, after='C200')) for item in page.members]

    assert items == [summary(code) for code in SETS[FIXED][:100] + SETS[FIXED][151:]]
    assert summary(DEPRECATED)['stage'] == 'retired'
    assert summary(ABSENT) == {'code': ABSENT}
    assert sets.member_codes(FIXED).count(TWICE) == 1


@pytest.mark.parametrize(('limit', 'after'), [(3, None), (2, 'C1001')], ids=['exactly full', 'one more'])
def test_a_page_has_a_key_only_while_members_follow_it(sets: ValueSets, limit: int, after: str | None) -> None:
    """Given a value set of three members, then a page of three has no key, and a page of two has its last code."""
    assert sets.members('C20', limit=limit).after == after


def test_a_value_set_without_members_is_an_empty_page(sets: ValueSets) -> None:
    """Given `EMPTY`, marked `Yes` with no member, then its page is empty, `total` 0, with no key."""
    page = sets.members(EMPTY)

    assert (page.members, page.total, page.after) == ([], 0, None)
    assert sets.without_members() == [EMPTY]


def test_the_most_are_by_members_then_the_lower_number(sets: ValueSets) -> None:
    """Given value sets with tied member counts, then the ten with the most come by count, a tie by the lower number
    (C25 to C27 of the eight with one)."""
    assert sets.most(10) == TEN


def test_the_value_sets_without_members_are_by_number_not_by_text(tmp_path: Path) -> None:
    """Given value sets without members whose codes sort otherwise as text (C9, C10, C100), then they are by number."""
    sets = ValueSets(write_sets(tmp_path, {'C100': [], 'C10': [], 'C9': []}))

    assert sets.without_members() == ['C9', 'C10', 'C100']
