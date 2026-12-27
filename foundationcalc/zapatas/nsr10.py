"""Comprobación y dimensionado de zapatas aisladas con la NSR-10 (Colombia).

Combinaciones: B.2.3 (esfuerzos de trabajo, para el suelo) y B.2.4 (resistencia, para el concreto), con el Decreto 092 de 2011.
Suelo: Título H, factores indirectos (H.4.7-1) y básicos (H.2.4-1). Concreto: Título C, capítulos C.7, C.9 a C.12, C.15, C.21 y C.22.

La capacidad portante usa la formulación del Anexo D de EN 1997-1, sin factores de profundidad: H.4.2.1 admite cualquier método de
plasticidad o de equilibrio límite documentado.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import product
from types import SimpleNamespace
from typing import Iterator, Optional

import numpy as np

from . import calculo as ec
from . import presiones as pr
from .calculo import _comp, _n, _ratio, _sin
from .combinaciones import COMPONENTES
from .modelo import Armado, Comprobacion, Estado
from .modelo_nsr10 import BARRAS, CUBIERTA, AccionNSR10, ArmadoNSR10, ResultadoNSR10, ZapataNSR10, area_barra

PHI_F, PHI_COMP, PHI_V, PHI_V_SISMO, PHI_APL, PHI_SIMPLE = 0.90, 0.65, 0.75, 0.60, 0.65, 0.60      # C.9.3.2, C.9.3.4 y C.9.3.5
SEPARACIONES = (300, 250, 225, 200, 175, 150, 125, 100)

# R: carga de cubierta, una sola de Lr, granizo o empozamiento. Las demás ecuaciones con menos sumandos salen al quitar los variables.
RESISTENCIA: tuple[dict[str, float], ...] = (
    {"D": 1.4},
    {"D": 1.2, "L": 1.6, "R": 0.5},
    {"D": 1.2, "R": 1.6, "L": 1.0},
    {"D": 1.2, "R": 1.6, "W": 0.5},
    {"D": 1.2, "W": 1.0, "L": 1.0, "R": 0.5},
    {"D": 1.2, "E": 1.0, "L": 1.0},
    {"D": 0.9, "W": 1.0},
    {"D": 0.9, "E": 1.0},
)
SERVICIO: tuple[dict[str, float], ...] = (
    {"D": 1.0, "L": 1.0},
    {"D": 1.0, "R": 1.0},
    {"D": 1.0, "L": 0.75, "R": 0.75},
    {"D": 1.0, "W": 1.0},
    {"D": 1.0, "E": 0.7},
    {"D": 1.0, "W": 0.75, "L": 0.75, "R": 0.75},
    {"D": 1.0, "E": 0.75 * 0.7, "L": 0.75, "R": 0.75},
    {"D": 0.6, "W": 1.0},
    {"D": 0.6, "E": 0.7},
)


# --------------------------------------------------------------- combinaciones
@dataclass(frozen=True)
class CombN:
    """Esfuerzos en la cara superior de la zapata, con el peso del pedestal ya en N. ``terminos``: cada acción, ya multiplicada."""

    nombre: str
    N: float
    Mx: float
    My: float
    Vx: float
    Vy: float
    g_peso: float
    sismo: bool
    terminos: tuple


def _vector(z: ZapataNSR10, a, f: float) -> tuple[float, ...]:
    """Esfuerzos multiplicados por ``f`` y llevados del pie de la columna a la cara superior de la zapata."""
    return tuple(f * v for v in (a.N, a.Mx + a.Vy * z.pedestal, a.My + a.Vx * z.pedestal, a.Vx, a.Vy))


def _juntar(z: ZapataNSR10, partes: list[tuple[str, tuple[float, ...]]], g: float, sismo: bool) -> CombN:
    pedestal = z.pilar_x * z.pilar_y * z.pedestal * z.gamma_hormigon
    todas = partes + ([("pedestal", (g * pedestal, 0.0, 0.0, 0.0, 0.0))] if pedestal else [])
    v = [sum(p[1][i] for p in todas) for i in range(5)]
    terminos = tuple(SimpleNamespace(nombre=n, **dict(zip(COMPONENTES, x))) for n, x in todas)
    return CombN(" + ".join(n for n, _ in partes), *v, g, sismo, terminos)


def _compatibles(acciones: list[AccionNSR10]) -> Iterator[list[AccionNSR10]]:
    """Todos los subconjuntos, también el vacío, sin dos acciones del mismo grupo."""
    grupos: dict[str, list[AccionNSR10]] = {}
    for a in acciones:
        grupos.setdefault(f"g:{a.grupo}" if a.grupo else f"a:{a.nombre}", []).append(a)
    for eleccion in product(*[[None, *g] for g in grupos.values()]):
        yield [a for a in eleccion if a is not None]


def _sismos(acciones: list[AccionNSR10]) -> list[list[tuple[float, AccionNSR10]]]:
    """Hipótesis sísmicas con signo: las completas, y 100 % en una dirección con 30 % en la otra (A.3.6.3)."""
    out = [[(s, a)] for a in acciones if not a.direccion for s in (1.0, -1.0)]
    ejes = {k: [a for a in acciones if a.direccion == k] for k in "xy"}
    for p, q in (("x", "y"), ("y", "x")):
        for a in ejes[p]:
            for s in (1.0, -1.0):
                if ejes[q]:
                    out += [[(s, a), (0.3 * t, b)] for b in ejes[q] for t in (1.0, -1.0)]
                else:
                    out.append([(s, a)])
    return out


def _expandir(z: ZapataNSR10, ecuaciones, servicio: bool) -> list[CombN]:
    de = {t: [a for a in z.acciones if a.tipo == t] for t in ("D", "L", *CUBIERTA, "W", "E")}
    vivas, vientos = list(_compatibles(de["L"])), [v for v in _compatibles(de["W"]) if v]
    cubiertas = [[], *(c for t in CUBIERTA for c in _compatibles(de[t]) if c)]
    sismos = _sismos(de["E"])
    out: dict[tuple, CombN] = {}
    for ecuacion in ecuaciones:
        g = ecuacion["D"]
        # W y E mandan en su ecuación: sin ellas ya la cubre otra, salvo el viento acompañante de la de cubierta
        opciones = {"L": vivas, "R": cubiertas, "W": vientos if ecuacion.get("W") != 0.5 else [[], *vientos], "E": sismos}
        claves = [k for k in ("L", "R", "W", "E") if k in ecuacion]
        for eleccion in product(*(opciones[k] for k in claves)):
            partes = [(g, a) for a in de["D"]]
            for k, cosas in zip(claves, eleccion):
                for x in cosas:
                    s, a = x if k == "E" else (1.0, x)
                    partes.append((ecuacion[k] * s * ((a.servicio or 1.0) if servicio and k == "W" else 1.0), a))
            clave = tuple(sorted((a.nombre, round(f, 9)) for f, a in partes))
            if clave not in out:
                out[clave] = _juntar(z, [(f"{_n(f)}·{a.nombre}", _vector(z, a, f)) for f, a in partes], g, "E" in ecuacion)
    return list(out.values())


def generar(z: ZapataNSR10) -> dict[str, list[CombN]]:
    """{"resistencia": B.2.4, "servicio": B.2.3}. Con agua bajo la base se añade 0,6·D sola, para el levantamiento."""
    if z.combinaciones:
        out: dict[str, list[CombN]] = {"resistencia": [], "servicio": []}
        for c in z.combinaciones:
            out[c.tipo].append(_juntar(z, [(c.nombre, _vector(z, c, 1.0))], c.factor_D, c.sismo))
        return out
    agua = ({"D": 0.6},) if ec.subpresion(z) > 0 else ()
    return {"resistencia": _expandir(z, RESISTENCIA, False), "servicio": _expandir(z, SERVICIO + agua, True)}


class _Base:
    """Resultante en el plano de apoyo. El agua levanta con coeficiente 1, también cuando el peso va reducido."""

    def __init__(self, z: ZapataNSR10, c: CombN):
        self.c = c
        self.V_total = c.N + c.g_peso * ec.peso(z)
        self.V = self.V_total - ec.subpresion(z) * z.Lx * z.Ly
        self.Mx, self.My = c.Mx + c.Vy * z.h + c.N * z.exc_y, c.My + c.Vx * z.h + c.N * z.exc_x
        self.H = math.hypot(c.Vx, c.Vy)
        self.ok = self.V > 0
        self.ex = self.My / self.V if self.ok else math.inf
        self.ey = self.Mx / self.V if self.ok else math.inf
        self.dentro = self.ok and abs(self.ex) < z.Lx / 2 and abs(self.ey) < z.Ly / 2


# ----------------------------------------------------------------------- suelo
def _vuelco(z: ZapataNSR10, res: list[_Base], ser: list[_Base]) -> Comprobacion:
    """FS·M_vuelco ≤ M_estabilizador, borde a borde y acción por acción: un levantamiento vuelca, no se resta del peso.

    Con la muerta reducida (0,6·D en servicio) y en resistencia (0,9·D), basta el equilibrio; con la muerta completa en servicio, FS.
    """
    datos = ("vuelco", "Volcamiento", "NSR-10 B.2.3.1 y B.2.4.2; FS, criterio propio")
    filas = []
    P, U = ec.peso(z), ec.subpresion(z) * z.Lx * z.Ly
    for eje, L in (("X", z.Lx), ("Y", z.Ly)):
        for s in (1, -1):
            for bases, servicio in ((res, False), (ser, True)):
                for b in bases:
                    fs = z.criterios.fs_vuelco if servicio and b.c.g_peso >= 1 else 1.0
                    ef = [ec._efecto(z, a, eje, s, None) for a in b.c.terminos]
                    d, e = U * L / 2 + sum(x for x, _ in ef), b.c.g_peso * P * L / 2 + sum(y for _, y in ef)
                    filas.append((_ratio(fs * d, e), d, e / fs, b.c.nombre, f"borde {'+' if s > 0 else '-'}{eje}, FS exigido {_n(fs)}"))
    r = _comp(*datos, filas, "kN·m")
    if z.combinaciones and r.estado is Estado.CUMPLE and any(b.H > 1e-9 or b.c.N < 0 or abs(b.Mx) + abs(b.My) > 1e-9 for b in res + ser):
        falta = [t for t, bases in (("servicio con 0,6·D (B.2.3.1)", ser), ("resistencia con 0,9·D (B.2.4.2)", res)) if not any(b.c.g_peso < 1 for b in bases)]
        if falta:
            return _sin(*datos, f"Entre las combinaciones importadas no hay ninguna de {' ni de '.join(falta)}.")
    return r


def _factor(z: ZapataNSR10, b: _Base) -> float:
    return z.criterios.fs_capacidad_sismo if b.c.sismo else z.criterios.fs_capacidad


def _reducido(z: ZapataNSR10, e, b: _Base, drenado: bool):
    """El estrato con la resistencia dividida por el factor de seguridad básico (H.2.4)."""
    c = z.criterios
    if not drenado:
        return e.model_copy(update=dict(cu=e.cu / c.fsb_nd))
    f = c.fsb_sismo if b.c.sismo else c.fsb
    return e.model_copy(update=dict(c=e.c / f, phi=math.degrees(math.atan(math.tan(math.radians(e.phi)) / f))))


def _capacidad(z: ZapataNSR10, ser: list[_Base]) -> list[Comprobacion]:
    out = []
    datos = {"fs": ("hundimiento", "Capacidad portante, FS indirecto", "NSR-10 H.4.7.1, Tabla H.4.7-1"),
             "fsb": ("hundimiento_fsb", "Capacidad portante, FS básico", "NSR-10 H.2.4.4, Tabla H.2.4-1")}
    zona = ec.estratos_influencia(z)
    sin_datos = [e.nombre for e in zona if e.phi is None and e.cu is None]
    solo_cu = [e.nombre for e in zona if e.phi is None and e.cu is not None] if z.sismica else []
    filas: dict[str, list] = {"fs": [], "fsb": []}
    for b in ser:
        if not b.dentro:
            for f in filas.values():
                f.append((math.inf, b.V, 0.0, b.c.nombre, "la resultante cae fuera de la zapata o hay levantamiento"))
            continue
        for e in zona:
            for dren in (True, False):
                if (e.phi if dren else e.cu) is None or (b.c.sismo and not dren):       # H.2.4-1: no drenado con sismo, no se permite
                    continue
                r = ec.hundimiento(z, b, e, dren)
                red = ec.hundimiento(z, b, _reducido(z, e, b, dren), dren)
                que = f"{e.nombre}, {'drenado' if dren else 'no drenado'}; B'×L' = {_n(r['B'])}×{_n(r['L'])} m"
                V, fs = r.get("V", b.V), _factor(z, b)
                filas["fs"].append((_ratio(V * fs, r["R"]), V, r["R"] / fs, b.c.nombre, f"{que}; FS = {_n(fs)}"))
                fsb = (z.criterios.fsb_sismo if b.c.sismo else z.criterios.fsb) if dren else z.criterios.fsb_nd
                filas["fsb"].append((_ratio(V, red["R"]), V, red["R"], b.c.nombre, f"{que}; resistencia del suelo dividida por {_n(fsb)}"))
    motivo = ""
    if z.q_adm is None and sin_datos:
        motivo = f"Falta φ' o su en: {', '.join(sin_datos)}. Tampoco hay capacidad admisible del estudio."
    elif z.q_adm is None and solo_cu:
        motivo = f"Con sismo no se permite el análisis no drenado (Tabla H.2.4-1) y falta φ' en: {', '.join(solo_cu)}."
    for k, f in filas.items():
        c = _comp(*datos[k], f, "kN") if f else None
        if motivo and not (c and c.estado is Estado.NO_CUMPLE):
            out.append(_sin(*datos[k], motivo))
        elif c:
            out.append(c)
    profundas, sin = [], []
    for sismo in (False, True):
        grupo = [b for b in ser if b.c.sismo is sismo]
        if grupo:
            fs = _factor(z, grupo[0])
            f, s = ec._profundos(z, grupo, gamma_R=fs, no_drenado=not sismo)
            profundas += [(*x[:4], f"{x[4]}; FS = {_n(fs)}") for x in f]
            sin += [x for x in s if x not in sin]
    dp = ("hundimiento_profundo", "Capacidad portante de estratos profundos", "NSR-10 H.4.2.1(b), zapata equivalente")
    c = _comp(*dp, profundas, "kPa") if profundas else None
    if sin and z.q_adm is None and not (c and c.estado is Estado.NO_CUMPLE):
        out.append(_sin(*dp, f"Falta φ' o su en: {', '.join(sin)}. Le llega más del 20 % de su esfuerzo efectivo."))
    elif c:
        out.append(c)
    return out


def _presion_maxima(z: ZapataNSR10, b: _Base) -> float:
    """Presión máxima total (kPa), con distribución lineal sin tracciones y con el agua."""
    if not b.dentro:
        return math.inf
    try:
        return pr.resolver(b.V, b.ex, b.ey, z.Lx, z.Ly).q_max + ec.subpresion(z)
    except ValueError:
        return math.inf


def _admisible(z: ZapataNSR10, ser: list[_Base], rapido: bool) -> list[Comprobacion]:
    if z.q_adm is None:
        return []
    filas = []
    for b in ser:
        lim = (z.q_adm_sismo or z.q_adm) if b.c.sismo else z.q_adm
        # V/A' nunca supera la presión máxima: si ya falla, no hace falta resolver el contacto
        media = b.V / math.prod(pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)) if b.dentro else math.inf
        q = media if rapido and media > lim else _presion_maxima(z, b)
        filas.append((q / lim, q, lim, b.c.nombre, "presión máxima bruta, cargas de servicio" + (", con sismo" if b.c.sismo else "")))
    return [_comp("q_adm", "Capacidad admisible del estudio", "NSR-10 H.4.2.3 y C.15.2.2", filas, "kPa")]


def _deslizamiento(z: ZapataNSR10, ser: list[_Base]) -> Comprobacion:
    datos = ("deslizamiento", "Deslizamiento", "NSR-10 B.2.3.1; FS, criterio propio (Tablas H.6.9-1 y H.2.4-1)")
    if max(b.H for b in ser) < 1e-9:
        return Comprobacion(clave=datos[0], nombre=datos[1], norma=datos[2], estado=Estado.CUMPLE, Ed=0.0, unidad="kN", aprovechamiento=0.0,
                            detalle="Sin fuerza horizontal.")
    e, c = ec.estrato_en(z, z.D), z.criterios
    if z.mu is None and e.phi is None and e.phi_cv is None and (e.cu is None or z.sismica):
        return _sin(*datos, f"Falta el coeficiente de fricción o φ' en «{e.nombre}»" + (": con sismo no vale su (Tabla H.2.4-1)." if e.cu else "."))
    if z.mu is not None:
        mu, origen = z.mu, "del estudio"
    elif e.phi or e.phi_cv:
        mu = math.tan(math.radians(ec.phi_base(e) * (1.0 if z.hormigonada_in_situ else 2 / 3)))
        origen = "tan φ'cv" if e.phi_cv else "tan(3/4·φ')"
    else:
        mu, origen = None, ""
    filas = []
    for b in ser:
        if b.H <= 1e-9:
            continue
        if not b.dentro:
            filas.append((math.inf, b.H, 0.0, b.c.nombre, "sin contacto suficiente"))
            continue
        fs = c.fs_deslizamiento_sismo if b.c.sismo else c.fs_deslizamiento
        if mu is not None:
            f = 1.0 if b.c.g_peso < 1 else fs           # con 0,6·D el margen ya está en la carga
            filas.append((_ratio(b.H * f, mu * b.V), b.H, mu * b.V / f, b.c.nombre, f"μ = {_n(mu)}, {origen}; FS exigido {_n(f)}; sin pasivo"))
        if e.cu is not None and not b.c.sismo:
            lx, ly = pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)
            f = max(fs, c.fsb_nd)
            R = min(lx * ly * e.cu, 0.4 * b.V)
            filas.append((_ratio(b.H * f, R), b.H, R / f, b.c.nombre, f"no drenado, su·A' con el límite 0,4·V; FS exigido {_n(f)}"))
    return _comp(*datos, filas, "kN")


def _asentamiento(z: ZapataNSR10, ser: list[_Base]) -> Comprobacion:
    datos = ("asiento", "Asentamiento", "NSR-10 H.4.8 y H.4.9")
    if z.q_adm is not None and z.q_adm_incluye_asentamiento:
        return Comprobacion(clave=datos[0], nombre=datos[1], norma="NSR-10 H.4.2.3", estado=Estado.CUMPLE,
                            detalle="No se calcula: la capacidad admisible del estudio ya está limitada por asentamientos, según el dato dado.")
    c = ec._asiento(z, [b for b in ser if not b.c.sismo] or ser)
    return c.model_copy(update=dict(nombre=datos[1], norma=datos[2], detalle=c.detalle + (
        "" if c.estado is Estado.NO_COMPROBADO else "; límite, criterio propio: los diferenciales de H.4.9.3 dependen de las zapatas vecinas")))


def _sismo(z: ZapataNSR10) -> list[Comprobacion]:
    if not z.sismica:
        return [_sin("sismo", "Combinaciones con sismo", "NSR-10 A.1.3.5 y A.3.7.2", "No se han dado fuerzas sísmicas (tipo E), y la norma las pide en todas las "
                     "zonas de amenaza. Si son nulas, dalas con valor cero.")]
    out = []
    if z.combinaciones:                             # solo con las sísmicas se perderían los factores de la carga normal (Tablas H.2.4-1 y H.4.7-1)
        falta = [n for n, t, g in (("servicio, D completa (B.2.3.1)", "servicio", 1.0), ("resistencia, 1,2·D o más (B.2.4.2)", "resistencia", 1.2))
                 if not any(c.tipo == t and not c.sismo and c.factor_D >= g for c in z.combinaciones)]
        if falta:
            out.append(_sin("combinaciones_gravedad", "Combinaciones sin sismo", "NSR-10 B.2.3.1 y B.2.4.2", f"Entre las importadas no hay ninguna sin sismo de {' ni de '.join(falta)}."))
    if not z.licuefaccion_descartada:
        out.append(_sin("licuefaccion", "Licuación", "NSR-10 H.4.2.1 y H.7", "No consta que el estudio geotécnico la haya descartado."))
    if z.disipacion is None:
        out.append(_sin("disipacion", "Requisitos sísmicos del concreto", "NSR-10 C.21 y C.9.3.4", "Falta la capacidad de disipación de energía: DMI, DMO o DES."))
    elif z.disipacion != "DMI":
        out.append(_comp("fc_sismo", "f'c mínimo con sismo", "NSR-10 C.21.1.4.2", [(21 / z.fc, 21.0, z.fc, "", f"estructura {z.disipacion}")], "MPa"))
    return out


def _suelo(z: ZapataNSR10, res: list[_Base], ser: list[_Base], rapido: bool = False) -> list[Comprobacion]:
    return [_vuelco(z, res, ser), *_capacidad(z, ser), *_admisible(z, ser, rapido), _deslizamiento(z, ser), _asentamiento(z, ser), *_sismo(z)]


# -------------------------------------------------------------------- concreto
def beta1(fc: float) -> float:
    """C.10.2.7.3."""
    return min(0.85, max(0.65, 0.85 - 0.05 * (fc - 28) / 7))


def cuantia_minima(fy: float) -> float:
    """Sobre el área bruta, C.7.12.2.1."""
    return 0.0020 if fy < 420 else max(0.0018 * 420 / fy, 0.0014)


def cortante_dos_direcciones(fc: float, b0: float, d: float, beta: float, alfa: float = 40.0) -> float:
    """vc de C.11.11.2.1 (MPa), el menor de los tres. ``b0`` y ``d`` en la misma unidad; ``beta``: lado largo / lado corto de la columna."""
    r = min(math.sqrt(fc), 8.3)
    return min(0.17 * (1 + 2 / beta), 0.083 * (alfa * d / b0 + 2), 0.33) * r


def longitud_desarrollo(db: float, fc: float, fy: float, cb: float, psi_t: float = 1.0) -> float:
    """C.12.2.3 sin refuerzo transversal, barra sin epóxico y concreto de peso normal (mm). Sin el mínimo de 300 mm ni la reducción de C.12.2.5."""
    return fy / (1.1 * min(math.sqrt(fc), 8.3)) * psi_t * (0.8 if db < 20 else 1.0) / min(cb / db, 2.5) * db


def longitud_gancho(db: float, fc: float, fy: float, recubrimiento: float) -> float:
    """C.12.5.2 y C.12.5.3(a), en mm."""
    f = 0.7 if recubrimiento >= 65 and db <= 36 else 1.0
    return max(0.24 * fy / min(math.sqrt(fc), 8.3) * db * f, 8 * db, 150.0)


def _phi_v(z: ZapataNSR10, b: _Base) -> float:
    """C.9.3.4(a), en una y en dos direcciones (el texto no distingue), sin comparar con el cortante de la rótula: del lado de la seguridad."""
    return PHI_V_SISMO if b.c.sismo and z.disipacion != "DMI" else PHI_V


class _Eje:
    """Solicitaciones envolventes y refuerzo en una dirección. Sección crítica en la cara de la columna o pedestal (C.15.4.2)."""

    def __init__(self, z: ZapataNSR10, eje: str):
        self.z, self.eje = z, eje
        self.L, self.ancho, self.c = (z.Lx, z.Ly, z.pilar_x) if eje == "x" else (z.Ly, z.Lx, z.pilar_y)
        self.exc = z.exc_x if eje == "x" else z.exc_y
        self.xs = {s: s * self.exc + self.c / 2 for s in (1, -1)}
        self.M_s = {1: 0.0, -1: 0.0}
        self.M = self.M_neg = 0.0
        self.comb = self.comb_neg = ""
        self.exterior: dict[bool, Optional[float]] = {False: None, True: None}      # solo en Y: barra de la capa exterior, abajo y arriba (superior)
        # C.15.4.4.2: con separación uniforme, la banda central recibe As/β; tiene que llegar a γs = 2/(β + 1) del total
        beta = self.ancho / self.L
        self.banda = 2 * beta / (beta + 1) if beta > 1 else 1.0

    def flexion(self, b: _Base, plano: pr.Plano, w: float) -> None:
        for s in (1, -1):
            _, m = pr.vuelo(plano, w, self.eje, s, self.xs[s], self.xs[s])
            self.M_s[s] = max(self.M_s[s], m)
            if m > self.M:
                self.M, self.comb = m, b.c.nombre
            if -m > self.M_neg:
                self.M_neg, self.comb_neg = -m, b.c.nombre

    def cortante(self, plano: pr.Plano, w: float, d: float, signo: float = 1.0) -> float:
        return max(0.0, *(signo * pr.vuelo(plano, w, self.eje, s, x + d, x + d)[0] for s, x in self.xs.items()))

    def d(self, db: float, superior: bool = False) -> float:
        """Altura útil (m): las barras paralelas a X van en la capa exterior."""
        otra = 0.0 if self.eje == "x" else self.exterior[superior] or db
        return self.z.h - (self.z.recubrimiento + otra + db / 2) / 1000

    def as_min(self) -> float:
        return cuantia_minima(self.z.fy) * self.ancho * self.z.h * 1e6

    def barras(self, a: Armado) -> tuple[int, float]:
        n = a.n or math.ceil((self.ancho * 1e3 - 2 * self.z.recubrimiento - a.diametro) / a.separacion - 1e-9) + 1
        return n, n * area_barra(a.diametro)

    def as_flexion(self, M: float, d: float) -> float:
        """mm² con φ = 0,90. Infinito si la sección no quedaría controlada por tracción (C.10.3.4)."""
        z, dm, b = self.z, d * 1e3, self.ancho * 1e3
        k = dm ** 2 - 2 * M * 1e6 / (PHI_F * 0.85 * z.fc * b)
        a = dm - math.sqrt(k) if k >= 0 else math.inf
        return 0.85 * z.fc * b * a / z.fy if a <= beta1(z.fc) * 0.375 * dm else math.inf

    def resistente(self, As: float, d: float) -> tuple[float, float]:
        """(φ·Mn en kN·m, εt)."""
        z, dm = self.z, d * 1e3
        a = As * z.fy / (0.85 * z.fc * self.ancho * 1e3)
        eps = 0.003 * (dm * beta1(z.fc) / a - 1)
        ey = max(0.002, z.fy / 2e5)
        phi = min(PHI_F, max(PHI_COMP, PHI_COMP + (PHI_F - PHI_COMP) * (eps - ey) / (0.005 - ey)))
        return phi * As * z.fy * (dm - a / 2) / 1e6, eps

    def v_n(self, d: float) -> float:
        """Vc nominal en una dirección, ecuación C.11-3 (kN)."""
        return 0.17 * min(math.sqrt(self.z.fc), 8.3) * self.ancho * d * 1e3

    def desarrollo(self, a: Armado, superior: bool = False) -> tuple[float, float, float, bool]:
        """(aprovechamiento, necesaria, disponible, con gancho) en mm, desde la cara de la columna (C.15.6.3)."""
        z = self.z
        _, As = self.barras(a)
        d = self.d(a.diametro, superior)
        cb = min(z.recubrimiento + a.diametro / 2, a.separacion / 2)
        psi_t = 1.3 if superior and z.h * 1e3 - z.recubrimiento - a.diametro > 300 else 1.0
        ld0 = longitud_desarrollo(a.diametro, z.fc, z.fy, cb, psi_t)
        ldh = longitud_gancho(a.diametro, z.fc, z.fy, z.recubrimiento)
        cabe = z.h * 1e3 - 2 * z.recubrimiento >= 16 * a.diametro            # doblez y extensión de 12·db
        reduce = not superior and not (z.sismica and z.disipacion != "DMI")     # C.12.2.5 no vale donde se pide desarrollar fy (C.21)
        recta = gancho = (0.0, 0.0, 1.0)
        for lado in (1, -1):
            largo = (self.L / 2 - self.xs[lado]) * 1e3 - z.recubrimiento
            M = self.M_neg if superior else self.M_s[lado]
            if M <= 0:
                continue
            f = min(max(self.as_flexion(M, d) * self.banda, self.as_min()) / As, 1.0) if reduce else 1.0
            for disp in {largo, (self.L / 2 + self.xs[lado]) * 1e3 - z.recubrimiento}:      # a los dos lados de la sección
                ld = max(ld0 * f, 300.0)
                recta = max(recta, (_ratio(ld, disp), ld, disp))
                gancho = max(gancho, (_ratio(ldh, disp) if cabe else math.inf, ldh, disp))
        return (*recta, False) if recta[0] <= 1 or gancho[0] > 1 else (*gancho, True)

    def _elegir(self, M: float, superior: bool) -> Armado:
        smax = min(3000 * self.z.h, 450)
        mejor, valor = None, math.inf
        for num in range(4, 9):
            db = BARRAS[num][0]
            nec = max(self.as_flexion(M, self.d(db, superior)) * (1.0 if superior else self.banda), self.as_min())
            for s in SEPARACIONES:
                a = Armado(diametro=db, separacion=s)
                _, As = self.barras(a)
                if s <= smax and nec <= As < valor - 1e-6 and self.desarrollo(a, superior)[0] <= 1:
                    mejor, valor = a, As
        return mejor or Armado(diametro=BARRAS[8][0], separacion=SEPARACIONES[-1])

    def elegir(self) -> Armado:
        return self._elegir(self.M, False)

    def simple(self) -> float:
        """φ·Mn sin refuerzo arriba (kN·m), C.22-2, con 50 mm menos de espesor (C.22.4.8)."""
        return PHI_SIMPLE * 0.42 * min(math.sqrt(self.z.fc), 8.3) * self.ancho * (self.z.h - 0.05) ** 2 / 6 * 1e3

    def calculado(self, a: Armado, cara: str, nec: float, gancho: bool = False) -> ArmadoNSR10:
        n, As = self.barras(a)
        return ArmadoNSR10(direccion=self.eje.upper(), cara=cara, diametro=a.diametro, separacion=a.separacion, n_barras=n, As=As,
                           As_nec=nec if math.isfinite(nec) else self.as_min(), d=self.d(a.diametro, cara == "superior"), patilla=gancho)


def _separacion(clave: str, nombre: str, a: Armado, h: float) -> Comprobacion:
    smax, libre, minimo = min(3000 * h, 450.0), a.separacion - a.diametro, max(a.diametro, 25.0)
    return _comp(clave, nombre, "NSR-10 C.10.5.4 y C.7.6.1",
                 [(a.separacion / smax, a.separacion, smax, "", "separación máxima, 3h y 450 mm"),
                  (minimo / libre if libre > 0 else math.inf, minimo, libre, "", "Ed = espacio libre mínimo, db y 25 mm; Rd = el que hay")], "mm")


def _constructivas(z: ZapataNSR10, ejes, puestos: list[Armado]) -> list[Comprobacion]:
    db = max(a.diametro for a in puestos)
    rec = 75.0 if z.contra_suelo else (40.0 if db < 17 else 50.0)
    d = min(e.d(a.diametro) - a.diametro / 2000 for e, a in zip(ejes, puestos)) * 1e3
    return [_comp("recubrimiento", "Recubrimiento", "NSR-10 C.7.7.1", [(rec / z.recubrimiento, rec, z.recubrimiento, "", (
                "vaciada contra el suelo" if z.contra_suelo else "sobre concreto de limpieza, expuesto al suelo") + "; Ed = mínimo, Rd = el dado")], "mm"),
            _comp("altura", "Altura sobre el refuerzo inferior", "NSR-10 C.15.7", [(150 / d if d > 0 else math.inf, 150.0, d, "", "Ed = mínima, Rd = la que hay")], "mm")]


def _interior(plano: pr.Plano, w: float, x0: float, y0: float, bx: float, by: float) -> float:
    """Reacción neta del suelo (kN) dentro del rectángulo centrado en (x0, y0). Nunca resta."""
    t = (np.arange(12) + 0.5) / 12 - 0.5
    X, Y = np.meshgrid(x0 + t * bx, y0 + t * by)
    return max(float(np.mean(np.maximum(plano.a + plano.b * X + plano.c * Y, 0.0)) - w), 0.0) * bx * by


def _punzonamiento(z: ZapataNSR10, planos, d: float, signo: float) -> Optional[Comprobacion]:
    """C.11.11: perímetro cerrado a d/2 y parte del momento por excentricidad del cortante (C.11.11.7)."""
    sube = " hacia arriba" if signo < 0 else ""
    datos = ("punzonamiento" + ("_sup" if signo < 0 else ""), "Cortante en dos direcciones" + sube, "NSR-10 C.11.11.2.1 y C.11.11.7")
    casos = [t for t in planos if signo * t[0].c.N > 0]
    if not casos:
        return None
    bx, by = z.pilar_x + d, z.pilar_y + d
    libre = {"X": z.Lx / 2 - abs(z.exc_x) - z.pilar_x / 2, "Y": z.Ly / 2 - abs(z.exc_y) - z.pilar_y / 2}
    centrada = not (z.exc_x or z.exc_y)
    if min(libre.values()) <= d / 2:
        if centrada:
            return Comprobacion(clave=datos[0], nombre=datos[1], norma=datos[2], estado=Estado.CUMPLE, aprovechamiento=0.0,
                                detalle="El perímetro a d/2 sale de la zapata: manda el cortante en una dirección.")
        return _sin(*datos, "Columna de borde o de esquina: el perímetro a d/2 sale de la zapata y ese caso no está preparado.")
    b0 = 2 * (bx + by)
    beta = max(z.pilar_x, z.pilar_y) / min(z.pilar_x, z.pilar_y)
    vc = cortante_dos_direcciones(z.fc, b0, d, beta) * 1e3
    filas = []
    for b, plano, w in casos:
        Vu = signo * b.c.N - (_interior(plano, w, z.exc_x, z.exc_y, bx, by) if signo > 0 else 0.0)
        v = max(Vu, 0.0) / (b0 * d)
        for M, V, b1, b2 in ((b.c.My, b.c.Vx, bx, by), (b.c.Mx, b.c.Vy, by, bx)):
            Mu = max(abs(M), abs(M + V * z.h))
            gv = 1 - 1 / (1 + 2 / 3 * math.sqrt(b1 / b2))
            J = d * b1 ** 3 / 6 + b1 * d ** 3 / 6 + d * b2 * b1 ** 2 / 2
            v += gv * Mu * b1 / 2 / J
        phi = _phi_v(z, b)
        filas.append((v / (phi * vc), v, phi * vc, b.c.nombre, f"b0 = {_n(b0)} m, d = {_n(d, 3)} m, Vu = {_n(Vu, 1)} kN; φ = {_n(phi)}"))
    r = _comp(*datos, filas, "kPa")
    if not centrada and r.estado is Estado.CUMPLE:
        for eje, propio, otro in (("X", bx, by), ("Y", by, bx)):
            if 2 * (libre[eje] + propio - d / 2) + otro < b0:
                return _sin(*datos, f"Cumple con el perímetro cerrado ({_n(r.aprovechamiento)}), pero el abierto hacia el borde en {eje} es más corto y ese "
                                    "caso no está preparado.")
    return r


def _aplastamiento(z: ZapataNSR10, res: list[_Base]) -> list[Comprobacion]:
    """Aplastamiento en las dos caras de la unión, C.10.14 y C.15.8.1.1. Lo que exceda la de la columna va por el refuerzo (C.15.8.1.2)."""
    lados = ((z.pilar_x, z.Lx - 2 * abs(z.exc_x)), (z.pilar_y, z.Ly - 2 * abs(z.exc_y)))
    k = min(2.0, *((min(L, c + 4 * z.h)) / c for c, L in lados))              # √(A2/A1), con pendiente 1:2 dentro de la zapata
    R = PHI_APL * 0.85 * z.fc * z.pilar_x * z.pilar_y * k * 1e3
    b = max(res, key=lambda b: b.c.N)
    if b.c.N <= 0:
        return []
    fc = z.fc_columna or (21.0 if z.sismica and z.disipacion != "DMI" else 17.0)
    origen = "f'c de la columna" if z.fc_columna else "f'c de la columna sin dar: el mínimo de la norma"
    Rc = PHI_APL * 0.85 * fc * z.pilar_x * z.pilar_y * 1e3
    datos = ("aplastamiento_columna", "Aplastamiento en la base de la columna", "NSR-10 C.10.14.1 y C.15.8.1.1")
    if b.c.N > Rc:
        columna = _sin(*datos, f"Nu = {_n(b.c.N, 0)} kN y el concreto resiste {_n(Rc, 0)} kN ({origen}, {_n(fc, 0)} MPa): el refuerzo o los pasadores tienen que pasar "
                               f"{_n(b.c.N - Rc, 0)} kN (C.15.8.1.2) y no se comprueban." + ("" if z.fc_columna else " Da «fc_columna»."))
    else:
        columna = _comp(*datos, [(b.c.N / Rc, b.c.N, Rc, b.c.nombre, f"solo el axial; {origen}, {_n(fc, 0)} MPa")], "kN")
    return [_comp("aplastamiento", "Aplastamiento de la zapata bajo la columna", "NSR-10 C.10.14.1 y C.15.8.1.1",
                  [(b.c.N / R, b.c.N, R, b.c.nombre, f"√(A2/A1) = {_n(k)}; solo el axial y con el f'c de la zapata")], "kN"), columna]


def _concreto(z: ZapataNSR10, res: list[_Base]) -> tuple[list[Comprobacion], list[ArmadoNSR10], list[str]]:
    def nada(motivo):
        return [_sin(k, n, "NSR-10 Título C", motivo) for k, n in (("flexion", "Flexión"), ("cortante", "Cortante"), ("punzonamiento", "Cortante en dos direcciones"))], [], []

    malo = next((b for b in res if not b.dentro), None)
    if malo:
        return nada(f"No hay equilibrio de presiones con «{malo.c.nombre}»; antes hay que cambiar la planta.")
    A = z.Lx * z.Ly
    try:
        planos = [(b, pr.resolver(b.V, b.ex, b.ey, z.Lx, z.Ly), b.c.g_peso * ec.peso(z) / A - ec.subpresion(z)) for b in res]
    except ValueError as err:
        return nada(str(err))
    comp: list[Comprobacion] = []
    armados: list[ArmadoNSR10] = []
    avisos: list[str] = []
    ejes, puestos, superior = (_Eje(z, "x"), _Eje(z, "y")), [], {}
    traccion = any(b.c.N < 0 for b in res)
    arranque_sismico = any(b.c.N < 0 and b.c.sismo for b in res) and z.disipacion != "DMI"

    for eje in ejes:
        k, E = eje.eje, eje.eje.upper()
        for t in planos:
            eje.flexion(*t)
        dado = z.armado_x if k == "x" else z.armado_y
        a = dado or eje.elegir()
        puestos.append(a)
        ejes[1].exterior[False] = puestos[0].diametro
        d, minimo = eje.d(a.diametro), eje.as_min()
        nec = eje.as_flexion(eje.M, d) * eje.banda
        u, l_nec, l_disp, gancho = eje.desarrollo(a)
        arm = eje.calculado(a, "inferior", max(nec, minimo), gancho)
        armados.append(arm)
        MR, eps = eje.resistente(arm.As, d)
        banda = f"; momento × {_n(eje.banda)} por la banda central (C.15.4.4.2)" if eje.banda > 1 else ""
        comp.append(_comp(f"flexion_{k}", f"Flexión, barras según {E}", "NSR-10 C.10.2, C.9.3.2 y C.15.4",
                          [(_ratio(eje.M * eje.banda, MR), eje.M * eje.banda, MR, eje.comb, arm.texto + banda)], "kN·m"))
        if eps < 0.005:
            comp.append(_comp(f"ductilidad_{k}", f"Deformación del acero según {E}", "NSR-10 C.10.3.5",
                              [(0.004 / eps if eps > 0 else math.inf, 4.0, eps * 1e3, "", "Ed = mínima, Rd = εt")], "‰"))
        comp.append(_comp(f"cuantia_{k}", f"Refuerzo mínimo según {E}", "NSR-10 C.10.5.4 y C.7.12.2.1",
                          [(minimo / arm.As, minimo / 100, arm.As / 100, "", f"sobre el área bruta; Ed = mínimo, Rd = dispuesto; {arm.texto}")], "cm²"))
        if dado:
            comp.append(_separacion(f"separacion_{k}", f"Separación de barras según {E}", a, z.h))
            if a.n and (borde := (eje.ancho * 1e3 - (a.n - 1) * a.separacion) / 2) > (lim := min(3000 * z.h, 450.0) / 2):
                comp.append(_comp(f"borde_{k}", f"Barras hasta el borde según {E}", "Criterio propio",
                                  [(borde / lim, borde, lim, "", "con las n barras centradas; Rd = media separación máxima")], "mm"))
        filas = []
        for b, plano, w in planos:
            V, R = eje.cortante(plano, w, d), _phi_v(z, b) * eje.v_n(d)
            filas.append((V / R, V, R, b.c.nombre, f"a d de la cara; φ = {_n(_phi_v(z, b))}"))
        comp.append(_comp(f"cortante_{k}", f"Cortante en una dirección según {E}", "NSR-10 C.11.11.1.1 y C.11.2.1.1", filas, "kN"))
        comp.append(_comp(f"anclaje_{k}", f"Longitud de desarrollo según {E}", "NSR-10 C.15.6, C.12.2.3 y C.12.5",
                          [(u, l_nec, l_disp, eje.comb, "con gancho estándar" if gancho else "barra recta")], "mm"))

        # Cara superior
        puesta = z.armado_sup_x if k == "x" else z.armado_sup_y
        pide = eje.M_neg > eje.simple() or (arranque_sismico and eje.M_neg > 0)
        a_sup = puesta or (eje._elegir(eje.M_neg, True) if pide else None)
        if pide and not puesta and dado:            # la zapata ya está armada: no se da por puesta
            comp.append(_sin(f"flexion_sup_{k}", f"Flexión, cara superior según {E}", "NSR-10 C.22.5.1 y C.21.12.2.4",
                             f"Hace falta refuerzo superior (M = {_n(eje.M_neg, 1)} kN·m) y no se ha dado el que hay."))
            a_sup = None
        sup = None
        if a_sup:
            if k == "x":
                ejes[1].exterior[True] = a_sup.diametro
            ds = eje.d(a_sup.diametro, True)
            nec = eje.as_flexion(eje.M_neg, ds)
            u, l_nec, l_disp, gancho = eje.desarrollo(a_sup, True)
            sup = superior[k] = eje.calculado(a_sup, "superior", max(nec, minimo) if pide else nec, gancho)
            armados.append(sup)
            MR, _ = eje.resistente(sup.As, ds)
            comp.append(_comp(f"flexion_sup_{k}", f"Flexión, cara superior según {E}", "NSR-10 C.10.2 y C.9.3.2",
                              [(_ratio(eje.M_neg, MR), eje.M_neg, MR, eje.comb_neg, sup.texto)], "kN·m"))
            if pide:
                comp.append(_comp(f"cuantia_sup_{k}", f"Refuerzo mínimo, cara superior según {E}", "NSR-10 C.10.5.4 y C.21.12.2.4",
                                  [(minimo / sup.As, minimo / 100, sup.As / 100, "", f"Ed = mínimo, Rd = dispuesto; {sup.texto}")], "cm²"))
                comp.append(_comp(f"anclaje_sup_{k}", f"Longitud de desarrollo, cara superior según {E}", "NSR-10 C.12.2.3 y C.12.5",
                                  [(u, l_nec, l_disp, eje.comb_neg, "con gancho estándar" if gancho else "barra recta")], "mm"))
            if puesta:
                comp.append(_separacion(f"separacion_sup_{k}", f"Separación de barras, cara superior según {E}", puesta, z.h))
            else:
                avisos.append(f"Tracción en la cara superior según {E}: hace falta {sup.texto} arriba (M = {_n(eje.M_neg, 1)} kN·m).")
        elif eje.M_neg > 0 and not pide:
            comp.append(_comp(f"flexion_sup_{k}", f"Flexión, cara superior según {E}", "NSR-10 C.22.5.1, concreto simple",
                              [(eje.M_neg / eje.simple(), eje.M_neg, eje.simple(), eje.comb_neg, "sin refuerzo arriba; φ = 0,60 y 50 mm menos de espesor")], "kN·m"))
        filas = []
        for b, plano, w in planos:
            if (V := eje.cortante(plano, w, 0.0, -1.0)) > 0:                 # no hay compresión del apoyo: en la cara (C.11.1.3)
                R = _phi_v(z, b) * eje.v_n(sup.d) if sup else PHI_SIMPLE * 0.11 * min(math.sqrt(z.fc), 8.3) * eje.ancho * (z.h - 0.05) * 1e3
                filas.append((V / R, V, R, b.c.nombre, "hacia abajo, en la cara de la columna" + ("" if sup else "; concreto simple, C.22.5.4")))
        if filas:
            comp.append(_comp(f"cortante_sup_{k}", f"Cortante del voladizo levantado según {E}", "NSR-10 C.11.2.1.1 y C.11.1.3", filas, "kN"))

    dm = sum(e.d(a.diametro) for e, a in zip(ejes, puestos)) / 2
    comp += [c for c in (_punzonamiento(z, planos, dm, 1.0), *_aplastamiento(z, res)) if c]
    if traccion:
        if len(superior) == 2:
            comp += [c for c in (_punzonamiento(z, planos, (superior["x"].d + superior["y"].d) / 2, -1.0),) if c]
        else:
            comp.append(_sin("punzonamiento_sup", "Cortante en dos direcciones hacia arriba", "NSR-10 C.11.11", "Columna traccionada y sin refuerzo superior en las dos direcciones."))
        comp.append(_sin("traccion_union", "Tracción entre columna y zapata", "NSR-10 C.15.8.1.2",
                         f"Hay tracción (N = {_n(min(b.c.N for b in res), 1)} kN): el refuerzo o los anclajes que la pasan a la zapata no se comprueban."))
    return comp + _constructivas(z, ejes, puestos), armados, avisos


# --------------------------------------------------------------------- general
def _avisos(z: ZapataNSR10) -> list[str]:
    out = ec.avisos_terreno(z)
    if z.q_adm is None:
        out.append("La capacidad portante es la de falla por cortante general. H.4.2.1 pide estudiar también la falla local y el punzonamiento del suelo: no se calculan, y en "
                   "suelos sueltos o blandos pueden mandar.")
    out.append("Los factores de seguridad a volcamiento y deslizamiento de una zapata aislada no están en el Título H: los usados son criterio propio y se pueden cambiar.")
    if z.pedestal:
        out.append(f"El pedestal de {_n(z.pedestal)} m solo entra con su peso y con la altura a la que llegan los esfuerzos; su refuerzo no se comprueba.")
    out.append(f"Refuerzo mínimo entre columna y zapata, C.15.8.2.1: {_n(0.005 * z.pilar_x * z.pilar_y * 1e4, 1)} cm². No se comprueba.")
    sin_ratio = [a.nombre for a in z.acciones if a.tipo == "W" and a.servicio is None]
    if sin_ratio:
        out.append(f"Viento sin relación de servicio ({', '.join(sin_ratio)}): para el suelo se usa el mismo que para el concreto. Es conservador solo si sus "
                   "esfuerzos salen de la velocidad de B.2.4; si salen de la de B.2.3, el concreto queda del lado inseguro.")
    if z.sismica:
        if len({a.direccion for a in z.acciones if a.tipo == "E" and a.direccion}) == 1:
            out.append("Hay sismo en una sola dirección: falta el 30 % de la otra (A.3.6.3) si la zona es de amenaza intermedia o alta.")
        out.append("Con sismo, las zapatas tienen que ir amarradas en las dos direcciones (A.3.6.4.2, fuerza de 0,25·Aa por la carga vertical). La viga de amarre no se "
                   "comprueba ni ayuda aquí.")
    voladizo = max((z.Lx - z.pilar_x) / 2 + abs(z.exc_x), (z.Ly - z.pilar_y) / 2 + abs(z.exc_y))
    if voladizo > 3 * z.h:
        out.append(f"Voladizo de {_n(voladizo)} m, más de 3 espesores: la hipótesis de zapata rígida no es fiable.")
    if z.exc_x or z.exc_y:
        out.append("Columna descentrada: se calcula la zapata sola, sin viga de contrapeso.")
    if z.D < z.h:
        out.append("La zapata sobresale del terreno (D < h).")
    return out


def comprobar(z: ZapataNSR10) -> ResultadoNSR10:
    combs = generar(z)
    res, ser = ([_Base(z, c) for c in combs[k]] for k in ("resistencia", "servicio"))
    comp, armados, avisos = _concreto(z, res)
    return ResultadoNSR10(zapata=z, comprobaciones=_suelo(z, res, ser) + comp, armados=armados, avisos=avisos + _avisos(z), n_combinaciones=len(res) + len(ser))


def dimensionar(z: ZapataNSR10, relacion: Optional[float] = None, paso: float = 0.10, L_max: float = 8.0, h_min: float = 0.30,
                h_max: float = 1.50) -> ResultadoNSR10:
    """Igual que en Eurocódigo: la de menor volumen que cumple, con la proporción Lx/Ly dada. Lo que no se puede comprobar deja INCOMPLETO."""
    combs = generar(z)

    def suelo(t: ZapataNSR10) -> list[Comprobacion]:
        return _suelo(t, *([_Base(t, c) for c in combs[k]] for k in ("resistencia", "servicio")), rapido=True)

    return comprobar(ec.buscar(z, suelo, comprobar, relacion, paso, L_max, h_min, h_max))


__all__ = ["comprobar", "dimensionar", "generar", "RESISTENCIA", "SERVICIO"]
