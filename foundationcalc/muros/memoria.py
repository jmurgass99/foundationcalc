"""Memoria de cálculo en PDF del muro en ménsula."""

from __future__ import annotations

import math
from typing import Iterable, Union

from reportlab.graphics.shapes import Drawing, Line, Polygon, PolyLine, String
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Spacer

from ..zapatas.memoria import _H1, _H2, COLOR, _montar, _p, _tabla, _tabla_comprobaciones, n, ORIGEN_TALUD, criterio_equilibrio
from .modelo import ResultadoMuro
from .terreno import Seccion


def _croquis(r: ResultadoMuro) -> Drawing:
    m, c, s = r.muro, r.circulo, Seccion(r.muro)
    alto = m.canto + m.H
    x0 = min(-0.4 * alto, (c.x_salida - 0.5) if c else 0)
    x1 = max(m.B + 0.6 * alto, (c.x_entrada + 0.5) if c else 0)
    y0 = min(-0.3 * alto, (c.yc - c.R - 0.3) if c else 0)
    y1 = float(s.superficie(x1)) + 0.4
    e = min(170 * mm / (x1 - x0), 80 * mm / (y1 - y0))
    d = Drawing(170 * mm, (y1 - y0) * e)

    def pt(x, y):
        return (x - x0) * e, (y - y0) * e

    xt = m.puntera + m.e_base
    contorno = [(0, 0), (m.B, 0), (m.B, m.canto), (xt, m.canto), (xt, alto), (xt - m.e_coronacion, alto),
                (m.puntera, m.canto), (0, m.canto)]
    d.add(Polygon([v for p in contorno for v in pt(*p)], fillColor=colors.lightgrey, strokeColor=colors.black, strokeWidth=0.8))
    tierra = dict(strokeColor=colors.brown, strokeWidth=0.8)
    t = m.talud_frontal
    xd = [x0] + ([v for v in (-t.berma - (t.altura or 1e9) / math.tan(math.radians(t.beta)), -t.berma) if v > x0] if t else []) + [m.puntera - 1e-6]
    d.add(PolyLine([v for x in xd for v in pt(x, max(float(s.superficie(x)), y0))], **tierra))
    xs = [xt] + ([xt + m.talud_longitud] if m.talud_longitud and xt + m.talud_longitud < x1 else []) + [x1]
    d.add(PolyLine([v for x in xs for v in pt(x, float(s.superficie(x)))], **tierra))
    if m.agua_trasdos > 0:
        azul = dict(strokeColor=colors.blue, strokeWidth=0.6, strokeDashArray=[3, 2])
        d.add(Line(*pt(m.B, m.agua_trasdos), *pt(x1, m.agua_trasdos), **azul))
        d.add(Line(*pt(x0, m.agua_delante), *pt(0, m.agua_delante), **azul))
    if c:
        arco = []
        for i in range(61):
            x = c.x_salida + (c.x_entrada - c.x_salida) * i / 60
            arco += pt(x, c.yc - math.sqrt(max(c.R ** 2 - (x - c.xc) ** 2, 0)))
        d.add(PolyLine(arco, strokeColor=colors.red, strokeWidth=0.8, strokeDashArray=[4, 2]))
        d.add(String(*pt(x0, y0 + 0.1), f"Círculo pésimo: F = {n(c.F)} con resistencias de cálculo",
                     fontName="Helvetica", fontSize=7, fillColor=colors.red))
    return d


HIPOTESIS = (
    "Empuje activo de Rankine en el plano vertical por el final del talón; en el alzado, Rankine sobre su altura. "
    "Exige que el muro pueda moverse: no vale para muros arriostrados o de sótano.",
    "Sobrecarga uniforme, actuando solo detrás del talón o también encima; se toma el caso peor de cada comprobación.",
    "La cohesión del relleno descuenta empuje con grieta de tracción seca, y la presión no baja de 0,25·σ'v (CTE DB SE-C 6.2.5).",
    "Hundimiento por EN 1997-1 Anexo D y, si se pide, por el CTE DB SE-C Anejo F.1.1, sin factores de profundidad, con cada estrato de la zona de influencia por separado.",
    "Con el CTE, el vuelco se toma respecto al borde de la puntera, sin contar el empuje pasivo ni la sobrecarga sobre el talón.",
    "Estabilidad global con círculos (Bishop simplificado) que pasan bajo toda la zapata y, con talud delante, también por el talud solo. No se buscan superficies planas "
    "ni quebradas por capas débiles.",
    "Asiento elástico con las tensiones de Boussinesq, incluido el relleno nuevo hasta cuatro alturas detrás; sin consolidación.",
    "El armado del alzado es constante en altura. El sismo solo se comprueba si se pide. No se comprueban situaciones accidentales (EN 1990, 6.11), empuje de compactación, rasante en la junta "
    "alzado-zapata, retracción y temperatura más allá de la cuantía mínima, ni sifonamiento.",
)


def _muro(r: ResultadoMuro) -> list:
    m, g = r.muro, r.muro.coeficientes
    est = ParagraphStyle("e", parent=_H2, textColor=COLOR[r.estado], fontSize=12)
    s: list = [_p(f"Muro {m.nombre}", _H1), _p(f"Resultado: {r.estado}", est), _croquis(r), Spacer(1, 4)]
    agua = (f"trasdós {n(m.agua_trasdos)} m y delante {n(m.agua_delante)} m sobre el plano de apoyo" if m.agua_trasdos > 0
            else "trasdós drenado; " + ("sin freático" if m.freatico_bajo_base is None
                                        else f"freático {n(m.freatico_bajo_base)} m bajo la base"))
    s += [_p(t) for t in (
        f"Alzado H = {n(m.H)} m, espesor {n(m.e_coronacion)}/{n(m.e_base)} m. Zapata B = {n(m.B)} m "
        f"(puntera {n(m.puntera)}, talón {n(m.talon)}), canto {n(m.canto)} m, tierras sobre la puntera {n(m.tierras_puntera)} m.",
        f"Talud {n(m.talud, 1)}°" + (f" en {n(m.talud_longitud)} m" if m.talud_longitud else "")
        + f". Sobrecarga {n(m.sobrecarga, 1)} kPa. Agua: {agua}.",
        f"Hormigón fck = {n(m.fck, 0)} MPa, acero fyk = {n(m.fyk, 0)} MPa. Recubrimiento {n(m.recubrimiento, 0)} mm en alzado "
        f"y {n(m.recubrimiento_zapata, 0)} mm en zapata.",
        f"{m.enfoque}: γG = {n(g.gamma_G)}/{n(g.gamma_G_fav)} (terreno, AN/UNE-EN 1997-1) y {n(g.gamma_G_fav_hormigon)} (hormigón, {'CTE DB SE Tabla 4.1' if g.gamma_G_fav_hormigon == 0.8 else 'valor elegido'}); γQ = {n(g.gamma_Q)}; γR;v = {n(g.gamma_Rv)}; γR;h = {n(g.gamma_Rh)}; "
        f"γR;e = {n(g.gamma_Re)}; γc = {n(g.gamma_c)}; γs = {n(g.gamma_s)}. EQU: {n(g.equ_G_dst)}/{n(g.equ_G_stb)}/{n(g.equ_Q_dst)}. "
        f"Estabilidad global (DA-3): γM = {n(g.gamma_M_global)}; γQ = {n(g.gamma_Q_global)}.",
        criterio_equilibrio(g) + (f" Del empuje pasivo, en el CTE cuenta {n(g.cte_E_pasivo)}." if m.pasivo and g.criterio_equilibrio != "ec7" else ""))]
    if m.sismo:
        q = m.sismo
        s.append(_p(f"Sismo: ag/g = {n(q.ag, 3)}, S = {n(q.S)}, r = {n(q.r)}, kh = {n(q.kh, 3)}, kv = ±{n(q.kv_kh * q.kh, 3)}; γφ' = {n(q.gamma_phi)}, γcu = {n(q.gamma_cu)}, "
                    "acciones sin mayorar. Empuje de Mononobe-Okabe (EN 1998-5, Anexo E): la parte estática a un tercio de la altura y el incremento a la mitad, "
                    "más la inercia del muro y de las tierras sobre el talón. Sin empuje pasivo ni cohesión del relleno."))
    s.append(_p("Terreno", _H2))
    t = m.talud_frontal
    s.append(_p("Terreno de delante: " + ("horizontal." if t is None else
                f"desciende con β = {n(t.beta, 1)}°, a {n(t.berma)} m de la puntera, "
                + ("sin límite de altura" if t.altura is None else f"con {n(t.altura)} m de altura")
                + f". Hundimiento con ξ = {n(t.angulo, 1)}° y q = {n(t.q, 1)} kPa. " + ORIGEN_TALUD)))
    if m.q_Rk is not None:
        s.append(_p(f"Resistencia característica al hundimiento del estudio: q_Rk = {n(m.q_Rk, 0)} kPa."))
    s.append(_tabla(["Estrato", "Espesor (m)", "γ (kN/m³)", "γsat", "φ' (°)", "φ'cv", "c' (kPa)", "cu (kPa)", "E (MPa)"],
                    [[nombre, esp, n(e.gamma, 1), n(e.gamma_sat, 1), n(e.phi, 1), n(e.phi_cv, 1), n(e.c, 1), n(e.cu, 1), n(e.E, 1)]
                     for nombre, esp, e in [(f"Relleno: {m.relleno.nombre}", "-", m.relleno)]
                     + [(e.nombre, n(e.espesor), e) for e in m.estratos]], [34, 20, 20, 16, 16, 16, 18, 18, 18]))
    s.append(_p("Suelo del relleno: " + {"granular": "granular (gravas y arenas).", "fino": "limo o arcilla.", None: "sin declarar."}[m.tipo_relleno]))
    s += [_p("Comprobaciones, por metro de muro", _H2), _tabla_comprobaciones(r.comprobaciones)]
    s.append(KeepTogether([_p("Armado", _H2), _tabla(
        ["Posición", "Armado", "As (cm²/m)", "As necesaria (cm²/m)", "Notas"],
        [[a.posicion, a.texto, n(a.As / 100), n(a.As_nec / 100), a.nota] for a in r.armados], [50, 30, 22, 30, 42])]
        if r.armados else [_p("Sin armado: la resultante sale de la base.")]))
    if r.avisos:
        s.append(_p("Avisos", _H2))
        s += [_p("• " + a) for a in r.avisos]
    return s


def memoria_muro_pdf(resultados: Union[ResultadoMuro, Iterable[ResultadoMuro]], proyecto: str = "", autor: str = "") -> bytes:
    """Devuelve el PDF. Acepta un muro o una lista."""
    rs = [resultados] if isinstance(resultados, ResultadoMuro) else list(resultados)
    if not rs:
        raise ValueError("no hay muros que incluir en la memoria")
    s: list = []
    for i, r in enumerate(rs):
        if i:
            s.append(PageBreak())
        s += _muro(r)
    s.append(KeepTogether([_p("Hipótesis y límites", _H2), *[_p("• " + t) for t in HIPOTESIS]]))
    return _montar(s, proyecto, autor)
