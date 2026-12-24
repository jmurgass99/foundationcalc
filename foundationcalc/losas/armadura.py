"""Armadura de punzonamiento con cercos o ramas verticales, EN 1992-1-1 §6.4.5 y §9.4.3.

§6.4.5 da la resistencia en el perímetro a 2d: 0,75·vRd,c + 1,5·(d/sr)·Asw·fywd,ef/(u1·d), con las filas que hay en 1,5d.
En una cimentación el perímetro crítico puede quedar más cerca (§6.4.4(2)) y la norma no dice cuántas filas cuentan: aquí,
en proporción, las de 0,75·r para un perímetro a la distancia r, con vRd,c·2d/r. A 2d coincide con la norma.
"""

from __future__ import annotations

import math
from typing import Callable, NamedTuple, Optional

DIAMETROS = (8, 10, 12, 16, 20)
S_MIN = 75.0        # mm, separación mínima entre ramas de la fila interior


class Refuerzo(NamedTuple):
    diametro: float     # mm
    ramas: int          # por fila
    filas: int
    s1: float           # m, de la cara del pilar a la primera fila
    sr: float           # m, entre filas
    r_out: float        # m, de la cara al perímetro que ya no la necesita
    Asw_nec: float      # mm² por fila

    @property
    def Asw(self) -> float:
        return self.ramas * math.pi * self.diametro ** 2 / 4

    @property
    def ultima(self) -> float:
        return self.s1 + (self.filas - 1) * self.sr


def resistencia(r: float, u: float, d: float, vc: float, Asw: float, sr: float, fywd: float, k_max: float) -> float:
    """vRd,cs (kPa) en el perímetro ``u`` a la distancia ``r``. ``vc`` = vRd,c en kPa, Asw en mm² por fila, fywd en MPa."""
    base = vc * 2 * d / r
    acero = 0.75 * r / sr * Asw * min(250 + 0.25 * d * 1e3, fywd) / 1e3 / (u * d)
    return max(base, min(0.75 * base + acero, k_max * base))


def necesaria(v: float, r: float, u: float, d: float, vc: float, sr: float, fywd: float) -> float:
    """Asw por fila, mm². Cero si el hormigón basta."""
    base = vc * 2 * d / r
    if v <= base:
        return 0.0
    return (v - 0.75 * base) * u * d * sr / (0.75 * r * min(250 + 0.25 * d * 1e3, fywd)) * 1e3


def dimensionar(perimetros: list[tuple[float, float, float]], d: float, vc: float, fck: float, fyk: float, fywd: float, k_max: float,
                longitud: Callable[[float], float], r_max: float) -> tuple[Optional[Refuerzo], str]:
    """``perimetros``: (r, u, vEd en kPa), el último a 2d. ``longitud(r)``: contorno a la distancia r, en m.

    Devuelve la armadura, o ``None`` y el motivo.
    """
    for r, _, v in perimetros:
        if v > k_max * vc * 2 * d / r * (1 + 1e-9):
            return None, f"supera {k_max:.1f}·vRd,c".replace(".", ",") + ": hace falta más canto"
    # §6.4.5(4). La fuerza de 2d hacia fuera se deja fija: del lado seguro, porque no se resta más reacción
    _, u2, v2 = perimetros[-1]
    u_out = v2 * u2 / vc
    r_out = 2 * d
    while longitud(r_out) < u_out:
        r_out += 0.01
        if r_out > r_max:
            return None, "la armadura tendría que llegar hasta el borde de la losa u otro apoyo: hace falta más canto"
    s1, sr = math.floor(0.5 * d * 100) / 100, math.floor(0.75 * d * 100) / 100
    filas = max(2, math.ceil(1.5 * d / sr - 0.05), math.ceil((r_out - 1.5 * d - s1) / sr - 1e-9) + 1)
    nec = max(necesaria(v, r, u, d, vc, sr, fywd) for r, u, v in perimetros)
    ultima = s1 + (filas - 1) * sr
    # Separación entre ramas ≤ 1,5d dentro del perímetro a 2d y ≤ 2d fuera
    radios = [s1 + i * sr for i in range(filas)]
    minimas = max(math.ceil(longitud(x) / ((1.5 if x <= 2 * d else 2.0) * d)) for x in radios)
    st = max(longitud(x) for x in radios)
    for phi in DIAMETROS:
        A = math.pi * phi ** 2 / 4
        # Ec. 9.11: Asw,min·1,5/(sr·st) ≥ 0,08·√fck/fyk por rama
        n = max(minimas, math.ceil(nec / A - 1e-9), math.ceil(0.08 * math.sqrt(fck) / fyk * sr * st * 1e6 / 1.5 / A))
        if longitud(s1) * 1e3 / n >= S_MIN:
            return Refuerzo(phi, n, filas, s1, sr, r_out, nec), ""
    return None, "las ramas no caben junto al pilar: hace falta más canto"
