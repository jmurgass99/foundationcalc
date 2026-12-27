"""Losas de cimentación: placa y terreno frente a soluciones cerradas, y comprobaciones a mano."""

import math

import numpy as np
import pytest

from foundationcalc.losas import Apoyo, Armado, CargaApoyo, Estrato, Hipotesis, Losa, comprobar_losa, dimensionar_canto
from foundationcalc.losas import calculo as lc
from foundationcalc.losas.ejemplo import EJEMPLO
from foundationcalc.losas.placa import Placa, Suelo, flexibilidad

ARCILLA = Estrato(nombre="Arcilla", espesor=20, gamma=20, gamma_sat=21, phi=26, c=10, cu=100, E=30)


def losa(**kw):
    """Losa de 8 × 8 m con un pilar centrado."""
    d = dict(Lx=8, Ly=8, h=1.0, D=1.0, ks=20000, apoyos=[Apoyo(nombre="P", x=4, y=4, bx=0.5, by=0.5)],
             hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="P", N=2000)]),
                        Hipotesis(nombre="Q", tipo="Q", categoria="oficinas", cargas=[CargaApoyo(apoyo="P", N=600)])],
             estratos=[ARCILLA], malla=0.5)
    return Losa(**{**d, **kw})


@pytest.fixture(scope="module")
def base():
    return comprobar_losa(losa())


# ------------------------------------------------------ placa y terreno
def rigidez(E, h):
    return E * h ** 3 / 12 / (1 - 0.2 ** 2)


def test_viga_flotante_de_hetenyi():
    """Franja con carga lineal centrada: w = Pλ/2k y M = P/4λ (viga larga)."""
    E, h, k, P = 30e6, 0.5, 30000.0, 500.0
    lam = (k / (4 * E * h ** 3 / 12)) ** 0.25
    L = 12 / lam
    p = Placa(L, 1.0, h, E, 121, 2)
    w, f = Suelo.balasto("k", p, k).lineal(p.huella(L / 2, 0.5, 1e-3, 1.0, P, 0, 0))
    assert f.sum() == pytest.approx(P)
    assert w.max() == pytest.approx(P * lam / 2 / k, rel=0.03)              # el cortante suma algo de flecha
    M = (p.B @ w).reshape(p.ne, 5)[:, 0].reshape(2, -1).mean(axis=0)
    x = (np.arange(121) + 0.5) * p.dx - L / 2
    i = 60 + int(round(0.6 / p.dx))
    lx = lam * abs(x[i])
    assert M[i] == pytest.approx(P / 4 / lam * math.exp(-lx) * (math.cos(lx) - math.sin(lx)), rel=0.03)
    assert M[60] > 0                                                        # tracción abajo, bajo la carga


def test_placa_infinita_sobre_balasto_y_sobre_medio_elastico():
    """w0 = P·l²/8D (Hertz-Westergaard) y w0 = P·l²/(3√3·D) (Hogg)."""
    E, h, P = 30e6, 0.5, 1000.0
    D = rigidez(E, h)
    for tipo in ("balasto", "elastico"):
        if tipo == "balasto":
            k = 2000.0
            l = (D / k) ** 0.25
        else:
            Es = 5e3
            l = (2 * D / Es) ** (1 / 3)                                     # con ν = 0 del terreno
        L = 12 * l
        p = Placa(L, L, h, E, 30, 30)
        s = Suelo.balasto("", p, k) if tipo == "balasto" else Suelo.elastico(
            "", p, flexibilidad(30, 30, p.dx, p.dy, [(0, 1000 * l, Es)]))
        w, f = s.lineal(p.huella(L / 2, L / 2, 0.3, 0.3, P, 0, 0))
        assert f.sum() == pytest.approx(P)
        assert w.max() == pytest.approx(P * l ** 2 / D / (8 if tipo == "balasto" else 3 * math.sqrt(3)), rel=0.02)


def test_medio_elastico_carga_flexible_y_losa_rigida():
    """Cuadrado de 10 m sobre semiespacio con ν = 0: centro 1,122·qB/E; rígida, 0,88·qB/E."""
    F = flexibilidad(20, 20, 0.5, 0.5, [(0, 20000, 1e4)])
    assert np.allclose(F, F.T)
    assert F.sum(axis=1).max() * 1e4 / 10 == pytest.approx(1.122, rel=0.01)
    p = Placa(10, 10, 8, 3e9, 20, 20)
    w, _ = Suelo.elastico("", p, F).lineal(p.uniforme())
    assert w.mean() * 1e4 / 10 == pytest.approx(0.88, rel=0.02)
    assert np.ptp(w) < 1e-3 * w.mean()


def test_despegue_de_una_losa_rigida():
    """e = 2 m > L/6: contacto en 3·(L/2 − e) y presión triangular."""
    p = Placa(6, 6, 3, 3e8, 24, 24)
    s = Suelo.balasto("", p, 2e4)
    F = p.huella(3, 3, 0.4, 0.4, 1000, 0, 2000)
    w, f, ok = s.contacto(*s.lineal(F))
    assert ok and f.min() >= -1e-6
    assert f.sum() == pytest.approx(1000) and (f @ p.xc) == pytest.approx(5000)
    assert (f > 0).mean() == pytest.approx(3 / 6, abs=0.03)
    q_borde = 2 * 1000 / (3 * 6)
    assert f.max() / p.a == pytest.approx(q_borde * (1 - p.dx / 2 / 3), rel=0.01)
    assert not s.contacto(*s.lineal(p.huella(3, 3, 0.4, 0.4, 1000, 0, 3100)))[2]     # vuelca
    assert not s.contacto(*s.lineal(-p.uniforme()))[2]                                # se levanta


def test_momentos_en_equilibrio_con_cargas_y_presiones():
    """La integral de Mx en una sección completa es el momento de las fuerzas de un lado."""
    p = Placa(8, 6, 0.6, 3e7, 32, 24)
    for s in (Suelo.balasto("", p, 2e4), Suelo.elastico("", p, flexibilidad(32, 24, p.dx, p.dy, [(0, 15, 3e4)]))):
        w, f = s.lineal(p.huella(2.0, 2.0, 0.5, 0.5, 1500, 0, 0) + p.huella(6.0, 4.5, 0.5, 0.5, 900, 0, 0))
        j = 16
        M = (p.B @ w).reshape(24, 32, 5)[:, j, 0].sum() * p.dy
        x = (j + 0.5) * p.dx
        izq = p.xc < x - 1e-9
        frac = np.where(izq, 1.0, 0.0)
        esperado = float((f * frac * (x - p.xc)).sum()) + f[np.isclose(p.xc, x)].sum() / 2 * p.dx / 4 - 1500 * (x - 2.0)
        assert M == pytest.approx(esperado, abs=0.002 * 1500 * (x - 2.0))      # resta de dos momentos grandes


# ------------------------------------------------------- comprobaciones
def test_resultante_y_hundimiento_a_mano(base):
    V = 1.35 * (2000 + 64 * 1.0 * 25) + 1.5 * 600
    c = base["hundimiento"]
    q = 20 * 1.0
    r_corto = (math.pi + 2) * 100 * 1.2 + q
    assert c.Ed == pytest.approx(V)
    assert c.Rd <= r_corto * 64 / 2.15 + 1e-6
    assert c.Rd == pytest.approx(min(r_corto, c.Rd * 2.15 / 64) * 64 / 2.15)
    assert base["vuelco"].Ed == 0 and base.estado == "CUMPLE"


def test_punzonamiento_a_mano():
    """Losa muy rígida: presión casi uniforme, y vale N·(1 − A_int/A) en cada perímetro."""
    r = comprobar_losa(losa(h=1.1, ks=2000.0, variacion_ks=1.0, estratos=[ARCILLA.model_copy(update={"E": None})], malla=0.4))
    N = 1.35 * 2000 + 1.5 * 600
    d = 1.1 - 0.05 - 0.02
    c = r["punzonamiento"]
    a = float(c.detalle.split(" a ")[1].split(" m")[0].replace(",", "."))
    a = min(np.linspace(0.25 * d, 2 * d, 8), key=lambda x: abs(x - a))
    u, A = 2 + 2 * math.pi * a, 0.25 + 2 * a + math.pi * a ** 2
    assert c.Ed == pytest.approx(1.15 * N * (1 - A / 64) / (u * d), rel=0.03)
    assert r["biela"].Ed == pytest.approx(1.15 * N / (2 * d))


def test_perimetros_en_borde_y_esquina():
    l = losa(apoyos=[Apoyo(nombre="P", x=0.25, y=4, bx=0.5, by=0.5)])
    p = Placa(8, 8, 0.8, 3e7, 16, 16)
    pz = lc._Punz(l, p, l.apoyos[0], 0.7)
    assert pz.pos == "borde" and pz.beta == 1.4
    r, u, fr, *_ = pz.per[-1]
    assert u == pytest.approx(0.5 + 2 * 0.5 + math.pi * r, rel=0.01)       # contorno abierto en el borde
    assert fr.sum() * p.a == pytest.approx(0.25 + 3 * 0.5 * r + math.pi * r ** 2 / 2, rel=0.02)
    l = losa(apoyos=[Apoyo(nombre="P", x=0.25, y=0.25, bx=0.5, by=0.5)])
    pz = lc._Punz(l, p, l.apoyos[0], 0.7)
    assert pz.pos == "esquina" and pz.beta == 1.5
    assert pz.per[-1][1] == pytest.approx(1.0 + math.pi / 2 * pz.per[-1][0], rel=0.01)


def test_borde_segun_el_perimetro_mas_corto():
    """EN 1992-1-1 §6.4.2(4): el perímetro abierto cuenta si es más corto. A 2d, si la distancia libre no llega a bx/2 + π·d."""
    d = 0.7
    limite = 0.25 + math.pi * d

    def pz(libre, *otros):
        l = losa(Lx=20, Ly=20, apoyos=[Apoyo(nombre="P", x=libre + 0.25, y=10, bx=0.5, by=0.5), *otros])
        return lc._Punz(l, Placa(20, 20, 0.8, 3e7, 40, 40), l.apoyos[0], d)

    assert limite > 2 * d
    dentro, fuera = pz(limite - 0.05), pz(limite + 0.05)
    assert (dentro.pos, dentro.beta) == ("borde", 1.4) and (fuera.pos, fuera.beta) == ("interior", 1.15)
    u = lambda p: min(x[1] for x in p.per if x[0] == pytest.approx(2 * d))      # noqa: E731
    assert u(dentro) == pytest.approx(0.5 + 2 * (0.5 + limite - 0.05) + 2 * math.pi * d, rel=1e-3)
    assert u(fuera) == pytest.approx(2 + 4 * math.pi * d, rel=1e-3)
    # Un perímetro que para llegar al borde encierra otro pilar no es punzonamiento del primero
    assert pz(limite - 0.05, Apoyo(nombre="Q", x=0.25, y=10, bx=0.5, by=0.5)).pos == "interior"


def test_borde_que_cumple_queda_incompleto():
    r = comprobar_losa(losa(apoyos=[Apoyo(nombre="P", x=1.5, y=4, bx=0.5, by=0.5)],
                            hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="P", N=100)])]))
    assert r["punzonamiento"].estado.value == "CUMPLE" and r["punzonamiento_borde"].estado.value == "NO COMPROBADO"
    assert "P" in r["punzonamiento_borde"].detalle and r.estado != "CUMPLE"


def test_wood_armer():
    wa = lc._wood_armer(np.array([[100.0, 50, 20], [-100, 50, 20], [-100, -50, 20]]))
    assert wa["inferior", "x"].tolist() == [120, 0, 0]
    assert wa["inferior", "y"].tolist() == pytest.approx([70, 50 + 20 ** 2 / 100, 0])
    assert wa["superior", "x"].tolist() == [0, 100 + 20 ** 2 / 50, 120]
    assert wa["superior", "y"].tolist() == [0, 0, 70]


def test_el_armado_cubre_la_necesidad_en_toda_la_losa(base):
    l = base.losa
    sec = lc._Seccion(l)
    M = np.array(base.mapas["M_inf_x"])
    prov = np.full(M.shape, lc._area(base.base_inferior))
    dx, dy = base.elemento
    X, Y = np.meshgrid((np.arange(M.shape[1]) + 0.5) * dx, (np.arange(M.shape[0]) + 0.5) * dy)
    for z in base.refuerzos:
        if (z.cara, z.direccion) == ("inferior", "X"):
            en = (X >= z.x0) & (X <= z.x1) & (Y >= z.y0) & (Y <= z.y1)
            prov[en] = np.maximum(prov[en], z.As)
    assert (sec.as_flexion(M, sec.d(25, "x")) <= prov * 1.02).all()
    assert base["flexion_inf_x"].aprovechamiento <= 1


def test_flotacion():
    kw = dict(D=5.0, nivel_freatico=1.0)
    r = comprobar_losa(losa(**kw))
    c = r["flotacion"]
    assert c.Ed == pytest.approx(9.81 * 4 * 64)
    assert c.Rd == pytest.approx(0.9 * (2000 + 64 * 1.0 * 25))              # solo lo permanente
    assert r["punzonamiento"].estado.value == "CUMPLE"
    hs = [Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="P", N=500)])]
    r = comprobar_losa(losa(hipotesis=hs, **kw))
    assert r["flotacion"].estado.value == "NO CUMPLE" and r["flexion"].estado.value == "NO COMPROBADO"
    assert r.estado == "NO CUMPLE"


def test_sin_datos_queda_incompleto():
    sin_E = ARCILLA.model_copy(update={"E": None})
    r = comprobar_losa(losa(estratos=[sin_E]))
    assert r.estado == "INCOMPLETO" and r["asiento"].estado.value == "NO COMPROBADO"
    assert r["flexion_inf_x"].estado.value == "CUMPLE"                       # con el balasto se puede armar
    r = comprobar_losa(losa(estratos=[sin_E], ks=None))
    assert r["punzonamiento"].estado.value == "NO COMPROBADO" and r.base_inferior is None


def test_asiento_neto_a_mano(base):
    """Losa casi rígida: asiento medio con la tensión neta. Con σ'v0 mayor que la presión, cero."""
    m = np.array(base.mapas["asiento"])
    q = (2600 + 64 * 25) / 64
    F = flexibilidad(16, 16, 0.5, 0.5, lc.capas_elasticas(base.losa, lc.como_zapata(base.losa), q)[0])
    assert m.mean() == pytest.approx((q - 20) * F.sum(axis=1).mean() * 1e3, rel=0.08)
    assert m[8, 8] == m.max()                                                # más en el centro, bajo el pilar
    assert comprobar_losa(losa(D=5.0))["asiento"].Ed == 0


def test_combinaciones_directas_dan_lo_mismo():
    l = losa()
    c = lambda N: [CargaApoyo(apoyo="P", N=N)]                               # noqa: E731
    hs = [Hipotesis(nombre="u", tipo="ELU", cargas=c(1.35 * 2000 + 1.5 * 600)), Hipotesis(nombre="c", tipo="ELS-car", cargas=c(2600)),
          Hipotesis(nombre="p", tipo="ELS-cp", cargas=c(2000 + 0.3 * 600))]
    a, b = comprobar_losa(l), comprobar_losa(losa(hipotesis=hs))
    for k in ("hundimiento", "asiento", "flexion_inf_x", "punzonamiento", "fisuracion_inf_x"):
        assert a[k].Ed == pytest.approx(b[k].Ed, rel=1e-6)
    assert b["vuelco"].estado.value == "NO COMPROBADO"


def test_mas_presion_en_el_borde_y_menos_momento_superior_en_medio_elastico():
    """Con carga uniforme el balasto da flexión nula, y el medio elástico no: por eso se usan los dos."""
    hs = [Hipotesis(nombre="G", tipo="G", q=100.0)]
    m = {x["suelo"]: x for x in comprobar_losa(losa(hipotesis=hs)).modelos if x["tipo"] == "ELU"}
    assert m["balasto 20,0 MN/m³"]["M_inf"] < 1e-3
    assert m["medio elástico"]["M_inf"] > 20


def test_malla_dada_insuficiente_se_refuerza_o_no_cumple():
    l = losa(h=0.6, base_inferior=Armado(diametro=12, separacion=250), base_superior=Armado(diametro=12, separacion=250))
    r = comprobar_losa(l)
    assert r["cuantia_inf"].estado.value == "NO CUMPLE"
    assert any(z.cara == "inferior" for z in r.refuerzos)


def test_muro_y_pilar_en_la_misma_losa():
    ap = [Apoyo(nombre="M", x=0.15, y=4, bx=0.3, by=8), Apoyo(nombre="P", x=6, y=4, bx=0.5, by=0.5)]
    hs = [Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="M", N=1200), CargaApoyo(apoyo="P", N=1200)])]
    r = comprobar_losa(losa(apoyos=ap, hipotesis=hs))
    assert "pilar «P»" in r["punzonamiento"].detalle and any("muros: M" in a for a in r.avisos)


def test_buscar_canto():
    hs = [Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="P", N=5000)])]
    l = losa(h=0.5, hipotesis=hs)
    r = dimensionar_canto(l)
    assert r.estado != "NO CUMPLE" and r["punzonamiento"].estado.value == "CUMPLE" and r.losa.h > 0.5
    assert comprobar_losa(l.model_copy(update={"h": round(r.losa.h - 0.05, 3)})).estado == "NO CUMPLE"
    with pytest.raises(ValueError, match="no se arregla con más canto"):
        dimensionar_canto(losa(asiento_limite=1.0))


def test_entradas_incoherentes():
    with pytest.raises(ValueError, match="se sale"):
        losa(apoyos=[Apoyo(nombre="P", x=0.1, y=4, bx=0.5, by=0.5)])
    with pytest.raises(ValueError, match="no existe el apoyo"):
        losa(hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="X", N=1)])])
    with pytest.raises(ValueError, match="no las dos cosas"):
        losa(hipotesis=[Hipotesis(nombre="G", tipo="G"), Hipotesis(nombre="u", tipo="ELU")])


def test_ejemplo_memoria_y_json():
    from foundationcalc.losas import memoria_losa_pdf
    r = comprobar_losa(EJEMPLO)
    assert {c.clave for c in r.comprobaciones if c.estado.value != "CUMPLE"} == {"punzonamiento_borde"}      # INCOMPLETO solo por eso
    pdf = memoria_losa_pdf([r, comprobar_losa(losa(ks=None, estratos=[ARCILLA.model_copy(update={"E": None})]))], "Prueba")
    assert pdf[:5] == b"%PDF-" and len(pdf) > 10000
    assert Losa.model_validate_json(EJEMPLO.model_dump_json()) == EJEMPLO


def test_pagina_web():
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    at = AppTest.from_string("from foundationcalc.dashboard.losa_page import pagina\npagina()", default_timeout=120).run()
    assert not at.exception
    next(b for b in at.button if b.label == "Comprobar").click().run()
    assert not at.exception and "INCOMPLETO" in at.warning[0].value


def test_el_solver_antiguo_no_llama_convergencia_a_un_ciclo():
    from foundationcalc.analysis.mat_foundation import MatFoundationSolver
    mat = MatFoundationSolver(length=6.0, width=6.0, thickness=0.8, nx=8, ny=8, k_s=12000.0)
    mat.add_column_load(x=5.5, y=3.0, P=800.0)
    r = mat.solve()
    activos = np.setdiff1d(np.arange(len(r.w)), r.uplift_nodes)
    assert not r.converged or r.w[activos].min() >= -1e-3 * np.abs(r.w).max()


def test_segunda_capa_apoya_en_el_refuerzo_mas_grueso_de_x():
    l = losa()
    sec = lc._Seccion(l)
    rec = l.recubrimiento
    assert sec.d(12, "y", 20) == pytest.approx(l.h - (rec + 20 + 6) / 1000) and sec.d(20, "x", 32) == pytest.approx(l.h - (rec + 10) / 1000)
    # Momento mayor según X: refuerzo más grueso en X que en Y, y la comprobación en Y descuenta el de X
    ap = [Apoyo(nombre=k, x=x, y=3, bx=0.5, by=0.5) for k, x in (("A", 1), ("B", 9))]
    malla = Armado(diametro=12, separacion=200)
    r = comprobar_losa(losa(Lx=10, Ly=6, h=0.6, apoyos=ap, base_inferior=malla, base_superior=malla, hipotesis=[
        Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo=k, N=1500) for k in "AB"])]))
    for cara, clave in (("inferior", "flexion_inf_y"), ("superior", "flexion_sup_y")):
        mayor = {e: max([12] + [z.diametro for z in r.refuerzos if (z.cara, z.direccion) == (cara, e)]) for e in "XY"}
        if mayor["X"] > mayor["Y"] == 12:
            sec = lc._Seccion(r.losa)
            assert r[clave].Rd == pytest.approx(sec.m_rd(lc._area(malla), 0.6 - (r.losa.recubrimiento + mayor["X"] + 6) / 1000))
            break
    else:
        pytest.fail("el caso ya no pone más barra en X que en Y")
