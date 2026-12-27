"""Memoria de cálculo en PDF (reportlab) de una o varias zapatas."""

from __future__ import annotations

import io
import re
from datetime import date
from typing import Iterable, Optional, Union
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .calculo import hundimiento_critico, peso, subpresion
from .modelo import Resultado, Zapata
from .modelo_nsr10 import ZapataNSR10

AZUL = colors.HexColor("#1f4e79")
COLOR = {"CUMPLE": colors.HexColor("#1b7f3b"), "NO CUMPLE": colors.HexColor("#b3261e"),
         "NO COMPROBADO": colors.HexColor("#9a6700"), "INCOMPLETO": colors.HexColor("#9a6700")}
ORIGEN_TALUD = ("Factores de talud. Sin drenaje, gc = 1 - 0,4·ξ (rad). Con drenaje, el menor, término a término, entre ese gc con "
                "gq = gγ = (1 - 0,5·tan ξ)^5 y los del CTE DB SE-C Anejo F: tc = e^(-2ξ·tan φ') y tq = tγ = 1 - sen 2ξ. El Anexo D de "
                "EN 1997-1 no los da. Los primeros se han deducido de los valores impresos en la guía de cimentaciones superficiales del "
                "Ministerio de Transportes y en el anejo de un estribo de la autovía A-54, que reproducen. No se ha leído la fórmula original.")
# Las fuentes base de PDF no tienen griego: esos caracteres se escriben con Symbol.
_SIMBOLOS = re.compile("[α-ωΑ-Ω≤≥√]+")

_T = ParagraphStyle("t", fontName="Helvetica", fontSize=8.5, leading=11)
_C = ParagraphStyle("c", parent=_T, fontSize=7.5, leading=9)
_CB = ParagraphStyle("cb", parent=_C, fontName="Helvetica-Bold", textColor=colors.white)
_H1 = ParagraphStyle("h1", parent=_T, fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=AZUL)
_H2 = ParagraphStyle("h2", parent=_T, fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=AZUL, spaceBefore=8, spaceAfter=3)


def _x(s: object) -> str:
    return _SIMBOLOS.sub(lambda m: f'<font name="Symbol">{m[0]}</font>', escape(str(s)).replace("−", "-"))


def _p(s, estilo=_T):
    return Paragraph(_x(s), estilo)


def n(v, dec: int = 2) -> str:
    return "-" if v is None else f"{v:.{dec}f}".replace(".", ",")


def _tabla(cab, filas, anchos, extra=()):
    datos = [[_p(c, _CB) for c in cab]] + [[c if isinstance(c, Paragraph) else _p(c, _C) for c in f] for f in filas]
    t = Table(datos, colWidths=[a * mm for a in anchos], repeatRows=1)
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), AZUL), ("GRID", (0, 0), (-1, -1), 0.3, colors.lightgrey),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 2), *extra]))
    return t


def _tabla_comprobaciones(comprobaciones) -> Table:
    filas = []
    for c in comprobaciones:
        dec = 3 if c.unidad == "m" else 1
        ed_rd = "-" if c.Ed is None else f"{n(c.Ed, dec)}" + (f" / {n(c.Rd, dec)}" if c.Rd is not None else "") + f" {c.unidad}"
        u = "-" if c.aprovechamiento is None else (">10" if c.aprovechamiento > 10 else n(c.aprovechamiento))
        color = COLOR[c.estado.value].hexval()[2:]
        filas.append([Paragraph(f"<b>{_x(c.nombre)}</b><br/>{_x(c.norma)}", _C), ed_rd, u,
                      Paragraph(f'<font color="#{color}"><b>{c.estado.value}</b></font>', _C),
                      ". ".join(t for t in (c.combinacion, c.detalle) if t)])
    return _tabla(["Comprobación", "Ed / Rd", "Aprov.", "Estado", "Combinación y detalle"], filas, [46, 32, 13, 28, 55])


def _croquis(r: Resultado) -> Drawing:
    z = r.zapata
    d = Drawing(170 * mm, 62 * mm)
    e = min(70 / z.Lx, 48 / z.Ly) * mm
    x0, y0 = 5 * mm, 8 * mm
    trazo = dict(fillColor=None, strokeColor=colors.black, strokeWidth=0.8)
    txt = dict(fontName="Helvetica", fontSize=7, textAnchor="middle")
    d.add(Rect(x0, y0, z.Lx * e, z.Ly * e, **trazo))
    d.add(Rect(x0 + (z.Lx / 2 + z.exc_x - z.pilar_x / 2) * e, y0 + (z.Ly / 2 + z.exc_y - z.pilar_y / 2) * e, z.pilar_x * e, z.pilar_y * e,
               fillColor=colors.lightgrey, strokeColor=colors.black, strokeWidth=0.8))
    d.add(String(x0 + z.Lx * e / 2, y0 - 9, f"Planta: Lx = {n(z.Lx)} m, Ly = {n(z.Ly)} m", **txt))
    # Alzado según X
    e2 = min(70 / z.Lx, 38 / max(z.D + 0.3, z.h + 0.6)) * mm
    x1, yb = 92 * mm, 8 * mm
    d.add(Rect(x1, yb, z.Lx * e2, z.h * e2, **trazo))
    alto = max(z.D, z.h) + 0.25
    d.add(Rect(x1 + (z.Lx / 2 + z.exc_x - z.pilar_x / 2) * e2, yb + z.h * e2, z.pilar_x * e2, (alto - z.h) * e2,
               fillColor=colors.lightgrey, strokeColor=colors.black, strokeWidth=0.8))
    d.add(Line(x1 - 8, yb + z.D * e2, x1 + z.Lx * e2 + 8, yb + z.D * e2, strokeColor=colors.brown, strokeWidth=0.6))
    rec = z.recubrimiento / 1000 * e2
    for a in r.armados:
        if a.direccion == "X":
            y = yb + rec if a.cara == "inferior" else yb + z.h * e2 - rec
            d.add(Line(x1 + rec, y, x1 + z.Lx * e2 - rec, y, strokeColor=colors.red, strokeWidth=1.2))
            if a.patilla:
                sube = min(15 * a.diametro / 1000 * e2, z.h * e2 - 2 * rec)
                for x in (x1 + rec, x1 + z.Lx * e2 - rec):
                    d.add(Line(x, y, x, y + sube, strokeColor=colors.red, strokeWidth=1.2))
    d.add(String(x1 + z.Lx * e2 / 2, yb - 9, f"Alzado: h = {n(z.h)} m, D = {n(z.D)} m", **txt))
    return d


def _desarrollo(z: Zapata) -> list:
    c = z.coeficientes.criterio_equilibrio
    return (_desarrollo_ec7(z) if c != "cte" else []) + (_desarrollo_cte(z) if c != "ec7" else [])


def _desarrollo_cte(z: Zapata) -> list:
    h = hundimiento_critico(z, cte=True)
    if h is None or h["B"] <= 0:
        return []
    gR, t = z.coeficientes.cte_Rv, z.talud_frontal
    lineas = [f"Combinación: {h['comb']}, acciones características. Terreno: {h['estrato']}, {'con drenaje' if h['drenado'] else 'sin drenaje'}.",
              f"V = {n(h['V'], 1)} kN; H = {n(h['H'], 1)} kN; B* = {n(h['B'])} m; L* = {n(h['L'])} m; qb = V/(B*·L*) = {n(h['qb'], 1)} kPa"]
    if h["drenado"]:
        lineas += [f"q0' = {n(h['q'], 1)} kPa; γ' = {n(h['g_ef'], 2)} kN/m³; Nq = {n(h['Nq'])}; Nc = {n(h['Nc'])}; Nγ = 1,5·(Nq - 1)·tan φ' = {n(h['Ng'])}",
                   f"sq = {n(h['sq'], 3)}; sc = {n(h['sc'], 3)}; sγ = {n(h['sg'], 3)}; iq = {n(h['iq'], 3)}; ic = {n(h['ic'], 3)}; iγ = {n(h['ig'], 3)}"
                   + (f"; tq = {n(h['tq'], 3)}; tc = {n(h['tc'], 3)}; tγ = {n(h['tg'], 3)}" if t else ""),
                   f"qh = c'·Nc·sc·ic·tc + q0'·Nq·sq·iq·tq + 0,5·B*·γ'·Nγ·sγ·iγ·tγ = {n(h['qh'], 1)} kPa",
                   f"qh/γR = {n(h['qh'], 1)}/{n(gR)} = {n(h['qd'], 1)} kPa; aprovechamiento qb/(qh/γR) = {n(h['u'])}"]
    else:
        lineas += [f"q0 = {n(h['q'], 1)} kPa; sc = {n(h['sc'], 3)}; ic = {n(h['ic'], 3)}" + (f"; se restan {n(h['rt'], 1)} kPa por el talud" if t else ""),
                   f"qh = 5,14·cu·sc·ic + q0 = {n(h['qh'], 1)} kPa",
                   f"γR solo en la cohesión (F.1.1.2): {n(h['rc'], 1)}/{n(gR)} + {n(h['rq'], 1)} = {n(h['qd'], 1)} kPa; aprovechamiento = {n(h['u'])}"]
    return [_p("Desarrollo del hundimiento con el CTE DB SE-C (combinación crítica)", _H2)] + [_p(x) for x in lineas]


def _desarrollo_ec7(z: Zapata) -> list:
    h = hundimiento_critico(z)
    if h is None or h["A"] <= 0:
        return []
    g = z.coeficientes
    lineas = [
        f"Combinación: {h['comb']}. Terreno: {h['estrato']}, {'con drenaje' if h['drenado'] else 'sin drenaje'}.",
        f"Vd = {n(h['V'], 1)} kN; Hd = {n(h['H'], 1)} kN; ex = {n(h['ex'], 3)} m; ey = {n(h['ey'], 3)} m",
        f"B' = {n(h['B'])} m; L' = {n(h['L'])} m; A' = {n(h['A'])} m²",
    ]
    talud = z.talud_frontal
    if talud:
        lineas.append(f"Talud descendente β = {n(talud.beta, 1)}°; superficie equivalente ξ = {n(talud.angulo, 1)}°, q = {n(talud.q, 1)} kPa. "
                      f"Factores gc = {n(h['gc'], 3)}"
                      + (f"; gq = gγ = {n(h['gq'], 3)}" if h["drenado"] else ""))
    if h["drenado"]:
        lineas += [
            f"φ' = {n(h['phi'], 1)}°; c' = {n(h['c'], 1)} kPa; q' = {n(h['q'], 1)} kPa; γ' = {n(h['g_ef'], 2)} kN/m³",
            f"Nq = {n(h['Nq'])}; Nc = {n(h['Nc'])}; Nγ = {n(h['Ng'])}",
            f"sq = {n(h['sq'], 3)}; sc = {n(h['sc'], 3)}; sγ = {n(h['sg'], 3)}; "
            f"iq = {n(h['iq'], 3)}; ic = {n(h['ic'], 3)}; iγ = {n(h['ig'], 3)}",
            (f"Rk/A' = c'·Nc·sc·ic·gc + q'·Nq·sq·iq·gq + 0,5·γ'·B'·Nγ·sγ·iγ·gγ = {n(h['r'], 1)} kPa" if talud else
             f"Rk/A' = c'·Nc·sc·ic + q'·Nq·sq·iq + 0,5·γ'·B'·Nγ·sγ·iγ = {n(h['r'], 1)} kPa"),
        ]
    else:
        lineas += [f"cu = {n(h['cu'], 1)} kPa; q = {n(h['q'], 1)} kPa; sc = {n(h['sc'], 3)}; ic = {n(h['ic'], 3)}",
                   (f"Rk/A' = (π + 2)·cu·sc·ic·gc + q - γ·B'·sen ξ = {n(h['r'], 1)} kPa; último término, {n(h['dq'], 1)} kPa" if talud else
                    f"Rk/A' = (π + 2)·cu·sc·ic + q = {n(h['r'], 1)} kPa")]
    lineas.append(f"Rd = Rk/γR;v = {n(h['R'], 1)}/{n(g.gamma_Rv)} = {n(h['R'] / g.gamma_Rv, 1)} kN; "
                  f"aprovechamiento Vd/Rd = {n(h['u'])}")
    return [_p("Desarrollo del hundimiento con EN 1997-1 (combinación crítica)", _H2)] + [_p(t) for t in lineas]


def descripcion_talud(t) -> str:
    return (f", a {n(t.berma)} m, " + ("sin altura definida" if t.altura is None else f"de {n(t.altura)} m de altura")
            + f", hacia {t.lado or 'el lado más desfavorable'}. ")


def criterio_equilibrio(g) -> str:
    cte = f"CTE DB SE-C Tabla 2.1 (vuelco {n(g.cte_E_dst)}/{n(g.cte_E_stb)}; deslizamiento γR = {n(g.cte_R_desliz)}; hundimiento γR = {n(g.cte_Rv)} con el Anejo F.1.1; acciones características)"
    return "Vuelco, deslizamiento y hundimiento: " + {"envolvente": f"EN 1997-1 y {cte}; tienen que cumplir los dos.", "cte": f"solo {cte}.",
                                         "ec7": "solo EN 1997-1 con el Anejo español. El CTE DB SE-C, obligatorio en edificación, no se comprueba."}[g.criterio_equilibrio]


def _zapata_nsr10(r: Resultado) -> list:
    z = r.zapata
    c = z.criterios
    est = ParagraphStyle("e", parent=_H2, textColor=COLOR[r.estado], fontSize=12)
    s: list = [_p(f"Zapata {z.nombre}", _H1), _p(f"Resultado: {r.estado}", est), _croquis(r), Spacer(1, 4)]
    s += [_p(t) for t in (
        "Norma: NSR-10 (Decreto 926 de 2010, modificado por los Decretos 092 de 2011, 340 de 2012 y 945 de 2017). Suelo con las combinaciones de "
        "B.2.3.1 y concreto con las de B.2.4.2.",
        f"{'Pedestal' if z.pedestal else 'Columna'} {n(z.pilar_x)} × {n(z.pilar_y)} m" + (f", de {n(z.pedestal)} m de altura; los esfuerzos se dan en su cara superior" if z.pedestal else "")
        + (f", descentrada {n(z.exc_x)} m en X y {n(z.exc_y)} m en Y" if z.exc_x or z.exc_y else "")
        + f". Concreto f'c = {n(z.fc, 0)} MPa, acero fy = {n(z.fy, 0)} MPa, recubrimiento {n(z.recubrimiento, 0)} mm.",
        f"Peso de zapata y relleno: {n(peso(z), 1)} kN. Subpresión en la base: {n(subpresion(z), 1)} kPa.",
        f"Factores del Título H. Capacidad portante, indirecto (Tabla H.4.7-1): {n(c.fs_capacidad)} y {n(c.fs_capacidad_sismo)} con sismo; básico (Tabla H.2.4-1): {n(c.fsb)}, "
        f"{n(c.fsb_sismo)} con sismo y {n(c.fsb_nd)} no drenado.",
        f"Criterio propio, porque el Título H no los fija en zapatas aisladas. Deslizamiento: {n(c.fs_deslizamiento)} y {n(c.fs_deslizamiento_sismo)} con sismo. Volcamiento: "
        f"{n(c.fs_vuelco)}. En las combinaciones con 0,6·D basta el equilibrio.",
        "φ de resistencia: flexión 0,90, cortante 0,75, aplastamiento 0,65, concreto simple 0,60"
        + ("; cortante con sismo 0,60 (C.9.3.4)." if z.sismica and z.disipacion != "DMI" else "."))]
    s.append(_p("Terreno", _H2))
    s.append(_tabla(["Estrato", "Espesor (m)", "γ (kN/m³)", "γsat", "φ' (°)", "φ'cv", "c' (kPa)", "su (kPa)", "E (MPa)"],
                    [[e.nombre, n(e.espesor), n(e.gamma, 1), n(e.gamma_sat, 1), n(e.phi, 1), n(e.phi_cv, 1), n(e.c, 1), n(e.cu, 1), n(e.E, 1)]
                     for e in z.estratos], [34, 20, 20, 16, 16, 16, 18, 18, 18]))
    s.append(_p(f"Nivel freático: {'no hay' if z.nivel_freatico is None else n(z.nivel_freatico) + ' m'}. Capacidad admisible del estudio: "
                + ("no se da" if z.q_adm is None else f"{n(z.q_adm, 0)} kPa, bruta" + (f"; con sismo, {n(z.q_adm_sismo, 0)} kPa" if z.q_adm_sismo else ""))
                + f". Coeficiente de fricción del estudio: {'no se da' if z.mu is None else n(z.mu)}. Terreno horizontal."))
    s.append(_p("Esfuerzos " + ("en la cara superior del pedestal" if z.pedestal else "en la base de la columna"), _H2))
    filas = [[a.nombre, a.tipo, a.grupo or "-", (a.direccion or "completa").upper() if a.tipo == "E" else n(a.servicio) if a.servicio else "-",
              *(n(getattr(a, k), 1) for k in ("N", "Mx", "My", "Vx", "Vy"))] for a in z.acciones] or [
        [x.nombre, x.tipo, f"{n(x.factor_D)}·D", "E" if x.sismo else "-", *(n(getattr(x, k), 1) for k in ("N", "Mx", "My", "Vx", "Vy"))] for x in z.combinaciones]
    s.append(_tabla(["Nombre", "Tipo", "Grupo" if z.acciones else "Muerta", "Dir. / servicio" if z.acciones else "Sismo", "N (kN)", "Mx (kN·m)", "My (kN·m)", "Vx (kN)", "Vy (kN)"],
                    filas, [34, 20, 18, 20, 17, 17, 17, 15, 15]))
    s.append(_p(f"Comprobaciones ({r.n_combinaciones} combinaciones)", _H2))
    s.append(_tabla_comprobaciones(r.comprobaciones))
    s.append(_tabla_armado(r))
    if r.avisos:
        s.append(_p("Avisos", _H2))
        s += [_p("• " + a) for a in r.avisos]
    return s


def _tabla_armado(r: Resultado) -> KeepTogether:
    return KeepTogether([_p("Armado", _H2), _tabla(
        ["Barras según", "Cara", "Armado", "As (cm²)", "As necesaria (cm²)", "Canto útil (m)"],
        [[a.direccion, a.cara, a.texto, n(a.As / 100), n(a.As_nec / 100), n(a.d, 3)] for a in r.armados],
        [24, 22, 52, 22, 32, 22])] if r.armados else [_p("Sin armado: el hormigón no se ha podido comprobar; el motivo está en la tabla anterior.")])


def _zapata(r: Resultado) -> list:
    if isinstance(r.zapata, ZapataNSR10):
        return _zapata_nsr10(r)
    z, g = r.zapata, r.zapata.coeficientes
    est = ParagraphStyle("e", parent=_H2, textColor=COLOR[r.estado], fontSize=12)
    s: list = [_p(f"Zapata {z.nombre}", _H1), _p(f"Resultado: {r.estado}", est), _croquis(r), Spacer(1, 4)]
    s += [_p(t) for t in (
        ("Viga" if z.viga else "Pilar") + f" {n(z.pilar_x)} × {n(z.pilar_y)} m" + (f", descentrado {n(z.exc_x)} m en X y {n(z.exc_y)} m en Y" if z.exc_x or z.exc_y else "") + f". Hormigón fck = {n(z.fck, 0)} MPa, acero fyk = {n(z.fyk, 0)} MPa, "
        f"recubrimiento {n(z.recubrimiento, 0)} mm.",
        f"Peso de zapata y relleno: {n(peso(z), 1)} kN. Subpresión en la base: {n(subpresion(z), 1)} kPa.",
        f"DA-2: γG = {n(g.gamma_G)}/{n(g.gamma_G_fav)} (terreno, AN/UNE-EN 1997-1) y {n(g.gamma_G_fav_hormigon)} (hormigón, {'CTE DB SE Tabla 4.1' if g.gamma_G_fav_hormigon == 0.8 else 'valor elegido'}); γQ = {n(g.gamma_Q)}; γR;v = {n(g.gamma_Rv)}; γR;h = {n(g.gamma_Rh)}; "
        f"γc = {n(g.gamma_c)}; γs = {n(g.gamma_s)}. EQU: {n(g.equ_G_dst)}/{n(g.equ_G_stb)}/{n(g.equ_Q_dst)}.", criterio_equilibrio(g))]
    s.append(_p("Terreno", _H2))
    s.append(_tabla(["Estrato", "Espesor (m)", "γ (kN/m³)", "γsat", "φ' (°)", "φ'cv", "c' (kPa)", "cu (kPa)", "E (MPa)"],
                    [[e.nombre, n(e.espesor), n(e.gamma, 1), n(e.gamma_sat, 1), n(e.phi, 1), n(e.phi_cv, 1), n(e.c, 1), n(e.cu, 1), n(e.E, 1)]
                     for e in z.estratos], [34, 20, 20, 16, 16, 16, 18, 18, 18]))
    s.append(_p(f"Nivel freático: {'no hay' if z.nivel_freatico is None else n(z.nivel_freatico) + ' m'}. "
                f"Tensión admisible del estudio: {'no se da' if z.q_adm is None else n(z.q_adm, 0) + ' kPa (bruta)'}. "
                f"Resistencia característica q_Rk: {'no se da' if z.q_Rk is None else n(z.q_Rk, 0) + ' kPa'}."))
    s.append(_p("Terreno junto a la zapata: " + ("horizontal." if z.talud_frontal is None else
                f"desciende con β = {n(z.talud_frontal.beta, 1)}°" + descripcion_talud(z.talud_frontal) + ORIGEN_TALUD)))
    s.append(_p("Esfuerzos en la base del pilar", _H2))
    filas = [[a.nombre, a.tipo, "/".join(n(p, 1) for p in a.psis) if a.tipo == "Q" else "-", a.grupo or "-",
              n(a.N, 1), n(a.Mx, 1), n(a.My, 1), n(a.Vx, 1), n(a.Vy, 1)] for a in z.acciones] or [
        [c.nombre, c.tipo, "-", "-", n(c.N, 1), n(c.Mx, 1), n(c.My, 1), n(c.Vx, 1), n(c.Vy, 1)] for c in z.combinaciones]
    s.append(_tabla(["Nombre", "Tipo", "ψ0/ψ1/ψ2", "Grupo", "N (kN)", "Mx (kN·m)", "My (kN·m)", "Vx (kN)", "Vy (kN)"],
                    filas, [34, 16, 22, 18, 18, 18, 18, 15, 15]))
    if z.sismo:
        q = z.sismo
        s.append(_p(f"Sismo: ag/g = {n(q.ag, 3)}, S = {n(q.S)}, γφ' = {n(q.gamma_phi)}, γcu = {n(q.gamma_cu)}, sobrerresistencia {n(q.sobrerresistencia)}. "
                    + ("Esfuerzos sísmicos, con los dos signos." if q.acciones else "Combinaciones sísmicas completas.")))
        s.append(_tabla(["Nombre", "N (kN)", "Mx (kN·m)", "My (kN·m)", "Vx (kN)", "Vy (kN)"],
                        [[a.nombre, *(n(getattr(a, k), 1) for k in ("N", "Mx", "My", "Vx", "Vy"))] for a in q.acciones or q.combinaciones], [54, 24, 24, 24, 24, 24]))
    s.append(_p(f"Comprobaciones ({r.n_combinaciones} combinaciones)", _H2))
    s.append(_tabla_comprobaciones(r.comprobaciones))
    s.append(_tabla_armado(r))
    s += _desarrollo(z)
    if r.avisos:
        s.append(_p("Avisos", _H2))
        s += [_p("• " + a) for a in r.avisos]
    return s


HIPOTESIS = (
    "Zapata rígida; presiones lineales sin tracciones, también con despegue biaxial.",
    "Hundimiento por EN 1997-1 Anexo D y, si se pide, por el CTE DB SE-C Anejo F.1.1, sin factores de profundidad, con base horizontal. En los estratos que empiezan a más de "
    "1,5·B, con la carga repartida 2:1 hasta su techo y tensiones netas.",
    "Estabilidad global solo con talud declarado: Bishop simplificado en deformación plana (DA-3), con la cimentación como carga en su plano de "
    "apoyo. No se buscan superficies planas ni quebradas.",
    "Con el pilar descentrado, el punzonamiento toma en cada perímetro el momento de equilibrio respecto a su centro, como en las losas.",
    "Una viga centradora solo se tiene en cuenta en su propio cálculo.",
    "Fisuración por cálculo directo de la abertura (§7.3.4) con el recubrimiento real.",
    "No se cuentan el empuje pasivo ni la cohesión efectiva frente al deslizamiento.",
    "El asiento es elástico: no incluye consolidación, fluencia ni la influencia de zapatas vecinas.",
    "Las cargas permanentes de distinto origen se mayoran por separado (EN 1990, nota 3 de la Tabla A1.2(B)). Sin origen declarado, van "
    "con el peso las que solo comprimen en vertical y las demás se toman independientes.",
    "El sismo solo se comprueba si se dan sus esfuerzos. No se comprueban situaciones accidentales (EN 1990, 6.11) ni la unión pilar-zapata (esperas).",
)


HIPOTESIS_NSR10 = (
    "Zapata rígida; presiones lineales sin tracciones, también con despegue biaxial.",
    "Capacidad portante con la formulación del Anexo D de EN 1997-1, sin factores de profundidad, área eficaz y terreno horizontal: el Título H admite cualquier "
    "método de plasticidad o equilibrio límite documentado (H.4.2.1). Se piden a la vez el factor indirecto y el básico (H.2.4.4).",
    "La capacidad admisible del estudio se compara con la presión máxima bruta, no con la media.",
    "Las tablas del Título H no tienen fila para viento: se le exige lo mismo que a la carga gravitacional.",
    "Falla del suelo por cortante general; la local y la de punzonamiento (H.4.2.1) no se calculan.",
    "Con sismo no se usa la resistencia no drenada (Tabla H.2.4-1).",
    "Las fuerzas sísmicas sobre el suelo son las reducidas, E = Fs/R: A.3.7.2(b) y H.2.4.3 con la corrección del Decreto 945 de 2017, que quitó el R = 1,0 del texto de 2010.",
    "φ = 0,60 a cortante con sismo en estructuras DMO y DES, en una y en dos direcciones: C.9.3.4(a) no distingue.",
    "No se incluyen empujes de tierra (H), fluidos (F) ni efectos de temperatura y retracción (T) de la estructura.",
    "No se comprueban el refuerzo de la columna o del pedestal, los pasadores, las vigas de amarre (A.3.6.4.2, C.15.13), la fisuración ni los asentamientos diferenciales.",
    "El asentamiento es elástico: no incluye consolidación ni la influencia de zapatas vecinas.",
)


def _resumen(tabla: list[dict]) -> list:
    """Cuadro de un lote (``entrada.tabla_lote``), también con las zapatas que no se han podido calcular."""
    estados = [f["Estado"] for f in tabla]
    cuenta = ", ".join(f"{estados.count(e)} {e}" for e in ("CUMPLE", "NO CUMPLE", "INCOMPLETO", "ERROR") if e in estados)
    filas = []
    for f in tabla:
        color = COLOR.get(f["Estado"], COLOR["NO CUMPLE"]).hexval()[2:]
        malo = f["Estado"] == "ERROR"
        filas.append([f["Pilar"], Paragraph(f'<font color="#{color}"><b>{f["Estado"]}</b></font>', _C), *(["-"] * 4 if malo else [
            f"{n(f['Lx (m)'])} × {n(f['Ly (m)'])} × {n(f['h (m)'])}, {f['Cálculo']}",
            f"X: {f['Armado X'] or '-'}; Y: {f['Armado Y'] or '-'}", n(f["Aprov. máx."]), f["Crítica"]]),
            ("Sin página propia en esta memoria: " if malo else "") + f["Observaciones"]])
    m3 = sum(f.get("Hormigón (m³)", 0) for f in tabla)
    return [_p("Cuadro de zapatas", _H1), _p(f"{len(tabla)} zapatas: {cuenta}. Hormigón: {n(m3, 1)} m³."), Spacer(1, 4),
            _tabla(["Pilar", "Estado", "Lx × Ly × h (m)", "Armado inferior", "Aprov.", "Crítica", "Observaciones"], filas, [16, 22, 25, 32, 13, 24, 42])]


def memoria_pdf(resultados: Union[Resultado, Iterable[Resultado]], proyecto: str = "", autor: str = "",
                resumen: Optional[list[dict]] = None) -> bytes:
    """Devuelve el PDF. Acepta una zapata o una lista. ``resumen``: el cuadro de ``tabla_lote``, que va delante."""
    rs = [resultados] if isinstance(resultados, Resultado) else list(resultados)
    if not rs and not resumen:
        raise ValueError("no hay zapatas que incluir en la memoria")
    s: list = _resumen(resumen) if resumen else []
    for r in rs:
        if s:
            s.append(PageBreak())
        s += _zapata(r)
    nsr = bool(rs) and isinstance(rs[0].zapata, ZapataNSR10)
    s.append(KeepTogether([_p("Hipótesis y límites", _H2), *[_p("• " + t) for t in (HIPOTESIS_NSR10 if nsr else HIPOTESIS)]]))
    return _montar(s, proyecto, autor)


def _montar(s: list, proyecto: str, autor: str) -> bytes:
    pie = " | ".join(t for t in (proyecto, autor, date.today().strftime("%d/%m/%Y")) if t)

    def marco(c, doc):
        c.setFont("Helvetica", 7.5)
        c.setFillColor(colors.grey)
        c.drawString(18 * mm, 10 * mm, pie)
        c.drawRightString(192 * mm, 10 * mm, f"Página {doc.page}")

    b = io.BytesIO()
    SimpleDocTemplate(b, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm, bottomMargin=17 * mm,
                      title=f"Memoria de cimentación {proyecto}".strip(), author=autor).build(s, onFirstPage=marco, onLaterPages=marco)
    return b.getvalue()


HIPOTESIS_CENTRADORA = (
    "La viga cruza toda la zapata de medianería, que trabaja a flexión y cortante en el sentido perpendicular, con vuelos desde la cara de "
    "la viga. Por eso no se comprueba punzonamiento en el pilar de medianería: esa carga entra en la viga como cortante, con cercos.",
    "Dos hipótesis, y manda la peor. Reacciones centradas: reparto clásico por equilibrio. Elástica: zapatas rígidas con las rigideces de "
    "Pais y Kausel (1988) sobre semiespacio, con el E del terreno de apoyo y con el doble, y viga con la mitad de su inercia bruta.",
    "No se cuenta el apoyo del terreno bajo la viga, que en la obra puede aumentar su cortante si asienta con las zapatas.",
    "La flexión de la viga junto al pilar interior se calcula como si ella sola llevara la reacción de esa zapata: queda del lado de la seguridad.",
    "Cada zapata resiste su propio esfuerzo horizontal. La viga no se comprueba como tirante, a torsión ni frente a sismo.",
)


def _diagrama(s, bajo, alto, titulo: str, unidad: str) -> Drawing:
    d = Drawing(170 * mm, 36 * mm)
    x0, ancho, y0, y1 = 12 * mm, 146 * mm, 4 * mm, 30 * mm
    lo, hi = min(min(bajo), 0.0), max(max(alto), 0.0)
    ex, ey = ancho / (s[-1] - s[0]), (y1 - y0) / max(hi - lo, 1e-9)

    def pt(x, v):
        return x0 + (x - s[0]) * ex, y0 + (v - lo) * ey

    for v in (bajo, alto):
        d.add(PolyLine([c for x, y in list(zip(s, v))[::8] for c in pt(x, y)], strokeColor=AZUL, strokeWidth=0.8))
    d.add(Line(*pt(s[0], 0), *pt(s[-1], 0), strokeColor=colors.grey, strokeWidth=0.5))
    d.add(String(x0, 32 * mm, f"{titulo}: de {n(lo, 0)} a {n(hi, 0)} {unidad}", fontName="Helvetica", fontSize=7.5))
    return d


def _croquis_centradora(c) -> Drawing:
    d = Drawing(170 * mm, 40 * mm)
    m, i = c.medianera, c.interior
    ini, fin = c.e - c.lado(m) / 2, c.c2 + c.lado(i) / 2
    e = min(150 / (fin - ini), 26 / (max(m.D, c.h) + 0.3)) * mm
    x0, y0 = 8 * mm, 9 * mm
    trazo = dict(strokeColor=colors.black, strokeWidth=0.8)
    alto = max(m.D, c.h) + 0.3
    for z, centro, eje in ((m, c.e, 0.0), (i, c.c2, c.L)):
        d.add(Rect(x0 + (centro - c.lado(z) / 2 - ini) * e, y0, c.lado(z) * e, z.h * e, fillColor=None, **trazo))
        d.add(Rect(x0 + (eje - c.pilar(z) / 2 - ini) * e, y0 + c.h * e, c.pilar(z) * e, (alto - c.h) * e, fillColor=colors.lightgrey, **trazo))
    d.add(Rect(x0, y0, (c.L + c.pilar(i) / 2 - ini) * e, c.h * e, fillColor=None, strokeColor=AZUL, strokeWidth=1.2))
    d.add(String(x0, y0 - 9, f"Alzado: L = {n(c.L)} m entre pilares, viga de {n(c.b)} × {n(c.h)} m", fontName="Helvetica", fontSize=7))
    return d


def memoria_centradora_pdf(r, proyecto: str = "", autor: str = "") -> bytes:
    """Memoria de una viga centradora con sus dos zapatas (``ResultadoCentradora``)."""
    c = r.datos
    s: list = [_p(f"Viga centradora {c.nombre}", _H1), _p(f"Resultado: {r.estado}", ParagraphStyle("e", parent=_H2, textColor=COLOR[r.estado], fontSize=12)),
               _croquis_centradora(c),
               _p(f"Según {c.eje.upper()}. Excentricidad del pilar de medianería: {n(c.e)} m. Zapatas de {n(c.medianera.Lx)} × {n(c.medianera.Ly)} × {n(c.medianera.h)} m "
                  f"y {n(c.interior.Lx)} × {n(c.interior.Ly)} × {n(c.interior.h)} m. Recubrimiento de la viga: {n(c.recubrimiento, 0)} mm."),
               _p(f"Armado de la viga: {r.superior.texto} arriba, {r.inferior.texto} abajo, {r.cercos.texto}."),
               _p("Esfuerzos característicos en los pilares", _H2),
               _tabla(["Pilar", "Acción", "Tipo", "N (kN)", "Mx (kN·m)", "My (kN·m)", "Vx (kN)", "Vy (kN)"],
                      [[p, a.nombre, a.tipo, *(n(getattr(a, k), 1) for k in ("N", "Mx", "My", "Vx", "Vy"))]
                       for p, z in (("Medianería", c.medianera), ("Interior", c.interior)) for a in z.acciones], [28, 34, 14, 20, 20, 20, 19, 19]),
               _p("Reacciones características en las zapatas, sin su peso ni el relleno", _H2),
               _tabla(["Hipótesis", "Acción", "R1 (kN)", "M1 (kN·m)", "R2 (kN)", "M2 (kN·m)"],
                      [[f["hipotesis"], f["accion"], n(f["R1"], 1), n(f["M1"], 1), n(f["R2"], 1), n(f["M2"], 1)] for f in r.reacciones], [44, 38, 23, 23, 23, 23]),
               _p("Envolvente ELU de la viga", _H2), _diagrama(r.s, *r.M, "Momento, positivo si tracciona abajo", "kN·m"),
               _diagrama(r.s, *r.V, "Cortante", "kN"),
               _p("Comprobaciones de la viga", _H2), _tabla_comprobaciones(r.comprobaciones)]
    s += [_p("• " + a) for a in r.avisos]
    for t, z in (("Zapata de medianería", r.medianera), ("Zapata interior", r.interior)):
        s += [PageBreak(), _p(f"{t}, con las reacciones que le deja la viga. Las tablas de esfuerzos son las equivalentes de una de las hipótesis; "
                              "cada comprobación es la peor de todas."), *_zapata(z)]
    s.append(KeepTogether([_p("Hipótesis y límites", _H2), *[_p("• " + t) for t in HIPOTESIS_CENTRADORA + tuple(h for h in HIPOTESIS if "centradora" not in h)]]))
    return _montar(s, proyecto, autor)
