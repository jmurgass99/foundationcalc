"""Comprobación y dimensionado de zapatas aisladas.

Geotecnia: EN 1997-1, enfoque DA-2 (coeficientes sobre acciones y resistencias,
AN/UNE-EN 1997-1). Hundimiento por el Anexo D, sin factores de profundidad. Vuelco,
deslizamiento y hundimiento, también con el CTE DB SE-C (``criterio_equilibrio``).
Hormigón: EN 1992-1-1 §6.1, §6.2.2, §6.4, §7.3.3, §8.4 y §9.8.2.
"""

from __future__ import annotations

import math
import operator
from types import SimpleNamespace
from typing import Callable, Optional

import numpy as np

from ..analysis.bearing_capacity import _Nc, _Ngamma, _Nq, BearingCapacityFormula, design_slope_factors, ground_slope_factors, inclination_factors, shape_factors
from ..analysis.global_stability import aviso_del_fondo, depende_del_fondo
from ..analysis.stress import boussinesq_rect_centre
from ..core.geometry import Column, RectangularFoundation
from ..design.punching_shear import beta_con_momento, punching_shear_check
from ..design.reinforcement import anchorage_length_ec2
from . import fisura, hundimiento_cte as hc
from . import presiones as pr
from . import sismo, talud
from .combinaciones import Comb, aviso_origen, generar, selecciones, solo_peso
from .modelo import Armado, ArmadoCalculado, Comprobacion, Estado, Estrato, Resultado, Zapata
from .modelo_nsr10 import ZapataNSR10

GAMMA_W = 9.81
DIAMETROS = (12, 16, 20, 25)
SEPARACIONES = (250, 225, 200, 175, 150, 125, 100)
PROF_INFLUENCIA = 1.5       # nº de anchos eficaces bajo la base en que se busca un estrato más débil


# --------------------------------------------------------------------- terreno
def tension_efectiva(z: Zapata, prof: float) -> float:
    """σ'v0 a la profundidad ``prof``. El último estrato se prolonga indefinidamente."""
    zw = z.nivel_freatico if z.nivel_freatico is not None else math.inf
    s, techo = 0.0, 0.0
    for i, e in enumerate(z.estratos):
        base = prof if i == len(z.estratos) - 1 else min(techo + e.espesor, prof)
        if base <= techo:
            break
        seco = max(min(base, zw) - techo, 0.0)
        s += e.gamma * seco
        if base - techo > seco:
            s += (e.gamma_sat - GAMMA_W) * (base - techo - seco)
        techo = base
    return s


def estrato_en(z: Zapata, prof: float) -> Estrato:
    techo = 0.0
    for e in z.estratos:
        techo += e.espesor
        if prof < techo - 1e-9:
            return e
    return z.estratos[-1]


def subpresion(z: Zapata) -> float:
    return GAMMA_W * max(z.D - z.nivel_freatico, 0.0) if z.nivel_freatico is not None else 0.0


def peso(z: Zapata) -> float:
    """Peso característico de zapata y relleno sobre ella (kN), sin descontar el agua."""
    relleno = max(z.D - z.h, 0.0) * (z.Lx * z.Ly - z.pilar_x * z.pilar_y) * z.gamma_relleno
    return z.Lx * z.Ly * z.h * z.gamma_hormigon + relleno


class _Base:
    """Resultante en el plano de apoyo para una combinación."""

    def __init__(self, z: Zapata, c: Comb):
        A = z.Lx * z.Ly
        self.c = c
        self.V_total = c.N + c.g_peso * peso(z)
        self.V = c.N + c.g_peso * (peso(z) - subpresion(z) * A)
        self.Mx, self.My = c.Mx + c.Vy * z.h + c.N * z.exc_y, c.My + c.Vx * z.h + c.N * z.exc_x
        self.H = math.hypot(c.Vx, c.Vy)
        self.ok = self.V > 0
        self.ex = self.My / self.V if self.ok else math.inf
        self.ey = self.Mx / self.V if self.ok else math.inf
        self.dentro = self.ok and abs(self.ex) < z.Lx / 2 and abs(self.ey) < z.Ly / 2


def _apoyo(z: Zapata, b: _Base, drenado: bool) -> tuple[float, float, float]:
    """(V, ancho equivalente en X, en Y). Sin drenaje, en tensiones totales: V sin descontar el agua."""
    if drenado:
        return (b.V, *pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly))
    return (b.V_total, *pr.area_eficaz(b.My / b.V_total, b.Mx / b.V_total, z.Lx, z.Ly))


def _gamma_cuna(z: Zapata, e: Estrato, B: float) -> float:
    """Peso específico eficaz en la cuña, de altura B' bajo la base."""
    zw = z.nivel_freatico
    if zw is None or zw >= z.D + B:
        return e.gamma
    f = max(zw - z.D, 0.0) / B
    sat = e.gamma_sat or e.gamma                   # sin γsat, γ da menos resistencia
    return (sat - GAMMA_W) * (1 - f) + min(e.gamma, sat) * f


def hundimiento_cte(z: Zapata, b: _Base, e: Estrato, drenado: bool) -> dict[str, float]:
    """Presión de hundimiento y presión actuante (kPa) según el CTE DB SE-C, con todos los términos intermedios."""
    V, lx, ly = _apoyo(z, b, drenado)
    B, L = min(lx, ly), max(lx, ly)
    if B <= 0:
        return dict(qb=math.inf, qh=0.0, qd=0.0, B=0.0, L=L, V=V)
    HB, HL = (b.c.Vx, b.c.Vy) if lx <= ly else (b.c.Vy, b.c.Vx)
    t = z.talud_frontal
    q = t.q if t else tension_efectiva(z, z.D) + (0.0 if drenado else subpresion(z))
    g = _gamma_cuna(z, e, B)
    r = hc.presion(B, L, V, HB, HL, q, g, xi=t.angulo if t else 0.0, **(dict(c=e.c, phi=e.phi) if drenado else dict(cu=e.cu)))
    return dict(r, qb=V / (B * L), qh=r["rc"] + r["rq"], qd=hc.de_calculo(r, z.coeficientes.cte_Rv, drenado), B=B, L=L, V=V, q=q, g_ef=g)


def hundimiento(z: Zapata, b: _Base, e: Estrato, drenado: bool) -> dict[str, float]:
    """Resistencia característica al hundimiento (EN 1997-1 Anexo D.3 y D.4), con todos los términos intermedios."""
    V, lx, ly = _apoyo(z, b, drenado)
    B, L = min(lx, ly), max(lx, ly)
    A = B * L
    if B <= 0:
        return {"R": 0.0, "B": 0.0, "L": L, "A": 0.0}
    t_f = z.talud_frontal
    xi = t_f.angulo if t_f else 0.0
    gc = ground_slope_factors(xi)[0]
    q_ef = t_f.q if t_f else tension_efectiva(z, z.D)
    if not drenado:
        q = q_ef if t_f else q_ef + subpresion(z)
        sc = 1 + 0.2 * B / L
        ic = 0.5 * (1 + math.sqrt(max(0.0, 1 - b.H / (A * e.cu))))
        dq = max(e.gamma, e.gamma_sat or 0.0) * B * math.sin(math.radians(xi))      # ½·γ·B'·Nγ con Nγ = -2·sen ξ (Vesic)
        r = max((math.pi + 2) * e.cu * sc * ic * gc + q - dq, 0.0)
        return dict(R=r * A, B=B, L=L, A=A, V=V, q=q, cu=e.cu, sc=sc, ic=ic, gc=gc, dq=dq, r=r)

    gc, gq, gg = design_slope_factors(xi, e.phi)
    phi = math.radians(e.phi)
    Nq = _Nq(phi)
    Nc, Ng = _Nc(phi, Nq), _Ngamma(phi, Nq, BearingCapacityFormula.CHEN_EC7)
    sq, sc, sg = shape_factors(B, L, e.phi, Nq, Nc)
    # θ: ángulo entre H y la dirección de L' (EN 1997-1 D.4(8))
    H_L = b.c.Vy if lx <= ly else b.c.Vx
    H_B = b.c.Vx if lx <= ly else b.c.Vy
    theta = math.degrees(math.atan2(abs(H_B), abs(H_L)))
    iq, ic, ig = inclination_factors(b.H, V, A, e.c, e.phi, B_eff=B, L_eff=L, load_direction=theta)
    g_ef = _gamma_cuna(z, e, B)
    t = (e.c * Nc * sc * max(ic, 0.0) * gc, q_ef * Nq * sq * iq * gq, 0.5 * g_ef * B * Ng * sg * ig * gg)
    r = sum(t)
    return dict(R=r * A, B=B, L=L, A=A, V=V, q=q_ef, c=e.c, phi=e.phi, g_ef=g_ef, Nq=Nq, Nc=Nc, Ng=Ng,
                sq=sq, sc=sc, sg=sg, iq=iq, ic=ic, ig=ig, gc=gc, gq=gq, gg=gg, r=r)


def hundimiento_critico(z: Zapata, cte: bool = False) -> Optional[dict]:
    """Desarrollo de la comprobación de hundimiento más desfavorable, para la memoria. ``cte``: la del CTE DB SE-C."""
    peor = None
    for b in (_Base(z, c) for c in generar(z)["ELS-car" if cte else "ELU"]):
        if not b.dentro:
            return None
        for e in estratos_influencia(z):
            for dren in (True, False):
                if (e.phi if dren else e.cu) is None:
                    continue
                if cte:
                    r = hundimiento_cte(z, b, e, dren)
                    u = _ratio(r["qb"], r["qd"])
                else:
                    r = hundimiento(z, b, e, dren)
                    u = _ratio(r["V"], r["R"] / z.coeficientes.gamma_Rv) if r["A"] else math.inf
                if peor is None or u > peor["u"]:
                    peor = dict(r, u=u, drenado=dren, estrato=e.nombre, comb=b.c.nombre, H=b.H, ex=b.ex, ey=b.ey)
    return peor


def estratos_influencia(z: Zapata) -> list[Estrato]:
    """Estratos entre la base y 1,5·B (ancho total, del lado de la seguridad)."""
    limite = z.D + PROF_INFLUENCIA * min(z.Lx, z.Ly)
    out, techo = [], 0.0
    for i, e in enumerate(z.estratos):
        base = math.inf if i == len(z.estratos) - 1 else techo + e.espesor
        if base > z.D + 1e-9 and techo < limite - 1e-9:
            out.append(e)
        techo = base
    return out


def estratos_profundos(z: Zapata) -> list[tuple[Estrato, float]]:
    """(estrato, techo) de los que empiezan por debajo de la zona de influencia."""
    limite = z.D + PROF_INFLUENCIA * min(z.Lx, z.Ly)
    out, techo = [], 0.0
    for e in z.estratos:
        if techo >= limite - 1e-9:
            out.append((e, techo))
        techo += e.espesor
    return out


def capa_profunda(ds: float, B: float, L: float, A: float, H: float, e: Estrato, drenado: bool, q: float, gamma: float,
                  gamma_Rv: float, xi: float = 0.0, theta: float = 90.0) -> tuple[float, float]:
    """(tensión neta de cálculo, resistencia neta de cálculo) en el techo de un estrato profundo, kPa.

    Zapata equivalente: la carga se reparte 2:1 hasta ese techo y allí se aplica el Anexo D. Se compara en valores netos
    porque el peso del terreno intermedio ya estaba en equilibrio. ``ds``: incremento de tensión; ``q``: σ'v0 en el techo.
    """
    if not drenado:
        ic = 0.5 * (1 + math.sqrt(max(0.0, 1 - H / (A * e.cu))))
        dq = gamma * B * math.sin(math.radians(xi))
        return ds, max((math.pi + 2) * e.cu * (1 + 0.2 * B / L) * ic * ground_slope_factors(xi)[0] - dq, 0.0) / gamma_Rv
    gc, gq, gg = design_slope_factors(xi, e.phi)
    phi = math.radians(e.phi)
    Nq = _Nq(phi)
    Nc, Ng = _Nc(phi, Nq), _Ngamma(phi, Nq, BearingCapacityFormula.CHEN_EC7)
    sq, sc, sg = shape_factors(B, L, e.phi, Nq, Nc)
    iq, ic, ig = inclination_factors(H, (ds + q) * A, A, e.c, e.phi, B_eff=B, L_eff=L, load_direction=theta)
    r = e.c * Nc * sc * max(ic, 0.0) * gc + q * (Nq * sq * iq * gq - 1) + 0.5 * gamma * B * Ng * sg * ig * gg
    return ds, max(r, 0.0) / gamma_Rv


def _profundos(z: Zapata, bases: list[_Base], cte: bool = False, gamma_R: Optional[float] = None, no_drenado: bool = True) -> tuple[list[tuple], list[str]]:
    """(filas de comprobación, estratos sin datos a los que llega más del 20 % de su σ'v0). Con ``no_drenado`` = False, cu no cuenta como dato.

    ``gamma_R``: divisor de la resistencia; vacío = γR;v de los coeficientes de la zapata.
    """
    filas, sin = [], []
    tf = z.talud_frontal
    xi = tf.angulo if tf else 0.0
    quita = max(tension_efectiva(z, z.D) - tf.q, 0.0) if tf else 0.0
    for e, techo in estratos_profundos(z):
        t, s = techo - z.D, tension_efectiva(z, techo)
        for b in bases:
            if not b.dentro:
                continue
            lx, ly = pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)
            Bx, By = lx + t, ly + t
            ds = max(b.V - tension_efectiva(z, z.D) * lx * ly, 0.0) / (Bx * By)
            if e.phi is None and (e.cu is None or not no_drenado):
                if ds >= 0.2 * s and e.nombre not in sin:
                    sin.append(e.nombre)
                continue
            B, L = min(Bx, By), max(Bx, By)
            H_L, H_B = (b.c.Vy, b.c.Vx) if Bx <= By else (b.c.Vx, b.c.Vy)
            theta = math.degrees(math.atan2(abs(H_B), abs(H_L)))
            mojado = z.nivel_freatico is not None and z.nivel_freatico < techo + B
            for dren in (True, False):
                if (e.phi if dren else e.cu) is None or not (dren or no_drenado):
                    continue
                g = (e.gamma_sat or e.gamma) - GAMMA_W if mojado and dren else e.gamma
                q = max(s - quita, 0.0)
                if cte:
                    Ed, Rd = ds, hc.neta_profunda(ds, B, L, H_B, H_L, q, g, z.coeficientes.cte_Rv, xi=xi, **(dict(c=e.c, phi=e.phi) if dren else dict(cu=e.cu)))
                else:
                    Ed, Rd = capa_profunda(ds, B, L, B * L, b.H, e, dren, q, g, gamma_R or z.coeficientes.gamma_Rv, xi, theta)
                filas.append((_ratio(Ed, Rd), Ed, Rd, b.c.nombre,
                              f"{e.nombre}, {'drenado' if dren else 'sin drenaje'}, a {_n(t)} m bajo la base; reparto 2:1, tensiones netas"))
    return filas, sin


def phi_base(e: Estrato) -> float:
    """Rozamiento base-terreno rugoso (grados): φ'cv (EN 1997-1 §6.5.3(10)) o, si no se conoce, 3/4·φ' (CTE DB SE-C 4.2.3.1(4))."""
    return e.phi_cv or 0.75 * e.phi


def origen_phi_base(e: Estrato) -> str:
    return "" if e.phi_cv else "; sin φ'cv, δ sale de 3/4·φ' (CTE 4.2.3.1)"


def delta_cte(e: Estrato) -> tuple[float, str]:
    """(δ en grados, de dónde sale): 3/4·φ' (CTE DB SE-C 4.2.3.1(4)) o φ'cv si es menor."""
    if e.phi and e.phi_cv and 0.75 * e.phi < e.phi_cv:
        return 0.75 * e.phi, "; 3/4·φ' (CTE 4.2.3.1), menor que φ'cv"
    return phi_base(e), origen_phi_base(e)


def _tension(z: Zapata, b: _Base) -> float:
    """Presión total V/A' (kPa), sin descontar la subpresión; con mucha excentricidad manda la efectiva."""
    if not b.dentro:
        return math.inf
    q = b.V / math.prod(pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly))
    lx, ly = pr.area_eficaz(b.My / b.V_total, b.Mx / b.V_total, z.Lx, z.Ly)
    return max(q, b.V_total / (lx * ly))


# ------------------------------------------------------------- comprobaciones
def _peor(filas: list[tuple[float, float, float, str, str]]):
    """La fila (aprovechamiento, Ed, Rd, combinación, detalle) más desfavorable."""
    return max(filas, key=lambda f: f[0])


def _comp(clave, nombre, norma, filas, unidad, limite=1.0) -> Comprobacion:
    u, Ed, Rd, comb, det = _peor(filas)
    fin = math.isfinite
    return Comprobacion(
        clave=clave, nombre=nombre, norma=norma,
        estado=Estado.CUMPLE if u <= limite + 1e-9 else Estado.NO_CUMPLE,
        Ed=Ed if fin(Ed) else None, Rd=Rd if fin(Rd) else None, unidad=unidad,
        aprovechamiento=u if fin(u) else 999.0, combinacion=comb, detalle=det)


def _n(v: float, dec: int = 2) -> str:
    return f"{v:.{dec}f}".replace(".", ",")


def _sin(clave, nombre, norma, motivo) -> Comprobacion:
    return Comprobacion(clave=clave, nombre=nombre, norma=norma, estado=Estado.NO_COMPROBADO, detalle=motivo)


def _ratio(E: float, R: float) -> float:
    return E / R if R > 0 else (0.0 if E <= 0 else math.inf)


def _efecto(z: Zapata, a, eje: str, s: int, partes: Optional[dict]) -> tuple[float, float]:
    """(momento de vuelco, momento estabilizador) característicos de una acción respecto al borde ``s`` del ``eje``.

    ``partes``: por acción, las verticales (N, x, y) que la forman, medidas desde el centro. Sin ellas, el axil va en el eje del pilar. Lo que
    levanta en un punto no se resta de lo que comprime en otro.
    """
    j, L, m, v = (1, z.Lx, "My", "Vx") if eje == "X" else (2, z.Ly, "Mx", "Vy")
    propia = (a.N, z.exc_x, z.exc_y)
    ps = (partes or {}).get(a.nombre, [propia])
    mom = s * (getattr(a, m) + getattr(a, v) * z.h + a.N * propia[j] - sum(p[0] * p[j] for p in ps))
    axs = [p[0] * (L / 2 - s * p[j]) for p in ps]
    return max(mom, 0) + sum(max(-x, 0) for x in axs), max(-mom, 0) + sum(max(x, 0) for x in axs)


def _vuelco(z: Zapata, partes: Optional[dict] = None) -> Comprobacion:
    """EQU respecto a cada borde: M_dst ≤ M_stb. Las variables solo entran si desestabilizan."""
    g = z.coeficientes
    A = z.Lx * z.Ly
    datos = ("vuelco", "Vuelco (EQU)", "EN 1997-1 §2.4.7.2")
    filas = []
    for eje, L in (("X", z.Lx), ("Y", z.Ly)):
        dst0 = g.equ_G_dst * subpresion(z) * A * L / 2
        stb0 = g.equ_G_stb * peso(z) * L / 2
        for s in (1, -1):
            borde = f"borde {'+' if s > 0 else '-'}{eje}"

            def efecto(a):
                return _efecto(z, a, eje, s, partes)

            if z.combinaciones:
                for c in z.combinaciones:
                    if c.tipo == "EQU":
                        d, e = efecto(c)
                        d, e = d + dst0, e + stb0
                        filas.append((_ratio(d, e), d, e, c.nombre, borde))
                continue
            for sel in selecciones([a for a in z.acciones if a.tipo == "Q"]):
                d, e, nom = dst0, stb0, []
                for a in z.acciones:
                    if a.tipo == "G":
                        x, y = efecto(a)
                        d, e = d + g.equ_G_dst * x, e + g.equ_G_stb * y
                for a, dom in sel:
                    x, y = efecto(a)
                    if x > y:
                        f = g.equ_Q_dst * (1 if dom else a.psis[0])
                        d += f * (x - y)
                        nom.append(f"{f:.2f}·{a.nombre}".replace(".", ","))
                filas.append((_ratio(d, e), d, e, " + ".join(["G", *nom]), borde))
    if not filas:
        return _sin(*datos, "Las combinaciones importadas no incluyen ninguna de tipo EQU.")
    return _comp(*datos, filas, "kN·m")


def _vuelco_cte(z: Zapata, partes: Optional[dict] = None) -> Comprobacion:
    """CTE DB SE-C Tabla 2.1: 1,8·E_dst ≤ 0,9·E_stb con acciones características, borde a borde.

    γE va sobre el efecto: de cada acción se separan el momento que vuelca y el que estabiliza. Una succión que levanta la
    zapata es desestabilizadora: no se descuenta del axil. Las variables favorables se prueban también a cero (2.3.2.2).
    El agua bajo la base se descuenta del peso (peso sumergido); criterio propio, la tabla no la nombra.
    """
    g = z.coeficientes
    A = z.Lx * z.Ly
    datos = ("vuelco_cte", "Vuelco (CTE)", "CTE DB SE-C Tabla 2.1")
    filas = []
    directas = [c for c in z.combinaciones if c.tipo == "ELS-car"]
    if z.combinaciones and not directas:
        return _sin(*datos, "Las combinaciones importadas no incluyen ninguna de tipo ELS-car.")
    for eje, L in (("X", z.Lx), ("Y", z.Ly)):
        propio = (peso(z) - subpresion(z) * A) * L / 2
        dst0, stb0 = max(-propio, 0.0), max(propio, 0.0)
        for s in (1, -1):
            def efecto(a):
                return _efecto(z, a, eje, s, partes)

            def fila(suma, nombre):
                d, e = (f * (x0 + sum(t[i] for t in suma)) for i, f, x0 in ((0, g.cte_E_dst, dst0), (1, g.cte_E_stb, stb0)))
                filas.append((_ratio(d, e), d, e, nombre, f"borde {'+' if s > 0 else '-'}{eje}"))

            if directas:
                for c in directas:
                    fila([efecto(c)], c.nombre)
                continue
            fijas = [efecto(a) for a in z.acciones if a.tipo == "G"]
            ef = {a.nombre: efecto(a) for a in z.acciones if a.tipo == "Q"}
            for sel in selecciones([a for a in z.acciones if a.tipo == "Q"]):
                fs = [(a.nombre, 1.0 if dom else a.psis[0]) for a, dom in sel]
                fila(fijas + [(f * ef[k][0], f * ef[k][1]) for k, f in fs],
                     " + ".join(["G", *(f"{_n(f)}·{k}" for k, f in fs if f)]))
    r = _comp(*datos, filas, "kN·m")
    if directas and r.estado is Estado.CUMPLE:
        return _sin(*datos, f"Con el axil neto de cada combinación importada el aprovechamiento es {_n(r.aprovechamiento)}, pero ahí las succiones ya "
                            "están restadas del peso y no se pueden mayorar con 1,8. Da las acciones simples.")
    return r


def flotacion(z: Zapata, g_dst: float = 1.0, g_stb: float = 0.9) -> list[Comprobacion]:
    """UPL: agua y tracciones frente al peso. Coeficientes de AN/UNE-EN 1997-1 Tabla A.15."""
    u = subpresion(z)
    if u <= 0:
        return []
    datos = ("flotacion", "Subpresión (UPL)", "EN 1997-1 §2.4.7.4")
    dst, stb = g_dst * u * z.Lx * z.Ly, peso(z)
    if z.combinaciones:
        dst += max(0.0, *(-c.N for c in z.combinaciones if c.tipo == "ELU"))
        if _ratio(dst, g_stb * stb) > 1:
            return [_sin(*datos, "Las combinaciones importadas no separan el peso permanente, y el de la cimentación solo no basta.")]
        return [_comp(*datos, [(_ratio(dst, g_stb * stb), dst, g_stb * stb, "", "solo con el peso de la cimentación")], "kN")]
    G = [a.N for a in z.acciones if a.tipo == "G"]
    stb += sum(max(x, 0) for x in G)
    dst += g_dst * sum(max(-x, 0) for x in G)
    dst += max(sum(z.coeficientes.gamma_Q * (1 if dom else a.psis[0]) * max(-a.N, 0) for a, dom in sel)
               for sel in selecciones([a for a in z.acciones if a.tipo == "Q"]))
    return [_comp(*datos, [(_ratio(dst, g_stb * stb), dst, g_stb * stb, "G",
                            "con todo el peso permanente; en obra hay que rebajar el agua hasta tenerlo")], "kN")]


def _deslizamiento_cte(z: Zapata, car: list[_Base]) -> Comprobacion:
    """CTE DB SE-C Tabla 2.1: H ≤ R/1,5 con acciones características. Si se conocen φ'cv y φ', δ es el menor de φ'cv y 3/4·φ' (4.2.3.1(4))."""
    datos = ("deslizamiento_cte", "Deslizamiento (CTE)", "CTE DB SE-C Tabla 2.1")
    if not car:
        return _sin(*datos, "No hay combinaciones ELS-car.")
    return _deslizamiento(z, car, z.coeficientes.cte_R_desliz, datos, True)


def _global(z: Zapata, rigida: bool) -> Comprobacion:
    datos = ("global", "Estabilidad global junto al talud", "EN 1997-1 §6.5.1 y §11.5.1, DA-3")
    try:
        c, comb, lado, sit = talud.estabilidad_global(z, peso(z), rigida)
    except talud.FaltaDato as err:
        return _sin(*datos, str(err))
    return _comp(*datos, [(1 / c.F, 1.0, c.F, comb, f"Bishop en deformación plana, talud hacia {lado}, {sit}; círculo con centro ({_n(c.xc)}; "
                           f"{_n(c.yc)}) y R = {_n(c.R)} m desde el borde junto al talud, en superficie; "
                           f"γM = {_n(z.coeficientes.gamma_M_global)}; Rd = F con valores de cálculo")], "")


def _global_sismo(z: Zapata) -> Comprobacion:
    datos = ("sismo_talud", "Sismo: estabilidad global junto al talud", "EN 1998-5 §4.1.3.3")
    try:
        c, comb, lado, sit = talud.estabilidad_global(z, peso(z), True, sismo.combinaciones(z))
        aviso = ""
        if c.F >= 1 and any(e.cu is not None for e in z.estratos):      # con cu, F puede depender de hasta dónde se busque
            h = talud.estabilidad_global(z, peso(z), True, sismo.combinaciones(z), 2.0)[0]
            if h.F < 1:
                return _sin(*datos, depende_del_fondo(c.F, h.F))
            aviso = aviso_del_fondo(c.F, h.F, talud.tope(z, min(z.Lx, z.Ly), 2.0))
    except talud.FaltaDato as err:
        return _sin(*datos, str(err))
    s = z.sismo
    return _comp(*datos, [(1 / c.F, 1.0, c.F, comb, f"Bishop con fuerzas de inercia, kh = {_n(0.5 * s.ag * s.S, 3)}, talud hacia {lado}, {sit}; centro ({_n(c.xc)}; "
                           f"{_n(c.yc)}), R = {_n(c.R)} m; γM = {_n(s.gamma_phi)} y {_n(s.gamma_cu)}; sin amplificación topográfica: si la hay, inclúyela en S{aviso}")], "")


def _deslizamiento(z: Zapata, bases: list[_Base], gamma_R: float, datos: tuple[str, str, str], cte: bool = False) -> Comprobacion:
    e = estrato_en(z, z.D)
    if max(b.H for b in bases) < 1e-9:
        return Comprobacion(clave=datos[0], nombre=datos[1], norma=datos[2], estado=Estado.CUMPLE,
                            Ed=0.0, unidad="kN", aprovechamiento=0.0, detalle="Sin esfuerzo horizontal.")
    if e.phi is None and e.cu is None:
        return _sin(*datos, f"Falta φ' o cu en «{e.nombre}».")
    phi, origen = (delta_cte(e) if cte else (phi_base(e), origen_phi_base(e))) if e.phi or e.phi_cv else (None, "")
    filas = []
    for b in bases:
        if not b.dentro:
            filas.append((math.inf if b.H > 0 else 0.0, b.H, 0.0, b.c.nombre, "sin contacto suficiente"))
            continue
        if e.phi is not None:
            delta = math.radians(phi * (1.0 if z.hormigonada_in_situ else 2 / 3))
            Rd = b.V * math.tan(delta) / gamma_R
            filas.append((_ratio(b.H, Rd), b.H, Rd, b.c.nombre,
                          f"drenado, δ = {_n(math.degrees(delta), 1)}°; sin c' ni empuje pasivo{origen}"))
        if e.cu is not None:
            lx, ly = pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)
            Rd = min(lx * ly * e.cu / gamma_R, 0.4 * b.V)
            filas.append((_ratio(b.H, Rd), b.H, Rd, b.c.nombre, "sin drenaje, con el límite 0,4·Vd de §6.5.3(12)"))
    return _comp(*datos, filas, "kN")


def _hundimiento(z: Zapata, bases: list[_Base], cte: bool) -> list[Comprobacion]:
    """Hundimiento con los estratos próximos, con los profundos y con q_Rk. EN 1997-1 con ``bases`` en ELU, o CTE con ``bases`` característico."""
    g, out = z.coeficientes, []
    pie, marca = ("_cte", " (CTE)") if cte else ("", "")
    datos = ("hundimiento" + pie, "Hundimiento" + marca, hc.NORMA if cte else "EN 1997-1 §6.5.2 y Anexo D")
    if not bases:
        return [_sin(*datos, "No hay combinaciones ELS-car.")]
    zona = estratos_influencia(z)
    sin_datos = [e.nombre for e in zona if e.phi is None and e.cu is None]
    llanos = [e.nombre for e in zona if z.talud_frontal and e.phi is not None and e.phi <= z.talud_frontal.beta]
    con_q = z.q_adm is not None or z.q_Rk is not None
    filas = []
    for b in bases:
        if not b.dentro:
            filas.append((math.inf, b.V, 0.0, b.c.nombre, "la resultante cae fuera de la zapata o hay levantamiento"))
            continue
        for e in zona:
            for dren in (True, False):
                if (e.phi if dren else e.cu) is None or (dren and e.nombre in llanos):
                    continue
                if cte:
                    r = hundimiento_cte(z, b, e, dren)
                    Ed, Rd = r["qb"], r["qd"]
                else:
                    r = hundimiento(z, b, e, dren)
                    Ed, Rd = r.get("V", b.V), r["R"] / g.gamma_Rv
                filas.append((_ratio(Ed, Rd), Ed, Rd, b.c.nombre, f"{e.nombre}, {'drenado' if dren else 'sin drenaje'}; B'×L' = {_n(r['B'])}×{_n(r['L'])} m"
                              + (f"; acciones características, γR = {_n(g.cte_Rv)}" + ("" if dren else " en la cohesión") if cte else "")))
    # Un estrato sin datos no tapa a otro que falla
    c = _comp(*datos, filas, "kPa" if cte else "kN") if filas else None
    if c and (c.estado is Estado.NO_CUMPLE or not (llanos or sin_datos)):
        out.append(c)
    elif llanos:
        out.append(_sin(*datos, f"φ' no supera la inclinación del talud en: {', '.join(llanos)}. La fórmula no vale."))
    elif not con_q:
        out.append(_sin(*datos, f"Falta φ' o cu en: {', '.join(sin_datos)}. Tampoco hay q_Rk ni tensión admisible."))
    elif c:
        c.detalle += f"; sin datos de {', '.join(sin_datos)}, que queda cubierto por la tensión del estudio"
        out.append(c)
    datos = ("hundimiento_profundo" + pie, "Hundimiento de estratos profundos" + marca, ("CTE DB SE-C Tabla 2.1" if cte else "EN 1997-1 §6.5.2") + ", zapata equivalente")
    filas, sin = _profundos(z, bases, cte)
    c = _comp(*datos, filas, "kPa") if filas else None
    if sin and not con_q and not (c and c.estado is Estado.NO_CUMPLE):
        out.append(_sin(*datos, f"Falta φ' o cu en: {', '.join(sin)}. Le llega más del 20 % de su tensión efectiva."))
    elif c:
        out.append(c)
    if z.q_Rk is not None:
        gR, filas = g.cte_Rv if cte else g.gamma_Rv, []
        for b in bases:
            q = _tension(z, b)
            filas.append((q * gR / z.q_Rk, q, z.q_Rk / gR, b.c.nombre, f"V/A' {'con acciones características' if cte else 'en ELU'}, presión total; q_Rk dividida por {_n(gR)}"))
        out.append(_comp("q_Rk" + pie, "Hundimiento con q_Rk del estudio" + marca, "CTE DB SE-C 4.2.2.1.1 y Tabla 2.1" if cte else "EN 1997-1 §6.5.2", filas, "kPa"))
    return out


def _geotecnia(z: Zapata, elu: list[_Base], car: list[_Base], con_global: bool = True, rigida: bool = True,
               partes: Optional[dict] = None) -> list[Comprobacion]:
    g = z.coeficientes
    ec7, cte = g.criterio_equilibrio != "cte", g.criterio_equilibrio != "ec7"
    out = ([_vuelco(z, partes)] if ec7 else []) + ([_vuelco_cte(z, partes)] if cte else [])
    if rigida and not ec7:                          # con EN 1997-1 ya la cubre el EQU; las losas la hacen aparte
        out += flotacion(z)

    filas = []
    for b in elu:
        ux, uy = (3 * abs(b.ex) / z.Lx, 3 * abs(b.ey) / z.Ly) if b.ok else (math.inf, math.inf)
        eje, e, L = ("x", b.ex, z.Lx) if ux >= uy else ("y", b.ey, z.Ly)
        filas.append((max(ux, uy), abs(e), L / 3, b.c.nombre, f"e_{eje} frente a L_{eje}/3"))
    out.append(_comp("excentricidad", "Excentricidad en ELU", "EN 1997-1 §6.5.4", filas, "m"))

    if ec7:
        out += _hundimiento(z, elu, False)
    if cte:
        out += _hundimiento(z, car, True)
    if z.talud_frontal and con_global:
        out.append(_global(z, rigida))
    if z.q_adm is not None:
        dq = ("q_adm", "Tensión admisible", "Estudio geotécnico, σ = V/A'")
        filas = []
        for b in car:
            q = _tension(z, b)
            filas.append((q / z.q_adm, q, z.q_adm, b.c.nombre, "tensión bruta en ELS característica, con el agua"))
        out.append(_comp(*dq, filas, "kPa") if filas else _sin(*dq, "No hay combinaciones ELS-car."))

    if ec7:
        out.append(_deslizamiento(z, elu, g.gamma_Rh, ("deslizamiento", "Deslizamiento", "EN 1997-1 §6.5.3")))
    if cte:
        out.append(_deslizamiento_cte(z, car))
    return out


def _asiento(z: Zapata, car: list[_Base]) -> Comprobacion:
    datos = ("asiento", "Asiento", "EN 1997-1 §6.6.2")
    if not car:
        return _sin(*datos, "No hay combinaciones ELS-car.")
    s0 = tension_efectiva(z, z.D)
    b = max(car, key=lambda b: b.V)
    q = max(b.V / (z.Lx * z.Ly) - s0, 0.0)
    s, t, dz = 0.0, 0.0, 0.05 * min(z.Lx, z.Ly)
    B, L = min(z.Lx, z.Ly), max(z.Lx, z.Ly)
    while q > 0:
        zm = t + dz / 2
        ds = boussinesq_rect_centre(q, B, L, zm)
        if ds < 0.2 * tension_efectiva(z, z.D + zm):
            break
        e = estrato_en(z, z.D + zm)
        if e.E is None:
            return _sin(*datos, f"Falta el módulo E de «{e.nombre}», dentro de la zona de influencia.")
        s += ds * dz / e.E                          # kPa·m/MPa = mm
        t += dz
    return _comp(*datos, [(s / z.asiento_limite, s, z.asiento_limite, b.c.nombre,
                           f"elástico, bajo el centro, hasta {_n(t, 1)} m bajo la base; no incluye consolidación")], "mm")


def separacion_barras(clave: str, nombre: str, barras: list[tuple[float, float]], h: float, phi_min: float = 0.0,
                      borde: Optional[float] = None) -> Comprobacion:
    """Separación entre ejes, hueco libre y diámetro mínimo de barras (Ø, s) dadas. ``borde``: del eje de la última barra al lateral (mm)."""
    smax = min(3000 * h, 300.0)
    filas = []
    for phi, s in barras:
        libre, minimo = s - phi, max(phi, 25.0)
        filas += [(s / smax, s, smax, "", "separación máxima, 3h y 300 mm (AN 9.3.1.1(3))"),
                  (minimo / libre if libre > 0 else math.inf, minimo, libre, "", "Ed = hueco mínimo, con árido de 20 mm (§8.2(2)); Rd = hueco libre"),
                  (phi_min / phi, phi_min, phi, "", "Ed = diámetro mínimo en zapatas (AN 9.8.2.1); Rd = el dado")]
    if borde is not None:
        filas.append((borde / (smax / 2), borde, smax / 2, "", "del eje de la última barra al lateral, con las n barras centradas; Rd = media separación "
                                                               "máxima (criterio propio)"))
    return _comp(clave, nombre, "AN/UNE-EN 1992-1-1 §9.3.1.1, §8.2 y §9.8.2.1", filas, "mm")


def alfa_patilla(phi: float, libre: float, rec: float) -> float:
    """α1 de una patilla (EN 1992-1-1 Tabla 8.2): 0,7 solo si cd = min(a/2, c1) > 3Ø."""
    return 0.7 if min(libre / 2, rec) > 3 * phi else 1.0


def texto_fisura(wk: float, limite: float) -> str:
    return f"wk = {_n(wk)} mm, límite {_n(limite, 1)}; Ed = tensión del acero, Rd = la que da ese límite"


class _Eje:
    """Solicitaciones envolventes y armado en una dirección."""

    def __init__(self, z: Zapata, eje: str):
        self.z, self.eje = z, eje
        self.L, self.ancho, self.c = (z.Lx, z.Ly, z.pilar_x) if eje == "x" else (z.Ly, z.Lx, z.pilar_y)
        self.exc = z.exc_x if eje == "x" else z.exc_y
        # Sección de referencia de cada vuelo, a 0,15·c dentro de la cara, medida desde el centro de la zapata
        self.xs = {s: s * self.exc + 0.35 * self.c for s in (1, -1)}
        self.M = self.M_neg = self.M_cp = 0.0
        self.M_s, self.M_ancl = {1: 0.0, -1: 0.0}, {1: 0.0, -1: 0.0}
        self.comb = self.comb_neg = self.comb_cp = ""
        self.exterior: dict[bool, Optional[float]] = {False: None, True: None}      # solo en Y: barra de la capa exterior, abajo y arriba (superior)

    def flexion(self, b: _Base, plano: pr.Plano, w: float):
        for s in (1, -1):
            _, m = pr.vuelo(plano, w, self.eje, s, self.xs[s], self.xs[s])
            self.M_s[s] = max(self.M_s[s], m)
            if m > self.M:
                self.M, self.comb = m, b.c.nombre
            if -m > self.M_neg:
                self.M_neg, self.comb_neg = -m, b.c.nombre
            # Anclaje (EN 1992-1-1 §9.8.2.2): reacción en x = h/2 desde el borde
            _, ma = pr.vuelo(plano, w, self.eje, s, max(self.L / 2 - self.z.h / 2, self.xs[s]), self.xs[s])
            self.M_ancl[s] = max(self.M_ancl[s], ma)

    def flexion_cp(self, b: _Base, plano: pr.Plano, w: float):
        for s in (1, -1):
            _, m = pr.vuelo(plano, w, self.eje, s, self.xs[s], self.xs[s])
            if m > self.M_cp:
                self.M_cp, self.comb_cp = m, b.c.nombre

    def cortante(self, plano: pr.Plano, w: float, d: float) -> float:
        return max(pr.vuelo(plano, w, self.eje, s, x, x)[0] for s, x in self._a_un_canto(d))

    def _a_un_canto(self, d: float) -> list[tuple[int, float]]:
        return [(s, s * self.exc + self.c / 2 + d) for s in (1, -1)]

    # -- armado ------------------------------------------------------------
    def d(self, phi: float, superior: bool = False) -> float:
        """Canto útil: las barras paralelas a X van en la capa exterior, y las de Y apoyan en ellas."""
        otra = 0.0 if self.eje == "x" else self.exterior[superior] or phi
        return self.z.h - (self.z.recubrimiento + otra + phi / 2) / 1000

    def fyd(self) -> float:
        return self.z.fyk / self.z.coeficientes.gamma_s

    def fcd(self) -> float:
        g = self.z.coeficientes
        return g.alpha_cc * self.z.fck / g.gamma_c

    def as_min(self, d: float) -> float:
        """mm². El mayor de EN 1992-1-1 §9.2.1.1 y del criterio de no fragilidad W·fctm,fl/(z·fyd) del Código Estructural."""
        fctm = 0.30 * self.z.fck ** (2 / 3)
        b, h, dm = self.ancho * 1e3, self.z.h * 1e3, d * 1e3
        fl = max(1.6 - self.z.h, 1.0) * fctm
        return max(0.26 * fctm / self.z.fyk * b * dm, 0.0013 * b * dm, b * h ** 2 / 6 * fl / (0.9 * dm * self.fyd()))

    def as_flexion(self, M: float, d: float) -> float:
        """mm² (bloque rectangular). Infinito si la sección no basta sin armadura de compresión."""
        mu = M / (self.ancho * d ** 2 * self.fcd() * 1e3)
        if mu > 0.295:                              # x/d ≈ 0,45
            return math.inf
        zb = min(d / 2 * (1 + math.sqrt(1 - 2 * mu)), 0.95 * d)
        return M / (zb * self.fyd()) * 1e3

    def barras(self, a: Armado) -> tuple[int, float]:
        n = a.n or math.ceil((self.ancho * 1e3 - 2 * self.z.recubrimiento - a.diametro) / a.separacion - 1e-9) + 1
        return n, n * math.pi * a.diametro ** 2 / 4

    def al_borde(self, a: Armado) -> Optional[float]:
        """Con el número de barras dado, distancia del eje de la última al lateral de la zapata (mm)."""
        return (self.ancho * 1e3 - (a.n - 1) * a.separacion) / 2 if a.n else None

    def fisuracion(self, a: Armado) -> tuple[float, float, float]:
        """(tensión del acero, tensión máxima admisible en MPa, abertura en mm)."""
        _, As = self.barras(a)
        d = self.d(a.diametro)
        sigma = self.M_cp * 1e3 / (0.9 * d * As)
        w = fisura.seccion(a.diametro, a.separacion, As / self.ancho, self.z.h, d, self.z.fck)
        return sigma, w.sigma_max(self.z.wk_max), w.abertura(sigma)

    def anclaje(self, a: Armado) -> tuple[float, float, float, bool]:
        """(aprovechamiento, necesaria, disponible, con patilla) en mm."""
        _, As = self.barras(a)
        zb, rec = 0.9 * self.d(a.diametro), self.z.recubrimiento
        # Patilla: α1 y el tramo vertical que cabe en el canto
        alfa = alfa_patilla(a.diametro, a.separacion - a.diametro, rec)
        vertical = min(self.z.h * 1e3 - 2 * rec, 15 * a.diametro)
        recta = gancho = (0.0, 0.0, 1.0)
        for lado in (1, -1):
            largo = (self.L / 2 - self.xs[lado]) * 1e3 - rec
            casos = [(self.M_ancl[lado], min(self.z.h / 2 * 1e3 - rec, largo)), (self.M_s[lado], largo)]
            if self.exc:                            # hacia el borde próximo, la barra que cubre el vuelo largo
                casos.append((self.M_s[lado], (self.L / 2 + self.xs[lado]) * 1e3 - rec))
            for M, disp in casos:
                As_n = min(M * 1e3 / (zb * self.fyd()), As)
                if As_n <= 0:
                    continue
                lbd = max(anchorage_length_ec2(a.diametro, self.z.fck, self.z.fyk, As_n, As)[1], 10 * a.diametro, 100.0)
                recta = max(recta, (_ratio(lbd, disp), lbd, disp))
                gancho = max(gancho, (_ratio(alfa * lbd, disp + vertical), alfa * lbd, disp + vertical))
        return (*recta, False) if recta[0] <= 1 else (*gancho, True)

    def elegir(self) -> Armado:
        """El armado de menor área que cumple flexión, cuantía mínima, fisuración y anclaje."""
        mejor, valor = None, math.inf
        for phi in DIAMETROS:
            nec = max(self.as_flexion(self.M, self.d(phi)), self.as_min(self.d(phi)))
            for s in SEPARACIONES:
                a = Armado(diametro=phi, separacion=s)
                _, As = self.barras(a)
                if As >= nec and As < valor - 1e-6 and operator.le(*self.fisuracion(a)[:2]) and self.anclaje(a)[0] <= 1:
                    mejor, valor = a, As
        return mejor or Armado(diametro=DIAMETROS[-1], separacion=SEPARACIONES[-1])

    def cortante_neg(self, plano: pr.Plano, w: float, d: float) -> float:
        """Cortante hacia abajo del vuelo despegado."""
        return max(0.0, *(-pr.vuelo(plano, w, self.eje, s, x, x)[0] for s, x in self._a_un_canto(d)))

    def elegir_superior(self, siempre: bool) -> Optional[ArmadoCalculado]:
        """Armadura en cara superior si el peso flecta el vuelo despegado más de lo que resiste el hormigón en masa.

        ``siempre``: aunque baste el hormigón en masa. Si ninguna basta, devuelve la mayor y falla la comprobación.
        """
        fctd_pl = 0.8 * 0.7 * 0.30 * self.z.fck ** (2 / 3) / self.z.coeficientes.gamma_c
        if self.M_neg <= fctd_pl * 1e3 * self.ancho * self.z.h ** 2 / 6 and not siempre:
            return None
        for phi in DIAMETROS:
            d = self.d(phi, True)
            nec = max(self.as_flexion(self.M_neg, d), self.as_min(d))
            for s in SEPARACIONES:
                n, As = self.barras(Armado(diametro=phi, separacion=s))
                if As >= nec:
                    break
            if As >= nec:
                break
        return ArmadoCalculado(direccion=self.eje.upper(), cara="superior", diametro=phi, separacion=s, n_barras=n, As=As,
                               As_nec=nec if math.isfinite(nec) else self.as_min(d), d=d)

    def superior_puesta(self, a: Armado) -> ArmadoCalculado:
        n, As = self.barras(a)
        d = self.d(a.diametro, True)
        return ArmadoCalculado(direccion=self.eje.upper(), cara="superior", diametro=a.diametro, separacion=a.separacion, n_barras=n, As=As,
                               As_nec=self.as_flexion(self.M_neg, d) if self.M_neg > 0 else 0.0, d=d)

    def m_rd(self, As: float, d: float) -> float:
        xb = As * self.fyd() / (self.ancho * 1e3 * self.fcd())          # profundidad del bloque, mm
        zb = min(d * 1e3 - xb / 2, 0.95 * d * 1e3)
        return min(As * self.fyd() * zb / 1e6, 0.295 * self.ancho * d ** 2 * self.fcd() * 1e3)

    def v_rd(self, As: float, d: float) -> float:
        rho = min(As / (self.ancho * d * 1e6), 0.02)
        kk = min(1 + math.sqrt(0.2 / d), 2.0)
        vc = max(0.18 / self.z.coeficientes.gamma_c * kk * (100 * rho * self.z.fck) ** (1 / 3), 0.035 * kk ** 1.5 * math.sqrt(self.z.fck))
        return vc * self.ancho * d * 1e3


def _sin_hormigon(motivo: str) -> list[Comprobacion]:
    return [_sin(k, n, "EN 1992-1-1", motivo) for k, n in (("flexion", "Flexión"), ("cortante", "Cortante"), ("punzonamiento", "Punzonamiento"))]


def _hormigon(z: Zapata, elu: list[_Base], cp: list[_Base]) -> tuple[list[Comprobacion], list[ArmadoCalculado], list[str]]:
    avisos: list[str] = []
    if not all(b.dentro for b in elu):
        malo = next(b for b in elu if not b.dentro)
        return _sin_hormigon(f"No hay equilibrio de presiones con «{malo.c.nombre}»; antes hay que cambiar la planta."), [], avisos

    A = z.Lx * z.Ly
    w_k = peso(z) / A - subpresion(z)
    try:
        planos = [(b, pr.resolver(b.V, b.ex, b.ey, z.Lx, z.Ly), b.c.g_peso * w_k) for b in elu]
        planos_cp = [(b, pr.resolver(b.V, b.ex, b.ey, z.Lx, z.Ly), w_k) for b in cp if b.dentro]
    except ValueError as err:
        return _sin_hormigon(str(err)), [], avisos
    if len(planos_cp) < len(cp):
        avisos.append("Hay combinaciones cuasipermanentes con la resultante fuera de la base.")

    comp: list[Comprobacion] = []
    armados: list[ArmadoCalculado] = []
    ejes = (_Eje(z, "x"), _Eje(z, "y"))
    puestos: list[Armado] = []
    superior: dict[str, ArmadoCalculado] = {}
    traccion = any(b.c.N < 0 for b in elu)
    for eje in ejes:
        E, k = eje.eje.upper(), eje.eje
        for t in planos:
            eje.flexion(*t)
        for t in planos_cp:
            eje.flexion_cp(*t)
        a = (z.armado_x if k == "x" else z.armado_y) or eje.elegir()
        puestos.append(a)
        ejes[1].exterior[False] = puestos[0].diametro
        n, As = eje.barras(a)
        d = eje.d(a.diametro)
        nec, minimo = eje.as_flexion(eje.M, d), eje.as_min(d)
        u_an, l_nec, l_disp, patilla = eje.anclaje(a)
        armados.append(ArmadoCalculado(direccion=E, diametro=a.diametro, separacion=a.separacion, n_barras=n, As=As,
                                       As_nec=max(nec, minimo) if math.isfinite(nec) else minimo, d=d, patilla=patilla))
        txt = armados[-1].texto
        MRd = eje.m_rd(As, d)
        comp.append(_comp(f"flexion_{k}", f"Flexión, barras según {E}", "EN 1992-1-1 §6.1 y §9.8.2",
                          [(_ratio(eje.M, MRd), eje.M, MRd, eje.comb, txt)], "kN·m"))
        comp.append(_comp(f"cuantia_{k}", f"Cuantía mínima según {E}", "EN 1992-1-1 §9.2.1.1",
                          [(minimo / As, minimo / 100, As / 100, "", f"Ed = mínima, Rd = dispuesta; {txt}")], "cm²"))
        if z.armado_x if k == "x" else z.armado_y:
            comp.append(separacion_barras(f"separacion_{k}", f"Separación de barras según {E}", [(a.diametro, a.separacion)], z.h, 12.0, eje.al_borde(a)))
        filas = []
        VRd = eje.v_rd(As, d)
        for b, plano, w in planos:
            V = max(eje.cortante(plano, w, d), 0.0)
            filas.append((V / VRd, V, VRd, b.c.nombre, "a un canto útil de la cara del pilar"))
        comp.append(_comp(f"cortante_{k}", f"Cortante según {E}", "EN 1992-1-1 §6.2.2", filas, "kN"))
        comp.append(_comp(f"anclaje_{k}", f"Anclaje según {E}", "EN 1992-1-1 §8.4 y §9.8.2.2",
                          [(u_an, l_nec, l_disp, eje.comb, "con patilla" if patilla else "prolongación recta")], "mm"))
        if planos_cp:
            sigma, lim, wk = eje.fisuracion(a)
            comp.append(_comp(f"fisuracion_{k}", f"Fisuración según {E}", "EN 1992-1-1 §7.3.4",
                              [(sigma / lim, sigma, lim, eje.comb_cp, texto_fisura(wk, z.wk_max))], "MPa"))
        else:
            comp.append(_sin(f"fisuracion_{k}", f"Fisuración según {E}", "EN 1992-1-1 §7.3.4", "No hay combinaciones ELS-cp."))
        puesta = z.armado_sup_x if k == "x" else z.armado_sup_y
        pedida = eje.elegir_superior(traccion)
        sup = eje.superior_puesta(puesta) if puesta else pedida
        if pedida and not puesta and (z.armado_x if k == "x" else z.armado_y):      # zapata ya armada: no se da por puesta
            comp.append(_sin(f"flexion_sup_{k}", f"Flexión, cara superior según {E}", "EN 1992-1-1 §6.1",
                             f"Hace falta armadura superior (M = {_n(eje.M_neg, 0)} kN·m; por ejemplo {pedida.texto}) y no se ha dado la que hay."))
            sup = None
        if puesta:
            comp.append(separacion_barras(f"separacion_sup_{k}", f"Separación de barras, cara superior según {E}", [(puesta.diametro, puesta.separacion)], z.h, 12.0,
                                          eje.al_borde(puesta)))
        if puesta and pedida:
            comp.append(_comp(f"cuantia_sup_{k}", f"Cuantía mínima, cara superior según {E}", "EN 1992-1-1 §9.2.1.1",
                              [(eje.as_min(sup.d) / sup.As, eje.as_min(sup.d) / 100, sup.As / 100, "", f"Ed = mínima, Rd = dispuesta; {sup.texto}")], "cm²"))
        if (Vn := max(eje.cortante_neg(plano, w, sup.d if sup else d) for _, plano, w in planos)) > 0:
            VRn = eje.v_rd(sup.As if sup else 0.0, sup.d if sup else d)
            comp.append(_comp(f"cortante_sup_{k}", f"Cortante del vuelo despegado según {E}", "EN 1992-1-1 §6.2.2",
                              [(Vn / VRn, Vn, VRn, eje.comb_neg, "hacia abajo, a un canto útil de la cara del pilar")], "kN"))
        if sup:
            if k == "x":
                ejes[1].exterior[True] = sup.diametro
            armados.append(sup)
            superior[k] = sup
            MRn = eje.m_rd(sup.As, sup.d)
            comp.append(_comp(f"flexion_sup_{k}", f"Flexión, cara superior según {E}", "EN 1992-1-1 §6.1",
                              [(_ratio(eje.M_neg, MRn), eje.M_neg, MRn, eje.comb_neg, sup.texto)], "kN·m"))
            if not puesta:
                avisos.append(f"Tracción en la cara superior según {E}: hace falta {sup.texto} arriba "
                              f"(M = {eje.M_neg:.0f} kN·m).")

    if z.viga:                                  # no llega un pilar, sino una viga corrida: no hay perímetro crítico
        return comp, armados, avisos

    # Punzonamiento
    dm = (ejes[0].d(puestos[0].diametro) + ejes[1].d(puestos[1].diametro)) / 2
    rho_x = armados[0].As / (z.Ly * ejes[0].d(puestos[0].diametro) * 1e6)
    as_y = next(a for a in armados if a.direccion == "Y" and a.cara == "inferior").As
    rho_y = as_y / (z.Lx * ejes[1].d(puestos[1].diametro) * 1e6)
    pad = RectangularFoundation(length=z.Lx * 1e3, width=z.Ly * 1e3, thickness=z.h * 1e3)
    col = Column(length=z.pilar_x * 1e3, width=z.pilar_y * 1e3, pos_x=z.Lx * 500, pos_y=z.Ly * 500)
    nu = 0.6 * (1 - z.fck / 250)
    vmax = 0.4 * nu * ejes[0].fcd() * 1e3
    u0 = 2 * (z.pilar_x + z.pilar_y)
    casos = [("punzonamiento", "biela", "", 1.0, dm, rho_x, rho_y)]
    if z.exc_x or z.exc_y:
        comp += _punzonamiento_descentrado(z, planos, dm, math.sqrt(min(rho_x, 0.02) * min(rho_y, 0.02)), vmax)
        casos = []
        if traccion:
            comp.append(_sin("punzonamiento_sup", "Punzonamiento hacia arriba", "EN 1992-1-1 §6.4.4(2)",
                             "Pilar descentrado y traccionado: no se calcula."))
    elif traccion and len(superior) < 2:
        comp.append(_sin("punzonamiento_sup", "Punzonamiento hacia arriba", "EN 1992-1-1 §6.4.4(2)",
                         "Pilar traccionado y falta la armadura superior que hay en la zapata."))
    elif traccion:                              # con N < 0 el pilar tira hacia arriba y trabaja la armadura superior
        sx, sy = superior["x"], superior["y"]
        casos.append(("punzonamiento_sup", "biela_sup", " hacia arriba", -1.0, (sx.d + sy.d) / 2,
                      sx.As / (z.Ly * sx.d * 1e6), sy.As / (z.Lx * sy.d * 1e6)))
    for clave, clave0, hacia, signo, dm, rx, ry in casos:
        filas, filas0 = [], []
        for b in elu:
            N = signo * b.c.N
            if N <= 0:
                continue
            p = punching_shear_check(pad, col, N, z.fck, rx, ry, dm, z.coeficientes.gamma_c, Mx_kNm=b.c.Mx, My_kNm=b.c.My)
            filas.append((p.utilization, p.tau_sd, p.tau_rd_scaled_kPa, b.c.nombre,
                          f"perímetro a {_n(p.a_crit_m)} m de la cara, β = {_n(p.beta)}"))
            v0 = p.beta * N / (u0 * dm)
            filas0.append((v0 / vmax, v0, vmax, b.c.nombre, "tensión máxima en el perímetro del pilar"))
        if filas:
            comp.append(_comp(clave, "Punzonamiento" + hacia, "EN 1992-1-1 §6.4.4(2)", filas, "kPa"))
            comp.append(_comp(clave0, "Punzonamiento en la cara del pilar" + hacia, "EN 1992-1-1 §6.4.5(3)", filas0, "kPa"))
    if traccion:
        avisos.append("Hay combinaciones con el pilar traccionado: el anclaje de sus esperas en la zapata no se comprueba.")
    return comp, armados, avisos


def _punzonamiento_descentrado(z: Zapata, planos: list, d: float, rho: float, vmax: float) -> list[Comprobacion]:
    """Los mismos perímetros de las losas, abiertos al borde si queda cerca, con el momento de equilibrio de cada uno."""
    from ..losas.calculo import _Punz

    nx, ny = (max(20, math.ceil(L / 0.05)) for L in (z.Lx, z.Ly))
    dx, dy = z.Lx / nx, z.Ly / ny
    X, Y = np.meshgrid((np.arange(nx) + 0.5) * dx, (np.arange(ny) + 0.5) * dy)
    malla = SimpleNamespace(nx=nx, ny=ny, dx=dx, dy=dy, xc=X.ravel(), yc=Y.ravel())
    pilar = SimpleNamespace(x=z.Lx / 2 + z.exc_x, y=z.Ly / 2 + z.exc_y, bx=z.pilar_x, by=z.pilar_y)
    p = _Punz(SimpleNamespace(Lx=z.Lx, Ly=z.Ly, apoyos=[pilar]), malla, pilar, d)
    k = min(1 + math.sqrt(0.2 / d), 2.0)
    vc = max(0.18 / z.coeficientes.gamma_c * k * (100 * rho * z.fck) ** (1 / 3), 0.035 * k ** 1.5 * math.sqrt(z.fck)) * 1e3
    filas, filas0 = [], []
    for b, plano, w in planos:
        if b.c.N <= 0:
            continue
        neta = (np.maximum(plano.a + plano.b * (malla.xc - z.Lx / 2) + plano.c * (malla.yc - z.Ly / 2), 0) - w) * dx * dy
        Mx, My = b.c.Mx + b.c.Vy * z.h, b.c.My + b.c.Vx * z.h
        for i, (r, *_) in enumerate(p.per):
            v, beta = p.tension(i, b.c.N, Mx, My, neta)
            Rd = vc * 2 * d / r
            filas.append((v / Rd, v, Rd, b.c.nombre, f"pilar de {p.pos}, perímetro a {_n(r)} m de la cara, β = {_n(beta) if beta < 100 else '> 100'}"))
        v0 = max(p.beta, beta_con_momento(z.pilar_x, z.pilar_y, 0.25 * d, b.c.N, Mx_kNm=Mx, My_kNm=My)) * b.c.N / (p.u0 * d)
        filas0.append((v0 / vmax, v0, vmax, b.c.nombre, "tensión máxima en el perímetro del pilar"))
    if not filas:
        return []
    out = [_comp("punzonamiento", "Punzonamiento", "EN 1992-1-1 §6.4.3 y §6.4.4(2)", filas, "kPa"),
           _comp("biela", "Punzonamiento en la cara del pilar", "EN 1992-1-1 §6.4.5(3)", filas0, "kPa")]
    if p.pos != "interior" and out[0].estado is Estado.CUMPLE:
        out.append(_sin("punzonamiento_borde", "Punzonamiento en borde y esquina, contraste", "EN 1992-1-1 §6.4.3",
                        f"Cumple con el cálculo propio ({_n(out[0].aprovechamiento)}), pero el método no está contrastado con un ejemplo publicado. "
                        "Compruébalo aparte."))
    return out


def avisos_terreno(z: Zapata) -> list[str]:
    fondo, base = sum(e.espesor for e in z.estratos), z.D + PROF_INFLUENCIA * min(z.Lx, z.Ly)
    out = []
    if fondo < base - 1e-9:
        out.append(f"El terreno definido llega a {_n(fondo, 1)} m y la zona de influencia a {_n(base, 1)} m: se ha prolongado "
                   f"«{z.estratos[-1].nombre}» sin que haya reconocimiento a esa profundidad.")
    return out


def comprobar(z: Zapata | ZapataNSR10) -> Resultado:
    """Comprueba la zapata con todas las combinaciones y elige el armado si no se ha dado. La norma es la del modelo de datos."""
    if isinstance(z, ZapataNSR10):
        from . import nsr10

        return nsr10.comprobar(z)
    return _comprobar(z)


def _comprobar(z: Zapata, con_global: bool = True, partes: Optional[dict] = None) -> Resultado:
    combs = generar(z)
    elu, car, cp = ([_Base(z, c) for c in combs[k]] for k in ("ELU", "ELS-car", "ELS-cp"))
    sis = [_Base(z, c) for c in sismo.combinaciones(z)]
    comp = _geotecnia(z, elu, car, con_global, partes=partes) + [_asiento(z, car)] + sismo.comprobaciones(z, sis) + ([_global_sismo(z)] if z.sismo and z.talud_frontal and con_global else [])
    c2, armados, avisos = _hormigon(z, [_Base(z, c) for c in combs["ELU-hormigon"]] + sis, cp)
    if sis:
        avisos.append(sismo.AVISO)
    avisos += avisos_terreno(z)
    if not z.combinaciones:
        avisos += aviso_origen([a for a in z.acciones if a.tipo == "G"], solo_peso)
    vuelo_max = max((z.Lx - z.pilar_x) / 2 + abs(z.exc_x), (z.Ly - z.pilar_y) / 2 + abs(z.exc_y))
    if vuelo_max > 3 * z.h:
        avisos.append(f"Vuelo de {_n(vuelo_max)} m, más de 3 cantos: la hipótesis de zapata rígida no es fiable.")
    if z.exc_x or z.exc_y:
        avisos.append("Pilar descentrado: se calcula la zapata sola, sin ayuda del pilar o del forjado. No se comprueba el giro "
                      "de la zapata, ni la torsión y la concentración de esfuerzos junto al pilar.")
    if z.D < z.h:
        avisos.append("La zapata sobresale del terreno (D < h).")
    if len({e.nombre for e in estratos_influencia(z)}) > 1:
        avisos.append("Hay varios estratos bajo la zapata: el hundimiento se comprueba con cada uno como si fuera "
                      "homogéneo desde la base y se toma el peor, lo que queda del lado de la seguridad.")
    return Resultado(zapata=z, comprobaciones=comp + c2, armados=armados, avisos=avisos,
                     n_combinaciones=sum(len(v) for k, v in combs.items() if k != "ELU-hormigon") + len(sis))


def sin_numero_de_barras(z: Zapata) -> None:
    if any(a and a.n for a in (z.armado_x, z.armado_y, z.armado_sup_x, z.armado_sup_y)):
        raise ValueError(f"«{z.nombre}» tiene un número fijo de barras (n), que solo vale para comprobar una zapata existente: al dimensionar "
                         "cambia el ancho. Quita n, o el armado entero, y vuelve a dimensionar")


def dimensionar(z: Zapata | ZapataNSR10, relacion: Optional[float] = None, paso: float = 0.10, L_max: float = 8.0,
                h_min: Optional[float] = None, h_max: float = 1.50) -> Resultado:
    """Busca la zapata de menor volumen que cumple, conservando la proporción Lx/Ly (``relacion``; por defecto, la dada).

    Un pilar descentrado conserva su distancia al borde más próximo. Las comprobaciones sin datos no bloquean la búsqueda, pero el resultado queda
    marcado INCOMPLETO. Lanza ``ValueError`` si nada cumple dentro de los límites. ``h_min``: 0,40 m, o 0,30 m con la NSR-10.
    """
    if isinstance(z, ZapataNSR10):
        from . import nsr10

        return nsr10.dimensionar(z, relacion, paso, L_max, h_min or 0.30, h_max)
    combs = generar(z)
    c_sis = sismo.combinaciones(z)

    def terreno(t: Zapata) -> list[Comprobacion]:
        elu, car = ([_Base(t, c) for c in combs[k]] for k in ("ELU", "ELS-car"))
        return _geotecnia(t, elu, car, False) + [_asiento(t, car)] + sismo.comprobaciones(t, [_Base(t, c) for c in c_sis])

    # La estabilidad global es lenta: se mira al final
    mejor = buscar(z, terreno, lambda t: _comprobar(t, False), relacion, paso, L_max, h_min or 0.40, h_max)
    r = comprobar(mejor)
    if any(c.clave in ("global", "sismo_talud") and c.estado is Estado.NO_CUMPLE for c in r.comprobaciones):
        raise ValueError(f"la zapata de {_n(mejor.Lx)}×{_n(mejor.Ly)}×{_n(mejor.h)} m cumple todo salvo la estabilidad global junto al talud: "
                         "aléjala del talud o baja el plano de apoyo")
    return r


def buscar(z, terreno: Callable, completa: Callable, relacion: Optional[float], paso: float, L_max: float, h_min: float, h_max: float):
    """Zapata de menor volumen sin ningún NO CUMPLE. ``terreno(t)`` da las comprobaciones rápidas y ``completa(t)``, el resultado con el hormigón."""
    sin_numero_de_barras(z)
    rel = relacion or z.Lx / z.Ly
    red = lambda v: round(math.ceil(v / paso - 1e-9) * paso, 3)      # noqa: E731
    mejor = None
    vol = math.inf
    motivo = ""
    borde = {k: (L / 2 - abs(e), math.copysign(1, e) if e else 0.0) for k, L, e in (("exc_x", z.Lx, z.exc_x), ("exc_y", z.Ly, z.exc_y))}
    n_h = int(round((h_max - h_min) / 0.05)) + 1
    for i in range(n_h):
        h = round(h_min + 0.05 * i, 3)
        lado = max(z.pilar_x / max(rel, 1), z.pilar_y * min(rel, 1), 0.5)
        hallada = False
        while True:
            lado = round(lado + paso, 3)
            menor = lado
            Lx, Ly = (red(menor * rel), red(menor)) if rel >= 1 else (red(menor), red(menor / rel))
            if max(Lx, Ly) > L_max or Lx * Ly * h >= vol - 1e-9:
                break
            if Lx <= z.pilar_x or Ly <= z.pilar_y:
                continue
            exc = {k: borde[k][1] * (L / 2 - borde[k][0]) for k, L in (("exc_x", Lx), ("exc_y", Ly))}
            if any(borde[k][1] * v < 0 for k, v in exc.items()):
                continue
            t = z.model_copy(update=dict(Lx=Lx, Ly=Ly, h=h, **exc))
            falla = [c for c in terreno(t) if c.estado is Estado.NO_CUMPLE]
            if falla:
                motivo = falla[0].nombre
                continue
            r = completa(t)
            if any(c.clave == "flexion" for c in r.comprobaciones):         # solo existe si el hormigón ha quedado sin comprobar
                motivo = "hormigón sin comprobar"
                continue
            falla = [c for c in r.comprobaciones if c.estado is Estado.NO_CUMPLE]
            if falla:
                motivo = falla[0].nombre
                break                                # más planta empeora el hormigón: hace falta más canto
            mejor, vol, hallada = t, Lx * Ly * h, True
            break
        if mejor is not None and not hallada and h > mejor.h + 0.3:
            break
    if mejor is None:
        raise ValueError(f"ninguna zapata de hasta {L_max:g} m de lado y {h_max:g} m de canto cumple (falla: {motivo or 'geometría'})")
    return mejor


__all__ = ["comprobar", "dimensionar", "hundimiento", "hundimiento_cte", "tension_efectiva", "subpresion", "peso", "estratos_influencia"]
