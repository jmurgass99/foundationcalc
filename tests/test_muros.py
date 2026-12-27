"""Muro completo: estado, armado, estabilidad global y asiento contra cálculos independientes."""
import math

import numpy as np
import pytest
from pydantic import ValidationError

from foundationcalc.muros import Armado, CoeficientesMuro, Estado, Estrato, Muro, comprobar_muro, memoria_muro_pdf
from foundationcalc.muros.terreno import asientos, estabilidad_global


def muro(**k):
    d = dict(H=5.0, e_coronacion=0.30, e_base=0.50, puntera=1.2, talon=3.2, canto=0.60, tierras_puntera=0.40, sobrecarga=10.0,
             relleno=Estrato(nombre="Relleno", espesor=10, gamma=19, gamma_sat=21, phi=30), tipo_relleno="granular",
             estratos=[Estrato(nombre="Grava", espesor=20, gamma=20, gamma_sat=21, phi=36, E=60)])
    return Muro(**(d | k))


def test_muro_completo_cumple():
    r = comprobar_muro(muro())
    assert r.estado == "CUMPLE"
    assert {"vuelco", "hundimiento", "deslizamiento", "global", "asiento", "giro", "flexion_alzado",
            "flexion_superior", "flexion_inferior", "cortante_alzado"} <= {c.clave for c in r.comprobaciones}


@pytest.mark.parametrize("estrato,claves", [
    (dict(phi=36.0), {"asiento", "giro"}),
    (dict(E=60.0), {"hundimiento", "deslizamiento", "global", "hundimiento_cte", "deslizamiento_cte"}),
])
def test_si_falta_un_dato_no_se_da_por_bueno(estrato, claves):
    r = comprobar_muro(muro(estratos=[Estrato(nombre="Grava", espesor=20, gamma=20, **estrato)]))
    assert {c.clave for c in r.comprobaciones if c.estado is Estado.NO_COMPROBADO} == claves
    assert r.estado == "INCOMPLETO"


def test_el_motor_antiguo_nunca_dice_cumple():
    from foundationcalc.muros.calculo import _Disenador
    ok, mal = (_Disenador(m, m.estratos[0], True).check() for m in (muro(), muro(sobrecarga=300.0)))
    assert ok.all_ok and ok.estado == "INCOMPLETO"
    assert mal.estado == "NO CUMPLE"


@pytest.mark.parametrize("mal", [
    dict(agua_trasdos=2.0, agua_delante=2.5), dict(talud=30.0), dict(agua_trasdos=9.0), dict(e_coronacion=0.6),
    dict(agua_trasdos=1.0, freatico_bajo_base=1.0), dict(altura=3.0),
    dict(agua_trasdos=1.0, estratos=[Estrato(espesor=5, gamma=20, phi=30)]),
])
def test_datos_incoherentes(mal):
    with pytest.raises(ValidationError):
        muro(**mal)


# ------------------------------------------------------------------ hormigón
def test_alzado_a_mano():
    """M y V de cálculo en el arranque; MRd por equilibrio de la sección y VRd,c de §6.2.2, por metro."""
    r = comprobar_muro(muro(armado_alzado=Armado(diametro=20, separacion=150)))
    Ka = 1 / 3
    M = 1.35 * Ka * 19 * 5 ** 3 / 6 + 1.5 * Ka * 10 * 5 ** 2 / 2
    V = 1.35 * Ka * 19 * 5 ** 2 / 2 + 1.5 * Ka * 10 * 5
    d = 500 - 40 - 12 - 10                                       # mm: recubrimiento, barra horizontal y medio diámetro
    As = math.pi * 100 * 1000 / 150
    T = As * 500 / 1.15
    MRd = T * (d - T / (2 * 1000 * 25 / 1.5)) / 1e6
    k = 1 + math.sqrt(200 / d)
    VRd = 0.12 * k * (100 * As / (1000 * d) * 25) ** (1 / 3) * d
    f, c = r["flexion_alzado"], r["cortante_alzado"]
    assert (f.Ed, f.Rd) == (pytest.approx(M, rel=1e-9), pytest.approx(MRd, rel=0.02))
    assert f.Rd <= MRd                                           # brazo limitado a 0,95·d
    assert (c.Ed, c.Rd) == (pytest.approx(V, rel=1e-9), pytest.approx(VRd, rel=1e-6))
    # Fisuración: tensión en la combinación cuasipermanente (ψ2 = 0,7)
    Mcp = Ka * 19 * 5 ** 3 / 6 + 0.7 * Ka * 10 * 5 ** 2 / 2
    assert r["fisuracion_alzado"].Ed == pytest.approx(Mcp * 1e6 / (0.9 * d * As), rel=1e-9)


@pytest.mark.parametrize("fav", [0.8, 1.0])
def test_talon_a_mano(fav):
    """Talón con pesos favorables y sin sobrecarga encima: cargas menos reacción, integradas aparte.
    El 0,80 es del CTE DB SE, Tabla 4.1; el 1,00, de EN 1990."""
    r = comprobar_muro(muro(coeficientes=CoeficientesMuro(gamma_G_fav_hormigon=fav)))
    assert r["hundimiento"].Ed == comprobar_muro(muro())["hundimiento"].Ed          # el terreno no cambia
    H = 1.35 * 19 / 3 * 5.6 ** 2 / 2 + 1.5 * 10 / 3 * 5.6
    Mv = 1.35 * 19 / 3 * 5.6 ** 3 / 6 + 1.5 * 10 / 3 * 5.6 ** 2 / 2
    B, peor = 4.9, 0.0
    for g in (fav, 1.35):
        for q in (0.0, 15.0):
            w = [(g * B * 0.6 * 25, B / 2), (g * 0.3 * 5 * 25, 1.55), (g * 0.1 * 5 * 25, 1.2 + 0.4 / 3), (g * 1.2 * 0.4 * 20, 0.6), ((g * 95 + q) * 3.2, 3.3)]
            V = sum(p for p, _ in w)
            e = B / 2 - (sum(p * x for p, x in w) - Mv) / V
            assert abs(e) < B / 6
            x = np.linspace(1.7, B, 20001)
            f = (g * (15 + 95) + q - V / B * (1 + 12 * e * (B / 2 - x) / B ** 2)) * (x - 1.7)
            peor = max(peor, float(((f[1:] + f[:-1]) / 2 * np.diff(x)).sum()))
    assert H > 0
    assert r["flexion_superior"].Ed == pytest.approx(peor, rel=1e-4)


def test_armado_insuficiente_no_cumple():
    r = comprobar_muro(muro(armado_alzado=Armado(diametro=12, separacion=250)))
    assert r["flexion_alzado"].estado is Estado.NO_CUMPLE and r.estado == "NO CUMPLE"


def test_el_armado_elegido_cumple_y_cubre_lo_necesario():
    r = comprobar_muro(muro(H=6.0, e_base=0.6, talon=4.0, agua_trasdos=2.0))
    assert all(a.As >= a.As_nec - 1e-6 for a in r.armados)
    assert all(c.estado is Estado.CUMPLE for c in r.comprobaciones if "_" in c.clave)


# --------------------------------------------------------- estabilidad global
def _bishop_a_mano(m, c, q, sin_drenaje=False, n=6000):
    """F del círculo ``c`` rebanada a rebanada, con pesos y resistencias escritos aparte para un estrato."""
    e, g = m.estratos[0], m.coeficientes.gamma_M_global
    b = (c.x_entrada - c.x_salida) / n
    alto = m.canto + m.H
    filas = []
    for i in range(n):
        x = c.x_salida + (i + 0.5) * b
        y = c.yc - math.sqrt(c.R ** 2 - (x - c.xc) ** 2)
        if x < 0:
            W = e.gamma * (m.D - y)
        elif x < m.puntera:
            W = 25 * m.canto + m.relleno.gamma * m.tierras_puntera - e.gamma * y
        elif x < m.puntera + m.e_base:
            W = 25 * (m.canto + m.H * (m.e_coronacion + m.e_base) / 2 / m.e_base) - e.gamma * y
        elif x < m.B:
            W = 25 * m.canto + m.relleno.gamma * m.H + q - e.gamma * y
        else:
            W = m.relleno.gamma * (alto - max(y, 0)) + q - e.gamma * min(y, 0)
        s = e if x < m.B or y < 0 else m.relleno
        if sin_drenaje and s is e:
            r = (e.cu / g, 0.0)
        else:
            r = (s.c / g, math.tan(math.radians(s.phi)) / g)
        filas.append((W * b, (x - c.xc) / c.R, *r))
    F = 1.0
    for _ in range(200):
        F = sum((co * b + W * t) / (math.sqrt(1 - s * s) + s * t / F) for W, s, co, t in filas) / sum(W * s for W, s, *_ in filas)
    return F


@pytest.mark.parametrize("cu", [None, 60.0])
def test_estabilidad_global_a_mano(cu):
    m = muro(estratos=[Estrato(espesor=20, gamma=20, phi=30, c=5, cu=cu)])
    c, sit = estabilidad_global(m)
    assert c.F == pytest.approx(_bishop_a_mano(m, c, 13.0, "sin drenaje" in sit), rel=0.002)
    # Ninguno de los círculos de una malla distinta, escrita aparte, baja del hallado
    from foundationcalc.analysis.global_stability import CirculoCritico
    for xc in (-1.0, 1.0, 2.5):
        for yc in (7.0, 10.0, 14.0):
            for extra in (0.2, 1.5):
                R = max(math.hypot(xc, yc), math.hypot(xc - m.B, yc)) + extra
                xe = xc + math.sqrt(R ** 2 - (5.6 - yc) ** 2)
                xs = xc - math.sqrt(R ** 2 - (m.D - yc) ** 2)
                F = _bishop_a_mano(m, CirculoCritico(1, xc, yc, R, xs, xe), 13.0, "sin drenaje" in sit, 400)
                assert F > c.F - 0.01


def test_estabilidad_global_empeora_con_agua_capa_blanda_y_coeficiente():
    F = estabilidad_global(muro())[0].F
    assert estabilidad_global(muro(agua_trasdos=3.0))[0].F < F
    blanda = [Estrato(espesor=1.0, gamma=20, phi=36), Estrato(espesor=5, gamma=18, cu=25.0), Estrato(espesor=20, gamma=20, phi=36)]
    assert estabilidad_global(muro(estratos=blanda))[0].F < 0.8 * F
    viaria = muro(coeficientes=CoeficientesMuro.espana("otras"))
    assert viaria.coeficientes.gamma_M_global == 1.50 and viaria.coeficientes.gamma_Rv == 1.85
    assert estabilidad_global(viaria)[0].F > F


# ------------------------------------------------------------------- asiento
def _semiespacio(presiones):
    """Muro alto sobre un semiespacio sin peso, para que la suma llegue muy abajo; E = 10 MPa."""
    m = muro(H=20, relleno_nuevo=False, sobrecarga=0.0, estratos=[Estrato(nombre="E", espesor=1e5, gamma=1e-9, phi=30, E=10)])
    return m, asientos(m, presiones)


def test_giro_de_faja_rigida():
    """θ = 16·M·(1 - ν²)/(π·E·B²), faja rígida con momento en el semiespacio (Muskhelishvili). Aquí ν = 0, del lado seguro.
    Medido con el asiento del terreno en los bordes, como antes, salía un 25 % menos."""
    n, p = 400, 100.0
    m, (s1, s2, _) = _semiespacio([p * (1 - 2 * (i + 0.5) / n) for i in range(n)])
    M = p * m.B ** 2 / 6
    assert (s1 - s2) / m.B == pytest.approx(16 * M / (math.pi * 10 * m.B ** 2), rel=3e-3)


def test_asiento_de_faja_rigida():
    """Flamant integrado hasta la profundidad Z ≫ B, con ln(a/2) como media del logaritmo bajo la faja rígida."""
    m, (s1, s2, Z) = _semiespacio([100.0] * 20)
    a = m.B / 2
    assert s1 == pytest.approx(2 * 100 * m.B / (math.pi * 10) * (math.log(2 * Z / a) - 0.5), rel=3e-3)
    assert s1 == pytest.approx(s2, rel=1e-9)


def test_asiento_con_capas_y_corte_por_integracion_numerica():
    """Presión uniforme sin relleno nuevo: Δσz sumando cargas lineales de Flamant, con el corte de 0,2·σ'v0."""
    m = muro(relleno_nuevo=False, sobrecarga=0.0)
    s1, _, z = asientos(m, [150.0] * 20)
    neta, n, dz, a = 150.0 - 20.0 * 1.0, 4000, 0.05 * m.B, m.B / 2
    xs, zs = (np.arange(n) + 0.5) * m.B / n - a, np.arange(0.5 * dz, z, dz)
    total = 0.0
    for t in np.sin((np.arange(200) + 0.5) / 200 * math.pi - math.pi / 2):          # densidad 1/√(a² - x²)
        total += sum(float((2 * neta * m.B / n * zz ** 3 / (math.pi * ((xs - a * t) ** 2 + zz ** 2) ** 2)).sum()) for zz in zs) * dz / 60.0
    assert s1 == pytest.approx(total / 200, rel=2e-3)
    assert comprobar_muro(muro())["asiento"].Ed > comprobar_muro(muro(relleno_nuevo=False))["asiento"].Ed


# --------------------------------------------------------- terreno por capas
def test_hundimiento_toma_el_peor_estrato_y_el_freatico():
    flojo = [Estrato(nombre="Grava", espesor=1.0, gamma=20, phi=36, E=60), Estrato(nombre="Limo", espesor=20, gamma=18, phi=26, E=15)]
    r = comprobar_muro(muro(estratos=flojo))
    assert "Limo" in r["hundimiento"].detalle
    seco, mojado = comprobar_muro(muro()), comprobar_muro(muro(freatico_bajo_base=0.0))
    assert mojado["hundimiento"].aprovechamiento > seco["hundimiento"].aprovechamiento


def test_resultante_fuera_de_la_base():
    r = comprobar_muro(muro(puntera=0.0, talon=0.6))
    assert r.estado == "NO CUMPLE" and r.armados == []


def test_memoria_pdf_y_json():
    r = comprobar_muro(muro(talud=10.0, talud_longitud=3.0, agua_trasdos=1.0))
    pdf = memoria_muro_pdf([r, comprobar_muro(muro(puntera=0.0, talon=0.6))], "Prueba")
    assert pdf[:5] == b"%PDF-"
    assert Muro.model_validate_json(r.muro.model_dump_json()) == r.muro


def test_pagina_web():
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_string(
        "from foundationcalc.dashboard.muro_page import pagina\npagina()", default_timeout=60).run()
    assert not at.exception
    at.button[0].click().run()
    assert not at.exception and "INCOMPLETO" in at.warning[0].value and not at.success      # el tipo de relleno se elige, no se supone
    for tipo, estado in (("granular", "CUMPLE"), ("fino", "INCOMPLETO")):
        at.selectbox(key="muro_tipo0").set_value(tipo).run()
        at.button[0].click().run()
        assert not at.exception and f"**{estado}**" in (at.success if tipo == "granular" else at.warning)[0].value


def test_cuantias_minimas_del_alzado_segun_anejo_espanol():
    m = muro()
    Ac = m.e_base * 1e6
    assert m.rho_horizontal == 0.0032 and muro(fyk=400.0).rho_horizontal == 0.0040
    r = comprobar_muro(m)
    fcd, fyd = m.fck / 1.5, m.fyk / 1.15
    assert r["cuantia_alzado"].Ed * 100 >= 0.04 * Ac * fcd / fyd - 1e-6
    h = next(a for a in r.armados if "horizontal" in a.posicion)
    assert 2 * h.As >= 0.0032 * Ac
