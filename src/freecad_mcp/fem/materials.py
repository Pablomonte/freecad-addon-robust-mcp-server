"""Mechanical properties of common materials.

Typical values for a first estimate. The data sheet of the supplier, or a test,
always comes first: pass it as overrides.
"""

from dataclasses import dataclass, fields, replace
from typing import Any


@dataclass(frozen=True)
class Material:
    """Linear elastic, isotropic material.

    Attributes:
        name: Name shown in the results.
        density_kg_m3: Density.
        youngs_modulus_mpa: Stiffness.
        poisson_ratio: Poisson's ratio.
        yield_strength_mpa: Stress where permanent deformation starts.
        layer_strength_factor: Strength between printed layers divided by the
            strength within a layer. 1 for materials without layers.
    """

    name: str
    density_kg_m3: float
    youngs_modulus_mpa: float
    poisson_ratio: float
    yield_strength_mpa: float
    layer_strength_factor: float = 1.0

    def __post_init__(self) -> None:
        """Reject values without physical meaning."""
        for field in fields(self):
            value = getattr(self, field.name)
            if field.name != "name" and not value > 0:
                raise ValueError(f"{field.name} must be positive, not {value!r}")
        if self.poisson_ratio >= 0.5:
            raise ValueError("poisson_ratio must be less than 0.5")
        if self.layer_strength_factor > 1:
            raise ValueError("layer_strength_factor cannot be more than 1")

    def mass_g(self, volume_mm3: float) -> float:
        """Return the mass of a solid volume in grams."""
        return volume_mm3 * self.density_kg_m3 * 1e-6


MATERIALS = {
    "PLA": Material("PLA", 1240, 3500, 0.36, 50, 0.7),
    "PETG": Material("PETG", 1270, 2100, 0.38, 45, 0.7),
    "ABS": Material("ABS", 1050, 2100, 0.37, 38, 0.6),
    "ALUMINIUM_6061_T6": Material("ALUMINIUM_6061_T6", 2700, 69000, 0.33, 276),
    "STEEL_S235": Material("STEEL_S235", 7850, 210000, 0.3, 235),
    "STAINLESS_304": Material("STAINLESS_304", 8000, 193000, 0.29, 205),
}


def get_material(name: str, overrides: dict[str, Any] | None = None) -> Material:
    """Return a material of the table, with some properties replaced.

    Args:
        name: A name of ``MATERIALS``, in any case. Any other name needs all the
            properties in ``overrides``.
        overrides: Properties to replace, by attribute name.

    Raises:
        ValueError: If the material is unknown or a property is not valid.
    """
    values = dict(overrides or {})
    known = {f.name for f in fields(Material)} - {"name"}
    if unknown := set(values) - known:
        raise ValueError(
            f"Unknown properties: {', '.join(sorted(unknown))}. "
            f"Use: {', '.join(sorted(known))}"
        )
    base = MATERIALS.get(name.upper())
    if base is not None:
        return replace(base, **values)
    if missing := known - {"layer_strength_factor"} - set(values):
        raise ValueError(
            f"Unknown material {name!r}. Use one of {', '.join(MATERIALS)}, or give "
            f"its properties: {', '.join(sorted(missing))}"
        )
    return Material(name=name, **values)
