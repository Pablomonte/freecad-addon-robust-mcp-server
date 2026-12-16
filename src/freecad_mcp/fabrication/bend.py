"""Flat pattern of folded sheet metal."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

DEFAULT_K_FACTOR = 0.4
STRAIGHT = 180.0


@dataclass(frozen=True)
class FlatPattern:
    """Development of a folded profile.

    Attributes:
        length: Size to cut, in mm.
        bend_lines: Position of each fold line from the start of the first leg.
        bend_allowances: Length of neutral axis used by each bend.
    """

    length: float
    bend_lines: tuple[float, ...]
    bend_allowances: tuple[float, ...]


def flat_pattern(
    legs: Sequence[float],
    angles: Sequence[float],
    thickness: float,
    inner_radius: float,
    k_factor: float = DEFAULT_K_FACTOR,
) -> FlatPattern:
    """Return the development of a profile with legs measured outside.

    Args:
        legs: Outer length of each leg, up to the virtual sharp corner.
        angles: Degrees each fold turns the sheet (90 for a square corner, 0
            would be flat). One less than legs.
        thickness: Sheet thickness.
        inner_radius: Inside bend radius.
        k_factor: Position of the neutral axis, from 0 to 1. It depends on the
            press brake and the material: confirm with a test strip.

    Returns:
        The length to cut and where to fold.

    Raises:
        ValueError: If the data does not describe a profile.
    """
    if len(angles) != len(legs) - 1:
        raise ValueError("There must be one angle less than legs")
    if thickness <= 0 or inner_radius < 0 or not 0 <= k_factor <= 1:
        raise ValueError("Thickness, radius or K factor out of range")
    if any(not 0 < abs(a) < STRAIGHT for a in angles):
        raise ValueError("Each angle must be between 0 and 180 degrees")

    turns = [math.radians(abs(a)) for a in angles]
    setbacks = [math.tan(t / 2) * (inner_radius + thickness) for t in turns]
    allowances = [t * (inner_radius + k_factor * thickness) for t in turns]
    position = 0.0
    lines = []
    for i, leg in enumerate(legs):
        flat = leg - sum(setbacks[max(0, i - 1) : i + 1])
        if flat < 0:
            raise ValueError(f"Leg {i + 1} ({leg:g}) is shorter than its bends need")
        position += flat
        if i < len(allowances):
            lines.append(position + allowances[i] / 2)
            position += allowances[i]
    return FlatPattern(position, tuple(lines), tuple(allowances))
