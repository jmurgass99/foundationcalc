"""Presiones bajo zapata rígida sin tracciones, también con despegue biaxial."""

from __future__ import annotations

from typing import NamedTuple

import numpy as np


ACEPTABLE = 1e-6            # desequilibrio máximo de N/V, Mx/(V·Ly) y My/(V·Lx)


class Plano(NamedTuple):
    """p(x, y) = max(0, a + b·x + c·y), con origen en el centro de la zapata."""

    a: float
    b: float
    c: float
    Lx: float
    Ly: float

    @property
    def q_max(self) -> float:
        return max(self.a + abs(self.b) * self.Lx / 2 + abs(self.c) * self.Ly / 2, 0.0)

    @property
    def q_min(self) -> float:
        return max(self.a - abs(self.b) * self.Lx / 2 - abs(self.c) * self.Ly / 2, 0.0)

    def lineal(self, t: np.ndarray, eje: str) -> np.ndarray:
        """Presión integrada en el ancho perpendicular (kN/m) a la distancia ``t`` del centro. Integral exacta."""
        m, n, ancho = (self.b, self.c, self.Ly) if eje == "x" else (self.c, self.b, self.Lx)
        alfa = self.a + m * t
        n = abs(n)
        if n * ancho < 1e-9 * max(abs(self.a), 1.0):
            return np.maximum(alfa, 0.0) * ancho
        s = np.maximum(alfa + n * ancho / 2, 0.0)
        i = np.maximum(alfa - n * ancho / 2, 0.0)
        return (s ** 2 - i ** 2) / (2 * n)


def resolver(V: float, ex: float, ey: float, Lx: float, Ly: float, n: int = 100) -> Plano:
    """Plano de presiones en equilibrio con V aplicada en (ex, ey), sin tracciones.

    Dentro del núcleo es Navier. Fuera se resuelve el contacto unilateral por
    Newton amortiguado: es el mínimo de una función convexa, así que la solución
    es única siempre que la resultante caiga dentro de la base.
    """
    if V <= 0:
        raise ValueError("V debe ser de compresión")
    if abs(ex) >= Lx / 2 or abs(ey) >= Ly / 2:
        raise ValueError("la resultante cae fuera de la zapata")
    q = V / (Lx * Ly)
    if 6 * abs(ex) / Lx + 6 * abs(ey) / Ly <= 1 + 1e-12:
        return Plano(q, 12 * q * ex / Lx ** 2, 12 * q * ey / Ly ** 2, Lx, Ly)

    s = (np.arange(n) + 0.5) / n - 0.5
    X, Y = (m.ravel() for m in np.meshgrid(s, s, indexing="ij"))
    F = np.vstack([np.ones_like(X), X, Y])                       # variables adimensionales
    obj = np.array([1.0, ex / Lx, ey / Ly])
    k = np.array([1.0, 12 * ex / Lx, 12 * ey / Ly])

    def energia(k):
        return 0.5 * np.mean(np.maximum(k @ F, 0.0) ** 2) - k @ obj

    # El error de redondeo de la energía detiene el avance hacia 1e-9; el de la malla (n × n) es mucho mayor que ``ACEPTABLE``.
    mejor, resto = k, np.inf
    for _ in range(200):
        p = k @ F
        act = p > 0
        r = (F * np.maximum(p, 0.0)).mean(axis=1) - obj
        error = np.abs(r).max()
        if error < resto:
            mejor, resto = k, error
        if error < 1e-9:
            break
        J = (F[:, act] @ F[:, act].T) / X.size + 1e-12 * np.eye(3)
        dk = -np.linalg.solve(J, r)
        paso, e0 = 1.0, energia(k)
        while energia(k + paso * dk) > e0 + 1e-4 * paso * (r @ dk) and paso > 1e-8:
            paso /= 2
        if paso <= 1e-8:                    # ya no hay bajada que se distinga del redondeo
            break
        k = k + paso * dk
    if resto > ACEPTABLE:
        raise ValueError("no converge el reparto de presiones")
    k = mejor
    return Plano(q * k[0], q * k[1] / Lx, q * k[2] / Ly, Lx, Ly)


def vuelo(plano: Plano, w: float, eje: str, signo: int, desde: float, brazo_desde: float) -> tuple[float, float]:
    """(cortante, momento) del vuelo ``signo`` desde ``desde`` hasta el borde, con presión neta p − w.

    El momento se toma respecto a ``brazo_desde``. Distancias al centro de la zapata.
    """
    L, ancho = (plano.Lx, plano.Ly) if eje == "x" else (plano.Ly, plano.Lx)
    if desde >= L / 2:
        return 0.0, 0.0
    t = np.linspace(desde, L / 2, 201)
    f = plano.lineal(signo * t, eje) - w * ancho
    pesos = np.ones_like(t)
    pesos[1:-1:2], pesos[2:-1:2] = 4.0, 2.0
    dt = (L / 2 - desde) / 200
    return float((f * pesos).sum() * dt / 3), float((f * (t - brazo_desde) * pesos).sum() * dt / 3)


def area_eficaz(ex: float, ey: float, Lx: float, Ly: float) -> tuple[float, float]:
    return Lx - 2 * abs(ex), Ly - 2 * abs(ey)


__all__ = ["Plano", "resolver", "vuelo", "area_eficaz"]
