"""Punzonamiento EC2 de la base de pilar CON momento (EN 1992-1-1 §6.4.3(3), Tabla 6.1, Ec. 6.41 y §6.4.4(2) Ec. 6.51).

Medido el 23-nov-2026: `punching_shear_check` no admitía momento y usaba el beta de posición (1,15 en pilar interior).
La cadena de producción (`foundation_chain`) conoce la excentricidad de cada apoyo y la descartaba: zapata 3 x 3 m,
pilar 0,40 m, d = 0,50 m, N = 1000 kN, M = 200 kN·m -> 132,9 kPa en u1 frente a 153,7 kPa de la Ec. 6.51 (-13,5 %,
del lado inseguro).

Ec. 6.51: v_Ed = V_Ed,red/(u d) · [1 + k · M_Ed · u /(V_Ed,red · W)], con k de la Tabla 6.1 y W como W1 pero para el
perímetro considerado. Oráculos escritos a mano, sin llamar al módulo.
"""
import math

import pytest

from foundationcalc.core.geometry import Column, RectangularFoundation
from foundationcalc.design.punching_shear import beta_con_momento, punching_shear_check

L, C, D, N = 3.0, 0.40, 0.50, 1000.0


def _zapata(lado=L):
    return RectangularFoundation(length=lado * 1000.0, width=lado * 1000.0, thickness=600.0)


def _pilar(lado=L, c1=C, c2=C):
    return Column(length=c1 * 1000.0, width=c2 * 1000.0, pos_x=lado * 500.0, pos_y=lado * 500.0)


def _check(**kw):
    return punching_shear_check(_zapata(), _pilar(), N, 30.0, 0.005, 0.005, D, **kw)


def test_beta_en_u1_es_el_de_la_ec_6_51_a_mano():
    # a = 2d = 1,0 m: u = 2(0,4+0,4) + 2 pi 1,0 = 7,8832 m ; A = 0,16 + 2·0,8·1,0 + pi = 4,9016 m2
    # V_red = 1000 (9 - 4,9016)/9 = 455,38 kN ; W1 = 0,4²/2 + 0,16 + 2·0,4·1 + 4·1² + pi·1·0,4 = 6,2966 m2 ; k = 0,60
    # beta = 1 + 0,60 · (200/455,38) · 7,8832/6,2966 = 1,3299 ; v_Ed = 1,3299 · 455,38/(7,8832 · 0,5) = 153,65 kPa
    a = 2.0 * D
    u = 2.0 * (C + C) + 2.0 * math.pi * a
    v_red = N * (L * L - (C * C + 2.0 * (C + C) * a + math.pi * a * a)) / (L * L)
    w1 = C ** 2 / 2.0 + C * C + 2.0 * C * a + 4.0 * a ** 2 + math.pi * a * C
    beta_mano = 1.0 + 0.60 * (200.0 / v_red) * u / w1
    assert beta_mano == pytest.approx(1.3299, abs=5e-4)
    assert beta_mano * v_red / (u * D) == pytest.approx(153.65, abs=0.05)
    assert beta_con_momento(C, C, a, v_red, Mx_kNm=0.0, My_kNm=200.0) == pytest.approx(beta_mano, rel=1e-12)


def test_sin_momento_el_resultado_es_identico_al_anterior():
    base = _check()
    cero = _check(Mx_kNm=0.0, My_kNm=0.0)
    assert cero.model_dump() == base.model_dump()
    assert base.beta == pytest.approx(1.15)           # beta de posicion del pilar interior, como antes


@pytest.mark.parametrize("kw", [{"My_kNm": 200.0}, {"My_kNm": -200.0}, {"Mx_kNm": 200.0}, {"Mx_kNm": -200.0}, {"Mx_kNm": 150.0, "My_kNm": 150.0}])
def test_con_momento_la_tension_y_la_utilizacion_suben(kw):
    base, con = _check(), _check(**kw)
    assert con.utilization > base.utilization * 1.05, (kw, base.utilization, con.utilization)
    assert con.beta > 1.15 and con.F_sd_ef == pytest.approx(con.beta * con.F_sd, rel=1e-9)


def test_el_perimetro_que_gobierna_usa_su_propia_fuerza_reducida():
    # En el perimetro critico publicado: tau_sd = beta(a) · F_sd(a) / (u(a) d), con beta(a) de la Ec. 6.51 en ESE a.
    r = _check(My_kNm=200.0)
    a = r.a_crit_m
    u = 2.0 * (C + C) + 2.0 * math.pi * a
    f = N * (L * L - (C * C + 2.0 * (C + C) * a + math.pi * a * a)) / (L * L)
    w = C ** 2 / 2.0 + C * C + 2.0 * C * a + 4.0 * a ** 2 + math.pi * a * C
    beta = max(1.0 + 0.60 * (200.0 / f) * u / w, 1.15)
    assert r.F_sd == pytest.approx(f, rel=1e-9) and r.beta == pytest.approx(beta, rel=1e-9)
    assert r.tau_sd == pytest.approx(beta * f / (u * D), rel=1e-9)


def test_un_momento_pequeno_no_baja_del_beta_de_posicion():
    # Con M muy pequeno la Ec. 6.51 daria beta ~ 1,00: no se publica menos que el beta de posicion usado hasta ahora (1,15).
    r = _check(My_kNm=1.0)
    assert r.beta == pytest.approx(1.15) and r.utilization == pytest.approx(_check().utilization, rel=1e-12)


def test_k_de_la_tabla_6_1_segun_la_direccion_del_momento():
    # Pilar 0,8 x 0,4 m: excentricidad en X (My) -> c1/c2 = 2 -> k = 0,70 ; en Y (Mx) -> c1/c2 = 0,5 -> k = 0,45
    a, v = 1.0, 500.0
    u = 2.0 * (0.8 + 0.4) + 2.0 * math.pi * a
    w_x = 0.8 ** 2 / 2.0 + 0.8 * 0.4 + 2.0 * 0.4 * a + 4.0 * a ** 2 + math.pi * a * 0.8
    w_y = 0.4 ** 2 / 2.0 + 0.4 * 0.8 + 2.0 * 0.8 * a + 4.0 * a ** 2 + math.pi * a * 0.4
    assert beta_con_momento(0.8, 0.4, a, v, Mx_kNm=0.0, My_kNm=100.0) == pytest.approx(1.0 + 0.70 * 0.2 * u / w_x, rel=1e-12)
    assert beta_con_momento(0.8, 0.4, a, v, Mx_kNm=100.0, My_kNm=0.0) == pytest.approx(1.0 + 0.45 * 0.2 * u / w_y, rel=1e-12)


@pytest.mark.parametrize("malo", [float("nan"), float("inf")])
def test_un_momento_no_finito_se_rechaza(malo):
    with pytest.raises(ValueError):
        _check(My_kNm=malo)


# --- La cadena de producción pasa al punzonamiento el momento que ya conoce ---

def _cadena(filas):
    from foundationcalc.integration.foundation_chain import foundation_chain_from_etabs
    return foundation_chain_from_etabs(filas, {"allowable_bearing_kPa": 200.0})


def test_la_cadena_no_descarta_el_momento_en_el_punzonamiento():
    sin = _cadena([{"joint": "C1", "case": "U", "Fz": 1500.0, "Mx": 0.0, "My": 0.0}])
    con = _cadena([{"joint": "C1", "case": "U", "Fz": 1500.0, "Mx": 0.0, "My": 600.0}])
    s, c = sin.design_summary["C1"], con.design_summary["C1"]
    assert c["e_x_m"] > 0.0 or c["e_y_m"] > 0.0, c
    p_sin, p_con = sin.punching_checks["C1"], con.punching_checks["C1"]
    assert p_sin.beta == pytest.approx(1.15)
    # Reproducción directa con el momento de la envolvente (n_max · e), el mismo criterio que la flexión de la cadena
    from foundationcalc.core.geometry import Column, RectangularFoundation
    L_, B_ = float(c["L_m"]), float(c["B_m"])
    n = float(c["N_max_kN"])
    directo = punching_shear_check(
        RectangularFoundation(length=L_ * 1000.0, width=B_ * 1000.0, thickness=500.0),
        Column(length=400.0, width=400.0, pos_x=L_ * 500.0, pos_y=B_ * 500.0),
        n, 30.0, 0.005, 0.005, 0.45,
        My_kNm=n * float(c["e_x_m"]), Mx_kNm=n * float(c["e_y_m"]),
    )
    assert p_con.model_dump() == directo.model_dump()
    assert p_con.beta > 1.15, (p_con.beta, c["e_x_m"], c["e_y_m"], s["L_m"], c["L_m"])
