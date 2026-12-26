"""The parent graph of an NCIt release (`oncospec.ncit`): its closure, and the bound on the work of a concept's
paths (A4's paths builds every path of the concept it is asked for)."""

from oncospec.states import BuildError


def number(code: str) -> int:
    """A code's number, its order: C, R and A codes are a letter and digits without a leading zero."""
    return int(code[1:])


def closure(parents: dict[str, list[tuple[str, bool]]], bound: int) -> list[tuple[str, str, int]]:
    """Every (ancestor, descendant, depth) over the parent edges of both kinds, without the self pair, `depth` the
    fewest edges; ordered by ancestor number, depth and descendant number. A cycle fails the build, and so do more
    than `bound` rows, counted as each concept's ancestors are added: a small file cannot make the build hold more."""
    up = {code: [parent for parent, _ in edges] for code, edges in parents.items()}
    rows: list[tuple[str, str, int]] = []
    for descendant in up:
        rows.extend((ancestor, descendant, at) for ancestor, at in _ancestors(descendant, up).items())
        if len(rows) > bound:
            raise BuildError(
                f'the closure of the parent edges passes {bound} rows: {len(rows)} counted at {descendant}'
            )
    rows.sort(key=lambda row: (number(row[0]), row[2], number(row[1])))
    return rows


def _ancestors(descendant: str, up: dict[str, list[str]]) -> dict[str, int]:
    """`descendant`'s ancestors, each at the fewest edges up to it; a cycle back to it fails the build."""
    depths: dict[str, int] = {}
    frontier, depth = up[descendant], 1
    while frontier:
        found = [code for code in dict.fromkeys(frontier) if code not in depths]
        if descendant in found:
            raise BuildError(f'{descendant}: a cycle of parents leads back to it')
        for code in found:
            depths[code] = depth
        frontier, depth = [parent for code in found for parent in up.get(code, [])], depth + 1
    return depths


def check_path_work(parents: dict[str, list[tuple[str, bool]]], bound: int) -> None:
    """No concept's paths up to a root sum to more than `bound` concepts: each parent pair once, a parent
    without a class ending its path. The graph has no cycle (`closure` refused one)."""
    work: dict[str, tuple[int, int]] = {}  # a concept's number of paths and their summed length
    for start in parents:
        stack = [start]
        while stack:
            code = stack[-1]
            above = list(dict.fromkeys(parent for parent, _ in parents.get(code, [])))
            waiting = [parent for parent in above if parent not in work]
            if waiting:
                stack.extend(waiting)
                continue
            _ = stack.pop()
            paths = sum(work[parent][0] for parent in above) or 1
            work[code] = (paths, sum(work[parent][0] + work[parent][1] for parent in above) or 1)
            if work[code][1] > bound:
                raise BuildError(f'{code}: its paths up to a root hold more than {bound} concepts in all')
