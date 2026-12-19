"""`oncospec`: `build ncit <source.owl> <state-dir>`, `load <state-dir>`, `activate <terminology@version>`."""

import argparse
from pathlib import Path
import sys
from typing import TYPE_CHECKING

from oncospec.ncit import BuildError
from oncospec.ncit import build

if TYPE_CHECKING:
    from collections.abc import Sequence


class _Arguments(argparse.Namespace):
    terminology: str = ''
    source: Path = Path()
    state_dir: Path = Path()
    command: str = ''
    state: str = ''


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command; 0 on success, 1 with the reason on stderr when a build is refused."""
    parser = argparse.ArgumentParser(prog='oncospec')
    commands = parser.add_subparsers(required=True)
    builder = commands.add_parser('build')
    builder.set_defaults(command='build')
    _ = builder.add_argument('terminology', choices=['ncit'])
    _ = builder.add_argument('source', type=Path)
    _ = builder.add_argument('state_dir', type=Path)
    loader = commands.add_parser('load')
    loader.set_defaults(command='load')
    _ = loader.add_argument('state_dir', type=Path)
    activator = commands.add_parser('activate')
    activator.set_defaults(command='activate')
    _ = activator.add_argument('state')
    args = parser.parse_args(argv, namespace=_Arguments())
    if args.command != 'build':
        return 0  # Stub for the red run of M0.2 PR B.
    try:
        build(args.source, args.state_dir)
    except BuildError as error:
        _ = sys.stderr.write(f'{error}\n')
        return 1
    return 0
