"""Load built content states into PostgreSQL, switch which one `current` names, and resolve a request's state.

Stub for the red run of M0.2 PR B: the signatures only; nothing is loaded, switched or resolved yet.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    import asyncpg

LAYOUT = 1
"""The table layout this loader writes and a reader of layout 1 can read."""


class StoreError(Exception):
    """A load or a switch is refused; the message says why and names the state."""


@dataclass(frozen=True)
class State:
    """A loaded content state: its terminology, release version, table layout and schema."""

    terminology: str
    version: str
    layout: int
    schema: str


async def load(connection: asyncpg.Connection, state_dir: Path) -> None:
    """Load the built state in `state_dir` into a schema of its own, in one transaction; never activates it."""
    del connection, state_dir


async def activate(connection: asyncpg.Connection, terminology: str, version: str) -> None:
    """Make the loaded state `terminology@version` the one `terminology@current` resolves to."""
    del connection, terminology, version


async def resolve(connection: asyncpg.Connection, terminology: str, version: str) -> State | None:
    """The loaded state `terminology@version`, where `version` may be `current`; None if there is none."""
    del connection, terminology, version
    return None
