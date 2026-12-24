"""Resistencia y movimientos del pilote en el terreno.

Resistencias unitarias por parámetros del terreno: CTE DB SE-C Anejo F.2.1
(expresiones F.30 a F.33). Efecto de grupo: CTE 5.3.4.1.4. Asientos: CTE F.2.6.
Carga horizontal: CTE F.2.7 (balasto) y mecanismos de Broms (rotura).
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from ..analysis.stress import boussinesq_rect_centre
from ..zapatas.calculo import GAMMA_W, tension_efectiva
from .modelo import EstratoPilote, Pilotaje

QP_MAX = 20000.0            # kPa, CTE F.2.1.1
TAU_MAX = 120.0             # kPa, suelos granulares
TAU_MAX_FINOS = 100.0       # kPa, suelos finos a largo plazo
DZ = 0.05                   # m


class FaltaDato(ValueError):
    """Dato sin el que la comprobación no se puede hacer."""


class Resistencia(NamedTuple):
    situacion: str
    Rb: float               # kN, valores de cálculo teórico, sin coeficientes
    Rs: float
    qp: float               # kPa
    nota: str
    tramos: list            # (estrato, desde, hasta, Rs)

    def Rd(self, p: Pilotaje) -> float:
        g = p.g
        return (self.Rb / g.gamma_b + self.Rs / g.gamma_s) / g.modelo

    def Rtd(self, p: Pilotaje) -> float:
        g = p.g
        return g.reduccion_traccion * self.Rs / (g.modelo_t * g.gamma_st)


def capas(p: Pilotaje) -> list[tuple[EstratoPilote, float, float]]:
    """(estrato, techo, base); el último se prolonga indefinidamente."""
    out, z = [], 0.0
    for i, e in enumerate(p.estratos):
        b = math.inf if i == len(p.estratos) - 1 else z + e.espesor
        out.append((e, z, b))
        z = b
    return out


def en(p: Pilotaje, z: float) -> tuple[EstratoPilote, float]:
    """Estrato a la profundidad ``z`` y su techo."""
    for e, a, b in capas(p):
        if z < b:
            return e, a
    raise AssertionError


def cu_en(e: EstratoPilote, techo: float, z: float) -> float:
    return e.cu + e.cu_incremento * (z - techo)


def prof_neutra(p: Pilotaje) -> float:
    """Base del último estrato que asienta más que el pilote; 0 si no hay rozamiento negativo."""
    return max([b for e, _, b in capas(p) if e.beta_neg is not None], default=0.0)


def _Nq(phi: float) -> float:
    f = math.radians(phi)
    return (1 + math.sin(f)) / (1 - math.sin(f)) * math.exp(math.pi * math.tan(f))


def _es_corto(e: EstratoPilote, corto: bool) -> bool:
    return corto and e.cu is not None


def tau(p: Pilotaje, z: float, corto: bool) -> float:
    """Resistencia unitaria por fuste (kPa)."""
    e, techo = en(p, z)
    if e.qs is not None:
        return e.qs
    if _es_corto(e, corto):
        cu = cu_en(e, techo, z)
        return e.alpha * cu if e.alpha else 100 * cu / (100 + cu)
    if e.phi is None:
        raise FaltaDato(f"Falta φ' (o qs) de «{e.nombre}»." if e.cu is not None else f"Faltan cu, φ' o qs de «{e.nombre}».")
    K, f = (1.0, 0.9) if p.ejecucion == "hincado" else (0.75, 1.0)
    return min(K * f * math.tan(math.radians(e.phi)) * tension_efectiva(p, z), TAU_MAX if e.cu is None else TAU_MAX_FINOS)


def _qp_estrato(p: Pilotaje, z: float, corto: bool, sv: float) -> float:
    e, techo = en(p, z)
    if e.qp is not None:
        return e.qp
    if _es_corto(e, corto):
        return 9 * cu_en(e, techo, z)
    if e.phi is None:
        raise FaltaDato(f"Falta φ' (o qp) de «{e.nombre}», en la zona de la punta." if e.cu is not None
                        else f"Faltan cu, φ' o qp de «{e.nombre}», en la zona de la punta.")
    return min((3.0 if p.ejecucion == "hincado" else 2.5) * _Nq(e.phi) * sv, QP_MAX)


def _media(f, a: float, b: float) -> float:
    n = max(int(math.ceil((b - a) / DZ)), 1)
    h = (b - a) / n
    return sum(f(a + (i + 0.5) * h) for i in range(n)) / n


def punta(p: Pilotaje, corto: bool) -> tuple[float, str]:
    """(qp en kPa, nota). Media de las zonas activa y pasiva sin superar la del estrato de apoyo."""
    zp = p.prof_base + p.L
    sv = tension_efectiva(p, zp)
    e, techo = en(p, zp)
    arriba, abajo = (2, 2) if _es_corto(e, corto) else (6, 3)

    def f(z):
        return _qp_estrato(p, z, corto, sv)

    q0 = f(zp)
    qp, nota = q0, ""
    a0, b0 = max(zp - arriba * p.D, 0.0), zp + abajo * p.D
    if techo > a0 or en(p, b0)[0] is not e:
        media = (_media(f, a0, zp) + _media(f, zp, b0)) / 2
        if media < q0:
            qp, nota = media, f"punta reducida por los estratos entre {arriba}D encima y {abajo}D debajo"
    for s, a, _ in capas(p):
        if a > zp and s.cu is not None:
            lim = 6 * (1 + (a - zp) / p.D) ** 2 * s.cu
            if lim < qp:
                qp, nota = lim, f"punta limitada por «{s.nombre}», {a - zp:.1f} m más abajo".replace(".", ",")
    return qp, nota


def resistencia(p: Pilotaje, corto: bool) -> Resistencia:
    qp, nota = punta(p, corto)
    zc, zp, zn = p.prof_base, p.prof_base + p.L, prof_neutra(p)
    if zn >= zp:
        raise ValueError("el pilote no atraviesa los estratos con rozamiento negativo")
    tramos = []
    for e, a, b in capas(p):
        a, b = max(a, zc, zn), min(b, zp)
        if b > a:
            tramos.append((e.nombre, a, b, _media(lambda z: tau(p, z, corto), a, b) * (b - a) * math.pi * p.D))
    return Resistencia("a corto plazo" if corto else "a largo plazo", qp * p.A, sum(t[3] for t in tramos), qp, nota, tramos)


def hay_cu(p: Pilotaje) -> bool:
    """¿Algún estrato del fuste o de la zona de la punta tiene comportamiento sin drenaje?"""
    lim = p.prof_base + p.L + 3 * p.D
    return any(e.cu is not None and a < lim and b > p.prof_base for e, a, b in capas(p))


def eficiencia(p: Pilotaje) -> float:
    """η, CTE 5.3.4.1.4: 1 con separación ≥ 3D y 0,7 con 1D, desde 4 pilotes."""
    if p.n < 4 or p.separacion >= 3 * p.D:
        return 1.0
    return 0.7 + 0.15 * (p.separacion / p.D - 1)


def rozamiento_negativo(p: Pilotaje) -> float:
    """Fuerza característica por pilote (kN), CTE 5.4: Σ β·σ'v·π·D·dz."""
    F = 0.0
    for e, a, b in capas(p):
        a = max(a, p.prof_base)
        if e.beta_neg is not None and b > a:
            F += e.beta_neg * _media(lambda z: tension_efectiva(p, z), a, b) * (b - a) * math.pi * p.D
    return F


def tension_total(p: Pilotaje, z: float) -> float:
    zw = p.nivel_freatico if p.nivel_freatico is not None else math.inf
    return tension_efectiva(p, z) + GAMMA_W * max(z - zw, 0.0)


def pesos_pilote(p: Pilotaje) -> tuple[float, float]:
    """(peso que excede al del terreno desalojado, peso sumergido) de un pilote, kN."""
    zc, zp = p.prof_base, p.prof_base + p.L
    zw = p.nivel_freatico if p.nivel_freatico is not None else math.inf
    W = p.gamma_hormigon * p.L * p.A
    return (max(W - (tension_total(p, zp) - tension_total(p, zc)) * p.A, 0.0),
            W - GAMMA_W * max(zp - max(zw, zc), 0.0) * p.A)


def bloque(p: Pilotaje, corto: bool) -> tuple[float, float, float]:
    """(Rb, Rs, peso efectivo del terreno y pilotes) del grupo como cimentación única."""
    B, L = sorted(((p.nx - 1) * p.sx + p.D, (p.ny - 1) * p.sy + p.D))
    zp = p.prof_base + p.L
    sv = tension_efectiva(p, zp)

    def q(z):
        e, techo = en(p, z)
        if _es_corto(e, corto):                  # Skempton, creciente con el empotramiento hasta 9
            return 5 * (1 + 0.2 * B / L) * (1 + 0.2 * min(p.L / B, 2.5)) * cu_en(e, techo, z)
        if e.phi is None:
            raise FaltaDato(f"Falta φ' de «{e.nombre}», bajo la punta del grupo.")
        return min(_Nq(e.phi) * sv, QP_MAX)

    qb = min(_media(q, zp + i * B / 10, zp + (i + 1) * B / 10) for i in range(10))
    # Un estrato más débil dentro de un ancho del grupo bajo la punta manda: se toma el mínimo, no la media.
    return (qb * B * L, *fuste_bloque(p, corto))


def fuste_bloque(p: Pilotaje, corto: bool) -> tuple[float, float]:
    """(Rs, peso efectivo del terreno y pilotes) del bloque; no depende de lo que haya bajo la punta."""
    B, L = sorted(((p.nx - 1) * p.sx + p.D, (p.ny - 1) * p.sy + p.D))
    zc, zp = p.prof_base, p.prof_base + p.L
    Rs, a = 0.0, max(zc, prof_neutra(p))
    for _, t, b in capas(p):
        x, y = max(t, a), min(b, zp)
        if y > x:
            Rs += _media(lambda z: tau(p, z, corto), x, y) * (y - x) * 2 * (B + L)
    return Rs, (tension_efectiva(p, zp) - tension_efectiva(p, zc)) * B * L


# ------------------------------------------------------------------ asientos
def asiento_individual(p: Pilotaje, r: Resistencia, P: float) -> float:
    """mm, CTE F.44 y F.45, sin tramo libre."""
    R = r.Rb + r.Rs
    a = (0.5 * r.Rs + r.Rb) / R
    return (p.D / (40 * R) + a * p.L / (p.A * p.Ec)) * P * 1000


def asiento_grupo(p: Pilotaje, r: Resistencia, V: float) -> tuple[float, float, float]:
    """(asiento, lado menor de la zapata equivalente, espesor que cuenta): CTE F.46 a F.48, más el acortamiento."""
    a = (0.5 * r.Rs + r.Rb) / (r.Rb + r.Rs)
    B = (p.nx - 1) * p.sx + p.D + (1 - a) * p.L
    L = (p.ny - 1) * p.sy + p.D + (1 - a) * p.L
    z0 = p.prof_base + a * p.L
    q, s, t = V / (B * L), 0.0, 0.0
    dz = min(B, L) / 40
    while t < 6 * max(B, L):
        zm = t + dz / 2
        ds = boussinesq_rect_centre(q, B, L, zm)
        if ds < 0.2 * tension_efectiva(p, z0 + zm):
            break
        e, _ = en(p, z0 + zm)
        if e.E is None:
            raise FaltaDato(f"Falta el módulo E de «{e.nombre}», que se comprime bajo el grupo.")
        s += ds * dz / e.E
        t += dz
    return s + a * p.L / (p.A * p.Ec) * V / p.n * 1000, min(B, L), t


# --------------------------------------------------------- carga horizontal
def factor_grupo_T(p: Pilotaje, eje: str) -> float:
    """Aumento de la longitud elástica por el grupo, CTE F.60 y F.61. ``eje``: dirección de la carga."""
    n1, s1, n2, s2 = (p.ny, p.sy, p.nx, p.sx) if eje == "X" else (p.nx, p.sx, p.ny, p.sy)
    m1 = 1 + 0.5 * (p.D / s1) ** 2 if n1 > 1 else 1.0
    return min(m1 * (1 + (p.D / s2) ** 2), 1.30) if n2 > 1 else min(m1, 1.10)


def balasto(p: Pilotaje, z: float, m: float) -> float:
    """kN/m² (por metro de pilote) a la profundidad ``z`` bajo el encepado, CTE F.55 y F.57, reducido por grupo."""
    zs = p.prof_base + z
    e, techo = en(p, zs)
    if e.nh is not None:
        return e.nh * 1000 * z / m ** 5
    if e.cu is not None:
        return 67 * cu_en(e, techo, zs) / m ** 4
    raise FaltaDato(f"Falta nh (arenas) o cu (arcillas) de «{e.nombre}» para el balasto horizontal.")


class Flexion(NamedTuple):
    y0: float               # mm
    M0: float               # kN·m, en cabeza
    z: np.ndarray
    momentos: np.ndarray
    cortantes: np.ndarray


def viga_winkler(L: float, EI: float, k, H: float, M: float, empotrada: bool, n: int = 200) -> Flexion:
    """Viga elástica (elementos finitos) sobre balasto ``k(z)``, con H y M en cabeza; giro nulo si ``empotrada``."""
    h = L / n
    ke = EI / h ** 3 * np.array([[12, 6 * h, -12, 6 * h], [6 * h, 4 * h * h, -6 * h, 2 * h * h],
                                 [-12, -6 * h, 12, -6 * h], [6 * h, 2 * h * h, -6 * h, 4 * h * h]])
    me = h / 420 * np.array([[156, 22 * h, 54, -13 * h], [22 * h, 4 * h * h, 13 * h, -3 * h * h],
                             [54, 13 * h, 156, -22 * h], [-13 * h, -3 * h * h, -22 * h, 4 * h * h]])
    ks = np.array([k((i + 0.5) * h) for i in range(n)])
    K = np.zeros((2 * n + 2, 2 * n + 2))
    for i in range(n):
        K[2 * i:2 * i + 4, 2 * i:2 * i + 4] += ke + ks[i] * me
    F = np.zeros(2 * n + 2)
    F[0], F[1] = H, -M                       # M positivo empuja la cabeza en el sentido de H
    libres = np.arange(2 * n + 2)
    if empotrada:
        libres = np.delete(libres, 1)
    u = np.zeros(2 * n + 2)
    u[libres] = np.linalg.solve(K[np.ix_(libres, libres)], F[libres])
    # Esfuerzos por equilibrio desde la cabeza
    y = u[::2]
    p = np.concatenate([[0], np.cumsum(ks * h * (y[:-1] + y[1:]) / 2)])
    V = H - p
    M0 = -float(K[1] @ u) if empotrada else M
    mom = M0 + np.concatenate([[0], np.cumsum(h * (V[:-1] + V[1:]) / 2)])
    return Flexion(float(y[0]) * 1000, M0, np.linspace(0, L, n + 1), mom, V)


def _presion_limite(p: Pilotaje, z: float, corto: bool) -> float:
    """kN/m: 9·cu·D bajo 1,5D en arcillas; 3·Kp·σ'v·D en arenas (Broms). σ'v desde la base del encepado."""
    zs = p.prof_base + z
    e, techo = en(p, zs)
    if _es_corto(e, corto):
        return 0.0 if z < 1.5 * p.D else 9 * cu_en(e, techo, zs) * p.D
    if e.phi is None:
        raise FaltaDato(f"Falta φ' o cu de «{e.nombre}» para la rotura horizontal.")
    f = math.radians(e.phi)
    return 3 * (1 + math.sin(f)) / (1 - math.sin(f)) * (tension_efectiva(p, zs) - tension_efectiva(p, p.prof_base)) * p.D


def reaccion_limite(p: Pilotaje, corto: bool) -> tuple[np.ndarray, np.ndarray]:
    """Integrales de la presión límite y de su momento respecto a la cabeza, hasta cada profundidad."""
    n = max(int(round(p.L / 0.01)), 100)
    h = p.L / n
    z = (np.arange(n) + 0.5) * h
    q = np.array([_presion_limite(p, x, corto) for x in z])
    return np.concatenate([[0], np.cumsum(q * h)]), np.concatenate([[0], np.cumsum(q * z * h)])


def rotura_horizontal(reaccion: tuple[np.ndarray, np.ndarray], My: float, brazo: float, empotrada: bool) -> tuple[float, str]:
    """Carga horizontal última de un pilote (kN) y su mecanismo.

    ``My``: momento resistente. ``brazo``: M/H aplicado en cabeza si no está empotrada.
    El menor de los mecanismos es el que se forma.
    """
    P, Pz = reaccion

    def cruce(f):
        """P donde ``f``, creciente, se anula; None si no llega."""
        i = np.nonzero(f >= 0)[0]
        if len(i) == 0:
            return None
        i = i[0]
        return P[0] if i == 0 else P[i - 1] + (P[i] - P[i - 1]) * -f[i - 1] / (f[i] - f[i - 1])

    casos = []
    if empotrada:
        casos.append((P[-1], "traslación del pilote"))
        c = cruce(Pz - 2 * My)
        if c is not None:
            casos.append((c, "rótulas en cabeza y en el fuste"))
        c = cruce(2 * Pz - Pz[-1] - My)
        if c is not None:
            casos.append((2 * c - P[-1], "rótula en cabeza y giro"))
    else:
        # Momento en cabeza = H·brazo, y H depende de la profundidad: ambos lados crecen con ella
        c = cruce(P * brazo + Pz - My)
        if c is not None:
            casos.append((c, "rótula en el fuste"))
        c = cruce(2 * Pz - Pz[-1] + (2 * P - P[-1]) * brazo)
        if c is not None:
            casos.append((2 * c - P[-1], "giro como cuerpo rígido"))
    casos = [(H, t) for H, t in casos if H > 0]
    return min(casos) if casos else (0.0, "sin resistencia")
