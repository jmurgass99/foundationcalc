"""Comprobación completa de un muro en ménsula.

Empujes, deslizamiento, hundimiento, vuelco y esfuerzos: ``CantileverWallDesigner``
(EN 1997-1 DA-2) y, con el CTE DB SE-C, ``muros.cte``. Estabilidad global: Bishop con DA-3. Hormigón: EN 1992-1-1
§6.1, §6.2.2, §7.3.3, §8.4, §9.2.1.1 y §9.6.
"""

from __future__ import annotations

import math
import operator
from typing import Optional

from ..codes.eurocode7 import DesignApproach, EC7PartialFactors, LimitState, NationalAnnex, PartialFactorSet
from ..core.material import Concrete
from ..core.soil import SoilLayer
from ..design.reinforcement import anchorage_length_ec2
from ..design.retaining_wall import CantileverWallDesigner, CantileverWallGeometry, RetainingWallLoading
from ..zapatas import fisura
from ..zapatas.calculo import DIAMETROS, GAMMA_W, PROF_INFLUENCIA, SEPARACIONES, _comp, _n, _ratio, _sin, alfa_patilla, capa_profunda, origen_phi_base, phi_base, separacion_barras, texto_fisura
from ..zapatas.hundimiento_cte import neta_profunda
from ..zapatas.modelo import Armado, Comprobacion, Estado, Estrato
from .modelo import ArmadoMuro, Muro, ResultadoMuro
from .terreno import FaltaDato, asientos, estabilidad_global

DIAM_REPARTO = 12.0                                  # mm que ocupan las barras cruzadas de la capa exterior


class _Disenador(CantileverWallDesigner):
    """El motor de empujes con los coeficientes editables del muro."""

    def __init__(self, m: Muro, e: Estrato, drenado: bool, hormigon: bool = False):
        def capa(x: Estrato, phi: float) -> SoilLayer:
            return SoilLayer(name=x.nombre, thickness=x.espesor, friction_angle=phi, cohesion=x.c,
                             undrained_shear_strength=x.cu, unit_weight=x.gamma, saturated_unit_weight=x.gamma_sat)

        super().__init__(
            CantileverWallGeometry(H=m.H, stem_top=m.e_coronacion, stem_bottom=m.e_base, toe=m.puntera, heel=m.talon,
                                   base_thickness=m.canto, embedment_front=m.tierras_puntera),
            RetainingWallLoading(
                backfill=capa(m.relleno, m.relleno.phi), foundation_soil=capa(e, e.phi or 0.0),
                surcharge_q=m.sobrecarga, water_height=m.agua_trasdos, water_height_front=m.agua_delante,
                water_depth_below_base=m.freatico_bajo_base, front_unit_weight=m.estratos[0].gamma,
                backfill_slope_deg=m.talud, drained_design=drenado, use_coulomb=False),
            Concrete(fck=m.fck, unit_weight=m.gamma_hormigon),
            design_approach=DesignApproach(m.enfoque), include_passive_in_front=m.pasivo and e is m.estratos[0] and drenado)
        self.m, self.hormigon = m, hormigon
        self.min_pressure_ratio = 0.25          # CTE DB SE-C 6.2.5(9)
        if m.talud_frontal:
            self.front_slope = (m.talud_frontal.angulo, m.talud_frontal.q)

    def _pf(self, limit_state: LimitState) -> EC7PartialFactors:
        g = self.m.coeficientes
        if limit_state == LimitState.EQU:
            a = PartialFactorSet(gamma_G_unfav=g.equ_G_dst, gamma_G_fav=g.equ_G_stb, gamma_Q_unfav=g.equ_Q_dst)
            s = PartialFactorSet(gamma_phi=1.25, gamma_c=1.25, gamma_cu=1.40)
        else:
            a = PartialFactorSet(gamma_G_unfav=g.gamma_G, gamma_G_fav=g.gamma_G_fav_hormigon if self.hormigon else g.gamma_G_fav, gamma_Q_unfav=g.gamma_Q)
            s = PartialFactorSet()
        return EC7PartialFactors(design_approach=self.da, limit_state=limit_state, actions=a, soil=s,
                                 resistance=PartialFactorSet(gamma_Rv=g.gamma_Rv, gamma_Rh=g.gamma_Rh, gamma_Re=g.gamma_Re),
                                 annex=NationalAnnex.SPAIN)


# ------------------------------------------------------------------- terreno
def _profundos(m: Muro, casos: list, cte: bool = False) -> list[Comprobacion]:
    """Estratos que empiezan bajo la zona de influencia, con la carga repartida 2:1 hasta su techo."""
    datos = (("hundimiento_profundo_cte", "Hundimiento de estratos profundos (CTE)", "CTE DB SE-C Tabla 2.1, zapata equivalente") if cte else
             ("hundimiento_profundo", "Hundimiento de estratos profundos", "EN 1997-1 §6.5.2, zapata equivalente"))
    zw = 0.0 if m.agua_trasdos > 0 else m.freatico_bajo_base if m.freatico_bajo_base is not None else math.inf
    s0 = max(m.estratos[0].gamma * m.D - GAMMA_W * m.agua_delante, 0.0)
    xi, q0 = (m.talud_frontal.angulo, m.talud_frontal.q) if m.talud_frontal else (0.0, s0)
    filas, sin, t, q = [], [], 0.0, q0
    for e in m.estratos:
        if t >= PROF_INFLUENCIA * m.B - 1e-9:
            for a in casos:
                b = m.B - 2 * abs(a.e_x)
                if a.V_d <= 0 or b <= 0:
                    continue
                B = b + t
                ds = max(a.V_d - s0 * b, 0.0) / B
                if e.phi is None and e.cu is None:
                    if ds >= 0.2 * q and e.nombre not in sin:
                        sin.append(e.nombre)
                    continue
                for dren in (True, False):
                    if (e.phi if dren else e.cu) is None:
                        continue
                    g = (e.gamma_sat or e.gamma) - GAMMA_W if dren and zw < t + B else e.gamma
                    if cte:
                        Ed, Rd = ds, neta_profunda(ds, B, 1000.0, a.H_d * 1000.0, 0.0, q, g, m.coeficientes.cte_Rv, xi=xi,
                                                   **(dict(c=e.c, phi=e.phi) if dren else dict(cu=e.cu)))
                    else:
                        Ed, Rd = capa_profunda(ds, B, 1000.0 * B, B, a.H_d, e, dren, q, g, m.coeficientes.gamma_Rv, xi)
                    filas.append((_ratio(Ed, Rd), Ed, Rd, "característica" if cte else m.enfoque, f"{e.nombre}, {'con' if dren else 'sin'} drenaje, a {_n(t)} m bajo la "
                                  "base; reparto 2:1, tensiones netas"))
        seco = min(max(zw - t, 0.0), e.espesor)
        q += e.gamma * seco + ((e.gamma_sat - GAMMA_W) * (e.espesor - seco) if e.espesor > seco else 0.0)
        t += e.espesor
    c = _comp(*datos, filas, "kPa") if filas else None
    if sin and m.q_Rk is None and not (c and c.estado is Estado.NO_CUMPLE):
        return [_sin(*datos, f"Falta φ' o cu en: {', '.join(sin)}. Le llega más del 20 % de su tensión efectiva.")]
    return [c] if c else []


def _geotecnia(m: Muro) -> list[Comprobacion]:
    """Con el criterio «envolvente», EN 1997-1 y CTE; con «cte», del EN 1997-1 solo queda la excentricidad."""
    d0 = _Disenador(m, m.estratos[0], True)
    criterio = m.coeficientes.criterio_equilibrio
    out = [_vuelco(d0)] if criterio != "cte" else []
    casos = [d0._factored_actions(*c) for c in d0._cases()]
    emax = max(abs(a.e_x) for a in casos)
    out.append(_comp("excentricidad", "Excentricidad", "EN 1997-1 §6.5.4",
                     [(emax / (m.B / 3), emax, m.B / 3, "", "límite B/3 con acciones de cálculo")], "m"))

    if criterio != "cte":
        out += _resistencia(m, d0, casos)
    if criterio != "ec7":
        from . import cte
        out += cte.comprobaciones(m)
    return out


def _resistencia(m: Muro, d0: _Disenador, casos: list) -> list[Comprobacion]:
    """Hundimiento y deslizamiento con EN 1997-1."""
    out: list[Comprobacion] = []
    base = m.estratos[0]
    # Hundimiento con cada estrato de la zona de influencia
    datos = ("hundimiento", "Hundimiento", "EN 1997-1 Anexo D")
    filas, sin, techo = [], [], 0.0
    for i, e in enumerate(m.estratos):
        if techo < PROF_INFLUENCIA * m.B - 1e-9:
            if e.phi is None and e.cu is None:
                sin.append(e.nombre)
            for drenado in (True, False):
                if (e.phi if drenado else e.cu) is None:
                    continue
                r = _Disenador(m, e, drenado).check()
                b = m.B - 2 * abs(r.bearing_actions.e_x)
                filas.append((r.bearing_utilization, r.bearing_q_Ed, r.bearing_q_Rd, m.enfoque,
                              f"{e.nombre}, {'con' if drenado else 'sin'} drenaje; B' = {_n(max(b, 0))} m"))
        techo += e.espesor
    llanos = [e.nombre for e in m.estratos if m.talud_frontal and e.phi is not None and e.phi <= m.talud_frontal.beta]
    c = _comp(*datos, filas, "kPa") if filas else None
    if llanos:
        out.append(_sin(*datos, f"φ' no supera la inclinación del talud de delante en: {', '.join(llanos)}. La fórmula no vale."))
    elif c and (c.estado is Estado.NO_CUMPLE or not sin):    # un estrato sin datos no tapa a otro que falla
        out.append(c)
    elif m.q_Rk is None:
        out.append(_sin(*datos, f"Falta φ' o cu en: {', '.join(sin)}. Tampoco hay q_Rk."))
    elif c:
        c.detalle += f"; sin datos de {', '.join(sin)}, que queda cubierto por q_Rk"
        out.append(c)
    if not llanos:
        out += _profundos(m, casos)
    if m.q_Rk is not None:
        gR, filas = m.coeficientes.gamma_Rv, []
        # Presión total: también sin descontar la subpresión
        for a in casos + [d0._factored_actions(c[0], 0.0, c[2]) for c in d0._cases() if m.agua_trasdos > 0]:
            b = m.B - 2 * abs(a.e_x)
            q = a.V_d / b if b > 0 and a.V_d > 0 else math.inf
            filas.append((q * gR / m.q_Rk, q, m.q_Rk / gR, "DA2", f"V/B' en ELU, presión total; q_Rk dividida por {_n(gR)}; B' = {_n(max(b, 0))} m"))
        out.append(_comp("q_Rk", "Hundimiento con q_Rk del estudio", "EN 1997-1 §6.5.2", filas, "kPa"))

    datos = ("deslizamiento", "Deslizamiento", "EN 1997-1 §6.5.3")
    filas = []
    for drenado in (True, False):
        if (base.phi if drenado else base.cu) is None:
            continue
        # La cohesión efectiva no se cuenta (remoldeo bajo la base)
        r = _Disenador(m, base.model_copy(update={"c": 0.0, "phi": phi_base(base) if drenado else base.phi}), drenado)
        r.include_passive = m.pasivo and drenado
        r = r.check()
        filas.append((r.sliding_utilization, r.sliding_H_Ed, r.sliding_H_Rd, "",
                      "con drenaje; sin c'" + (", con pasivo" if m.pasivo else "")
                      + f"; δ = {_n(phi_base(base), 1)}°" + origen_phi_base(base) if drenado
                      else "sin drenaje, con el límite 0,4·Vd"))
    out.append(_comp(*datos, filas, "kN/m") if filas else _sin(*datos, f"Falta φ' o cu en «{base.nombre}»."))
    return out


def _vuelco(d: _Disenador) -> Comprobacion:
    u = d._overturning()
    return Comprobacion(clave="vuelco", nombre="Vuelco (EQU)", norma="EN 1997-1 §2.4.7.2",
                        estado=Estado.CUMPLE if u <= 1 + 1e-9 else Estado.NO_CUMPLE, aprovechamiento=u,
                        detalle="M desestabilizador entre estabilizador, respecto al borde de la puntera")


def _global(m: Muro) -> tuple[Comprobacion, Optional[object]]:
    datos = ("global", "Estabilidad global", "EN 1997-1 §11.5.1, DA-3")
    try:
        r, sit = estabilidad_global(m)
    except FaltaDato as err:
        return _sin(*datos, str(err)), None
    return _comp(*datos, [(1 / r.F, 1.0, r.F, sit, f"Bishop, círculo con centro ({_n(r.xc)}; {_n(r.yc)}) y R = {_n(r.R)} m; "
                           f"γM = {_n(m.coeficientes.gamma_M_global)}; Rd = F con valores de cálculo")], ""), r


def _asiento(m: Muro) -> list[Comprobacion]:
    da, dg = ("asiento", "Asiento", "EN 1997-1 §6.6.2"), ("giro", "Giro de la zapata", "EN 1997-1 §2.4.8")
    d = _Disenador(m, m.estratos[0], True)
    filas, giros = [], []
    for q in ({False, True} if m.sobrecarga > 0 else {False}):
        a = d._factored_actions(None, None, q, factors=(1.0, 1.0))
        comb = "ELS característica" + (", sobrecarga también sobre el talón" if q else "")
        if a.V_d <= 0 or abs(a.e_x) >= m.B / 2:
            filas.append((math.inf, math.inf, m.asiento_limite, comb, "resultante fuera de la base"))
            giros.append((math.inf, math.inf, m.giro_limite * 1000, comb, "resultante fuera de la base"))
            continue
        n = 20
        try:
            s1, s2, z = asientos(m, [d._contact_pressure(a, (i + 0.5) * m.B / n) for i in range(n)])
        except FaltaDato as err:
            return [_sin(*da, str(err)), _sin(*dg, str(err))]
        s, g = max(s1, s2), abs(s1 - s2) / m.B
        filas.append((s / m.asiento_limite, s, m.asiento_limite, comb,
                      f"elástico, hasta {_n(z, 1)} m bajo la base; sin consolidación; puntera {_n(s1, 1)}, talón {_n(s2, 1)} mm"))
        giros.append((g / 1000 / m.giro_limite, g, m.giro_limite * 1000, comb,
                      "hacia delante" if s1 > s2 else "hacia el trasdós"))
    return [_comp(*da, filas, "mm"), _comp(*dg, giros, "mm/m")]


# ------------------------------------------------------------------ hormigón
class _Banda:
    """Sección de 1 m de ancho con su armadura de tracción."""

    def __init__(self, m: Muro, h: float, rec: float, cruzada: float, M: float, V: float, M_cp: float, alzado: bool = False):
        self.m, self.h, self.rec, self.cruzada, self.alzado = m, h, rec, cruzada, alzado
        self.M, self.V, self.M_cp = M, V, M_cp           # kN·m/m, kN/m, kN·m/m

    def d(self, phi: float) -> float:
        return self.h - (self.rec + self.cruzada + phi / 2) / 1000

    @property
    def fyd(self) -> float:
        return self.m.fyk / self.m.coeficientes.gamma_s

    @property
    def fcd(self) -> float:
        return self.m.coeficientes.alpha_cc * self.m.fck / self.m.coeficientes.gamma_c

    def as_min(self, d: float) -> float:
        """mm²/m: EN 1992-1-1 §9.2.1.1 y no fragilidad W·fctm,fl/(z·fyd) del Código Estructural."""
        fctm = 0.30 * self.m.fck ** (2 / 3)
        fl = max(1.6 - self.h, 1.0) * fctm
        minimo = max(0.26 * fctm / self.m.fyk * d * 1e6, 0.0013 * d * 1e6,
                     self.h ** 2 / 6 * 1e9 * fl / (0.9 * d * 1e3 * self.fyd))
        if self.alzado:
            # Cara traccionada: 60 % del 2 por mil (Código Estructural, A19 9.6.2) y 0,04·Ac·fcd/fyd (AN 9.6.2)
            minimo = max(minimo, 0.0012 * self.h * 1e6, 0.04 * self.h * 1e6 * self.fcd / self.fyd)
        return minimo

    def as_flexion(self, d: float) -> float:
        mu = self.M / (d ** 2 * self.fcd * 1e3)
        if mu > 0.295:                                   # x/d ≈ 0,45
            return math.inf
        zb = min(d / 2 * (1 + math.sqrt(1 - 2 * mu)), 0.95 * d)
        return self.M / (zb * self.fyd) * 1e3

    def MRd(self, As: float, d: float) -> float:
        x = As * self.fyd / (1e3 * self.fcd)
        return min(As * self.fyd * min(d * 1e3 - x / 2, 950 * d) / 1e6, 0.295 * d ** 2 * self.fcd * 1e3)

    def VRd(self, As: float, d: float) -> float:
        k = min(1 + math.sqrt(0.2 / d), 2.0)
        rho = min(As / (d * 1e6), 0.02)
        return max(0.18 / self.m.coeficientes.gamma_c * k * (100 * rho * self.m.fck) ** (1 / 3),
                   0.035 * k ** 1.5 * math.sqrt(self.m.fck)) * d * 1e3

    def fisuracion(self, a: Armado, As: float) -> tuple[float, float, float]:
        """(tensión del acero, tensión máxima admisible en MPa, abertura en mm)."""
        d = self.d(a.diametro)
        sigma = self.M_cp * 1e3 / (0.9 * d * As)
        w = fisura.seccion(a.diametro, a.separacion, As, self.h, d, self.m.fck)
        return sigma, w.sigma_max(self.m.wk_max), w.abertura(sigma)

    def anclaje(self, a: Armado, As: float, recta: float, patilla: float, adherencia: bool) -> tuple[float, float, float, bool]:
        """(aprovechamiento, necesaria, disponible, con patilla) en mm, con la tensión real de la barra."""
        nec = min(self.M * 1e3 / (0.9 * self.d(a.diametro) * self.fyd), As)
        if nec <= 0:
            return 0.0, 0.0, recta, False
        lbd = anchorage_length_ec2(a.diametro, self.m.fck, self.m.fyk, nec, As, good_bond=adherencia)[1]
        if lbd <= recta:
            return lbd / recta, lbd, recta, False
        lbd = anchorage_length_ec2(a.diametro, self.m.fck, self.m.fyk, nec, As,
                                   alfa_patilla(a.diametro, a.separacion - a.diametro, self.rec) < 1, adherencia)[1]
        return lbd / (recta + patilla), lbd, recta + patilla, True

    def elegir(self, ancla: tuple[float, float, bool]) -> Armado:
        """El armado de menor área que cumple flexión, mínima, cortante, fisuración y anclaje."""
        mejor, valor = None, math.inf
        for phi in DIAMETROS:
            d = self.d(phi)
            nec = max(self.as_flexion(d), self.as_min(d))
            for s in SEPARACIONES:
                As = math.pi * phi ** 2 / 4 * 1000 / s
                a = Armado(diametro=phi, separacion=s)
                if (nec <= As < valor - 1e-6 and self.V <= self.VRd(As, d) and operator.le(*self.fisuracion(a, As)[:2])
                        and self.anclaje(a, As, *ancla)[0] <= 1):
                    mejor, valor = a, As
        return mejor or Armado(diametro=DIAMETROS[-1], separacion=SEPARACIONES[-1])


def _reparto(posicion: str, As: float, nota: str) -> ArmadoMuro:
    """Barra mínima que da ``As`` (mm²/m) con separación de hasta 300 mm."""
    for phi in (8, 10, 12, 16, 20):
        for s in (300, 250, 200, 150, 100):
            if math.pi * phi ** 2 / 4 * 1000 / s >= As and (phi >= 10 or s <= 200):
                return ArmadoMuro(posicion=posicion, diametro=phi, separacion=s, As_nec=As, nota=nota)
    return ArmadoMuro(posicion=posicion, diametro=25, separacion=100, As_nec=As, nota=nota)


def _hormigon(m: Muro) -> tuple[list[Comprobacion], list[ArmadoMuro]]:
    norma = "EN 1992-1-1"
    d = _Disenador(m, m.estratos[0], True, hormigon=True)
    casos = [(c, d._factored_actions(*c)) for c in d._cases()]
    cp = [(q, d._factored_actions(None, None, q, factors=(1.0, m.psi2)))
          for q in ((False, True) if m.sobrecarga > 0 else (False,))]
    if any(a.V_d <= 0 or abs(a.e_x) >= m.B / 2 for _, a in casos + cp):
        motivo = "La resultante sale de la base; antes hay que cambiar la zapata."
        return [_sin("zapata_hormigon", "Hormigón", norma, motivo)], []

    # Secciones de la zapata: talón en la cara del alzado, puntera a un canto útil para cortante
    d0 = m.canto - (m.recubrimiento_zapata + 8) / 1000
    sup, inf, sup_cp, inf_cp, V_tal, V_pun = 0.0, 0.0, 0.0, 0.0, 0.0, 0.0
    for c, a in casos:
        Mh, Vh = d._slab_section(a, *c, "heel")
        Mt, _ = d._slab_section(a, *c, "toe")
        sup, inf = max(sup, Mh, -Mt), max(inf, Mt, -Mh)
        V_tal, V_pun = max(V_tal, abs(Vh)), max(V_pun, abs(d._slab_section(a, *c, "toe", d0)[1]))
    for q, a in cp:
        Mh, _ = d._slab_section(a, 1.0, 1.0, q, "heel", gQ=m.psi2)
        Mt, _ = d._slab_section(a, 1.0, 1.0, q, "toe", gQ=m.psi2)
        sup_cp, inf_cp = max(sup_cp, Mh, -Mt), max(inf_cp, Mt, -Mh)
    M_alz, V_alz = d._stem_forces()
    M_alz_cp, _ = d._stem_forces((1.0, m.psi2))
    if m.sismo:
        from . import sismo
        e = sismo.esfuerzos(m, d0)
        M_alz, V_alz, sup, inf = max(M_alz, e["M_alz"]), max(V_alz, e["V_alz"]), max(sup, e["sup"]), max(inf, e["inf"])
        V_tal, V_pun = max(V_tal, e["V_tal"]), max(V_pun, e["V_pun"])

    rz = m.recubrimiento_zapata
    vert = m.canto * 1e3 - 2 * rz
    # (recta disponible, patilla disponible, buena adherencia)
    a_alz = (m.canto * 1e3 - rz - 25, (m.puntera + m.e_base) * 1e3 - rz, True)
    a_sup = (min(m.talon, m.puntera + m.e_base) * 1e3 - rz, vert, m.canto * 1e3 - rz <= 250)
    a_inf = (max(m.puntera, 0.0) * 1e3 - rz, vert, True)
    bandas = [
        ("alzado", "Alzado, vertical trasdós", _Banda(m, m.e_base, m.recubrimiento, DIAM_REPARTO, M_alz, V_alz, M_alz_cp, True),
         a_alz, m.armado_alzado, "en el arranque del alzado"),
        ("superior", "Zapata, transversal superior", _Banda(m, m.canto, rz, 0.0, sup, V_tal, sup_cp),
         a_sup, m.armado_superior, "talón, en la cara del alzado"),
    ]
    if m.puntera > 0 or inf > 0:
        bandas.append(("inferior", "Zapata, transversal inferior", _Banda(m, m.canto, rz, 0.0, inf, V_pun, inf_cp),
                       a_inf, m.armado_inferior, "puntera; el cortante, a un canto útil"))
    comp: list[Comprobacion] = []
    arm: list[ArmadoMuro] = []
    for k, nombre, b, ancla, dado, donde in bandas:
        a = dado or b.elegir(ancla)
        As = math.pi * a.diametro ** 2 / 4 * 1000 / a.separacion
        dd = b.d(a.diametro)
        minimo, nec = b.as_min(dd), b.as_flexion(dd)
        u, l_nec, l_disp, patilla = b.anclaje(a, As, *ancla)
        nota = "con patilla" if patilla else ""
        if k == "alzado":
            if patilla:
                nota = f"patilla de {max(math.ceil((l_nec - ancla[0]) / 50) * 50, 10 * a.diametro):.0f} mm en la zapata"
            l_rqd = anchorage_length_ec2(a.diametro, m.fck, m.fyk)[0]
            solapo = max(1.5 * l_rqd * min(nec / As, 1.0), 0.45 * l_rqd, 15 * a.diametro, 200.0)
            nota += ("; " if nota else "") + f"solapo de esperas {math.ceil(solapo / 50) * 50:.0f} mm"
        arm.append(ArmadoMuro(posicion=nombre, diametro=a.diametro, separacion=a.separacion,
                              As_nec=max(minimo, nec) if math.isfinite(nec) else minimo, d=dd, nota=nota))
        t, MRd, VRd = arm[-1].texto, b.MRd(As, dd), b.VRd(As, dd)
        comp.append(_comp(f"flexion_{k}", f"Flexión: {nombre}", f"{norma} §6.1", [(b.M / MRd, b.M, MRd, "", f"{t}; {donde}")], "kN·m/m"))
        comp.append(_comp(f"cuantia_{k}", f"Cuantía mínima: {nombre}", f"{norma} §{'9.6.2' if b.alzado else '9.2.1.1'}",
                          [(minimo / As, minimo / 100, As / 100, "", "Ed = mínima, Rd = dispuesta")], "cm²/m"))
        comp.append(_comp(f"cortante_{k}", f"Cortante: {nombre}", f"{norma} §6.2.2",
                          [(b.V / VRd, b.V, VRd, "", f"sin cercos; {donde}")], "kN/m"))
        if dado:
            comp.append(separacion_barras(f"separacion_{k}", f"Separación de barras: {nombre}", [(a.diametro, a.separacion)], b.h))
        sigma, lim, wk = b.fisuracion(a, As)
        comp.append(_comp(f"fisuracion_{k}", f"Fisuración: {nombre}", f"{norma} §7.3.4",
                          [(sigma / lim, sigma, lim, "ELS cuasipermanente", texto_fisura(wk, m.wk_max))], "MPa"))
        comp.append(_comp(f"anclaje_{k}", f"Anclaje: {nombre}", f"{norma} §8.4",
                          [(u, l_nec, l_disp, "", "con patilla" if patilla else "prolongación recta")], "mm"))
    Ac = m.e_base * 1e6
    As_v = arm[0].As
    horiz = max(m.rho_horizontal * Ac, 0.001 * Ac, 0.25 * As_v) / 2
    arm.append(_reparto("Alzado, vertical intradós", 0.001 * Ac, "mínima, §9.6.2"))
    arm.append(_reparto("Alzado, horizontal en cada cara", horiz, f"cuantía total {_n(m.rho_horizontal * 1000, 1)} por mil, AN 9.6.3"))
    for a in arm[1:len(bandas)]:
        arm.append(_reparto(a.posicion.replace("transversal", "longitudinal"), 0.2 * a.As, "20 % de la transversal"))
    return comp, arm


def comprobar_muro(m: Muro) -> ResultadoMuro:
    """Comprueba el muro y elige el armado que no se haya dado."""
    glob, circulo = _global(m)
    c_h, armados = _hormigon(m)
    d = _Disenador(m, m.estratos[0], True)
    fuera = ("No se comprueban", "Sin peso")
    avisos = [a for a in d._avisos() if not a.startswith(fuera)]
    if m.agua_trasdos == 0:
        avisos.append("Trasdós drenado: el cálculo solo vale si el drenaje se proyecta y se mantiene.")
    if any(e.cu is not None for e in m.estratos):
        avisos.append("Hay suelo con cu: el asiento por consolidación no está incluido.")
    fondo = sum(e.espesor for e in m.estratos)
    if fondo < PROF_INFLUENCIA * m.B - 1e-9:
        avisos.append(f"El terreno definido llega a {_n(fondo, 1)} m bajo la base y la zona de influencia a {_n(PROF_INFLUENCIA * m.B, 1)} m: "
                      f"se ha prolongado «{m.estratos[-1].nombre}» sin que haya reconocimiento a esa profundidad.")
    if m.relleno_fino:
        avisos.append("Relleno de limo o arcilla: todo el cálculo, también el armado, usa el empuje activo. El CTE DB SE-C 6.2.5 pide un coeficiente "
                      "de empuje no inferior a 1, así que el empuje real puede ser mayor.")
        if m.tipo_relleno == "granular":
            avisos.append("El relleno se declara granular, pero tiene c' o cu: se trata como limo o arcilla.")
    elif m.tipo_relleno is None:
        avisos.append("No se ha dicho si el relleno es granular o de limo o arcilla: el cálculo usa el empuje activo, que en limos y arcillas se queda corto.")
    if m.relleno.c > 0:
        avisos.append("La cohesión del relleno reduce el empuje, con grieta de tracción seca. Si la grieta puede llenarse de agua, "
                      "o el relleno se remueve al ponerlo, quítala.")
    if any(e.c > 0 for e in [m.relleno, *m.estratos]):
        avisos.append("Se cuenta cohesión efectiva en empuje, hundimiento o estabilidad global; no en deslizamiento.")
    from . import sismo
    avisos += sismo.avisos(m)
    return ResultadoMuro(muro=m, comprobaciones=_geotecnia(m) + [glob] + _asiento(m) + sismo.comprobaciones(m) + c_h, armados=armados,
                         avisos=avisos, circulo=circulo)


__all__ = ["comprobar_muro"]
