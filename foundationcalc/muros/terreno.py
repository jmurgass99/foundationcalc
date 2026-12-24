"""Estabilidad global y asiento del muro."""

from __future__ import annotations

import math
from itertools import product
from typing import Optional

import numpy as np

from ..analysis.global_stability import CirculoCritico, apurar, circulo_critico, circulo_por_cuerdas, cuerda_minima, tendidos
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
        self.g_phi = self.g_cu = m.coeficientes.gamma_M_global

    def superficie(self, x):
        m = self.m
        largo = np.inf if m.talud_longitud is None else m.talud_longitud
        tras = self.y_cor + np.clip(x - self.x_tras, 0, largo) * math.tan(math.radians(m.talud))
        return np.where(x < m.puntera, self.delante(x), tras)

    def delante(self, x):
        """Superficie del terreno de delante, sin el escalón del muro."""
        m, t = self.m, self.m.talud_frontal
        if not t:
            return np.full_like(x, m.D)
        baja = np.maximum(-x - t.berma, 0) * math.tan(math.radians(t.beta))
        return m.D - np.minimum(baja, np.inf if t.altura is None else t.altura)

    def agua(self, x):
        """Cota de la línea piezométrica, recta bajo la base entre los dos niveles."""
        m = self.m
        if m.agua_trasdos > 0:
            y = m.agua_delante + (m.agua_trasdos - m.agua_delante) * np.clip(x / m.B, 0, 1)
        else:
            y = np.full_like(x, -1e6 if m.freatico_bajo_base is None else -m.freatico_bajo_base)
        # El talud corta el nivel: el agua aflora en él, no queda por encima
        return np.where(x < 0, np.minimum(y, self.superficie(x)), y) if m.talud_frontal else y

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
        sobre = np.where(x < m.puntera, tramo(m.relleno, np.maximum(y0, canto), ys),
                         np.where(x <= self.x_tras, alzado, tramo(m.relleno, canto, ys) + q))
        return W + np.where(en_base, gc * np.maximum(m.canto - np.where(x < m.puntera, y0, 0.0), 0.0) + sobre, np.where(x < 0, delante, detras))

    def resistencia(self, x, y, sin_drenaje: bool):
        """(c, tan φ) de cálculo en la base de cada rebanada. ``nan`` en el muro y en lo que hay sobre el talón.

        Un círculo que pase por ahí tendría que cortar el hormigón: no se considera.
        """
        m, g = self.m, self.g_phi
        c, t = np.full_like(y, m.relleno.c / g), np.full_like(y, math.tan(math.radians(m.relleno.phi)) / g)
        for i, (e, lo, hi) in enumerate(_limites(m)):
            zona = (y >= lo) & (y < hi)
            if i == 0:
                zona = zona | ((x < 0) & (y >= hi))
            if e.cu is not None and (sin_drenaje or e.phi is None):
                c, t = np.where(zona, e.cu / self.g_cu, c), np.where(zona, 0.0, t)
            elif e.phi is not None:
                c = np.where(zona, e.c / g, c)
                t = np.where(zona, math.tan(math.radians(e.phi)) / g, t)
            else:
                c, t = np.where(zona, np.nan, c), np.where(zona, np.nan, t)
        muro = (x >= 0) & (x <= m.B) & (y > 0) & ((y <= m.canto) | (x >= m.puntera))
        return np.where(muro, np.nan, c), np.where(muro, np.nan, t)

    def corte(self, xc, yc, R, xl, xr):
        """``nan`` si el arco llega detrás de la puntera sin pasar por debajo de toda la zapata; si no, 0.

        El arco es convexo: basta mirar los dos bordes. Así no depende de dónde caigan las rebanadas.
        """
        m = self.m
        en = lambda x: yc - np.sqrt(np.maximum(R ** 2 - (x - xc) ** 2, 0.0))       # noqa: E731
        return np.where((xr > m.puntera) & ((xr < m.B) | (en(m.B) > 1e-6) | (xl > 0) | (en(0.0) > 1e-6)), np.nan, 0.0)

    def puntos(self, n: int = 24) -> np.ndarray:
        """Abscisas del talud delantero donde puede salir o entrar una rotura: repartidas, y pie, coronación y afloramientos."""
        m, t = self.m, self.m.talud_frontal
        tan = math.tan(math.radians(t.beta))
        pie = -t.berma - t.altura / tan
        cotas = [lo for _, lo, _ in _limites(m)[:-1]] + ([m.agua_delante] if m.agua_trasdos > 0 else
                                                        [] if m.freatico_bajo_base is None else [-m.freatico_bajo_base])
        x = sorted({pie, -t.berma, *(-t.berma - (m.D - y) / tan for y in cotas if m.D - t.altura < y < m.D)})
        x += [(a + b) / 2 for a, b in zip(x, x[1:])]
        return np.unique(np.round(np.concatenate([x, np.linspace(pie - t.altura, 0.0, n)]), 6))


def tope(m: Muro) -> float:
    """Profundidad bajo el apoyo hasta la que se buscan los círculos, también los del talud si es más tendido que alto el muro."""
    alto, t = m.canto + m.H, m.talud_frontal
    if not t:
        return 1.5 * alto + m.B
    return max(1.5 * (alto + t.altura) + m.B, 1.5 * max(t.altura, t.altura / math.tan(math.radians(t.beta)) / 2))


def estabilidad_global(m: Muro, sismo: bool = False, hondo: float = 1.0) -> tuple[CirculoCritico, str]:
    """Círculo pésimo (DA-3) y situación en que se da: bajo toda la zapata o, con talud delante, también en el propio talud.

    ``sismo``: con inercia kh = 0,5·a_g·S y kv = ±(kv/kh)·kh (EN 1998-5 §4.1.3.3), materiales de m.sismo y sobrecarga ψ2·q.
    ``hondo``: con sismo, veces la profundidad de búsqueda habitual. Con φ = 0, F baja al ahondar, sin límite.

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
    hondura = hondo * tope(m)
    assert hondura >= max(zona[3] for zona in zonas) - 1e-6      # lo declarado no puede ser menos que lo buscado
    for e, _, techo in _limites(m):
        if techo > -(hondura + 1) and e.phi is None and e.cu is None:
            raise FaltaDato(f"Falta φ' o cu en «{e.nombre}».")
    mejor: Optional[tuple[CirculoCritico, str]] = None
    situaciones = [False] + ([True] if any(e.cu is not None for e in m.estratos) else [])
    kh, kvs, qs = 0.0, (0.0,), {0.0, m.sobrecarga * m.coeficientes.gamma_Q_global}
    if sismo:
        kh = 0.5 * m.sismo.ag * m.sismo.S
        kvs, qs = (m.sismo.kv_kh * kh, -m.sismo.kv_kh * kh), {0.0, m.psi2 * m.sobrecarga}
        s.g_phi, s.g_cu = m.sismo.gamma_phi, m.sismo.gamma_cu
    def corte(xc, yc, R, xl, xr):
        return np.where(yc - R < -hondura, np.nan, s.corte(xc, yc, R, xl, xr)) if kh else s.corte(xc, yc, R, xl, xr)

    for sin_drenaje, kv in product(situaciones, kvs):
        for q in sorted(qs):
            for i, (cx, cy, rmin, radios, x0) in enumerate(zonas):
                r = circulo_critico(cx, cy, rmin, hondo * radios, x0, s.superficie, lambda x, y: (1 + kv) * s.peso(x, y, q),
                                    lambda x, y: s.resistencia(x, y, sin_drenaje), s.presion, fuerza=corte,
                                    inercia=(lambda x, y: (kh * s.peso(x, y, q), (s.superficie(x) + y) / 2)) if kh else None)
                if r is not None and (mejor is None or r.F < mejor[0].F):
                    mejor = (r, ("sin drenaje" if sin_drenaje else "con drenaje") + (", con sobrecarga" if q else "")
                             + ("" if i < 2 else ", rotura del talud"))
            if kh and any(e.cu is not None and (sin_drenaje or e.phi is None) for e in m.estratos):
                # Círculos anchos y tendidos: pasan bajo el talón y el pésimo tiene el centro muy alto
                args = (s.superficie, lambda x, y: (1 + kv) * s.peso(x, y, q), lambda x, y: s.resistencia(x, y, sin_drenaje), s.presion, corte,
                        lambda x, y: (kh * s.peso(x, y, q), (s.superficie(x) + y) / 2))
                partida = tendidos((xB, 0.0), hondura, *args)
                r = apurar(partida, (xB, 0.0), np.linspace(-6 * hondura, 0.0, 12), *args) if partida else None
                if r is not None and (mejor is None or r.F < mejor[0].F):
                    mejor = (r, "sin drenaje" + (", con sobrecarga" if q else ""))
        if t:
            x = s.puntos()
            r = circulo_por_cuerdas(x, x, s.delante, lambda x, y: (1 + kv) * s.peso(x, y), lambda x, y: s.resistencia(x, y, sin_drenaje), s.presion,
                                    cuerda_min=cuerda_minima([lo for _, lo, _ in _limites(m)[:-1]], m.D - t.altura, m.D, math.tan(math.radians(t.beta))), inercia=(lambda x, y: (kh * s.peso(x, y), (s.delante(x) + y) / 2)) if kh else None)
            if r is not None and (mejor is None or r.F < mejor[0].F):
                mejor = (r, ("sin drenaje" if sin_drenaje else "con drenaje") + ", rotura del talud")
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
