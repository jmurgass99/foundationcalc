"""Comprobación y dimensionado de zapatas aisladas.

Geotecnia: EN 1997-1, enfoque DA-2 (coeficientes sobre acciones y resistencias,
AN/UNE-EN 1997-1). Hundimiento por el Anexo D, sin factores de profundidad.
Hormigón: EN 1992-1-1 §6.1, §6.2.2, §6.4, §7.3.3, §8.4 y §9.8.2.
"""

from __future__ import annotations

import math
from typing import Optional

from ..analysis.bearing_capacity import _Nc, _Ngamma, _Nq, BearingCapacityFormula, design_slope_factors, ground_slope_factors, inclination_factors, shape_factors
from ..analysis.stress import boussinesq_rect_centre
from ..core.geometry import Column, RectangularFoundation
from ..design.punching_shear import punching_shear_check
from ..design.reinforcement import anchorage_length_ec2
from . import presiones as pr
from .combinaciones import Comb, generar, selecciones
from .modelo import Armado, ArmadoCalculado, Comprobacion, Estado, Estrato, Resultado, Zapata

GAMMA_W = 9.81
DIAMETROS = (12, 16, 20, 25)
SEPARACIONES = (250, 225, 200, 175, 150, 125, 100)
PROF_INFLUENCIA = 1.5       # nº de anchos eficaces bajo la base en que se busca un estrato más débil

# EN 1992-1-1 Tablas 7.2N y 7.3N: σs → (Ø máximo, separación máxima) para cada wk
_FISURA = {
    0.4: ((160, 40, 300), (200, 32, 300), (240, 20, 250), (280, 16, 200), (320, 12, 150), (360, 10, 100), (400, 8, 0)),
    0.3: ((160, 32, 300), (200, 25, 250), (240, 16, 200), (280, 12, 150), (320, 10, 100), (360, 8, 50), (400, 6, 0)),
    0.2: ((160, 25, 200), (200, 16, 150), (240, 12, 100), (280, 8, 50), (320, 6, 0), (360, 5, 0)),
}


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
        self.Mx, self.My = c.Mx + c.Vy * z.h, c.My + c.Vx * z.h
        self.H = math.hypot(c.Vx, c.Vy)
        self.ok = self.V > 0
        self.ex = self.My / self.V if self.ok else math.inf
        self.ey = self.Mx / self.V if self.ok else math.inf
        self.dentro = self.ok and abs(self.ex) < z.Lx / 2 and abs(self.ey) < z.Ly / 2


def hundimiento(z: Zapata, b: _Base, e: Estrato, drenado: bool) -> dict[str, float]:
    """Resistencia característica al hundimiento (EN 1997-1 Anexo D.3 y D.4), con todos los términos intermedios."""
    ex, ey, V = b.ex, b.ey, b.V
    if not drenado:                                # tensiones totales: V y q sin descontar el agua
        V = b.V_total
        ex, ey = b.My / V, b.Mx / V
    lx, ly = pr.area_eficaz(ex, ey, z.Lx, z.Ly)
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
    # Peso específico eficaz en la cuña, de altura B' bajo la base
    zw = z.nivel_freatico
    g_ef = e.gamma
    if zw is not None and zw < z.D + B:
        f = max(zw - z.D, 0.0) / B
        g_ef = (e.gamma_sat - GAMMA_W) * (1 - f) + min(e.gamma, e.gamma_sat) * f
    t = (e.c * Nc * sc * max(ic, 0.0) * gc, q_ef * Nq * sq * iq * gq, 0.5 * g_ef * B * Ng * sg * ig * gg)
    r = sum(t)
    return dict(R=r * A, B=B, L=L, A=A, V=V, q=q_ef, c=e.c, phi=e.phi, g_ef=g_ef, Nq=Nq, Nc=Nc, Ng=Ng,
                sq=sq, sc=sc, sg=sg, iq=iq, ic=ic, ig=ig, gc=gc, gq=gq, gg=gg, r=r)


def hundimiento_critico(z: Zapata) -> Optional[dict]:
    """Desarrollo de la comprobación de hundimiento más desfavorable, para la memoria."""
    peor = None
    for b in (_Base(z, c) for c in generar(z)["ELU"]):
        if not b.dentro:
            return None
        for e in estratos_influencia(z):
            for dren in (True, False):
                if (e.phi if dren else e.cu) is None:
                    continue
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


def _vuelco(z: Zapata) -> Comprobacion:
    """EQU respecto a cada borde: M_dst ≤ M_stb. Las variables solo entran si desestabilizan."""
    g = z.coeficientes
    A = z.Lx * z.Ly
    datos = ("vuelco", "Vuelco (EQU)", "EN 1997-1 §2.4.7.2")
    filas = []
    for eje, L, m, v in (("X", z.Lx, "My", "Vx"), ("Y", z.Ly, "Mx", "Vy")):
        dst0 = g.equ_G_dst * subpresion(z) * A * L / 2
        stb0 = g.equ_G_stb * peso(z) * L / 2
        for s in (1, -1):
            borde = f"borde {'+' if s > 0 else '-'}{eje}"

            def efecto(a):
                """(momento de vuelco, momento estabilizador) característicos de una acción."""
                mom, ax = s * (getattr(a, m) + getattr(a, v) * z.h), a.N * L / 2
                return max(mom, 0) + max(-ax, 0), max(-mom, 0) + max(ax, 0)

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


def _geotecnia(z: Zapata, elu: list[_Base], car: list[_Base]) -> list[Comprobacion]:
    g = z.coeficientes
    out = [_vuelco(z)]

    filas = []
    for b in elu:
        ux, uy = (3 * abs(b.ex) / z.Lx, 3 * abs(b.ey) / z.Ly) if b.ok else (math.inf, math.inf)
        eje, e, L = ("x", b.ex, z.Lx) if ux >= uy else ("y", b.ey, z.Ly)
        filas.append((max(ux, uy), abs(e), L / 3, b.c.nombre, f"e_{eje} frente a L_{eje}/3"))
    out.append(_comp("excentricidad", "Excentricidad en ELU", "EN 1997-1 §6.5.4", filas, "m"))

    # Hundimiento
    datos = ("hundimiento", "Hundimiento", "EN 1997-1 §6.5.2 y Anexo D")
    zona = estratos_influencia(z)
    sin_datos = [e.nombre for e in zona if e.phi is None and e.cu is None]
    llanos = [e.nombre for e in zona if z.talud_frontal and e.phi is not None and e.phi <= z.talud_frontal.beta]
    if llanos and not sin_datos:
        out.append(_sin(*datos, f"φ' no supera la inclinación del talud en: {', '.join(llanos)}. La fórmula no vale."))
    elif not sin_datos:
        filas = []
        for b in elu:
            if not b.dentro:
                filas.append((math.inf, b.V, 0.0, b.c.nombre, "la resultante cae fuera de la zapata o hay levantamiento"))
                continue
            for e in zona:
                for dren in (True, False):
                    if (e.phi if dren else e.cu) is None:
                        continue
                    r = hundimiento(z, b, e, dren)
                    Rd = r["R"] / g.gamma_Rv
                    Vd = r.get("V", b.V)
                    filas.append((_ratio(Vd, Rd), Vd, Rd, b.c.nombre,
                                  f"{e.nombre}, {'drenado' if dren else 'sin drenaje'}; "
                                  f"B'×L' = {_n(r['B'])}×{_n(r['L'])} m"))
        out.append(_comp(*datos, filas, "kN"))
    elif z.q_adm is None and z.q_Rk is None:
        out.append(_sin(*datos, f"Falta φ' o cu en: {', '.join(sin_datos)}. Tampoco hay q_Rk ni tensión admisible."))
    if z.talud_frontal:
        out.append(_sin("global", "Estabilidad global junto al talud", "EN 1997-1 §6.5.1 y §11.5.1",
                        "Hay terreno descendente: comprueba aparte la estabilidad del conjunto talud y cimentación."))
    if z.q_Rk is not None:
        filas = []
        for b in elu:
            q = b.V / math.prod(pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)) if b.dentro else math.inf
            filas.append((q * g.gamma_Rv / z.q_Rk, q, z.q_Rk / g.gamma_Rv, b.c.nombre, f"V/A' en ELU; q_Rk dividida por {_n(g.gamma_Rv)}"))
        out.append(_comp("q_Rk", "Hundimiento con q_Rk del estudio", "EN 1997-1 §6.5.2", filas, "kPa"))
    if z.q_adm is not None:
        dq = ("q_adm", "Tensión admisible", "Estudio geotécnico, σ = V/A'")
        filas = []
        for b in car:
            q = b.V / math.prod(pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)) if b.dentro else math.inf
            filas.append((q / z.q_adm, q, z.q_adm, b.c.nombre, "tensión bruta en ELS característica"))
        out.append(_comp(*dq, filas, "kPa") if filas else _sin(*dq, "No hay combinaciones ELS-car."))

    # Deslizamiento
    datos = ("deslizamiento", "Deslizamiento", "EN 1997-1 §6.5.3")
    e = estrato_en(z, z.D)
    if max(b.H for b in elu) < 1e-9:
        out.append(Comprobacion(clave=datos[0], nombre=datos[1], norma=datos[2], estado=Estado.CUMPLE,
                                Ed=0.0, unidad="kN", aprovechamiento=0.0, detalle="Sin esfuerzo horizontal."))
    elif e.phi is None and e.cu is None:
        out.append(_sin(*datos, f"Falta φ' o cu en «{e.nombre}»."))
    else:
        filas = []
        for b in elu:
            if not b.dentro:
                filas.append((math.inf if b.H > 0 else 0.0, b.H, 0.0, b.c.nombre, "sin contacto suficiente"))
                continue
            if e.phi is not None:
                delta = math.radians(e.phi * (1.0 if z.hormigonada_in_situ else 2 / 3))
                Rd = b.V * math.tan(delta) / g.gamma_Rh
                filas.append((_ratio(b.H, Rd), b.H, Rd, b.c.nombre,
                              f"drenado, δ = {_n(math.degrees(delta), 1)}°; sin c' ni empuje pasivo"))
            if e.cu is not None:
                lx, ly = pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)
                Rd = min(lx * ly * e.cu / g.gamma_Rh, 0.4 * b.V)
                filas.append((_ratio(b.H, Rd), b.H, Rd, b.c.nombre, "sin drenaje, con el límite 0,4·Vd de §6.5.3(12)"))
        out.append(_comp(*datos, filas, "kN"))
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


def _elastico_max(sigma: float, wk: float) -> tuple[float, float]:
    """(Ø máximo, separación máxima) sin cálculo directo de fisura."""
    tab = _FISURA[wk]
    if sigma <= tab[0][0]:
        return tab[0][1], tab[0][2]
    for (s0, d0, p0), (s1, d1, p1) in zip(tab, tab[1:]):
        if sigma <= s1:
            f = (sigma - s0) / (s1 - s0)
            return d0 + f * (d1 - d0), p0 + f * (p1 - p0)
    return 0.0, 0.0


class _Eje:
    """Solicitaciones envolventes y armado en una dirección."""

    def __init__(self, z: Zapata, eje: str):
        self.z, self.eje = z, eje
        self.L, self.ancho, self.c = (z.Lx, z.Ly, z.pilar_x) if eje == "x" else (z.Ly, z.Lx, z.pilar_y)
        self.xs = 0.35 * self.c                     # sección de referencia, a 0,15·c dentro de la cara
        self.M = self.M_neg = self.M_cp = self.M_ancl = 0.0
        self.comb = self.comb_neg = self.comb_cp = ""

    def flexion(self, b: _Base, plano: pr.Plano, w: float):
        for s in (1, -1):
            _, m = pr.vuelo(plano, w, self.eje, s, self.xs, self.xs)
            if m > self.M:
                self.M, self.comb = m, b.c.nombre
            if -m > self.M_neg:
                self.M_neg, self.comb_neg = -m, b.c.nombre
            # Anclaje (EN 1992-1-1 §9.8.2.2): reacción en x = h/2 desde el borde
            _, ma = pr.vuelo(plano, w, self.eje, s, self.L / 2 - self.z.h / 2, self.xs)
            self.M_ancl = max(self.M_ancl, ma)

    def flexion_cp(self, b: _Base, plano: pr.Plano, w: float):
        for s in (1, -1):
            _, m = pr.vuelo(plano, w, self.eje, s, self.xs, self.xs)
            if m > self.M_cp:
                self.M_cp, self.comb_cp = m, b.c.nombre

    def cortante(self, plano: pr.Plano, w: float, d: float) -> float:
        x = self.c / 2 + d
        return max(pr.vuelo(plano, w, self.eje, s, x, x)[0] for s in (1, -1))

    # -- armado ------------------------------------------------------------
    def d(self, phi: float) -> float:
        """Canto útil: las barras paralelas a X van en la capa inferior."""
        return self.z.h - (self.z.recubrimiento + phi * (0.5 if self.eje == "x" else 1.5)) / 1000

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
        n = math.ceil((self.ancho * 1e3 - 2 * self.z.recubrimiento - a.diametro) / a.separacion - 1e-9) + 1
        return n, n * math.pi * a.diametro ** 2 / 4

    def fisuracion(self, a: Armado) -> tuple[float, float]:
        """(aprovechamiento, σs)."""
        _, As = self.barras(a)
        sigma = self.M_cp * 1e3 / (0.9 * self.d(a.diametro) * As)
        dm, sm = _elastico_max(sigma, self.z.wk_max)
        return min(_ratio(a.diametro, dm), _ratio(a.separacion, sm)), sigma

    def anclaje(self, a: Armado) -> tuple[float, float, float, bool]:
        """(aprovechamiento, necesaria, disponible, con patilla) en mm."""
        _, As = self.barras(a)
        d = self.d(a.diametro)
        disp = min(self.z.h / 2, self.L / 2 - self.xs) * 1e3 - self.z.recubrimiento
        nec = 0.0
        for M, zb, largo in ((self.M_ancl, 0.9 * d, disp), (self.M, 0.9 * d, (self.L / 2 - self.xs) * 1e3 - self.z.recubrimiento)):
            As_n = min(M * 1e3 / (zb * self.fyd()), As)
            if As_n <= 0:
                continue
            lbd = max(anchorage_length_ec2(a.diametro, self.z.fck, self.z.fyk, As_n, As)[1], 10 * a.diametro, 100.0)
            nec = max(nec, lbd * disp / largo)      # referida a la misma longitud disponible
        if nec <= disp:
            return _ratio(nec, disp), nec, disp, False
        # Patilla: α1 = 0,7 y se cuenta el tramo vertical que cabe en el canto
        vertical = min(self.z.h * 1e3 - 2 * self.z.recubrimiento, 15 * a.diametro)
        return _ratio(0.7 * nec, disp + vertical), 0.7 * nec, disp + vertical, True

    def elegir(self) -> Armado:
        """El armado de menor área que cumple flexión, cuantía mínima, fisuración y anclaje."""
        mejor, valor = None, math.inf
        for phi in DIAMETROS:
            nec = max(self.as_flexion(self.M, self.d(phi)), self.as_min(self.d(phi)))
            for s in SEPARACIONES:
                a = Armado(diametro=phi, separacion=s)
                _, As = self.barras(a)
                if As >= nec and As < valor - 1e-6 and self.fisuracion(a)[0] <= 1 and self.anclaje(a)[0] <= 1:
                    mejor, valor = a, As
        return mejor or Armado(diametro=DIAMETROS[-1], separacion=SEPARACIONES[-1])

    def elegir_superior(self) -> Optional[ArmadoCalculado]:
        """Armadura en cara superior si el peso flecta el vuelo despegado más de lo que resiste el hormigón en masa."""
        fctd_pl = 0.8 * 0.7 * 0.30 * self.z.fck ** (2 / 3) / self.z.coeficientes.gamma_c
        if self.M_neg <= fctd_pl * 1e3 * self.ancho * self.z.h ** 2 / 6:
            return None
        for phi in DIAMETROS:
            d = self.d(phi)
            nec = max(self.as_flexion(self.M_neg, d), self.as_min(d))
            for s in SEPARACIONES:
                a = Armado(diametro=phi, separacion=s)
                n, As = self.barras(a)
                if As >= nec:
                    return ArmadoCalculado(direccion=self.eje.upper(), cara="superior", diametro=phi, separacion=s,
                                           n_barras=n, As=As, As_nec=nec, d=d)
        return None


def _hormigon(z: Zapata, elu: list[_Base], cp: list[_Base]) -> tuple[list[Comprobacion], list[ArmadoCalculado], list[str]]:
    avisos: list[str] = []
    if not all(b.dentro for b in elu):
        malo = next(b for b in elu if not b.dentro)
        motivo = f"No hay equilibrio de presiones con «{malo.c.nombre}»; antes hay que cambiar la planta."
        return [_sin(k, n, "EN 1992-1-1", motivo) for k, n in (
            ("flexion", "Flexión"), ("cortante", "Cortante"), ("punzonamiento", "Punzonamiento"))], [], avisos

    A = z.Lx * z.Ly
    w_k = peso(z) / A - subpresion(z)
    try:
        planos = [(b, pr.resolver(b.V, b.ex, b.ey, z.Lx, z.Ly), b.c.g_peso * w_k) for b in elu]
        planos_cp = [(b, pr.resolver(b.V, b.ex, b.ey, z.Lx, z.Ly), w_k) for b in cp if b.dentro]
    except ValueError as err:
        return [_sin("flexion", "Flexión", "EN 1992-1-1", str(err))], [], avisos
    if len(planos_cp) < len(cp):
        avisos.append("Hay combinaciones cuasipermanentes con la resultante fuera de la base.")

    comp: list[Comprobacion] = []
    armados: list[ArmadoCalculado] = []
    ejes = (_Eje(z, "x"), _Eje(z, "y"))
    puestos: list[Armado] = []
    for eje in ejes:
        E, k = eje.eje.upper(), eje.eje
        for t in planos:
            eje.flexion(*t)
        for t in planos_cp:
            eje.flexion_cp(*t)
        a = (z.armado_x if k == "x" else z.armado_y) or eje.elegir()
        puestos.append(a)
        n, As = eje.barras(a)
        d = eje.d(a.diametro)
        nec, minimo = eje.as_flexion(eje.M, d), eje.as_min(d)
        u_an, l_nec, l_disp, patilla = eje.anclaje(a)
        armados.append(ArmadoCalculado(direccion=E, diametro=a.diametro, separacion=a.separacion, n_barras=n, As=As,
                                       As_nec=max(nec, minimo) if math.isfinite(nec) else minimo, d=d, patilla=patilla))
        txt = armados[-1].texto
        xb = As * eje.fyd() / (eje.ancho * 1e3 * eje.fcd())          # profundidad del bloque, mm
        zb = min(d * 1e3 - xb / 2, 0.95 * d * 1e3)
        MRd = min(As * eje.fyd() * zb / 1e6, 0.295 * eje.ancho * d ** 2 * eje.fcd() * 1e3)
        comp.append(_comp(f"flexion_{k}", f"Flexión, barras según {E}", "EN 1992-1-1 §6.1 y §9.8.2",
                          [(_ratio(eje.M, MRd), eje.M, MRd, eje.comb, txt)], "kN·m"))
        comp.append(_comp(f"cuantia_{k}", f"Cuantía mínima según {E}", "EN 1992-1-1 §9.2.1.1",
                          [(minimo / As, minimo / 100, As / 100, "", f"Ed = mínima, Rd = dispuesta; {txt}")], "cm²"))
        filas = []
        rho = min(As / (eje.ancho * d * 1e6), 0.02)
        kk = min(1 + math.sqrt(0.2 / d), 2.0)
        vc = max(0.18 / z.coeficientes.gamma_c * kk * (100 * rho * z.fck) ** (1 / 3), 0.035 * kk ** 1.5 * math.sqrt(z.fck))
        VRd = vc * eje.ancho * d * 1e3
        for b, plano, w in planos:
            V = max(eje.cortante(plano, w, d), 0.0)
            filas.append((V / VRd, V, VRd, b.c.nombre, "a un canto útil de la cara del pilar"))
        comp.append(_comp(f"cortante_{k}", f"Cortante según {E}", "EN 1992-1-1 §6.2.2", filas, "kN"))
        comp.append(_comp(f"anclaje_{k}", f"Anclaje según {E}", "EN 1992-1-1 §8.4 y §9.8.2.2",
                          [(u_an, l_nec, l_disp, eje.comb, "con patilla" if patilla else "prolongación recta")], "mm"))
        if planos_cp:
            u, sigma = eje.fisuracion(a)
            comp.append(_comp(f"fisuracion_{k}", f"Fisuración según {E}", "EN 1992-1-1 §7.3.3",
                              [(u, sigma, math.inf, eje.comb_cp, f"control indirecto, wk = {_n(z.wk_max, 1)} mm; Ed = σs")], "MPa"))
        else:
            comp.append(_sin(f"fisuracion_{k}", f"Fisuración según {E}", "EN 1992-1-1 §7.3.3", "No hay combinaciones ELS-cp."))
        sup = eje.elegir_superior()
        if sup:
            armados.append(sup)
            avisos.append(f"Hay despegue con tracción en la cara superior según {E}: hace falta {sup.texto} arriba "
                          f"(M = {eje.M_neg:.0f} kN·m).")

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
    filas, filas0 = [], []
    for b in elu:
        if b.c.N <= 0:
            continue
        p = punching_shear_check(pad, col, b.c.N, z.fck, rho_x, rho_y, dm, z.coeficientes.gamma_c,
                                 Mx_kNm=b.c.Mx, My_kNm=b.c.My)
        filas.append((p.utilization, p.tau_sd, p.tau_rd_scaled_kPa, b.c.nombre,
                      f"perímetro a {_n(p.a_crit_m)} m de la cara, β = {_n(p.beta)}"))
        v0 = p.beta * b.c.N / (u0 * dm)
        filas0.append((v0 / vmax, v0, vmax, b.c.nombre, "tensión máxima en el perímetro del pilar"))
    if filas:
        comp.append(_comp("punzonamiento", "Punzonamiento", "EN 1992-1-1 §6.4.4(2)", filas, "kPa"))
        comp.append(_comp("biela", "Punzonamiento en la cara del pilar", "EN 1992-1-1 §6.4.5(3)", filas0, "kPa"))
    if any(b.c.N < 0 for b in elu):
        avisos.append("Hay combinaciones con el pilar traccionado: el arranque del pilar no se comprueba.")
    return comp, armados, avisos


def comprobar(z: Zapata) -> Resultado:
    """Comprueba la zapata con todas las combinaciones y elige el armado si no se ha dado."""
    combs = generar(z)
    elu, car, cp = ([_Base(z, c) for c in combs[k]] for k in ("ELU", "ELS-car", "ELS-cp"))
    comp = _geotecnia(z, elu, car) + [_asiento(z, car)]
    c2, armados, avisos = _hormigon(z, elu, cp)
    vuelo_max = max((z.Lx - z.pilar_x) / 2, (z.Ly - z.pilar_y) / 2)
    if vuelo_max > 3 * z.h:
        avisos.append(f"Vuelo de {_n(vuelo_max)} m, más de 3 cantos: la hipótesis de zapata rígida no es fiable.")
    if z.D < z.h:
        avisos.append("La zapata sobresale del terreno (D < h).")
    if len({e.nombre for e in estratos_influencia(z)}) > 1:
        avisos.append("Hay varios estratos bajo la zapata: el hundimiento se comprueba con cada uno como si fuera "
                      "homogéneo desde la base y se toma el peor, lo que queda del lado de la seguridad.")
    return Resultado(zapata=z, comprobaciones=comp + c2, armados=armados, avisos=avisos,
                     n_combinaciones=sum(len(v) for v in combs.values()))


def dimensionar(z: Zapata, relacion: Optional[float] = None, paso: float = 0.10, L_max: float = 8.0,
                h_min: float = 0.40, h_max: float = 1.50) -> Resultado:
    """Busca la zapata de menor volumen que cumple, conservando la proporción Lx/Ly (``relacion``; por defecto, la dada).

    Las comprobaciones sin datos no bloquean la búsqueda, pero el resultado queda
    marcado INCOMPLETO. Lanza ``ValueError`` si nada cumple dentro de los límites.
    """
    rel = relacion or z.Lx / z.Ly
    red = lambda v: round(math.ceil(v / paso - 1e-9) * paso, 3)      # noqa: E731
    mejor: Optional[Zapata] = None
    vol = math.inf
    motivo = ""
    combs = generar(z)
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
            t = z.model_copy(update=dict(Lx=Lx, Ly=Ly, h=h))
            elu, car = ([_Base(t, c) for c in combs[k]] for k in ("ELU", "ELS-car"))
            geo = _geotecnia(t, elu, car) + [_asiento(t, car)]
            falla = [c for c in geo if c.estado is Estado.NO_CUMPLE]
            if falla:
                motivo = falla[0].nombre
                continue
            r = comprobar(t)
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
    return comprobar(mejor)


__all__ = ["comprobar", "dimensionar", "hundimiento", "tension_efectiva", "subpresion", "peso", "estratos_influencia"]
