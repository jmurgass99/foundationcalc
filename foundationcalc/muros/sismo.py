"""Muro en situación sísmica: EN 1998-5 §7.3.2, §4.1.3.3 y Anexo E (Mononobe-Okabe), trasdós drenado.

Bloque formado por el muro y las tierras sobre el talón. Empuje en el plano vertical del extremo del talón, paralelo al
relleno, como en la situación estática. Materiales minorados (EN 1998-5 §3.1), sin coeficientes en las acciones.
"""

from __future__ import annotations

import math
from typing import Iterator, NamedTuple

from ..analysis.global_stability import aviso_del_fondo, depende_del_fondo
from ..codes.eurocode7 import EC7PartialFactors, LimitState, NationalAnnex, PartialFactorSet
from ..design.retaining_wall import WallActionResult
from ..zapatas.calculo import PROF_INFLUENCIA, _comp, _n, _ratio, _sin, origen_phi_base, phi_base
from ..zapatas.modelo import Comprobacion, Estado, Estrato
from ..zapatas.sismo import F_cohesivo, F_granular, inercia
from .calculo import _Disenador
from .modelo import Muro
from .terreno import FaltaDato, estabilidad_global, tope

AGUA = "Hay agua en el trasdós: el empuje sísmico con agua (EN 1998-5, E.6 y E.7) no está programado."


def mononobe_okabe(phi_d: float, delta_d: float, beta: float, theta: float) -> float:
    """K activo sobre un plano vertical, EN 1998-5 ec. (E.2) y (E.3). Grados. ``beta``: inclinación del relleno."""
    f, d, b, t = (math.radians(v) for v in (phi_d, delta_d, beta, theta))
    num, den = math.cos(f - t) ** 2, math.cos(t) * math.cos(t + d)
    if b > f - t:
        return num / den
    return num / (den * (1 + math.sqrt(math.sin(f + d) * math.sin(f - b - t) / (math.cos(t + d) * math.cos(b)))) ** 2)


class Empuje(NamedTuple):
    """Empuje total por metro, inclinado ``delta``, y altura de su resultante."""

    E: float
    z: float
    K: float
    delta: float

    @property
    def H(self) -> float:
        return self.E * math.cos(math.radians(self.delta))

    @property
    def V(self) -> float:
        return self.E * math.sin(math.radians(self.delta))


def empuje(m: Muro, alto: float, kh: float, kv: float) -> Empuje:
    """Empuje sobre ``alto``: la parte estática a 1/3 y el resto, con la sobrecarga ψ2·q, a media altura (§7.3.2.3(5)).

    ``kv`` lleva signo, positivo cuando aumenta el peso. La cohesión del relleno no se cuenta.
    """
    s, g = m.sismo, m.relleno.gamma
    phi = math.degrees(math.atan(math.tan(math.radians(m.relleno.phi)) / s.gamma_phi))
    delta = min(m.talud, 2 / 3 * phi)
    K0 = mononobe_okabe(phi, delta, m.talud, 0.0)
    K = mononobe_okabe(phi, delta, m.talud, math.degrees(math.atan(kh / (1 + kv))))
    estatico = 0.5 * g * K0 * alto ** 2
    tierras = 0.5 * g * (1 + kv) * K * alto ** 2
    q = K * (1 + kv) * m.psi2 * m.sobrecarga * alto
    # Con poco sismo y kv hacia arriba el total puede bajar del estático: el incremento negativo también va a media altura
    E = tierras + q
    return Empuje(E, (estatico * alto / 3 + (E - estatico) * alto / 2) / E, K, delta)


class _Sismico(_Disenador):
    """El motor del muro con los coeficientes de la situación sísmica."""

    def _pf(self, limit_state: LimitState) -> EC7PartialFactors:
        s, uno = self.m.sismo, PartialFactorSet()
        return EC7PartialFactors(design_approach=self.da, limit_state=limit_state, actions=PartialFactorSet(gamma_G_unfav=1, gamma_G_fav=1, gamma_Q_unfav=1),
                                 soil=PartialFactorSet(gamma_phi=s.gamma_phi, gamma_c=s.gamma_phi, gamma_cu=s.gamma_cu), resistance=uno, annex=NationalAnnex.SPAIN)

    def alturas(self) -> dict[str, float]:
        """Altura del centro de gravedad de cada peso sobre el plano de apoyo."""
        m = self.m
        sube = m.talon * math.tan(math.radians(m.talud))
        cor, base = m.e_coronacion, m.e_base
        return dict(base=m.canto / 2, stem=m.canto + m.H / 3 * (base + 2 * cor) / (base + cor), backfill_heel=m.canto + m.H / 2,
                    backfill_slope=m.canto + m.H + sube / 3, surcharge_heel=m.canto + m.H + sube / 2, soil_toe=m.canto + m.tierras_puntera / 2)

    def acciones(self, kh: float, kv: float, con_q: bool) -> WallActionResult:
        """Pesos, inercia y empuje en el plano de apoyo. ``con_q``: la sobrecarga ψ2·q pesa también sobre el talón."""
        m, y = self.m, self.alturas()
        V = H = Mst = Mds = 0.0
        comp = []
        for nombre, W, x in self._self_weight_components():
            if nombre == "surcharge_heel":
                if not con_q:
                    continue
                W *= m.psi2
            V, H = V + (1 + kv) * W, H + kh * W
            Mst, Mds = Mst + (1 + kv) * W * x, Mds + kh * W * y[nombre]
            comp += [(nombre, (1 + kv) * W, 0.0, x), (f"inercia {nombre}", 0.0, kh * W, y[nombre])]
        e = empuje(m, self._virtual_back_height(), kh, kv)
        V, H, Mst, Mds = V + e.V, H + e.H, Mst + e.V * m.B, Mds + e.H * e.z
        comp += [("active_Pv", e.V, 0.0, m.B), ("active_Ph", 0.0, e.H, e.z)]
        x_R = (Mst - Mds) / V if V > 0 else 0.0
        return WallActionResult(V_d=V, H_d=H, M_dst=Mds, M_stb=Mst, x_R=x_R, e_x=m.B / 2 - x_R, qty_components=comp)


def _casos(m: Muro) -> Iterator[tuple[str, float, float, bool]]:
    s = m.sismo
    for signo, nombre in ((1, "kv hacia abajo"), (-1, "kv hacia arriba")):
        for con_q in ((False, True) if m.sobrecarga > 0 else (False,)):
            yield nombre + (", sobrecarga también sobre el talón" if con_q else ""), s.kh, signo * s.kv_kh * s.kh, con_q


def esfuerzos(m: Muro, offset: float) -> dict[str, float]:
    """Momentos y cortantes de cálculo del alzado y la zapata. ``offset``: sección de cortante de la puntera."""
    out = dict(M_alz=0.0, V_alz=0.0, sup=0.0, inf=0.0, V_tal=0.0, V_pun=0.0)
    if m.sismo is None or m.agua_trasdos > 0:
        return out
    d = _Sismico(m, m.estratos[0], True)
    peso = m.gamma_hormigon * m.H * (m.e_coronacion + m.e_base) / 2
    y = d.alturas()["stem"] - m.canto
    for _, kh, kv, con_q in _casos(m):
        e = empuje(m, m.H, kh, kv)
        out["M_alz"], out["V_alz"] = max(out["M_alz"], e.H * e.z + kh * peso * y), max(out["V_alz"], e.H + kh * peso)
        a = d.acciones(kh, kv, con_q)
        if a.V_d <= 0 or abs(a.e_x) >= m.B / 2:                 # ya da NO CUMPLE en el terreno
            continue
        gQ = m.psi2
        Mh, Vh = d._slab_section(a, 1 + kv, 0.0, con_q, "heel", gQ=gQ * (1 + kv))
        Mt, _ = d._slab_section(a, 1 + kv, 0.0, con_q, "toe", gQ=gQ * (1 + kv))
        _, Vt = d._slab_section(a, 1 + kv, 0.0, con_q, "toe", offset, gQ=gQ * (1 + kv))
        out["sup"], out["inf"] = max(out["sup"], Mh, -Mt), max(out["inf"], Mt, -Mh)
        out["V_tal"], out["V_pun"] = max(out["V_tal"], abs(Vh)), max(out["V_pun"], abs(Vt))
    return out


def comprobaciones(m: Muro) -> list[Comprobacion]:
    """Terreno en situación sísmica."""
    s = m.sismo
    if s is None:
        return []
    if m.agua_trasdos > 0:
        return [_sin("sismo", "Sismo", "EN 1998-5 §7.3.2", AGUA)]
    base, out = m.estratos[0], []
    casos = [(nombre, kv, _Sismico(m, base, True).acciones(kh, kv, con_q)) for nombre, kh, kv, con_q in _casos(m)]
    out.append(_comp("sismo_excentricidad", "Sismo: excentricidad", "EN 1997-1 §6.5.4, criterio propio en sismo",
                     [(abs(a.e_x) / (m.B / 3) if a.V_d > 0 else math.inf, abs(a.e_x), m.B / 3, n, "límite B/3") for n, _, a in casos], "m"))

    datos = ("sismo_deslizamiento", "Sismo: deslizamiento", "EN 1998-5 §7.3.2.1 y §5.4.1.1(4)")
    filas = []
    for dren in (True, False):
        if (base.phi if dren else base.cu) is None:
            continue
        d = _Sismico(m, base.model_copy(update={"c": 0.0, "phi": phi_base(base) if dren else base.phi}), dren)
        d.include_passive = False
        for n, _, a in casos:
            R, _u = d._sliding(a)
            filas.append((_ratio(a.H_d, R), a.H_d, R, n, (f"con drenaje; δ = {_n(phi_base(base), 1)}°, γM = {_n(s.gamma_phi)}{origen_phi_base(base)}" if dren
                                                       else f"sin drenaje, γM = {_n(s.gamma_cu)}, límite 0,4·Vd") + "; sin empuje pasivo"))
    out.append(_comp(*datos, filas, "kN/m") if filas else _sin(*datos, f"Falta φ' o cu en «{base.nombre}»."))

    datos = ("sismo_hundimiento", "Sismo: hundimiento", "EN 1997-1 Anexo D con γM e inercia de EN 1998-5 Anexo F")
    filas, sin, llanos, techo = [], [], [], 0.0
    for e in m.estratos:
        if techo < PROF_INFLUENCIA * m.B - 1e-9:
            if e.phi is None and e.cu is None:
                sin.append(e.nombre)
            for dren in (True, False):
                if (e.phi if dren else e.cu) is None:
                    continue
                filas += _hundimiento(m, e, dren, casos) or llanos.append(e.nombre) or []
        techo += e.espesor
    c = _comp(*datos, filas, "kPa") if filas else None
    if c and (c.estado is Estado.NO_CUMPLE or not (sin or llanos)):
        out.append(c)
    else:
        out.append(_sin(*datos, f"Falta φ' o cu en: {', '.join(sin)}." if sin else
                        f"φ' de cálculo no supera la inclinación del talud de delante en: {', '.join(llanos)}."))

    datos = ("sismo_global", "Sismo: estabilidad global", "EN 1998-5 §4.1.3.3")
    try:
        (r, sit), aviso = estabilidad_global(m, sismo=True), ""
        if r.F >= 1 and any(e.cu is not None for e in m.estratos):      # con cu, F puede depender de hasta dónde se busque
            h = estabilidad_global(m, sismo=True, hondo=2.0)[0]
            if h.F < 1:
                raise FaltaDato(depende_del_fondo(r.F, h.F))
            aviso = aviso_del_fondo(r.F, h.F, 2 * tope(m))
        out.append(_comp(*datos, [(1 / r.F, 1.0, r.F, sit, f"Bishop con fuerzas de inercia, kh = {_n(0.5 * s.ag * s.S, 3)}; centro ({_n(r.xc)}; {_n(r.yc)}), "
                                  f"R = {_n(r.R)} m; γM = {_n(s.gamma_phi)} y {_n(s.gamma_cu)}; Rd = F con valores de cálculo; sin amplificación topográfica: si la hay, inclúyela en S{aviso}")], ""))
    except FaltaDato as err:
        out.append(_sin(*datos, str(err)))

    if m.freatico_bajo_base is not None and m.freatico_bajo_base < 20 and not s.licuefaccion_descartada:
        techo, malos = 0.0, []
        for i, e in enumerate(m.estratos):
            pie = math.inf if i == len(m.estratos) - 1 else techo + e.espesor
            if e.cu is None and pie > m.freatico_bajo_base and techo < 20:
                malos.append(e.nombre)
            techo = pie
        if malos:
            out.append(_sin("sismo_licuefaccion", "Sismo: licuefacción", "EN 1998-5 §4.1.4",
                            f"Hay terreno bajo el agua sin cu ({', '.join(malos)}). Estúdiala aparte y márcala como descartada si procede."))
    return out


def _hundimiento(m: Muro, e: Estrato, dren: bool, casos: list) -> list:
    """Filas de un estrato; vacío si φ' de cálculo no supera el talud de delante."""
    s = m.sismo
    phi = math.degrees(math.atan(math.tan(math.radians(e.phi)) / s.gamma_phi)) if e.phi is not None else 0.0
    if dren and m.talud_frontal and phi <= m.talud_frontal.beta:
        return []
    filas, d = [], _Sismico(m, e, dren)
    for n, _, a in casos:
        q, R, _u = d._bearing(a)
        b = max(m.B - 2 * abs(a.e_x), 0.0)
        inc = (inercia("granular", F_granular(s.ag, s.S, phi)) if dren else
               inercia("cohesivo", F_cohesivo(s.ag, s.S, max(e.gamma, e.gamma_sat or 0.0), b, e.cu / s.gamma_cu)))
        filas.append((_ratio(q, R * inc) if math.isfinite(q) else math.inf, q, R * inc, n,
                      f"{e.nombre}, {'con' if dren else 'sin'} drenaje; B' = {_n(b)} m; la inercia del terreno deja el {_n(100 * inc, 0)} %"))
    return filas


def avisos(m: Muro) -> list[str]:
    s = m.sismo
    if s is None:
        return []
    out = [f"Sismo: kh = {_n(s.kh, 3)} (r = {_n(s.r)}), kv = ±{_n(s.kv_kh * s.kh, 3)}. Muro que puede desplazarse lo bastante para dar empuje activo: no vale "
           "para muros arriostrados, de sótano ni sobre pilotes. Es una comprobación voluntaria: no sustituye a la de la norma sismorresistente "
           "obligatoria, que en edificación en España es la NCSE-02 salvo que se haya aprobado otra después."]
    if m.agua_trasdos <= 0:
        out.append("El armado cubre la mayor de las solicitaciones con y sin sismo, con γc y γs de la situación persistente.")
    if s.r > 1:
        dr = (200 + 200 * (min(s.r, 2) - 1.5)) if s.r >= 1.5 else 400 * (s.r - 1)
        out.append(f"r = {_n(s.r)} supone aceptar un desplazamiento permanente de unos {_n(dr * s.ag * s.S, 0)} mm (EN 1998-5 Tabla 7.1). La tabla reserva "
                   "ese valor a muros de gravedad libres: a los de hormigón que trabajan a flexión les da r = 1. Tampoco vale con suelo granular saturado.")
    if m.H + m.canto > 10:
        out.append("Muro de más de 10 m: EN 1998-5 §7.3.2.2(7) pide estudiar la aceleración a lo largo de la altura.")
    return out


__all__ = ["Empuje", "avisos", "comprobaciones", "empuje", "esfuerzos", "mononobe_okabe"]
