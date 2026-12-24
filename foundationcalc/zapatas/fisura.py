"""Abertura de fisura en flexión por cálculo directo, EN 1992-1-1 §7.3.4, con los coeficientes recomendados.

Sustituye al control indirecto por tablas: las Tablas 7.2N y 7.3N solo valen con 25 mm de recubrimiento y cantos
pequeños, y en cimentación, con 50 o 70 mm, dan por buenas aberturas mucho mayores que el límite.
"""

from __future__ import annotations

import math
from typing import NamedTuple

ES = 200000.0               # MPa


class Fisura(NamedTuple):
    sr: float               # separación máxima entre fisuras, mm
    K: float                # MPa que aporta el hormigón entre fisuras (ec. 7.9)

    def abertura(self, sigma: float) -> float:
        """wk (mm) con la tensión ``sigma`` del acero (MPa)."""
        return self.sr * max(sigma - self.K, 0.6 * sigma) / ES

    def sigma_max(self, wk: float) -> float:
        """Mayor tensión del acero (MPa) que no pasa de ``wk``."""
        return min(wk * ES / self.sr + self.K, wk * ES / (0.6 * self.sr))


def seccion(phi: float, s: float, As: float, h: float, d: float, fck: float) -> Fisura:
    """Barras Ø ``phi`` cada ``s`` mm con ``As`` mm²/m en una losa de canto ``h`` y canto útil ``d`` (m)."""
    h, d, As = h * 1e3, d * 1e3, max(As, 1e-6)
    c = h - d - phi / 2
    ae = ES / (22000 * ((fck + 8) / 10) ** 0.3)
    r = ae * As / (1e3 * d)
    x = d * (math.sqrt(r * r + 2 * r) - r)
    rho = As / (1e3 * min(2.5 * (h - d), (h - x) / 3, h / 2))
    sr = 3.4 * c + 0.8 * 0.5 * 0.425 * phi / rho
    if s > 5 * (c + phi / 2):
        sr = max(sr, 1.3 * (h - x))
    return Fisura(sr, 0.4 * 0.30 * fck ** (2 / 3) / rho * (1 + ae * rho))


__all__ = ["Fisura", "seccion"]
