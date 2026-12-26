"""README.md's fenced blocks as the commands and answers they hold, read from the file at run time, for
`tests/test_readme.py`: the README is the only source, so nothing here repeats its text."""

from dataclasses import dataclass
import re
import shlex
from typing import Final

from tests.service_support import ROOT

SHELL: Final = ('sh', 'bash')
CONSOLE: Final = 'console'
_FENCE: Final = re.compile(r'^```(?P<language>[^\n]*)\n(?P<body>.*?)^```$', re.MULTILINE | re.DOTALL)
_ASSIGNMENT: Final = re.compile(r'[A-Za-z_]\w*=.*', re.DOTALL)


@dataclass(frozen=True)
class Command:
    """One shell command of a block: `block` is the block's number, `text` as written (continuations joined), `words`
    as the shell splits it, comments dropped."""

    block: int
    text: str
    words: tuple[str, ...]

    @property
    def line(self) -> str:
        return ' '.join(self.words)

    @property
    def assignments(self) -> dict[str, str]:
        """The `NAME=value` words before the program."""
        found: dict[str, str] = {}
        for word in self.words:
            if not _ASSIGNMENT.fullmatch(word):
                break
            name, _, value = word.partition('=')
            found[name] = value
        return found

    @property
    def uv_run(self) -> tuple[bool, tuple[str, ...]] | None:
        """For `uv run [--env-file .env] ...`: whether it reads `.env`, and the program with its arguments."""
        words = self.words[len(self.assignments) :]
        if words[:2] != ('uv', 'run'):
            return None
        reads_env = words[2:4] == ('--env-file', '.env')
        return reads_env, words[4 if reads_env else 2 :]

    @property
    def oncospec(self) -> tuple[str, ...] | None:
        """The arguments of an `uv run ... oncospec` command."""
        run = self.uv_run
        return run[1][1:] if run and run[1][:1] == ('oncospec',) else None

    @property
    def script(self) -> tuple[str, tuple[str, ...]] | None:
        """The module name and arguments of an `uv run ... python` command on a script of this repository."""
        run = self.uv_run
        program = list(run[1]) if run else []
        if program[:2] == ['python', '-m']:
            return program[2], tuple(program[3:])
        if program[:1] == ['python']:
            return program[1].removesuffix('.py').replace('/', '.'), tuple(program[2:])
        return None


def fenced_blocks() -> list[tuple[str, str]]:
    """Each fenced block of README.md as its language and body."""
    text = (ROOT / 'README.md').read_text(encoding='utf-8')
    return [(match['language'].strip(), match['body']) for match in _FENCE.finditer(text)]


def shell_commands(block: int, body: str) -> list[Command]:
    """The block's commands: a line, joined with the next ones while a quote is open or it ends in `\\`, `&&`, `||`
    or `|`."""
    found: list[Command] = []
    pending = ''
    for line in body.replace('\\\n', ' ').splitlines():
        pending = f'{pending}\n{line}' if pending else line
        try:
            words = shlex.split(pending, comments=True)
        except ValueError:  # a quote is still open
            continue
        if words and words[-1] in {'&&', '||', '|'}:
            continue
        if words:
            found.append(Command(block, pending, tuple(words)))
        pending = ''
    assert not pending, f'an unfinished command in README.md: {pending}'
    return found


def commands() -> list[Command]:
    """Every command of every `sh` and `bash` block."""
    return [
        command
        for block, (language, body) in enumerate(fenced_blocks())
        if language in SHELL
        for command in shell_commands(block, body)
    ]


@dataclass(frozen=True)
class Exchange:
    """A console block's command and the answer shown below it."""

    command: Command
    status: str
    headers: dict[str, str]
    body: str
    """The beginning of the body as shown, without the closing `…`; empty where none is shown."""


def exchanges() -> list[Exchange]:
    """Every `$ ` command of every console block with its shown answer."""
    found: list[Exchange] = []
    for block, (language, body) in enumerate(fenced_blocks()):
        if language != CONSOLE:
            continue
        for part in re.split(r'^\$ ', body, flags=re.MULTILINE)[1:]:
            lines = part.splitlines()
            end = next(number for number, line in enumerate(lines) if not line.endswith('\\')) + 1
            [command] = shell_commands(block, '\n'.join(lines[:end]))
            answer = lines[end:]
            blank = answer.index('') if '' in answer else len(answer)
            headers = dict(line.split(': ', 1) for line in answer[1:blank])
            shown = '\n'.join(answer[blank + 1 :]).strip().removesuffix('…')
            found.append(Exchange(command, answer[0], headers, shown))
    return found


def fixture_blocks() -> set[int]:
    """The blocks that build from a committed fixture, whose `oncospec` commands the tests run; the other blocks take
    releases that are not in the repository."""
    return {
        command.block
        for command in commands()
        if (command.oncospec or ())[:1] == ('build',)
        and any(word.startswith('tests/fixtures/') for word in command.words)
    }


def is_container(command: Command) -> bool:
    """A `bash -c` script run in the compose container."""
    return command.words[:3] == ('docker', 'compose', 'exec') and command.words[-3:-1] == ('bash', '-c')


def writes_env_file(command: Command) -> bool:
    """The command in a subshell that writes `.env`."""
    return command.words[0].startswith('(umask') and '.env' in command.line
