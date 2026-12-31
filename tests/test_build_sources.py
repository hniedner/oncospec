"""What `oncospec.ncit.build`, `oncospec.cadsr.build` and `oncospec build` refuse of a source or a target: a refusal is
a `BuildError` naming the file, and nothing is written or left behind. Every document and archive here is synthetic.
"""

from functools import partial
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from typing import IO
from typing import TYPE_CHECKING
from typing import Final
from typing import cast
import zipfile

import pytest

from oncospec import cadsr
from oncospec import ncit
from oncospec import states
from oncospec.cli import main
from oncospec.sources import MAX_QUOTED
from oncospec.states import BuildError
from tests.ncit_support import DATE
from tests.ncit_support import VERSION
from tests.ncit_support import document
from tests.ncit_support import klass
from tests.ncit_support import write_history
from tests.store_support import build_state
from tests.test_build_cadsr import FIRST
from tests.test_build_cadsr import SECOND
from tests.test_build_cadsr import bare_row
from tests.test_build_cadsr import changed
from tests.test_build_cadsr import member
from tests.test_build_cadsr import write_zip

if TYPE_CHECKING:
    from collections.abc import Callable
    from io import BufferedReader

SOURCE: Final = 'source.owl'
RELEASE: Final = document(klass('C900001'))
ROW: Final = member(bare_row())
XSD_BOOLEAN: Final = 'http://www.w3.org/2001/XMLSchema#boolean'
HTML: Final = b'<!DOCTYPE html><html><body>Not Found</body></html>\n'


def _refused(tmp_path: Path, build: Callable[[Path], None], *fragments: str) -> str:
    """`build`, given the state directory, raises BuildError naming every fragment and leaves only what was there."""
    before = sorted(path.name for path in tmp_path.iterdir())
    with pytest.raises(BuildError) as refusal:
        build(tmp_path / 'state')
    message = str(refusal.value)
    for fragment in fragments:
        assert fragment in message
    assert sorted(path.name for path in tmp_path.iterdir()) == before
    return message


def _ncit(tmp_path: Path, data: str | bytes) -> Callable[[Path], None]:
    source = tmp_path / SOURCE
    _ = source.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
    return lambda state: ncit.build(source, state, history=None)


def _cadsr(tmp_path: Path, members: dict[str, bytes | str]) -> Callable[[Path], None]:
    source = write_zip(tmp_path, members)
    return lambda state: cadsr.build(source, state)


def _builds(tmp_path: Path, build: Callable[[Path], None]) -> None:
    build(tmp_path / 'state')
    assert (tmp_path / 'state' / 'manifest.json').is_file()


# --- document type declarations ------------------------------------------------------------------------------------

DOCTYPES: Final = {
    'bare': '<!DOCTYPE {root}>',
    'attribute default': '<!DOCTYPE {root} [<!ATTLIST {leaf} datatype CDATA "' + XSD_BOOLEAN + '">]>',
    'element declaration': '<!DOCTYPE {root} [<!ELEMENT {leaf} (#PCDATA)>]>',
    'system identifier': '<!DOCTYPE {root} SYSTEM "release.dtd">',
    'public identifier': '<!DOCTYPE {root} PUBLIC "-//example//DTD//EN" "http://example.invalid/release.dtd">',
}


@pytest.mark.parametrize('kind', DOCTYPES)
def test_an_ncit_release_with_a_document_type_declaration_fails_the_build(tmp_path: Path, kind: str) -> None:
    doctype = DOCTYPES[kind].format(root='rdf:RDF', leaf='NHC0').replace(' datatype ', ' rdf:datatype ')
    text = changed(RELEASE, '?>\n', f'?>\n{doctype}\n')

    _ = _refused(tmp_path, _ncit(tmp_path, text), SOURCE)


@pytest.mark.parametrize('kind', DOCTYPES)
def test_a_cadsr_member_with_a_document_type_declaration_fails_the_build(tmp_path: Path, kind: str) -> None:
    doctype = DOCTYPES[kind].format(root='DataElementsList', leaf='LONGNAME')
    text = changed(ROW, '?>\n', f'?>\n{doctype}\n')

    _ = _refused(tmp_path, _cadsr(tmp_path, {FIRST: text}), FIRST)


def test_a_document_type_declaration_written_in_a_comment_builds_as_any_comment(tmp_path: Path) -> None:
    _builds(tmp_path, _ncit(tmp_path, changed(RELEASE, '?>\n', '?>\n<!-- <!DOCTYPE rdf:RDF> -->\n')))


# --- the declared encoding -----------------------------------------------------------------------------------------

# The declared name, and the codec the bytes are written in.
OTHER_ENCODINGS: Final = {
    'ISO-8859-1': 'latin-1',
    'iso-8859-1': 'latin-1',
    'US-ASCII': 'ascii',
    'UTF-16': 'utf-16',
    'ÜTF-8': 'utf-8',  # a name that is not ASCII: refused, as any other, not a crash
}


@pytest.mark.parametrize('name', OTHER_ENCODINGS)
def test_an_ncit_release_declaring_an_encoding_other_than_utf_8_fails_the_build(tmp_path: Path, name: str) -> None:
    text = changed(RELEASE, '<?xml version="1.0"?>', f'<?xml version="1.0" encoding="{name}"?>')

    _ = _refused(tmp_path, _ncit(tmp_path, text.encode(OTHER_ENCODINGS[name])), SOURCE)


@pytest.mark.parametrize('name', OTHER_ENCODINGS)
def test_a_cadsr_member_declaring_an_encoding_other_than_utf_8_fails_the_build(tmp_path: Path, name: str) -> None:
    text = changed(ROW, 'encoding="UTF-8"', f'encoding="{name}"')

    _ = _refused(tmp_path, _cadsr(tmp_path, {FIRST: text.encode(OTHER_ENCODINGS[name])}), FIRST)


def test_an_xml_declaration_that_does_not_end_within_its_first_kilobyte_fails_the_build(tmp_path: Path) -> None:
    """The encoding it names comes too late to be checked, so the document is not read as UTF-8 unchecked."""
    spaced = '<?xml version="1.0"' + ' ' * 1024 + ' encoding="ISO-8859-1"?>'
    text = changed(RELEASE, '<?xml version="1.0"?>', spaced)

    _ = _refused(tmp_path, _ncit(tmp_path, text.encode('latin-1')), SOURCE, 'XML declaration')


@pytest.mark.parametrize(
    'declaration',
    ['', '<?xml version="1.0"?>', '<?xml version="1.0" encoding="UTF-8"?>', "<?xml version='1.0' encoding='utf-8'?>"],
    ids=['none', 'no encoding', 'UTF-8', 'utf-8'],
)
@pytest.mark.parametrize('source', ['ncit', 'cadsr'])
def test_a_source_declaring_utf_8_or_nothing_builds(tmp_path: Path, source: str, declaration: str) -> None:
    text = RELEASE if source == 'ncit' else ROW
    text = declaration + text[text.index('\n') :].lstrip('\n')

    _builds(tmp_path, _ncit(tmp_path, text) if source == 'ncit' else _cadsr(tmp_path, {FIRST: text}))


# --- the release's version and date --------------------------------------------------------------------------------

_VERSION_INFO: Final = f'<owl:versionInfo>{VERSION}</owl:versionInfo>'
_DATE: Final = f'<dc:date>{DATE}</dc:date>'
_SECOND_ONTOLOGY: Final = '<owl:Ontology><owl:versionInfo>26.10a</owl:versionInfo></owl:Ontology>\n</rdf:RDF>'
TWICE: Final = {
    'two versions': (_VERSION_INFO, _VERSION_INFO + '<owl:versionInfo>26.10a</owl:versionInfo>', 'versionInfo'),
    'the version written twice': (_VERSION_INFO, _VERSION_INFO * 2, 'versionInfo'),
    'a version on a second ontology': ('</rdf:RDF>', _SECOND_ONTOLOGY, 'versionInfo'),
    'two dates': (_DATE, _DATE + '<dc:date>October 1, 2026</dc:date>', 'date'),
    'the date written twice': (_DATE, _DATE * 2, 'date'),
    'a date on a second ontology': (
        '</rdf:RDF>',
        '<owl:Ontology><dc:date>2026-10-01</dc:date></owl:Ontology>\n</rdf:RDF>',
        'date',
    ),
}


@pytest.mark.parametrize('case', TWICE)
def test_a_release_stating_its_version_or_date_twice_fails_the_build(tmp_path: Path, case: str) -> None:
    old, new, named = TWICE[case]

    _ = _refused(tmp_path, _ncit(tmp_path, changed(RELEASE, old, new)), SOURCE, named)


@pytest.mark.parametrize('date', ['<dc:date/>', '<dc:date> \n\t</dc:date>'], ids=['empty', 'whitespace'])
def test_a_release_stating_an_empty_date_fails_the_build(tmp_path: Path, date: str) -> None:
    """A stated date that is empty is neither a date to serve nor an absent one."""
    _ = _refused(tmp_path, _ncit(tmp_path, changed(RELEASE, _DATE, date)), SOURCE, 'dc:date')


@pytest.mark.parametrize('version', ['current', 'Current', 'CURRENT'])
def test_a_release_versioned_as_the_current_alias_fails_the_build(tmp_path: Path, version: str) -> None:
    _ = _refused(tmp_path, _ncit(tmp_path, document(klass('C900001'), version=version)), SOURCE, repr(version))


@pytest.mark.parametrize('day', ['20261341', '20260230', '20260001', '20260700'])
def test_a_member_named_for_no_calendar_day_fails_the_build(tmp_path: Path, day: str) -> None:
    name = f'cde_xml_{day}193858_1.xml'

    _ = _refused(tmp_path, _cadsr(tmp_path, {name: ROW}), name)


def test_a_member_named_for_a_leap_day_builds(tmp_path: Path) -> None:
    _builds(tmp_path, _cadsr(tmp_path, {'cde_xml_20280229193858_1.xml': ROW}))


# --- how much of a caDSR export is read ----------------------------------------------------------------------------


def _two_members() -> dict[str, bytes | str]:
    return {FIRST: ROW, SECOND: member(bare_row(public_id='9002'))}


def test_a_member_of_exactly_the_member_bound_is_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cadsr, 'MAX_MEMBER_BYTES', len(ROW.encode()))

    _builds(tmp_path, _cadsr(tmp_path, {FIRST: ROW}))


def test_a_member_one_byte_past_the_member_bound_fails_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cadsr, 'MAX_MEMBER_BYTES', len(ROW.encode()) - 1)

    _ = _refused(tmp_path, _cadsr(tmp_path, {FIRST: ROW}), FIRST)


def test_members_of_exactly_the_total_bound_are_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    total = sum(len(str(text).encode()) for text in _two_members().values())
    monkeypatch.setattr(cadsr, 'MAX_EXPORT_BYTES', total)

    _builds(tmp_path, _cadsr(tmp_path, _two_members()))


def test_members_together_one_byte_past_the_total_bound_fail_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    total = sum(len(str(text).encode()) for text in _two_members().values())
    monkeypatch.setattr(cadsr, 'MAX_EXPORT_BYTES', total - 1)

    _ = _refused(tmp_path, _cadsr(tmp_path, _two_members()), 'export.zip')


# --- how much of the input a refusal quotes ------------------------------------------------------------------------

LONG: Final = '7' * 5000


def _long_history_line(tmp_path: Path) -> Callable[[Path], None]:
    source = tmp_path / SOURCE
    _ = source.write_text(RELEASE, encoding='utf-8')
    history = write_history(tmp_path, data=f'C900001||{LONG}|12-Aug-03|null|\n'.encode())
    return lambda state: ncit.build(source, state, history=history)


QUOTING: Final[dict[str, Callable[[Path], Callable[[Path], None]]]] = {
    'a history line': _long_history_line,
    'an NHC0 value': lambda tmp: _ncit(tmp, changed(RELEASE, '<NHC0>C900001<', f'<NHC0>{LONG}<')),
    'a concept code': lambda tmp: _ncit(tmp, document(klass(f'C{LONG}'))),
    'a caDSR public id': lambda tmp: _cadsr(tmp, {FIRST: member(bare_row(public_id=f'x{LONG}'))}),
}


@pytest.mark.parametrize('case', QUOTING)
def test_a_refusal_quotes_only_the_start_of_a_long_input(tmp_path: Path, case: str) -> None:
    """The refusal holds the start of the value, not 250 characters of it in a row, and says that it was cut."""
    message = _refused(tmp_path, QUOTING[case](tmp_path))

    assert '7' * 100 in message
    assert '7' * 250 not in message
    assert any(mark in message for mark in ('...', '…', '5000', '5001'))


AT_BOUND: Final = 'x' * MAX_QUOTED
PAST_BOUND: Final = f'{AT_BOUND}… ({MAX_QUOTED + 1} characters)'
KEY_QUOTING: Final = {
    'a public id of exactly the bound': (
        bare_row(public_id=AT_BOUND),
        f'(data element {AT_BOUND}@1): a data element whose PUBLICID is not a public id: {AT_BOUND!r}',
    ),
    'a public id one past the bound': (
        bare_row(public_id=f'{AT_BOUND}x'),
        f'(data element {PAST_BOUND}@1): a data element whose PUBLICID is not a public id: '
        + f'{AT_BOUND!r}… ({MAX_QUOTED + 1} characters)',
    ),
    'a version of exactly the bound': (
        bare_row(version=AT_BOUND),
        f'(data element 9001@{AT_BOUND}): a data element whose VERSION is not a version number: {AT_BOUND!r}',
    ),
    'a public id holding elements': (
        bare_row(public_id='<A>1</A>'),
        "(data element {'A': '1'}@1): a data element whose PUBLICID is not a public id: {'A': '1'}",
    ),
}


@pytest.mark.parametrize('case', KEY_QUOTING)
def test_a_refused_key_is_quoted_whole_up_to_the_bound_and_cut_past_it(tmp_path: Path, case: str) -> None:
    """The row's label writes the value bare, the reason quotes it as read (a text by its repr, elements as the object
    they make); each holds `MAX_QUOTED` characters whole and cuts one more, naming its length."""
    row, reason = KEY_QUOTING[case]

    assert _refused(tmp_path, _cadsr(tmp_path, {FIRST: member(row)})) == f'{FIRST} {reason}'


# --- targets that cannot be written --------------------------------------------------------------------------------


def _link_to_empty_directory(tmp_path: Path) -> Path:
    (tmp_path / 'elsewhere').mkdir()
    (tmp_path / 'state').symlink_to(tmp_path / 'elsewhere', target_is_directory=True)
    return tmp_path / 'state'


def _dangling_link(tmp_path: Path) -> Path:
    (tmp_path / 'state').symlink_to(tmp_path / 'nowhere')
    return tmp_path / 'state'


def _under_a_file(tmp_path: Path) -> Path:
    _ = (tmp_path / 'file').write_text('mine', encoding='utf-8')
    return tmp_path / 'file' / 'state'


def _published(tmp_path: Path) -> Path:
    (tmp_path / 'published').mkdir()
    _ = (tmp_path / 'published' / 'manifest.json').write_text('{}', encoding='utf-8')
    return tmp_path / 'published'


def _inside_a_state(tmp_path: Path) -> Path:
    return _published(tmp_path) / 'state'


def _two_levels_inside_a_state(tmp_path: Path) -> Path:
    (_published(tmp_path) / 'part').mkdir()
    return tmp_path / 'published' / 'part' / 'state'


def _under_a_symlink_to_a_state(tmp_path: Path) -> Path:
    (tmp_path / 'link').symlink_to(_published(tmp_path), target_is_directory=True)
    return tmp_path / 'link' / 'state'


def _under_a_dangling_symlink(tmp_path: Path) -> Path:
    (tmp_path / 'link').symlink_to(tmp_path / 'nowhere')
    return tmp_path / 'link' / 'state'


TARGETS: Final = {
    'a symlink to an empty directory': _link_to_empty_directory,
    'a dangling symlink': _dangling_link,
    'under a file': _under_a_file,
    'inside a published state': _inside_a_state,
    'two levels inside a published state': _two_levels_inside_a_state,
    'under a symlink to a published state': _under_a_symlink_to_a_state,
    'under a dangling symlink': _under_a_dangling_symlink,
}


def _tree(root: Path) -> list[tuple[str, bool]]:
    return sorted((str(path.relative_to(root)), path.is_symlink()) for path in root.rglob('*'))


@pytest.mark.parametrize('source', ['ncit', 'cadsr'])
@pytest.mark.parametrize('case', TARGETS)
def test_a_build_into_a_target_that_cannot_hold_a_state_is_one_reason_and_exit_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], case: str, source: str
) -> None:
    if source == 'ncit':
        _ = (tmp_path / SOURCE).write_text(RELEASE, encoding='utf-8')
        arguments = ['build', 'ncit', str(tmp_path / SOURCE)]
        flags = ['--without-history']
    else:
        arguments = ['build', 'cadsr', str(write_zip(tmp_path, {FIRST: ROW}))]
        flags = []
    target = TARGETS[case](tmp_path)
    before = _tree(tmp_path)

    assert main([*arguments, str(target), *flags]) == 1

    assert str(target) in capsys.readouterr().err
    assert _tree(tmp_path) == before


@pytest.mark.parametrize(
    'target', [_inside_a_state, _two_levels_inside_a_state, _under_a_symlink_to_a_state], ids=['in', 'deeper', 'link']
)
def test_a_build_inside_a_published_state_names_the_state(tmp_path: Path, target: Callable[[Path], Path]) -> None:
    """Given a target inside a published state (a directory holding `manifest.json`), directly, deeper or through a
    symbolic link, then the refusal names the state it would have changed, by its real path."""
    source = tmp_path / SOURCE
    _ = source.write_text(RELEASE, encoding='utf-8')
    state = target(tmp_path)

    with pytest.raises(BuildError) as refusal:
        ncit.build(source, state, history=None)

    published = (tmp_path / 'published').resolve()
    rule = f'a directory holding {published / "manifest.json"} is taken as one'
    assert (
        str(refusal.value)
        == f'{state} is inside the published state {published}: a built state is never changed ({rule})'
    )


# --- builds stopped or raced -------------------------------------------------------------------------------------

_BLOCKED: Final = """
import os
import sys
from oncospec import ncit
from oncospec.cli import main
written = ncit.write_lines
held = [True]
def blocked(path, lines):
    if held.pop() if held else False:
        print('staged', flush=True)
        sys.stdin.readline()
    return written(path, lines)
ncit.write_lines = blocked
if os.environ.get('HOLD_CLEANUP'):
    from oncospec import states
    removed = states.shutil.rmtree
    def held_removal(path, **options):
        print('cleaning', flush=True)
        sys.stdin.readline()
        return removed(path, **options)
    states.shutil.rmtree = held_removal
sys.exit(main(sys.argv[1:]))
"""
"""`oncospec` held at its first file in its temporary directory until a line comes on its standard input, and with
`HOLD_CLEANUP` set held again when it starts to remove that directory."""


def _held_build(tmp_path: Path, state: Path, *, hold_cleanup: bool = False) -> subprocess.Popen[str]:
    """An NCIt build into `state`, started and held once its temporary directory exists (and, with `hold_cleanup`,
    once it starts to remove it)."""
    source = tmp_path / SOURCE
    if not source.exists():
        _ = source.write_text(RELEASE, encoding='utf-8')
    build = subprocess.Popen(  # noqa: S603 - this interpreter, the test's own arguments
        [sys.executable, '-c', _BLOCKED, 'build', 'ncit', str(source), str(state), '--without-history'],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=os.environ | ({'HOLD_CLEANUP': '1'} if hold_cleanup else {}),
    )
    assert cast('IO[str]', build.stdout).readline() == 'staged\n'
    return build


@pytest.mark.parametrize(
    'stops',
    [
        (signal.SIGTERM,),
        (signal.SIGINT,),
        (signal.SIGHUP,),
        (signal.SIGTERM, signal.SIGINT),
        (signal.SIGTERM, signal.SIGTERM),
        (signal.SIGHUP, signal.SIGTERM, signal.SIGINT),
    ],
    ids=['TERM', 'INT', 'HUP', 'TERM then INT', 'TERM twice', 'HUP, TERM and INT'],
)
def test_a_build_stopped_by_a_signal_leaves_nothing_and_says_so_on_one_line(
    tmp_path: Path, stops: tuple[signal.Signals, ...]
) -> None:
    """Given a build under way, when it is sent TERM (a stop by `timeout`, a service manager or a container), INT
    (Ctrl-C) or HUP (a closed terminal), once or again at once, then it exits 128 plus the number of the signal it
    took (of several that arrive together, the lowest) with one line and no traceback, and leaves neither its target
    nor its temporary directory."""
    build = _held_build(tmp_path, tmp_path / 'state')

    for stop in stops:
        build.send_signal(stop)
    _, error = build.communicate(timeout=_HANG_GUARD_SECONDS)

    assert build.returncode in {128 + stop for stop in stops}  # signals that arrive together are taken in number order
    assert error.count('\n') == 1
    assert 'Traceback' not in error
    assert sorted(path.name for path in tmp_path.iterdir()) == [SOURCE]


_HELD_INDEX: Final = """
import sys
from oncospec import search
from oncospec.cli import main
at, link, hashed = sys.argv.pop(1), search.os.link, search.hashlib.file_digest
def hold():
    print('staged', flush=True)
    sys.stdin.readline()
def linked(new, name):
    last = str(name).endswith('.sqlite3')
    if at == 'before the index has its name' and last:
        hold()
    link(new, name)
    if at == 'after it' and last:
        hold()
def digest(file, kind):
    if at == 'while it is hashed' and file.name.endswith('copy.sqlite3'):
        hold()
    return hashed(file, kind)
search.os.link, search.hashlib.file_digest = linked, digest
sys.exit(main(sys.argv[1:]))
"""
"""`oncospec index` held at the named moment of its end."""


@pytest.mark.parametrize('moment', ['while it is hashed', 'before the index has its name', 'after it'])
def test_an_index_build_stopped_by_a_signal_leaves_nothing_and_says_so_on_one_line(tmp_path: Path, moment: str) -> None:
    state, directory = build_state(tmp_path / 'state'), tmp_path / 'index'
    indexing = subprocess.Popen(  # noqa: S603 - this interpreter, the test's own arguments
        [sys.executable, '-c', _HELD_INDEX, moment, 'index', str(state), str(directory)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert cast('IO[str]', indexing.stdout).readline() == 'staged\n'

    indexing.send_signal(signal.SIGTERM)
    _, error = indexing.communicate(timeout=_HANG_GUARD_SECONDS)

    assert indexing.returncode == 128 + signal.SIGTERM
    assert error.count('\n') == 1
    assert list(directory.iterdir()) == []


@pytest.mark.parametrize('second', [signal.SIGINT, signal.SIGTERM, signal.SIGHUP], ids=['INT', 'TERM', 'HUP'])
def test_a_second_signal_while_a_stopped_build_cleans_up_does_not_stop_the_cleanup(
    tmp_path: Path, second: signal.Signals
) -> None:
    """Given a build stopped by TERM and held while it removes its temporary directory, when a second signal comes
    then, then the removal still ends: exit 143 with one line and no traceback, and nothing is left."""
    build = _held_build(tmp_path, tmp_path / 'state', hold_cleanup=True)
    build.send_signal(signal.SIGTERM)
    assert cast('IO[str]', build.stdout).readline() == 'cleaning\n'

    build.send_signal(second)
    _, error = build.communicate('\n', timeout=_HANG_GUARD_SECONDS)

    assert build.returncode == 143
    assert error.count('\n') == 1
    assert 'Traceback' not in error
    assert sorted(path.name for path in tmp_path.iterdir()) == [SOURCE]


_STOPPED_AGAIN: Final = """
import os
import signal
import sys

from oncospec.cli import main


class Late:
    def write(self, text):
        written = os.write(2, text.encode())
        for stop in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            os.kill(os.getpid(), stop)
        return written

    def flush(self):
        pass


def held(*_, **__):
    os.kill(os.getpid(), signal.SIGTERM)


import oncospec.cli
oncospec.cli._build = held
sys.stderr = Late()
sys.exit(main(sys.argv[1:]))
"""
"""`oncospec` whose build is sent TERM, and which is sent HUP, INT and TERM once it has said that it was stopped."""


def test_a_signal_after_a_stopped_build_has_cleaned_up_does_not_change_its_exit(tmp_path: Path) -> None:
    """Given a build stopped by TERM that has cleaned up and said so, when further signals come before the process has
    ended, then it still exits 143 with its one line."""
    build = subprocess.run(  # noqa: S603 - this interpreter, the test's own arguments
        [sys.executable, '-c', _STOPPED_AGAIN, 'build', 'ncit', str(tmp_path / SOURCE), str(tmp_path / 'state')],
        capture_output=True,
        text=True,
        timeout=_HANG_GUARD_SECONDS,
        check=False,
    )

    assert build.returncode == 143
    assert build.stderr == 'build: stopped by SIGTERM, nothing left half done\n'


def test_a_stopped_build_holds_further_stops_back_from_its_callers_handlers(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given a caller with its own handler of TERM, when a build it runs is stopped by TERM and a second TERM comes
    after the build has returned, then the second one is held back, not given to that handler, which would change how
    the process ends."""
    came: list[int] = []

    def stopped(_args: object) -> None:
        signal.raise_signal(signal.SIGTERM)

    monkeypatch.setattr('oncospec.cli._build', stopped)
    mask = signal.pthread_sigmask(signal.SIG_BLOCK, ())
    previous = signal.signal(signal.SIGTERM, lambda number, _frame: came.append(number))
    try:
        status = main(['build', 'ncit', SOURCE, 'state', '--without-history'])
        signal.raise_signal(signal.SIGTERM)  # to this thread: another one in the process has no part in the block
        held = cast('set[signal.Signals]', signal.sigpending())
        before = list(came)
    finally:
        _ = signal.pthread_sigmask(signal.SIG_SETMASK, mask)  # the held one comes now, while the handler is the test's
        _ = signal.signal(signal.SIGTERM, previous)

    assert status == 143
    assert signal.SIGTERM in held
    assert before == []
    assert came == [signal.SIGTERM]


@pytest.mark.parametrize('refused', [False, True], ids=['built', 'refused'])
def test_a_build_leaves_its_callers_signal_handlers_as_they_were(tmp_path: Path, refused: bool) -> None:
    """Given a process with its own handlers of HUP, INT and TERM, when it runs a build in itself (a test, a script),
    whether the build publishes or is refused, then afterwards those handlers are its own again: the build's stop
    handling ends with the build."""
    _ = (tmp_path / SOURCE).write_text(RELEASE, encoding='utf-8')
    target = _inside_a_state(tmp_path) if refused else tmp_path / 'state'
    stops = (signal.SIGHUP, signal.SIGINT, signal.SIGTERM)

    def own(_number: int, _frame: object) -> None:
        """The caller's own handler, set before the build: not the one pytest or a runner left."""

    previous = {stop: signal.signal(stop, own) for stop in stops}
    try:
        status = main(['build', 'ncit', str(tmp_path / SOURCE), str(target), '--without-history'])

        after = {stop: signal.getsignal(stop) for stop in stops}
    finally:
        for stop, handler in previous.items():
            _ = signal.signal(stop, handler)

    assert status == (1 if refused else 0)
    assert after == dict.fromkeys(stops, own)


def test_of_three_builds_into_one_target_one_publishes_and_the_others_say_why_on_one_line(tmp_path: Path) -> None:
    """Given three builds into one target, each under way, when they end one after the other, then the first publishes
    the state, whose files hold their checksums, and each of the others exits 1 with one line naming the target, no
    traceback, and its temporary directory removed."""
    state = tmp_path / 'state'
    builds = [_held_build(tmp_path, state) for _ in range(3)]
    ended: list[tuple[int, str]] = []

    for build in builds:
        _, error = build.communicate('\n', timeout=_HANG_GUARD_SECONDS)
        ended.append((build.returncode, error))

    assert [status for status, _ in ended] == [0, 1, 1]
    assert all(error.count('\n') == 1 and str(state) in error and 'Traceback' not in error for _, error in ended[1:])
    assert sorted(path.name for path in tmp_path.iterdir()) == [SOURCE, 'state']
    files = cast('dict[str, str]', json.loads((state / 'manifest.json').read_text(encoding='utf-8'))['files'])
    assert {name: hashlib.sha256((state / name).read_bytes()).hexdigest() for name in files} == files


def test_a_build_that_cannot_write_its_target_says_why_on_one_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Given a target whose parent the build may not write, then exit 1 with one line naming the path and the
    system's reason, no traceback."""
    _ = (tmp_path / SOURCE).write_text(RELEASE, encoding='utf-8')
    closed = tmp_path / 'closed'
    closed.mkdir(mode=0o500)
    try:
        status = main(['build', 'ncit', str(tmp_path / SOURCE), str(closed / 'state'), '--without-history'])
    finally:
        closed.chmod(0o700)

    error = capsys.readouterr().err
    assert status == 1
    assert error.startswith(f'{closed}/.state.')
    assert error.endswith(': Permission denied\n')
    assert error.count('\n') == 1


# --- sources that are not regular files, or not only a zip ---------------------------------------------------------

_COMMAND: Final = 'import sys; from oncospec.cli import main; sys.exit(main(sys.argv[1:]))'
_HANG_GUARD_SECONDS: Final = 30


def _fifo(path: Path) -> Path:
    os.mkfifo(path)
    return path


def _directory(path: Path) -> Path:
    path.mkdir()
    return path


UNUSABLE: Final[dict[str, Callable[[Path], Path]]] = {
    'a FIFO nobody writes to': _fifo,
    'a directory': _directory,
    '/dev/zero': lambda _: Path('/dev/zero'),
}


@pytest.mark.parametrize('case', UNUSABLE)
@pytest.mark.parametrize('which', ['owl', 'history', 'export'])
def test_a_source_that_is_not_a_regular_file_is_refused_at_once(tmp_path: Path, which: str, case: str) -> None:
    """The command runs in a process of its own, ended if it does not answer: a source that blocks or never ends
    fails the test instead of hanging the run."""
    unusable = UNUSABLE[case](tmp_path / 'unusable')
    owl = tmp_path / SOURCE
    _ = owl.write_text(RELEASE, encoding='utf-8')
    state = str(tmp_path / 'state')
    arguments = {
        'owl': ['build', 'ncit', str(unusable), state, '--without-history'],
        'history': ['build', 'ncit', str(owl), state, '--history', str(unusable)],
        'export': ['build', 'cadsr', str(unusable), state],
    }[which]

    try:
        done = subprocess.run(  # noqa: S603
            [sys.executable, '-c', _COMMAND, *arguments],
            capture_output=True,
            text=True,
            timeout=_HANG_GUARD_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f'the build did not answer for {which} from {case}: it read or waited instead of refusing')

    assert done.returncode == 1
    assert unusable.name in done.stderr
    assert 'Traceback' not in done.stderr
    assert not (tmp_path / 'state').exists()


def test_a_directory_given_as_the_release_is_refused_naming_it(tmp_path: Path) -> None:
    """The same refusal in this process, where a directory, unlike a FIFO, cannot block the run."""
    (tmp_path / 'release').mkdir()

    _ = _refused(tmp_path, partial(ncit.build, tmp_path / 'release', history=None), 'release', 'not a regular file')


def _zip_prefix(tmp_path: Path) -> bytes:
    """A whole zip of its own, to stand before another."""
    tmp_path.mkdir()
    with zipfile.ZipFile(tmp_path / 'prefix.zip', 'w') as archive:
        archive.writestr('decoy.txt', b'decoy')
    return (tmp_path / 'prefix.zip').read_bytes()


@pytest.mark.parametrize('prefix', ['an HTML page', 'a zip of its own'])
@pytest.mark.parametrize('which', ['history', 'export'])
def test_a_zip_with_bytes_before_its_first_member_fails_the_build(tmp_path: Path, which: str, prefix: str) -> None:
    if which == 'export':
        source = write_zip(tmp_path, {FIRST: ROW})
        build = _cadsr(tmp_path, {FIRST: ROW})
    else:
        owl = tmp_path / SOURCE
        _ = owl.write_text(RELEASE, encoding='utf-8')
        source = write_history(tmp_path, 'C900001|create|12-Aug-03|null')
        build = partial(ncit.build, owl, history=source)
    before = HTML if prefix == 'an HTML page' else _zip_prefix(tmp_path / 'p')
    _ = source.write_bytes(before + source.read_bytes())
    assert zipfile.is_zipfile(source)

    _ = _refused(tmp_path, build, source.name)


@pytest.mark.parametrize(
    'text',
    ['<?xml version="1.0" encoding="UTF-16"?>', ''],
    ids=['declared UTF-16', 'undeclared'],
)
def test_a_release_in_utf_16_without_a_byte_order_mark_fails_the_build(tmp_path: Path, text: str) -> None:
    """Given the release written in UTF-16LE without a byte order mark (so its first byte is `<`), with or without a
    declaration, then the build fails naming the file: only UTF-8 is read."""
    source = tmp_path / SOURCE
    _ = source.write_bytes((text + RELEASE.removeprefix('<?xml version="1.0"?>')).encode('utf-16-le'))

    _ = _refused(tmp_path, partial(ncit.build, source, history=None), SOURCE)


def test_a_read_error_after_the_release_is_opened_is_a_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Given an I/O error while the release is read, after it was opened, then the build fails naming the file with
    the error's reason, never a traceback."""
    source = tmp_path / SOURCE
    _ = source.write_text(RELEASE, encoding='utf-8')

    def failing(*_: object) -> str:
        raise OSError(5, 'Input/output error')

    monkeypatch.setattr('hashlib.file_digest', failing)

    message = _refused(tmp_path, partial(ncit.build, source, history=None))
    assert message == f'{SOURCE}: Input/output error'


def test_a_read_error_after_the_history_file_is_opened_is_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Given an I/O error while the history file is read, after it was opened (the release reads well), then the build
    fails naming the history file with the error's reason, never a traceback."""
    source = tmp_path / SOURCE
    _ = source.write_text(RELEASE, encoding='utf-8')
    history = write_history(tmp_path, 'C900001|create|12-Aug-03|null')
    digest = hashlib.file_digest

    def failing(handle: BufferedReader, name: str) -> object:
        if os.fstat(handle.fileno()).st_ino == history.stat().st_ino:
            raise OSError(5, 'Input/output error')
        return digest(handle, name)

    monkeypatch.setattr('hashlib.file_digest', failing)

    message = _refused(tmp_path, partial(ncit.build, source, history=history))
    assert message == f'{history.name}: Input/output error'


@pytest.mark.parametrize('source', ['ncit', 'cadsr'])
def test_a_build_inside_a_published_state_is_refused_before_it_writes_anything_there(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    """Given a target inside a published state that nothing may be written into (its directory read-only), then the
    refusal is the published state's, not the system's for a temporary directory: the build checks before it makes
    one there."""
    target = _inside_a_state(tmp_path)
    if source == 'ncit':
        _ = (tmp_path / SOURCE).write_text(RELEASE, encoding='utf-8')
        arguments = ['build', 'ncit', str(tmp_path / SOURCE), str(target), '--without-history']
    else:
        arguments = ['build', 'cadsr', str(write_zip(tmp_path, {FIRST: ROW})), str(target)]
    published = tmp_path / 'published'
    published.chmod(0o500)
    try:
        status = main(arguments)
    finally:
        published.chmod(0o700)

    assert status == 1
    assert 'is inside the published state' in capsys.readouterr().err


def test_a_state_published_around_a_build_while_it_runs_refuses_its_rename(tmp_path: Path) -> None:
    """Given a build under way, when its target's parent becomes a published state before the build ends, then the
    build is refused at its rename, naming that state, and leaves neither its target nor its temporary directory."""
    parent = tmp_path / 'parent'
    parent.mkdir()

    with pytest.raises(BuildError, match='is inside the published state'), states.publishing(parent / 'state'):
        _ = (parent / 'manifest.json').write_text('{}', encoding='utf-8')

    assert sorted(path.name for path in parent.iterdir()) == ['manifest.json']
