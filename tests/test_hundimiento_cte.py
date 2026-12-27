"""CTE DB SE-C en hundimiento (zapatas, losas y muros) y en vuelco y deslizamiento de muros. Valores esperados desarrollados a mano."""

from __future__ import annotations

import math

import pytest

from foundationcalc.losas import comprobar_losa
from foundationcalc.losas.ejemplo import EJEMPLO
from foundationcalc.muros import CoeficientesMuro, Muro, comprobar_muro, memoria_muro_pdf
from foundationcalc.zapatas import Accion, Coeficientes, CombinacionDirecta, Estado, Estrato, Zapata, comprobar, memoria_pdf
from foundationcalc.zapatas import hundimiento_cte as hc
from foundationcalc.zapatas.modelo import TaludFrontal

T = math.tan(math.radians(30))
NQ = 3.0 * math.exp(math.pi * T)               # φ' = 30°: (1 + 0,5)/(1 - 0,5) = 3
NC, NG = (NQ - 1) / T, 1.5 * (NQ - 1) * T
ARENA = Estrato(nombre="Arena", espesor=30, gamma=18, gamma_sat=20, phi=30, phi_cv=30, E=40)
ARCILLA = Estrato(nombre="Arcilla", espesor=30, gamma=18, gamma_sat=20, cu=80, E=20)


def zapata(**kw) -> Zapata:
    return Zapata(**(dict(Lx=2.0, Ly=3.0, h=1.0, D=1.0, pilar_x=0.4, pilar_y=0.4, estratos=[ARENA],
                          acciones=[Accion(nombre="G", tipo="G", N=600), Accion(nombre="Q", tipo="Q", categoria="oficinas", N=300)]) | kw))


V = 900 + 2 * 3 * 1.0 * 25                     # 1.050 kN característicos


def test_factores_tabulados():
    assert (NQ, NC, NG) == pytest.approx((18.40, 30.14, 15.07), abs=0.01)
    r = hc.presion(2, 1e6, 100, 0, 0, 18, 18, 0, 30)
    assert (r["Nq"], r["Nc"], r["Ng"]) == pytest.approx((NQ, NC, NG))


def test_zapata_con_drenaje_a_mano():
    c = comprobar(zapata())["hundimiento_cte"]
    qh = 18 * NQ * (1 + 1.5 * T * 2 / 3) + 0.5 * 18 * 2 * NG * (1 - 0.3 * 2 / 3)
    assert (c.Ed, c.Rd, c.unidad) == (pytest.approx(V / 6), pytest.approx(qh / 3), "kPa")


def test_zapata_sin_drenaje_reduce_solo_la_cohesion():
    c = comprobar(zapata(estratos=[ARCILLA]))["hundimiento_cte"]
    assert c.Rd == pytest.approx(5.14 * 80 * (1 + 0.2 * 2 / 3) / 3 + 18)


@pytest.mark.parametrize("H,inclinada", [(100, False), (150, True)])
def test_zapata_con_horizontal_segun_el_lado_corto(H, inclinada):
    c = comprobar(zapata(acciones=[Accion(nombre="G", tipo="G", N=900, Vx=H)]))["hundimiento_cte"]
    B = 2 - 2 * H * 1.0 / V                    # Vx actúa en la cara superior de la zapata, a h = 1 m de la base
    t = H / V if inclinada else 0.0
    iq, ig = (1 - 0.7 * t) ** 3, (1 - t) ** 3
    qh = 18 * NQ * (1 + 1.5 * T * B / 3) * iq + 0.5 * 18 * B * NG * (1 - 0.3 * B / 3) * ig
    assert c.Ed == pytest.approx(V / (3 * B)) and c.Rd == pytest.approx(qh / 3)


def test_zapata_con_agua_usa_efectivas_con_drenaje():
    c = comprobar(zapata(nivel_freatico=0.0))["hundimiento_cte"]
    g = 20 - 9.81
    qh = g * NQ * (1 + 1.5 * T * 2 / 3) + 0.5 * g * 2 * NG * 0.8
    assert c.Ed == pytest.approx(V / 6 - 9.81, rel=1e-3) and c.Rd == pytest.approx(qh / 3, rel=1e-3)


def test_talud_y_cohesion():
    xi = 10.0
    tq = 1 - math.sin(math.radians(2 * xi))
    tc = math.exp(-2 * math.radians(xi) * T)
    r = hc.presion(2, 2e6, 100, 0, 0, 18, 18, 5, 30, xi=xi)
    assert r["rc"] == pytest.approx(5 * NC * tc, rel=1e-5) and r["rq"] == pytest.approx((18 * NQ + 18 * NG) * tq, rel=1e-5)
    assert hc.presion(2, 2e6, 100, 0, 0, 18, 18, cu=80, xi=xi)["rc"] == pytest.approx(80 * (5.14 - 2 * math.radians(xi)), rel=1e-5)
    assert hc.presion(2, 2e6, 100, 0, 0, 18, 18, 5, 30, xi=5)["tq"] == 1


def test_inclinacion_sin_drenaje():
    r = hc.presion(2, 3, 1000, 150, 0, 18, 18, cu=80)
    assert r["ic"] == pytest.approx(0.5 * (1 + math.sqrt(1 - 150 / 480)))
    assert hc.presion(2, 3, 1000, 99, 0, 18, 18, cu=80)["ic"] == 1


def test_q_Rk_se_divide_por_tres_con_acciones_caracteristicas():
    r = comprobar(zapata(q_Rk=600))
    assert r["q_Rk_cte"].Ed == pytest.approx(V / 6) and r["q_Rk_cte"].Rd == pytest.approx(200)
    assert r["q_Rk"].Rd == pytest.approx(600 / 2.15)


def test_puede_fallar_donde_el_eurocodigo_cumple():
    # Con mucha carga permanente, 1,35·2,15 = 2,90 no llega a 3
    r = comprobar(zapata(q_Rk=515, acciones=[Accion(nombre="G", tipo="G", N=900)]))
    assert r["q_Rk"].estado is Estado.CUMPLE and r["q_Rk_cte"].estado is Estado.NO_CUMPLE and r.estado == "NO CUMPLE"


def test_estrato_profundo_a_mano():
    firme = ARENA.model_copy(update=dict(espesor=4.0, phi=38))
    c = comprobar(zapata(estratos=[firme, ARCILLA]))["hundimiento_profundo_cte"]
    B, L = 2 + 3, 3 + 3                        # techo a 4 m, 3 m bajo la base
    ds = (V - 18 * 6) / (B * L)
    assert c.Ed == pytest.approx(ds) and c.Rd == pytest.approx(5.14 * 80 * (1 + 0.2 * B / L) / 3)


def test_si_falta_un_dato_no_se_da_por_bueno():
    r = comprobar(zapata(estratos=[Estrato(espesor=30, gamma=18, E=40)]))
    assert r["hundimiento_cte"].estado is Estado.NO_COMPROBADO and r.estado != "CUMPLE"
    cs = [CombinacionDirecta(nombre=t, tipo=t, N=900) for t in ("ELU", "EQU")]
    assert comprobar(zapata(acciones=[], combinaciones=cs))["hundimiento_cte"].estado is Estado.NO_COMPROBADO


@pytest.mark.parametrize("criterio,cte,ec7", [("envolvente", True, True), ("cte", True, False), ("ec7", False, True)])
def test_criterio_seleccionable(criterio, cte, ec7):
    r = comprobar(zapata(q_Rk=900, coeficientes=Coeficientes(criterio_equilibrio=criterio)))
    m = comprobar_muro(muro(q_Rk=900, coeficientes=CoeficientesMuro(criterio_equilibrio=criterio)))
    for x in (r, m):
        claves = {c.clave for c in x.comprobaciones}
        assert {"hundimiento", "q_Rk", "vuelco", "deslizamiento"} <= claves if ec7 else not {"hundimiento", "q_Rk", "vuelco", "deslizamiento"} & claves
        nuevas = {"hundimiento_cte", "q_Rk_cte", "vuelco_cte", "deslizamiento_cte"}
        assert nuevas <= claves if cte else not nuevas & claves
        assert {"excentricidad"} <= claves
    assert memoria_pdf(r)[:4] == memoria_muro_pdf(m)[:4] == b"%PDF"


def test_losa_como_zapata_unica():
    r = comprobar_losa(EJEMPLO)
    assert r["hundimiento_cte"].estado is Estado.CUMPLE and r["hundimiento_cte"].Ed > 0


# ------------------------------------------------------------------- muros
def muro(**k) -> Muro:
    return Muro(**(dict(H=4.0, e_coronacion=0.30, e_base=0.30, puntera=0.70, talon=2.0, canto=0.50, sobrecarga=10.0,
                        relleno=Estrato(nombre="Relleno", espesor=10, gamma=18, gamma_sat=20, phi=30), tipo_relleno="granular", estratos=[ARENA]) | k))


GRAVA = Estrato(nombre="Grava", espesor=30, gamma=20, phi=36, E=60)
KA, B = 1 / 3, 3.0
PG, PQ = KA * 18 * 4.5 ** 2 / 2, KA * 10 * 4.5
PESOS = [(0.3 * 4 * 25, 0.85), (3 * 0.5 * 25, 1.5), (2 * 4 * 18, 2.0)]
N = sum(w for w, _ in PESOS)
MV, ME = PG * 1.5 + PQ * 2.25, sum(w * x for w, x in PESOS)


def test_vuelco_de_muro_a_mano():
    c = comprobar_muro(muro())["vuelco_cte"]
    assert c.Ed == pytest.approx(1.8 * MV) and c.Rd == pytest.approx(0.9 * ME)


def test_deslizamiento_de_muro_a_mano():
    c = comprobar_muro(muro())["deslizamiento_cte"]
    assert c.Ed == pytest.approx(PG + PQ) and c.Rd == pytest.approx(N * math.tan(math.radians(22.5)) / 1.5)


def test_deslizamiento_de_muro_con_pasivo_a_mano():
    # Terreno de delante rebajado un 10 % de lo que contiene; Kp con el mismo ángulo que δ
    h, kp = 1.0 - 0.35, math.tan(math.radians(45 + 22.5 / 2)) ** 2
    n = N + 0.7 * 0.5 * 18
    c = comprobar_muro(muro(pasivo=True, tierras_puntera=0.5))["deslizamiento_cte"]
    assert c.Rd == pytest.approx((n * math.tan(math.radians(22.5)) + 0.6 * kp * 18 * h ** 2 / 2) / 1.5)


def test_hundimiento_de_muro_a_mano():
    c = comprobar_muro(muro())["hundimiento_cte"]
    peor = 0.0
    for n, me in ((N, ME), (N + 20, ME + 20 * 2.0)):
        b = 2 * (me - MV) / n                  # ancho equivalente, el doble de la distancia a la puntera
        t = (PG + PQ) / n
        qh = 18 * 0.5 * NQ * (1 - 0.7 * t) ** 3 + 0.5 * 18 * b * NG * (1 - t) ** 3
        peor = max(peor, n / b / (qh / 3))
    assert c.aprovechamiento == pytest.approx(peor, rel=2e-3)


def test_vuelco_de_muro_con_agua_a_mano():
    m = muro(agua_trasdos=2.0, agua_delante=1.0, tierras_puntera=0.5)
    c = comprobar_muro(m)["vuelco_cte"]
    w = 9.81
    # Empuje de tierras: seco hasta 2,5 m de profundidad, sumergido debajo; más el de la sobrecarga
    s1, s2 = KA * 18 * 2.5, KA * (18 * 2.5 + (20 - w) * 2)
    tierra = s1 * 2.5 / 2 * (2 + 2.5 / 3) + s1 * 2 * 1 + (s2 - s1) * 2 / 2 * 2 / 3
    neto = w * 2 ** 3 / 6 - w * 1 ** 3 / 6
    # De la subpresión trapecial, lo que pasa de 1 m vuelca: triángulo de 0 en la puntera a 1 m de agua en el talón
    exceso = w * 1 * 3 / 2 * 2.0
    # Tierras sobre el talón: 1,5 m saturados
    pesos = PESOS[0][0] * 0.85 + PESOS[1][0] * 1.5 + 2 * (2.5 * 18 + 1.5 * 20) * 2.0 + 0.7 * 0.5 * 18 * 0.35
    assert c.Ed == pytest.approx(1.8 * (tierra + PQ * 2.25 + neto + exceso), rel=1e-3)
    assert c.Rd == pytest.approx(0.9 * (pesos - w * 1 * 3 * 1.5), rel=1e-3)


def test_muro_sobre_arcilla():
    r = comprobar_muro(muro(estratos=[ARCILLA]))
    peor = 0.0
    for n, me in ((N, ME), (N + 20, ME + 40)):
        b = 2 * (me - MV) / n
        ic = 0.5 * (1 + math.sqrt(1 - (PG + PQ) / (b * 80)))
        peor = max(peor, n / b / (5.14 * 80 * ic / 3 + 9))
    assert r["hundimiento_cte"].aprovechamiento == pytest.approx(peor, rel=2e-3)
    b = 2 * (ME - MV) / N
    assert r["deslizamiento_cte"].Rd == pytest.approx(min(b * 80 / 1.5, 0.4 * N), rel=2e-3)


def test_muro_sin_datos_de_resistencia():
    r = comprobar_muro(muro(estratos=[Estrato(espesor=30, gamma=18, E=40)]))
    assert r["hundimiento_cte"].estado is r["deslizamiento_cte"].estado is Estado.NO_COMPROBADO
    assert comprobar_muro(muro(estratos=[Estrato(espesor=30, gamma=18, E=40)], q_Rk=900))["q_Rk_cte"].Rd == pytest.approx(300)


def test_relleno_con_cohesion_nunca_cumple_el_cte():
    claves = ("vuelco_cte", "deslizamiento_cte", "hundimiento_cte", "q_Rk_cte")
    limo = Estrato(nombre="Limo", espesor=10, gamma=18, phi=30, c=8)
    r = comprobar_muro(muro(relleno=limo, talon=2.6, q_Rk=900))
    assert all(r[k].estado is Estado.NO_COMPROBADO for k in claves) and r.estado == "INCOMPLETO"
    assert comprobar_muro(muro(relleno=limo, sobrecarga=80.0))["deslizamiento_cte"].estado is Estado.NO_CUMPLE
    solo_ec7 = comprobar_muro(muro(relleno=limo, coeficientes=CoeficientesMuro.espana("otras")))
    assert not any(c.clave.endswith("_cte") for c in solo_ec7.comprobaciones)


@pytest.mark.parametrize("cambio", [
    dict(tipo_relleno="fino"), dict(tipo_relleno=None),
    dict(relleno=Estrato(nombre="Limo", espesor=10, gamma=18, phi=30, cu=40)),            # se declara granular, pero tiene cu
])
def test_relleno_arcilloso_o_sin_declarar_con_c_cero_nunca_cumple_el_cte(cambio):
    """Antes, un limo con c' = 0 daba CUMPLE (auditoría, punto 37)."""
    base = dict(talon=2.6, q_Rk=900, estratos=[GRAVA])
    bueno, r = comprobar_muro(muro(**base)), comprobar_muro(muro(**(base | cambio)))
    claves = [c.clave for c in bueno.comprobaciones if c.clave.endswith("_cte")]
    assert bueno.estado == "CUMPLE" and {"vuelco_cte", "deslizamiento_cte", "hundimiento_cte", "q_Rk_cte"} <= set(claves)
    assert all(r[k].estado is Estado.NO_COMPROBADO for k in claves) and r.estado == "INCOMPLETO"
    assert any("empuje activo" in a for a in r.avisos) and not any("empuje activo" in a for a in bueno.avisos)
    assert comprobar_muro(muro(**(base | cambio | dict(sobrecarga=300.0)))).estado == "NO CUMPLE"        # lo que falla sigue fallando
    ec7 = comprobar_muro(muro(**(base | cambio | dict(coeficientes=CoeficientesMuro.espana("otras")))))
    assert ec7.estado == "CUMPLE" and any("empuje activo" in a for a in ec7.avisos)


def test_un_muro_guardado_sin_tipo_de_relleno_se_abre_y_queda_incompleto():
    m = muro(talon=2.6, estratos=[GRAVA])
    viejo = m.model_dump(mode="json", exclude={"tipo_relleno"})
    r = comprobar_muro(Muro.model_validate(viejo))
    assert r.estado == "INCOMPLETO" and "Falta el tipo de suelo del relleno" in r["vuelco_cte"].detalle
    assert comprobar_muro(Muro.model_validate(viejo | {"tipo_relleno": "granular"})).estado == "CUMPLE"


def test_muro_con_talud_delante_resiste_menos():
    def Rd(**k):
        return comprobar_muro(muro(**k))["hundimiento_cte"].Rd
    assert Rd(talud_frontal=TaludFrontal(beta=20, berma=0.5, altura=5)) < Rd()


def test_criterio_por_defecto_segun_la_obra():
    assert CoeficientesMuro().criterio_equilibrio == "envolvente" and CoeficientesMuro.espana("otras").criterio_equilibrio == "ec7"


def test_vuelco_contrastado_con_llorens():
    """J. Llorens, «Murs de contenció» (UPC), ejemplo 1: momentos de 4,53 y 13,86 mT/m, cociente 3,06."""
    m = muro(H=2.5, canto=0.60, puntera=0.70, talon=1.20)
    c = comprobar_muro(m)["vuelco_cte"]
    assert 2 * c.Rd / c.Ed == pytest.approx(3.06, rel=0.02)
