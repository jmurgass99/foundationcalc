"""Memoria de cálculo en PDF de cimentaciones por pilotes."""

from __future__ import annotations

from typing import Iterable, Union

from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Spacer

from ..zapatas.memoria import _H1, _H2, COLOR, _montar, _p, _tabla, _tabla_comprobaciones, n
from .modelo import ResultadoPilotaje
from .seccion import diametro_calculo
from .terreno import capas

EJECUCION = {"entubado": "perforado entubado", "lodos": "perforado con lodos", "seco": "perforado en seco",
             "barrena": "barrena continua sin control de parámetros", "barrena_controlada": "barrena continua con control de parámetros",
             "hincado": "hincado de hormigón armado"}


def _croquis(r: ResultadoPilotaje) -> Drawing:
    p = r.pilotaje
    alto = 75 * mm
    d = Drawing(170 * mm, alto)
    negro = dict(strokeColor=colors.black, strokeWidth=0.8)
    txt = dict(fontName="Helvetica", fontSize=7)
    e = min(62 * mm / p.lado_x, 58 * mm / p.lado_y)
    cx, cy = 34 * mm, 40 * mm
    d.add(Rect(cx - p.lado_x * e / 2, cy - p.lado_y * e / 2, p.lado_x * e, p.lado_y * e, fillColor=None, **negro))
    for (x, y), N in zip(p.posiciones, r.axiles):
        d.add(Circle(cx + x * e, cy + y * e, p.D * e / 2, fillColor=colors.whitesmoke, **negro))
        if p.n <= 12:
            d.add(String(cx + x * e, cy + y * e - p.D * e / 2 - 7, f"{n(N, 0)} kN", textAnchor="middle", **txt))
    d.add(Rect(cx - p.pilar_x * e / 2, cy - p.pilar_y * e / 2, p.pilar_x * e, p.pilar_y * e, fillColor=colors.lightgrey, **negro))
    d.add(String(cx, 2, f"Planta: {n(p.lado_x)} × {n(p.lado_y)} m. Axiles de la combinación pésima", textAnchor="middle", **txt))
    # Alzado con los estratos
    fondo = p.prof_base + p.L + 3 * p.D
    ev = (alto - 8 * mm) / fondo
    eh = min(45 * mm / p.lado_x, ev * 3)
    x0, x1, xc, techo = 75 * mm, 135 * mm, 105 * mm, alto - 3 * mm
    for est, a, b in capas(p):
        if a >= fondo:
            break
        d.add(Line(x0, techo - a * ev, x1, techo - a * ev, strokeColor=colors.brown, strokeWidth=0.6))
        d.add(String(x1 + 4, techo - (a + min(b, fondo)) / 2 * ev - 2, est.nombre[:26], **txt))
    if p.nivel_freatico is not None and p.nivel_freatico < fondo:
        y = techo - p.nivel_freatico * ev
        d.add(Line(x0, y, x1, y, strokeColor=colors.blue, strokeWidth=0.6, strokeDashArray=[3, 2]))
    zb = techo - p.prof_base * ev
    for x in sorted({x for x, _ in p.posiciones}):
        d.add(Rect(xc + (x - p.D / 2) * eh, zb - p.L * ev, p.D * eh, p.L * ev, fillColor=colors.whitesmoke, **negro))
    d.add(Rect(xc - p.lado_x * eh / 2, zb, p.lado_x * eh, min(p.canto, p.prof_base + 0.5) * ev, fillColor=colors.lightgrey, **negro))
    d.add(String(xc, 2, f"Alzado (sin escala horizontal): L = {n(p.L, 1)} m", textAnchor="middle", **txt))
    return d


HIPOTESIS = (
    "Pilotes verticales iguales, de sección circular y hormigón armado, bajo un encepado rígido con pilar centrado. "
    "El encepado no transmite carga al terreno.",
    "Resistencias unitarias del CTE DB SE-C Anejo F.2.1 (F.30 a F.33), salvo qs y qp dados. Cada estrato usa cu a corto plazo, "
    "si se ha dado, y φ' a largo plazo, sin cohesión. La punta es la media de las zonas de 6 y 3 diámetros (2 y 2 en arcillas), "
    "sin superar la del estrato de apoyo, y se limita por los suelos cohesivos que haya debajo (5.11).",
    "Coeficientes γb, γs y γs;t y factor de modelo del Anejo Nacional español de UNE-EN 1997-1. El fuste a tracción es el 70 % "
    "del de compresión (CTE 5.3.5).",
    "El grupo como bloque usa Nc de Skempton o Nq sin el factor fp de pilotes, y la resistencia más baja en un ancho bajo la punta.",
    "Carga horizontal repartida por igual. Flexión con balasto elástico (CTE F.2.7), cabeza sin giro donde hay brazo entre pilotes. "
    "Rotura horizontal por los mecanismos de Broms, con acciones características y γR = 3,50 (CTE Tabla 2.1), porque el Anejo "
    "español no da un coeficiente propio.",
    "Hormigón con diámetro de cálculo reducido y γc·kf en pilotes in situ. Tope estructural con la combinación cuasipermanente.",
    "Asiento elástico (CTE F.44 a F.48), sin consolidación.",
    "Las cargas permanentes de distinto origen se mayoran por separado (EN 1990, nota 3 de la Tabla A1.2(B)). Sin origen declarado, van "
    "con el peso las que solo comprimen en vertical y las demás se toman independientes.",
    "No se comprueban sismo, situaciones accidentales (EN 1990, 6.11), pandeo, fisuración del pilote, empujes horizontales de suelos blandos cargados, estabilidad global, "
    "asientos diferenciales entre encepados ni vigas de atado.",
)


def _pilotaje(r: ResultadoPilotaje) -> list:
    p, g = r.pilotaje, r.pilotaje.g
    est = ParagraphStyle("e", parent=_H2, textColor=COLOR[r.estado], fontSize=12)
    s: list = [_p(f"Pilotes {p.nombre}", _H1), _p(f"Resultado: {r.estado}", est), _croquis(r), Spacer(1, 4)]
    sep = "" if p.n == 1 else " Separación " + " y ".join(
        f"{n(v)} m en {e}" for k, v, e in ((p.nx, p.sx, "X"), (p.ny, p.sy, "Y")) if k > 1) + "."
    s += [_p(x) for x in (
        f"{p.n} pilote(s) Ø{n(p.D * 1000, 0)} mm, {EJECUCION[p.ejecucion]}, L = {n(p.L, 1)} m.{sep} Diámetro de cálculo "
        f"{n(diametro_calculo(p) * 1000, 0)} mm.",
        f"Encepado {n(p.lado_x)} × {n(p.lado_y)} × {n(p.canto)} m, base a {n(p.prof_base)} m de profundidad. Pilar {n(p.pilar_x)} × "
        f"{n(p.pilar_y)} m. " + ("Sin freático." if p.nivel_freatico is None else f"Freático a {n(p.nivel_freatico)} m."),
        f"Hormigón fck = {n(p.fck, 0)} MPa, acero fyk = {n(p.fyk, 0)} MPa. Recubrimiento {n(p.recubrimiento, 0)} mm en pilotes y "
        f"{n(p.recubrimiento_encepado, 0)} mm en encepado.",
        f"DA-2: γG = {n(g.gamma_G)}/{n(g.gamma_G_fav)} (terreno, AN/UNE-EN 1997-1) y {n(g.gamma_G_fav_hormigon)} (hormigón, {'CTE DB SE Tabla 4.1' if g.gamma_G_fav_hormigon == 0.8 else 'valor elegido'}); γQ = {n(g.gamma_Q)}; γb = {n(g.gamma_b)}; γs = {n(g.gamma_s)}; "
        f"γs;t = {n(g.gamma_st)}; modelo {n(g.modelo)} a compresión y {n(g.modelo_t)} a tracción. "
        f"γc = {n(g.gamma_c)}; kf = {n(g.kf if p.ejecucion != 'hincado' else 1.0)}; γs acero = {n(g.gamma_s_acero)}.")]
    s.append(_p("Terreno", _H2))
    s.append(_tabla(["Estrato", "Espesor (m)", "γ / γsat", "φ' (°)", "cu (kPa)", "qs / qp (kPa)", "E (MPa)", "nh (MN/m4)", "β neg."],
                    [[e.nombre, n(e.espesor), f"{n(e.gamma, 1)} / {n(e.gamma_sat, 1)}", n(e.phi, 1),
                      n(e.cu, 0) + (f" + {n(e.cu_incremento, 1)}·z" if e.cu_incremento else ""), f"{n(e.qs, 0)} / {n(e.qp, 0)}",
                      n(e.E, 0), n(e.nh, 1), n(e.beta_neg)] for e in p.estratos], [36, 17, 22, 14, 22, 23, 14, 15, 11]))
    s.append(_p("Acciones en la base del pilar (kN, kN·m)", _H2))
    s.append(_tabla(["Nombre", "Tipo", "N", "Mx", "My", "Vx", "Vy"],
                    [[a.nombre, a.tipo + (f" ({a.categoria})" if getattr(a, "categoria", None) else ""),
                      *[n(getattr(a, k), 1) for k in ("N", "Mx", "My", "Vx", "Vy")]] for a in p.acciones or p.combinaciones],
                    [44, 40, 18, 18, 18, 18, 18]))
    if r.resistencias:
        s.append(KeepTogether([_p("Resistencia de un pilote (kN)", _H2), _tabla(
            ["Situación", "qp (kPa)", "Punta", "Fuste", "Fuste por estratos", "Rc;d", "Rt;d"],
            [[x["situacion"], n(x["qp"], 0), n(x["Rb"], 0), n(x["Rs"], 0),
              "; ".join(f"{t[0]} {n(t[3], 0)}" for t in x["tramos"]), n(x["Rcd"], 0), n(x["Rtd"], 0)] for x in r.resistencias],
            [28, 18, 17, 17, 60, 17, 17])]))
    s += [_p("Comprobaciones", _H2), _tabla_comprobaciones(r.comprobaciones)]
    if r.armados:
        s.append(KeepTogether([_p("Armado", _H2), _tabla(
            ["Posición", "Armado", "As (cm² o cm²/m)", "As necesaria", "Notas"],
            [[a.posicion, a.texto, n(a.As / 100), n(a.As_nec / 100), a.nota] for a in r.armados], [52, 32, 26, 22, 42])]))
    if r.avisos:
        s.append(_p("Avisos", _H2))
        s += [_p("• " + a) for a in r.avisos]
    return s


def memoria_pilotes_pdf(resultados: Union[ResultadoPilotaje, Iterable[ResultadoPilotaje]], proyecto: str = "", autor: str = "") -> bytes:
    """Devuelve el PDF. Acepta un resultado o una lista."""
    rs = [resultados] if isinstance(resultados, ResultadoPilotaje) else list(resultados)
    if not rs:
        raise ValueError("no hay pilotes que incluir en la memoria")
    s: list = []
    for i, r in enumerate(rs):
        if i:
            s.append(PageBreak())
        s += _pilotaje(r)
    s.append(KeepTogether([_p("Hipótesis y límites", _H2), *[_p("• " + x) for x in HIPOTESIS]]))
    return _montar(s, proyecto, autor)
