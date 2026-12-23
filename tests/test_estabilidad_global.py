"""Bishop simplificado contra soluciones conocidas."""
import math

import numpy as np
import pytest

from foundationcalc.analysis.global_stability import bishop, circulo_critico


def _talud(H, ancho, gamma, c, phi, **kw):
    """Talud con el pie en (0, 0) y la coronación en (ancho, H), terreno homogéneo."""
    def sup(x):
        return np.interp(x, [0.0, ancho], [0.0, H])

    t = math.tan(math.radians(phi))
    x0 = ancho / 2
    return circulo_critico((-H, ancho + H), (H * 1.01, 4 * H), lambda X, Y: np.hypot(X - x0, Y - H / 2) + 1e-6,
                           2 * H, x0, sup, lambda x, y: gamma * (sup(x) - y),
                           lambda x, y: (np.full_like(x, c), np.full_like(x, t)), **kw)


def test_talud_de_referencia_acads():
    """ACADS 1(a) (Giam y Donald, 1989): 2H:1V, H = 10 m, c' = 3 kPa, φ' = 19,6°, γ = 20; F de referencia 1,00."""
    r = _talud(10.0, 20.0, 20.0, 3.0, 19.6)
    assert r.F == pytest.approx(0.99, abs=0.015)


def test_talud_cohesivo_de_taylor():
    """φ = 0 y talud de 60°: número de estabilidad de Taylor c/(γ·H·F) = 0,191."""
    H, g, cu = 8.0, 19.0, 40.0
    r = _talud(H, H / math.tan(math.radians(60)), g, cu, 0.0)
    assert cu / (g * H * r.F) == pytest.approx(0.191, abs=0.003)


def test_circulo_sin_rozamiento_es_equilibrio_de_momentos():
    """φ = 0: F = cu·L_arco·R/Σ(W·brazo), con el peso integrado aparte."""
    H, xc, yc, R = 5.0, 2.0, 8.0, 9.0

    def sup(x):
        return np.interp(x, [0.0, 5.0], [0.0, H])

    F, xl, xr = bishop([xc], [yc], [R], 2.5, sup, lambda x, y: 20.0 * (sup(x) - y),
                       lambda x, y: (np.full_like(x, 30.0), np.zeros_like(x)), n=2000)
    x = np.linspace(xl[0], xr[0], 200001)
    h = sup(x) - (yc - np.sqrt(R ** 2 - (x - xc) ** 2))
    f = 20.0 * h * (x - xc)
    M = float(((f[1:] + f[:-1]) / 2 * np.diff(x)).sum())
    arco = R * (math.asin((xr[0] - xc) / R) - math.asin((xl[0] - xc) / R))
    assert F[0] == pytest.approx(30.0 * arco * R / M, rel=1e-3)


def test_circulo_que_sale_en_vertical_no_vale():
    def sup(x):
        return np.where(x > 0, 20.0, 0.0)

    F, _, _ = bishop([0.0], [5.0], [8.0], 1.0, sup, lambda x, y: 20.0 * (sup(x) - y),
                     lambda x, y: (np.full_like(x, 30.0), np.zeros_like(x)))
    assert math.isnan(F[0])
