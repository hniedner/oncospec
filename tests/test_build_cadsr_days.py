"""Behaviour of the caDSR builder with the times that the members' names carry: which runs of members it takes as one
export, and which day is its version. The builder's other behaviour is in test_build_cadsr.py.
"""

from typing import TYPE_CHECKING

import pytest

from tests.test_build_cadsr import assert_refused
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import build_members
from tests.test_build_cadsr import jsonl
from tests.test_build_cadsr import member
from tests.test_build_cadsr import read

if TYPE_CHECKING:
    from pathlib import Path


def test_an_export_written_across_midnight_has_the_day_of_its_first_member(tmp_path: Path) -> None:
    """Given members whose times rise by their numbers over midnight, the last 24 hours after the first, and which the
    zip holds in another order, then the build takes them all and the version is the day of member 1."""
    built = build_members(
        tmp_path,
        {
            'cde_xml_20260702201850_10.xml': member(bare_row(public_id='9003')),
            'cde_xml_20260701201850_1.xml': member(bare_row(public_id='9001')),
            'cde_xml_20260702061814_2.xml': member(bare_row(public_id='9002')),
        },
    )

    assert read(built / 'manifest.json')['version'] == '2026-07-01'
    assert len(jsonl(built, 'data_elements.jsonl')) == 3


@pytest.mark.parametrize(
    ('first', 'later'),
    [
        pytest.param(
            'cde_xml_20260701193858_1.xml', 'cde_xml_20260702193859_2.xml', id='over 24 hours after the first'
        ),
        pytest.param('cde_xml_20260701193858_1.xml', 'cde_xml_20260630235959_2.xml', id='the day before'),
        pytest.param('cde_xml_20260701193858_1.xml', 'cde_xml_20260701193857_2.xml', id='before the first'),
    ],
)
def test_members_that_are_not_of_one_run_fail_the_build(tmp_path: Path, first: str, later: str) -> None:
    assert_refused(
        tmp_path,
        {later: member(bare_row()), first: member(bare_row())},
        f'{later}: not written after {first} and within 24 hours of {first}',
    )


def test_a_time_that_falls_between_two_later_members_fails_the_build(tmp_path: Path) -> None:
    names = ('cde_xml_20260701193858_1.xml', 'cde_xml_20260702010000_2.xml', 'cde_xml_20260702005959_3.xml')

    assert_refused(
        tmp_path,
        {name: member(bare_row()) for name in names},
        f'{names[2]}: not written after {names[1]} and within 24 hours of {names[0]}',
    )


@pytest.mark.parametrize('time', ['240000', '236000', '235960'])
def test_a_member_of_no_time_of_day_fails_the_build(tmp_path: Path, time: str) -> None:
    name = f'cde_xml_20260701{time}_1.xml'

    assert_refused(tmp_path, {name: member(bare_row())}, f'{name}: names no time of day')
