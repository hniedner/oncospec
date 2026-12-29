# pyright: reportAny=false
# (argparse's namespace and the JSON of the meta files)
"""A mutmut run split over parallel parts by mutant name, and the check that the parts tested every mutant
(`.github/workflows/mutmut.yml`).

Usage:
    python -m scripts.mutmut_parts select <mutants-dir> <parts> <selected.txt> <generated.txt> [-- pattern ...] \
        >> "$GITHUB_OUTPUT"
    python -m scripts.mutmut_parts share <selected.txt> <parts> <part> > share.txt
    python -m scripts.mutmut_parts merge <selected.txt> <generated.txt> <parts> <results-dir> <summary.md>

`select` writes to `<selected.txt>`, sorted and one per line, the mutants that mutmut generated in `<mutants-dir>`
(the keys of `exit_code_by_key` in each `*.meta` file) that an fnmatch pattern matches, as `mutmut run` selects
them (a name is a pattern that matches itself), and to `<generated.txt>` every mutant generated, selected or not.
No pattern selects every mutant. It prints `count`, the number
selected, `parts`, the smaller of `<parts>` (1 to 256, GitHub's limit of a matrix) and `count`, so that no part is
empty, and `list`, the parts' numbers as a JSON list. Exit 1 if no mutant is selected.

`share` prints part `<part>` (0 to `<parts>` - 1) of the selection: the sorted names dealt out in turn, so each name
lands in exactly one part, the same one on every run, and the parts together are the selection. Exit 1 if the part
gets no name: `mutmut run` without a name runs every mutant.

`merge` reads the `*.meta` files of each part from `<results-dir>/part-<part>/` and takes for each selected name
the exit code that the part it was dealt to recorded. A name has a result when that code is not null. It writes
`<summary.md>`, and prints it: the selected and resulted counts, each part's share and results, the count per status
(mutmut's own reading of the exit codes, as `mutmut results` gives it), and each survived, timeout and suspicious
name. Exit 1, naming why, unless every selected name has a result, every part has at least one, and each part that
left meta files generated exactly the mutants of `<generated.txt>`: a mutant that `select` did not generate is never
selected, and the run would pass without it.
"""

import argparse
from collections import Counter
import fnmatch
import json
from pathlib import Path
import sys
from typing import TYPE_CHECKING
from typing import Final

from mutmut.stats import status_by_exit_code

if TYPE_CHECKING:
    from collections.abc import Iterable
    from collections.abc import Sequence

MOST_PARTS: Final = 256
LISTED: Final = ('survived', 'timeout', 'suspicious')


def exit_codes(directory: Path) -> dict[str, int | None]:
    """The exit code by mutant name of every `*.meta` file under `directory`; null where it is not tested."""
    codes: dict[str, int | None] = {}
    for meta in sorted(directory.rglob('*.meta')):
        codes.update(json.loads(meta.read_text(encoding='utf-8'))['exit_code_by_key'])
    return codes


def select(names: Iterable[str], patterns: Sequence[str]) -> list[str]:
    """The sorted names that `patterns` selects as `mutmut run` does; all of them without a pattern."""
    return sorted(name for name in names if not patterns or any(fnmatch.fnmatch(name, pattern) for pattern in patterns))


def share(names: Sequence[str], parts: int, part: int) -> list[str]:
    """Part `part` of `parts`: every `parts`-th name of the sorted names, from the `part`-th on."""
    return sorted(names)[part::parts]


def merge(names: Sequence[str], every: Sequence[str], parts: int, results: Path) -> tuple[str, list[str]]:
    """The summary of the parts' results under `results` for the selected `names`, and the check's failures, `every`
    being every mutant `select` generated."""
    codes: dict[str, int | None] = {}
    rows: list[str] = []
    failures: list[str] = []
    for part in range(parts):
        given = share(names, parts, part)
        recorded = exit_codes(results / f'part-{part}')
        codes.update({name: recorded.get(name) for name in given})
        done = sum(codes[name] is not None for name in given)
        rows.append(f'| {part} | {len(given)} | {done} |')
        if given and not done:
            failures.append(f'part {part} has no result for any of its {len(given)} mutants')
        if recorded:
            failures += _generated(part, set(recorded), set(every))
    done = sum(code is not None for code in codes.values())
    if done != len(names):
        failures.insert(0, f'{done} of {len(names)} selected mutants have a result')
    head = [f'Selected: {len(names)}. With a result: {done}.', '', *(f'- Failed: {each}' for each in failures)]
    return _summary(head, rows, {name: status_by_exit_code[code] for name, code in codes.items()}), failures


def _generated(part: int, theirs: set[str], ours: set[str]) -> list[str]:
    more, fewer = sorted(theirs - ours), sorted(ours - theirs)
    return [
        *([f'part {part} generated {len(more)} mutant that select did not: {", ".join(more)}'] if more else []),
        *([f'part {part} did not generate {len(fewer)} mutant that select did: {", ".join(fewer)}'] if fewer else []),
    ]


def _summary(head: list[str], rows: list[str], status: dict[str, str]) -> str:
    counts = Counter(status.values())
    lines = [
        '# Mutation run',
        '',
        *head,
        '',
        '| Part | Mutants | With a result |',
        '| ---: | ---: | ---: |',
        *rows,
        '',
        '| Status | Mutants |',
        '| --- | ---: |',
        *(f'| {each} | {counts[each]} |' for each in dict.fromkeys(status_by_exit_code.values())),
    ]
    for each in LISTED:
        listed = sorted(name for name, of in status.items() if of == each)
        lines += ['', f'## {each.capitalize()} ({len(listed)})', '', *(f'- `{name}`' for name in listed)]
    return '\n'.join(lines) + '\n'


def _parts(text: str) -> int:
    parts = int(text)
    if not 1 <= parts <= MOST_PARTS:
        message = f'must be from 1 to {MOST_PARTS}, not {parts}'
        raise argparse.ArgumentTypeError(message)
    return parts


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description='A mutmut run split over parallel parts by mutant name.')
    commands = parser.add_subparsers(dest='command', required=True)
    selecting = commands.add_parser('select')
    _ = selecting.add_argument('mutants', type=Path)
    _ = selecting.add_argument('parts', type=_parts)
    _ = selecting.add_argument('selected', type=Path)
    _ = selecting.add_argument('generated', type=Path)
    _ = selecting.add_argument('patterns', nargs='*')
    sharing = commands.add_parser('share')
    _ = sharing.add_argument('selected', type=Path)
    _ = sharing.add_argument('parts', type=_parts)
    _ = sharing.add_argument('part', type=int)
    merging = commands.add_parser('merge')
    _ = merging.add_argument('selected', type=Path)
    _ = merging.add_argument('generated', type=Path)
    _ = merging.add_argument('parts', type=_parts)
    _ = merging.add_argument('results', type=Path)
    _ = merging.add_argument('summary', type=Path)
    return parser


def main(argv: Sequence[str]) -> int:
    """Run one command; its exit status."""
    parser = _parser()
    args = parser.parse_args(argv)
    if args.command == 'select':
        return _select(args.mutants, args.parts, args.selected, args.generated, args.patterns)
    names = args.selected.read_text(encoding='utf-8').split()
    if args.command == 'merge':
        every = args.generated.read_text(encoding='utf-8').split()
        summary, failures = merge(names, every, args.parts, args.results)
        _ = args.summary.write_text(summary, encoding='utf-8')
        _ = sys.stdout.write(summary)
        return _fail(failures)
    if not 0 <= args.part < args.parts:
        parser.error(f'part must be from 0 to {args.parts - 1}, not {args.part}')
    given = share(names, args.parts, args.part)
    if not given:
        return _fail([f'part {args.part} of {args.parts} has no mutant'])
    _ = sys.stdout.write(''.join(f'{name}\n' for name in given))
    return 0


def _select(mutants: Path, most: int, selected: Path, generated: Path, patterns: Sequence[str]) -> int:
    codes = exit_codes(mutants)
    names = select(codes, patterns)
    if not names:
        return _fail([f'no mutant in {mutants} matches {list(patterns)}'])
    _ = selected.write_text(''.join(f'{name}\n' for name in names), encoding='utf-8')
    _ = generated.write_text(''.join(f'{name}\n' for name in sorted(codes)), encoding='utf-8')
    parts = min(most, len(names))
    _ = sys.stdout.write(f'count={len(names)}\nparts={parts}\nlist={json.dumps(list(range(parts)))}\n')
    return 0


def _fail(failures: list[str]) -> int:
    for failure in failures:
        _ = sys.stderr.write(f'{failure}\n')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
