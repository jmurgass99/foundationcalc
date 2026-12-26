"""Vuelco y deslizamiento con el CTE, convergencia de presiones y armado existente. Los valores esperados están desarrollados a mano."""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from foundationcalc.losas import Losa
from foundationcalc.losas.ejemplo import EJEMPLO
from foundationcalc.muros import CoeficientesMuro, Muro
from foundationcalc.zapatas import (
    Accion, Armado, Coeficientes, CombinacionDirecta, Estado, Estrato, Zapata, comprobar, dimensionar, memoria_pdf,
)
from foundationcalc.zapatas import calculo
from foundationcalc.zapatas.presiones import resolver

SUELO = Estrato(espesor=20, gamma=18, gamma_sat=20, phi=30, phi_cv=30, E=40)
G = Accion(nombre="G", tipo="G", N=300)
W = Accion(nombre="W", tipo="Q", categoria="viento", N=-100, My=80, Vx=40)


def zapata(**kw) -> Zapata:
    return Zapata(**(dict(Lx=2.5, Ly=2.5, h=0.6, D=0.6, pilar_x=0.4, pilar_y=0.4, estratos=[SUELO], acciones=[G, W]) | kw))


PESO = 2.5 * 2.5 * 0.6 * 25


def test_vuelco_cte_mayora_la_succion_en_vez_de_descontarla_del_peso():
    r = comprobar(zapata())
    dst = 1.8 * (80 + 40 * 0.6 + 100 * 1.25)
    stb = 0.9 * (300 + PESO) * 1.25
    assert r["vuelco_cte"].Ed == pytest.approx(dst) and r["vuelco_cte"].Rd == pytest.approx(stb)
    assert r["vuelco"].Ed == pytest.approx(1.5 * (80 + 40 * 0.6 + 100 * 1.25))          # EN 1997-1, como antes


def test_vuelco_cte_puede_fallar_donde_el_eurocodigo_cumple():
    z = zapata(acciones=[G, W.model_copy(update=dict(My=112))])
    r = comprobar(z)
    assert r["vuelco"].estado is Estado.CUMPLE and r["vuelco_cte"].estado is Estado.NO_CUMPLE and r.estado == "NO CUMPLE"


def test_vuelco_cte_variable_que_vuelca_y_estabiliza_a_la_vez():
    q = Accion(nombre="Q", tipo="Q", categoria="cubierta", N=50, My=100)
    c = comprobar(zapata(acciones=[G, q]))["vuelco_cte"]
    assert c.Ed == pytest.approx(1.8 * 100) and c.Rd == pytest.approx(0.9 * (300 + 50 + PESO) * 1.25)


def test_vuelco_cte_descuenta_el_agua_del_peso():
    c = comprobar(zapata(D=1.0, h=0.6, nivel_freatico=0.0, gamma_relleno=20))["vuelco_cte"]
    p = PESO + 0.4 * (2.5 ** 2 - 0.4 ** 2) * 20 - 9.81 * 1.0 * 2.5 ** 2
    assert c.Rd == pytest.approx(0.9 * (300 + p) * 1.25)


def test_deslizamiento_cte_a_mano():
    r = comprobar(zapata())
    V = 300 + PESO - 100
    assert r["deslizamiento_cte"].Ed == pytest.approx(40)
    assert r["deslizamiento_cte"].Rd == pytest.approx(V * math.tan(math.radians(30)) / 1.5)


@pytest.mark.parametrize("criterio,hay,falta", [("ec7", "vuelco", "vuelco_cte"), ("cte", "vuelco_cte", "vuelco")])
def test_criterio_seleccionable(criterio, hay, falta):
    r = comprobar(zapata(coeficientes=Coeficientes(criterio_equilibrio=criterio)))
    claves = {c.clave for c in r.comprobaciones}
    assert hay in claves and falta not in claves
    assert memoria_pdf(r)[:4] == b"%PDF"


def test_criterio_por_defecto_segun_la_obra():
    assert Coeficientes().criterio_equilibrio == Coeficientes.espana().criterio_equilibrio == "envolvente"
    assert Coeficientes.espana("otras").criterio_equilibrio == Coeficientes.recomendados_ec7().criterio_equilibrio == "ec7"


def test_combinaciones_ya_sumadas_no_dan_por_bueno_el_vuelco_cte():
    def con(My):
        cs = [CombinacionDirecta(nombre=t, tipo=t, N=300, My=My) for t in ("ELU", "EQU", "ELS-car", "ELS-cp")]
        return comprobar(zapata(acciones=[], combinaciones=cs))
    assert con(50)["vuelco_cte"].estado is Estado.NO_COMPROBADO
    assert con(300)["vuelco_cte"].estado is Estado.NO_CUMPLE


def test_muros_rechazan_el_criterio_que_no_aplican():
    with pytest.raises(ValidationError, match="CTE"):
        Muro(H=3, e_coronacion=.3, e_base=.3, puntera=.5, talon=1.5, canto=.4, relleno=SUELO, estratos=[SUELO],
             coeficientes=CoeficientesMuro(criterio_equilibrio="cte"))


# ---------------------------------------------------------------- presiones
@pytest.mark.parametrize("V,ex,ey,L", [
    (95.69685, -0.30707609498118277, -0.3049158619118602, 2.9), (50.628, -0.18157245002765265, 0.20894663032314134, 1.3),
    (168.3937, 0.483674908859417, -0.27782039945674925, 3.6), (300.1344, -1.511173485944963, 0.0008423976058725691, 3.25)])
def test_resolver_no_se_detiene_por_redondeo(V, ex, ey, L):
    p = resolver(V, ex, ey, L, L)
    n = 1000
    s = [((i + .5) / n - .5) * L for i in range(n)]
    import numpy as np
    X, Y = np.meshgrid(s, s, indexing="ij")
    q = np.maximum(p.a + p.b * X + p.c * Y, 0) * (L / n) ** 2
    assert q.sum() == pytest.approx(V, rel=3e-3)
    assert (q * X).sum() == pytest.approx(V * ex, abs=3e-3 * V * L) and (q * Y).sum() == pytest.approx(V * ey, abs=3e-3 * V * L)


def test_dimensionar_no_acepta_el_hormigon_sin_comprobar(monkeypatch):
    real = calculo.pr.resolver

    def falla_si_es_pequena(V, ex, ey, Lx, Ly, **k):
        if Lx < 3:
            raise ValueError("no converge el reparto de presiones")
        return real(V, ex, ey, Lx, Ly, **k)

    monkeypatch.setattr(calculo.pr, "resolver", falla_si_es_pequena)
    r = comprobar(zapata())
    assert all(r[k].estado is Estado.NO_COMPROBADO for k in ("flexion", "cortante", "punzonamiento"))
    r = dimensionar(zapata())
    assert r.zapata.Lx >= 3 and r.estado == "CUMPLE"


# ------------------------------------------------------------ armado existente
def test_numero_real_de_barras():
    z = zapata(armado_x=Armado(diametro=16, separacion=250, n=9), armado_y=Armado(diametro=16, separacion=250))
    a = {x.direccion: x for x in comprobar(z).armados if x.cara == "inferior"}
    assert a["X"].n_barras == 9 and a["X"].As == pytest.approx(9 * math.pi * 64)
    assert a["Y"].n_barras == math.ceil((2500 - 100 - 16) / 250) + 1 == 11
    with pytest.raises(ValidationError, match="no caben"):
        zapata(armado_x=Armado(diametro=16, separacion=250, n=12))
    with pytest.raises(ValidationError, match="sin número de barras"):
        Losa.model_validate(EJEMPLO.model_dump() | {"base_inferior": {"diametro": 16, "separacion": 200, "n": 10}})


def test_la_armadura_superior_que_falta_no_se_da_por_puesta():
    tira = [Accion(nombre="G", tipo="G", N=60), Accion(nombre="W", tipo="Q", categoria="viento", N=-70)]
    abajo = dict(armado_x=Armado(diametro=16, separacion=150), armado_y=Armado(diametro=16, separacion=150))
    base = dict(acciones=tira, Lx=2.5, Ly=2.5)
    nueva = comprobar(zapata(**base))
    assert sum(a.cara == "superior" for a in nueva.armados) == 2                         # zapata nueva: la propone
    r = comprobar(zapata(**base, **abajo))
    assert r["flexion_sup_x"].estado is Estado.NO_COMPROBADO and r["punzonamiento_sup"].estado is Estado.NO_COMPROBADO
    assert all(a.cara == "inferior" for a in r.armados) and r.estado != "CUMPLE"
    arriba = dict(armado_sup_x=Armado(diametro=16, separacion=150, n=16), armado_sup_y=Armado(diametro=16, separacion=150))
    r = comprobar(zapata(**base, **abajo, **arriba))
    assert r["flexion_sup_x"].estado is Estado.CUMPLE and r["cuantia_sup_x"].Rd == pytest.approx(16 * math.pi * 64 / 100)
    poca = dict(armado_sup_x=Armado(diametro=12, separacion=300), armado_sup_y=Armado(diametro=12, separacion=300))
    assert comprobar(zapata(**base, **abajo, **poca))["cuantia_sup_x"].estado is Estado.NO_CUMPLE
