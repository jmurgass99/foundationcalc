"""Memoria de cálculo en PDF de la losa de cimentación."""

from __future__ import annotations

from typing import Iterable, Union

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import KeepTogether, PageBreak, Spacer, Table

from ..zapatas.calculo import peso, subpresion
from ..zapatas.memoria import _H1, _H2, COLOR, _montar, _p, _tabla, _tabla_comprobaciones, n, ORIGEN_TALUD, criterio_equilibrio, descripcion_talud
from .calculo import _area, como_zapata, resultante
from .modelo import Losa, ResultadoLosa

ROJO, AZUL = colors.HexColor("#b3261e"), colors.HexColor("#1f4e79")
MAPAS = {"M_inf_x": "Momento, cara inferior, barras X (kN·m/m)", "M_inf_y": "Momento, cara inferior, barras Y (kN·m/m)",
         "M_sup_x": "Momento, cara superior, barras X (kN·m/m)", "M_sup_y": "Momento, cara superior, barras Y (kN·m/m)",
         "asiento": "Asiento (mm)"}


def _planta(d: Drawing, l: Losa, x0: float, y0: float, e: float, nombres: bool) -> None:
    d.add(Rect(x0, y0, l.Lx * e, l.Ly * e, fillColor=None, strokeColor=colors.black, strokeWidth=0.8))
    for a in l.apoyos:
        d.add(Rect(x0 + (a.x - a.bx / 2) * e, y0 + (a.y - a.by / 2) * e, a.bx * e, a.by * e,
                   fillColor=colors.grey, strokeColor=colors.black, strokeWidth=0.4))
        if nombres:
            arriba = (l.Ly - a.y - a.by / 2) * e > 9        # si no cabe encima, debajo
            d.add(String(x0 + a.x * e, y0 + ((a.y + a.by / 2) * e + 2 if arriba else (a.y - a.by / 2) * e - 7), a.nombre[:10], fontName="Helvetica", fontSize=6, textAnchor="middle"))


def _planos_armado(r: ResultadoLosa) -> Drawing:
    """Una planta por cara, con las zonas de refuerzo numeradas como en la tabla."""
    l = r.losa
    e = min(80 * mm / l.Lx, 65 * mm / l.Ly)
    d = Drawing(170 * mm, l.Ly * e + 9 * mm)
    for k, cara in enumerate(("inferior", "superior")):
        x0, y0 = (2 + 86 * k) * mm, 7 * mm
        _planta(d, l, x0, y0, e, False)
        for i, z in enumerate(r.refuerzos, 1):
            if z.cara != cara:
                continue
            c = ROJO if z.direccion == "X" else AZUL
            d.add(Rect(x0 + z.x0 * e, y0 + z.y0 * e, (z.x1 - z.x0) * e, (z.y1 - z.y0) * e, fillColor=None, strokeColor=c, strokeWidth=0.8,
                       strokeDashArray=None if z.direccion == "X" else [3, 2]))
            d.add(String(x0 + z.x0 * e + 2, y0 + z.y1 * e - 7, str(i), fontName="Helvetica-Bold", fontSize=6.5, fillColor=c))
        d.add(String(x0 + l.Lx * e / 2, 2, f"Refuerzos, cara {cara} (continuo: barras X; a trazos: barras Y)", fontName="Helvetica",
                     fontSize=6.5, textAnchor="middle"))
    return d


def _mapa(r: ResultadoLosa, clave: str, ancho: float) -> Drawing:
    l, M = r.losa, r.mapas[clave]
    e = min(ancho / l.Lx, 48 * mm / l.Ly)
    d = Drawing(ancho + 3 * mm, l.Ly * e + 13 * mm)
    dx, dy = r.elemento
    y0 = 9 * mm
    hi, lo = max(map(max, M)), min(map(min, M))
    lo = lo if clave == "asiento" else 0.0
    claro, oscuro = colors.HexColor("#eef4fa"), colors.HexColor("#0b3d6b")
    tono = lambda v: colors.linearlyInterpolatedColor(claro, oscuro, 0, 1, (v - lo) / (hi - lo) if hi > lo else 0)     # noqa: E731
    for i, fila in enumerate(M):
        for j, v in enumerate(fila):
            c = tono(v)
            d.add(Rect(j * dx * e, y0 + i * dy * e, dx * e, dy * e, fillColor=c, strokeColor=c, strokeWidth=0.2))
    _planta(d, l, 0, y0, e, False)
    d.add(String(0, y0 + l.Ly * e + 3, MAPAS[clave], fontName="Helvetica-Bold", fontSize=7))
    for k in range(20):
        c = tono(lo + (hi - lo) * k / 19)
        d.add(Rect(k * 2 * mm, 4.5 * mm, 2 * mm, 2.5 * mm, fillColor=c, strokeColor=c, strokeWidth=0.2))
    d.add(String(0, 1.5 * mm, n(lo, 0), fontName="Helvetica", fontSize=6.5))
    d.add(String(40 * mm, 1.5 * mm, n(hi, 0), fontName="Helvetica", fontSize=6.5, textAnchor="end"))
    return d


HIPOTESIS = (
    "Losa rectangular, sin huecos y de canto constante, calculada como placa de Mindlin con hormigón sin fisurar. No se cuenta la "
    "rigidez de la estructura ni de los muros, lo que aumenta los asientos diferenciales.",
    "El terreno no admite tracciones. Con ks se cubren ks/variación, ks y ks·variación. Con E en todos los estratos se añade el medio "
    "elástico, con tensiones de Boussinesq y deformación Δσz/E. El armado cubre la envolvente de todos los modelos.",
    "Las cargas entran en la huella real de cada apoyo, sin repartirlas hasta el plano medio. Se arma con el momento en la cara del apoyo, "
    "sumando el momento torsor (Wood-Armer).",
    "Hundimiento, vuelco y deslizamiento con la losa como cimentación rígida única, DA-2 y Anejo Nacional español. No se comprueba "
    "la rotura local bajo un pilar.",
    "El cortante es la media en un ancho 2d. El punzonamiento descuenta la reacción del terreno calculada dentro de cada perímetro. "
    "El momento de punzonamiento es el de equilibrio respecto al centro de cada perímetro, con el pilar y la reacción del terreno que encierra "
    "(§6.4.3(3) y Tabla 6.1). β no baja de 1,15, 1,40 en borde y 1,50 en esquina. Un pilar es de borde si el perímetro prolongado hasta el borde es más corto (§6.4.2(4)) o si el borde está a menos de 2d. El resultado en borde y esquina no está contrastado con un ejemplo publicado. Con el pilar traccionado se comprueba también hacia arriba. No se dimensiona armadura transversal.",
    "El asiento es elástico y solo de la tensión neta: el de la bruta, reducido en proporción a lo excavado. No incluye consolidación, "
    "fluencia ni recompresión del fondo. La distorsión se calcula con la tensión bruta.",
    "Límites de asiento y distorsión: orientativos, del Anexo H de EN 1997-1, que es informativo. Deben fijarse en cada proyecto.",
    "Las cargas permanentes de distinto origen se mayoran por separado (EN 1990, nota 3 de la Tabla A1.2(B)). Sin origen declarado, van "
    "con el peso las que solo comprimen en vertical y las demás se toman independientes.",
    "No se comprueban sismo, situaciones accidentales (EN 1990, 6.11), retracción, esperas, juntas, estanquidad ni fases de obra.",
)


def _losa(r: ResultadoLosa) -> list:
    l, g = r.losa, r.losa.coeficientes
    z = como_zapata(l)
    est = ParagraphStyle("e", parent=_H2, textColor=COLOR[r.estado], fontSize=12)
    e = min(110 * mm / l.Lx, 65 * mm / l.Ly)
    planta = Drawing(170 * mm, l.Ly * e + 4 * mm)
    _planta(planta, l, 2 * mm, 1 * mm, e, True)
    s: list = [_p(f"Losa {l.nombre}", _H1), _p(f"Resultado: {r.estado}", est), planta, Spacer(1, 4)]
    s += [_p(t) for t in (
        f"Planta {n(l.Lx)} × {n(l.Ly)} m, canto {n(l.h)} m, apoyada a {n(l.D)} m de profundidad. Hormigón fck = {n(l.fck, 0)} MPa, acero "
        f"fyk = {n(l.fyk, 0)} MPa, recubrimiento {n(l.recubrimiento, 0)} mm.",
        f"Peso propio {n(peso(z), 0)} kN. " + ("Sin freático." if l.nivel_freatico is None else
                                               f"Freático a {n(l.nivel_freatico)} m; subpresión {n(subpresion(z), 1)} kPa."),
        ("Sin módulo de balasto." if l.ks is None else f"Balasto de la losa ks = {n(l.ks / 1e3, 1)} MN/m³, con variación ×/÷ {n(l.variacion_ks, 1)}."
         + "".join(f" Zona x {n(z.x0)} a {n(z.x1)}, y {n(z.y0)} a {n(z.y1)} m: {n(z.ks / 1e3, 1)} MN/m³." for z in l.zonas_ks))
        + ("" if l.talud_frontal is None else f" Terreno descendente junto a la losa, β = {n(l.talud_frontal.beta, 1)}°"
                                              + descripcion_talud(l.talud_frontal) + ORIGEN_TALUD)
        + ("" if l.q_Rk is None else f" Resistencia característica q_Rk = {n(l.q_Rk, 0)} kPa.")
        + (f" Elementos de {n(r.elemento[0])} × {n(r.elemento[1])} m." if r.elemento else ""),
        f"DA-2: γG = {n(g.gamma_G)}/{n(g.gamma_G_fav)} (terreno, AN/UNE-EN 1997-1) y {n(g.gamma_G_fav_hormigon)} (hormigón, {'CTE DB SE Tabla 4.1' if g.gamma_G_fav_hormigon == 0.8 else 'valor elegido'}); γQ = {n(g.gamma_Q)}; γR;v = {n(g.gamma_Rv)}; γR;h = {n(g.gamma_Rh)}; "
        f"γc = {n(g.gamma_c)}; γs = {n(g.gamma_s)}. UPL: {n(l.upl_G_dst)}/{n(l.upl_G_stb)}.", criterio_equilibrio(g))]
    s.append(_p("Terreno", _H2))
    s.append(_tabla(["Estrato", "Espesor (m)", "γ (kN/m³)", "γsat", "φ' (°)", "φ'cv", "c' (kPa)", "cu (kPa)", "E (MPa)"],
                    [[t.nombre, n(t.espesor), n(t.gamma, 1), n(t.gamma_sat, 1), n(t.phi, 1), n(t.phi_cv, 1), n(t.c, 1), n(t.cu, 1), n(t.E, 1)]
                     for t in l.estratos], [34, 20, 20, 16, 16, 16, 18, 18, 18]))
    s.append(_p("Resultante de cada hipótesis en el centro de la losa", _H2))
    filas = []
    for i, h in enumerate(l.hipotesis):
        R = resultante(l, i)
        filas.append([h.nombre, h.tipo + (f" ({h.categoria})" if h.categoria else ""), n(h.q, 1), *[n(R[k], 0) for k in ("N", "Mx", "My", "Vx", "Vy")]])
    s.append(_tabla(["Hipótesis", "Tipo", "q (kPa)", "N (kN)", "Mx (kN·m)", "My (kN·m)", "Vx (kN)", "Vy (kN)"], filas,
                    [40, 34, 16, 18, 18, 18, 15, 15]))
    ap = [[h.nombre, c.apoyo, *[n(getattr(c, k), 0) for k in ("N", "Mx", "My", "Vx", "Vy")]] for h in l.hipotesis for c in h.cargas]
    if ap:
        s += [_p("Cargas por apoyo", _H2),
              _tabla(["Hipótesis", "Apoyo", "N (kN)", "Mx (kN·m)", "My (kN·m)", "Vx (kN)", "Vy (kN)"], ap, [44, 30, 20, 20, 20, 20, 20])]
    s += [_p(f"Comprobaciones ({r.n_combinaciones} combinaciones)", _H2), _tabla_comprobaciones(r.comprobaciones)]
    if r.modelos:
        s.append(KeepTogether([_p("Extremos con cada modelo de terreno", _H2), _tabla(
            ["Combinaciones", "Modelo", "Presión máx. (kPa)", "Contacto mín. (%)", "M inferior (kN·m/m)", "M superior (kN·m/m)"],
            [[m["tipo"], m["suelo"], n(m["q_max"], 0), n(100 * m["contacto"], 0),
              *(["-", "-"] if m["tipo"] == "ELS-car" else [n(m["M_inf"], 0), n(m["M_sup"], 0)])] for m in r.modelos],
            [26, 42, 26, 26, 27, 27])]))
    if r.base_inferior and r.base_superior:
        s.append(_p("Armado", _H2))
        s.append(_tabla(["Cara", "Malla corrida en X e Y", "As (cm²/m)"], [
            [c, f"Ø{n(a.diametro, 0)} c/{n(a.separacion, 0)} mm", n(_area(a) / 100)]
            for c, a in (("inferior", r.base_inferior), ("superior", r.base_superior))], [40, 60, 40]))
        if r.refuerzos:
            s += [Spacer(1, 4), _p("Refuerzos intercalados con la malla. Los límites incluyen decalaje y anclaje."), Spacer(1, 3),
                  _tabla(["Nº", "Cara", "Barras", "Refuerzo", "x (m)", "y (m)", "As total (cm²/m)", "Necesaria"],
                         [[i, x.cara, x.direccion, x.texto, f"{n(x.x0, 1)} a {n(x.x1, 1)}", f"{n(x.y0, 1)} a {n(x.y1, 1)}", n(x.As / 100),
                           n(x.As_nec / 100)] for i, x in enumerate(r.refuerzos, 1)], [10, 20, 14, 32, 28, 28, 24, 18]),
                  Spacer(1, 6), _planos_armado(r)]
        if r.cercos:
            s += [Spacer(1, 4), _p("Armadura de punzonamiento: ramas verticales ancladas fuera de las mallas, en filas paralelas al contorno del "
                                   f"pilar. vRd,cs limitada a {n(l.k_max_punz, 1)}·vRd,c."), Spacer(1, 3),
                  _tabla(["Pilar", "Ramas por fila", "Filas", "Primera a (cm)", "Entre filas (cm)", "Asw por fila (cm²)", "Necesaria", "Hormigón solo desde (m)"],
                         [[c.pilar, f"{c.ramas}Ø{n(c.diametro, 0)}", c.filas, n(c.s1 * 100, 0), n(c.sr * 100, 0), n(c.Asw / 100), n(c.Asw_nec / 100),
                           n(c.r_out)] for c in r.cercos], [22, 24, 14, 22, 22, 24, 20, 26])]
    if r.mapas:
        claves = [k for k in MAPAS if k in r.mapas]
        dib = [_mapa(r, k, 82 * mm) for k in claves] + [""] * (len(claves) % 2)
        for i in range(0, len(dib), 2):
            t = Table([dib[i:i + 2]], colWidths=[87 * mm] * 2)
            s.append(t if i else KeepTogether([_p("Envolventes", _H2), t]))
    if r.avisos:
        s.append(_p("Avisos", _H2))
        s += [_p("• " + a) for a in r.avisos]
    return s


def memoria_losa_pdf(resultados: Union[ResultadoLosa, Iterable[ResultadoLosa]], proyecto: str = "", autor: str = "") -> bytes:
    """Devuelve el PDF. Acepta un resultado o una lista."""
    rs = [resultados] if isinstance(resultados, ResultadoLosa) else list(resultados)
    if not rs:
        raise ValueError("no hay losas que incluir en la memoria")
    s: list = []
    for i, r in enumerate(rs):
        if i:
            s.append(PageBreak())
        s += _losa(r)
    s.append(KeepTogether([_p("Hipótesis y límites", _H2), *[_p("• " + x) for x in HIPOTESIS]]))
    return _montar(s, proyecto, autor)
