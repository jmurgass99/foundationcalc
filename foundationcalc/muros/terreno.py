"""Estabilidad global y asiento del muro."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

from ..analysis.global_stability import CirculoCritico, circulo_critico
from ..analysis.stress import boussinesq_strip_load_dsigma_z
from ..zapatas.modelo import Estrato
from .modelo import Muro

GAMMA_W = 9.81


class FaltaDato(ValueError):
    """Una comprobación no se puede hacer con los datos dados."""


def _limites(m: Muro) -> list[tuple[Estrato, float, float]]:
    """(estrato, y inferior, y superior) bajo la base; el último se prolonga."""
    out, techo = [], 0.0
    for i, e in enumerate(m.estratos):
        base = -1e6 if i == len(m.estratos) - 1 else techo - e.espesor
        out.append((e, base, techo))
        techo = base
    return out


class Seccion:
    """Corte vertical del muro y el terreno. Origen: borde de la puntera en el plano de apoyo; y hacia arriba."""

    def __init__(self, m: Muro):
        self.m, self.x_tras, self.y_cor = m, m.puntera + m.e_base, m.canto + m.H

    def superficie(self, x):
        m = self.m
        largo = np.inf if m.talud_longitud is None else m.talud_longitud
        tras = self.y_cor + np.clip(x - self.x_tras, 0, largo) * math.tan(math.radians(m.talud))
        delante, t = m.D, m.talud_frontal
        if t:
            baja = np.maximum(-x - t.berma, 0) * math.tan(math.radians(t.beta))
            delante = m.D - np.minimum(baja, np.inf if t.altura is None else t.altura)
        return np.where(x < m.puntera, delante, tras)

    def agua(self, x):
        """Cota de la línea piezométrica, recta bajo la base entre los dos niveles."""
        m = self.m
        if m.agua_trasdos > 0:
            y = m.agua_delante + (m.agua_trasdos - m.agua_delante) * np.clip(x / m.B, 0, 1)
            return np.where(x < 0, np.minimum(y, self.superficie(x)), y) if m.talud_frontal else y
        return np.full_like(x, -1e6 if m.freatico_bajo_base is None else -m.freatico_bajo_base)

    def presion(self, x, y):
        return GAMMA_W * np.maximum(self.agua(x) - y, 0.0)

    def peso(self, x, y, q: float = 0.0):
        """Peso total de la columna sobre (x, y), más ``q`` sobre el relleno, kPa."""
        m, yw, ys = self.m, self.agua(x), self.superficie(x)

        def tramo(e: Estrato, a, b):
            alto = np.maximum(b - a, 0.0)
            mojado = np.clip(np.minimum(b, yw) - a, 0.0, alto)
            return e.gamma * (alto - mojado) + (e.gamma_sat or e.gamma) * mojado

        # Con talud delante, la superficie puede quedar por debajo del plano de apoyo
        W = sum(tramo(e, np.maximum(y, lo), np.where(x < 0, np.minimum(ys, hi), hi)) for e, lo, hi in _limites(m))
        y0 = np.maximum(y, 0.0)
        gc = m.gamma_hormigon
        en_base = (x >= 0) & (x <= m.B)
        canto = np.full_like(x, m.canto)
        alzado = gc * m.H * (m.e_coronacion + m.e_base) / 2 / m.e_base      # talud del alzado repartido en su base
        delante = tramo(m.estratos[0], y0, ys)
        detras = tramo(m.relleno, y0, ys) + q
        sobre = np.where(x < m.puntera, tramo(m.relleno, canto, ys),
                         np.where(x <= self.x_tras, alzado, tramo(m.relleno, canto, ys) + q))
        return W + np.where(en_base, gc * m.canto + sobre, np.where(x < 0, delante, detras))

    def resistencia(self, x, y, sin_drenaje: bool):
        """(c, tan φ) de cálculo en la base de cada rebanada."""
        m, g = self.m, self.m.coeficientes.gamma_M_global
        c, t = np.full_like(y, m.relleno.c / g), np.full_like(y, math.tan(math.radians(m.relleno.phi)) / g)
        for i, (e, lo, hi) in enumerate(_limites(m)):
            zona = (y >= lo) & (y < hi)
            if i == 0:
                zona = zona | ((x < 0) & (y >= hi))
            if e.cu is not None and (sin_drenaje or e.phi is None):
                c, t = np.where(zona, e.cu / g, c), np.where(zona, 0.0, t)
            elif e.phi is not None:
                c = np.where(zona, e.c / g, c)
                t = np.where(zona, math.tan(math.radians(e.phi)) / g, t)
            else:
                c, t = np.where(zona, np.nan, c), np.where(zona, np.nan, t)
        return c, t


def estabilidad_global(m: Muro) -> tuple[CirculoCritico, str]:
    """Círculo pésimo (DA-3) y situación en que se da: bajo toda la zapata o, con talud delante, también en el propio talud.

    F ya es resistencia de cálculo entre efecto de cálculo: cumple con F ≥ 1.
    """
    s, t = Seccion(m), m.talud_frontal
    if t and t.altura is None:
        raise FaltaDato("Falta la altura del talud de delante.")
    alto, xB = s.y_cor, m.B

    def bajo_zapata(X, Y):
        return np.maximum(np.hypot(X, Y), np.hypot(X - xB, Y)) + 1e-6

    # (rango de centros en x, en y, radio mínimo, hondura, punto que queda dentro)
    zonas = [((-1.5 * alto, xB + 0.5 * alto), (m.D + 0.05 * alto, 4.0 * alto), bajo_zapata, 1.5 * alto + xB, xB / 2)]
    if t:
        largo, E = t.altura / math.tan(math.radians(t.beta)), alto + t.altura
        cerca = min(t.berma, 3 * E)
        zonas.append(((-cerca - largo - 0.5 * E, xB + 0.5 * E), (m.D + 0.05 * alto, 4.0 * E), bajo_zapata, 1.5 * E + xB, xB / 2))
        for x0, y0, a in ((-t.berma - largo / 2, m.D - t.altura / 2, max(t.altura, largo / 2)),
                          (-t.berma - 0.1 * largo, m.D - 0.1 * t.altura, 0.4 * (E + xB))):
            zonas.append(((x0 - 1.5 * a, x0 + a), (y0 + 0.02 * a, y0 + 4.0 * a),
                          lambda X, Y, x0=x0, y0=y0: np.hypot(X - x0, Y - y0) + 1e-6, 1.5 * a, x0))
    # Un estrato sin φ' ni cu solo impide el cálculo si algún círculo puede alcanzarlo
    hondura = max(zona[3] for zona in zonas)
    for e, _, techo in _limites(m):
        if techo > -(hondura + 1) and e.phi is None and e.cu is None:
            raise FaltaDato(f"Falta φ' o cu en «{e.nombre}».")
    mejor: Optional[tuple[CirculoCritico, str]] = None
    situaciones = [False] + ([True] if any(e.cu is not None for e in m.estratos) else [])
    for sin_drenaje in situaciones:
        for q in sorted({0.0, m.sobrecarga * m.coeficientes.gamma_Q_global}):
            for i, (cx, cy, rmin, hondo, x0) in enumerate(zonas):
                r = circulo_critico(cx, cy, rmin, hondo, x0, s.superficie, lambda x, y: s.peso(x, y, q),
                                    lambda x, y: s.resistencia(x, y, sin_drenaje), s.presion)
                if r is not None and (mejor is None or r.F < mejor[0].F):
                    mejor = (r, ("sin drenaje" if sin_drenaje else "con drenaje") + (", con sobrecarga" if q else "")
                             + ("" if i < 2 else ", rotura del talud"))
    if mejor is None:
        raise FaltaDato("No se ha encontrado ningún círculo de rotura válido.")
    return mejor


def asientos(m: Muro, presiones: list[float]) -> tuple[float, float, float]:
    """(asiento en la puntera, en el talón, profundidad alcanzada) en mm, mm y m.

    ``presiones``: presión efectiva del terreno en franjas iguales de la base,
    desde la puntera. Suma elástica de Δσz/E hasta que Δσz < 0,2·σ'v0 en
    toda la base. La zapata se mueve como un sólido rígido: por reciprocidad
    (Betti), su asiento y su giro son las medias del asiento del terreno
    ponderadas con las presiones bajo una faja rígida, 1/√(a² - x²) y
    x/√(a² - x²), exactas en el semiespacio. Con ``relleno_nuevo`` se añade el relleno por
    encima del terreno original en 4 alturas detrás del talón.
    """
    e0, yw = m.estratos[0], (m.agua_delante if m.agua_trasdos > 0 else -(m.freatico_bajo_base if
                                                                       m.freatico_bajo_base is not None else 1e6))

    def sigma0(z: float) -> float:
        """σ'v original a la profundidad z bajo la base."""
        def ef(e, a, b):
            mojado = min(max(min(b, yw) - a, 0.0), b - a)
            return e.gamma * (b - a) + ((e.gamma_sat or e.gamma) - GAMMA_W - e.gamma) * mojado
        t = ef(e0, 0.0, m.D)
        for e, lo, hi in _limites(m):
            if -z < hi:
                t += ef(e, max(-z, lo), hi)
        return t

    b = m.B / len(presiones)
    s00 = sigma0(0.0)
    cargas = [(p - s00, b, (i + 0.5) * b) for i, p in enumerate(presiones)]
    alto = m.canto + m.H
    if m.relleno_nuevo:
        ancho = 4 * alto
        cargas.append((m.relleno.gamma * max(alto - m.D, 0.0) + m.sobrecarga, ancho, m.B + ancho / 2))
    n = 12                                                       # puntos de Gauss-Chebyshev
    t = [math.cos((2 * i + 1) * math.pi / (2 * n)) for i in range(n)]
    puntos = [m.B / 2 * (1 + ti) for ti in t]
    s, z, dz = [0.0] * n, 0.0, 0.05 * m.B
    while z < 12 * alto:
        zm = z + dz / 2
        d = [sum(boussinesq_strip_load_dsigma_z(p, a, x - c, zm) for p, a, c in cargas) for x in puntos]
        if max(d) < 0.2 * sigma0(zm):
            break
        e = next(e for e, lo, hi in _limites(m) if lo <= -zm < hi)
        if e.E is None:
            raise FaltaDato(f"Falta el módulo E de «{e.nombre}», dentro de la zona de influencia.")
        s = [a + v * dz / e.E for a, v in zip(s, d)]            # kPa·m/MPa = mm
        z += dz
    medio = sum(s) / n
    borde = 2 * sum(ti * v for ti, v in zip(t, s)) / n           # giro por B/2
    return medio - borde, medio + borde, z


__all__ = ["FaltaDato", "Seccion", "asientos", "estabilidad_global"]
