"""Pilotes con el Anejo español: ejemplos publicados, soluciones cerradas y cálculos a mano."""

import math

import numpy as np
import pytest
from pydantic import ValidationError

from foundationcalc.pilotes import (ArmadoPilote, CoeficientesPilote, EstratoPilote, Pilotaje, comprobar_pilotaje,
                                    dimensionar_longitud, resistencia_por_longitud)
from foundationcalc.pilotes import terreno as t
from foundationcalc.pilotes.seccion import Seccion, diametro_calculo, fcd

RELLENO = dict(nombre="Relleno", espesor=3, gamma=18, gamma_sat=20, phi=26, nh=2)
ARCILLA = dict(nombre="Arcilla", espesor=8, gamma=19, gamma_sat=20, cu=60, phi=24, E=15)
GRAVA = dict(nombre="Grava", espesor=20, gamma=20, gamma_sat=21, phi=36, E=60, nh=10)


def pil(**k):
    d = dict(D=0.6, L=14, ejecucion="lodos", nx=2, ny=2, sx=1.8, sy=1.8, pilar_x=0.6, pilar_y=0.6, canto=1.3, prof_base=1.5,
             fck=30, estratos=[RELLENO, ARCILLA, GRAVA], nivel_freatico=4,
             acciones=[dict(nombre="G", tipo="G", N=2400, My=80), dict(nombre="Q", tipo="Q", categoria="oficinas", N=900),
                       dict(nombre="V", tipo="Q", categoria="viento", My=250, Vx=100)])
    d.update(k)
    return Pilotaje(**d)


def uno(**k):
    return pil(**{**dict(nx=1, ny=1, sx=0, sy=0), **k})


# --------------------------------------------------------- ejemplos publicados
def test_ejemplo_LDSA_arcilla_de_londres():
    """LDSA, Guidance Notes for the Design of Straight Shafted Bored Piles in London Clay, EC7 DA1-2: L = 14,0 m para 1325 kN."""
    arcilla = EstratoPilote(nombre="London Clay", espesor=47, gamma=20, cu=60, cu_incremento=5.5, alpha=0.5)
    g = CoeficientesPilote(gamma_s=1.4, gamma_b=1.7, modelo=1.4)
    p = uno(D=0.9, L=14, prof_base=3, nivel_freatico=None, coeficientes=g, estratos=[EstratoPilote(espesor=3, gamma=18), arcilla])
    r = t.resistencia(p, True)
    assert r.Rs / 1.4 == pytest.approx(1392, rel=0.001)
    assert r.Rd(p) == pytest.approx(1325, rel=0.002)


def test_ejemplo_vardanega_2012():
    """Vardanega et al. (2012), Proc. ICE Geotech. Eng. 165 GE4: Rs = 832,6 y Rb = 225,2 kN; DA2 irlandés, 549,5 kN."""
    arcilla = EstratoPilote(nombre="London Clay", espesor=17, gamma=20, cu=39, cu_incremento=9.86, alpha=0.5)
    g = CoeficientesPilote(gamma_s=1.1, gamma_b=1.1, modelo=1.75)
    p = uno(D=0.45, L=12, prof_base=3, nivel_freatico=None, coeficientes=g, estratos=[EstratoPilote(espesor=3, gamma=18), arcilla])
    r = t.resistencia(p, True)
    assert (r.Rs, r.Rb, r.Rd(p)) == pytest.approx((832.6, 225.2, 549.5), rel=0.001)


# ----------------------------------------------------------- resistencia a mano
def test_arena_a_mano_CTE():
    arena = dict(nombre="Arena", espesor=40, gamma=19, phi=32)
    p = uno(L=10, prof_base=0, nivel_freatico=None, estratos=[arena])
    f = math.radians(32)
    Nq = (1 + math.sin(f)) / (1 - math.sin(f)) * math.exp(math.pi * math.tan(f))
    r = t.resistencia(p, False)
    assert r.Rb == pytest.approx(2.5 * 190 * Nq * p.A, rel=1e-6)
    assert r.Rs == pytest.approx(0.75 * math.tan(f) * 95 * math.pi * 0.6 * 10, rel=1e-3)
    # Anejo español, edificación: 1,55 y modelo 1,40
    assert r.Rd(p) == pytest.approx((r.Rb + r.Rs) / 1.55 / 1.40)
    assert r.Rtd(p) == pytest.approx(0.7 * r.Rs / 1.80 / 1.40)


def test_limites_de_punta_y_fuste():
    p = uno(D=1.0, L=38, prof_base=0, nivel_freatico=None, estratos=[dict(espesor=60, gamma=20, phi=42)])
    r = t.resistencia(p, False)
    assert r.qp == 20000
    assert t.tau(p, 37, False) == 120


def test_fuste_en_arcilla_y_agua():
    p = pil()
    assert t.tau(p, 6, True) == pytest.approx(100 * 60 / 160)
    sv = 18 * 3 + 19 * 1 + (20 - 9.81) * 2
    assert t.tau(p, 6, False) == pytest.approx(0.75 * math.tan(math.radians(24)) * sv)


def test_estrato_blando_bajo_la_punta():
    blando = dict(nombre="Fango", espesor=10, gamma=16, cu=20, phi=20)
    base = uno(L=8, prof_base=0, nivel_freatico=None, estratos=[dict(espesor=30, gamma=20, phi=38)])
    con = uno(L=8, prof_base=0, nivel_freatico=None, estratos=[dict(espesor=10, gamma=20, phi=38), blando])
    lim = 6 * (1 + 2 / 0.6) ** 2 * 20
    assert t.resistencia(base, True).qp > lim
    assert t.resistencia(con, True).qp == pytest.approx(lim)


def test_estrato_firme_debajo_no_sube_la_punta():
    firme = dict(nombre="Roca", espesor=10, gamma=22, phi=45)
    flojo = dict(espesor=10, gamma=20, phi=30)
    a = uno(L=9.5, prof_base=0, nivel_freatico=None, estratos=[flojo, firme])
    b = uno(L=9.5, prof_base=0, nivel_freatico=None, estratos=[flojo])
    assert t.resistencia(a, False).qp == t.resistencia(b, False).qp


def test_grupo():
    assert t.eficiencia(pil()) == 1.0
    assert t.eficiencia(pil(sx=1.2, sy=1.2)) == pytest.approx(0.85)
    assert t.eficiencia(pil(ny=1, sy=0, sx=1.2)) == 1.0             # menos de 4 pilotes


def test_bloque_en_arcilla_a_mano():
    e = dict(espesor=40, gamma=20, cu=50, phi=25)
    p = pil(L=15, prof_base=0, nivel_freatico=None, estratos=[e])
    Rb, Rs, _ = t.bloque(p, True)
    assert Rb == pytest.approx(9 * 50 * 2.4 ** 2)                    # Skempton, L/B > 2,5: Nc = 9
    assert Rs == pytest.approx(100 * 50 / 150 * 4 * 2.4 * 15, rel=1e-6)


def test_rozamiento_negativo():
    blando = {**ARCILLA, "cu": 20, "beta_neg": 0.25}
    p = pil(estratos=[{**RELLENO, "beta_neg": 0.1}, blando, GRAVA], nivel_freatico=None)
    s = lambda z: 18 * min(z, 3) + 19 * max(z - 3, 0)
    F = math.pi * 0.6 * (0.1 * (s(1.5) + s(3)) / 2 * 1.5 + 0.25 * (s(3) + s(11)) / 2 * 8)
    assert t.rozamiento_negativo(p) == pytest.approx(F, rel=1e-6)
    r = comprobar_pilotaje(p)
    assert [x[0] for x in r.resistencias[0]["tramos"]] == ["Grava"]  # la zona que cuelga no resiste
    assert r["hundimiento"].Ed > comprobar_pilotaje(pil(nivel_freatico=None))["hundimiento"].Ed + 1.3 * F
    with pytest.raises(ValidationError, match="también cuelga"):
        pil(estratos=[RELLENO, blando, GRAVA])


# ------------------------------------------------------------- carga horizontal
def test_viga_winkler_frente_a_hetenyi():
    EI, k, H, M = 2e5, 2e4, 100.0, 60.0
    b = (k / 4 / EI) ** 0.25
    f = t.viga_winkler(20, EI, lambda z: k, H, M, False)
    assert f.y0 == pytest.approx((2 * H * b / k + 2 * M * b ** 2 / k) * 1000, rel=1e-3)
    z = f.z
    exacto = H / b * np.exp(-b * z) * np.sin(b * z) + M * np.exp(-b * z) * (np.sin(b * z) + np.cos(b * z))
    assert np.abs(f.momentos - exacto).max() < 0.01 * exacto.max()
    f = t.viga_winkler(20, EI, lambda z: k, H, 0, True)
    assert f.M0 == pytest.approx(-H / 2 / b, rel=2e-3)
    assert f.y0 == pytest.approx(H * b / k * 1000, rel=1e-3)


def test_broms_arcilla():
    cu, D, e, My = 50.0, 0.6, 0.8, 300.0
    p = uno(L=20, prof_base=0, nivel_freatico=None, estratos=[dict(espesor=40, gamma=20, cu=cu, phi=25)])
    q = 9 * cu * D
    H, _ = t.rotura_horizontal(t.reaccion_limite(p, True), My, e, False)
    assert H * (e + 1.5 * D + 0.5 * H / q) == pytest.approx(My, rel=0.01)
    H, _ = t.rotura_horizontal(t.reaccion_limite(p, True), My, 0, True)
    assert H * (1.5 * D + 0.5 * H / q) == pytest.approx(2 * My, rel=0.01)
    H, mec = t.rotura_horizontal(t.reaccion_limite(p.model_copy(update={"L": 3.0}), True), 1e9, 0, True)
    assert H == pytest.approx(q * (3 - 1.5 * D), rel=0.01) and "traslación" in mec
    # Corto y libre: equilibrio exacto de fuerzas y momentos con un solo punto de giro
    H, mec = t.rotura_horizontal(t.reaccion_limite(p.model_copy(update={"L": 4.0}), True), 1e9, e, False)
    a, L = 1.5 * D, 4.0
    zr = (H / q + a + L) / 2
    assert H * e + q * (zr ** 2 - a ** 2 / 2 - L ** 2 / 2) == pytest.approx(0, abs=0.02 * H * e) and "giro" in mec


def test_broms_arena_largo():
    g, D, My = 20.0, 0.6, 300.0
    p = uno(L=20, prof_base=0, nivel_freatico=None, estratos=[dict(espesor=40, gamma=g, phi=32)])
    Kp = math.tan(math.radians(61)) ** 2
    for e, emp, M in ((0.8, False, My), (0.0, True, 2 * My)):
        H, _ = t.rotura_horizontal(t.reaccion_limite(p, False), My, e, emp)
        f = 0.82 * math.sqrt(H / (D * Kp * g))
        assert H * (e + 0.67 * f) == pytest.approx(M, rel=0.01)


# --------------------------------------------------------------------- hormigón
def test_diametro_y_fcd_de_calculo():
    assert [round(diametro_calculo(uno(D=d)), 4) for d in (0.35, 0.6, 1.0, 1.5)] == [0.33, 0.57, 0.95, 1.45]
    assert fcd(uno()) == pytest.approx(30 / 1.5 / 1.25)
    assert fcd(uno(fck=45)) == pytest.approx(35 / 1.5 / 1.25)
    h = uno(ejecucion="hincado", fck=45)
    assert diametro_calculo(h) == 0.6 and fcd(h) == pytest.approx(30)


def test_flexocompresion_por_integracion_independiente():
    p = uno(D=0.8)
    s = Seccion(p, ArmadoPilote(n=10, diametro=20))
    R, f = s.d / 2, s.fcd
    x = 250.0                                    # fibra neutra desde el borde comprimido
    yy, xx = np.meshgrid(np.linspace(-R, R, 2001), np.linspace(-R, R, 2001))
    ec = 0.0035 * (x - (R - yy)) / x
    sig = np.where(xx ** 2 + yy ** 2 <= R ** 2, np.where(ec >= 0.002, f, np.where(ec > 0, f * (1 - (1 - ec / 0.002) ** 2), 0)), 0)
    dA = (2 * R / 2000) ** 2
    N, M = sig.sum() * dA, (sig * yy).sum() * dA
    for i in range(10):
        y = s.rs * math.cos(2 * math.pi * i / 10)
        e = 0.0035 * (x - (R - y)) / x
        ss = max(min(e * 2e5, s.fyd), -s.fyd) - (f * min(1, 1 - (1 - min(e / 0.002, 1)) ** 2) if e > 0 else 0)
        N += ss * math.pi * 100
        M += ss * math.pi * 100 * y
    n, m = s.curvas[0]
    assert float(np.interp(N / 1e3, n, m)) == pytest.approx(M / 1e6, rel=0.01)
    assert s.MRd(s.N_max + 1) == 0 and s.MRd(s.N_min - 1) == 0


def test_tope_estructural_del_anejo():
    r = comprobar_pilotaje(pil())
    assert r["tope"].Rd == pytest.approx(4000 * math.pi * 0.09)
    # G + 0,3·Q + encepado; pilote más cargado por el momento de G
    W = 25 * 2.9 ** 2 * 1.3 + 18 * 0.2 * (2.9 ** 2 - 0.36)
    exceso = t.pesos_pilote(pil())[0]
    assert r["tope"].Ed == pytest.approx((2400 + 270 + W) / 4 + 80 / 3.6 + exceso, rel=1e-6)


def test_tirante_del_encepado_a_mano():
    r = comprobar_pilotaje(pil())
    c = r["encepado_tirante_X"]
    assert c.Ed == pytest.approx(max(r.axiles) * (0.9 - 0.15) / (0.85 * 1.23), rel=1e-6)


# --------------------------------------------------------- reparto, estado y uso
def test_reparto_y_arranque():
    r = comprobar_pilotaje(pil(acciones=[dict(nombre="G", tipo="G", N=300),
                                         dict(nombre="V", tipo="Q", categoria="viento", My=1500)]))
    W = 25 * 2.9 ** 2 * 1.3 + 18 * 0.2 * (2.9 ** 2 - 0.36)
    assert r["arranque"].Ed == pytest.approx(1.5 * 1500 / 3.6 - (300 + W) / 4, rel=1e-6)
    assert r["encepado"].estado.value == "NO COMPROBADO"
    assert r.estado != "CUMPLE"


def test_estado_completo_e_incompleto():
    r = comprobar_pilotaje(pil())
    assert r.estado == "CUMPLE", [(c.clave, c.aprovechamiento, c.detalle) for c in r.comprobaciones if c.estado.value != "CUMPLE"]
    for falta, clave in (("phi", "hundimiento_falta"), ("E", "asiento")):
        capas = [RELLENO, ARCILLA, {**GRAVA, falta: None}] if falta == "E" else [RELLENO, {**ARCILLA, "phi": None}, GRAVA]
        r = comprobar_pilotaje(pil(estratos=capas))
        assert r.estado == "INCOMPLETO" and r[clave].estado.value == "NO COMPROBADO"
    r = comprobar_pilotaje(pil(estratos=[{**RELLENO, "nh": None}, ARCILLA, GRAVA]))
    assert r["desplazamiento"].estado.value == "NO COMPROBADO" and r.estado == "INCOMPLETO"
    assert comprobar_pilotaje(pil(nx=3)).estado == "INCOMPLETO"      # encepado de 6 pilotes


def test_sin_brazo_el_momento_baja_al_pilote():
    libre, atado = comprobar_pilotaje(uno(D=1.0, L=20)), comprobar_pilotaje(uno(D=1.0, L=20, arriostrado=True))
    assert libre["flexocompresion"].Ed > atado["flexocompresion"].Ed
    assert any("vigas de atado" in a for a in libre.avisos)


def test_valores_del_estudio_geotecnico():
    e = dict(nombre="Roca alterada", espesor=30, gamma=22, qs=80, qp=5000)
    p = uno(L=10, prof_base=0, nivel_freatico=None, estratos=[e])
    r = t.resistencia(p, False)
    assert (r.Rb, r.Rs) == pytest.approx((5000 * p.A, 80 * math.pi * 0.6 * 10))


def test_dimensionar_longitud():
    r = dimensionar_longitud(pil())
    p = r.pilotaje
    assert p.L < 14
    corto = comprobar_pilotaje(p.model_copy(update={"L": p.L - 0.5}))
    assert p.L - 0.5 < 8 * p.D or corto.estado == "NO CUMPLE"
    curva = resistencia_por_longitud(pil(), [8, 12, 16])
    assert curva[0][1] < curva[2][1]
    with pytest.raises(ValueError, match="ninguna longitud"):
        dimensionar_longitud(pil(acciones=[dict(nombre="G", tipo="G", N=60000)]))


def test_coeficientes_espana():
    assert CoeficientesPilote.espana("lodos", "otras").gamma_b == 1.35
    assert CoeficientesPilote.espana("barrena", "otras").gamma_s == 1.15
    assert CoeficientesPilote.espana("hincado", "otras").gamma_st == 1.05
    g = CoeficientesPilote()
    assert (g.gamma_b, g.gamma_s, g.gamma_st, g.modelo) == (1.55, 1.55, 1.80, 1.40)


def test_datos_incoherentes():
    for k, m in ((dict(sx=0.7), "1,5 diámetros"), (dict(ejecucion="barrena", en_roca=True), "tope"),
                 (dict(estratos=[{**GRAVA, "gamma_sat": None}]), "gamma_sat"), (dict(acciones=[]), "acciones")):
        with pytest.raises(ValidationError, match=m):
            pil(**k)


# ------------------------------------------------------- memoria, página y API
def test_memoria_pdf_y_json():
    from foundationcalc.pilotes import memoria_pilotes_pdf
    r = comprobar_pilotaje(pil())
    pdf = memoria_pilotes_pdf([r, comprobar_pilotaje(uno(D=1.0, L=20))], "Prueba")
    assert pdf[:5] == b"%PDF-" and len(pdf) > 5000
    assert comprobar_pilotaje(Pilotaje.model_validate_json(pil().model_dump_json())) == r


def test_pagina_web():
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    at = AppTest.from_string("from foundationcalc.dashboard.pilotes_page import pagina\npagina()", default_timeout=60).run()
    assert not at.exception
    next(b for b in at.button if b.label == "Comprobar").click().run()
    assert not at.exception and "CUMPLE" in at.success[0].value
    next(b for b in at.button if b.label == "Buscar longitud").click().run()
    assert not at.exception and "CUMPLE" in at.success[0].value


def test_servicio_antiguo_distingue_qu_de_cu():
    from foundationcalc.services.piles import PileAxialInput, design_pile_axial
    kw = dict(D=0.6, L=12.0, layers_thickness=(5.0, 10.0))
    a = design_pile_axial(PileAxialInput(layers_cu_kPa=(50.0, 100.0), **kw))
    b = design_pile_axial(PileAxialInput(layers_qu_kPa=(100.0, 200.0), **kw))
    assert a.Q_ultimate_kN == b.Q_ultimate_kN
    assert a.Q_skin_kN == pytest.approx(0.5 * math.pi * 0.6 * (50 * 5 + 100 * 7))      # solo hasta la punta
    with pytest.raises(ValueError, match="no llegan"):
        design_pile_axial(PileAxialInput(D=0.6, L=20.0, layers_cu_kPa=(50.0,), layers_thickness=(5.0,)))


def test_codigo_ES_en_pile_capacity_multi():
    from foundationcalc.pile_capacity_multi import PileCapacityInput, design_pile_capacity
    r = design_pile_capacity(PileCapacityInput(Q_shaft_ult_kN=500, Q_tip_ult_kN=800, pile_type="bored"), code="ES")
    assert r.Q_design_kN == pytest.approx(1300 / 1.55 / 1.40)
