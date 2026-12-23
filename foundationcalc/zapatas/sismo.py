"""Situación sísmica de la zapata: EN 1990 (6.12b) y EN 1998-5 §5.4.1.1, con su Anexo F (informativo).

Los esfuerzos sísmicos vienen del análisis de la estructura. Aquí se comprueba el terreno con los materiales minorados
(γφ' y γcu de EN 1998-5 §3.1) y sin coeficientes en las acciones.
"""

from __future__ import annotations

import math
from itertools import product
from typing import TYPE_CHECKING

from . import presiones as pr
from .combinaciones import Comb, _num, _sumar, _unicas, selecciones
from .modelo import Comprobacion, Estado, Estrato, Zapata

if TYPE_CHECKING:
    from .calculo import _Base

# EN 1998-5 Tabla F.1: suelo puramente cohesivo y puramente granular
TABLA_F1 = {
    "cohesivo": dict(a=0.70, b=1.29, c=2.14, d=1.81, e=0.21, f=0.44, m=0.21, k=1.22, k1=1.00, cT=2.00, cM=2.00, cM1=1.00, beta=2.57, gamma=1.85),
    "granular": dict(a=0.92, b=1.25, c=0.92, d=1.25, e=0.41, f=0.32, m=0.96, k=1.00, k1=0.39, cT=1.14, cM=1.01, cM1=1.01, beta=2.90, gamma=2.80),
}
# Tabla F.2: coeficiente parcial del modelo
GAMMA_RD = {"arena_media_densa": 1.00, "arena_suelta_seca": 1.15, "arena_suelta_saturada": 1.50,
            "arcilla_no_sensible": 1.00, "arcilla_sensible": 1.15}


def combinaciones(z: Zapata) -> list[Comb]:
    """G + ψ2·Q ± AEd, o las que vengan ya hechas del programa de estructuras."""
    s = z.sismo
    if s is None:
        return []
    if s.combinaciones:
        return _unicas([Comb(c.nombre, c.N, c.Mx, c.My, c.Vx, c.Vy, 1.0) for c in s.combinaciones])
    G = [(1.0, a) for a in z.acciones if a.tipo == "G"]
    cuasi = [_sumar(G + [(a.psis[2], a) for a, _ in sel], 1.0) for sel in selecciones([a for a in z.acciones if a.tipo == "Q"])]
    return _unicas([Comb(f"{c.nombre} {'+' if signo > 0 else '-'} {_num(s.sobrerresistencia) + '·' if s.sobrerresistencia != 1 else ''}{e.nombre}",
                         *(getattr(c, k) + signo * s.sobrerresistencia * getattr(e, k) for k in ("N", "Mx", "My", "Vx", "Vy")), 1.0)
                    for c, e, signo in product(cuasi, s.acciones, (1, -1))])


def reducido(e: Estrato, s) -> Estrato:
    """El estrato con φ', c' y cu de cálculo."""
    return e.model_copy(update=dict(
        phi=None if e.phi is None else math.degrees(math.atan(math.tan(math.radians(e.phi)) / s.gamma_phi)),
        c=e.c / s.gamma_phi, cu=None if e.cu is None else e.cu / s.gamma_cu))


def inercia(tipo: str, F: float) -> float:
    """(1 - m·F^k)^k', lo que la inercia del terreno deja de la carga vertical máxima."""
    t = TABLA_F1[tipo]
    return max(1 - t["m"] * F ** t["k"], 0.0) ** t["k1"]


def F_granular(ag: float, S: float, phi_d: float) -> float:
    """F.8 y F.9: despreciable con a_g·S < 0,1·g."""
    return 0.0 if ag * S < 0.1 else ag / math.tan(math.radians(phi_d))


def F_cohesivo(ag: float, S: float, gamma: float, B: float, cu_d: float) -> float:
    return gamma * ag * S * B / cu_d


def anejo_F(tipo: str, N: float, V: float, M: float, F: float) -> float:
    """Suma de los dos términos de (F.1) con las variables adimensionales. Cumple si no pasa de 1."""
    t = TABLA_F1[tipo]
    tope = inercia(tipo, F) - N
    if N <= 0 or tope <= 0 or abs(V) > 1 or t["e"] * F >= 1 or t["f"] * F >= 1:
        return math.inf
    return ((1 - t["e"] * F) ** t["cT"] * (t["beta"] * abs(V)) ** t["cT"] / (N ** t["a"] * tope ** t["b"])
            + (1 - t["f"] * F) ** t["cM1"] * (t["gamma"] * abs(M)) ** t["cM"] / (N ** t["c"] * tope ** t["d"]))


def comprobaciones(z: Zapata, bases: list["_Base"]) -> list[Comprobacion]:
    """Terreno en situación sísmica."""
    from . import calculo as ca

    s = z.sismo
    if s is None:
        return []
    out = []
    filas = []
    for b in bases:
        ux, uy = (3 * abs(b.ex) / z.Lx, 3 * abs(b.ey) / z.Ly) if b.ok else (math.inf, math.inf)
        eje, ex, L = ("x", b.ex, z.Lx) if ux >= uy else ("y", b.ey, z.Ly)
        filas.append((max(ux, uy), abs(ex), L / 3, b.c.nombre, f"e_{eje} frente a L_{eje}/3"))
    out.append(ca._comp("sismo_excentricidad", "Sismo: excentricidad", "EN 1997-1 §6.5.4, criterio propio en sismo", filas, "m"))

    # Deslizamiento
    datos = ("sismo_deslizamiento", "Sismo: deslizamiento", "EN 1998-5 §5.4.1.1(4), ec. 5.1")
    e = ca.estrato_en(z, z.D)
    filas = []
    for b in bases:
        if not b.dentro:
            filas.append((math.inf, b.H, 0.0, b.c.nombre, "sin contacto suficiente"))
            continue
        if e.phi is not None:
            delta = ca.phi_base(e) * (1.0 if z.hormigonada_in_situ else 2 / 3)
            Rd = b.V * math.tan(math.radians(delta)) / s.gamma_phi
            filas.append((ca._ratio(b.H, Rd), b.H, Rd, b.c.nombre, f"drenado, δ = {ca._n(delta, 1)}°, γM = {ca._n(s.gamma_phi)}; sin empuje pasivo"
                          + ca.origen_phi_base(e)))
        if e.cu is not None:
            Rd = min(math.prod(pr.area_eficaz(b.ex, b.ey, z.Lx, z.Ly)) * e.cu / s.gamma_cu, 0.4 * b.V)
            filas.append((ca._ratio(b.H, Rd), b.H, Rd, b.c.nombre, f"sin drenaje, γM = {ca._n(s.gamma_cu)}"))
    out.append(ca._comp(*datos, filas, "kN") if filas else ca._sin(*datos, f"Falta φ' o cu en «{e.nombre}»."))

    # Hundimiento: Anexo D de EN 1997-1 con la inercia del terreno, y Anexo F de EN 1998-5
    zona = ca.estratos_influencia(z)
    datos = ("sismo_hundimiento", "Sismo: hundimiento", "EN 1997-1 Anexo D con γM e inercia de EN 1998-5 Anexo F")
    datos_F = ("sismo_anejo_F", "Sismo: hundimiento, Anexo F", "EN 1998-5 Anexo F, ec. F.1")
    sin = [x.nombre for x in zona if x.phi is None and x.cu is None]
    llanos = []
    D, Fs = [], []
    for b in bases:
        for x in zona:
            r = reducido(x, s)
            for dren in (True, False):
                if (r.phi if dren else r.cu) is None:
                    continue
                if dren and z.talud_frontal and r.phi <= z.talud_frontal.beta:
                    llanos.append(x.nombre)
                    continue
                nom = f"{x.nombre}, {'drenado' if dren else 'sin drenaje'}"
                if not b.dentro:
                    D.append((math.inf, b.V, 0.0, b.c.nombre, "la resultante cae fuera de la zapata o hay levantamiento"))
                    Fs.append((math.inf, math.inf, 1.0, b.c.nombre, D[-1][-1]))
                    continue
                h = ca.hundimiento(z, b, r, dren)
                tipo = "granular" if dren else "cohesivo"
                gam = max(x.gamma, x.gamma_sat or 0.0)
                inc = inercia(tipo, F_granular(s.ag, s.S, r.phi) if dren else F_cohesivo(s.ag, s.S, gam, h["B"], r.cu))
                Vd = h.get("V", b.V)
                D.append((ca._ratio(Vd, h["R"] * inc), Vd, h["R"] * inc, b.c.nombre,
                          f"{nom}; B'×L' = {ca._n(h['B'])}×{ca._n(h['L'])} m; la inercia del terreno deja el {ca._n(100 * inc, 0)} %"))
                if s.terreno is None:
                    continue
                for eje, B, L, H, M in (("X", z.Lx, z.Ly, b.c.Vx, b.My), ("Y", z.Ly, z.Lx, b.c.Vy, b.Mx)):
                    if dren:
                        F = F_granular(s.ag, s.S, r.phi)
                        fi = math.radians(r.phi)
                        # El peso eficaz en la cuña, de h; Nγ de EN 1997-1, algo menor que el (F.7)
                        Nmax = 0.5 * h["g_ef"] * (1 - 0.5 * s.ag * s.S) * B * B * ca._Ngamma(fi, ca._Nq(fi), ca.BearingCapacityFormula.CHEN_EC7)
                    else:
                        F = F_cohesivo(s.ag, s.S, gam, B, r.cu)
                        Nmax = (math.pi + 2) * r.cu * B
                    g = GAMMA_RD[s.terreno] / Nmax / L
                    # Con cargas pequeñas (F.1) baja al crecer F: la inercia del terreno no puede ayudar
                    v = max(anejo_F(tipo, g * Vd, g * H, g * M / B, f) for f in (0.0, F))
                    Fs.append((v, v, 1.0, b.c.nombre, f"{nom}, según {eje}: N = {ca._n(g * Vd, 3)}, V = {ca._n(abs(g * H), 3)}, M = {ca._n(abs(g * M / B), 3)}, "
                                                      f"F = {ca._n(F, 3)}; Ed = suma de (F.1), que no es proporcional a la carga"))
    cD = ca._comp(*datos, D, "kN") if D else None
    if cD and (cD.estado is Estado.NO_CUMPLE or not (sin or llanos)):
        out.append(cD)
    else:
        falta = f"Falta φ' o cu en: {', '.join(sin)}." if sin else f"φ' de cálculo no supera la inclinación del talud en: {', '.join(dict.fromkeys(llanos))}."
        out.append(ca._sin(*datos, falta))
    if s.terreno is None:
        out.append(ca._sin(*datos_F, "Falta el tipo de terreno de la Tabla F.2, que fija el coeficiente del modelo γRd."))
    elif Fs:
        cF = ca._comp(*datos_F, Fs, "")
        if cF.estado is Estado.NO_CUMPLE and cD and cD.estado is Estado.CUMPLE:
            cF = ca._sin(*datos_F, f"No cumple ({cF.detalle.split(';')[0]}), pero el Anexo F es de zapata corrida en superficie: no cuenta las tierras sobre la base "
                                   "ni la forma. Con el Anexo D sí cumple. Decide cuál aplica.")
        out.append(cF)

    # Lo que no se calcula
    if z.nivel_freatico is not None and z.nivel_freatico < 20 and not s.licuefaccion_descartada:
        techo, malos = 0.0, []
        for i, x in enumerate(z.estratos):
            base = math.inf if i == len(z.estratos) - 1 else techo + x.espesor
            if x.cu is None and base > z.nivel_freatico and techo < 20:
                malos.append(x.nombre)
            techo = base
        if malos:
            out.append(ca._sin("sismo_licuefaccion", "Sismo: licuefacción", "EN 1998-5 §4.1.4",
                               f"Hay terreno bajo el agua sin cu ({', '.join(malos)}). Estúdiala aparte y márcala como descartada si procede."))
    if z.talud_frontal:
        out.append(ca._sin("sismo_talud", "Sismo: estabilidad del talud", "EN 1998-5 §4.1.3", "La estabilidad global solo se calcula sin sismo."))
    return out


AVISO = ("Sismo: los esfuerzos se toman tal como llegan, con el factor de importancia y la capacidad de la estructura ya incluidos (EN 1998-1 §4.4.2.6). "
         "No se añade la inercia de la propia zapata ni se calculan las vigas de atado (EN 1998-5 §5.4.1.2). Es una comprobación voluntaria: no "
         "sustituye a la de la norma sismorresistente obligatoria, que en edificación en España es la NCSE-02 salvo que se haya aprobado otra después.")
