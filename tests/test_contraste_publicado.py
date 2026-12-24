"""Contraste con ejemplos resueltos publicados y con resultados deducidos a mano.

- Bond y Harris, *Decoding Eurocode 7* (2008): zapata en arena, muro en T sobre arcilla y pilotes CFA con CPT, DA-2
  con los coeficientes recomendados de la norma.
- Ministerio de Transportes, guía de cimentaciones superficiales con Eurocódigo 7 (2022), caso 1, estribo junto a un talud 2H:1V.
- Anejo de cimentación de estructuras de la A-54, paso superior 1.0: factores de talud.
- SkyCiv, *Eurocode Pad Footing Design Report* (muestra pública): zapata, DA1 combinación 1.
- Structville, *Design of retaining walls*: muro en ménsula con su armado, DA1, Anejo del Reino Unido.
- UPCT, libro de problemas de cimentaciones (ISBN 978-84-17853-53-2), problemas 43 y 45: pilote en arena y reparto en encepado.
- UPCT OCW, tema 22, y Structville: encepados de dos pilotes por bielas y tirantes.
- UPC, tesis de máster (upcommons, capítulo 5, apartado 5.7): losa de 39,5 × 39,5 m con cuatro pilares, a mano.
- SOFiSTiK, *DCE-EN31*: perímetro crítico en un pilar de borde de forjado.
- CTE DB SE-C Anejo F: factores de talud.
"""

import io
import math

import numpy as np
import pytest

from foundationcalc import losas, muros, pilotes, zapatas
from foundationcalc.analysis.bearing_capacity import design_slope_factors, ground_slope_factors
from foundationcalc.zapatas import Accion, Coeficientes, CombinacionDirecta, Estrato, TaludFrontal, Zapata
from foundationcalc.zapatas.calculo import hundimiento_critico, peso

UNO = (1.0, 1.0, 1.0)


def test_zapata_en_arena_bond_harris():
    z = Zapata(Lx=1.5, Ly=2.5, h=0.5, D=0.5, pilar_x=0.3, pilar_y=0.3, estratos=[Estrato(espesor=20, gamma=18, phi=35)],
               coeficientes=Coeficientes.recomendados_ec7(),
               acciones=[Accion(nombre="G", tipo="G", N=800), Accion(nombre="Q", tipo="Q", psi=UNO, N=450)])
    r = hundimiento_critico(z)
    assert r["V"] == pytest.approx(1818.3, abs=0.1)
    assert (r["Nq"], r["Ng"], r["sq"], r["sg"]) == pytest.approx((33.3, 45.2, 1.34, 0.82), abs=0.06)
    assert r["r"] == pytest.approx(903.5, abs=0.1)
    assert r["u"] == pytest.approx(0.75, abs=0.005)


def test_muro_sobre_arcilla_bond_harris():
    m = muros.Muro(H=3.2, e_coronacion=0.25, e_base=0.25, puntera=0.5, talon=1.95, canto=0.3, sobrecarga=10,
                   relleno=Estrato(espesor=10, gamma=18, phi=36), estratos=[Estrato(espesor=20, gamma=22, cu=45)],
                   coeficientes=muros.CoeficientesMuro(gamma_Rv=1.4))
    r = muros.comprobar_muro(m)
    assert r["deslizamiento"].Ed == pytest.approx(52.3, abs=0.1)
    # El libro pone la sobrecarga también sobre el alzado y descuenta 0,1 m de tierras delante: de ahí el 2 %
    assert r["hundimiento"].Ed == pytest.approx(95.4, rel=0.03)
    assert r["hundimiento"].Rd == pytest.approx(146.3, rel=0.02)


def test_pilotes_cfa_bond_harris():
    p = pilotes.Pilotaje(D=0.4, L=6, ejecucion="barrena", nx=3, ny=2, sx=1.6, sy=1.6, pilar_x=0.5, pilar_y=0.5, canto=0.8,
                         prof_base=0, estratos=[pilotes.EstratoPilote(espesor=30, gamma=18, phi=35, qs=100, qp=2000)],
                         coeficientes=pilotes.CoeficientesPilote(gamma_b=1.1, gamma_s=1.1, modelo=1.20 / 1.1),
                         acciones=[Accion(nombre="G", tipo="G", N=2100), Accion(nombre="Q", tipo="Q", psi=UNO, N=750)])
    assert pilotes.comprobar_pilotaje(p)["hundimiento"].Rd == pytest.approx(838, abs=0.5)


@pytest.mark.parametrize("V,Hl,Hb,Mb,Ml,sc,ic,qk", [
    (6186, 64, 469, 524, 6287, 1.043, 0.964, 674), (2718, 108, 484, 40, 2567, 1.045, 0.965, 676),
    (4591, 212, 479, 269, 5975, 1.046, 0.958, 672), (5722, 137, 476, 444, 8143, 1.047, 0.959, 673)])
def test_estribo_sin_drenaje_guia_del_ministerio(V, Hl, Hb, Mb, Ml, sc, ic, qk):
    base = dict(talud_frontal=TaludFrontal(beta=math.degrees(math.atan(0.5)), altura=8), Lx=2.3, Ly=12, h=0.5, D=0.5, pilar_x=0.5, pilar_y=0.5, estratos=[Estrato(espesor=12, gamma=1e-6, cu=160)])
    w = peso(Zapata(**base, combinaciones=[CombinacionDirecta(nombre="x", tipo="ELU")]))
    c = Coeficientes(gamma_G=1.0)
    z = Zapata(**base, coeficientes=c, combinaciones=[CombinacionDirecta(
        nombre="x", tipo="ELU", N=V - w, Vx=Hb, Vy=Hl, My=Mb - Hb * 0.5, Mx=Ml - Hl * 0.5)])
    r = hundimiento_critico(z)
    assert (r["sc"], r["ic"], r["gc"]) == pytest.approx((sc, ic, 0.815), abs=0.0015)
    assert r["r"] == pytest.approx(qk, abs=1)


@pytest.mark.parametrize("xi,gc,gq", [
    (12.14, 0.915, 0.566), (12.25, 0.914, 0.563), (12.22, 0.915, 0.564), (12.24, 0.915, 0.563), (12.16, 0.915, 0.566),   # guía, tabla 17
    (17.96, 0.87, 0.41), (22.92, 0.84, 0.30)])                                                                          # A-54, PS 1.0
def test_factores_de_talud_publicados(xi, gc, gq):
    c, q, g = ground_slope_factors(xi)
    tol = 0.0011 if xi < 15 else 0.0055
    assert (c, q, g) == pytest.approx((gc, gq, gq), abs=tol)


def test_q_Rk_no_es_tension_admisible():
    base = dict(Lx=3, Ly=2, h=0.5, D=0.5, pilar_x=0.4, pilar_y=0.4, estratos=[Estrato(espesor=20, gamma=18)],
                acciones=[Accion(nombre="G", tipo="G", N=600, My=100), Accion(nombre="Q", tipo="Q", psi=UNO, N=200)])
    assert zapatas.comprobar(Zapata(**base))["hundimiento"].estado.value == "NO COMPROBADO"
    r = zapatas.comprobar(Zapata(**base, q_Rk=400))
    with pytest.raises(KeyError):
        r["hundimiento"]
    casos = []
    for g in (1.35, 1.0):
        for q in (0, 1.5):
            V = g * (600 + peso(r.zapata)) + q * 200
            casos.append(V / ((3 - 2 * g * 100 / V) * 2))
    assert r["q_Rk"].Ed == pytest.approx(max(casos))
    assert r["q_Rk"].Rd == pytest.approx(400 / 2.15)


def test_q_Rk_en_muro():
    m = muros.Muro(H=4, e_coronacion=0.3, e_base=0.4, puntera=0.8, talon=2, canto=0.5, sobrecarga=10,
                   relleno=Estrato(espesor=10, gamma=18, phi=30), estratos=[Estrato(espesor=20, gamma=19)], q_Rk=500)
    c = muros.comprobar_muro(m)["q_Rk"]
    assert c.Rd == pytest.approx(500 / 2.15)
    ref = muros.comprobar_muro(m.model_copy(update={"estratos": [Estrato(espesor=20, gamma=19, phi=60 / 2)]}))
    assert c.Ed >= ref["hundimiento"].Ed - 1e-6         # misma V/B', y aquí la máxima de todos los casos


def test_zapata_junto_a_talud_a_mano():
    base = dict(Lx=2.0, Ly=3.0, h=0.6, D=1.5, pilar_x=0.4, pilar_y=0.4, acciones=[Accion(nombre="G", tipo="G", N=300)])
    arena = Estrato(espesor=20, gamma=19, phi=35)
    llano = zapatas.comprobar(Zapata(**base, estratos=[arena]))
    r = zapatas.comprobar(Zapata(**base, estratos=[arena], talud_frontal=TaludFrontal(beta=20)))
    assert llano["hundimiento"].estado.value == "CUMPLE"
    assert r.estado != "CUMPLE" and r["global"].estado.value == "NO COMPROBADO"
    Nq = math.exp(math.pi * math.tan(math.radians(35))) * math.tan(math.radians(62.5)) ** 2
    Ng = 2 * (Nq - 1) * math.tan(math.radians(35))
    q = 0.5 * 19 * 2 * Ng * (1 - 0.3 * 2 / 3) * (1 - math.sin(math.radians(40)))       # sin tierras al lado; manda el CTE
    assert r["hundimiento"].Rd == pytest.approx(q * 6 / 2.15, rel=1e-6)
    # Con la superficie equivalente vuelve a contar la presión que se le dé
    e = hundimiento_critico(Zapata(**base, estratos=[arena], talud_frontal=TaludFrontal(beta=20, xi=0, q=1.5 * 19)))
    assert e["r"] == pytest.approx(hundimiento_critico(llano.zapata)["r"])
    # A corto plazo, Nγ = -2·sen β resta γ·B·sen β
    u = hundimiento_critico(Zapata(**base, estratos=[Estrato(espesor=20, gamma=19, cu=60)], talud_frontal=TaludFrontal(beta=20)))
    assert u["r"] == pytest.approx((math.pi + 2) * 60 * (1 + 0.2 * 2 / 3) * (1 - 0.4 * math.radians(20)) - 19 * 2 * math.sin(math.radians(20)))
    # Un talud más inclinado que φ' no se da por bueno
    m = zapatas.comprobar(Zapata(**base, estratos=[arena], talud_frontal=TaludFrontal(beta=36)))
    assert m["hundimiento"].estado.value == "NO COMPROBADO"
    with pytest.raises(ValueError, match="ángulo equivalente"):
        TaludFrontal(beta=20, q=5)


def test_muro_con_talud_delante():
    base = dict(H=4, e_coronacion=0.3, e_base=0.4, puntera=0.8, talon=2.4, canto=0.5, sobrecarga=10,
                relleno=Estrato(espesor=10, gamma=18, phi=32))
    calc = lambda t, **e: muros.comprobar_muro(muros.Muro(**base, estratos=[Estrato(espesor=20, gamma=19, **e)], talud_frontal=t))  # noqa: E731
    llano, t = calc(None, phi=38), calc(TaludFrontal(beta=20, altura=3), phi=38)
    # Mismas acciones; con q = 0 solo queda el término de peso, multiplicado por gγ
    g = 1 - math.sin(math.radians(40))
    solo_peso = calc(TaludFrontal(beta=20, xi=0, altura=3), phi=38)
    assert t["hundimiento"].Ed == pytest.approx(llano["hundimiento"].Ed)
    assert t["hundimiento"].Rd == pytest.approx(solo_peso["hundimiento"].Rd * g, rel=1e-6)
    assert t["hundimiento"].Rd < 0.45 * llano["hundimiento"].Rd
    # Un talud lejano no cambia la estabilidad global; uno junto a la puntera la empeora
    lejos = calc(TaludFrontal(beta=20, altura=3, berma=200), phi=38)
    assert lejos["global"].aprovechamiento == pytest.approx(llano["global"].aprovechamiento, rel=1e-3)
    assert t["global"].aprovechamiento > 1.1 * llano["global"].aprovechamiento
    with pytest.raises(ValueError, match="pasivo"):
        muros.Muro(**base, estratos=[Estrato(espesor=20, gamma=19, phi=38)], talud_frontal=TaludFrontal(beta=20), pasivo=True)


def test_punzonamiento_de_esquina_en_equilibrio():
    """Pilar de esquina sin momento propio y presión uniforme: el momento respecto al perímetro, por integración directa."""
    from foundationcalc.losas.calculo import _Punz
    from foundationcalc.losas.placa import Placa

    l = _losa().model_copy(update={"apoyos": [losas.Apoyo(nombre="E", x=0.3, y=0.5, bx=0.6, by=1.0)]})
    p, d, N, q = Placa(12, 8, 1.0, 3e7, 48, 32), 0.9, 2400.0, 150.0
    pz = _Punz(l, p, l.apoyos[0], d)
    v, beta = pz.tension(len(pz.per) - 1, N, 0.0, 0.0, np.full(p.ne, q * p.a))
    r = 2 * d
    # Perímetro abierto: recto de 1,0 m, recto de 0,6 m y cuarto de círculo con centro en (0,6; 1,0)
    t = (np.arange(20000) + 0.5) / 20000
    x = np.r_[np.full(20000, 0.6 + r), 0.6 * t, 0.6 + r * np.cos(t * math.pi / 2)]
    y = np.r_[t, np.full(20000, 1.0 + r), 1.0 + r * np.sin(t * math.pi / 2)]
    dl = np.repeat([1.0, 0.6, r * math.pi / 2], 20000) / 20000
    u = dl.sum()
    gx, gy = x @ dl / u, y @ dl / u
    # Área encerrada: rectángulo, dos franjas y cuarto de círculo
    zonas = [(0.6 * 1.0, 0.3, 0.5), (r * 1.0, 0.6 + r / 2, 0.5), (0.6 * r, 0.3, 1.0 + r / 2),
             (math.pi * r * r / 4, 0.6 + 4 * r / 3 / math.pi, 1.0 + 4 * r / 3 / math.pi)]
    V = N - q * sum(a for a, _, _ in zonas)
    Mx = N * (0.3 - gx) - q * sum(a * (cx - gx) for a, cx, _ in zonas)
    My = N * (0.5 - gy) - q * sum(a * (cy - gy) for a, _, cy in zonas)
    kx, ky = 0.45 + 0.15 * (0.6 - 0.5) / 0.5, 0.6 + 0.1 * (1 / 0.6 - 1)        # Tabla 6.1, interpolada
    mano = (V + u * (kx * abs(Mx) / (np.abs(x - gx) @ dl) + ky * abs(My) / (np.abs(y - gy) @ dl))) / (u * d)
    assert v == pytest.approx(mano, rel=0.01)
    assert beta > 1.5


def _losa(**kw):
    ap = [losas.Apoyo(nombre=f"P{i}", x=x, y=4, bx=0.5, by=0.5) for i, x in enumerate((2, 6, 10))]
    return losas.Losa(Lx=12, Ly=8, h=4, D=4, ks=10000, variacion_ks=1, apoyos=ap, estratos=[Estrato(espesor=20, gamma=18, phi=30)],
                      hipotesis=[losas.Hipotesis(nombre="G", tipo="G", q=50, cargas=[losas.CargaApoyo(apoyo=a.nombre, N=100) for a in ap])], **kw)


def test_zonas_de_balasto_losa_rigida():
    """Losa casi rígida: w = w0 + θ·x, con equilibrio de fuerzas y momentos sobre los dos balastos."""
    from foundationcalc.losas.calculo import _Analisis, balasto_relativo, combinaciones, como_zapata

    l = _losa(zonas_ks=[losas.ZonaBalasto(x0=0, x1=5.3, y0=0, y1=8, ks=20000)], malla=0.5)
    an = _Analisis(l, como_zapata(l), combinaciones(l))
    k = an.placa.a * balasto_relativo(l, an.placa) * 1e4
    assert k.sum() == pytest.approx(8 * (5.3 * 2e4 + 6.7 * 1e4))           # el borde de la zona corta elementos
    w, f, ok = an.resolver(0, combinaciones(l)["ELS-car"][0])
    P = (50 + 4 * 25) * 96 + 300
    K0, K1, K2 = ((2e4 * 5.3 ** n + 1e4 * (12 ** n - 5.3 ** n)) * 8 / n for n in (1, 2, 3))
    w0, t = np.linalg.solve([[K0, K1], [K1, K2]], [P, P * 6])
    assert ok and f.sum() == pytest.approx(P)
    assert (an.placa.T @ w).max() == pytest.approx(max(w0 + 0.25 * t, w0 + 11.75 * t), rel=0.02)


def test_zonas_de_balasto_iguales_no_cambian_nada_y_errores():
    a = losas.comprobar_losa(_losa()).modelos[0]
    b = losas.comprobar_losa(_losa(zonas_ks=[losas.ZonaBalasto(x0=1, x1=5, y0=1, y1=5, ks=10000)])).modelos[0]
    assert a["q_max"] == pytest.approx(b["q_max"])
    assert math.isfinite(losas.comprobar_losa(_losa(q_Rk=600))["q_Rk"].Ed)
    with pytest.raises(ValueError, match="se sale"):
        _losa(zonas_ks=[losas.ZonaBalasto(x0=1, x1=13, y0=1, y1=5, ks=10000)])
    with pytest.raises(ValueError, match="falta ks"):
        losas.Losa.model_validate(_losa(zonas_ks=[losas.ZonaBalasto(x0=1, x1=5, y0=1, y1=5, ks=1e4)]).model_dump() | {"ks": None})


def test_talud_en_las_paginas_y_en_la_memoria(tmp_path):
    from streamlit.testing.v1 import AppTest

    for p in ("zapata", "muro", "losa"):
        at = AppTest.from_string(f"from foundationcalc.dashboard.{p}_page import pagina\npagina()", default_timeout=120).run()
        next(c for c in at.checkbox if c.label.startswith("El terreno baja")).check().run()
        next(n for n in at.number_input if n.label.startswith("Inclinación β")).set_value(20.0).run()
        assert not at.exception, p
    z = Zapata(Lx=2, Ly=3, h=0.6, D=1.5, pilar_x=0.4, pilar_y=0.4, estratos=[Estrato(espesor=20, gamma=19, phi=35, cu=50)],
               acciones=[Accion(nombre="G", tipo="G", N=300)], talud_frontal=TaludFrontal(beta=20))
    m = muros.Muro(H=4, e_coronacion=0.3, e_base=0.4, puntera=0.8, talon=2.4, canto=0.5, relleno=Estrato(espesor=10, gamma=18, phi=32),
                   estratos=[Estrato(espesor=20, gamma=19, phi=38)], talud_frontal=TaludFrontal(beta=20, altura=3, berma=1))
    pdfs = [zapatas.memoria_pdf(zapatas.comprobar(z)), muros.memoria_muro_pdf(muros.comprobar_muro(m))]
    l = _losa().model_copy(update={"talud_frontal": TaludFrontal(beta=20)})
    pdfs.append(losas.memoria_losa_pdf(losas.comprobar_losa(l)))
    assert all(b[:4] == b"%PDF" for b in pdfs)
    pypdf = pytest.importorskip("pypdf")
    for b in pdfs:
        texto = " ".join(" ".join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(b)).pages).split())
        assert "se han deducido de los valores impresos" in texto and "No se ha leído la fórmula original" in texto


def test_zapata_skyciv():
    """Sin relleno sobre la zapata y con los 2,70 kN del pedestal, como en el informe. Los momentos de la herramienta salen un 21 %
    mayores: los toma a 0,15·a dentro del pilar, no en su cara."""
    arm = zapatas.Armado(diametro=8, separacion=78)
    z = Zapata(Lx=1.2, Ly=1.2, h=0.4, D=1.5, pilar_x=0.3, pilar_y=0.3, gamma_relleno=0, nivel_freatico=1.5, armado_x=arm, armado_y=arm,
               estratos=[Estrato(espesor=20, gamma=16, gamma_sat=17, phi=30)], coeficientes=Coeficientes(gamma_Rv=1, gamma_Rh=1),
               acciones=[Accion(nombre="G", tipo="G", N=102.7), Accion(nombre="Q", tipo="Q", psi=(0.7, 0.5, 0.3), N=50)])
    h, r = hundimiento_critico(z), zapatas.comprobar(z)
    assert (h["Nq"], h["Ng"], h["sq"], h["sc"], h["sg"]) == pytest.approx((18.40, 20.09, 1.5, 1.53, 0.7), abs=0.005)
    assert (r["hundimiento"].Ed, r["hundimiento"].Rd) == pytest.approx((233.09, 1041.4), rel=2e-4)
    assert (r["cortante_x"].Rd, r["cortante_y"].Rd) == pytest.approx((169.70, 167.04), abs=0.01)
    assert (r["flexion_x"].Rd, r["flexion_y"].Rd) == pytest.approx((107.75, 105.26), abs=0.01)
    # Vuelo de 0,495 m en vez de 0,45: (0,495/0,45)² explica toda la diferencia
    assert r["flexion_x"].Ed / 1.1 ** 2 == pytest.approx(18.05, rel=0.005)


def _muro_structville(phi, gG, gQ, rec_zapata=50, tierras=0.5, pasivo=False):
    arm = zapatas.Armado(diametro=12, separacion=200)
    return muros.Muro(H=3, e_coronacion=0.3, e_base=0.3, puntera=0.5, talon=1.5, canto=0.35, tierras_puntera=tierras, sobrecarga=10,
                      relleno=Estrato(espesor=9, gamma=21, phi=phi), estratos=[Estrato(espesor=20, gamma=18, phi=phi)], fck=20,
                      recubrimiento=38, recubrimiento_zapata=rec_zapata, armado_alzado=zapatas.Armado(diametro=12, separacion=150),
                      armado_superior=arm, armado_inferior=arm, pasivo=pasivo, coeficientes=muros.CoeficientesMuro(
                          gamma_G=gG, gamma_Q=gQ, gamma_Rv=1, gamma_Rh=1, gamma_Re=1, alpha_cc=0.85))


def test_muro_y_armado_structville():
    from foundationcalc.muros.calculo import _Disenador

    m = _muro_structville(30, 1.35, 1.5)
    r = muros.comprobar_muro(m)
    alz = r.armados[0]
    assert (r["flexion_alzado"].Ed, r["cortante_alzado"].Ed) == pytest.approx((65.0, 57.5), abs=0.05)
    assert (alz.d, alz.As_nec, r["cortante_alzado"].Rd) == pytest.approx((0.244, 646, 102.4), rel=1e-3)
    assert r["cortante_superior"].Rd == pytest.approx(113.4, abs=0.1)
    assert muros.comprobar_muro(_muro_structville(30, 1.35, 1.5, rec_zapata=75))["cortante_inferior"].Rd == pytest.approx(107.0, abs=0.1)
    # Mismo caso de carga que la fuente: todo mayorado y sobrecarga sobre el talón
    d = _Disenador(m, m.estratos[0], True)
    a = d._factored_actions(1.35, 1.35, True)
    assert (a.V_d, a.H_d, a.M_dst) == pytest.approx((213.7, 69.8, 87.3), abs=0.06)
    # La fuente resta además el pasivo de 0,85 m al empuje y al vuelco: 19,5 kN/m
    P = 0.5 * 3 * 18 * 0.85 ** 2
    assert (a.M_stb - a.M_dst + P * 0.85 / 3) == pytest.approx(203.4, abs=0.1)
    # Ese caso no es el pésimo: con el peso favorable (1,00) el área eficaz es menor
    assert r["hundimiento"].aprovechamiento > 2 * 112.3 / 318.6
    # Deslizamiento, con el pasivo: la fuente quita 0,2 m de excavación imprevista y la norma, 0,25 m
    con = _muro_structville(30, 1.35, 1.5, pasivo=True)
    con = con.model_copy(update={"estratos": [con.estratos[0].model_copy(update={"phi_cv": con.estratos[0].phi})]})     # la fuente usa δ = φ'
    s = muros.comprobar_muro(con)["deslizamiento"]
    assert (s.Ed, s.Rd) == pytest.approx((69.8, 92.1), rel=0.01)


@pytest.mark.parametrize("phi,gG,gQ,herramienta,fuente", [(30, 1.35, 1.5, 0.971, 112.3 / 318.6), (24.791, 1.0, 1.3, 1.574, 95.2 / 119.1)])
def test_hundimiento_structville_con_los_criterios_de_la_fuente(phi, gG, gQ, herramienta, fuente):
    """Toda la diferencia sale del caso de carga y del pasivo, que la fuente resta de H y del momento."""
    from foundationcalc.muros.calculo import _Disenador

    m = _muro_structville(phi, gG, gQ)
    assert muros.comprobar_muro(m)["hundimiento"].aprovechamiento == pytest.approx(herramienta, abs=0.002)
    d = _Disenador(m, m.estratos[0], True)
    a = d._factored_actions(gG, gG, True)
    P = 0.5 * math.tan(math.radians(45 + phi / 2)) ** 2 * 18 * 0.85 ** 2
    a.H_d, a.e_x = a.H_d - P, a.e_x - P * 0.85 / 3 / a.V_d
    assert d._bearing(a)[2] == pytest.approx(fuente, rel=0.005)


def test_tierras_de_la_puntera_pesan_lo_que_el_terreno_de_delante():
    from foundationcalc.muros.calculo import _Disenador

    m = _muro_structville(30, 1.35, 1.5)
    peso_puntera = {n: W for n, W, _ in _Disenador(m, m.estratos[0], True)._self_weight_components()}["soil_toe"]
    assert peso_puntera == pytest.approx(0.5 * 0.5 * 18)


def test_pilote_en_arena_upct():
    p = pilotes.Pilotaje(D=0.6, L=13, ejecucion="seco", pilar_x=0.4, pilar_y=0.4, canto=0.6, prof_base=0, arriostrado=True,
                         estratos=[pilotes.EstratoPilote(nombre="arcilla", espesor=10, gamma=18, cu=25),
                                   pilotes.EstratoPilote(nombre="arena", espesor=10, gamma=16, phi=31)],
                         acciones=[Accion(nombre="G", tipo="G", N=500)])
    r = pilotes.comprobar_pilotaje(p).resistencias[0]
    assert [t[3] for t in r["tramos"]] == pytest.approx([376.99, 519.88], abs=0.03)
    # La punta sobre la arena sola coincide; el resultado baja un 8 % porque los 6D por encima ya entran en la arcilla (CTE F.2.1)
    assert pilotes.terreno._qp_estrato(p, 13, True, 228) == pytest.approx(11759.67, rel=1e-4)
    qa = 11759.67
    assert r["qp"] == pytest.approx((qa + (3 * qa + 0.6 * 9 * 25) / 3.6) / 2, rel=2e-3)
    assert r["Rb"] / 3327.99 == pytest.approx(0.917, abs=0.002)


def _encepado(N, **k):
    base = dict(L=10, ejecucion="seco", nx=2, pilar_x=0.5, pilar_y=0.5, prof_base=0, gamma_hormigon=1e-6, arriostrado=True,
                estratos=[pilotes.EstratoPilote(espesor=30, gamma=18, phi=30)])
    esf = N if isinstance(N, dict) else dict(N=N)
    return pilotes.comprobar_pilotaje(pilotes.Pilotaje(**(base | k), combinaciones=[CombinacionDirecta(nombre="x", tipo="ELU", **esf)]))


def test_encepados_publicados():
    r = _encepado(2240, D=0.55, sx=1.65, canto=0.9, vuelo=0.275, recubrimiento_encepado=110, fyk=400)
    assert r["encepado_tirante_X"].Ed == pytest.approx(1198, abs=0.5)
    assert next(a for a in r.armados if "inferior" in a.posicion).As_nec == pytest.approx(3444, abs=1)
    # Structville lleva la biela al eje del pilar con todo el canto útil; aquí, a un cuarto del pilar y con 0,85·d
    r = _encepado(2140, D=0.6, sx=1.8, canto=1.2, vuelo=0.15, recubrimiento_encepado=80, fck=30)
    assert r["encepado_tirante_X"].Ed == pytest.approx(875.15, rel=0.015)
    r = _encepado(dict(N=1000, Mx=50, My=100), D=0.5, ny=2, sx=1.5, sy=1.5, canto=0.8, pilar_x=0.4, pilar_y=0.4)
    assert sorted(r.axiles) == pytest.approx([200, 233.33, 266.67, 300], abs=0.01)


def test_losa_de_cuatro_pilares_upc():
    """La fuente supone la losa rígida: aquí, balasto casi nulo. Sus presiones llevan 62,5 kPa de peso propio."""
    from foundationcalc.losas import calculo as lc

    ap = [losas.Apoyo(nombre=f"P{i}{j}", x=13 + 13.5 * i, y=13 + 13.5 * j, bx=1.5, by=1.5) for i in (0, 1) for j in (0, 1)]
    hip = [losas.Hipotesis(nombre=t, tipo=t, cargas=[losas.CargaApoyo(apoyo=a.nombre, N=N, Mx=8000, My=8000) for a in ap])
           for t, N in (("ELU", 40250), ("ELS-car", 30000))]
    malla = zapatas.Armado(diametro=32, separacion=50)                        # 270Ø32 en 13,5 m, en dos capas
    l = losas.Losa(Lx=39.5, Ly=39.5, h=2.5, D=9.3, apoyos=ap, hipotesis=hip, ks=30, variacion_ks=1, fck=25, recubrimiento=70,
                   base_inferior=malla, base_superior=malla, coeficientes=Coeficientes(gamma_Rv=1),
                   estratos=[Estrato(espesor=100, gamma=19, cu=70)])
    an = lc._Analisis(l, lc.como_zapata(l), (combs := lc.combinaciones(l)))
    p = an.placa
    q = (an.resolver(0, combs["ELS-car"][0])[1] / p.a).reshape(p.ny, p.nx)
    assert (q[-1, -1], q[0, 0], q[0, -1]) == pytest.approx((145.40, 133.25, 139.33), rel=0.005)
    # Punzonamiento a 2d: la resistencia coincide; el cortante de la fuente (26 876 kN) resta la presión en u·d, no en el área encerrada
    r = losas.comprobar_losa(l)
    c = r["punzonamiento"]
    dist = 4.828
    a = float(c.detalle.split(" a ")[1].split(" m")[0].replace(",", "."))
    assert c.Rd * a / dist * 36.34 * 2.414 == pytest.approx(34504, rel=0.005)
    f = an.resolver(0, combs["ELU"][0])[1]
    neta = f - float(an.q @ an._coef(combs["ELU"][0])) * p.a
    fr = lc._Punz(l, p, ap[0], 2.414).per[7][2]
    assert 40250 - float(fr @ neta) == pytest.approx(40250 - 161000 / 39.5 ** 2 * (1.5 ** 2 + 6 * dist + math.pi * dist ** 2), rel=0.01)


def test_perimetro_de_borde_sofistik():
    from foundationcalc.losas import calculo as lc

    l = losas.Losa(Lx=8, Ly=8, h=0.25, D=1, ks=2e4, fck=35, apoyos=[losas.Apoyo(nombre="B1", x=0.225, y=4, bx=0.45, by=0.45)],
                   hipotesis=[losas.Hipotesis(nombre="u", tipo="ELU", q=1)], estratos=[Estrato(espesor=20, gamma=19, phi=30)])
    pz = lc._Punz(l, lc.Placa(l.Lx, l.Ly, l.h, 3e7, 40, 40), l.apoyos[0], 0.19)
    assert pz.pos == "borde" and pz.beta == 1.4
    assert min(x[1] for x in pz.per if x[0] == pytest.approx(0.38)) == pytest.approx(2.54, abs=0.005)


def test_talud_cte():
    """CTE F.10 a F.12, y nunca por encima de ninguna de las dos fuentes."""
    for xi in (6, 12, 20, 30):
        c, q, g = design_slope_factors(xi, 32)
        b = math.radians(xi)
        assert c == pytest.approx(math.exp(-2 * b * math.tan(math.radians(32))))
        assert q == g == pytest.approx(min(1 - math.sin(2 * b), ground_slope_factors(xi)[1]))
    assert design_slope_factors(30, 32)[1] < 0.75 * ground_slope_factors(30)[1]
