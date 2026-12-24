"""Estabilidad global de una zapata o losa junto a un terreno descendente (EN 1997-1 §6.5.1 y §11.5.1, DA-3).

Bishop simplificado en deformación plana. La cimentación entra como carga en su plano de apoyo: la vertical
repartida en el ancho eficaz, arrimado al borde que marca la excentricidad, y la horizontal en ese mismo plano.
Se buscan los círculos que pasan bajo la cimentación y los del talud solo. Origen: borde de la cimentación más
próximo al talud, en la superficie; el talud baja hacia x negativas.
"""

from __future__ import annotations

import math
from itertools import product
from typing import NamedTuple

import numpy as np

from ..analysis.global_stability import CirculoCritico, apurar, circulo_critico, circulo_por_cuerdas, cuerda_minima
from .combinaciones import Comb, _sumar, _unicas, selecciones
from .modelo import Zapata

GAMMA_W = 9.81
LADOS = {"+x": ("x", 1), "-x": ("x", -1), "+y": ("y", 1), "-y": ("y", -1)}


class FaltaDato(ValueError):
    """La comprobación no se puede hacer con los datos dados."""


class Carga(NamedTuple):
    """Carga de cálculo por metro de talud, en el plano de apoyo."""

    p: float        # kPa entre x0 y x1
    x0: float
    x1: float
    H: float        # kN/m, positiva hacia el talud


def combinaciones_global(z: Zapata) -> list[Comb]:
    """DA-3 con los coeficientes A2: γG = 1,00 y γQ de estabilidad global (EN 1997-1 §2.4.7.3.4.4, nota 2).

    Las combinaciones importadas no separan G y Q: se usan las de ELU tal como vienen, que mayoran más.
    """
    if z.combinaciones:
        return [Comb(c.nombre, c.N, c.Mx, c.My, c.Vx, c.Vy, 1.0) for c in z.combinaciones if c.tipo == "ELU"]
    G = [(1.0, a) for a in z.acciones if a.tipo == "G"]
    gQ = z.coeficientes.gamma_Q_global
    return _unicas([_sumar(G + [(gQ * (1.0 if dom else a.psis[0]), a) for a, dom in sel], 1.0)
                    for sel in selecciones([a for a in z.acciones if a.tipo == "Q"])])


def carga(z: Zapata, c: Comb, lado: str, peso: float) -> Carga:
    """Resultante sobre el ancho eficaz en el plano perpendicular al talud."""
    eje, s = LADOS[lado]
    V = c.N + c.g_peso * peso
    if V <= 0:
        return Carga(0.0, 0.0, 0.0, 0.0)
    ex, ey = (c.My + c.Vx * z.h + c.N * z.exc_x) / V, (c.Mx + c.Vy * z.h + c.N * z.exc_y) / V
    e, b, H, et, lt = (ex, z.Lx, c.Vx, ey, z.Ly) if eje == "x" else (ey, z.Ly, c.Vy, ex, z.Lx)
    ancho, largo = b - 2 * abs(e), lt - 2 * abs(et)
    if ancho <= 0 or largo <= 0:
        raise FaltaDato(f"La resultante de «{c.nombre}» cae fuera de la cimentación.")
    x0 = 0.0 if e * s > 0 else b - ancho
    return Carga(V / (ancho * largo), x0, x0 + ancho, s * H / largo)


class Seccion:
    def __init__(self, z: Zapata, lado: str):
        self.z, self.t = z, z.talud_frontal
        self.g_phi = self.g_cu = z.coeficientes.gamma_M_global
        self.kh = self.kv = 0.0
        self.rigida = False
        self.b = z.Lx if LADOS[lado][0] == "x" else z.Ly
        self.tan = math.tan(math.radians(self.t.beta))
        self.limites, techo = [], 0.0
        for i, e in enumerate(z.estratos):
            base = -1e6 if i == len(z.estratos) - 1 else techo - e.espesor
            self.limites.append((e, base, techo))
            techo = base

    def superficie(self, x):
        return -np.minimum(np.maximum(-x - self.t.berma, 0.0) * self.tan, self.t.altura)

    def agua(self, x):
        """Nivel freático horizontal, cortado por el talud."""
        zw = self.z.nivel_freatico
        return np.minimum(-1e6 if zw is None else -zw, self.superficie(x))

    def presion(self, x, y):
        return GAMMA_W * np.maximum(self.agua(x) - y, 0.0)

    def puntos(self, n: int) -> np.ndarray:
        """Abscisas del talud donde puede salir o entrar una rotura: repartidas, y pie, coronación y afloramientos."""
        t = self.t
        pie = -t.berma - t.altura / self.tan
        cotas = [lo for _, lo, _ in self.limites[:-1]] + ([-self.z.nivel_freatico] if self.z.nivel_freatico is not None else [])
        x = sorted({pie, -t.berma, *(-t.berma + y / self.tan for y in cotas if -t.altura < y < 0)})
        x += [(a + b) / 2 for a, b in zip(x, x[1:])]
        return np.unique(np.round(np.concatenate([x, np.linspace(pie - t.altura, 0.0, n)]), 6))

    def _planta(self, x):
        return (x >= 0) & (x <= self.b)

    def peso(self, x, y, q: Carga):
        """Peso total del terreno sobre (x, y), kPa. En la planta de la cimentación, solo el de debajo, más la carga."""
        if np.ndim(x) == 2 and np.shape(x)[1] > 1:              # rebanadas iguales por fila: la fracción cargada de cada una
            b = np.maximum(x[:, 1:2] - x[:, :1], 1e-9)
            parte = np.clip(np.minimum(x + b / 2, q.x1) - np.maximum(x - b / 2, q.x0), 0.0, None) / b
        else:
            parte = (x >= q.x0) & (x <= q.x1)
        # En una cimentación rígida solo valen los círculos que abarcan toda la carga: la del borde cuenta entera
        bajo = y <= -self.z.D
        if self.rigida and np.ndim(y) == 2:
            bajo = bajo.any(axis=1, keepdims=True)
        return q.p * parte * bajo + (1 + self.kv) * self._tierras(x, y)

    def inercia(self, x, y):
        """Fuerza sísmica horizontal del terreno de la columna, kPa, y cota de su centro. La de la carga va en Carga.H."""
        return self.kh * self._tierras(x, y), (np.where(self._planta(x), -self.z.D, self.superficie(x)) + y) / 2

    def _tierras(self, x, y):
        techo, yw = np.where(self._planta(x), -self.z.D, self.superficie(x)), self.agua(x)
        W = np.zeros_like(y)
        for e, lo, hi in self.limites:
            a, b = np.maximum(y, lo), np.minimum(techo, hi)
            alto = np.maximum(b - a, 0.0)
            mojado = np.clip(np.minimum(b, yw) - a, 0.0, alto)
            W = W + e.gamma * (alto - mojado) + (e.gamma_sat or e.gamma) * mojado
        return W

    def resistencia(self, x, y, sin_drenaje: bool):
        """(c, tan φ) de cálculo. Nula en el hueco de la cimentación: no se cuenta con el hormigón ni con el relleno."""
        c, t = np.zeros_like(y), np.zeros_like(y)
        for e, lo, hi in self.limites:
            zona = (y >= lo) & ((y < hi) | (hi == 0.0))
            corto = e.cu is not None and (sin_drenaje or e.phi is None)
            if not corto and e.phi is None:
                c, t = np.where(zona, np.nan, c), np.where(zona, np.nan, t)
                continue
            c = np.where(zona, e.cu / self.g_cu if corto else e.c / self.g_phi, c)
            t = np.where(zona, 0.0 if corto else math.tan(math.radians(e.phi)) / self.g_phi, t)
        hueco = self._planta(x) & (y > -self.z.D)
        return np.where(hueco, 0.0, c), np.where(hueco, 0.0, t)


def tope(z: Zapata, b: float, hondo: float = 1.0) -> float:
    """Profundidad bajo el apoyo a la que llegan los círculos con sismo; ``b``: lado perpendicular al talud."""
    escala = z.talud_frontal.altura + z.D + b
    return 1.5 * hondo * (escala + min(z.talud_frontal.berma, 2 * escala))


def buscar(s: Seccion, q: Carga, sin_drenaje: bool, rigida: bool = True, hondo: float = 1.0, **kw) -> CirculoCritico | None:
    """Círculo pésimo entre los que pasan bajo la cimentación y los que solo afectan al talud.

    ``rigida``: el círculo abarca toda la carga o ninguna. Una presión uniforme cortada por el borde rompería el terreno
    sin cohesión de forma ficticia. En una losa, que es flexible, se admiten también los que abarcan solo una parte.
    ``hondo``: con sismo, los círculos no bajan de 1,5·hondo veces el tamaño del problema bajo el apoyo. Con φ = 0 la
    resistencia crece con R² y la inercia con R³: sin tope, F tendería a 0.
    """
    z, t = s.z, s.t
    largo = t.altura / s.tan                                    # proyección horizontal del talud
    escala = t.altura + z.D + s.b
    cerca = escala + min(t.berma, 2 * escala)
    # Puntos que el círculo ha de contener: centro y borde de la cimentación, y centro del talud
    zonas = [(s.b / 2, -z.D, cerca), (0.0, -z.D, cerca), (0.0, -z.D, 0.35 * cerca)] if q.p else []
    zonas += [(-t.berma - largo / 2, -t.altura / 2, max(t.altura, largo / 2)), (-t.berma - 0.1 * largo, -0.1 * t.altura, 0.4 * escala)]
    fondo = -z.D - tope(z, s.b, hondo) if s.kh else -np.inf
    mejor = None

    s.rigida = rigida
    a0, a1 = (q.x0, q.x1) if rigida and q.p else (0.0, s.b)

    def horizontal(xc, yc, R, xl, xr):
        """Momento de H respecto al centro, entre R; solo la parte de la carga que queda sobre el círculo.

        No valen los arcos que atraviesan la cimentación: si alcanzan su planta, han de pasar bajo el plano de apoyo, en
        toda la carga (sin ella, en toda la base) o, si es flexible, en alguna parte. Tampoco sale el terreno a través del frente.
        """
        cuerda = np.sqrt(np.maximum(R ** 2 - (yc + z.D) ** 2, 0.0)) * (R > yc + z.D)

        def cubre(u, v):
            return np.clip(np.minimum(xc + cuerda, v) - np.maximum(xc - cuerda, u), 0.0, None) / max(v - u, 1e-9)

        bajo = cubre(a0, a1)
        malo = (xr > 1e-6) & (xl < s.b - 1e-3) & (bajo < (1 - 1e-3 if rigida else 1e-3))
        malo = malo | ((xr > 1e-6) & (xl < s.b - 1e-3) & (xc - cuerda > 1e-3)) | (yc - R < fondo)
        dentro = cubre(q.x0, q.x1) if q.p else 0.0 * bajo
        return np.where(malo, np.nan, q.H * dentro * (yc + z.D) / R)

    zonas = [(x0, y0, (x0 - 1.5 * a, x0 + a), (y0 + 0.02 * a, y0 + 3.0 * a), 1.5 * hondo * a) for x0, y0, a in zonas]
    if q.p:
        # Los que apuran el borde de la carga: salen por detrás casi en vertical, con el centro a ras de la superficie
        for x0 in {q.x1, s.b} if rigida else {q.x0 + k * (q.x1 - q.x0) for k in (0.5, 0.8, 1.0)}:
            for a in (x0 + z.D, escala):
                zonas.append((x0, -z.D, (x0 - 1.5 * a, x0), (1e-3, a), 0.5 * a))
    hallados = []
    for x0, y0, cx, cy, hondo in zonas:
        r = circulo_critico(
            cx, cy, lambda X, Y: np.hypot(X - x0, Y - y0) + 1e-6, hondo, x0,
            s.superficie, lambda x, y: s.peso(x, y, q), lambda x, y: s.resistencia(x, y, sin_drenaje), s.presion,
            fuerza=horizontal, inercia=s.inercia if s.kh else None, yc_min=1e-3 if cy[0] == 1e-3 else -np.inf, **kw)
        if r is not None:
            hallados.append(r)
        if r is not None and (mejor is None or r.F < mejor.F):
            mejor = r
    fino = kw.get("refinos", 5) > 2
    if q.p and fino:
        x0 = q.x1 if rigida else (q.x0 + q.x1) / 2
        r = apurar([c for c in hallados if c.x_entrada > x0] or [mejor], (x0, -z.D), s.puntos(24), s.superficie, lambda x, y: s.peso(x, y, q), lambda x, y: s.resistencia(x, y, sin_drenaje),
                   s.presion, horizontal, s.inercia if s.kh else None, yc_min=1e-3) if hallados else None
        if r is not None and r.F < mejor.F:
            mejor = r
    x = s.puntos(24 if fino else 14)
    detras = s.b + escala * np.array([0.02, 0.1, 0.25, 0.5, 1.0, 1.5])
    r = circulo_por_cuerdas(
        x, detras if q.p else x, s.superficie, lambda x, y: s.peso(x, y, q), lambda x, y: s.resistencia(x, y, sin_drenaje), s.presion,
        cuerda_min=cuerda_minima([lo for _, lo, _ in s.limites[:-1]], -t.altura, 0.0, s.tan), flechas=8 if fino else 6, refinos=4 if fino else 2, fuerza=horizontal, inercia=s.inercia if s.kh else None)
    if r is not None and (mejor is None or r.F < mejor.F):
        mejor = r
    return mejor


def estabilidad_global(z: Zapata, peso: float, rigida: bool = True, sismicas: list[Comb] | None = None, hondo: float = 1.0) -> tuple[CirculoCritico, str, str, str]:
    """(círculo, combinación, lado del talud, situación) más desfavorables. ``peso``: característico de cimentación y relleno.

    F es resistencia de cálculo entre efecto de cálculo: cumple con F ≥ 1.
    ``sismicas``: combinaciones sísmicas. Con ellas, inercia del terreno y del peso propio con kh = 0,5·a_g·S y kv = ±kh/2
    (EN 1998-5 §4.1.3.3) y materiales de z.sismo. ``hondo``: ver ``buscar``.
    """
    t = z.talud_frontal
    if t.altura is None:
        raise FaltaDato("Falta la altura del talud.")
    escala, techo = 1.5 * hondo * (t.altura + z.D + max(z.Lx, z.Ly)) + t.altura, 0.0
    for e in z.estratos:
        if techo < escala and e.phi is None and e.cu is None:
            raise FaltaDato(f"Falta φ' o cu en «{e.nombre}».")
        techo += e.espesor
    situaciones = [False] + ([True] if any(e.cu is not None for e in z.estratos) else [])
    casos = {}
    combs = combinaciones_global(z) if sismicas is None else sismicas
    kh = 0.0 if sismicas is None else 0.5 * z.sismo.ag * z.sismo.S
    for lado, kv in product([t.lado] if t.lado else LADOS, (kh / 2, -kh / 2) if kh else (0.0,)):
        s = Seccion(z, lado)
        s.kh, s.kv = kh, kv
        if kh:
            s.g_phi, s.g_cu = z.sismo.gamma_phi, z.sismo.gamma_cu
        cargas = [(carga(z, c, lado, peso), c.nombre) for c in combs] + [(Carga(0.0, 0.0, 0.0, 0.0), "sin la carga")]
        if kh:                                                  # inercia de la zapata y del relleno que lleva encima
            largo = z.Ly if LADOS[lado][0] == "x" else z.Lx
            cargas = [(q._replace(H=q.H + kh * peso / largo) if q.p else q, nombre) for q, nombre in cargas]
        for q, nombre in cargas:
            for sin in situaciones:
                casos.setdefault((s.b, kv, sin, *(round(v, 6) for v in q)), (s, q, sin, nombre, lado))
    # Tanteo con malla gruesa de todos los casos; los tres peores se afinan
    tanteo = [(r.F, i, c) for i, c in enumerate(casos.values()) if (r := buscar(*c[:3], rigida, hondo, puntos=8, refinos=2)) is not None]
    mejor = None
    for _, _, (s, q, sin, nombre, lado) in sorted(tanteo, key=lambda f: f[:2])[:3]:
        r = buscar(s, q, sin, rigida, hondo)
        if r is not None and (mejor is None or r.F < mejor[0].F):
            mejor = (r, nombre, lado, "sin drenaje" if sin else "con drenaje")
    if mejor is None:
        raise FaltaDato("No se ha encontrado ningún círculo de rotura válido.")
    return mejor


__all__ = ["Carga", "FaltaDato", "Seccion", "buscar", "carga", "combinaciones_global", "estabilidad_global"]
