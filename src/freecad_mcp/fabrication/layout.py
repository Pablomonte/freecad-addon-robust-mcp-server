"""Place labels near what they name without stepping on each other."""

from collections.abc import Iterable, Sequence

_SETTLED = 1e-9
_MAX_PASSES = 50


def spread(values: Sequence[float], gap: float) -> list[float]:
    """Return positions close to `values`, in the same order and `gap` apart.

    Keeping the order is what stops leader lines from crossing.

    Args:
        values: Wanted positions, sorted.
        gap: Minimum distance between neighbours.

    Returns:
        One position per value.
    """
    groups: list[tuple[float, int]] = []  # (center, how many)
    for value in values:
        groups.append((value, 1))
        while len(groups) > 1:
            (c0, n0), (c1, n1) = groups[-2:]
            if (c1 - (n1 - 1) * gap / 2) - (c0 + (n0 - 1) * gap / 2) >= gap:
                break
            groups[-2:] = [((c0 * n0 + c1 * n1) / (n0 + n1), n0 + n1)]
    return [c + (j - (n - 1) / 2) * gap for c, n in groups for j in range(n)]


def spread_avoiding(
    values: Sequence[float],
    gap: float,
    avoid: Iterable[float] = (),
    clear: float = 4.0,
) -> list[float]:
    """Like `spread`, staying `clear` away from texts that cannot move.

    Args:
        values: Wanted positions, sorted.
        gap: Minimum distance between neighbours.
        avoid: Positions of the fixed texts (dimension figures).
        clear: Free distance to each fixed text.

    Returns:
        One position per value.
    """
    bands: list[tuple[float, float]] = []
    for low, high in sorted((a - clear, a + clear) for a in avoid):
        if bands and low <= bands[-1][1]:
            bands[-1] = (bands[-1][0], max(bands[-1][1], high))
        else:
            bands.append((low, high))

    def free(position: float) -> float:
        for low, high in bands:
            if low < position < high:
                return low if position - low <= high - position else high
        return position

    result = spread(values, gap)
    for _ in range(_MAX_PASSES):
        moved = [free(p) for p in result]
        for i in range(1, len(moved)):
            moved[i] = max(moved[i], moved[i - 1] + gap)
        if all(abs(a - b) < _SETTLED for a, b in zip(moved, result, strict=True)):
            break
        result = moved
    return result
