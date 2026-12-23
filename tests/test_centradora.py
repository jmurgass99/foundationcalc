"""Viga centradora. Casos publicados:

- C. Colina, exámenes resueltos de Cimentaciones de 2008 y 2010 (carloscolina.wordpress.com): reacción de la zapata de medianería.
- Structville, «Design of Strap Footing» (structville.com/2021/04/design-of-strap-footing-cantilever-footing.html). Su reacción usa e = 0,70 m
  y sus esfuerzos ponen el pilar en el borde (e = 0,85 m): no son coherentes, y aquí se contrasta cada parte por separado.
- Structures Centre, «Designing a Strap Foundation: worked example» (structurescentre.com/designing-a-strap-foundation-worked-example/).
  Reparte con presión uniforme, no por equilibrio: se contrastan el diagrama y el armado con su reacción.
"""
import numpy as np
import pytest
from pydantic import ValidationError

from foundationcalc.zapatas import Accion, Centradora, Coeficientes, Estrato, Zapata, memoria_centradora_pdf
from foundationcalc.zapatas.centradora import CercosViga, Hipotesis, _Modelo, _Seccion, comprobar, dimensionar, rigideces

T = [Estrato(espesor=30, gamma=19, phi=34, E=40)]


def cargas(G, Q=0.0, **k):
    return [Accion(nombre="G", tipo="G", N=G, **k)] + ([Accion(nombre="Q", tipo="Q", categoria="residencial", N=Q)] if Q else [])


def caso(m=None, i=None, **k):
    a = dict(nombre="M", Lx=1.8, Ly=2.6, h=.6, D=1.2, pilar_x=.3, pilar_y=.4, exc_x=-.75, estratos=T, acciones=cargas(500, 200))
    b = dict(nombre="I", Lx=2.4, Ly=2.4, h=.6, D=1.2, pilar_x=.4, pilar_y=.4, estratos=T, acciones=cargas(900, 400))
    return Centradora(**{**dict(medianera=Zapata(**{**a, **(m or {})}), interior=Zapata(**{**b, **(i or {})}), L=5, b=.5, h=.8), **k})


def ligera(m, i, **k):
    """Hormigón y relleno sin peso, como en los ejemplos."""
    z = dict(gamma_hormigon=1e-9, gamma_relleno=0)
    return caso({**m, **z}, {**i, **z}, **k)


@pytest.mark.parametrize("luz, propio, R1", [(3.5, 1 / 6, 4 / 3), (5.5, 1 / 10, 6 / 5)])
def test_reaccion_colina(luz, propio, R1):
    """Zapata A×2A y pilar puntual en el borde. Su R1 lleva el peso de la zapata; la nuestra, no."""
    A = 2.0
    c = ligera(dict(Lx=A, Ly=2 * A, pilar_x=1e-6, pilar_y=.3, exc_x=-A / 2 + 1e-6, acciones=cargas(1000)),
               dict(acciones=cargas(1000)), L=luz * A)
    # En el examen, el eje de la zapata queda a A/2 del borde: brazo (luz - 1/2)·A
    assert _Modelo(c).rigida().R1[0] == pytest.approx((R1 - propio) * 1000, rel=1e-3)


def structville(e, N1, N2):
    return ligera(dict(Lx=2, Ly=1.85, h=.4, pilar_x=.3, pilar_y=.3, exc_x=-e, acciones=cargas(N1)),
                  dict(Lx=1.85, Ly=1.85, h=.4, pilar_x=.3, pilar_y=.3, acciones=cargas(N2)), L=4, b=.3, h=.6)


def test_structville():
    h = _Modelo(structville(.7, 450, 600)).rigida()
    assert (h.R1[0], h.R2[0]) == (pytest.approx(545.45, abs=.01), pytest.approx(504.55, abs=.01))
    m = _Modelo(structville(.85, 617, 822))
    q = 202.03 * 1.85
    M, V = m.diagramas(Hipotesis("", np.array([2 * q, 0]), np.zeros(2), np.array([1.85 * q, 0]), np.zeros(2)))
    en_vano = m.s < 2
    assert M[0][en_vano].min() == pytest.approx(-416.47, rel=2e-3) and m.s[M[0][en_vano].argmin()] == pytest.approx(1.5, abs=.01)
    assert -V[0][en_vano].min() == pytest.approx(560.9, rel=5e-3)
    # Cercos: 560,9 kN con d = 530 mm y cot θ = 2,437 piden 1,109 mm²/mm
    assert 560.9 / (.9 * .53 * 500 / 1.15 * 2.437) == pytest.approx(1.109, abs=.002)
    ce = CercosViga(diametro=10, separacion=250, ramas=4)
    assert ce.Asw_s == pytest.approx(1256, abs=1)
    # Con el pilar en el borde también en la reacción, el equilibrio da más de lo que imprime
    assert m.rigida().R1[0] == pytest.approx(617 * 4 / 3.15)


def test_structures_centre():
    c = ligera(dict(Lx=3, Ly=2, pilar_x=.3, pilar_y=.3, exc_x=-1.35, fck=25, fyk=460, acciones=cargas(1200), coeficientes=Coeficientes(alpha_cc=.85)),
               dict(Lx=2.45, Ly=2.45, pilar_x=.35, pilar_y=.35, fck=25, fyk=460, acciones=cargas(2115), coeficientes=Coeficientes(alpha_cc=.85)), L=6, b=.35, h=1.2)
    m = _Modelo(c)
    q = 276.2
    M, V = m.diagramas(Hipotesis("", np.array([6 * q, 0]), np.zeros(2), np.array([2.45 ** 2 * q, 0]), np.zeros(2)))
    en_vano = m.s < 4
    assert -M[0][en_vano].min() == pytest.approx(1123, rel=2e-3)
    assert m.s[M[0][en_vano].argmin()] + .15 == pytest.approx(2.17, abs=.01)
    assert np.interp(3, m.s, V[0]) == pytest.approx(457.2, rel=1e-3)
    assert _Seccion(c).necesaria(1123, 1.1025) == pytest.approx(2860, rel=.02)


def test_equilibrio_con_todo():
    """Pesos, momentos, cortantes y pilar interior descentrado: los diagramas se cierran en el extremo."""
    c = caso(dict(acciones=cargas(500, 200, My=40, Vx=-30)), dict(exc_x=.2, acciones=cargas(900, 400, My=-60, Vx=25)))
    m = _Modelo(c)
    W = m.W.sum()
    for h in (m.rigida(), m.elastica(1), m.elastica(2)):
        M, V = m.diagramas(h)
        assert np.abs(M[:, -1]).max() < 1e-8 and np.abs(V[:, -1]).max() < 1e-8
        assert (h.R1 + h.R2).sum() == pytest.approx(500 + 200 + 900 + 400 + W)
    # A mano, la acción G respecto al centro de la zapata interior
    R1 = (500 * 4.8 - 900 * .2 - (40 - 30 * .8) - (-60 + 25 * .8)) / (4.8 - .75)
    assert m.rigida().R1[0] == pytest.approx(R1)


def test_peso_de_la_viga():
    m = _Modelo(caso())
    vano = 5 - 1.2 - 1.65
    assert m.W[1, -1] == pytest.approx(.5 * (.8 * 25 + .4 * 18) * vano)
    assert m.W[0, -1] == pytest.approx(.5 * .2 * 25 * 1.8 + (.5 * 1.8 - .3 * .4) * .4 * 18)


def test_elastica_en_los_limites():
    # Terreno rígido: la zapata no gira y queda con el momento entero, como si no hubiera viga
    c = ligera({}, {})
    h = _Modelo(c).elastica(1e7)
    assert (h.R1[0], h.M1[0]) == (pytest.approx(500, rel=1e-4), pytest.approx(-500 * .75, rel=1e-4))
    # Terreno muy blando: sólido rígido sobre dos apoyos con sus giros
    m = _Modelo(c)
    k1, g1 = rigideces(c.medianera, "x", 40e-7)
    k2, g2 = rigideces(c.interior, "x", 40e-7)
    A = np.array([[k1 + k2, k1 * .75 + k2 * 5], [k1 * .75 + k2 * 5, k1 * .75 ** 2 + k2 * 25 + g1 + g2]])
    w, t = np.linalg.solve(A, [1400, 4500])
    h = m.elastica(1e-7)
    assert (h.R1[0], h.M1[0]) == (pytest.approx(k1 * (w + .75 * t), rel=1e-4), pytest.approx(g1 * t, rel=1e-4))


def test_rigideces_frente_al_circulo():
    """Cuadrado de 2×2 m frente al disco de igual área e inercia: 4GR/(1-ν) y 8GR³/3(1-ν)."""
    z = Zapata(Lx=2, Ly=2, h=.6, D=1, pilar_x=.3, pilar_y=.3, estratos=T, acciones=cargas(1))
    G = 1e3 / 2.6
    k, g = rigideces(z, "x", 1.0)
    assert k == pytest.approx(4 * G * (4 / np.pi) ** .5 / .7, rel=.05)
    assert g == pytest.approx(8 * G * (16 / (3 * np.pi)) ** .75 / 2.1, rel=.03)
    larga = z.model_copy(update=dict(Ly=4))
    assert rigideces(larga, "y", 1)[1] > rigideces(larga, "x", 1)[1] > g


def test_giro_y_simetria():
    """La misma viga hacia -X y girada según Y."""
    a = comprobar(caso(dict(acciones=cargas(500, 200, My=30, Vx=10))))
    b = comprobar(caso(dict(exc_x=.75, acciones=cargas(500, 200, My=-30, Vx=-10))))
    g = comprobar(caso(dict(Lx=2.6, Ly=1.8, pilar_x=.4, pilar_y=.3, exc_x=0, exc_y=-.75, acciones=cargas(500, 200, Mx=30, Vy=10)), eje="y"))
    for x, y, z in zip(a.comprobaciones, b.comprobaciones, g.comprobaciones):
        assert x.aprovechamiento == pytest.approx(y.aprovechamiento, rel=1e-9) == pytest.approx(z.aprovechamiento, rel=1e-9)
    for x, y in zip(a.medianera.comprobaciones, b.medianera.comprobaciones):
        assert x.aprovechamiento == pytest.approx(y.aprovechamiento, rel=1e-6)


def test_zapata_equivalente():
    """La zapata de medianería recibe R1 centrada y vuela desde la cara de la viga."""
    r = comprobar(caso(), con_global=False)
    m = _Modelo(caso())
    z = m.equivalente(m.rigida(), 1)
    assert z.viga == "x" and z.pilar_y == .5 and sum(a.N for a in z.acciones) == pytest.approx(m.rigida().R1.sum())
    claves = {c.clave for c in r.medianera.comprobaciones}
    assert "cortante_y" in claves and "punzonamiento" not in claves
    q = 1.35 * (m.rigida().R1[0] + m.rigida().R1[2]) + 1.5 * m.rigida().R1[1]
    from foundationcalc.zapatas.calculo import comprobar as sola
    assert sola(z)["flexion_y"].Ed == pytest.approx(q / 2.6 * (1.3 - .35 * .5) ** 2 / 2, rel=1e-3)


def test_levantamiento():
    r = comprobar(caso(dict(acciones=cargas(1500)), dict(acciones=cargas(50)), L=3.6))
    c = next(q for q in r.comprobaciones if q.clave == "levantamiento")
    assert c.Ed == pytest.approx(1.1 * 1500 * .75 / 2.85) and c.estado.value == "NO CUMPLE" and r.estado == "NO CUMPLE"


def test_sin_modulo_queda_incompleto():
    t = [Estrato(espesor=30, gamma=19, phi=34)]
    r = comprobar(caso(dict(estratos=t), dict(estratos=t)))
    assert next(q for q in r.comprobaciones if q.clave == "viga_rigidez").estado.value == "NO COMPROBADO" and r.estado != "CUMPLE"


def test_dimensionar_y_memoria():
    r = dimensionar(caso(dict(Ly=1.8), dict(Lx=1.6, Ly=1.6), b=.4, h=.6))
    c = r.datos
    assert r.estado == "CUMPLE" and c.lado(c.medianera) / 2 - c.e == pytest.approx(.15)
    assert memoria_centradora_pdf(r)[:4] == b"%PDF"
    assert Centradora.model_validate_json(c.model_dump_json()) == c


@pytest.mark.parametrize("k, texto", [
    (dict(m=dict(exc_x=0)), "descentrado"), (dict(L=2.5), "solapan"), (dict(b=.3), "ancha"), (dict(h=.5), "canto"),
    (dict(i=dict(acciones=[Accion(nombre="G", tipo="Q", categoria="viento", N=1), Accion(nombre="P", tipo="G", N=9)])), "mismo tipo")])
def test_datos_incoherentes(k, texto):
    with pytest.raises(ValidationError, match=texto):
        caso(**k)


def test_pagina_web():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string("from foundationcalc.dashboard.centradora_page import pagina\npagina()", default_timeout=60).run()
    assert not at.exception
    next(b for b in at.button if b.label == "Dimensionar").click().run()
    assert not at.exception and "CUMPLE" in at.success[0].value
