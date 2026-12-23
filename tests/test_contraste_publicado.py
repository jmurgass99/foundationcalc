"""Contraste con ejemplos resueltos publicados y con resultados deducidos a mano.

- Bond y Harris, *Decoding Eurocode 7* (2008): zapata en arena, muro en T sobre arcilla y pilotes CFA con CPT, DA-2
  con los coeficientes recomendados de la norma.
- Ministerio de Transportes, guía de cimentaciones superficiales con Eurocódigo 7 (2022), caso 1, estribo junto a un talud 2H:1V.
- Anejo de cimentación de estructuras de la A-54, paso superior 1.0: factores de talud.
"""

import io
import math

import numpy as np
import pytest

from foundationcalc import losas, muros, pilotes, zapatas
from foundationcalc.analysis.bearing_capacity import ground_slope_factors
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
    q = 0.5 * 19 * 2 * Ng * (1 - 0.3 * 2 / 3) * (1 - 0.5 * math.tan(math.radians(20))) ** 5       # sin tierras al lado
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
    g = (1 - 0.5 * math.tan(math.radians(20))) ** 5
    solo_peso = calc(TaludFrontal(beta=20, xi=0, altura=3), phi=38)
    assert t["hundimiento"].Ed == pytest.approx(llano["hundimiento"].Ed)
    assert t["hundimiento"].Rd == pytest.approx(solo_peso["hundimiento"].Rd * g, rel=1e-6)
    assert t["hundimiento"].Rd < 0.45 * llano["hundimiento"].Rd
    # Un talud lejano no cambia la estabilidad global; uno junto a la puntera la empeora
    lejos = calc(TaludFrontal(beta=20, altura=3, berma=200), phi=38)
    assert lejos["global"].aprovechamiento == pytest.approx(llano["global"].aprovechamiento, rel=1e-6)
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
