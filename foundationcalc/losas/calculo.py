"""Comprobación de losas de cimentación.

Terreno: EN 1997-1 con DA-2 y Anejo Nacional español, con la losa como una
única cimentación rígida (``zapatas.calculo``); subpresión en estado UPL.
Esfuerzos: placa sobre terreno elástico sin tracciones (``placa``).
Hormigón: EN 1992-1-1 §6.1, §6.2.2, §6.4, §7.3.3 y §9.2.1.1.
"""

from __future__ import annotations

import math
from typing import NamedTuple, Optional

import numpy as np

from ..analysis.stress import boussinesq_rect_centre
from ..design.punching_shear import _k_tabla_6_1, beta_con_momento
from ..design.reinforcement import anchorage_length_ec2
from ..zapatas import calculo as zc
from ..zapatas import fisura
from ..zapatas.combinaciones import _num, aviso_origen, origenes, reparto_permanentes, selecciones
from ..zapatas.modelo import Accion, Armado, CombinacionDirecta, Comprobacion, Estado, Zapata
from . import armadura
from .modelo import Apoyo, CercosPunzonamiento, Losa, Refuerzo, ResultadoLosa
from .placa import Placa, Suelo, flexibilidad

ELEMENTOS_MAX = 2000
SEPARACIONES = (250, 200, 150, 125, 100)
MU_LIM = 0.295              # x/d ≈ 0,45, sin armadura de compresión
CARAS = (("inferior", "x"), ("inferior", "y"), ("superior", "x"), ("superior", "y"))
_n = zc._n


class Comb(NamedTuple):
    nombre: str
    f: tuple[float, ...]        # coeficiente de cada hipótesis
    g: float                    # del peso propio y de la subpresión


# ------------------------------------------------------------- acciones
def combinaciones(l: Losa) -> dict[str, list[Comb]]:
    """La lista ELU es la del hormigón. Las del terreno las da ``generar`` con la losa como cimentación rígida."""
    g = l.coeficientes
    out: dict[str, list[Comb]] = {"ELU": [], "ELS-car": [], "ELS-cp": []}
    hs = l.hipotesis
    if l.directas:
        for i, h in enumerate(hs):
            if h.tipo in out:
                f = tuple(float(k == i) for k in range(len(hs)))
                for gp in ((g.gamma_G, g.gamma_G_fav_hormigon) if h.tipo == "ELU" else (1.0,)):
                    out[h.tipo].append(Comb(h.nombre + (f" + {_num(gp)}·PP" if h.tipo == "ELU" else ""), f, gp))
        return out

    def comb(fG: list[float], g_peso: float, fq: dict[str, float]) -> Comb:
        it = iter(fG)
        f = tuple(next(it) if h.tipo == "G" else fq.get(h.nombre, 0.0) for h in hs)
        return Comb(" + ".join(f"{_num(x)}·{h.nombre}" for x, h in zip(f, hs) if x), f, g_peso)

    orig = _origenes(l)
    unos = [1.0] * len(orig)
    for sel in selecciones([h for h in hs if h.tipo == "Q"]):
        for fs, f_peso in reparto_permanentes(orig, g.gamma_G, g.gamma_G_fav_hormigon):
            out["ELU"].append(comb(fs, f_peso, {a.nombre: g.gamma_Q * (1 if dom else a.psis[0]) for a, dom in sel}))
        out["ELS-car"].append(comb(unos, 1.0, {a.nombre: 1.0 if dom else a.psis[0] for a, dom in sel}))
        out["ELS-cp"].append(comb(unos, 1.0, {a.nombre: a.psis[2] for a, _ in sel}))
    return {k: list({(c.f, c.g): c for c in v}.values()) for k, v in out.items()}


def _permanentes(l: Losa) -> tuple:
    """(hipótesis permanentes, si solo comprime en vertical en todos los apoyos, si su resultante comprime)."""
    def vertical(h) -> bool:
        return h.q >= 0 and all(c.N >= 0 and not any((c.Mx, c.My, c.Vx, c.Vy)) for c in h.cargas)

    return [h for h in l.hipotesis if h.tipo == "G"], vertical, lambda h: resultante(l, l.hipotesis.index(h))["N"] > 0


def _origenes(l: Losa) -> list[str]:
    """Origen de cada hipótesis permanente; sin declarar, es peso la que solo comprime en vertical en todos los apoyos."""
    return origenes(*_permanentes(l))


def resultante(l: Losa, i: int) -> dict[str, float]:
    """Resultante de la hipótesis i en el centro de la losa, cara superior."""
    ap = {a.nombre: a for a in l.apoyos}
    h = l.hipotesis[i]
    r = dict(N=h.q * l.Lx * l.Ly, Mx=0.0, My=0.0, Vx=0.0, Vy=0.0)
    for c in h.cargas:
        a = ap[c.apoyo]
        r["N"] += c.N
        r["My"] += c.My + c.N * (a.x - l.Lx / 2)
        r["Mx"] += c.Mx + c.N * (a.y - l.Ly / 2)
        r["Vx"] += c.Vx
        r["Vy"] += c.Vy
    return r


def como_zapata(l: Losa) -> Zapata:
    """La losa como cimentación rígida única: mismo hundimiento, vuelco y deslizamiento que una zapata."""
    lado = 0.01 * min(l.Lx, l.Ly)
    acc, comb = [], []
    orig = iter([] if l.directas else _origenes(l))
    for i, h in enumerate(l.hipotesis):
        if l.directas:
            comb.append(CombinacionDirecta(nombre=h.nombre, tipo=h.tipo, **resultante(l, i)))
        else:
            acc.append(Accion(nombre=h.nombre, tipo=h.tipo, categoria=h.categoria, psi=h.psi, grupo=h.grupo,
                              origen=next(orig) if h.tipo == "G" else None, **resultante(l, i)))
    return Zapata(nombre=l.nombre, Lx=l.Lx, Ly=l.Ly, h=l.h, D=l.D, pilar_x=lado, pilar_y=lado, fck=l.fck, fyk=l.fyk,
                  recubrimiento=l.recubrimiento, gamma_hormigon=l.gamma_hormigon, gamma_relleno=0.0, estratos=l.estratos,
                  nivel_freatico=l.nivel_freatico, q_adm=l.q_adm, q_Rk=l.q_Rk, talud_frontal=l.talud_frontal, acciones=acc, combinaciones=comb,
                  hormigonada_in_situ=l.hormigonada_in_situ, wk_max=l.wk_max, coeficientes=l.coeficientes)


def _flotacion(l: Losa, z: Zapata) -> list[Comprobacion]:
    u = zc.subpresion(z)
    if u <= 0:
        return []
    datos = ("flotacion", "Subpresión (UPL)", "EN 1997-1 §2.4.7.4")
    A = l.Lx * l.Ly
    dst, peso = l.upl_G_dst * u * A, zc.peso(z)
    filas = []
    if l.directas:
        if zc._ratio(dst, l.upl_G_stb * peso) > 1:
            return [zc._sin(*datos, "Las combinaciones importadas no separan el peso permanente, y la losa sola no basta.")]
        filas.append((dst / (l.upl_G_stb * peso), dst, l.upl_G_stb * peso, "", "solo con el peso de la losa"))
    else:
        N = [resultante(l, i)["N"] for i in range(len(l.hipotesis))]
        stb = peso + sum(max(x, 0) for x, h in zip(N, l.hipotesis) if h.tipo == "G")
        d = dst + l.upl_G_dst * sum(max(-x, 0) for x, h in zip(N, l.hipotesis) if h.tipo == "G")
        d += max(sum(l.coeficientes.gamma_Q * (1 if dom else a.psis[0]) * max(-N[l.hipotesis.index(a)], 0) for a, dom in sel)
                 for sel in selecciones([h for h in l.hipotesis if h.tipo == "Q"]))
        filas.append((zc._ratio(d, l.upl_G_stb * stb), d, l.upl_G_stb * stb, "G",
                      "con todo el peso permanente; en obra hay que rebajar el agua hasta tenerlo"))
    return [zc._comp(*datos, filas, "kN")]


# -------------------------------------------------------------- terreno
def mallado(l: Losa) -> tuple[int, int]:
    # Medio pilar. El pico de momento que falta en su cara lo añade _Refino
    lado = l.malla or max(min(min(min(a.bx, a.by) for a in l.apoyos) / 2, l.h, min(l.Lx, l.Ly) / 8), 0.1)
    lado = max(lado, math.sqrt(l.Lx * l.Ly / ELEMENTOS_MAX))
    return max(math.ceil(l.Lx / lado - 1e-9), 4), max(math.ceil(l.Ly / lado - 1e-9), 4)


def balasto_relativo(l: Losa, p: Placa) -> np.ndarray:
    """Balasto de cada elemento dividido por ``ks``, ponderado por la superficie que ocupa cada zona."""
    n = 10
    x = (np.arange(p.nx * n) + 0.5) * p.dx / n
    y = (np.arange(p.ny * n) + 0.5) * p.dy / n
    r = np.ones((y.size, x.size))
    for z in l.zonas_ks:
        r[np.ix_((y > z.y0) & (y < z.y1), (x > z.x0) & (x < z.x1))] = z.ks / l.ks
    return r.reshape(p.ny, n, p.nx, n).mean(axis=(1, 3)).ravel()


def capas_elasticas(l: Losa, z: Zapata, q: float) -> tuple[list[tuple[float, float, float]], list[str]]:
    """Capas (techo, base, E en kPa) bajo la losa hasta donde Δσz < 20 % de σ'v0, y estratos sin E."""
    B, L = sorted((l.Lx, l.Ly))
    paso, t = 0.05 * B, 0.0
    while t < 6 * B and boussinesq_rect_centre(max(q, 1.0), B, L, t + paso) >= 0.2 * zc.tension_efectiva(z, l.D + t + paso):
        t += paso
    t = max(t, paso)
    capas, falta, techo = [], [], 0.0
    for i, e in enumerate(l.estratos):
        base = math.inf if i == len(l.estratos) - 1 else techo + e.espesor
        a, b = max(techo - l.D, 0.0), min(base - l.D, t)
        if b > a + 1e-9:
            if e.E is None:
                falta.append(e.nombre)
            else:
                capas.append((a, b, e.E * 1e3))
        techo = base
    return capas, falta


class _Analisis:
    """Soluciones unitarias (una por hipótesis y una de peso menos subpresión) con cada modelo de terreno."""

    def __init__(self, l: Losa, z: Zapata, combs: dict[str, list[Comb]]):
        self.l = l
        nx, ny = mallado(l)
        self.placa = p = Placa(l.Lx, l.Ly, l.h, 22e6 * ((l.fck + 8) / 10) ** 0.3, nx, ny)
        self.w0 = zc.peso(z) / (l.Lx * l.Ly) - zc.subpresion(z)
        ap = {a.nombre: a for a in l.apoyos}
        cols = []
        for h in l.hipotesis:
            F = h.q * p.uniforme()
            for c in h.cargas:
                a = ap[c.apoyo]
                F = F + p.huella(a.x, a.y, a.bx, a.by, c.N, c.Mx + c.Vy * l.h, c.My + c.Vx * l.h)
            cols.append(F)
        self.F = np.stack([*cols, self.w0 * p.uniforme()], axis=1)
        self.q = np.array([h.q for h in l.hipotesis] + [self.w0])
        self.elastico: Optional[int] = None
        self.flex: Optional[np.ndarray] = None
        self.suelos: list[Suelo] = []
        if l.ks is not None:
            v = l.variacion_ks
            rel = balasto_relativo(l, p)
            sufijo = " y zonas" if l.zonas_ks else ""
            for k in dict.fromkeys((l.ks / v, l.ks, l.ks * v)):
                self.suelos.append(Suelo.balasto(f"balasto {_n(k / 1e3, 1)} MN/m³{sufijo}", p, k * rel))
        car = combs["ELS-car"] or combs["ELU"]
        q = max(float(self._coef(c) @ self.F.sum(axis=0)) for c in car) / (l.Lx * l.Ly)
        capas, self.falta = capas_elasticas(l, z, q)
        self.prof = capas[-1][1] if capas else 0.0
        if not self.falta:
            self.flex = flexibilidad(nx, ny, p.dx, p.dy, capas)
            self.elastico = len(self.suelos)
            self.suelos.append(Suelo.elastico("medio elástico", p, self.flex))
        self.lin = [s.lineal(self.F) for s in self.suelos]

    @staticmethod
    def _coef(c: Comb) -> np.ndarray:
        return np.array([*c.f, c.g])

    def resolver(self, m: int, c: Comb):
        """(w, fuerza por elemento, ¿equilibrio?)"""
        k = self._coef(c)
        w, f = self.lin[m]
        return self.suelos[m].contacto(w @ k, f @ k)


# ------------------------------------------------------------- hormigón
class _Seccion:
    """Flexión por metro de ancho. Las barras según X van en la capa exterior de cada cara."""

    def __init__(self, l: Losa):
        g = l.coeficientes
        self.l = l
        self.fyd, self.fcd = l.fyk / g.gamma_s, g.alpha_cc * l.fck / g.gamma_c
        self.fctm = 0.30 * l.fck ** (2 / 3)

    def d(self, phi: float, eje: str) -> float:
        return self.l.h - (self.l.recubrimiento + phi * (0.5 if eje == "x" else 1.5)) / 1000

    def as_min(self, d: float) -> float:
        h = self.l.h * 1e3
        fl = max(1.6 - self.l.h, 1.0) * self.fctm
        return max(0.26 * self.fctm / self.l.fyk * d * 1e6, 0.0013 * d * 1e6, 1e3 * h ** 2 / 6 * fl / (0.9 * d * 1e3 * self.fyd))

    def as_flexion(self, M: np.ndarray, d: float) -> np.ndarray:
        mu = np.maximum(M, 0) / (d ** 2 * self.fcd * 1e3)
        zb = np.minimum(d / 2 * (1 + np.sqrt(np.maximum(1 - 2 * mu, 0))), 0.95 * d)
        return np.where(mu > MU_LIM, np.inf, np.maximum(M, 0) / (zb * self.fyd) * 1e3)

    def m_rd(self, As: float, d: float) -> float:
        zb = min(d - As * self.fyd / (1e6 * self.fcd) / 2, 0.95 * d)
        return min(As * self.fyd * zb / 1e3, MU_LIM * d ** 2 * self.fcd * 1e3)

    def sigma_lim(self, phi: float, s: float, As: float, d: float) -> float:
        """Mayor σs con la que la fisura no pasa de wk_max (EN 1992-1-1 §7.3.4), con ``As`` mm²/m."""
        return fisura.seccion(phi, s, As, self.l.h, d, self.l.fck).sigma_max(self.l.wk_max)

    def necesaria(self, Mu: np.ndarray, Mcp: np.ndarray, phi: float, s: float, As: float, d: float) -> np.ndarray:
        """Área por metro (mm²/m) por ELU y por fisuración, esta con la tensión admisible que corresponde a ``As``."""
        return np.maximum(self.as_flexion(Mu, d), np.maximum(Mcp, 0) * 1e3 / (0.9 * d * self.sigma_lim(phi, s, As, d)))


def _area(a: Armado) -> float:
    return math.pi * a.diametro ** 2 / 4 * 1e3 / a.separacion


def _wood_armer(M: np.ndarray) -> dict[tuple[str, str], np.ndarray]:
    """Momentos de armado por cara y dirección (tracción positiva) a partir de (Mx, My, Mxy) por columnas."""
    mx, my, t = M[:, 0], M[:, 1], np.abs(M[:, 2])
    out = {}
    for cara, s in (("inferior", 1.0), ("superior", -1.0)):
        a, b = s * mx, s * my
        ax, ay = a + t, b + t
        with np.errstate(divide="ignore", invalid="ignore"):
            ay = np.where(ax < 0, b + np.where(a != 0, t ** 2 / np.abs(a), 0.0), ay)
            ax = np.where((b + t) < 0, a + np.where(b != 0, t ** 2 / np.abs(b), 0.0), ax)
        out[cara, "x"], out[cara, "y"] = np.maximum(ax, 0), np.maximum(ay, 0)
    return out


def _zonas(l: Losa, p: Placa, sec: _Seccion, cara: str, eje: str, base: Armado, Mu, Mcp) -> tuple[list[Refuerzo], np.ndarray, bool]:
    """Refuerzos donde la malla no basta, área dispuesta por elemento y si se ha podido armar todo."""
    from scipy.ndimage import find_objects, label

    A0, phi, s = _area(base), base.diametro, base.separacion
    prov = np.full(p.ne, A0)
    nec = sec.necesaria(Mu, Mcp, phi, s, A0, sec.d(phi, eje))
    et, _ = label((nec > A0 * (1 + 1e-9)).reshape(p.ny, p.nx), structure=np.ones((3, 3)))
    out, ok = [], True
    for sy, sx in find_objects(et):
        dentro = np.zeros((p.ny, p.nx), bool)
        dentro[sy, sx] = True
        dentro = dentro.ravel()
        for fr in zc.DIAMETROS:
            fm = max(fr, phi)
            As = A0 + _area(Armado(diametro=fr, separacion=s))
            d = sec.d(fm, eje)
            req = sec.necesaria(Mu[dentro], Mcp[dentro], fm, s, As, d).max()
            if As >= req:
                break
        else:
            ok = False
        prov[dentro] = np.maximum(prov[dentro], As)
        # Prolongación: decalaje d más el anclaje de la barra a plena carga
        ext = d + anchorage_length_ec2(fr, l.fck, l.fyk, 1.0, 1.0)[1] / 1e3
        ex, ey = (ext, 0.0) if eje == "x" else (0.0, ext)
        out.append(Refuerzo(cara=cara, direccion=eje.upper(), diametro=fr, separacion=s,
                            x0=max(sx.start * p.dx - ex, 0), x1=min(sx.stop * p.dx + ex, l.Lx),
                            y0=max(sy.start * p.dy - ey, 0), y1=min(sy.stop * p.dy + ey, l.Ly),
                            As_nec=float(min(req, 1e6)), As=As))
    return out, prov, ok


def _armar(l: Losa, p: Placa, sec: _Seccion, cara: str, Mu: dict, Mcp: dict):
    """La malla corrida de una cara, igual en las dos direcciones, y sus refuerzos con menos acero en total."""
    dada = l.base_inferior if cara == "inferior" else l.base_superior
    mejor, coste = None, math.inf
    candidatas = [dada] if dada else [Armado(diametro=f, separacion=s) for f in zc.DIAMETROS for s in SEPARACIONES]
    for a in candidatas:
        if not dada and _area(a) < max(sec.as_min(sec.d(a.diametro, e)) for e in "xy"):
            continue
        total, ref, provs, bien = 2 * _area(a) * l.Lx * l.Ly, [], {}, True
        for e in "xy":
            r, prov, ok = _zonas(l, p, sec, cara, e, a, Mu[cara, e], Mcp[cara, e])
            ref += r
            provs[e] = prov
            bien &= ok
            total += sum((x.As - _area(a)) * (x.x1 - x.x0) * (x.y1 - x.y0) for x in r)
        total += 0.0 if bien else 1e12
        if total < coste:
            mejor, coste = (a, ref, provs), total
    return mejor or (Armado(diametro=zc.DIAMETROS[-1], separacion=SEPARACIONES[-1]), [], {e: np.zeros(p.ne) for e in "xy"})


def _contorno(l: Losa, p: Placa, a: Apoyo) -> tuple[np.ndarray, np.ndarray]:
    """Puntos en las caras del apoyo que no quedan en el borde de la losa."""
    nx, ny = max(3, math.ceil(a.bx / p.dx) + 1), max(3, math.ceil(a.by / p.dy) + 1)
    tx, ty = np.linspace(a.x - a.bx / 2, a.x + a.bx / 2, nx), np.linspace(a.y - a.by / 2, a.y + a.by / 2, ny)
    x = np.concatenate([tx, tx, np.full(ny, tx[0]), np.full(ny, tx[-1])])
    y = np.concatenate([np.full(nx, ty[0]), np.full(nx, ty[-1]), ty, ty])
    return x, y


class _Refino:
    """Lo que la malla de la losa no ve del momento junto a un pilar, que crece como un logaritmo al acercarse.

    Se resuelve una ventana alrededor del pilar con la misma malla y con otra de un sexto de pilar, con los mismos apoyos
    en su contorno. La diferencia entre las dos es local y se suma al resultado de la losa.
    """

    def __init__(self, l: Losa, p: Placa):
        self.l, self.p, self.hechos = l, p, {}

    def __call__(self, a: Apoyo) -> np.ndarray:
        """(puntos de ``_contorno``, [Mx, My, Mxy], [N, Mx, My]) por unidad de carga del pilar."""
        l, p = self.l, self.p

        def ventana(c, b, d, n):
            i0, i1 = math.floor((c - b / 2) / d + 1e-9) - 3, math.ceil((c + b / 2) / d - 1e-9) + 3
            return (0 if i0 <= 1 else i0), (n if i1 >= n - 1 else i1)

        (j0, j1), (i0, i1) = ventana(a.x, a.bx, p.dx, p.nx), ventana(a.y, a.by, p.dy, p.ny)
        x, y = a.x - j0 * p.dx, a.y - i0 * p.dy
        clave = (round(x, 4), round(y, 4), a.bx, a.by, j1 - j0, i1 - i0, j0 == 0, j1 == p.nx, i0 == 0, i1 == p.ny)
        if clave in self.hechos:
            return self.hechos[clave]
        px, py = _contorno(l, p, a)
        px, py = px - j0 * p.dx, py - i0 * p.dy
        k = max(math.ceil(max(p.dx, p.dy) / (min(a.bx, a.by) / 6) - 1e-9), 1)
        while k > 1 and (j1 - j0) * (i1 - i0) * k * k > 1500:
            k -= 1
        M = []
        for f in (1, k):
            v = Placa((j1 - j0) * p.dx, (i1 - i0) * p.dy, l.h, p.E, (j1 - j0) * f, (i1 - i0) * f)
            F = np.stack([v.huella(x, y, a.bx, a.by, *u) for u in ((1, 0, 0), (0, 1, 0), (0, 0, 1))], axis=1)
            K = v.S + v.T.T @ v.T * v.a * (l.ks or 2e4)
            n = np.arange(v.nn)
            j, i = n % (v.nx + 1), n // (v.nx + 1)
            fijo = (j == 0) & (j0 > 0) | (j == v.nx) & (j1 < p.nx) | (i == 0) & (i0 > 0) | (i == v.ny) & (i1 < p.ny)
            w = np.zeros((v.nn, 3))
            w[~fijo] = np.linalg.solve(K[np.ix_(~fijo, ~fijo)], F[~fijo])
            R = (v.B @ w).reshape(v.ne, 5, 3)[:, :3]
            M.append(np.einsum("pe,ecu->pcu", v.interpolar_centros(px, py), R))
        self.hechos[clave] = M[1] - M[0]
        return self.hechos[clave]


def _cortante_medio(p: Placa, R: np.ndarray, ancho: float) -> np.ndarray:
    """Cortante de cada elemento, promediado en un ancho 2d perpendicular a su dirección."""
    from scipy.ndimage import uniform_filter1d

    Qx, Qy = R[:, 3].reshape(p.ny, p.nx), R[:, 4].reshape(p.ny, p.nx)
    impar = lambda n: max(2 * round((n - 1) / 2) + 1, 1)                    # noqa: E731
    Qx = uniform_filter1d(Qx, impar(ancho / p.dy), axis=0, mode="nearest")
    Qy = uniform_filter1d(Qy, impar(ancho / p.dx), axis=1, mode="nearest")
    return np.hypot(Qx, Qy).ravel()


class _Punz:
    """Perímetros de control de un pilar.

    Se prueba también el perímetro abierto hasta un borde, o hasta dos que formen esquina, cuando a 2d abrirlo hacia cada borde lo
    acorta (EN 1992-1-1 §6.4.2(4)), y siempre con bordes a menos de 2d. Si por alcanzar un borde lejano encierra otro apoyo no se cuenta: ya no es la rotura de un
    pilar, y esa sección la cubre el cortante a lo ancho.
    """

    def __init__(self, l: Losa, p: Placa, a: Apoyo, d: float):
        self.a, self.d = a, d
        libre = dict(o=a.x - a.bx / 2, e=l.Lx - a.x - a.bx / 2, s=a.y - a.by / 2, n=l.Ly - a.y - a.by / 2)
        cerca = {k for k, v in libre.items() if v < 2 * d}
        self.ex, self.ey = bool(cerca & {"o", "e"}), bool(cerca & {"s", "n"})
        self.u0 = 2 * (a.bx + a.by)
        if self.ex and self.ey:
            self.u0 = min(3 * d, a.bx + a.by)
        elif self.ex or self.ey:
            c1, c2 = (a.bx, a.by) if self.ex else (a.by, a.bx)
            self.u0 = min(c2 + 3 * d, c2 + 2 * c1)
        caja = [a.x - a.bx / 2, a.x + a.bx / 2, a.y - a.by / 2, a.y + a.by / 2]
        cajas, abiertos = self._cajas(l, caja, cerca)
        x, y = bool(abiertos & {"o", "e"}), bool(abiertos & {"s", "n"})
        self.beta = 1.5 if x and y else 1.4 if (x or y) else 1.15
        self.pos = "esquina" if x and y else "borde" if (x or y) else "interior"
        m = 5
        sx = ((np.arange(p.nx * m) + 0.5) / m * p.dx)[None, :]
        sy = ((np.arange(p.ny * m) + 0.5) / m * p.dy)[:, None]
        self.xc, self.yc = p.xc, p.yc
        self.per = []                       # (distancia, perímetro, fracción de cada elemento dentro, centro, ∫|e|·dl en X e Y)
        for x0, x1, y0, y1 in cajas:
            dist = np.hypot(np.maximum(np.maximum(x0 - sx, sx - x1), 0), np.maximum(np.maximum(y0 - sy, sy - y1), 0))
            for r in np.linspace(0.25 * d, 2 * d, 8):
                c = self._contorno(l, x0, x1, y0, y1, r)
                u = float(c[:, 2].sum())
                if u > 0.05 * d:
                    fr = (dist <= r).reshape(p.ny, m, p.nx, m).mean(axis=(1, 3)).ravel()
                    g = c[:, :2].T @ c[:, 2] / u
                    W = np.abs(c[:, :2] - g).T @ c[:, 2]
                    self.per.append((float(r), u, fr, g, W))

    def _cajas(self, l: Losa, caja: list[float], cerca: set[str]) -> tuple[list[list[float]], set[str]]:
        """Rectángulos desde los que se miden los perímetros (el pilar, y el pilar prolongado hasta los bordes) y bordes que cuentan."""
        r = 2 * self.d

        def abrir(lados):
            c = [0.0 if "o" in lados else caja[0], l.Lx if "e" in lados else caja[1],
                 0.0 if "s" in lados else caja[2], l.Ly if "n" in lados else caja[3]]
            return c, float(self._contorno(l, *c, r)[:, 2].sum())

        def encierra_otro(c):
            return any(math.hypot(max(c[0] - b.x - b.bx / 2, b.x - b.bx / 2 - c[1], 0),
                                  max(c[2] - b.y - b.by / 2, b.y - b.by / 2 - c[3], 0)) < r for b in l.apoyos if b is not self.a)

        cerrado = abrir("")[1]
        proximos = [k for k in "oesn" if k in cerca or abrir(k)[1] < cerrado - 1e-6]
        grupos = [{k} for k in proximos] + [{a, b} for a in proximos for b in proximos if a in "oe" and b in "sn"]
        if cerca and cerca not in grupos:
            grupos.append(cerca)
        cajas, abiertos = [caja], set()
        for lados in grupos:
            c, u = abrir(lados)
            if lados == cerca or (u > 0.05 * self.d and not encierra_otro(c)):
                cajas.append(c)
                abiertos |= lados
        return cajas, abiertos

    @staticmethod
    def _contorno(l: Losa, x0, x1, y0, y1, r) -> np.ndarray:
        """Contorno a distancia r del rectángulo, dentro de la losa: filas (x, y, longitud)."""
        eps, n, filas = 1e-9, 100, []
        t = (np.arange(n) + 0.5) / n
        for xa, ya, xb, yb in ((x0, y0 - r, x1, y0 - r), (x0, y1 + r, x1, y1 + r), (x0 - r, y0, x0 - r, y1), (x1 + r, y0, x1 + r, y1)):
            filas.append(np.column_stack([xa + (xb - xa) * t, ya + (yb - ya) * t, np.full(n, math.hypot(xb - xa, yb - ya) / n)]))
        t = t * math.pi / 2
        for cx, sgx in ((x0, -1), (x1, 1)):
            for cy, sgy in ((y0, -1), (y1, 1)):
                filas.append(np.column_stack([cx + sgx * r * np.cos(t), cy + sgy * r * np.sin(t), np.full(n, r * math.pi / 2 / n)]))
        c = np.vstack(filas)
        return c[(c[:, 0] > eps) & (c[:, 0] < l.Lx - eps) & (c[:, 1] > eps) & (c[:, 1] < l.Ly - eps)]

    def tension(self, i: int, N: float, Mx: float, My: float, neta: np.ndarray) -> tuple[float, float]:
        """(tensión de punzonamiento, β) en el perímetro ``i``.

        El momento es el de equilibrio de lo que encierra el perímetro, respecto al centro de este: en borde y esquina el
        pilar queda fuera de ese centro y, aunque llegue sin momento, el cortante no se reparte por igual (EN 1992-1-1 §6.4.3(3)-(4)).
        """
        _, u, fr, (gx, gy), (Wx, Wy) = self.per[i]
        a, f = self.a, fr * neta
        V = max(N - max(float(f.sum()), 0.0), 0.0)
        ex = My + N * (a.x - gx) - float(f @ (self.xc - gx))
        ey = Mx + N * (a.y - gy) - float(f @ (self.yc - gy))
        # Si el perímetro cruza la base de lado a lado es una sección recta: su momento es flexión y no reparte el cortante
        v = V + u * sum(_k_tabla_6_1(k) * abs(e) / W for k, e, W in ((a.bx / a.by, ex, Wx), (a.by / a.bx, ey, Wy)) if W > 1e-6 * u * u)
        v = max(v, self.beta * V)
        return v / (u * self.d), (v / V if V > 0 else math.inf)


def _cercos(l: Losa, sec, a: Apoyo, pz: _Punz, vi: dict[int, float], vc: float) -> tuple[Optional[CercosPunzonamiento], str]:
    if l.h < 0.2 - 1e-9:
        return None, "necesita al menos 20 cm de canto (EN 1992-1-1 §9.3.2)"
    caja = (a.x - a.bx / 2, a.x + a.bx / 2, a.y - a.by / 2, a.y + a.by / 2)
    libre = min([caja[0], l.Lx - caja[1], caja[2], l.Ly - caja[3]]
                + [math.hypot(max(abs(a.x - b.x) - (a.bx + b.bx) / 2, 0), max(abs(a.y - b.y) - (a.by + b.by) / 2, 0)) for b in l.apoyos if b is not a])
    ref, motivo = armadura.dimensionar([(pz.per[i][0], pz.per[i][1], v) for i, v in sorted(vi.items())], pz.d, vc, l.fck, l.fyk, sec.fyd,
                                       l.k_max_punz, lambda r: 2 * (a.bx + a.by) + 2 * math.pi * r, libre)
    if ref is None:
        return None, motivo
    return CercosPunzonamiento(pilar=a.nombre, diametro=ref.diametro, ramas=ref.ramas, filas=ref.filas, s1=ref.s1, sr=ref.sr,
                               r_out=ref.r_out, Asw=ref.Asw, Asw_nec=ref.Asw_nec), ""


def _hormigon(l: Losa, an: _Analisis, combs: dict[str, list[Comb]]):
    p, sec = an.placa, _Seccion(l)
    Mu = {k: np.zeros(p.ne) for k in CARAS}
    Mcp = {k: np.zeros(p.ne) for k in CARAS}
    de = {k: np.full(p.ne, -1) for k in CARAS}
    modelos, avisos = [], []
    muros = [a for a in l.apoyos if a.es_muro]
    pilares = [a for a in l.apoyos if not a.es_muro]
    # Bajo cada apoyo vale el momento en su cara (EC2 §5.3.2.2(3)), interpolado para que no dependa de dónde caen los elementos
    caras = []
    dist = []
    refino = _Refino(l, p)
    for a in l.apoyos:
        ddx, ddy = np.abs(p.xc - a.x) - a.bx / 2, np.abs(p.yc - a.y) - a.by / 2
        dentro = (ddx < p.dx / 2 - 1e-9) & (ddy < p.dy / 2 - 1e-9)      # elementos que pisa
        cx, cy = np.maximum(ddx, 0), np.maximum(ddy, 0)
        local = None
        if not a.es_muro:
            propias = [next((c for c in h.cargas if c.apoyo == a.nombre), None) for h in l.hipotesis]
            cargas = np.array([(c.N, c.Mx + c.Vy * l.h, c.My + c.Vx * l.h) if c else (0, 0, 0) for c in propias] + [(0, 0, 0)], float)
            local = np.einsum("pcu,hu->pch", refino(a), cargas)         # la última columna es el peso propio
        caras.append((np.flatnonzero(dentro), p.interpolar_centros(*_contorno(l, p, a)), local))
        dist.append(np.hypot(cx, cy))
    dm = sec.d(20, "y") / 2 + sec.d(20, "x") / 2
    lejos = np.all([r >= (1.0 if a.es_muro else 2.0) * dm - 1e-9 for a, r in zip(l.apoyos, dist)], axis=0)
    punz = [_Punz(l, p, a, dm) for a in pilares]
    ih = {a.nombre: [next((c for c in h.cargas if c.apoyo == a.nombre), None) for h in l.hipotesis] for a in pilares}
    cort = (0.0, "", "")
    peor: list[dict] = [{} for _ in pilares]
    tira: dict[str, dict] = {a.nombre: {} for a in pilares}
    kk = min(1 + math.sqrt(0.2 / dm), 2.0)
    vmin = 0.035 * kk ** 1.5 * math.sqrt(l.fck)

    sin_eq = None
    for tipo in ("ELU", "ELS-cp", "ELS-car"):
        for m, s in enumerate(an.suelos):
            qmax, contacto, Mb, Mt = 0.0, 1.0, 0.0, 0.0
            for ic, c in enumerate(combs[tipo]):
                w, f, ok = an.resolver(m, c)
                if not ok:
                    sin_eq = sin_eq or f"«{c.nombre}» ({tipo}, {s.nombre})"
                    continue
                qmax, contacto = max(qmax, f.max() / p.a), min(contacto, float((f > 0).mean()))
                if tipo == "ELS-car":
                    continue
                R = (p.B @ w).reshape(p.ne, 5)
                wa = _wood_armer(R[:, :3])
                for idx, I, local in caras:
                    wc = _wood_armer(I @ R[:, :3] + (0 if local is None else local @ an._coef(c)))
                    for k in CARAS:
                        wa[k][idx] = wc[k].max()
                destino = Mu if tipo == "ELU" else Mcp
                for k in CARAS:
                    v = wa[k]
                    if tipo == "ELU":
                        de[k] = np.where(v > destino[k], ic, de[k])
                    destino[k] = np.maximum(destino[k], v)
                    if k[0] == "inferior":
                        Mb = max(Mb, v.max())
                    else:
                        Mt = max(Mt, v.max())
                if tipo == "ELS-cp":
                    continue
                if lejos.any():
                    v = float(_cortante_medio(p, R, 2 * dm)[lejos].max())
                    if v > cort[0]:
                        cort = (v, c.nombre, s.nombre)
                k = an._coef(c)
                neta = f - float(an.q @ k) * p.a        # reacción menos carga repartida, peso y subpresión
                for a, pz, pe in zip(pilares, punz, peor):
                    N, Mx, My = (sum(fi * getattr(ca, at) for fi, ca in zip(c.f, ih[a.nombre]) if ca) for at in ("N", "Mx", "My"))
                    Mx += sum(fi * ca.Vy for fi, ca in zip(c.f, ih[a.nombre]) if ca) * l.h
                    My += sum(fi * ca.Vx for fi, ca in zip(c.f, ih[a.nombre]) if ca) * l.h
                    if N == 0:
                        continue
                    sg = 1.0
                    if N < 0:                   # el pilar tira hacia arriba: el mismo cálculo con todo cambiado de signo
                        pe, sg = tira[a.nombre], -1.0
                        N, Mx, My = -N, -Mx, -My
                    for i, (r, *_) in enumerate(pz.per):
                        v, b = pz.tension(i, N, Mx, My, sg * neta)
                        pe.setdefault("vi", {})[i] = max(pe.get("vi", {}).get(i, 0.0), v)
                        if v * r > pe.get("vr", 0.0):   # resistencia ∝ 2d/r: manda el mayor v·r
                            pe.update(vr=v * r, v=v, r=r, b=b, comb=c.nombre, suelo=s.nombre)
                    b0 = max(pz.beta, beta_con_momento(a.bx, a.by, 0.25 * dm, N, Mx_kNm=Mx, My_kNm=My))
                    if b0 * N / (pz.u0 * dm) > pe.get("v0", 0.0):
                        pe.update(v0=b0 * N / (pz.u0 * dm), comb0=c.nombre)
            if combs[tipo]:
                modelos.append(dict(tipo=tipo, suelo=s.nombre, q_max=qmax, contacto=contacto, M_inf=Mb, M_sup=Mt))

    nombres = {("inferior", "x"): "flexion_inf_x", ("inferior", "y"): "flexion_inf_y",
               ("superior", "x"): "flexion_sup_x", ("superior", "y"): "flexion_sup_y"}
    if sin_eq:
        motivo = f"No hay equilibrio con {sin_eq}: la losa se levanta o vuelca."
        return ([zc._sin(k, t, "EN 1992-1-1", motivo) for k, t in (("flexion", "Flexión"), ("cortante", "Cortante"),
                                                                    ("punzonamiento", "Punzonamiento"))], {}, [], modelos, avisos, {}, [])
    comp, bases, refs, provs = [], {}, [], {}
    for cara in ("inferior", "superior"):
        base, ref, prov = _armar(l, p, sec, cara, Mu, Mcp)
        bases[cara] = base
        refs += ref
        for e in "xy":
            k = (cara, e)
            provs[k] = prov[e]
            fmax = max([base.diametro] + [r.diametro for r in ref if r.direccion == e.upper()])
            d = sec.d(fmax, e)
            Rd = np.array([sec.m_rd(x, d) for x in prov[e]])
            i = int(np.argmax(np.where(Rd > 0, Mu[k] / np.maximum(Rd, 1e-9), np.where(Mu[k] > 0, 1e9, 0))))
            nr = sum(r.direccion == e.upper() for r in ref)
            sitio = f"en x = {_n(p.xc[i], 1)}, y = {_n(p.yc[i], 1)} m; {nr} zona(s) con refuerzo"
            comp.append(zc._comp(nombres[k], f"Flexión, cara {cara}, barras según {e.upper()}", "EN 1992-1-1 §6.1",
                                 [(zc._ratio(Mu[k][i], Rd[i]), float(Mu[k][i]), float(Rd[i]),
                                   combs["ELU"][de[k][i]].nombre if de[k][i] >= 0 else "", sitio)], "kN·m/m"))
            if combs["ELS-cp"]:
                sig = Mcp[k] * 1e3 / (0.9 * d * np.maximum(prov[e], 1e-9))
                lims = np.zeros(p.ne)
                for x in np.unique(prov[e]):
                    lims[prov[e] == x] = sec.sigma_lim(fmax, base.separacion, max(float(x), 1e-9), d)
                j = int(np.argmax(sig / lims))
                lim = float(lims[j])
                wk = fisura.seccion(fmax, base.separacion, float(prov[e][j]), l.h, d, l.fck).abertura(float(sig[j]))
                comp.append(zc._comp("fisuracion_" + nombres[k][8:], f"Fisuración, cara {cara}, según {e.upper()}", "EN 1992-1-1 §7.3.4",
                                     [(zc._ratio(float(sig[j]), lim), float(sig[j]), lim, "cuasipermanente",
                                       zc.texto_fisura(wk, l.wk_max))], "MPa"))
            else:
                comp.append(zc._sin("fisuracion_" + nombres[k][8:], f"Fisuración, cara {cara}, según {e.upper()}",
                                    "EN 1992-1-1 §7.3.4", "No hay combinaciones ELS-cp."))
        if l.base_inferior if cara == "inferior" else l.base_superior:
            comp.append(zc.separacion_barras(f"separacion_{cara[:3]}", f"Separación de barras, malla de cara {cara}",
                                             [(base.diametro, base.separacion)], l.h))
        am = max(sec.as_min(sec.d(base.diametro, e)) for e in "xy")
        comp.append(zc._comp(f"cuantia_{cara[:3]}", f"Cuantía mínima, cara {cara}", "EN 1992-1-1 §9.2.1.1",
                             [(am / _area(base), am / 100, _area(base) / 100, "", "Ed = mínima, Rd = malla corrida")], "cm²/m"))
    crd = 0.18 / l.coeficientes.gamma_c

    def vrd(rho: float) -> float:
        return max(crd * kk * (100 * min(rho, 0.02) * l.fck) ** (1 / 3), vmin) * 1e3

    if lejos.any():
        VRd = vrd(min(_area(b) for b in bases.values()) / (dm * 1e6)) * dm
        comp.append(zc._comp("cortante", "Cortante", "EN 1992-1-1 §6.2.2", [
            (cort[0] / VRd, cort[0], VRd, cort[1], f"media en un ancho 2d, a más de 2d de los pilares y d de los muros; {cort[2]}")], "kN/m"))
    vmax = 0.4 * 0.6 * (1 - l.fck / 250) * sec.fcd * 1e3
    borde, cercos, sin_cercos = [], [], []
    for sufijo, hacia, cara, datos in (("", "", "inferior", peor), ("_sup", " hacia arriba", "superior", [tira[a.nombre] for a in pilares])):
        filas, filas0 = [], []
        for a, pz, pe in zip(pilares, punz, datos):
            cerca = (np.abs(p.xc - a.x) <= a.bx / 2 + 3 * dm) & (np.abs(p.yc - a.y) <= a.by / 2 + 3 * dm)
            rho = math.sqrt(math.prod(float(provs[cara, e][cerca].mean()) / (dm * 1e6) for e in "xy")) if cerca.any() else 0.0
            if "v" in pe:
                Rd, v, donde, con = vrd(rho) * 2 * dm / pe["r"], pe["v"], pe["r"], ""
                if v > Rd and not sufijo and pz.pos == "interior" and l.armadura_punzonamiento:
                    cer, motivo = _cercos(l, sec, a, pz, pe["vi"], vrd(rho))
                    if cer:
                        cercos.append(cer)
                        Rds = {i: armadura.resistencia(pz.per[i][0], pz.per[i][1], dm, vrd(rho), cer.Asw, cer.sr, sec.fyd, l.k_max_punz)
                               for i in pe["vi"]}
                        i = max(Rds, key=lambda i: pe["vi"][i] / Rds[i])
                        Rd, v, donde, con = Rds[i], pe["vi"][i], pz.per[i][0], f"con {cer.texto}; "
                    else:
                        sin_cercos.append(f"«{a.nombre}» {motivo}")
                filas.append((v / Rd, v, Rd, pe["comb"],
                              f"pilar «{a.nombre}» ({pz.pos}), {con}a {_n(donde)} m de la cara, β = {_n(pe['b']) if pe['b'] < 100 else '> 100'}; {pe['suelo']}"))
                if pz.pos != "interior":
                    borde.append((filas[-1][0], a.nombre))
            if "v0" in pe:
                filas0.append((pe["v0"] / vmax, pe["v0"], vmax, pe["comb0"], f"pilar «{a.nombre}» ({pz.pos})"))
        if filas:
            comp.append(zc._comp("punzonamiento" + sufijo, "Punzonamiento" + hacia, "EN 1992-1-1 §6.4.4(2)", filas, "kPa"))
        if filas0:
            comp.append(zc._comp("biela" + sufijo, "Punzonamiento en la cara del pilar" + hacia, "EN 1992-1-1 §6.4.5(3)", filas0, "kPa"))
    if not l.armadura_punzonamiento and any(pz.pos == "interior" for pz in punz) and any(
            c.clave == "punzonamiento" and c.estado is Estado.NO_CUMPLE for c in comp):
        avisos.append("En los pilares interiores se puede dimensionar armadura de punzonamiento: opción «armadura_punzonamiento».")
    if sin_cercos:
        avisos.append("Armadura de punzonamiento no válida: " + "; ".join(sin_cercos) + ".")
    if cercos:
        avisos.append("Con cercos a punzonamiento, la norma solo define la resistencia a 2d del pilar; más cerca se cuentan las filas en proporción "
                      "a la distancia, criterio propio.")
    if any(tira.values()):
        avisos.append("Hay pilares que llegan a traccionarse (" + ", ".join(k for k, v in tira.items() if v) +
                      "): el anclaje de sus esperas en la losa no se comprueba.")
    if borde and max(borde)[0] <= 1:
        comp.append(zc._sin("punzonamiento_borde", "Punzonamiento en borde y esquina, contraste", "EN 1992-1-1 §6.4.3",
                            f"Cumple con el cálculo propio (máximo {_n(max(borde)[0])}, pilar «{max(borde)[1]}»), pero el método no está "
                            "contrastado con un ejemplo publicado y frente a un programa comercial dio hasta 1,6 veces menos. Compruébalo aparte: "
                            + ", ".join(dict.fromkeys(b for _, b in borde)) + "."))
    if any(u > 1 for u, _ in borde):
        avisos.append("En pilares de borde o esquina el punzonamiento lo manda la excentricidad respecto al perímetro. Se arregla con más "
                      "vuelo de losa, más canto o armadura transversal, que en estos pilares no se dimensiona.")
    if muros:
        avisos.append("No se comprueba el punzonamiento en extremos y esquinas de muros: " + ", ".join(a.nombre for a in muros) + ".")
    peor_cp = min((m["contacto"] for m in modelos if m["tipo"] == "ELS-cp"), default=1.0)
    if peor_cp < 0.999:
        avisos.append(f"En situación cuasipermanente la losa se despega en un {_n(100 * (1 - peor_cp), 0)} % de su planta.")
    mapas = {f"M_{c[:3]}_{e}": Mu[c, e] for c, e in CARAS}
    return comp, bases, refs, modelos, avisos, mapas, cercos


# -------------------------------------------------------------- asientos
def _asientos(l: Losa, z: Zapata, an: _Analisis, car: list[Comb]) -> tuple[list[Comprobacion], Optional[np.ndarray]]:
    d1 = ("asiento", "Asiento máximo", "EN 1997-1 §6.6.2")
    d2 = ("distorsion", "Distorsión entre apoyos", "EN 1997-1 §2.4.9 y Anexo H")
    motivo = "" if car else "No hay combinaciones ELS-car."
    if an.falta:
        motivo = f"Falta el módulo E de: {', '.join(an.falta)}. El balasto no basta para estimar el asiento total."
    if motivo:
        return [zc._sin(*d1, motivo), zc._sin(*d2, motivo)], None
    p = an.placa
    s0 = zc.tension_efectiva(z, l.D)
    N = p.interpolar([a.x for a in l.apoyos], [a.y for a in l.apoyos])
    fil1, fil2, mapa = [], [], None
    for c in car:
        w, f, ok = an.resolver(an.elastico, c)
        if not ok:
            return [zc._sin(*d, f"No hay equilibrio con «{c.nombre}».") for d in (d1, d2)], None
        # Asiento de la tensión neta: la parte que solo recomprime lo excavado se descuenta en proporción.
        # La distorsión se toma con la tensión bruta, del lado de la seguridad.
        neta = max(1 - s0 * l.Lx * l.Ly / f.sum(), 0.0)
        s = p.T @ w * neta * 1e3
        i = int(np.argmax(s))
        if not fil1 or s[i] > max(x[1] for x in fil1):
            mapa = s
        fil1.append((max(s[i], 0) / l.asiento_limite, float(s[i]), l.asiento_limite, c.nombre,
                     f"elástico, hasta {_n(an.prof, 1)} m bajo la losa, con la tensión neta ({_n(100 * neta, 0)} % de la bruta); sin consolidación"))
        wa = N @ w
        for i in range(len(l.apoyos)):
            for j in range(i):
                a, b = l.apoyos[i], l.apoyos[j]
                L = math.hypot(a.x - b.x, a.y - b.y)
                if L > 1e-6 and (inc := abs(wa[i] - wa[j])) > 0:
                    fil2.append((inc / L * l.distorsion_limite, inc * 1e3, L * 1e3 / l.distorsion_limite, c.nombre,
                                 f"entre «{b.nombre}» y «{a.nombre}», límite 1/{_n(l.distorsion_limite, 0)}, con la tensión bruta y el giro de conjunto"))
    out = [zc._comp(*d1, fil1, "mm")]
    if fil2:
        out.append(zc._comp(*d2, fil2, "mm"))
    return out, mapa


def comprobar_losa(l: Losa) -> ResultadoLosa:
    """Comprueba la losa con todas las combinaciones y modelos de terreno, y elige mallas y refuerzos."""
    z = como_zapata(l)
    combs = combinaciones(l)
    zcomb = zc.generar(z)
    comp = zc._geotecnia(z, [zc._Base(z, c) for c in zcomb["ELU"]], [zc._Base(z, c) for c in zcomb["ELS-car"]], rigida=False) + _flotacion(l, z)
    avisos: list[str] = []
    r = ResultadoLosa(losa=l, comprobaciones=comp, n_combinaciones=sum(map(len, combs.values())))
    an = _Analisis(l, z, combs)
    asientos, mapa = _asientos(l, z, an, combs["ELS-car"])
    comp += asientos
    if not an.suelos:
        motivo = f"Falta ks, o el módulo E de: {', '.join(an.falta)}."
        comp += [zc._sin(k, t, "EN 1992-1-1", motivo) for k, t in (("flexion", "Flexión"), ("cortante", "Cortante"),
                                                                    ("punzonamiento", "Punzonamiento"))]
    else:
        c2, bases, refs, modelos, av, mapas, r.cercos = _hormigon(l, an, combs)
        comp += c2
        # La malla local corrige el momento con elementos de hasta dos pilares; más allá no está probada
        grandes = [a.nombre for a in l.apoyos if not a.es_muro and max(an.placa.dx, an.placa.dy) > 2.05 * min(a.bx, a.by)]
        if grandes:
            comp.append(zc._sin("flexion_malla", "Flexión junto a pilares, tamaño de malla", "EN 1992-1-1 §6.1",
                                f"Elementos de {_n(max(an.placa.dx, an.placa.dy))} m, más del doble que el pilar en {', '.join(grandes)}: el "
                                "momento en su cara puede quedar corto. Reduce la malla o calcula la losa por partes."))
        avisos += av
        if mapa is not None:
            mapas["asiento"] = mapa
        r.base_inferior, r.base_superior = bases.get("inferior"), bases.get("superior")
        r.refuerzos, r.modelos = refs, modelos
        r.mapas = {k: v.reshape(an.placa.ny, an.placa.nx).round(3).tolist() for k, v in mapas.items()}
        r.elemento = (an.placa.dx, an.placa.dy)
        if an.elastico is None:
            avisos.append("Solo se usa el modelo de balasto, que no transmite asiento de unas zonas a otras: con carga uniforme da "
                          "momento nulo. Da E en todos los estratos para añadir el medio elástico.")
    if l.nivel_freatico is not None and l.nivel_freatico < l.D:
        avisos.append("La losa queda bajo el nivel freático: la estanquidad y la fase de obra no se comprueban.")
    avisos += zc.avisos_terreno(z)
    if not l.directas:
        avisos += aviso_origen(*_permanentes(l))
    if len({e.nombre for e in zc.estratos_influencia(z)}) > 1:
        avisos.append("Hay varios estratos bajo la losa: el hundimiento se comprueba con cada uno como si fuera homogéneo y se toma el peor.")
    r.avisos = avisos
    r.comprobaciones = comp
    return r


def dimensionar_canto(l: Losa, h_max: float = 2.0, paso: float = 0.05) -> ResultadoLosa:
    """Menor canto, desde el dado, que cumple. Lanza ``ValueError`` si no lo hay hasta ``h_max`` o si el canto no lo arregla."""
    h, r = l.h, None
    ajenas = {"vuelco", "excentricidad", "hundimiento", "q_adm", "q_Rk", "deslizamiento", "asiento", "global", "hundimiento_profundo",
              "vuelco_cte", "deslizamiento_cte"}
    while h <= h_max + 1e-9:
        r = comprobar_losa(l.model_copy(update=dict(h=round(h, 3))))
        falla = [c for c in r.comprobaciones if c.estado is Estado.NO_CUMPLE]
        if not falla:
            return r
        malas = [c.nombre for c in falla if c.clave in ajenas]
        if malas:
            raise ValueError(f"con h = {h:g} m falla {malas[0]}, que no se arregla con más canto: cambia la planta o el apoyo")
        h += paso
    raise ValueError(f"ningún canto de hasta {h_max:g} m cumple (falla: {falla[0].nombre if r else 'canto inicial mayor'})")


__all__ = ["comprobar_losa", "dimensionar_canto", "combinaciones", "resultante", "como_zapata", "mallado"]
