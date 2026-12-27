"""Viga centradora entre una zapata de medianería y otra interior.

La viga cruza toda la zapata de medianería y toma el momento que da la excentricidad del pilar. Se calcula con dos
hipótesis y manda la peor: la clásica, con las reacciones centradas en cada zapata, y la elástica, con las zapatas
rígidas sobre muelles de semiespacio y la viga fisurada, que mide lo que gira de verdad la zapata de medianería.
"""

from __future__ import annotations

import math
from typing import Literal, NamedTuple, Optional

import numpy as np
from pydantic import BaseModel, Field, model_validator

from ..design.reinforcement import anchorage_length_ec2
from . import fisura
from .calculo import _comp, _comprobar, _n, _ratio, _sin, alfa_patilla, estrato_en, peso, sin_numero_de_barras, subpresion, texto_fisura
from .combinaciones import _num, aviso_origen, origenes, reparto_permanentes, selecciones, solo_peso
from .modelo import Accion, Armado, Comprobacion, Estado, Resultado, Zapata, _Base

DIAMETROS = (12, 16, 20, 25, 32)
RIGIDEZ_VIGA = 0.5          # parte de la inercia bruta que queda al fisurarse
NU = 0.3                    # Poisson del terreno
PESO_VIGA = "PP viga"


class BarrasViga(_Base):
    n: int = Field(..., ge=2)
    diametro: float = Field(..., gt=0)

    @property
    def As(self) -> float:
        return self.n * math.pi * self.diametro ** 2 / 4

    @property
    def texto(self) -> str:
        return f"{self.n}Ø{self.diametro:.0f}"


class CercosViga(_Base):
    diametro: float = Field(..., gt=0)
    separacion: float = Field(..., gt=0, description="mm")
    ramas: int = Field(2, ge=2)

    @property
    def Asw_s(self) -> float:
        """mm²/m."""
        return self.ramas * math.pi * self.diametro ** 2 / 4 / self.separacion * 1e3

    @property
    def texto(self) -> str:
        return f"cercos Ø{self.diametro:.0f} c/{self.separacion:.0f} mm, {self.ramas} ramas"


class Centradora(_Base):
    """Las dos zapatas con sus pilares y la viga. Las acciones se casan por nombre: la misma hipótesis en los dos pilares."""

    nombre: str = "VC1"
    eje: Literal["x", "y"] = "x"
    medianera: Zapata
    interior: Zapata
    L: float = Field(..., gt=0, description="Distancia entre ejes de pilares (m)")
    b: float = Field(..., ge=0.2, description="Ancho de la viga (m)")
    h: float = Field(..., ge=0.3, description="Canto de la viga (m), desde el plano de apoyo de las zapatas")
    recubrimiento: float = Field(50.0, ge=20, description="Al cerco (mm)")
    cot_theta: float = Field(1.0, ge=1.0, le=2.5, description="cotangente de la inclinación de las bielas")
    superior: Optional[BarrasViga] = Field(None, description="Vacío = lo elige el programa")
    inferior: Optional[BarrasViga] = None
    cercos: Optional[CercosViga] = None

    @model_validator(mode="after")
    def _coherencia(self):
        m, i = self.medianera, self.interior
        if m.combinaciones or i.combinaciones:
            raise ValueError("la viga centradora necesita acciones características, no combinaciones ya mayoradas")
        if m.sismo or i.sismo:
            raise ValueError("la viga centradora no se calcula con sismo")
        if not self.exc(m):
            raise ValueError("el pilar de la zapata de medianería no está descentrado en la dirección de la viga")
        if self.c2 - self.lado(i) / 2 <= self.e + self.lado(m) / 2:
            raise ValueError("las dos zapatas se solapan: haz una zapata combinada")
        if self.b < (m.pilar_y if self.eje == "x" else m.pilar_x) - 1e-9:
            raise ValueError("la viga tiene que ser al menos tan ancha como el pilar de medianería")
        if self.b >= (m.Ly if self.eje == "x" else m.Lx):
            raise ValueError("la viga no cabe en el ancho de la zapata de medianería")
        if self.h < max(m.h, i.h) - 1e-9:
            raise ValueError("la viga debe tener al menos el canto de las zapatas")
        if PESO_VIGA in {a.nombre for a in m.acciones + i.acciones}:
            raise ValueError(f"«{PESO_VIGA}» lo añade el programa: no lo pongas entre las acciones")
        otras = {a.nombre: a for a in i.acciones}
        for a in m.acciones:
            o = otras.get(a.nombre)
            if o and (a.tipo, a.grupo, a.origen) != (o.tipo, o.grupo, o.origen) or o and a.tipo == "Q" and a.psis != o.psis:
                raise ValueError(f"la acción «{a.nombre}» no tiene el mismo tipo, categoría, grupo u origen en los dos pilares")
        if m.coeficientes != i.coeficientes or (m.fck, m.fyk) != (i.fck, i.fyk):
            raise ValueError("las dos zapatas deben llevar los mismos coeficientes y materiales")
        return self

    # Coordenada s: desde el eje del pilar de medianería hacia el interior
    def exc(self, z: Zapata) -> float:
        return z.exc_x if self.eje == "x" else z.exc_y

    def lado(self, z: Zapata) -> float:
        return z.Lx if self.eje == "x" else z.Ly

    def pilar(self, z: Zapata) -> float:
        return z.pilar_x if self.eje == "x" else z.pilar_y

    @property
    def sentido(self) -> float:
        """+1 si el interior queda hacia el lado positivo del eje."""
        return -math.copysign(1.0, self.exc(self.medianera))

    @property
    def e(self) -> float:
        """s del centro de la zapata de medianería."""
        return abs(self.exc(self.medianera))

    @property
    def c2(self) -> float:
        """s del centro de la zapata interior."""
        return self.L - self.sentido * self.exc(self.interior)


class Hipotesis(NamedTuple):
    nombre: str
    R1: np.ndarray          # reacción neta de cada acción en la zapata de medianería (kN)
    M1: np.ndarray          # y su momento respecto al centro, positivo hacia el interior (kN·m)
    R2: np.ndarray
    M2: np.ndarray


class ResultadoCentradora(BaseModel):
    model_config = {"arbitrary_types_allowed": True}

    datos: Centradora
    comprobaciones: list[Comprobacion]
    superior: BarrasViga
    inferior: BarrasViga
    cercos: CercosViga
    medianera: Resultado
    interior: Resultado
    reacciones: list[dict]
    s: list[float]
    M: tuple[list[float], list[float]] = Field(..., description="Envolvente ELU, positivo tracciona abajo (kN·m)")
    V: tuple[list[float], list[float]]
    avisos: list[str]

    @property
    def estado(self) -> str:
        e = {c.estado for c in self.comprobaciones + self.medianera.comprobaciones + self.interior.comprobaciones}
        return "NO CUMPLE" if Estado.NO_CUMPLE in e else "INCOMPLETO" if Estado.NO_COMPROBADO in e else "CUMPLE"


def rigideces(z: Zapata, eje: str, E: float) -> tuple[float, float]:
    """(vertical kN/m, giro kN·m/rad) de una zapata rígida rectangular en semiespacio. Pais y Kausel (1988). ``E`` en MPa."""
    B, L = min(z.Lx, z.Ly) / 2, max(z.Lx, z.Ly) / 2
    k = E * 1e3 / (2 * (1 + NU)) / (1 - NU)
    r = L / B
    corto = (z.Lx <= z.Ly) == (eje == "x")          # el giro mueve el lado corto
    return k * B * (3.1 * r ** 0.75 + 1.6), k * B ** 3 * ((3.2 * r + 0.8) if corto else (3.73 * r ** 2.4 + 0.27))


class _Modelo:
    """Efectos de cada acción característica, uno por fila, en los puntos ``s`` de la viga."""

    def __init__(self, c: Centradora):
        self.c = c
        m, i = c.medianera, c.interior
        a1, a2 = ({a.nombre: a for a in z.acciones} for z in (m, i))
        nombres = list(dict.fromkeys([*a1, *a2]))
        self.acciones = [a1.get(k) or a2[k] for k in nombres]
        # Origen: con el peso solo si lo está en los dos pilares
        orig: dict[str, str] = {}
        for z in (m, i):
            G = [a for a in z.acciones if a.tipo == "G"]
            for a, o in zip(G, origenes(G)):
                if orig.get(a.nombre, "peso") == "peso":
                    orig[a.nombre] = o
        self.origen = orig
        nulo = Accion(nombre="-", tipo="G")
        self.p1, self.p2 = [a1.get(k, nulo) for k in nombres], [a2.get(k, nulo) for k in nombres]

        n = 1601
        self.ini, self.fin = c.e - c.lado(m) / 2, c.c2 + c.lado(i) / 2
        self.s = np.linspace(self.ini, self.fin, n)
        self.b1, self.a2 = c.e + c.lado(m) / 2, c.c2 - c.lado(i) / 2
        # Peso de la viga en el vano y lo que añade sobre las zapatas, que ya pesan por su cuenta
        gh, gr = m.gamma_hormigon, m.gamma_relleno
        area = m.pilar_x * m.pilar_y / c.lado(m)
        self.w = (c.b * (c.h - m.h) * gh + (c.b - area) * max(m.D - c.h, 0) * gr,
                  c.b * (c.h * gh + max(m.D - c.h, 0) * gr),
                  c.b * (c.h - i.h) * max(gh - gr, 0))
        self.tramos = ((self.ini, self.b1), (self.b1, self.a2), (self.a2, self.fin))

        # Cargas puntuales: N y momento hacia el interior de cada pilar, por acción; la última es el peso de la viga
        comp = ("My", "Vx") if c.eje == "x" else ("Mx", "Vy")

        def momento(a):
            return c.sentido * (getattr(a, comp[0]) + getattr(a, comp[1]) * c.h)

        self.N1, self.N2 = (np.array([a.N for a in p] + [0.0]) for p in (self.p1, self.p2))
        self.Mc1, self.Mc2 = (np.array([momento(a) for a in p] + [0.0]) for p in (self.p1, self.p2))
        self.nombres = nombres + [PESO_VIGA]
        W = [w * (b - a) for w, (a, b) in zip(self.w, self.tramos)]
        self.W = np.zeros((3, len(self.nombres)))
        self.W[:, -1] = W
        self.centros = [(a + b) / 2 for a, b in self.tramos]

    def rigida(self) -> Hipotesis:
        c = self.c
        cargas = ((self.N1, 0.0), (self.N2, c.L), *zip(self.W, self.centros))
        R1 = (sum(P * (c.c2 - s) for P, s in cargas) - self.Mc1 - self.Mc2) / (c.c2 - c.e)
        cero = np.zeros_like(R1)
        return Hipotesis("reacciones centradas", R1, cero, sum(P for P, _ in cargas) - R1, cero)

    def elastica(self, factor: float) -> Hipotesis:
        c, m, i = self.c, self.c.medianera, self.c.interior
        k1, g1 = rigideces(m, c.eje, factor * estrato_en(m, m.D).E)
        k2, g2 = rigideces(i, c.eje, factor * estrato_en(i, i.D).E)
        EI = RIGIDEZ_VIGA * 22e6 * ((m.fck + 8) / 10) ** 0.3 * c.b * c.h ** 3 / 12
        l = self.a2 - self.b1
        K = EI / l ** 3 * np.array([[12, 6 * l, -12, 6 * l], [6 * l, 4 * l * l, -6 * l, 2 * l * l],
                                    [-12, -6 * l, 12, -6 * l], [6 * l, 2 * l * l, -6 * l, 4 * l * l]])
        T = np.array([[1, self.b1 - c.e, 0, 0], [0, 1, 0, 0], [0, 0, 1, self.a2 - c.c2], [0, 0, 0, 1]], float)
        q = self.w[1]
        F = T.T @ np.outer([q * l / 2, q * l * l / 12, q * l / 2, -q * l * l / 12], np.eye(len(self.nombres))[-1])
        F += np.array([self.N1 + self.W[0], self.Mc1 - self.N1 * c.e, self.N2 + self.W[2], self.Mc2 + self.N2 * (c.L - c.c2)])
        u = np.linalg.solve(T.T @ K @ T + np.diag([k1, g1, k2, g2]), F)
        return Hipotesis("elástica, E" + ("" if factor == 1 else f" × {factor:g}"), k1 * u[0], g1 * u[1], k2 * u[2], g2 * u[3])

    def diagramas(self, h: Hipotesis) -> tuple[np.ndarray, np.ndarray]:
        """(M, V) por acción y punto. M positivo tracciona la cara inferior."""
        c, s = self.c, self.s[None, :]
        V, M = np.zeros((len(self.nombres), self.s.size)), np.zeros((len(self.nombres), self.s.size))
        for P, Mo, x in ((self.N1, self.Mc1, 0.0), (self.N2, self.Mc2, c.L)):
            paso = s >= x
            V -= P[:, None] * paso
            M += (Mo[:, None] - P[:, None] * (s - x)) * paso
        reparto = [(-w, 0 * w, a, b) for w, (a, b) in zip(self.W, self.tramos)]
        reparto += [(h.R1, h.M1, self.ini, self.b1), (h.R2, h.M2, self.a2, self.fin)]
        for R, Mb, a, b in reparto:
            l, x = b - a, np.clip(s, a, b) - a
            q0, q1 = (R / l - 6 * Mb / l ** 2)[:, None], (12 * Mb / l ** 3)[:, None]
            v = q0 * x + q1 * x * x / 2
            V += v
            M += q0 * x * x / 2 + q1 * x ** 3 / 6 + v * (s - a - x)
        return M, V

    def combinaciones(self) -> tuple[list[tuple[str, np.ndarray]], list[tuple[str, np.ndarray]]]:
        """(ELU de hormigón, ELS cuasipermanente): coeficientes por acción, con el peso de la viga al final."""
        g = self.c.medianera.coeficientes
        ind = {a.nombre: k for k, a in enumerate(self.acciones)}
        G = [a for a in self.acciones if a.tipo == "G"]
        orig = [self.origen[a.nombre] for a in G]
        elu, cp = {}, {}

        def fila(pares, peso):
            f = np.zeros(len(self.nombres))
            for v, a in pares:
                f[ind[a.nombre]] = v
            f[-1] = peso
            return f

        for sel in selecciones([a for a in self.acciones if a.tipo == "Q"]):
            q = [(g.gamma_Q * (1.0 if dom else a.psis[0]), a) for a, dom in sel]
            for fs, fp in reparto_permanentes(orig, g.gamma_G, g.gamma_G_fav_hormigon):
                p = [*zip(fs, G), *q]
                elu.setdefault(" + ".join(f"{_num(v)}·{a.nombre}" for v, a in p), fila(p, fp))
            p = [*((1.0, a) for a in G), *((a.psis[2], a) for a, _ in sel)]
            cp.setdefault(" + ".join(f"{_num(v)}·{a.nombre}" for v, a in p if v), fila(p, 1.0))
        return list(elu.items()), list(cp.items())

    def partes(self, h: Hipotesis, cual: int) -> dict[str, list[tuple[float, float, float]]]:
        """Lo que deja cada acción en la zapata, separado en el axil del pilar y lo que añade o quita la viga."""
        R, N = (h.R1, self.N1) if cual == 1 else (h.R2, self.N2)
        return {k: [(float(n), 0.0, 0.0), (float(r - n), 0.0, 0.0)] for k, r, n in zip(self.nombres, R, N)}

    def equivalente(self, h: Hipotesis, cual: int) -> Zapata:
        """La zapata sola, con lo que le deja la viga como acciones en la base."""
        c = self.c
        z, R, Mb, p = (c.medianera, h.R1, h.M1, self.p1) if cual == 1 else (c.interior, h.R2, h.M2, self.p2)
        x = c.eje == "x"
        acciones = []
        for k, nombre in enumerate(self.nombres):
            a = p[k] if k < len(p) else Accion(nombre=nombre, tipo="G")
            ref = self.acciones[k] if k < len(p) else a
            sube = c.h - z.h                                        # el pilar apoya en la cara superior de la viga
            plano = c.sentido * float(Mb[k]) - (a.Vx if x else a.Vy) * z.h
            otro = a.Mx + a.Vy * sube if x else a.My + a.Vx * sube
            acciones.append(Accion(nombre=nombre, tipo=ref.tipo, categoria=ref.categoria, psi=ref.psi, grupo=ref.grupo,
                                   origen=self.origen.get(nombre, "peso") if ref.tipo == "G" else None, N=float(R[k]), Vx=a.Vx, Vy=a.Vy,
                                   Mx=otro if x else plano, My=plano if x else otro))
        cambio: dict = dict(acciones=acciones)
        cambio["exc_x" if x else "exc_y"] = 0.0
        if cual == 1:                                               # la viga hace de pilar corrido en toda la zapata
            cambio.update(viga=c.eje, pilar_x=z.Lx if x else c.b, pilar_y=c.b if x else z.Ly)
        return z.model_copy(update=cambio)


# ------------------------------------------------------------------- hormigón
class _Seccion:
    def __init__(self, c: Centradora):
        z = c.medianera
        g = z.coeficientes
        self.c, self.fck, self.fyk = c, z.fck, z.fyk
        self.fcd, self.fyd = g.alpha_cc * z.fck / g.gamma_c, z.fyk / g.gamma_s
        self.fctm = 0.30 * z.fck ** (2 / 3)
        self.wk = min(z.wk_max, c.interior.wk_max)

    def d(self, phi: float, phi_w: float) -> float:
        return self.c.h - (self.c.recubrimiento + phi_w + phi / 2) / 1e3

    def minima(self, d: float) -> float:
        return max(0.26 * self.fctm / self.fyk, 0.0013) * self.c.b * d * 1e6

    def necesaria(self, M: float, d: float) -> float:
        mu = M / (self.c.b * d * d * self.fcd * 1e3)
        return math.inf if mu > 0.295 else M / (min(d / 2 * (1 + math.sqrt(1 - 2 * mu)), 0.95 * d) * self.fyd) * 1e3

    def MRd(self, As: float, d: float) -> float:
        zb = min(d - As * self.fyd / (self.c.b * self.fcd) / 2e6, 0.95 * d)
        return min(As * self.fyd * zb / 1e3, 0.295 * self.c.b * d * d * self.fcd * 1e3)

    def separacion(self, b: BarrasViga, phi_w: float) -> float:
        """Entre ejes, mm."""
        return (self.c.b * 1e3 - 2 * (self.c.recubrimiento + phi_w) - b.diametro) / (b.n - 1)

    def cabe(self, b: BarrasViga, phi_w: float) -> bool:
        return self.separacion(b, phi_w) - b.diametro >= max(b.diametro, 25.0) - 1e-9

    def fisura(self, b: BarrasViga, phi_w: float, M: float) -> tuple[float, float, float]:
        d = self.d(b.diametro, phi_w)
        sigma = M * 1e3 / (0.9 * d * b.As)
        w = fisura.seccion(b.diametro, self.separacion(b, phi_w), b.As / self.c.b, self.c.h, d, self.fck)
        return sigma, w.sigma_max(self.wk), w.abertura(sigma)


def _anclaje(sec: _Seccion, mod: _Modelo, M: np.ndarray, b: BarrasViga, phi_w: float, arriba: bool) -> tuple[float, float, float, str]:
    """Barras de la medianería a la cara exterior del pilar interior, con patilla, y momentos desplazados (§9.2.1.3)."""
    c, rec, s = sec.c, sec.c.recubrimiento, mod.s
    d = sec.d(b.diametro, phi_w)
    al, zb = 0.45 * d * c.cot_theta, 0.9 * d
    ini, fin = mod.ini + rec / 1e3, c.L + c.pilar(c.interior) / 2 - rec / 1e3
    alfa = alfa_patilla(b.diametro, sec.separacion(b, phi_w) - b.diametro, rec)
    vertical = min(c.h * 1e3 - 2 * rec, 15 * b.diametro)
    peor = (0.0, 0.0, 1.0, "")
    for x in np.linspace(c.pilar(c.medianera) / 2, c.L - c.pilar(c.interior) / 2, 81):
        F = float(M[(s >= x - al) & (s <= x + al)].max(initial=0.0)) / zb
        if F <= 1e-6:
            continue
        lbd = alfa * max(anchorage_length_ec2(b.diametro, sec.fck, sec.fyk, min(F / sec.fyd * 1e3, b.As), b.As,
                                              good_bond=not (arriba and c.h > 0.25))[1], 10 * b.diametro, 100.0)
        disp = min(x - ini, fin - x) * 1e3 + vertical
        peor = max(peor, (_ratio(lbd, disp), lbd, disp, f"con patilla, a {_n(float(x))} m del eje del pilar de medianería"))
    return peor


def _elegir(sec: _Seccion, mod: _Modelo, M: float, Mcp: float, env: np.ndarray, phi_w: float, arriba: bool) -> BarrasViga:
    mejor = None
    for phi in DIAMETROS:
        d = sec.d(phi, phi_w)
        nec = max(sec.necesaria(M, d), sec.minima(d))
        for n in range(2, 13):
            b = BarrasViga(n=n, diametro=phi)
            if not sec.cabe(b, phi_w):
                break
            if b.As < nec or sec.separacion(b, phi_w) > 300 or mejor and b.As >= mejor.As:
                continue
            sg, lim, _ = sec.fisura(b, phi_w, Mcp)
            if sg <= lim and _anclaje(sec, mod, env, b, phi_w, arriba)[0] <= 1:
                mejor = b
    if mejor:
        return mejor
    b = BarrasViga(n=2, diametro=DIAMETROS[-1])                     # lo máximo que cabe: fallará su comprobación
    while sec.cabe(BarrasViga(n=b.n + 1, diametro=b.diametro), phi_w):
        b = BarrasViga(n=b.n + 1, diametro=b.diametro)
    return b


def _elegir_cercos(sec: _Seccion, V: float, d: float) -> CercosViga:
    c = sec.c
    nec = max(V / (0.9 * d * sec.fyd * c.cot_theta) * 1e3, 0.08 * math.sqrt(sec.fck) / sec.fyk * c.b * 1e6)
    libre = c.b * 1e3 - 2 * c.recubrimiento
    minimo = max(2, math.ceil(libre / min(750 * d, 600) - 1e-9) + 1)
    op = [CercosViga(diametro=p, separacion=s, ramas=r) for r in (minimo, minimo + 2) for p in (8, 10, 12) for s in (300, 250, 200, 150, 100)
          if s <= 750 * d]
    validos = [o for o in op if o.Asw_s >= nec]
    return min(validos, key=lambda o: (o.ramas, o.Asw_s)) if validos else max(op, key=lambda o: o.Asw_s)


def _viga(c: Centradora, mod: _Modelo, hs: list[Hipotesis]):
    sec, s = _Seccion(c), mod.s
    elu, cp = mod.combinaciones()

    def aplicar(combs, k):
        """Diagrama de cada hipótesis y combinación, con su nombre."""
        nombres = [f"{n}; {h.nombre}" for h in hs for n, _ in combs]
        F = np.array([f for _, f in combs])
        return nombres, np.vstack([F @ mod.diagramas(h)[k] for h in hs])

    nom, M = aplicar(elu, 0)
    _, V = aplicar(elu, 1)
    nom_cp, Mcp = aplicar(cp, 0)
    ca, cb = c.pilar(c.medianera) / 2, c.L - c.pilar(c.interior) / 2
    vano = (s >= ca) & (s <= cb)
    comp: list[Comprobacion] = []

    def pico(A, signo):
        T = np.where(vano, signo * A, -np.inf)
        i, j = np.unravel_index(int(T.argmax()), T.shape)
        return max(float(T[i, j]), 0.0), int(i), float(s[j])

    phi_w = c.cercos.diametro if c.cercos else 10.0
    barras = {}
    for cara, signo, dada in (("superior", -1, c.superior), ("inferior", 1, c.inferior)):
        Md, i, x = pico(M, signo)
        Mq, iq, _ = pico(Mcp, signo)
        env = (signo * M).max(axis=0)
        b = dada or _elegir(sec, mod, Md, Mq, env, phi_w, cara == "superior")
        barras[cara] = b
        d = sec.d(b.diametro, phi_w)
        k, de = cara[:3], f", cara {cara}"
        MRd, minimo = sec.MRd(b.As, d), sec.minima(d)
        comp.append(_comp(f"viga_flexion_{k}", "Viga: flexión" + de, "EN 1992-1-1 §6.1",
                          [(_ratio(Md, MRd), Md, MRd, nom[i] if Md else "", f"{b.texto}, a {_n(x)} m del eje del pilar de medianería")], "kN·m"))
        comp.append(_comp(f"viga_cuantia_{k}", "Viga: cuantía mínima" + de, "EN 1992-1-1 §9.2.1.1",
                          [(minimo / b.As, minimo / 100, b.As / 100, "", f"Ed = mínima, Rd = dispuesta; {b.texto}")], "cm²"))
        hueco, pide = sec.separacion(b, phi_w) - b.diametro, max(b.diametro, 25.0)
        comp.append(_comp(f"viga_hueco_{k}", "Viga: separación de barras" + de, "EN 1992-1-1 §8.2",
                          [(pide / hueco if hueco > 0 else math.inf, pide, hueco, "", "Ed = hueco mínimo en una capa, con árido de 20 mm; Rd = hueco libre")], "mm"))
        sg, lim, wk = sec.fisura(b, phi_w, Mq)
        comp.append(_comp(f"viga_fisuracion_{k}", "Viga: fisuración" + de, "EN 1992-1-1 §7.3.4",
                          [(sg / lim, sg, lim, nom_cp[iq] if Mq else "", texto_fisura(wk, sec.wk))], "MPa"))
        u, lbd, disp, det = _anclaje(sec, mod, env, b, phi_w, cara == "superior")
        comp.append(_comp(f"viga_anclaje_{k}", "Viga: anclaje" + de, "EN 1992-1-1 §8.4 y §9.2.1.3", [(u, lbd, disp, "", det)], "mm"))

    # Cortante: cercos a un canto útil de los pilares y bielas en su cara
    d = min(sec.d(b.diametro, phi_w) for b in barras.values())
    zona = (s >= ca + d) & (s <= cb - d)
    if not zona.any():
        zona = vano
    T = np.where(zona, np.abs(V), 0.0)
    i, j = np.unravel_index(int(T.argmax()), T.shape)
    Vd = float(T[i, j])
    ce = c.cercos or _elegir_cercos(sec, Vd, d)
    VRds = ce.Asw_s / 1e3 * 0.9 * d * sec.fyd * c.cot_theta
    comp.append(_comp("viga_cortante", "Viga: cortante, cercos", "EN 1992-1-1 §6.2.3",
                      [(_ratio(Vd, VRds), Vd, VRds, nom[i], f"{ce.texto}, cot θ = {_n(c.cot_theta)}, a {_n(float(s[j]))} m del eje del pilar de medianería")], "kN"))
    F = np.where(vano, np.abs(V), 0.0)
    i, j = np.unravel_index(int(F.argmax()), F.shape)
    VRm = c.b * 0.9 * d * 0.6 * (1 - sec.fck / 250) * sec.fcd * 1e3 / (c.cot_theta + 1 / c.cot_theta)
    comp.append(_comp("viga_bielas", "Viga: cortante, bielas", "EN 1992-1-1 §6.2.3(3)",
                      [(float(F[i, j]) / VRm, float(F[i, j]), VRm, nom[i], "en la cara del pilar")], "kN"))
    rho = 0.08 * math.sqrt(sec.fck) / sec.fyk * c.b * 1e6
    ramas = (c.b * 1e3 - 2 * c.recubrimiento) / (ce.ramas - 1)
    comp.append(_comp("viga_cercos_min", "Viga: cuantía y separación de cercos", "EN 1992-1-1 §9.2.2", [
        (rho / ce.Asw_s, rho, ce.Asw_s, "", "mm²/m; Ed = mínima, Rd = dispuesta"),
        (ce.separacion / (750 * d), ce.separacion, 750 * d, "", "separación longitudinal, mm"),
        (ramas / min(750 * d, 600), ramas, min(750 * d, 600), "", "separación entre ramas, mm")], ""))
    return comp, barras["superior"], barras["inferior"], ce, M, V


def _levantamiento(c: Centradora, h: Hipotesis, mod: _Modelo) -> Comprobacion:
    """EQU: el pilar de medianería descarga la zapata interior. Lo que aprieta y lo que levanta, con coeficientes distintos."""
    g, z = c.interior.coeficientes, c.interior
    brazo = c.c2 - c.e
    # Lo que cada pilar deja en la zapata interior, por separado
    de1 = (mod.N1 * -c.e + mod.Mc1) / brazo
    de2 = (mod.N2 * (c.L - c.e) + mod.Mc2) / brazo
    W = peso(z)
    U = subpresion(z) * z.Lx * z.Ly
    filas = []
    ind = {a.nombre: k for k, a in enumerate(mod.acciones)}
    for sel in selecciones([a for a in mod.acciones if a.tipo == "Q"]):
        dst, stb = g.equ_G_dst * U, g.equ_G_stb * W
        nom = ["G"]
        for a in mod.acciones:
            if a.tipo == "G":
                for v in (de1[ind[a.nombre]], de2[ind[a.nombre]]):
                    dst, stb = dst + g.equ_G_dst * max(-v, 0), stb + g.equ_G_stb * max(v, 0)
        for a, dom in sel:
            v = de1[ind[a.nombre]] + de2[ind[a.nombre]]
            if v < 0:
                f = g.equ_Q_dst * (1 if dom else a.psis[0])
                dst -= f * v
                nom.append(f"{_num(f)}·{a.nombre}")
        filas.append((_ratio(dst, stb), dst, stb, " + ".join(nom), "Ed = lo que levanta la viga y el agua; Rd = pilar interior, zapata y relleno"))
    return _comp("levantamiento", "Levantamiento de la zapata interior (EQU)", "EN 1997-1 §2.4.7.2", filas, "kN")


# -------------------------------------------------------------------- conjunto
def _envolver(zs: list[Zapata], nombres: list[str], con_global: bool, partes: list[dict]) -> Resultado:
    """La peor de cada comprobación entre las hipótesis, todas con el mismo armado."""
    if len(zs) > 1:
        previos = [_comprobar(z, False, p) for z, p in zip(zs, partes)]
        cambio = {}
        for k in "xy":
            if getattr(zs[0], f"armado_{k}") is None:
                barras = [a for r in previos for a in r.armados if a.direccion == k.upper() and a.cara == "inferior"]
                if barras:
                    a = max(barras, key=lambda a: a.As)
                    cambio[f"armado_{k}"] = Armado(diametro=a.diametro, separacion=a.separacion)
                    arriba = [a for r in previos for a in r.armados if a.direccion == k.upper() and a.cara == "superior"]
                    if arriba and getattr(zs[0], f"armado_sup_{k}") is None:
                        a = max(arriba, key=lambda a: a.As)
                        cambio[f"armado_sup_{k}"] = Armado(diametro=a.diametro, separacion=a.separacion)
        zs = [z.model_copy(update=cambio) for z in zs]
    rs = [_comprobar(z, con_global, p) for z, p in zip(zs, partes)]
    orden = {Estado.NO_CUMPLE: 2, Estado.NO_COMPROBADO: 1, Estado.CUMPLE: 0}
    peor: dict[str, tuple] = {}
    for r, nombre in zip(rs, nombres):
        for q in r.comprobaciones:
            v = (orden[q.estado], q.aprovechamiento or 0.0)
            if q.clave not in peor or v > peor[q.clave][0]:
                peor[q.clave] = (v, q.model_copy(update=dict(combinacion=f"{q.combinacion}; {nombre}" if q.combinacion else "")))
    base = max(rs, key=lambda r: len(r.armados))
    return base.model_copy(update=dict(comprobaciones=[q for _, q in peor.values()],
                                       avisos=list(dict.fromkeys(a for r in rs for a in r.avisos))))


def comprobar(c: Centradora, con_global: bool = True) -> ResultadoCentradora:
    """Comprueba la viga y las dos zapatas, y elige los armados que no se hayan dado."""
    mod = _Modelo(c)
    hs = [mod.rigida()]
    avisos = []
    for nombre, z in (("medianería", c.medianera), ("interior", c.interior)):
        avisos += [f"Pilar de {nombre}: {a}" for a in aviso_origen([a for a in z.acciones if a.tipo == "G"], solo_peso)]
    sin_E = [z.nombre for z in (c.medianera, c.interior) if estrato_en(z, z.D).E is None]
    if not sin_E:
        hs += [mod.elastica(1.0), mod.elastica(2.0)]
    comp, sup, inf, ce, M, V = _viga(c, mod, hs)
    comp.append(_levantamiento(c, hs[0], mod))
    datos = ("viga_rigidez", "Giro de la zapata de medianería", "Viga y terreno elásticos")
    if sin_E:
        comp.append(_sin(*datos, "Falta el módulo E del terreno de apoyo: no se sabe si la viga es bastante rígida para centrar la carga."))
    else:
        car = [f for _, f in mod.combinaciones()[1]]
        x = max(((abs(float(f @ h.M1)) / max(float(f @ h.R1), 1e-9)), h.nombre) for f in car for h in hs[1:])
        lim = c.lado(c.medianera) / 6
        comp.append(_comp(*datos, [(x[0] / lim, x[0], lim, x[1], "excentricidad que queda en la zapata, en ELS casi permanente; Rd = L/6, sin despegue")], "m"))
    r1 = _envolver([mod.equivalente(h, 1) for h in hs], [h.nombre for h in hs], con_global, [mod.partes(h, 1) for h in hs])
    r2 = _envolver([mod.equivalente(h, 2) for h in hs], [h.nombre for h in hs], con_global, [mod.partes(h, 2) for h in hs])
    avisos.append("La viga llega desde el borde de medianería hasta la cara exterior del pilar interior, y sus barras acaban en patilla.")
    if c.h >= 1.0:
        avisos.append("Viga de 1 m de canto o más: falta la armadura de piel (EN 1992-1-1 §7.3.3(3)).")
    if c.L - c.pilar(c.medianera) / 2 - c.pilar(c.interior) / 2 < 3 * c.h:
        avisos.append("Luz libre menor de 3 cantos: es viga de gran canto y pide bielas y tirantes (EN 1992-1-1 §5.3.1(3)).")
    return ResultadoCentradora(
        datos=c, comprobaciones=comp, superior=sup, inferior=inf, cercos=ce, medianera=r1, interior=r2,
        reacciones=[dict(accion=n, hipotesis=h.nombre, R1=float(h.R1[k]), M1=float(h.M1[k]), R2=float(h.R2[k]), M2=float(h.M2[k]))
                    for h in hs for k, n in enumerate(mod.nombres)],
        s=mod.s.tolist(), M=(M.min(axis=0).tolist(), M.max(axis=0).tolist()), V=(V.min(axis=0).tolist(), V.max(axis=0).tolist()), avisos=avisos)


def dimensionar(c: Centradora, lado_max: float = 6.0, h_max: float = 1.5, paso: float = 0.10) -> ResultadoCentradora:
    """Parte de las medidas dadas y agranda lo que falla. No reduce nada ni busca el óptimo.

    El pilar de medianería conserva su distancia al borde. Lanza ``ValueError`` si no encuentra solución.
    """
    for z in (c.medianera, c.interior):
        sin_numero_de_barras(z)
    c = c.model_copy(update=dict(superior=None, inferior=None, cercos=None))
    x = c.eje == "x"
    largo, ancho, exc = ("Lx", "Ly", "exc_x") if x else ("Ly", "Lx", "exc_y")
    borde = c.lado(c.medianera) / 2 - c.e
    del_terreno = ("excentricidad", "hundimiento", "hundimiento_profundo", "q_Rk", "q_adm", "deslizamiento", "asiento", "vuelco", "levantamiento", "vuelco_cte",
                   "deslizamiento_cte", "flotacion", "hundimiento_cte", "hundimiento_profundo_cte", "q_Rk_cte")

    def fallos(comps):
        return [q for q in comps if q.estado is Estado.NO_CUMPLE and q.clave != "global"]

    def mas(v):
        return round(v + paso, 3)

    for _ in range(150):
        r = comprobar(c, con_global=False)
        m, i, viga = c.medianera, c.interior, {}
        f1, f2, fv = fallos(r.medianera.comprobaciones), fallos(r.interior.comprobaciones), fallos(r.comprobaciones)
        if not (f1 or f2 or fv):
            r = comprobar(c)
            if any(q.clave == "global" and q.estado is Estado.NO_CUMPLE for q in r.medianera.comprobaciones + r.interior.comprobaciones):
                raise ValueError("cumple todo salvo la estabilidad global junto al talud: aleja las zapatas o baja el plano de apoyo")
            return r
        if any(q.clave in del_terreno for q in f1):                 # primero a lo ancho: alargarla aumenta la excentricidad
            if getattr(m, ancho) < 2 * getattr(m, largo):
                m = m.model_copy(update={ancho: mas(getattr(m, ancho))})
            else:
                L = mas(getattr(m, largo))
                m = m.model_copy(update={largo: L, exc: -c.sentido * (L / 2 - borde)})
        elif f1:
            m = m.model_copy(update=dict(h=round(m.h + 0.05, 3)))
        if any(q.clave in del_terreno for q in [*f2, *fv]):
            i = i.model_copy(update=dict(Lx=mas(i.Lx), Ly=mas(i.Ly)))
        elif f2:
            i = i.model_copy(update=dict(h=round(i.h + 0.05, 3)))
        fv = [q for q in fv if q.clave not in del_terreno]
        if fv and all(q.clave.startswith("viga_hueco") for q in fv) or fv and c.h >= 2.5 * c.b:
            viga["b"] = round(c.b + 0.05, 3)
        elif fv:
            viga["h"] = round(c.h + 0.05, 3)
        viga["h"] = max(viga.get("h", c.h), m.h, i.h)
        if max(m.Lx, m.Ly, i.Lx, i.Ly) > lado_max or viga["h"] > h_max:
            raise ValueError(f"no se llega a una solución con lados de hasta {lado_max:g} m y viga de hasta {h_max:g} m de canto "
                             f"(falla: {(f1 + f2 + fv)[0].nombre if f1 + f2 + fv else 'levantamiento'})")
        c = Centradora.model_validate(c.model_copy(update=dict(medianera=m, interior=i, **viga)).model_dump())
    raise ValueError("no se llega a una solución: acerca las medidas de partida")


__all__ = ["BarrasViga", "Centradora", "CercosViga", "ResultadoCentradora", "comprobar", "dimensionar", "rigideces"]
