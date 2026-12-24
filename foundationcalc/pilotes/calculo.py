"""Comprobación de una cimentación por pilotes con encepado rígido.

Geotecnia: EN 1997-1 §7 con DA-2 y el Anejo Nacional español (γb, γs, γs;t y
coeficiente de modelo de 1,40); resistencias unitarias del CTE DB SE-C Anejo F o
del estudio geotécnico. Hormigón: EN 1992-1-1 con el Anejo Nacional español.
"""

from __future__ import annotations

import math
from typing import Optional

from ..design.reinforcement import anchorage_length_ec2
from ..zapatas.calculo import GAMMA_W, _comp, _n, _ratio, _sin, alfa_patilla
from ..zapatas.combinaciones import Comb, generar
from ..zapatas.modelo import Comprobacion, Estado
from . import terreno as t
from .modelo import TOPE, ArmadoPilote, ArmadoResultado, Pilotaje, ResultadoPilotaje
from .seccion import Seccion, elegir

EC7, EC2 = "EN 1997-1", "EN 1992-1-1"


class _Lateral:
    """Respuesta horizontal del pilote. Es lineal: se resuelve una vez por eje para H = 1 y M = 1 y se combina."""

    def __init__(self, p: Pilotaje):
        self.p, self._unit = p, {}

    def _unitaria(self, eje: str, empotrada: bool, H: float, M: float) -> t.Flexion:
        clave = (eje, H, M)
        if clave not in self._unit:
            p, m = self.p, t.factor_grupo_T(self.p, eje)
            self._unit[clave] = t.viga_winkler(p.L, p.Ec * math.pi * p.D ** 4 / 64, lambda z: t.balasto(p, z, m), H, M, empotrada)
        return self._unit[clave]

    def empotramiento(self, eje: str) -> float:
        """Momento en cabeza por unidad de carga horizontal (m), con el giro impedido."""
        return abs(self._unitaria(eje, True, 1.0, 0.0).M0)

    def __call__(self, r: "_Reparto") -> tuple[float, float, float]:
        """(M, V, desplazamiento en cabeza en mm), con las dos direcciones a la vez."""
        Ms, Vs, ys = [0.0], [0.0], [0.0]
        for eje in "XY":
            H, M = r.Hd[eje], r.M[eje]
            partes = [(c, self._unitaria(eje, r.empotrada[eje], *u)) for c, u in ((H, (1.0, 0.0)), (M, (0.0, 1.0))) if c > 1e-6]
            if partes:
                Ms.append(float(abs(sum(c * f.momentos for c, f in partes)).max()))
                Vs.append(float(abs(sum(c * f.cortantes for c, f in partes)).max()))
                ys.append(sum(c * f.y0 for c, f in partes))
        return math.hypot(*Ms), math.hypot(*Vs), math.hypot(*ys)


class _Reparto:
    """Esfuerzos en cabeza de los pilotes para una combinación, con encepado rígido."""

    def __init__(self, p: Pilotaje, c: Comb, lateral: _Lateral, F_neg: float = 0.0):
        A = p.lado_x * p.lado_y
        self.c = c
        W = p.gamma_hormigon * A * p.canto + p.gamma_relleno * max(p.prof_base - p.canto, 0.0) * (A - p.pilar_x * p.pilar_y)
        # La subpresión del encepado solo descuenta al buscar el axil mínimo
        zw = p.nivel_freatico if p.nivel_freatico is not None else math.inf
        U = GAMMA_W * max(p.prof_base - zw, 0.0) * A
        self.V = c.N + c.g_peso * W
        Mx, My = c.Mx + c.Vy * p.canto, c.My + c.Vx * p.canto
        Ix, Iy = sum(y * y for _, y in p.posiciones), sum(x * x for x, _ in p.posiciones)
        # Las cabezas empotradas devuelven al encepado su momento de empotramiento, que también se equilibra con axiles
        self.falta = ""
        try:
            Mx += c.Vy * lateral.empotramiento("Y") if Ix and c.Vy else 0.0
            My += c.Vx * lateral.empotramiento("X") if Iy and c.Vx else 0.0
        except t.FaltaDato as err:
            self.falta = f"El axil de los pilotes depende del momento en sus cabezas empotradas. {err}"
        dN = [(My * x / Iy if Iy else 0.0) + (Mx * y / Ix if Ix else 0.0) for x, y in p.posiciones]
        self.N = [self.V / p.n + d for d in dN]
        self.N_max = max(self.N) + F_neg
        self.N_min = min((self.V - U) / p.n + d for d in dN)
        self.V_min = self.V - U
        self.H = math.hypot(c.Vx, c.Vy) / p.n
        # Sin brazo entre pilotes el momento baja a las cabezas, con el desvío de ejecución
        e = 0.0 if p.arriostrado else (p.excentricidad if p.excentricidad is not None else min(0.1 * p.D, 0.15))
        N = self.N_max if self.N_max > 0 else 0.0
        self.M = {"X": 0.0 if Iy else abs(My) / p.n, "Y": 0.0 if Ix else abs(Mx) / p.n}
        if not (Ix and Iy):                       # el desvío se pone en la dirección que ya tiene más momento
            self.M[max((k for k, I in (("X", Iy), ("Y", Ix)) if not I), key=self.M.get)] += N * e
        self.empotrada = {"X": Iy > 0, "Y": Ix > 0}
        self.Hd = {"X": abs(c.Vx) / p.n, "Y": abs(c.Vy) / p.n}


def _resistencias(p: Pilotaje) -> tuple[list[t.Resistencia], list[str]]:
    """Resistencias que se han podido calcular y lo que falta para las demás."""
    rs, falta = [], []
    for corto in ((True, False) if t.hay_cu(p) else (False,)):
        try:
            rs.append(t.resistencia(p, corto))
        except t.FaltaDato as err:
            falta.append(f"{'corto' if corto else 'largo'} plazo: {err}")
    return rs, falta


def _hundimiento(p: Pilotaje, rs, falta, elu: list[_Reparto], F_neg: float) -> list[Comprobacion]:
    datos = ("hundimiento", "Hundimiento del pilote más cargado", f"{EC7} §7.6.2.3")
    eta = t.eficiencia(p)
    exceso, _ = t.pesos_pilote(p)
    g = p.g
    pesimo = max(elu, key=lambda r: r.N_max)
    Ed = pesimo.N_max + g.gamma_G * exceso
    filas = []
    for r in rs:
        Rd = eta * r.Rd(p)
        det = f"{r.situacion}; punta {_n(r.Rb, 0)} y fuste {_n(r.Rs, 0)} kN antes de coeficientes"
        det += f"; η = {_n(eta)}" if eta < 1 else ""
        det += f"; rozamiento negativo {_n(F_neg, 0)} kN" if F_neg else ""
        filas.append((_ratio(Ed, Rd), Ed, Rd, pesimo.c.nombre, det + (f"; {r.nota}" if r.nota else "")))
    out = [_comp(*datos, filas, "kN")] if filas else []
    if falta and not (out and out[0].estado is Estado.NO_CUMPLE):
        out.append(_sin("hundimiento_falta" if out else datos[0], datos[1], datos[2], " ".join(falta)))
    if p.n > 1:
        d = ("bloque", "Hundimiento del grupo como bloque", f"{EC7} §7.6.2.1(3)")
        filas, sin = [], []
        pes = max(elu, key=lambda r: r.V)
        for corto in ((True, False) if t.hay_cu(p) else (False,)):
            try:
                Rb, Rs, _ = t.bloque(p, corto)
            except t.FaltaDato as err:
                sin.append(str(err))
                continue
            Rd = (Rb / g.gamma_b + Rs / g.gamma_s) / g.modelo
            E = pes.V + p.n * (F_neg + g.gamma_G * exceso)
            filas.append((_ratio(E, Rd), E, Rd, pes.c.nombre, "a corto plazo" if corto else "a largo plazo"))
        if filas:
            out.append(_comp(*d, filas, "kN"))
        if sin and not (filas and out[-1].estado is Estado.NO_CUMPLE):
            out.append(_sin("bloque_falta" if filas else d[0], d[1], d[2], " ".join(sin)))
    return out


def _arranque(p: Pilotaje, rs, falta, elu: list[_Reparto]) -> list[Comprobacion]:
    r0 = min(elu, key=lambda r: r.N_min)
    if r0.N_min >= 0:
        return []
    g = p.g
    _, W = t.pesos_pilote(p)
    d = ("arranque", "Arranque del pilote más traccionado", f"{EC7} §7.6.3.3")
    if not rs:
        return [_sin(*d, " ".join(falta))]
    Ed = -r0.N_min
    filas = []
    for r in rs:
        Rd = r.Rtd(p) + g.gamma_G_fav * W
        filas.append((_ratio(Ed, Rd), Ed, Rd, r0.c.nombre, f"{r.situacion}; {_n(g.reduccion_traccion * 100, 0)} % del fuste a "
                      f"compresión, más {_n(g.gamma_G_fav * W, 0)} kN de peso del pilote"))
    out = [_comp(*d, filas, "kN")]
    if falta and out[0].estado is not Estado.NO_CUMPLE:
        out.append(_sin("arranque_falta", d[1], d[2], " ".join(falta)))
    v = min(elu, key=lambda r: r.V_min)
    if p.n > 1 and v.V_min < 0:
        filas = []
        for r in rs:
            Rs, Wt = t.fuste_bloque(p, r.situacion == "a corto plazo")
            Rd = g.reduccion_traccion * Rs / (g.modelo_t * g.gamma_st) + 0.9 * Wt
            filas.append((_ratio(-v.V_min, Rd), -v.V_min, Rd, v.c.nombre, f"{r.situacion}; 0,9 del peso efectivo del terreno del bloque"))
        out.append(_comp("arranque_bloque", "Arranque del grupo como bloque", f"{EC7} §7.6.3.1(4)", filas, "kN"))
    return out


def _tope(p: Pilotaje, cp: list[_Reparto]) -> Comprobacion:
    if p.tope is not None:
        s, det = p.tope, "tope dado"
    elif p.ejecucion == "hincado":
        s, det = 0.3 * p.fck, "0,3·fck"
    else:
        s, det = TOPE[p.ejecucion][1 if p.en_roca else 0], "roca" if p.en_roca else "suelo firme"
    r = max(cp, key=lambda x: x.N_max)
    N = r.N_max + t.pesos_pilote(p)[0]
    R = s * 1000 * p.A
    return _comp("tope", "Tope estructural", "AN/UNE-EN 1997-1 AN.4.1.4",
                 [(_ratio(N, R), N, R, r.c.nombre, f"{_n(s, 1)} MPa, {det}; combinación cuasipermanente")], "kN")


def _asiento(p: Pilotaje, rs, falta, car: list[_Reparto]) -> Comprobacion:
    d = ("asiento", "Asiento", "CTE DB SE-C F.2.6")
    if not rs:
        return _sin(*d, " ".join(falta))
    r = min(rs, key=lambda x: x.Rb + x.Rs)
    a, v = max(car, key=lambda x: x.N_max), max(car, key=lambda x: x.V)
    s1 = t.asiento_individual(p, r, max(a.N_max, 0.0))
    filas = [(s1 / p.asiento_limite, s1, p.asiento_limite, a.c.nombre, "pilote aislado (F.44)")]
    if p.n > 1:
        try:
            s2, B, esp = t.asiento_grupo(p, r, max(v.V, 0.0) + (a.N_max - max(a.N)) * p.n)
        except t.FaltaDato as err:
            return _comp(*d, filas, "mm") if filas[0][0] > 1 else _sin(*d, str(err))
        filas.append((s2 / p.asiento_limite, s2, p.asiento_limite, v.c.nombre,
                      f"grupo, zapata equivalente de {_n(B, 1)} m de lado menor y {_n(esp, 1)} m de terreno; sin consolidación"))
    return _comp(*d, filas, "mm")


def _estructural(p: Pilotaje, elu: list[_Reparto], lateral: _Lateral):
    """(comprobaciones, armados, sección elegida o None)."""
    d = ("flexocompresion", "Flexocompresión del pilote", f"{EC2} §6.1")
    try:
        casos = [(r, *lateral(r)[:2]) for r in elu]
    except t.FaltaDato as err:
        return [_sin(*d, str(err)), _sin("cortante", "Cortante del pilote", f"{EC2} §6.2", str(err))], [], None
    exceso = p.g.gamma_G * t.pesos_pilote(p)[0]

    def peor(s: Seccion):
        return max(((s.aprovechamiento(N, M), M, s.MRd(N), r.c.nombre, f"N = {_n(N, 0)} kN")
                    for r, M, _ in casos for N in (r.N_max + exceso, r.N_min)), key=lambda x: x[0])

    a = p.armado or elegir(p, lambda s: peor(s)[0] <= 1)
    if a is None:
        a = ArmadoPilote(n=6, diametro=32)
        s = Seccion(p, a)
        c = _comp(*d, [peor(s)], "kN·m")
        if c.estado is Estado.CUMPLE:
            return [_sin(*d, "No cabe un armado con las cuantías y separaciones de norma: revisa diámetro y recubrimiento.")], [], None
        c.detalle += "; ningún armado de catálogo es suficiente"
        return [c], [], None
    s = Seccion(p, a)
    u, M, MR, comb, det = peor(s)
    comp = [_comp(*d, [(u, M, MR, comb, f"{a.n}Ø{a.diametro:.0f}; {det}; diámetro de cálculo {_n(s.d, 0)} mm")], "kN·m"),
            _comp("cuantia", "Armadura mínima y separación", f"{EC2} §9.8.5",
                  [(max(s.As_min / s.As, s.entre_ejes / 200, 80 / s.libre if s.libre > 0 else math.inf, 6 / a.n, 12 / a.diametro),
                    s.As_min / 100, s.As / 100, "", f"barras cada {_n(s.entre_ejes, 0)} mm en el perímetro (máximo 200)")], "cm²")]
    filas, asw = [], 0.0
    for r, _, V in casos:
        Vc, Vmax, nec = s.cortante(V, r.N_min)
        asw = max(asw, nec)
        filas.append((_ratio(V, Vmax if nec else Vc), V, Vmax if nec else Vc, r.c.nombre,
                      "con cercos; Rd = VRd,max" if nec else "basta el hormigón"))
    comp.append(_comp("cortante", "Cortante del pilote", f"{EC2} §6.2", filas, "kN"))
    smax = min(15 * a.diametro, 300.0)
    phi_c, sep = s.cerco, smax
    for phi_c in [x for x in (8.0, 10.0, 12.0, 16.0) if x >= s.cerco - 1e-9]:
        sep = min(smax, 2 * math.pi * phi_c ** 2 / 4 * 1000 / asw if asw else smax)
        if sep >= 100:
            break
    if sep < 100:
        comp.append(_comp("cercos", "Cercos del pilote", f"{EC2} §6.2.3", [(100 / sep, asw / 100, math.pi * 128 / 100 * 10, "", "separación menor de 100 mm")], "cm²/m"))
    sep = max(math.floor(sep / 25) * 25, 50)
    arm = [ArmadoResultado(posicion="Pilote, longitudinal", texto=f"{a.n}Ø{a.diametro:.0f}", As=s.As, As_nec=s.As_min,
                           nota="en toda la longitud, salvo justificación"),
           ArmadoResultado(posicion="Pilote, cercos o espiral", texto=f"Ø{phi_c:.0f} c/{sep:.0f} mm",
                           As=2 * math.pi * phi_c ** 2 / 4 * 1000 / sep, As_nec=asw)]
    return comp, arm, s


def _horizontal(p: Pilotaje, car: list[_Reparto], s: Optional[Seccion], lateral: _Lateral) -> list[Comprobacion]:
    dr = ("horizontal", "Rotura horizontal del terreno", "CTE DB SE-C 5.3.6")
    dd = ("desplazamiento", "Desplazamiento horizontal en cabeza", "CTE DB SE-C F.2.7")
    out = []
    casos = [r for r in car if r.H > 1e-6]
    if not casos:
        return []
    if any(r.H * p.n > 0.1 * max(r.V, 0.0) for r in casos):
        if s is None:
            out.append(_sin(*dr, "Depende del momento resistente del pilote, que no se ha podido determinar."))
        else:
            filas = []
            try:
                for corto in ((True, False) if t.hay_cu(p) else (False,)):
                    reac = t.reaccion_limite(p, corto)
                    for r in casos:
                        # Dirección de la resultante: si algún eje no tiene brazo, la cabeza se toma libre
                        emp = all(r.empotrada[k] for k in "XY" if r.Hd[k] > 1e-6)
                        M = math.hypot(*[r.M[k] for k in "XY"])
                        My = min(s.MRd(max(r.N_max, 0.0)), s.MRd(r.N_min))
                        Hu, mec = t.rotura_horizontal(reac, My, 0.0 if emp else M / r.H, emp)
                        bg = min([(p.ny - 1) * p.sy + p.D] * (r.Hd["X"] > 1e-6) + [(p.nx - 1) * p.sx + p.D] * (r.Hd["Y"] > 1e-6))
                        Hg = float(reac[0][-1]) * bg / p.D
                        R = min(Hu * p.n, Hg if p.n > 1 else math.inf)
                        if R < Hu * p.n:
                            mec = "grupo como pilote equivalente"
                        Rd = R / p.g.gamma_horizontal
                        filas.append((_ratio(r.H * p.n, Rd), r.H * p.n, Rd, r.c.nombre,
                                      f"{'a corto' if corto else 'a largo'} plazo; {mec}; acciones características y γR = {_n(p.g.gamma_horizontal)}"))
                out.append(_comp(*dr, filas, "kN"))
            except t.FaltaDato as err:
                c = _comp(*dr, filas, "kN") if filas else None
                out.append(c if c and c.estado is Estado.NO_CUMPLE else _sin(*dr, str(err)))
    try:
        filas = []
        for r in casos:
            y = lateral(r)[2]
            filas.append((y / p.desplazamiento_limite, y, p.desplazamiento_limite, r.c.nombre, "balasto elástico, sección sin fisurar"))
        out.append(_comp(*dd, filas, "mm"))
    except t.FaltaDato as err:
        out.append(_sin(*dd, str(err)))
    return out


# ----------------------------------------------------------------- encepado
def _encepado(p: Pilotaje, elu: list[_Reparto]) -> tuple[list[Comprobacion], list[ArmadoResultado]]:
    """Bielas y tirantes en encepados rígidos de 1, 2 o 4 pilotes con pilar centrado."""
    d = ("encepado", "Encepado", f"{EC2} §6.5")
    if p.nx > 2 or p.ny > 2:
        return [_sin(*d, "Solo se calculan encepados de 1, 2 o 4 pilotes: este hay que comprobarlo aparte.")], []
    g = p.g
    fcd, fyd = g.alpha_cc * p.fck / g.gamma_c, min(p.fyk / g.gamma_s_acero, 400.0)
    nu = 1 - p.fck / 250
    r = max(elu, key=lambda x: max(x.N))
    R = max(max(r.N), 0.0)
    Nc = max(max(x.c.N for x in elu), 0.0)
    if min(x.N_min for x in elu) < 0:
        return [_sin(*d, "Hay pilotes traccionados: el encepado necesita un modelo propio con tirantes superiores.")], []
    if p.n == 1:
        As = 0.25 * Nc * max(1 - min(p.pilar_x, p.pilar_y) / p.D, 0.0) * 1e3 / fyd
        return [_carga_local(p, Nc, fcd)], [_cercos("Encepado, cercos en las dos direcciones", As, "tracción transversal, 0,25·N·(1 − a/D)")]
    dd = p.canto - (p.recubrimiento_encepado + 20) / 1000
    v = max([(p.sx / 2 + p.D / 2 - p.pilar_x / 2)] * (p.nx > 1) + [(p.sy / 2 + p.D / 2 - p.pilar_y / 2)] * (p.ny > 1))
    comp = [_carga_local(p, Nc, fcd),
            _comp("encepado_rigidez", "Encepado: rigidez", "vuelo ≤ 2h",
                  [(v / (2 * p.canto), v, 2 * p.canto, "", "condición del método de bielas")], "m")]
    if comp[1].estado is Estado.NO_CUMPLE:
        return comp + [_sin(*d, "Encepado flexible: aumenta el canto o calcúlalo como placa.")], []
    arm, brazos = [], []
    for eje, num, sep, pil in (("X", p.nx, p.sx, p.pilar_x), ("Y", p.ny, p.sy, p.pilar_y)):
        if num == 1:
            continue
        brazo = max(sep / 2 - pil / 4, 0.0)
        brazos.append(brazo)
        T = R * brazo / (0.85 * dd)
        As = T * 1e3 / fyd
        a, n_b = _barras(As)
        As_disp = n_b * math.pi * a ** 2 / 4
        # El anclaje se cuenta desde el eje del pilote
        recta = (p.D / 2 + p.vuelo) * 1000 - p.recubrimiento_encepado
        lbd = anchorage_length_ec2(a, p.fck, p.fyk, As * fyd * g.gamma_s_acero / p.fyk, As_disp)[1]
        disp, gancho = recta, lbd > recta
        if gancho:
            libre = (p.D * 1000 - n_b * a) / (n_b - 1)          # barras concentradas sobre el pilote
            lbd = anchorage_length_ec2(a, p.fck, p.fyk, As * fyd * g.gamma_s_acero / p.fyk, As_disp,
                                       alfa_patilla(a, libre, p.recubrimiento_encepado) < 1)[1]
            disp = recta + p.canto * 1000 - 2 * p.recubrimiento_encepado
        comp.append(_comp(f"encepado_tirante_{eje}", f"Encepado: tirante según {eje}", f"{EC2} §6.5.3",
                          [(As / As_disp, T, As_disp * fyd / 1e3, r.c.nombre, "por banda de pilotes; fyd ≤ 400 MPa")], "kN"))
        comp.append(_comp(f"encepado_anclaje_{eje}", f"Encepado: anclaje según {eje}", f"{EC2} §8.4",
                          [(lbd / disp, lbd, disp, "", "desde el eje del pilote" + (", con patilla" if gancho else ""))], "mm"))
        arm.append(ArmadoResultado(posicion=f"Encepado, inferior según {eje}, por banda",
                                   texto=f"{n_b}Ø{a:.0f}" + (" con patilla" if gancho else ""), As=As_disp, As_nec=As,
                                   nota="concentrada sobre los pilotes"))
    th = math.atan2(0.85 * dd, math.hypot(*brazos))
    # Biela de sección: apoyo proyectado más la altura del nudo (0,3·d arriba, 2·(h − d) abajo)
    C, sen, cos = R / math.sin(th), math.sin(th), math.cos(th)
    A_pil = p.pilar_x * p.pilar_y / p.n
    sp = C / ((p.A * sen + 2 * (p.canto - dd) * math.sqrt(p.A) * cos) * 1e3)
    sc = C / ((A_pil * sen + 0.3 * dd * math.sqrt(A_pil) * cos) * 1e3)
    grados = f"biela a {_n(math.degrees(th), 0)}°"
    comp.append(_comp("encepado_bielas", "Encepado: bielas", f"{EC2} §6.5.4",
                      [(sp / (0.85 * nu * fcd), sp, 0.85 * nu * fcd, r.c.nombre, f"sobre el pilote; {grados}"),
                       (sc / (nu * fcd), sc, nu * fcd, r.c.nombre, f"bajo el pilar; {grados}")], "MPa"))
    ancho = min(p.lado_x if p.nx == 1 else p.lado_y, p.canto / 2) if p.n == 2 else p.canto / 2
    arm.append(_cercos("Encepado, cercos y barras de piel", 0.004 * ancho * 1e6, "4 por mil en cada dirección (criterio de la EHE-08)"))
    return comp, arm


def _carga_local(p: Pilotaje, N: float, fcd: float) -> Comprobacion:
    """Carga concentrada del pilar sobre el encepado, EN 1992-1-1 §6.7."""
    a2 = [min(3 * c, c + p.canto, lado) for c, lado in ((p.pilar_x, p.lado_x), (p.pilar_y, p.lado_y))]
    A0 = p.pilar_x * p.pilar_y
    R = A0 * 1e3 * fcd * min(math.sqrt(a2[0] * a2[1] / A0), 3.0)
    return _comp("encepado_local", "Encepado: compresión bajo el pilar", f"{EC2} §6.7",
                 [(_ratio(N, R), N, R, "", "carga concentrada, con el hormigón del encepado")], "kN")


def _barras(As: float) -> tuple[float, int]:
    for phi in (12, 16, 20, 25, 32):
        n = max(math.ceil(As / (math.pi * phi ** 2 / 4) - 1e-9), 3)
        if n <= 8:
            return float(phi), n
    return 32.0, math.ceil(As / (math.pi * 256))


def _cercos(pos: str, As: float, nota: str) -> ArmadoResultado:
    """Cercos de dos ramas por metro que dan ``As`` (mm²/m)."""
    for phi in (8, 10, 12, 16, 20):
        for s in (300, 250, 200, 150, 100):
            A = 2 * math.pi * phi ** 2 / 4 * 1000 / s
            if A >= As:
                return ArmadoResultado(posicion=pos, texto=f"cØ{phi} c/{s} mm", As=A, As_nec=As, nota=nota)
    return ArmadoResultado(posicion=pos, texto="cØ20 c/100 mm", As=2 * math.pi * 1000, As_nec=As, nota=nota + "; NO basta")


def _avisos(p: Pilotaje, s_neg: float) -> list[str]:
    av = []
    zp = p.prof_base + p.L
    if p.n > 1 and p.separacion < 3 * p.D:
        av.append(f"Separación de {_n(p.separacion / p.D, 1)} diámetros, menor de 3: hay efecto de grupo.")
    if p.L < 8 * p.D:
        av.append("La longitud no llega a 8 diámetros: el CTE no lo considera cimentación profunda.")
    if sum(e.espesor for e in p.estratos) < zp + 5 * p.D:
        av.append("El terreno definido no llega a 5 diámetros bajo la punta; se ha prolongado el último estrato.")
    if (p.nx == 1 or p.ny == 1) and not p.arriostrado:
        if p.n == 1 and p.D < 0.45 and p.ejecucion != "hincado":
            av.append("El CTE no admite un pilote in situ aislado de menos de 0,45 m, salvo en elementos de poca responsabilidad.")
        elif p.n == 1 and p.D <= 1.0:
            av.append("El CTE pide arriostrar en dos direcciones un pilote aislado de este diámetro.")
        av.append("Sin vigas de atado: los momentos sin brazo entre pilotes y el desvío de ejecución bajan al pilote.")
    if s_neg:
        av.append("El rozamiento negativo se suma a todas las combinaciones, también con sobrecargas, y no cuenta el fuste de esa zona.")
    if any(e.cu is not None and e.cu < 10 for e, a, b in t.capas(p) if a < zp):
        av.append("Hay suelo con cu < 10 kPa: comprueba el pandeo (EN 1997-1 7.8).")
    if p.ejecucion.startswith("barrena") and p.n == 1:
        av.append("El CTE no admite barrena continua en pilotes aislados sin registro continuo de parámetros.")
    if any(e.qs is not None or e.qp is not None for e in p.estratos):
        av.append("Hay qs o qp del estudio geotécnico: deben ser valores sin coeficientes de seguridad.")
    return av


_DEL_AXIL = ("hundimiento", "arranque", "tope", "asiento", "encepado")


def comprobar_pilotaje(p: Pilotaje) -> ResultadoPilotaje:
    """Comprueba la cimentación y elige los armados que no se hayan dado."""
    combs = generar(_ComoZapata(p))
    F, lateral = t.rozamiento_negativo(p), _Lateral(p)
    elu = [_Reparto(p, c, lateral, p.g.gamma_G * F) for c in combs["ELU"]]
    est = [_Reparto(p, c, lateral, p.g.gamma_G * F) for c in combs["ELU-hormigon"]]
    car = [_Reparto(p, c, lateral, F) for c in combs["ELS-car"]]
    cp = [_Reparto(p, c, lateral, F) for c in combs["ELS-cp"]]
    rs, falta = _resistencias(p)
    comp = _hundimiento(p, rs, falta, elu, p.g.gamma_G * F) + _arranque(p, rs, falta, elu)
    falta_els = "Faltan las combinaciones de servicio."
    comp.append(_tope(p, cp) if cp else _sin("tope", "Tope estructural", "AN/UNE-EN 1997-1 AN.4.1.4", falta_els))
    comp.append(_asiento(p, rs, falta, car) if car else _sin("asiento", "Asiento", "CTE DB SE-C F.2.6", falta_els))
    c_est, armados, s = _estructural(p, est, lateral)
    if car:
        comp += _horizontal(p, car, s, lateral)
    elif any(r.H > 1e-6 for r in elu):
        comp.append(_sin("horizontal", "Carga horizontal", "CTE DB SE-C 5.3.6", falta_els))
    avisos = _avisos(p, F)
    if any(r.H > 1e-6 for r in car) and not any(c.clave == "horizontal" for c in comp):
        avisos.append("La carga horizontal no pasa del 10 % de la vertical: el CTE (5.3.6) no exige comprobar la rotura horizontal.")
    c_enc, a_enc = _encepado(p, est)
    comp += c_est + c_enc
    falta_m0 = next((x.falta for x in elu + est + car + cp if x.falta), "")
    if falta_m0:
        # Sin ese momento el axil queda corto: lo que falla, falla; lo que cumple no se puede dar por bueno
        comp = [_sin(x.clave, x.nombre, x.norma, falta_m0) if x.estado is Estado.CUMPLE and x.clave.startswith(_DEL_AXIL) else x for x in comp]
        if not any(x.clave == "arranque" for x in comp):
            comp.append(_sin("arranque", "Arranque del pilote más traccionado", f"{EC7} §7.6.3.3", falta_m0))
    pes = max(elu, key=lambda r: r.N_max)
    return ResultadoPilotaje(
        pilotaje=p, comprobaciones=comp, armados=armados + a_enc, avisos=avisos, axiles=pes.N,
        resistencias=[{"situacion": r.situacion, "Rb": r.Rb, "Rs": r.Rs, "qp": r.qp, "Rcd": r.Rd(p), "Rtd": r.Rtd(p),
                       "tramos": [list(x) for x in r.tramos]} for r in rs])


class _ComoZapata:
    """Lo que ``generar`` lee: acciones, combinaciones y coeficientes de acciones."""

    def __init__(self, p: Pilotaje):
        self.acciones, self.combinaciones, self.coeficientes = p.acciones, p.combinaciones, p.g


def resistencia_por_longitud(p: Pilotaje, longitudes: list[float]) -> list[tuple[float, Optional[float]]]:
    """(L, resistencia de cálculo por pilote en kN, con el efecto de grupo). None donde falta un dato."""
    out = []
    for L in longitudes:
        q = p.model_copy(update={"L": L})
        try:
            rs, falta = _resistencias(q)
        except ValueError:                       # no atraviesa la zona con rozamiento negativo
            rs, falta = [], ["-"]
        out.append((L, None if falta else t.eficiencia(q) * min(r.Rd(q) for r in rs)))
    return out


_DEL_TERRENO = ("hundimiento", "bloque", "arranque", "arranque_bloque", "asiento", "horizontal")


def dimensionar_longitud(p: Pilotaje, L_max: float = 40.0, paso: float = 0.5) -> ResultadoPilotaje:
    """Menor longitud que cumple lo que depende de ella, sin salir del terreno definido."""
    fondo = sum(e.espesor for e in p.estratos) - 3 * p.D - p.prof_base
    minimo = max(8 * p.D, t.prof_neutra(p) - p.prof_base + paso)
    L = math.ceil(minimo / paso - 1e-9) * paso
    combs = generar(_ComoZapata(p))["ELU"]
    F = p.g.gamma_G * t.rozamiento_negativo(p)
    while L <= min(L_max, fondo) + 1e-9:
        q = p.model_copy(update={"L": L})
        L += paso
        # Primero el hundimiento, que es rápido y casi siempre manda
        lateral = _Lateral(q)
        elu = [_Reparto(q, c, lateral, F) for c in combs]
        if any(c.estado is Estado.NO_CUMPLE for c in _hundimiento(q, *_resistencias(q), elu, F)):
            continue
        r = comprobar_pilotaje(q)
        if not any(c.estado is Estado.NO_CUMPLE for c in r.comprobaciones if c.clave in _DEL_TERRENO):
            return r
    raise ValueError(f"ninguna longitud hasta {_n(min(L_max, fondo), 1)} m cumple: hacen falta más pilotes, más diámetro "
                     "o un reconocimiento más profundo")
