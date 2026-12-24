"""Muro en ménsula: contraste a mano y con un ejemplo publicado."""
import math

import pytest

from foundationcalc.codes.eurocode7 import DesignApproach, LimitState, NationalAnnex
from foundationcalc.core.material import Concrete
from foundationcalc.core.soil import SoilLayer
from foundationcalc.design.retaining_wall import (
    CantileverWallDesigner, CantileverWallGeometry, RetainingWallLoading, WallActionResult,
)

KA30 = 1.0 / 3.0


def muro(q=0.0, agua=0.0, agua_delante=0.0, talud=0.0, sat=21.0, base=None, drenado=True, **kw):
    """H = 5 m, alzado 0,30/0,50, puntera 0,8, talón 2,2, zapata 0,5: B = 3,5 m."""
    geo = CantileverWallGeometry(H=5.0, stem_top=0.30, stem_bottom=0.50, toe=0.8, heel=2.2,
                                 base_thickness=0.5, embedment_front=0.5)
    rel = SoilLayer(thickness=10, friction_angle=30.0, unit_weight=19.0, saturated_unit_weight=sat)
    cim = base or SoilLayer(thickness=10, friction_angle=32.0, unit_weight=19.0, saturated_unit_weight=20.0)
    load = RetainingWallLoading(backfill=rel, foundation_soil=cim, surcharge_q=q, water_height=agua,
                                water_height_front=agua_delante, backfill_slope_deg=talud,
                                use_coulomb=False, drained_design=drenado)
    return CantileverWallDesigner(geo, load, Concrete(fck=30), **kw)


# Pesos característicos (kN/m) y brazos a la puntera, a mano
W_BASE, X_BASE = 3.5 * 0.5 * 25.0, 1.75
W_ALZ, X_ALZ = 0.4 * 5.0 * 25.0, (0.3 * 1.15 + 0.1 * (0.8 + 0.4 / 3)) / 0.4   # rectángulo de 0,30 en el trasdós y triángulo delante
W_REL, X_REL = 2.2 * 5.0 * 19.0, 2.4
W_PUN, X_PUN = 0.8 * 0.5 * 19.0, 0.4
PESOS = W_BASE + W_ALZ + W_REL + W_PUN
M_PESOS = W_BASE * X_BASE + W_ALZ * X_ALZ + W_REL * X_REL + W_PUN * X_PUN


@pytest.mark.parametrize("q", [0.0, 10.0, 20.0])
def test_deslizamiento_sin_sobrecarga_favorable(q):
    """La sobrecarga solo empuja: no suma peso ni rozamiento."""
    r = muro(q=q).check()
    H = 1.35 * 0.5 * KA30 * 19 * 5.5 ** 2 + 1.5 * KA30 * q * 5.5
    R = PESOS * math.tan(math.radians(32)) / 1.10
    assert r.sliding_utilization == pytest.approx(H / R, rel=1e-9)
    assert all(c[0] != "surcharge_heel" for c in r.actions.qty_components)


def test_hundimiento_a_mano_con_anejo_espanol():
    """Peor de los cuatro casos (pesos × 1,0/1,35, sobrecarga encima o no), γR;v = 2,15, muro indefinido."""
    q = 20.0
    H = 1.35 * 0.5 * KA30 * 19 * 5.5 ** 2 + 1.5 * KA30 * q * 5.5
    M = 1.35 * 0.5 * KA30 * 19 * 5.5 ** 3 / 3 + 1.5 * KA30 * q * 5.5 ** 2 / 2
    t = math.tan(math.radians(32))
    Nq = math.exp(math.pi * t) * math.tan(math.radians(61)) ** 2
    Ng = 2 * (Nq - 1) * t
    us = []
    for g in (1.0, 1.35):
        for s in (0.0, 1.5 * q * 2.2):
            V = g * PESOS + s
            B = 2 * (g * M_PESOS + s * X_REL - M) / V        # B' = 2·x_R con la resultante hacia la puntera
            i = 1 - H / V
            qu = 19 * 1.0 * Nq * i ** 2 + 0.5 * 19 * B * Ng * i ** 3
            us.append(V / B / (qu / 2.15))
    r = muro(q=q).check()
    assert r.gamma_Rv == 2.15
    assert r.bearing_utilization == pytest.approx(max(us), rel=0.01)
    assert not r.all_ok                                       # antes, con γR;v = 1,40 y q favorable, daba menos


def test_da2_estrella_a_mano():
    """DA-2*: B' e inclinación con acciones características y coeficientes en el efecto V."""
    q = 10.0
    t = math.tan(math.radians(32))
    Nq = math.exp(math.pi * t) * math.tan(math.radians(61)) ** 2
    H = 0.5 * KA30 * 19 * 5.5 ** 2 + KA30 * q * 5.5
    M = 0.5 * KA30 * 19 * 5.5 ** 3 / 3 + KA30 * q * 5.5 ** 2 / 2
    us = []
    for s in (0.0, q * 2.2):
        V = PESOS + s
        B = 2 * (M_PESOS + s * X_REL - M) / V
        i = 1 - H / V
        qu = 19 * Nq * i ** 2 + 0.5 * 19 * B * 2 * (Nq - 1) * t * i ** 3
        us.append((1.35 * PESOS + 1.5 * s) / B / (qu / 2.15))
    r = muro(q=q, design_approach=DesignApproach.DA2_STAR).check()
    assert r.bearing_utilization == pytest.approx(max(us), rel=0.01)
    assert r.bearing_utilization < muro(q=q).check().bearing_utilization


def test_coeficientes_de_cada_anejo():
    base = muro(q=10.0).check()
    otras = muro(q=10.0, structure_type="other").check()
    eu = muro(q=10.0, annex=NationalAnnex.EU_RECOMMENDED).check()
    assert (base.gamma_Rv, otras.gamma_Rv, eu.gamma_Rv) == (2.15, 1.85, 1.40)
    assert base.bearing_utilization / eu.bearing_utilization == pytest.approx(2.15 / 1.40, rel=1e-9)
    with pytest.raises(ValueError):
        muro(structure_type="edificio")


def test_agua_en_el_trasdos_a_mano():
    """Agua a 3 m sobre la base: subpresión triangular, empuje con γ' = 21 − 9,81 y agua en el alzado."""
    hw, g1 = 3.0, 21 - 9.81
    d = muro(agua=hw)
    top = KA30 * 19 * 2.5
    P = 0.5 * top * 2.5 + top * hw + 0.5 * KA30 * g1 * hw ** 2
    M = 0.5 * top * 2.5 * (hw + 2.5 / 3) + top * hw * hw / 2 + 0.5 * KA30 * g1 * hw ** 3 / 3
    Pw = 0.5 * 9.81 * hw ** 2
    U = 0.5 * 9.81 * hw * 3.5
    pesos = PESOS + 2.2 * 2.5 * (21 - 19)                      # 2,5 m de relleno saturado sobre el talón
    a = d._factored_actions()
    assert a.H_d == pytest.approx(1.35 * (P + Pw), rel=1e-9)
    assert a.V_d == pytest.approx(pesos - 1.35 * U, rel=1e-9)
    assert a.M_dst == pytest.approx(1.35 * (M + Pw * 1.0 + U * 2 / 3 * 3.5), rel=1e-9)
    # Alzado: el agua sube 2,5 m sobre la cara superior de la zapata
    h = 2.5
    Ms = 0.5 * top * 2.5 * (h + 2.5 / 3) + top * h * h / 2 + 0.5 * KA30 * g1 * h ** 3 / 3 + 9.81 * h ** 3 / 6
    assert d.check().M_stem_base == pytest.approx(1.35 * Ms, rel=1e-9)
    assert d.check().sliding_utilization > muro().check().sliding_utilization * 1.5


def test_agua_a_los_dos_lados():
    """Mismo nivel: sin empuje neto de agua, subpresión uniforme."""
    d = muro(agua=1.0, agua_delante=1.0)
    assert d._water_thrust()[0] == 0.0
    U, x = d._uplift()
    assert (U, x) == (pytest.approx(9.81 * 3.5), pytest.approx(1.75))
    with pytest.raises(ValueError):
        muro(agua=1.0, agua_delante=2.0)


def test_sin_peso_saturado_el_empuje_queda_del_lado_seguro():
    con, sin = muro(agua=3.0), muro(agua=3.0, sat=None)
    assert sin._factored_actions().H_d > con._factored_actions().H_d
    assert any("saturado" in a for a in sin.check().avisos)


@pytest.mark.parametrize("kw", [{}, {"q": 20.0}, {"agua": 3.0}, {"talud": 15.0, "q": 10.0}])
def test_equilibrio_vertical_de_la_zapata_en_cada_caso(kw):
    """Cortante de talón y puntera + franja bajo el alzado = 0 (diagrama integrado aparte)."""
    d = muro(**kw)
    for c in d._cases():
        a = d._factored_actions(*c)
        if abs(a.e_x) > 3.5 / 6:
            continue
        s = d._slab_forces(a, *c)
        x = 1.05                                             # presión media lineal bajo el alzado
        r = a.V_d / 3.5 * (1 + 12 * a.e_x * (1.75 - x) / 3.5 ** 2) + c[1] * d._uplift_pressure(x)
        franja = 0.5 * r - c[0] * (W_ALZ + 0.5 * 0.5 * 25.0)
        assert s["V_toe"] + franja == pytest.approx(s["V_heel"], rel=1e-6)


def test_deslizamiento_sin_drenaje():
    """min(cu·B'/γR;h, 0,4·V); antes usaba φ' aunque se pidiera cálculo sin drenaje."""
    arc = SoilLayer(thickness=10, friction_angle=25.0, undrained_shear_strength=60.0, unit_weight=19.0)
    r = muro(base=arc, drenado=False).check()
    H = 1.35 * 0.5 * KA30 * 19 * 5.5 ** 2
    B = 2 * (M_PESOS - H * 5.5 / 3) / PESOS
    assert r.sliding_H_Rd == pytest.approx(min(60 * B / 1.10, 0.4 * PESOS), rel=1e-9)


def test_resultante_fuera_de_la_base_no_cumple():
    r = muro(q=300.0).check()
    assert r.bearing_utilization == math.inf and not r.all_ok


def test_pasivo_del_anejo_espanol():
    sin, con = muro().check(), muro(include_passive_in_front=True).check()
    h = 1.0 - 0.1 * 4.5                                      # §9.3.2.2: terreno rebajado un 10 %
    Pp = 0.5 * 19 * h ** 2 * math.tan(math.radians(61)) ** 2
    assert con.sliding_H_Rd - sin.sliding_H_Rd == pytest.approx(Pp / 2.0, rel=1e-9)


# ---------------------------------------------------------------------------
# Ejemplo publicado: Maplesoft, «T-shaped Gravity Wall Design - EN1997»
# (hoja de Maple Flow basada en los ejemplos resueltos de Eurocódigo 7).
# H = 6 m, zapata 3,9 × 0,8 m, puntera 0,95, alzado 0,7, talud 20°, φ = 32,5°, γ = 19, q = 5 kPa.
# ---------------------------------------------------------------------------
PUBLICADO = {
    # Ka, empuje de tierras, de sobrecarga, H_Ed, N_Ed, momento de vuelco de las tierras (neto de su vertical)
    DesignApproach.DA1_C1: (0.365, 271.396, 20.831, 274.604, 716.904, 285.674),
    DesignApproach.DA1_C2: (0.486, 268.229, 24.088, 274.689, 556.983, 282.340),
}


def _publicado(da):
    geo = CantileverWallGeometry(H=6.0, stem_top=0.7, stem_bottom=0.7, toe=0.95, heel=2.25,
                                 base_thickness=0.8, embedment_front=0.0)
    s = SoilLayer(thickness=10, friction_angle=32.5, unit_weight=19.0)
    load = RetainingWallLoading(backfill=s, foundation_soil=s, surcharge_q=5.0, backfill_slope_deg=20.0)
    return CantileverWallDesigner(geo, load, Concrete(fck=30), design_approach=da)


@pytest.mark.parametrize("da", list(PUBLICADO))
def test_ejemplo_publicado_acciones(da):
    Ka, Eg, Eq, H, V, Mg = PUBLICADO[da]
    d = _publicado(da)
    pf = d._pf(LimitState.GEO)
    gG, gQ = pf.actions.gamma_G_unfav, pf.actions.gamma_Q_unfav
    tp = d._active_thrust_parts(pf.soil.gamma_phi, pf.soil.gamma_c)
    c20 = math.cos(math.radians(20))
    assert tp["K"] == pytest.approx(Ka, abs=6e-4)
    assert gG * tp["P_h_earth"] / c20 == pytest.approx(Eg, rel=1e-4)
    assert gQ * tp["P_h_surch"] / c20 == pytest.approx(Eq, rel=1e-4)
    a = d._factored_actions(gG, 0.0, False)                    # la hoja toma los pesos con γ_G desfavorable
    assert (a.H_d, a.V_d) == (pytest.approx(H, rel=1e-4), pytest.approx(V, rel=1e-4))
    assert gG * (tp["P_h_earth"] * tp["z_earth"] - tp["P_v_earth"] * 3.9) == pytest.approx(Mg, rel=1e-4)
    # El momento de la sobrecarga no se contrasta: la hoja lo aplica a H/3 y la presión uniforme actúa a H/2.
    assert tp["z_surch"] == pytest.approx(7.619 / 2, rel=1e-4)
    pesos = {n: (W, W * x) for n, W, x in d._self_weight_components()}
    assert pesos["stem"] == pytest.approx((105.0, 136.5), rel=1e-6)
    assert pesos["base"] == pytest.approx((78.0, 152.1), rel=1e-6)
    relleno = pesos["backfill_heel"][0] + pesos["backfill_slope"][0]
    assert relleno == pytest.approx(274.005, rel=1e-5)


@pytest.mark.parametrize("da,V,H,e,q_u", [
    (DesignApproach.DA1_C1, 716.904, 274.604, 0.889, 284.488),
    (DesignApproach.DA1_C2, 556.983, 274.689, 0.585, 93.596),
])
def test_ejemplo_publicado_hundimiento(da, V, H, e, q_u):
    """Con el V, H y e que publica la hoja, la misma resistencia unitaria."""
    a = WallActionResult(V_d=V, H_d=H, M_dst=0, M_stb=0, x_R=0, e_x=e)
    assert _publicado(da)._bearing(a)[1] == pytest.approx(q_u, rel=5e-3)
