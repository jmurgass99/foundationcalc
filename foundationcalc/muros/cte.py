"""Muro en ménsula con los coeficientes del CTE DB SE-C, Tabla 2.1: vuelco, deslizamiento y hundimiento.

Todo con acciones y terreno característicos. No se ha podido leer el apartado del DB dedicado a los muros (6.3.3.2): se aplica la
tabla, cuya nota 2 lleva el deslizamiento a los muros, con el vuelco alrededor del borde de la puntera.
"""

from __future__ import annotations

import math

from ..zapatas import hundimiento_cte as hc
from ..zapatas.calculo import PROF_INFLUENCIA, _comp, _n, _ratio, _sin, delta_cte
from ..zapatas.modelo import Comprobacion, Estado, Estrato
from .calculo import _Disenador, _profundos
from .modelo import Muro

LARGO = 1000.0      # m de muro: sin efecto de forma


def _casos(m: Muro, d: _Disenador, subpresion: bool = True) -> list[tuple[str, object]]:
    """(nombre, acciones características en la base), con la sobrecarga solo detrás del talón y también encima."""
    return [("característica" + (", sobrecarga también sobre el talón" if q else ""),
             d._factored_actions(None, None if subpresion else 0.0, q, factors=(1.0, 1.0)))
            for q in ((False, True) if m.sobrecarga > 0 else (False,))]


def momentos(m: Muro) -> tuple[float, float]:
    """(M que vuelca, M que estabiliza) característicos respecto al borde de la puntera, kN·m/m.

    El agua bajo la base hasta el nivel de delante aligera el peso; la subpresión de más, que la causa el agua del trasdós, vuelca.
    La sobrecarga sobre el talón y la componente vertical de su empuje, favorables, no cuentan. Tampoco el empuje pasivo.
    """
    d = _Disenador(m, m.estratos[0], True)
    e = d._active_thrust_parts()
    Pw, zw = d._water_thrust()
    U, xu = d._uplift()
    flota = d.load.gamma_w * m.agua_delante * m.B ** 2 / 2
    dst = e["P_h_earth"] * e["z_earth"] + e["P_h_surch"] * e["z_surch"] + Pw * zw + U * xu - flota
    stb = sum(W * x for nombre, W, x in d._self_weight_components() if nombre != "surcharge_heel") + e["P_v_earth"] * m.B - flota
    return dst + max(-stb, 0.0), max(stb, 0.0)


def _vuelco(m: Muro) -> Comprobacion:
    g = m.coeficientes
    dst, stb = momentos(m)
    dst, stb = g.cte_E_dst * dst, g.cte_E_stb * stb
    return _comp("vuelco_cte", "Vuelco (CTE)", "CTE DB SE-C Tabla 2.1", [(_ratio(dst, stb), dst, stb, "característica",
                 "respecto al borde de la puntera; sin sobrecarga sobre el talón ni empuje pasivo")], "kN·m/m")


def _deslizamiento(m: Muro) -> Comprobacion:
    datos = ("deslizamiento_cte", "Deslizamiento (CTE)", "CTE DB SE-C Tabla 2.1")
    g, base, filas = m.coeficientes, m.estratos[0], []
    if base.phi is not None:
        delta, origen = delta_cte(base)
        d = _Disenador(m, base.model_copy(update={"c": 0.0, "phi": delta}), True)
        d.include_passive = m.pasivo
        Ep = g.cte_E_pasivo * d._passive_thrust_front()[0]
        for nombre, a in _casos(m, d):
            Rd = (max(a.V_d, 0.0) * math.tan(math.radians(delta)) + Ep) / g.cte_R_desliz
            filas.append((_ratio(a.H_d, Rd), a.H_d, Rd, nombre, f"con drenaje, δ = {_n(delta, 1)}°; sin c'"
                          + (f", con {_n(g.cte_E_pasivo)} del pasivo (6.2.5)" if m.pasivo else "") + origen))
    if base.cu is not None:
        for nombre, a in _casos(m, _Disenador(m, base, False)):
            V = max(a.V_d, 0.0)
            Rd = min(max(m.B - 2 * abs(a.e_x), 0.0) * base.cu / g.cte_R_desliz, 0.4 * V)
            filas.append((_ratio(a.H_d, Rd), a.H_d, Rd, nombre, "sin drenaje, con el límite 0,4·Vd de EN 1997-1 §6.5.3(12)"))
    return _comp(*datos, filas, "kN/m") if filas else _sin(*datos, f"Falta φ' o cu en «{base.nombre}».")


def presion(m: Muro, e: Estrato, drenado: bool, a) -> dict[str, float]:
    """Presión actuante ``qb`` y resistencias ``qh`` y ``qd`` (kPa) de un estrato con las acciones ``a``."""
    d, t = _Disenador(m, e, drenado), m.talud_frontal
    B = m.B - 2 * abs(a.e_x)
    if a.V_d <= 0 or B <= 0:
        return dict(qb=math.inf, qh=0.0, qd=0.0, B=0.0)
    q = t.q if t else max(m.estratos[0].gamma * m.D - (d._uplift_pressure(0.0) if drenado else 0.0), 0.0)
    r = hc.presion(B, LARGO, a.V_d * LARGO, a.H_d * LARGO, 0.0, q, d._foundation_gamma(), xi=t.angulo if t else 0.0,
                   **(dict(c=e.c, phi=e.phi) if drenado else dict(cu=e.cu)))
    return dict(r, qb=a.V_d / B, qh=r["rc"] + r["rq"], qd=hc.de_calculo(r, m.coeficientes.cte_Rv, drenado), B=B, q=q)


def _hundimiento(m: Muro) -> list[Comprobacion]:
    datos = ("hundimiento_cte", "Hundimiento (CTE)", hc.NORMA)
    gR, d = m.coeficientes.cte_Rv, _Disenador(m, m.estratos[0], True)
    efectivas, totales = _casos(m, d), _casos(m, d, False)
    filas, sin, llanos, techo = [], [], [], 0.0
    for e in m.estratos:
        if techo < PROF_INFLUENCIA * m.B - 1e-9:
            if e.phi is None and e.cu is None:
                sin.append(e.nombre)
            for dren in (True, False):
                if (e.phi if dren else e.cu) is None:
                    continue
                if dren and m.talud_frontal and e.phi <= m.talud_frontal.beta:
                    llanos.append(e.nombre)
                    continue
                for nombre, a in efectivas if dren else totales:
                    r = presion(m, e, dren, a)
                    filas.append((_ratio(r["qb"], r["qd"]), r["qb"], r["qd"], nombre, f"{e.nombre}, {'con' if dren else 'sin'} drenaje; B' = {_n(r['B'])} m; "
                                  f"γR = {_n(gR)}" + ("" if dren else " en la cohesión")))
        techo += e.espesor
    c = _comp(*datos, filas, "kPa") if filas else None
    if c and (c.estado is Estado.NO_CUMPLE or not (sin or llanos)):
        out = [c]
    elif llanos:
        out = [_sin(*datos, f"φ' no supera la inclinación del talud de delante en: {', '.join(llanos)}. La fórmula no vale.")]
    elif m.q_Rk is None:
        out = [_sin(*datos, f"Falta φ' o cu en: {', '.join(sin)}. Tampoco hay q_Rk.")]
    else:
        out = []
        if c:
            c.detalle += f"; sin datos de {', '.join(sin)}, que queda cubierto por q_Rk"
            out.append(c)
    if not llanos:
        out += _profundos(m, [a for _, a in efectivas], True)
    if m.q_Rk is not None:
        filas = []
        for nombre, a in efectivas + (totales if m.agua_trasdos > 0 else []):
            b = m.B - 2 * abs(a.e_x)
            q = a.V_d / b if b > 0 and a.V_d > 0 else math.inf
            filas.append((q * gR / m.q_Rk, q, m.q_Rk / gR, nombre, f"V/B', presión total; q_Rk dividida por {_n(gR)}; B' = {_n(max(b, 0))} m"))
        out.append(_comp("q_Rk_cte", "Hundimiento con q_Rk del estudio (CTE)", "CTE DB SE-C 4.2.2.1.1 y Tabla 2.1", filas, "kPa"))
    return out


def comprobaciones(m: Muro) -> list[Comprobacion]:
    """Solo da por bueno un relleno granular declarado: 6.2.5 (8.6) pide K ≥ 1 en arcillas y limos, y aquí el empuje es el activo."""
    out = [_vuelco(m), *_hundimiento(m), _deslizamiento(m)]
    motivo = _pega_del_relleno(m)
    return [_sin(c.clave, c.nombre, c.norma, motivo) if motivo and c.estado is Estado.CUMPLE else c for c in out]


def _pega_del_relleno(m: Muro) -> str:
    """Por qué el empuje activo no vale con el CTE para este relleno; vacío si vale."""
    pide = "el CTE DB SE-C 6.2.5 pide un coeficiente de empuje no inferior a 1, que no se calcula. Con el empuje activo cumpliría."
    if m.relleno_fino:
        dato = "Relleno de limo o arcilla" if m.tipo_relleno == "fino" else "Relleno con cohesión (c' o cu)"
        return f"{dato}: con arcillas o limos en el trasdós, {pide}"
    if m.tipo_relleno is None:
        return f"Falta el tipo de suelo del relleno (granular, o limo o arcilla): si es limo o arcilla, {pide}"
    return ""


__all__ = ["comprobaciones", "momentos", "presion"]
