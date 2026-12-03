"""Column headers of a symbol matrix: horizontal text above a column, or text rotated to ~45 degrees
(Chubb). Rotated text arrives as separate runs on one diagonal, so runs are merged along their line.
"""

import math
from dataclasses import dataclass

from core.models.blocks import BBox, Word

ROTATED = 20.0  # degrees: more than this counts as a rotated header
_LINE_TOL = 4.0  # perpendicular distance within which runs share one diagonal line
_BAND = 70.0  # how far above the first row a horizontal header may sit


@dataclass(frozen=True)
class Run:
    text: str
    start_x: float
    start_y: float
    words: tuple[Word, ...]


def _start(w: Word) -> tuple[float, float]:
    """Where the text begins: the corner its reading direction leaves from."""
    ux, uy = math.cos(math.radians(w.rotation)), math.sin(math.radians(w.rotation))
    return (w.box.x0 if ux >= 0 else w.box.x1, w.box.y1 if uy <= 0 else w.box.y0)


def _along(w: Word) -> float:
    sx, sy = _start(w)
    r = math.radians(w.rotation)
    return sx * math.cos(r) + sy * math.sin(r)


def _across(w: Word) -> float:
    sx, sy = _start(w)
    r = math.radians(w.rotation)
    return sx * -math.sin(r) + sy * math.cos(r)


def rotated_runs(words: list[Word]) -> list[Run]:
    rot = sorted((w for w in words if abs(w.rotation) >= ROTATED), key=_across)
    groups: list[list[Word]] = []
    for w in rot:
        same = (
            groups
            and abs(_across(groups[-1][-1]) - _across(w)) <= _LINE_TOL
            and abs(groups[-1][-1].rotation - w.rotation) < 3
        )
        if same:
            groups[-1].append(w)
        else:
            groups.append([w])
    runs = []
    for g in groups:
        g = sorted(g, key=_along)
        sx, sy = _start(g[0])
        runs.append(Run(" ".join(w.text for w in g), sx, sy, tuple(g)))
    return runs


def _nearest(cols: list[float], x: float, tol: float) -> int | None:
    best = min(range(len(cols)), key=lambda i: abs(cols[i] - x))
    return best if abs(cols[best] - x) <= tol else None


def match_rotated(
    runs: list[Run], cols: list[float], top: float, spacing: float
) -> tuple[dict[int, Run], list[Run]]:
    """Each run starts just above the column it names. Returns column -> run, and the leftover runs
    (row-axis titles such as 'Segment')."""
    got: dict[int, Run] = {}
    left: list[Run] = []
    for run in runs:
        i = _nearest(cols, run.start_x, 0.6 * spacing)
        near_top = top - 140.0 <= run.start_y <= top + 4.0
        if (
            i is not None
            and near_top
            and (i not in got or abs(cols[i] - run.start_x) < abs(cols[i] - got[i].start_x))
        ):
            if i in got:
                left.append(got[i])
            got[i] = run
        else:
            left.append(run)
    return got, left


def horizontal_headers(
    words: list[Word], cols: list[float], top: float, spacing: float
) -> dict[int, list[Word]]:
    out: dict[int, list[Word]] = {}
    for w in words:
        if w.rotation != 0.0 or not (top - _BAND <= w.box.y0 and w.box.y1 <= top + 2.0):
            continue
        i = _nearest(cols, w.box.cx, spacing / 2)
        if i is not None:
            out.setdefault(i, []).append(w)
    return out


def join_words(words: list[Word]) -> str:
    return " ".join(w.text for w in sorted(words, key=lambda w: (round(w.box.y0 / 4), w.box.x0)))


def box_of(words: list[Word]) -> BBox:
    box = words[0].box
    for w in words[1:]:
        box = box.union(w.box)
    return box
