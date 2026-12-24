"""Situación sísmica de zapatas, EN 1998-5.

El Anexo F se contrasta con las cargas de agotamiento a compresión centrada de A. Sereno, «Seismic design of shallow foundations: bearing
capacity of soil» (Instituto Superior Técnico, 2016), Tabla 7: B = 1 m, γ = 20 kN/m³, φ' = 25° o cu = 50 kPa, S = 1, sin minorar.
"""
import math

import pytest
from pydantic import ValidationError

from foundationcalc.zapatas import Accion, AccionSismica, Estrato, Sismo, TaludFrontal, Zapata, comprobar, dimensionar, memoria_pdf
from foundationcalc.zapatas.sismo import F_cohesivo, F_granular, anejo_F, combinaciones, inercia
from foundationcalc.zapatas.talud import Seccion, buscar, carga, estabilidad_global


def zap(e=None, sismo=None, **k):
    return Zapata(**{**dict(Lx=2.4, Ly=2.4, h=.6, D=1.2, pilar_x=.4, pilar_y=.4, estratos=[Estrato(espesor=30, gamma=19, phi=34, phi_cv=30, E=60, **(e or {}))],
                            acciones=[Accion(nombre="G", tipo="G", N=600), Accion(nombre="Q", tipo="Q", categoria="residencial", N=200)],
                            sismo=Sismo(**{**dict(ag=.2, S=1.2, terreno="arena_media_densa", acciones=[AccionSismica(nombre="Ex", My=60, Vx=50)]), **(sismo or {})})), **k})


@pytest.mark.parametrize("ag, arena, arcilla", [(.1, 78.2, 256), (.2, 65.9, 254.6), (.3, 52.6, 253)])
def test_carga_centrada_publicada(ag, arena, arcilla):
    phi = math.radians(25)
    Nq = math.exp(math.pi * math.tan(phi)) * math.tan(math.pi / 4 + phi / 2) ** 2
    Nmax = .5 * 20 * (1 - .5 * ag) * 2 * (Nq - 1) * math.tan(phi)
    assert Nmax * inercia("granular", F_granular(ag, 1, 25)) == pytest.approx(arena, abs=.15)
    assert (math.pi + 2) * 50 * inercia("cohesivo", F_cohesivo(ag, 1, 20, 1, 50)) == pytest.approx(arcilla, abs=.15)


def test_superficie_en_casos_conocidos():
    """Sin sismo ni momento, una arcilla resbala con V = cu·B; sin V, el momento máximo está cerca del de Meyerhof, N(1 - N)/2."""
    assert anejo_F("cohesivo", .5, 1 / (math.pi + 2), 0, 0) == pytest.approx(1, abs=.01)
    M = next(m / 1e4 for m in range(1, 5000) if anejo_F("cohesivo", .5, 0, m / 1e4, 0) > 1)
    assert .125 <= M < .125 * 1.12
    assert anejo_F("granular", .5, 0, 0, 0) == 0 and anejo_F("granular", 1, 0, 0, 0) == math.inf


def test_anejo_F_a_mano():
    """Arcilla con N, V y M: la inercia del terreno no puede aliviar la comprobación."""
    z = zap(sismo=dict(terreno="arcilla_sensible"), estratos=[Estrato(espesor=30, gamma=19, cu=80, E=20)])
    W = 2.4 ** 2 * .6 * 25 + (2.4 ** 2 - .16) * .6 * 18
    g = 1.15 / ((math.pi + 2) * 80 / 1.4 * 2.4) / 2.4
    F = 19 * .24 * 2.4 / (80 / 1.4)
    u = max(anejo_F("cohesivo", g * (n + W), g * 50, g * 90 / 2.4, f) for n in (600, 660) for f in (0, F))
    assert comprobar(z)["sismo_anejo_F"].aprovechamiento == pytest.approx(u)


def test_combinaciones():
    cs = combinaciones(zap(sismo=dict(sobrerresistencia=1.2)))
    assert {(c.N, c.My, c.Vx, c.g_peso) for c in cs} == {(n, s * 72, s * 60, 1.0) for n in (600, 660) for s in (1, -1)}
    z = zap(sismo=dict(acciones=[], combinaciones=[AccionSismica(nombre="S1", N=650, My=80, Vx=40)]))
    assert [c[1:] for c in combinaciones(z)] == [(650, 0, 80, 40, 0, 1.0)]


def test_deslizamiento_y_excentricidad_a_mano():
    r = comprobar(zap())
    W = 2.4 ** 2 * .6 * 25 + (2.4 ** 2 - .16) * .6 * 18
    V = 600 + W
    c = r["sismo_deslizamiento"]
    assert (c.Ed, c.Rd) == (50, pytest.approx(V * math.tan(math.radians(30)) / 1.25))
    assert r["sismo_excentricidad"].Ed == pytest.approx((60 + 50 * .6) / V)


def test_hundimiento_a_mano():
    """Anexo D con φ' minorado y reducción por inercia; arcilla con cu/1,4."""
    r = comprobar(zap(sismo=dict(acciones=[AccionSismica(nombre="Ez", N=1e-9)])))
    fd = math.atan(math.tan(math.radians(34)) / 1.25)
    Nq = math.exp(math.pi * math.tan(fd)) * math.tan(math.pi / 4 + fd / 2) ** 2
    q = 1.2 * 19 * Nq * (1 + math.sin(fd)) + .5 * 19 * 2.4 * 2 * (Nq - 1) * math.tan(fd) * .7
    assert r["sismo_hundimiento"].Rd == pytest.approx(q * 2.4 ** 2 * (1 - .96 * .2 / math.tan(fd)) ** .39, rel=1e-6)
    z = zap(sismo=dict(terreno="arcilla_no_sensible", acciones=[AccionSismica(nombre="Ez", N=1e-9)]), estratos=[Estrato(espesor=30, gamma=19, cu=80, E=20)])
    F = 19 * .24 * 2.4 / (80 / 1.4)
    assert comprobar(z)["sismo_hundimiento"].Rd == pytest.approx(((math.pi + 2) * 80 / 1.4 * 1.2 + 22.8) * 2.4 ** 2 * (1 - .21 * F ** 1.22), rel=1e-6)


def test_el_hormigon_se_arma_con_el_sismo():
    con, sin = comprobar(zap(sismo=dict(acciones=[AccionSismica(nombre="Ex", My=350, Vx=60)]))), comprobar(zap(sismo=None).model_copy(update=dict(sismo=None)))
    assert con["flexion_x"].Ed > sin["flexion_x"].Ed and "Ex" in con["flexion_x"].combinacion
    assert not any(c.clave.startswith("sismo") for c in sin.comprobaciones)


def test_lo_que_falta_no_se_da_por_bueno():
    assert comprobar(zap(sismo=dict(terreno=None)))["sismo_anejo_F"].estado.value == "NO COMPROBADO"
    agua = dict(nivel_freatico=2.0)
    r = comprobar(zap(dict(gamma_sat=20), **agua))
    assert r["sismo_licuefaccion"].estado.value == "NO COMPROBADO" and r.estado != "CUMPLE"
    r = comprobar(zap(dict(gamma_sat=20), dict(licuefaccion_descartada=True), **agua))
    assert not any(c.clave == "sismo_licuefaccion" for c in r.comprobaciones)
    r = comprobar(zap(talud_frontal=TaludFrontal(beta=15)))
    assert r["sismo_talud"].estado.value == "NO COMPROBADO"


def test_talud_con_sismo_sin_carga():
    """Talud sin cohesión: F = (tan φ/γφ)·(1 + kv - kh·tan β)/((1 + kv)·tan β + kh), con kh = 0,5·ag·S y el kv peor."""
    z = zap(talud_frontal=TaludFrontal(beta=20, altura=12, berma=30))
    c = estabilidad_global(z, 10.0, True, combinaciones(z))[0]
    kh, tb, kv = .12, math.tan(math.radians(20)), -.06
    assert c.F == pytest.approx(math.tan(math.radians(34)) / 1.25 * (1 + kv - kh * tb) / ((1 + kv) * tb + kh), rel=.03)


def test_talud_con_sismo_es_el_equilibrio_del_circulo():
    """Bishop por rebanadas escrito aparte: carga sísmica, inercia del terreno, y horizontal de la estructura y de la zapata."""
    z = zap(talud_frontal=TaludFrontal(beta=20, altura=4, berma=1, lado="+x"), estratos=[Estrato(espesor=30, gamma=19, phi=34, c=5, E=60)])
    comb, W = combinaciones(z)[0], 150.0
    s = Seccion(z, "+x")
    s.kh, s.kv, s.g_phi, s.g_cu = .12, -.06, 1.25, 1.4
    q = carga(z, comb, "+x", W)
    q = q._replace(H=q.H + .12 * W / 2.4)
    r = buscar(s, q, False)
    b, motor, filas = (r.x_entrada - r.x_salida) / 8000, 0.0, []
    for i in range(8000):
        x = r.x_salida + (i + .5) * b
        y = r.yc - math.sqrt(r.R ** 2 - (x - r.xc) ** 2)
        techo = -1.2 if 0 <= x <= 2.4 else -min(max(-x - 1, 0) * math.tan(math.radians(20)), 4)
        g = 19 * max(techo - y, 0) * b
        w = .94 * g + (q.p * b if q.x0 <= x <= q.x1 else 0)
        sen, nulo = (x - r.xc) / r.R, 0 <= x <= 2.4 and y > -1.2
        motor += w * sen + .12 * g * (r.yc - (techo + y) / 2) / r.R
        filas.append((sen, w, 0 if nulo else math.tan(math.radians(34)) / 1.25, 0 if nulo else 5 * b / 1.25))
    if r.x_entrada > 1e-6:
        motor += q.H * (r.yc + 1.2) / r.R
    F = 1.0
    for _ in range(60):
        F = sum((c + w * t) / (math.sqrt(1 - e * e) + e * t / F) for e, w, t, c in filas) / motor
    assert r.x_entrada > 2.4 and r.F == pytest.approx(F, rel=2e-3)


def test_dimensionar_y_memoria():
    r = dimensionar(zap(sismo=dict(acciones=[AccionSismica(nombre="Ex", My=250, Vx=90)])))
    assert not [c for c in r.comprobaciones if c.estado.value == "NO CUMPLE"] and memoria_pdf(r)[:4] == b"%PDF"
    assert Zapata.model_validate_json(r.zapata.model_dump_json()) == r.zapata


def test_datos_incoherentes():
    with pytest.raises(ValidationError, match="una de las dos"):
        Sismo(ag=.1, S=1)


def test_pagina_web():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string("from foundationcalc.dashboard.zapata_page import pagina\npagina()", default_timeout=60).run()
    next(c for c in at.checkbox if c.label.startswith("Comprobar la situación")).check().run()
    next(b for b in at.button if b.label == "Dimensionar").click().run()
    assert not at.exception and "INCOMPLETO" in at.warning[0].value          # falta el tipo de terreno
