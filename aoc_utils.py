"""Small helpers for Advent of Code solutions.

Use them with ``from aoc_utils import *``. Besides the helpers below this also brings in the
modules you reach for most often (re, math, heapq, itertools, functools, collections) and a
few of their names (Counter, defaultdict, deque, cache, ...).
"""
from __future__ import annotations

import collections
import functools
import heapq
import itertools
import math
import re
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Hashable, Iterable, Iterator, Sequence
from functools import cache, reduce
from itertools import combinations, count, pairwise, permutations, product

__all__ = [
    # modules and common names
    "re", "math", "heapq", "itertools", "functools", "collections",
    "Counter", "defaultdict", "deque", "cache", "reduce",
    "combinations", "count", "pairwise", "permutations", "product",
    # parsing
    "lines", "blocks", "ints", "uints", "words",
    # grids
    "Pos", "grid", "grid_size", "matrix", "find", "in_bounds", "print_grid",
    "DIRS4", "DIRS8", "UP", "RIGHT", "DOWN", "LEFT", "add", "neighbors4", "neighbors8", "manhattan",
    # sequences
    "transpose", "chunks", "windows", "sign",
    # search
    "bfs", "dijkstra",
]

Pos = tuple[int, int]

# ---------------------------------------------------------------------------- parsing

_INT = re.compile(r"-?\d+")
_UINT = re.compile(r"\d+")


def lines(data: str) -> list[str]:
    """The input split into lines (leading/trailing blank lines removed, indentation kept)."""
    return data.strip("\n").split("\n")


def blocks(data: str) -> list[str]:
    """The input split into paragraphs separated by blank lines."""
    return re.split(r"\n[ \t]*\n", data.strip("\n"))


def ints(text: str) -> list[int]:
    """All integers in `text`, including negative ones: ints("x=-3, y=12") -> [-3, 12]."""
    return [int(x) for x in _INT.findall(text)]


def uints(text: str) -> list[int]:
    """All unsigned integers in `text` (a '-' is treated as a separator): uints("1-3") -> [1, 3]."""
    return [int(x) for x in _UINT.findall(text)]


def words(text: str) -> list[str]:
    """`text` split on whitespace."""
    return text.split()


# ---------------------------------------------------------------------------- grids

UP, RIGHT, DOWN, LEFT = (-1, 0), (0, 1), (1, 0), (0, -1)
DIRS4: list[Pos] = [UP, RIGHT, DOWN, LEFT]  # clockwise, as (row, col) deltas
DIRS8: list[Pos] = [(-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)]


def grid(data: str) -> dict[Pos, str]:
    """A character grid as {(row, col): char}. Missing keys are outside the grid."""
    return {(r, c): ch for r, row in enumerate(lines(data)) for c, ch in enumerate(row)}


def grid_size(data: str) -> tuple[int, int]:
    """(rows, cols) of a character grid."""
    rows = lines(data)
    return len(rows), max(len(r) for r in rows)


def matrix(data: str, cast: Callable = str) -> list[list]:
    """The grid as a list of rows, every cell passed through `cast` (e.g. matrix(data, int))."""
    return [[cast(ch) for ch in row] for row in lines(data)]


def find(g: dict[Pos, str], value: str) -> list[Pos]:
    """All positions in grid `g` holding `value`."""
    return [p for p, v in g.items() if v == value]


def in_bounds(pos: Pos, rows: int, cols: int) -> bool:
    """True if `pos` lies inside a rows x cols grid."""
    return 0 <= pos[0] < rows and 0 <= pos[1] < cols


def add(a: Pos, b: Pos) -> Pos:
    """Component-wise sum of two positions."""
    return a[0] + b[0], a[1] + b[1]


def neighbors4(pos: Pos) -> Iterator[Pos]:
    """The 4 orthogonal neighbours of `pos`."""
    r, c = pos
    for dr, dc in DIRS4:
        yield r + dr, c + dc


def neighbors8(pos: Pos) -> Iterator[Pos]:
    """The 8 neighbours of `pos`, diagonals included."""
    r, c = pos
    for dr, dc in DIRS8:
        yield r + dr, c + dc


def manhattan(a: Sequence[int], b: Sequence[int]) -> int:
    """Manhattan (taxicab) distance between two points of any dimension."""
    return sum(abs(x - y) for x, y in zip(a, b))


def print_grid(g: dict[Pos, str] | Iterable[Pos], fill: str = ".") -> None:
    """Print a sparse grid: a {pos: char} dict, or a set of positions drawn as '#'."""
    cells = g if isinstance(g, dict) else {p: "#" for p in g}
    if not cells:
        print("(empty)")
        return
    rs = [p[0] for p in cells]
    cs = [p[1] for p in cells]
    for r in range(min(rs), max(rs) + 1):
        print("".join(str(cells.get((r, c), fill)) for c in range(min(cs), max(cs) + 1)))


# ---------------------------------------------------------------------------- sequences

def transpose(rows: Iterable[Sequence]) -> list[list]:
    """Rows become columns."""
    return [list(col) for col in zip(*rows)]


def chunks(seq: Sequence, n: int) -> list[Sequence]:
    """Consecutive non-overlapping pieces of length n (the last may be shorter)."""
    return [seq[i:i + n] for i in range(0, len(seq), n)]


def windows(seq: Sequence, n: int) -> list[Sequence]:
    """All overlapping windows of length n: windows([1,2,3], 2) -> [[1,2], [2,3]]."""
    return [seq[i:i + n] for i in range(len(seq) - n + 1)]


def sign(x: int | float) -> int:
    """-1, 0 or 1."""
    return (x > 0) - (x < 0)


# ---------------------------------------------------------------------------- search

def bfs(start: Hashable, neighbors: Callable[[Hashable], Iterable[Hashable]],
        goal: Hashable | Callable[[Hashable], bool] | None = None) -> dict:
    """Breadth-first search. Returns {node: steps from start}.

    With `goal` (a node or a predicate) the search stops as soon as the goal is reached.
    """
    is_goal = goal if callable(goal) else (lambda n: n == goal)
    dist = {start: 0}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if goal is not None and is_goal(node):
            break
        for nxt in neighbors(node):
            if nxt not in dist:
                dist[nxt] = dist[node] + 1
                queue.append(nxt)
    return dist


def dijkstra(start: Hashable, neighbors: Callable[[Hashable], Iterable[tuple[Hashable, int]]],
             goal: Hashable | Callable[[Hashable], bool] | None = None) -> dict:
    """Shortest paths with weighted edges. `neighbors(node)` yields (next_node, cost).

    Returns {node: cost from start}; stops early once `goal` (node or predicate) is popped.
    """
    is_goal = goal if callable(goal) else (lambda n: n == goal)
    dist = {start: 0}
    heap = [(0, next(_tiebreak), start)]
    while heap:
        d, _, node = heapq.heappop(heap)
        if d > dist.get(node, math.inf):
            continue
        if goal is not None and is_goal(node):
            break
        for nxt, cost in neighbors(node):
            nd = d + cost
            if nd < dist.get(nxt, math.inf):
                dist[nxt] = nd
                heapq.heappush(heap, (nd, next(_tiebreak), nxt))
    return dist


_tiebreak = itertools.count()
