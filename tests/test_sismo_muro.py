"""Muro con sismo (EN 1998-5) contra ejemplos publicados y cálculos a mano.

Fuentes: C. Madiai, «Muri di sostegno in c.a.», Ordine degli Ingegneri di Pistoia, 20-5-2011 (NTC 2008), pp. 44-50,
https://www.ordineingegneri.pistoia.it/wp-content/uploads/Madiai-O.I.-Pistoia-20-maggio-20112.pdf ; y A. Drougkas (UPC),
el mismo caso de ``test_golden_w00678_mononobe_okabe.py``.
No se reproducen de Pistoia: el peso 7 (tierras de la puntera, 0,60 kN/m impreso; 1,0 x 0,6 x 19 = 11,4) ni la altura del
empuje, que allí es H/3 entero y aquí H/2 para el incremento sísmico, como pide EN 1998-5.
"""
import math

import numpy as np
import pytest

from foundationcalc.analysis.global_stability import circulo_por_cuerdas
from foundationcalc.muros import Estado, Estrato, Muro, SismoMuro, comprobar_muro, memoria_muro_pdf
from foundationcalc.muros.sismo import _Sismico, empuje, mononobe_okabe


def muro(**k):
    d = dict(H=5.0, e_coronacion=0.30, e_base=0.50, puntera=1.5, talon=4.0, canto=0.60, sobrecarga=0.0,
             relleno=Estrato(nombre="Relleno", espesor=10, gamma=19, phi=32),
             estratos=[Estrato(nombre="Grava", espesor=20, gamma=20, phi=38, phi_cv=34, E=60)], sismo=SismoMuro(ag=0.1, S=1.2))
    return Muro(**(d | k))


def comp(r):
    return {c.clave: c for c in r.comprobaciones}


# ------------------------------------------------------------------ publicados
@pytest.mark.parametrize("phi,theta,K", [
    (32.0, 0.0450, 0.3815), (32.0, 0.0430, 0.3795), (math.degrees(0.4636), 0.0450, 0.4911), (math.degrees(0.4636), 0.0430, 0.4884),
    (math.degrees(0.4636), 0.1999, 1.006)])
def test_K_de_pistoia(phi, theta, K):
    delta = 2 / 3 * 32
    if phi < 32:
        delta = math.degrees(math.atan(math.tan(math.radians(delta)) / 1.25))
    # el último está casi en β = φ - θ, donde la raíz amplifica el redondeo de los datos impresos
    assert mononobe_okabe(phi, delta, 15.0, math.degrees(theta)) == pytest.approx(K, rel=0.02 if K > 1 else 0.003)


def test_pesos_e_inercias_de_pistoia():
    m = muro(H=4.0, e_coronacion=0.4, e_base=0.6, puntera=1.0, talon=2.2, canto=0.6, talud=15.0,
             relleno=Estrato(espesor=10, gamma=19, phi=32), sismo=SismoMuro(ag=0.044, S=1.0))
    a = _Sismico(m, m.estratos[0], True).acciones(0.044, -0.022, False)
    pesos = [c for c in a.qty_components if not c[0].startswith("active")]
    assert sum(c[1] for c in pesos) == pytest.approx(280.804 - 0.59, rel=5e-4)
    assert sum(c[1] * c[3] for c in pesos) == pytest.approx(650.522 - 0.293, rel=5e-4)
    assert sum(c[2] for c in pesos) == pytest.approx(12.633 - 0.03, rel=2e-3)
    assert sum(c[2] * c[3] for c in pesos) == pytest.approx(27.931 - 0.024, rel=2e-3)


def test_empuje_upc():
    """H = 6 m, kh = 0,2, kv = -0,1: 137,5 kN/m impreso, con δ de cálculo 16,2°. Aquí δ = 0 (relleno horizontal, como en
    Rankine), así que se compara la fórmula con su δ y luego el reparto en altura."""
    K0, K = mononobe_okabe(30.17, 16.23, 0, 0), mononobe_okabe(30.17, 16.23, 0, 12.53)
    assert K0 == pytest.approx(0.298, abs=0.001) and 0.5 * 18 * 0.9 * K * 36 == pytest.approx(137.5, rel=0.002)
    m = muro(relleno=Estrato(espesor=10, gamma=18, phi=36), sismo=SismoMuro(ag=0.2, S=1.0))
    e = empuje(m, 6.0, 0.2, -0.1)
    PA = 0.5 * 18 * mononobe_okabe(30.17, 0, 0, 0) * 36
    assert e.z == pytest.approx((PA * 2 + (e.E - PA) * 3) / e.E, rel=1e-3)


# ------------------------------------------------------------------ a mano
@pytest.mark.parametrize("talud", [0.0, 15.0])
def test_sin_sismo_es_rankine(talud):
    m = muro(talud=talud, sobrecarga=10.0, sismo=SismoMuro(ag=1e-9, S=1, gamma_phi=1.0))
    f, b = math.radians(32), math.radians(talud)
    r = math.sqrt(math.cos(b) ** 2 - math.cos(f) ** 2)
    K = math.cos(b) * (math.cos(b) - r) / (math.cos(b) + r)
    e = empuje(m, 5.0, 0.0, 0.0)
    assert e.E == pytest.approx(K * (19 * 12.5 + m.psi2 * 10 * 5), rel=1e-6)


def test_deslizamiento_y_excentricidad_a_mano():
    m = muro()
    c = comp(comprobar_muro(m))
    kh, kv = 0.12, -0.06
    W = [(6.0 * 0.6 * 25, 3.0, 0.3), (0.3 * 5 * 25, 1.85, 3.1), (0.2 * 5 / 2 * 25, 1.5 + 0.2 * 2 / 3, 0.6 + 5 / 3), (4 * 5 * 19, 4.0, 3.1)]
    fd = math.atan(math.tan(math.radians(32)) / 1.25)
    th = math.atan(kh / (1 + kv))
    K0 = math.tan(math.pi / 4 - fd / 2) ** 2
    K = math.cos(fd - th) ** 2 / (math.cos(th) ** 2 * (1 + math.sqrt(math.sin(fd) * math.sin(fd - th) / math.cos(th))) ** 2)
    P0, P = 0.5 * 19 * K0 * 5.6 ** 2, 0.5 * 19 * (1 + kv) * K * 5.6 ** 2
    V = (1 + kv) * sum(w for w, _, _ in W)
    H = kh * sum(w for w, _, _ in W) + P
    M = sum((1 + kv) * w * x - kh * w * y for w, x, y in W) - P0 * 5.6 / 3 - (P - P0) * 2.8
    assert c["sismo_deslizamiento"].Ed == pytest.approx(H, rel=1e-6)
    assert c["sismo_deslizamiento"].Rd == pytest.approx(V * math.tan(math.radians(34)) / 1.25, rel=1e-6)
    assert c["sismo_excentricidad"].Ed == pytest.approx(3.0 - M / V, rel=1e-6)


@pytest.mark.parametrize("kh", [0.0, 0.1, 0.2])
def test_talud_indefinido_con_sismo(kh):
    """Sin cohesión, F = tan φ·(1 - kh·tan β)/(tan β + kh)."""
    b, f, g = math.radians(25), math.radians(35), 20.0
    import numpy as np
    sup = lambda x: np.clip(np.asarray(x, float), 0, 40) * math.tan(b)
    r = circulo_por_cuerdas(np.linspace(2, 30, 15), np.linspace(6, 38, 17), sup, lambda x, y: g * np.maximum(sup(x) - y, 0),
                            lambda x, y: (np.zeros_like(y), np.full_like(y, math.tan(f))), lambda x, y: np.zeros_like(y), cuerda_min=4.0, inercia=lambda x, y: (kh * g * np.maximum(sup(x) - y, 0), (sup(x) + y) / 2))
    assert r.F == pytest.approx(math.tan(f) * (1 - kh * math.tan(b)) / (math.tan(b) + kh), rel=0.03)


# ------------------------------------------------------------------ estados
def test_sin_datos_o_con_agua_no_da_por_bueno():
    r = comprobar_muro(muro(agua_trasdos=1.0, relleno=Estrato(espesor=10, gamma=19, gamma_sat=21, phi=32),
                            estratos=[Estrato(espesor=20, gamma=20, gamma_sat=21, phi=38, phi_cv=34, E=60)]))
    assert comp(r)["sismo"].estado is Estado.NO_COMPROBADO and r.estado != "CUMPLE"
    c = comp(comprobar_muro(muro(estratos=[Estrato(espesor=20, gamma=20, E=60)])))
    assert all(c[k].estado is Estado.NO_COMPROBADO for k in ("sismo_deslizamiento", "sismo_hundimiento", "sismo_global"))
    grava = [Estrato(espesor=20, gamma=20, gamma_sat=21, phi=38, phi_cv=34, E=60)]
    assert "sismo_licuefaccion" in comp(comprobar_muro(muro(freatico_bajo_base=2.0, estratos=grava)))
    assert "sismo_licuefaccion" not in comp(comprobar_muro(muro(freatico_bajo_base=2.0, estratos=grava, sismo=SismoMuro(ag=0.1, S=1.2, licuefaccion_descartada=True))))


def test_mas_sismo_nunca_mejora():
    cs = [comp(comprobar_muro(muro(sismo=SismoMuro(ag=a, S=1.2)))) for a in (0.05, 0.1, 0.2)]
    for k in ("sismo_excentricidad", "sismo_deslizamiento", "sismo_hundimiento", "sismo_global"):
        v = [c[k].aprovechamiento for c in cs]
        assert v == sorted(v), k
    assert not any(k.startswith("sismo") for k in comp(comprobar_muro(muro(sismo=None))))


def test_memoria_y_json():
    m = muro()
    assert Muro.model_validate_json(m.model_dump_json()) == m
    assert memoria_muro_pdf(comprobar_muro(m)).startswith(b"%PDF")


def test_pagina_web():
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_string("from foundationcalc.dashboard.muro_page import pagina\npagina()", default_timeout=120).run()
    at.checkbox(key="muro_sis_si0").check().run()
    next(b for b in at.button if b.label == "Comprobar").click().run()
    assert not at.exception
    assert any("Sismo: deslizamiento" in str(d.value.values) for d in at.dataframe)
    assert any("NCSE-02" in w.value for w in at.warning)
