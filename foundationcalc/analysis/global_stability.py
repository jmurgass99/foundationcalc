"""Estabilidad global por el método de Bishop simplificado, con búsqueda del círculo pésimo.

El terreno alto queda a la derecha (x crecientes) y la masa desliza hacia la
izquierda. La geometría se da con funciones de ``x`` e ``y`` que admiten arrays
de numpy, de modo que sirve igual para un talud que para un muro.

F se obtiene con las resistencias que se le pasen: con las de cálculo de
EN 1997-1 DA-3 (tan φ'/γM, c'/γM, cu/γM) la condición es F ≥ 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Tuple

import numpy as np

Funcion = Callable[..., np.ndarray]


@dataclass(frozen=True)
class CirculoCritico:
    F: float
    xc: float
    yc: float
    R: float
    x_salida: float
    x_entrada: float


def bishop(
    xc: np.ndarray, yc: np.ndarray, R: np.ndarray, x_dentro,
    superficie: Funcion, peso: Funcion, resistencia: Funcion, presion: Optional[Funcion] = None,
    n: int = 50, fuerza: Optional[Funcion] = None, inercia: Optional[Funcion] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """F de cada círculo (``nan`` si no es válido), con sus abscisas de salida y entrada.

    Args:
        x_dentro: abscisa que queda dentro de la masa deslizante en todos los círculos, o una por círculo.
        superficie: y del terreno en x.
        peso: peso de la columna sobre (x, y_base), más la carga en superficie, kPa.
        resistencia: (c, tan φ) en (x, y_base).
        presion: presión intersticial en (x, y_base); ``None`` = 0.
        inercia: (fuerza horizontal hacia el lado que desliza, kPa; cota a la que actúa) de la columna sobre (x, y_base).
        fuerza: momento motor de las cargas horizontales entre R, en (xc, yc, R, x_salida, x_entrada), kN/m.
    """
    xc, yc, R = (np.asarray(v, float).reshape(-1, 1) for v in (xc, yc, R))

    def arco(x):
        return yc - np.sqrt(np.maximum(R ** 2 - (x - xc) ** 2, 0.0))

    dentro = np.broadcast_to(np.asarray(x_dentro, float).reshape(-1, 1), xc.shape).copy()
    ok = (np.abs(dentro - xc) < R) & (arco(dentro) <= superficie(dentro) + 1e-9)
    extremos = []
    for signo in (-1.0, 1.0):
        fuera, dn = xc + signo * R * (1 - 1e-9), dentro.copy()
        ok = ok & (arco(fuera) > superficie(fuera))           # si no, el arco sale en vertical: no válido
        for _ in range(45):
            m = 0.5 * (fuera + dn)
            sobre = arco(m) > superficie(m)
            fuera, dn = np.where(sobre, m, fuera), np.where(sobre, dn, m)
        extremos.append(dn)
    xl, xr = extremos
    b = (xr - xl) / n
    x = xl + b * (np.arange(n) + 0.5)
    y = arco(x)
    # Si el arco asoma entre los extremos, la masa no es una sola: no válido
    ok = ok & (y <= superficie(x) + 1e-6 * R).all(axis=1, keepdims=True)
    sen = (x - xc) / R
    cos = np.sqrt(np.maximum(1 - sen ** 2, 1e-12))
    W = peso(x, y) * b
    c, t = resistencia(x, y)
    u = presion(x, y) if presion is not None else 0.0
    motor = (W * sen).sum(axis=1, keepdims=True)
    if inercia is not None:
        f, y_f = inercia(x, y)
        motor = motor + (f * b * (yc - y_f)).sum(axis=1, keepdims=True) / R
    if fuerza is not None:
        motor = motor + fuerza(xc, yc, R, xl, xr)
    ok = ok & (motor > 1e-9) & (b > 1e-6)
    motor = np.where(ok, motor, 1.0)
    num = c * b + np.maximum(W - u * b, 0.0) * t
    F = np.full_like(xc, 1.5)
    for _ in range(100):
        m = cos + sen * t / F
        F1 = np.maximum((num / np.maximum(m, 0.05)).sum(axis=1, keepdims=True) / motor, 1e-3)
        fin = not (np.abs(F1 - F) > 1e-6).any()               # los nan no impiden parar
        F = F1
        if fin:
            break
    # m_α pequeño (salida muy inclinada): la fuerza normal de Bishop pierde sentido. Sin rozamiento no interviene: c·b/cos α es exacto
    ok = ok & ((cos + sen * t / F >= 0.2) | (t == 0)).all(axis=1, keepdims=True)
    return np.where(ok, F, np.nan)[:, 0], xl[:, 0], xr[:, 0]


def circulo_critico(
    centro_x: Tuple[float, float], centro_y: Tuple[float, float],
    radio_minimo: Callable[[np.ndarray, np.ndarray], np.ndarray], hondura: float, x_dentro: float,
    superficie: Funcion, peso: Funcion, resistencia: Funcion, presion: Optional[Funcion] = None,
    puntos: int = 14, refinos: int = 5, fuerza: Optional[Funcion] = None, inercia: Optional[Funcion] = None,
    yc_min: float = -np.inf,
) -> Optional[CirculoCritico]:
    """Círculo de menor F.

    Recorre una malla de centros y, en cada uno, radios desde ``radio_minimo``
    hasta ``hondura`` más; después refina alrededor del mejor, sin bajar
    el centro de ``yc_min``, donde puede estar el mínimo. Devuelve
    ``None`` si ningún círculo es válido.
    """
    mejor: Optional[CirculoCritico] = None
    rangos = [centro_x, centro_y, (0.0, 1.0)]
    for _ in range(refinos + 1):
        ejes = [np.linspace(a, b, puntos) for a, b in rangos]
        X, Y, S = (v.ravel() for v in np.meshgrid(*ejes, indexing="ij"))
        R = radio_minimo(X, Y) + S ** 2 * hondura             # más densidad cerca del radio mínimo
        F, xl, xr = bishop(X, Y, R, x_dentro, superficie, peso, resistencia, presion, n=100, fuerza=fuerza, inercia=inercia)
        if np.all(np.isnan(F)):
            break
        i = int(np.nanargmin(F))
        if mejor is None or F[i] < mejor.F:
            mejor = CirculoCritico(*(float(v) for v in (F[i], X[i], Y[i], R[i], xl[i], xr[i])))
            s = float(S[i])
        pasos = [2 * (b - a) / (puntos - 1) for a, b in rangos]
        rangos = [(mejor.xc - pasos[0], mejor.xc + pasos[0]), (max(mejor.yc - pasos[1], yc_min), mejor.yc + pasos[1]),
                  (max(s - pasos[2], 0.0), min(s + pasos[2], 1.0))]
    if mejor is None:
        return None
    # La búsqueda usa pocas rebanadas; el valor final, muchas (los escalones de peso del muro lo piden)
    F, xl, xr = bishop([mejor.xc], [mejor.yc], [mejor.R], x_dentro, superficie, peso, resistencia, presion, n=4000, fuerza=fuerza, inercia=inercia)
    if np.isnan(F[0]):
        return mejor
    return CirculoCritico(float(F[0]), mejor.xc, mejor.yc, mejor.R, float(xl[0]), float(xr[0]))


def apurar(
    partida: list[CirculoCritico], punto: Tuple[float, float], salidas: np.ndarray, superficie: Funcion, peso: Funcion, resistencia: Funcion,
    presion: Optional[Funcion] = None, fuerza: Optional[Funcion] = None, inercia: Optional[Funcion] = None, yc_min: float = 0.0,
) -> Optional[CirculoCritico]:
    """Mejora los círculos dados, que contienen ``punto``, por muestreo que se concentra en los mejores (semilla fija).

    El mínimo suele estar en un valle estrecho y oblicuo, pegado al círculo que pasa por ``punto`` (el borde de la carga),
    que una malla de centros y radios no sigue. Parte también de los que pasan por él y por cada punto de ``salidas``.
    """
    x0, y0 = punto
    v = [(c.F, c.xc, c.yc, c.R - np.hypot(c.xc - x0, c.yc - y0)) for c in partida]
    L = min(c.R for c in partida)
    xs = np.asarray(salidas, float)[np.asarray(salidas) < x0 - 1e-3]
    ys = superficie(xs)
    for yc in yc_min + L * np.array([0.0, 0.1, 0.4, 1.0]):      # centro equidistante de la salida y del punto
        v += [(np.inf, xc, yc, 0.0) for xc in (x0 + xs) / 2 + (y0 - ys) * (y0 + ys - 2 * yc) / (2 * (x0 - xs))]
    v = np.array([f for f in v if f[3] > -1e-3 and f[2] >= yc_min])
    azar = np.random.default_rng(0)
    F, P = np.full(len(v), np.inf), v[:, 1:]
    paso = 0.15 * L
    for k in range(24):
        if k == 10:                                             # con pocas rebanadas, el borde de la carga cae a saltos
            F[:], paso = np.inf, 0.05 * L
        base = P[azar.integers(0, len(P), 120)]
        N = base + azar.normal(size=(120, 3)) * (1.2 * P.std(axis=0) + paso * np.array([1.0, 1.0, 0.3]))
        N = np.concatenate([P[np.isinf(F)], N])
        N[:, 1], N[:, 2] = np.maximum(N[:, 1], yc_min), np.maximum(N[:, 2], 0.0)
        f, _, _ = bishop(N[:, 0], N[:, 1], np.hypot(N[:, 0] - x0, N[:, 1] - y0) + N[:, 2] + 1e-6, x0, superficie, peso, resistencia, presion,
                         n=200 if k < 10 else 1000, fuerza=fuerza, inercia=inercia)
        P, F = np.concatenate([P[np.isfinite(F)], N]), np.concatenate([F[np.isfinite(F)], np.where(np.isnan(f), 1e9, f)])
        orden = np.argsort(F, kind="stable")[:25]
        P, F, paso = P[orden], F[orden], 0.8 * paso
    xc, yc, g = P[0]
    R = float(np.hypot(xc - x0, yc - y0) + g + 1e-6)
    f, xl, xr = bishop([xc], [yc], [R], x0, superficie, peso, resistencia, presion, n=4000, fuerza=fuerza, inercia=inercia)
    return None if np.isnan(f[0]) else CirculoCritico(float(f[0]), float(xc), float(yc), R, float(xl[0]), float(xr[0]))


def aviso_del_fondo(F: float, hondo: float, tope: float) -> str:
    """Hasta dónde vale un CUMPLE con sismo y φ = 0. ``hondo``: F al doble de profundidad, que llega a ``tope`` bajo el apoyo."""
    baja = f" (ahí F baja a {hondo:.2f})" if hondo < 0.99 * F else ""
    return f"; con cu, comprobado hasta {tope:.0f} m bajo el apoyo{baja}: más abajo se supone terreno firme".replace(".", ",")


def tendidos(
    punto: Tuple[float, float], hondura: float, superficie: Funcion, peso: Funcion, resistencia: Funcion,
    presion: Optional[Funcion] = None, fuerza: Optional[Funcion] = None, inercia: Optional[Funcion] = None, n: int = 25,
) -> list[CirculoCritico]:
    """Los ``n`` mejores círculos que contienen ``punto`` y llegan hasta ``hondura`` bajo él, con el centro hasta 40 veces más alto.

    Con φ = 0 e inercia el pésimo es ancho y tendido, con el centro muy por encima de donde lo busca ``circulo_critico``.
    """
    x0, y0 = punto
    d, h, k = (v.ravel() for v in np.meshgrid(hondura * np.linspace(0.15, 1 - 1e-6, 8), hondura * np.geomspace(0.1, 40.0, 16),
                                              np.linspace(-0.98, 0.98, 13), indexing="ij"))
    R = h + d
    xc, yc = x0 + k * np.sqrt(R ** 2 - h ** 2), y0 + h
    F, xl, xr = bishop(xc, yc, R, x0, superficie, peso, resistencia, presion, n=100, fuerza=fuerza, inercia=inercia)
    orden = [i for i in np.argsort(F)[:n] if np.isfinite(F[i])]
    return [CirculoCritico(*(float(v[i]) for v in (F, xc, yc, R, xl, xr))) for i in orden]


def depende_del_fondo(F: float, hondo: float) -> str:
    """Motivo de INCOMPLETO cuando, con sismo y φ = 0, F ≥ 1 solo por el tope de profundidad de los círculos."""
    n = lambda v: f"{v:.2f}".replace(".", ",")                  # noqa: E731
    return (f"Sin drenaje y con sismo, F depende de la profundidad a la que se busque: {n(F)} con la habitual y {n(hondo)} con el doble. "
            "Faltan el estrato firme o el aumento de cu con la profundidad.")


def cuerda_minima(limites, y_pie: float, y_cor: float, tan: float) -> float:
    """Cuerda en planta por debajo de la cual una rotura del talud se da por superficial: la décima parte del talud o, si
    aflora una capa más corta, la mitad de su afloramiento. ``limites``: cotas entre estratos."""
    cotas = sorted({y_pie, y_cor, *(y for y in limites if y_pie < y < y_cor)})
    return min(0.1 * (y_cor - y_pie), 0.5 * min(b - a for a, b in zip(cotas, cotas[1:]))) / tan


def circulo_por_cuerdas(
    salidas: np.ndarray, entradas: np.ndarray, superficie: Funcion, peso: Funcion, resistencia: Funcion,
    presion: Optional[Funcion] = None, cuerda_min: float = 0.0, flechas: int = 8, refinos: int = 4, fuerza: Optional[Funcion] = None, inercia: Optional[Funcion] = None,
) -> Optional[CirculoCritico]:
    """Círculo de menor F entre los que salen y entran en puntos dados de la superficie, y los próximos a los mejores.

    Encuentra las roturas someras y locales, como la de una capa floja que aflora en el talud, que
    ``circulo_critico`` no ve porque exige un punto común a todos los círculos.
    """
    cotas = (float(np.min(salidas)), float(np.max(salidas))), (float(np.min(entradas)), float(np.max(entradas)))

    def evaluar(x1, x2, f, n=100):
        """``f``: flecha del arco entre la cuerda."""
        vale = (x2 - x1 > max(cuerda_min, 1e-6)) & (superficie(x2) > superficie(x1))
        x1, x2, f = x1[vale], x2[vale], f[vale]
        if not x1.size:
            return None
        y1, y2 = superficie(x1), superficie(x2)
        L = np.hypot(x2 - x1, y2 - y1)
        R = L * (0.25 + f ** 2) / (2 * f)
        xc = (x1 + x2) / 2 - (y2 - y1) / L * (R - f * L)
        yc = (y1 + y2) / 2 + (x2 - x1) / L * (R - f * L)
        F, xl, xr = bishop(xc, yc, R, (x1 + x2) / 2, superficie, peso, resistencia, presion, n=n, fuerza=fuerza, inercia=inercia)
        F = np.where(xr - xl > 0.9 * cuerda_min, F, np.nan)     # el arco puede cortar antes la superficie
        return None if np.all(np.isnan(F)) else (F, x1, x2, f, xc, yc, R, xl, xr)

    malla = [v.ravel() for v in np.meshgrid(np.unique(salidas), np.unique(entradas), np.geomspace(0.02, 0.5, flechas), indexing="ij")]
    r = evaluar(*malla)
    if r is None:
        return None
    # Se afina desde los mejores de zonas distintas: el mínimo puede estar junto a otro punto de partida
    semillas = []
    for i in np.argsort(r[0]):
        if np.isnan(r[0][i]) or len(semillas) == 3:
            break
        if all(abs(r[1][i] - a) + abs(r[2][i] - b) > 0.5 * (b - a) for a, b, _ in semillas):
            semillas.append((r[1][i], r[2][i], r[3][i]))
    finales = []
    for a, b, f in semillas:
        mejor = None
        paso, razon = 0.25 * (b - a), 1.6
        for k in range(refinos + 1):
            v = evaluar(*(m.ravel() for m in np.meshgrid(np.clip(np.linspace(a - paso, a + paso, 5), *cotas[0]),
                                                       np.clip(np.linspace(b - paso, b + paso, 5), *cotas[1]),
                                                       np.clip(f * np.geomspace(1 / razon, razon, 5), 0.01, 0.6), indexing="ij")),
                        n=100 if k < 2 else 400)
            if v is None:
                break
            i = int(np.nanargmin(v[0]))
            a, b, f = float(v[1][i]), float(v[2][i]), float(v[3][i])
            if mejor is None or k == 2 or v[0][i] < mejor[0]:   # al subir de rebanadas, los valores anteriores no son comparables
                mejor = (float(v[0][i]), a, b, f)
            paso, razon = paso / 2, razon ** 0.5
        if mejor is not None:
            finales.append(mejor)
    if not finales:
        return None
    mejor = min(finales)
    v = evaluar(*(np.array([m]) for m in mejor[1:]), n=4000)
    if v is None:
        return None
    return CirculoCritico(*(float(v[k][0]) for k in (0, 4, 5, 6, 7, 8)))


__all__ = ["CirculoCritico", "apurar", "aviso_del_fondo", "bishop", "circulo_critico", "circulo_por_cuerdas", "cuerda_minima", "depende_del_fondo", "tendidos"]
