"""Armadura de punzonamiento en losas, EN 1992-1-1 §6.4.5."""
import math

import pytest

from foundationcalc.losas import Apoyo, CargaApoyo, Estrato, Hipotesis, Losa, comprobar_losa, memoria_losa_pdf
from foundationcalc.losas.armadura import dimensionar, necesaria, resistencia


def test_pilar_interior_publicado():
    """Forjado de 300 mm, pilar de 400: ejemplo 3.4.10 de «Worked Examples to Eurocode 2», en las diapositivas 10 a 13 de
    https://www.slideshare.net/slideshow/lecture5slabsandflatslabsphgnrev1315oct16pdf/253221043
    Publicado: vEd = 1,17, vRd,c = 0,61 MPa, uout = 9085 mm a 1191 mm del pilar, Asw ≥ 1263 mm² con sr = 175 mm."""
    d, vc = .25, 610.0
    u1 = 1.6 + 4 * math.pi * d
    v = 1.15 * 1204.8 / (u1 * d)
    assert v == pytest.approx(1170, rel=0.005)
    Asw = necesaria(v, 2 * d, u1, d, vc, .175, 500 / 1.15)
    assert Asw == pytest.approx(1263, rel=0.005)
    assert resistencia(2 * d, u1, d, vc, Asw, .175, 500 / 1.15, 2.0) == pytest.approx(v)
    ref, _ = dimensionar([(2 * d, u1, v)], d, vc, 30, 500, 500 / 1.15, 2.0, lambda r: 1.6 + 2 * math.pi * r, 5)
    assert ref.r_out == pytest.approx(1.191, abs=0.011)
    # La fuente pone 16Ø10, que dan 1256 mm²: le faltan 7. Aquí la fila cubre lo necesario
    assert ref.Asw >= ref.Asw_nec == pytest.approx(1263 * ref.sr / .175, rel=0.005)
    assert ref.s1 <= .5 * d and ref.sr <= .75 * d and ref.r_out - 1.5 * d <= ref.ultima
    # Con el límite de la enmienda A1, kmax = 1,5, ese pilar pide más canto
    assert dimensionar([(2 * d, u1, v)], d, vc, 30, 500, 500 / 1.15, 1.5, lambda r: 1.6 + 2 * math.pi * r, 5)[0] is None


def losa(N, **k):
    return Losa(**{**dict(Lx=8, Ly=8, h=.5, D=1.5, malla=.4, ks=3e4, variacion_ks=1, apoyos=[Apoyo(nombre="P", x=4, y=4, bx=.4, by=.4)],
                          hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="P", N=N)])],
                          estratos=[Estrato(espesor=30, gamma=19, phi=36, E=80)], armadura_punzonamiento=True), **k})


def test_losa_con_y_sin_cercos():
    sin, con = (comprobar_losa(losa(1800, armadura_punzonamiento=x)) for x in (False, True))
    u = sin["punzonamiento"].aprovechamiento
    assert 1 < u < 1.5 and any("armadura_punzonamiento" in a for a in sin.avisos) and not sin.cercos
    p, (c,) = con["punzonamiento"], con.cercos
    assert p.aprovechamiento <= 1 and c.texto in p.detalle
    d = .5 - .05 - .02
    assert .3 * d <= c.s1 <= .5 * d and c.sr <= .75 * d and c.Asw >= c.Asw_nec
    assert c.s1 + (c.filas - 1) * c.sr >= c.r_out - 1.5 * d - 1e-6
    # Ramas a no más de 1,5d dentro de 2d
    assert (1.6 + 2 * math.pi * c.s1) / c.ramas <= 1.5 * d
    assert memoria_losa_pdf(con)[:4] == b"%PDF"


def test_no_arregla_lo_que_pide_canto():
    r = comprobar_losa(losa(3600))
    assert r["punzonamiento"].estado.value == "NO CUMPLE" and not r.cercos
    assert any("hace falta más canto" in a for a in r.avisos)


def test_en_borde_no_se_arma():
    r = comprobar_losa(losa(2000, apoyos=[Apoyo(nombre="P", x=.4, y=4, bx=.4, by=.4)]))
    assert not r.cercos
