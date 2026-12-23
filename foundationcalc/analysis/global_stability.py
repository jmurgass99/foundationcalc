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
    xc: np.ndarray, yc: np.ndarray, R: np.ndarray, x_dentro: float,
    superficie: Funcion, peso: Funcion, resistencia: Funcion, presion: Optional[Funcion] = None,
    n: int = 50, fuerza: Optional[Funcion] = None,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """F de cada círculo (``nan`` si no es válido), con sus abscisas de salida y entrada.

    Args:
        x_dentro: abscisa que queda dentro de la masa deslizante en todos los círculos.
        superficie: y del terreno en x.
        peso: peso de la columna sobre (x, y_base), más la carga en superficie, kPa.
        resistencia: (c, tan φ) en (x, y_base).
        presion: presión intersticial en (x, y_base); ``None`` = 0.
        fuerza: momento motor de las cargas horizontales entre R, en (xc, yc, R, x_salida, x_entrada), kN/m.
    """
    xc, yc, R = (np.asarray(v, float).reshape(-1, 1) for v in (xc, yc, R))

    def arco(x):
        return yc - np.sqrt(np.maximum(R ** 2 - (x - xc) ** 2, 0.0))

    dentro = np.full_like(xc, x_dentro)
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
    sen = (x - xc) / R
    cos = np.sqrt(np.maximum(1 - sen ** 2, 1e-12))
    W = peso(x, y) * b
    c, t = resistencia(x, y)
    u = presion(x, y) if presion is not None else 0.0
    motor = (W * sen).sum(axis=1, keepdims=True)
    if fuerza is not None:
        motor = motor + fuerza(xc, yc, R, xl, xr)
    ok = ok & (motor > 1e-9) & (b > 1e-6)
    motor = np.where(ok, motor, 1.0)
    num = c * b + np.maximum(W - u * b, 0.0) * t
    F = np.full_like(xc, 1.5)
    for _ in range(100):
        m = cos + sen * t / F
        F1 = np.maximum((num / np.maximum(m, 0.05)).sum(axis=1, keepdims=True) / motor, 1e-3)
        fin = np.abs(F1 - F).max() < 1e-6
        F = F1
        if fin:
            break
    # m_α pequeño (salida muy inclinada): la fuerza normal de Bishop pierde sentido
    ok = ok & ((cos + sen * t / F).min(axis=1, keepdims=True) >= 0.2)
    return np.where(ok, F, np.nan)[:, 0], xl[:, 0], xr[:, 0]


def circulo_critico(
    centro_x: Tuple[float, float], centro_y: Tuple[float, float],
    radio_minimo: Callable[[np.ndarray, np.ndarray], np.ndarray], hondura: float, x_dentro: float,
    superficie: Funcion, peso: Funcion, resistencia: Funcion, presion: Optional[Funcion] = None,
    puntos: int = 14, refinos: int = 5, fuerza: Optional[Funcion] = None,
) -> Optional[CirculoCritico]:
    """Círculo de menor F.

    Recorre una malla de centros y, en cada uno, radios desde ``radio_minimo``
    hasta ``hondura`` más; después refina alrededor del mejor. Devuelve
    ``None`` si ningún círculo es válido.
    """
    mejor: Optional[CirculoCritico] = None
    rangos = [centro_x, centro_y, (0.0, 1.0)]
    for _ in range(refinos + 1):
        ejes = [np.linspace(a, b, puntos) for a, b in rangos]
        X, Y, S = (v.ravel() for v in np.meshgrid(*ejes, indexing="ij"))
        R = radio_minimo(X, Y) + S ** 2 * hondura             # más densidad cerca del radio mínimo
        F, xl, xr = bishop(X, Y, R, x_dentro, superficie, peso, resistencia, presion, n=100, fuerza=fuerza)
        if np.all(np.isnan(F)):
            break
        i = int(np.nanargmin(F))
        if mejor is None or F[i] < mejor.F:
            mejor = CirculoCritico(*(float(v) for v in (F[i], X[i], Y[i], R[i], xl[i], xr[i])))
            s = float(S[i])
        pasos = [2 * (b - a) / (puntos - 1) for a, b in rangos]
        rangos = [(mejor.xc - pasos[0], mejor.xc + pasos[0]), (mejor.yc - pasos[1], mejor.yc + pasos[1]),
                  (max(s - pasos[2], 0.0), min(s + pasos[2], 1.0))]
    if mejor is None:
        return None
    # La búsqueda usa pocas rebanadas; el valor final, muchas (los escalones de peso del muro lo piden)
    F, xl, xr = bishop([mejor.xc], [mejor.yc], [mejor.R], x_dentro, superficie, peso, resistencia, presion, n=4000, fuerza=fuerza)
    if np.isnan(F[0]):
        return mejor
    return CirculoCritico(float(F[0]), mejor.xc, mejor.yc, mejor.R, float(xl[0]), float(xr[0]))


__all__ = ["CirculoCritico", "bishop", "circulo_critico"]
