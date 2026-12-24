"""Zapatas con el pilar descentrado (medianería y esquina)."""
import math

import numpy as np
import pytest
from pydantic import ValidationError

from foundationcalc.zapatas import Accion, Estrato, Zapata, comprobar, dimensionar, memoria_pdf
from foundationcalc.zapatas.calculo import peso


def zap(**k):
    return Zapata(**{**dict(Lx=2, Ly=2.4, h=.6, D=1.2, pilar_x=.3, pilar_y=.4, estratos=[Estrato(espesor=30, gamma=19, phi=34, E=60)],
                            acciones=[Accion(nombre="G", tipo="G", N=300), Accion(nombre="Q", tipo="Q", categoria="residencial", N=100)]), **k})


def valores(r, giro=None):
    return {giro(c.clave) if giro else c.clave: (c.estado, c.aprovechamiento or 0.0) for c in r.comprobaciones}


def test_equivale_a_un_momento_en_el_terreno():
    """N con excentricidad e es, para el terreno, N centrado con M = N·e."""
    a = comprobar(zap(exc_x=.3, exc_y=-.2))
    b = comprobar(zap(acciones=[Accion(nombre="G", tipo="G", origen="peso", N=300, My=90, Mx=-60),
                                Accion(nombre="Q", tipo="Q", categoria="residencial", N=100, My=30, Mx=-20)]))
    for k in ("excentricidad", "hundimiento", "asiento"):
        assert a[k].aprovechamiento == pytest.approx(b[k].aprovechamiento, rel=1e-9)


def test_simetrias():
    # El mismo pilar a uno u otro lado, y girando la planta 90°
    a, b = comprobar(zap(exc_x=.6)), comprobar(zap(exc_x=-.6))
    for k, (e, u) in valores(a).items():
        assert valores(b)[k] == (e, pytest.approx(u, rel=1e-6))
    c = comprobar(zap(Lx=2.4, Ly=2, pilar_x=.4, pilar_y=.3, exc_y=.6))
    for k in ("vuelco", "excentricidad", "hundimiento"):
        assert c[k].aprovechamiento == pytest.approx(a[k].aprovechamiento, rel=1e-6)
    assert c["flexion_y"].Ed == pytest.approx(a["flexion_x"].Ed, rel=1e-6)


def test_medianeria_a_mano():
    """Pilar en el borde -X, con momento del pilar que la equilibra en parte."""
    z = zap(exc_x=-.85, acciones=[Accion(nombre="G", tipo="G", N=300, My=200)])
    r, W = comprobar(z), peso(zap())
    assert r["vuelco"].aprovechamiento == pytest.approx(1.1 * 200 / (.9 * (300 * 1.85 + W)), rel=1e-9)
    # Vuelo de 1,70 m hacia +X, sección a 0,15·c dentro de la cara, presión trapecial
    M = 0.0
    for f in (1.35, .8):
        V, m = f * (300 + W), f * (200 - 300 * .85)
        x = np.linspace(-.85 + .35 * .3, 1, 20001)
        p = V / 4.8 + 12 * m * x / (2 ** 3 * 2.4) - f * W / 4.8
        g = p * 2.4 * (x - x[0])
        M = max(M, float(((g[1:] + g[:-1]) / 2 * np.diff(x)).sum()))
    assert r["flexion_x"].Ed == pytest.approx(M, rel=1e-4)


def test_punzonamiento_de_borde_en_equilibrio():
    """Perímetro abierto al borde, con el momento respecto a su centro integrado aparte. Si cumple, queda INCOMPLETO."""
    z = zap(Lx=3, Ly=6, exc_x=-1.35, acciones=[Accion(nombre="G", tipo="G", N=300, My=405)])
    r = comprobar(z)
    c = r["punzonamiento"]
    a = float(c.detalle.split("perímetro a ")[1].split(" m")[0].replace(",", "."))
    d = .6 - .05 - (r.armados[0].diametro + r.armados[1].diametro / 2 + r.armados[0].diametro / 2) / 2000
    assert "de borde" in c.detalle and a <= 2 * d + .01
    # Los dos lados paralelos a X miden 0,30 m; el frontal, 0,40; y dos cuartos de círculo
    u = 2 * .3 + .4 + math.pi * a
    t = (np.arange(4000) + .5) / 4000 * math.pi / 2
    xg = (2 * .3 * .15 + .4 * (.3 + a) + 2 * float((.3 + a * np.cos(t)).mean()) * a * math.pi / 2) / u
    W = 2 * float(np.abs(np.linspace(0, .3, 4001) - xg).mean()) * .3 + .4 * abs(.3 + a - xg) + 2 * float(np.abs(.3 + a * np.cos(t) - xg).mean()) * a * math.pi / 2
    p = 1.35 * 300 / 18                                      # presión neta uniforme: el momento centra la carga
    A = .3 * (.4 + 2 * a) + .4 * a + math.pi * a * a / 2
    x, y = np.meshgrid((np.arange(1500) + .5) / 1000, (np.arange(3000) + .5) / 1000 - 1.5)
    dentro = np.hypot(np.maximum(x - .3, 0), np.maximum(np.abs(y) - .2, 0)) <= a
    Mg = 1.35 * 405 + 405 * (.15 - xg) - p * float((x[dentro] - xg).sum()) * 1e-6
    V = 405 - p * A
    from foundationcalc.design.punching_shear import _k_tabla_6_1
    assert c.Ed == pytest.approx(max(V + u * _k_tabla_6_1(.3 / .4) * abs(Mg) / W, 1.4 * V) / (u * d), rel=0.04)
    if c.aprovechamiento <= 1:
        assert r["punzonamiento_borde"].estado.value == "NO COMPROBADO" and r.estado != "CUMPLE"


def test_dimensionar_conserva_la_distancia_al_borde():
    r = dimensionar(zap(Lx=2, Ly=2, pilar_x=.3, pilar_y=.3, exc_x=-.85, acciones=[Accion(nombre="G", tipo="G", N=150)]), relacion=.6)
    z = r.zapata
    assert z.exc_x < 0 and z.Lx / 2 + z.exc_x == pytest.approx(.15)
    assert all(c.estado.value != "NO CUMPLE" for c in r.comprobaciones)
    assert memoria_pdf(r)[:4] == b"%PDF"


def test_el_pilar_no_se_sale():
    with pytest.raises(ValidationError, match="se sale"):
        zap(exc_x=.9)
