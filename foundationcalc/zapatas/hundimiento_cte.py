"""Presión de hundimiento del CTE DB SE-C: ecuación 4.8 con los factores del Anejo F.1.1.

No es el Anexo D de EN 1997-1 con otro coeficiente: cambian Nγ, los factores de forma y los de inclinación. Se compara con
acciones características (2.3.2.2) y γR = 3 (Tabla 2.1). Lo usan zapatas, losas y muros.
"""

from __future__ import annotations

import math

from ..analysis.bearing_capacity import cte_slope_factors

NORMA = "CTE DB SE-C 4.3.2, Anejo F.1.1 y Tabla 2.1"
SIN_INCLINACION = 0.10      # F.1.1.1.3 (3): con H < 10 % de V se puede tomar ic = iq = iγ = 1


def inclinacion(V: float, HB: float, HL: float, Nq: float) -> tuple[float, float, float]:
    """(iq, ic, iγ) con drenaje, F.6 a F.8. ``HB`` y ``HL``: horizontal según B* y L*. Sin el alivio por cohesión de F.9, del lado seguro."""
    if math.hypot(HB, HL) < SIN_INCLINACION * V:
        return 1.0, 1.0, 1.0
    tB, tL = abs(HB) / V, abs(HL) / V
    largo = max(1 - tL, 0.0)
    iq = max(1 - 0.7 * tB, 0.0) ** 3 * largo
    return iq, max((iq * Nq - 1) / (Nq - 1), 0.0), max(1 - tB, 0.0) ** 3 * largo


def presion(B: float, L: float, V: float, HB: float, HL: float, q: float, gamma: float, c: float = 0.0, phi: float | None = None,
            cu: float | None = None, xi: float = 0.0) -> dict[str, float]:
    """Presión de hundimiento sobre el área equivalente B*×L* (B* ≤ L*), en kPa, separada en ``rc`` (cohesión) y ``rq`` (lo demás).

    Con ``cu``, sin drenaje y en presiones totales; si no, con φ' y c' y en efectivas. ``q``: presión alrededor de la base.
    Sin factores de profundidad, que con D < 2 m no se permiten y dejarlos en 1 queda del lado seguro.
    ``xi``: inclinación del terreno (grados); hasta 5° no cuenta.
    """
    BL = B / L
    if cu is not None:
        H = math.hypot(HB, HL)
        ic = 1.0 if H < SIN_INCLINACION * V else 0.5 * (1 + math.sqrt(max(0.0, 1 - H / (B * L * cu))))
        sc = 1 + 0.2 * BL
        rt = 2 * math.radians(xi) * cu if xi > 5 else 0.0
        return dict(rc=max(5.14 * cu * sc * ic - rt, 0.0), rq=q, sc=sc, ic=ic, rt=rt)
    f = math.radians(phi)
    Nq = (1 + math.sin(f)) / (1 - math.sin(f)) * math.exp(math.pi * math.tan(f))
    Nc, Ng = (Nq - 1) / math.tan(f), 1.5 * (Nq - 1) * math.tan(f)
    sq, sc, sg = 1 + 1.5 * math.tan(f) * BL, 1 + 0.2 * BL, 1 - 0.3 * BL
    iq, ic, ig = inclinacion(V, HB, HL, Nq)
    tc, tq, tg = cte_slope_factors(xi, phi)
    return dict(rc=c * Nc * sc * ic * tc, rq=q * Nq * sq * iq * tq + 0.5 * gamma * B * Ng * sg * ig * tg,
                Nq=Nq, Nc=Nc, Ng=Ng, sq=sq, sc=sc, sg=sg, iq=iq, ic=ic, ig=ig, tc=tc, tq=tq, tg=tg)


def de_calculo(r: dict[str, float], gamma_R: float, drenado: bool) -> float:
    """Resistencia de cálculo (kPa). Sin drenaje, γR solo divide a la cohesión, como permite F.1.1.2 (5)."""
    return (r["rc"] + r["rq"]) / gamma_R if drenado else r["rc"] / gamma_R + r["rq"]


def neta_profunda(ds: float, B: float, L: float, HB: float, HL: float, q: float, gamma: float, gamma_R: float, c: float = 0.0,
                  phi: float | None = None, cu: float | None = None, xi: float = 0.0) -> float:
    """Resistencia neta de cálculo en el techo de un estrato profundo, con la zapata equivalente (criterio propio, como en EN 1997-1)."""
    r = presion(B, L, (ds + q) * B * L, HB, HL, q, gamma, c, phi, cu, xi)
    return max(r["rc"] + r["rq"] - q, 0.0) / gamma_R


__all__ = ["NORMA", "de_calculo", "inclinacion", "neta_profunda", "presion"]
