"""Build a caDSR registry content state from the public caDSR XML export (not yet written: the red of #30)."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


class BuildError(Exception):
    """The export cannot be built into a state; nothing is written."""


def build(source: Path, state_dir: Path) -> None:
    """Not yet written."""
    raise NotImplementedError(source, state_dir)
