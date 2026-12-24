"""Fallos hallados en la auditoría de fórmulas, cada uno contra un cálculo aparte."""
import math

import numpy as np
import pytest

import foundationcalc.losas.calculo as lc
from foundationcalc.analysis.global_stability import bishop
from foundationcalc.crack_width_ec2 import CrackWidthInput, crack_width_EC2
from foundationcalc.losas import Losa, comprobar_losa
from foundationcalc.losas.modelo import Apoyo, CargaApoyo, Hipotesis
from foundationcalc.muros import Muro, SismoMuro, comprobar_muro
from foundationcalc.muros.calculo import _Disenador
from foundationcalc.muros.terreno import Seccion
from foundationcalc.muros.terreno import estabilidad_global as global_muro
from foundationcalc.pilotes import Pilotaje, comprobar_pilotaje
from foundationcalc.zapatas import Accion, Armado, Estrato, TaludFrontal, Zapata, comprobar, talud
from foundationcalc.zapatas import calculo as zc


def G(N, **k):
    return Accion(nombre="G", tipo="G", N=N, **k)


def W(N=0.0, **k):
    return Accion(nombre="W", tipo="Q", categoria="viento", N=N, **k)


def arena(**k):
    return Estrato(**{**dict(nombre="Arena", espesor=10, gamma=19, gamma_sat=20, phi=32, E=40), **k})


def zap(**k):
    return Zapata(**{**dict(Lx=2.5, Ly=2.0, h=.6, D=1.5, pilar_x=.4, pilar_y=.4, estratos=[arena()], acciones=[G(800)]), **k})


ARCILLA = dict(nombre="Arcilla", espesor=60, gamma=19, gamma_sat=20, cu=60, phi=24, E=15)


def pil(**k):
    return Pilotaje(**{**dict(D=.6, L=20, ejecucion="lodos", nx=2, ny=2, sx=1.8, sy=1.8, pilar_x=.6, pilar_y=.6, canto=1.3,
                              prof_base=1.3, fck=30, estratos=[ARCILLA]), **k})


def estados(r):
    return {c.clave: c.estado.value for c in r.comprobaciones}


def test_1_el_empotramiento_de_los_pilotes_se_equilibra_con_axiles():
    p = pil(acciones=[G(700), W(Vx=200)])
    r = comprobar_pilotaje(p)
    # Viga larga sobre balasto constante con la cabeza sin giro (Hetényi): M0 = H/(2λ)
    m = (1 + 0.5 / 9) * (1 + 1 / 9)                         # F.60 y F.61 con s = 3D
    lam = (67 * 60 / m ** 4 / (4 * p.Ec * math.pi * 0.6 ** 4 / 64)) ** 0.25
    H = 1.5 * 200
    dN = (H * 1.3 + H / (2 * lam)) / (2 * 1.8)
    assert max(r.axiles) - min(r.axiles) == pytest.approx(2 * dN, rel=0.01)
    assert dN > 2 * H * 1.3 / 3.6
    # Sin balasto no se sabe ese momento: nada que dependa del axil se da por bueno
    est = estados(comprobar_pilotaje(pil(estratos=[dict(nombre="Grava", espesor=60, gamma=20, phi=36, E=60)], acciones=[G(700), W(Vx=60)])))
    assert {est[k] for k in ("hundimiento", "arranque", "tope")} == {"NO COMPROBADO"}


def test_2_las_tierras_sobre_el_encepado_pesan():
    a, b = (comprobar_pilotaje(pil(prof_base=4.3, gamma_relleno=g, acciones=[G(600)])) for g in (0, 18))
    assert b.axiles[0] - a.axiles[0] == pytest.approx(1.35 * 18 * 3 * (2.9 ** 2 - 0.36) / 4)


def test_3_pilar_traccionado_en_zapata():
    r = comprobar(zap(Lx=5, Ly=5, h=.3, D=4, acciones=[G(50), W(-900)]))
    sx, sy = (next(a for a in r.armados if a.cara == "superior" and a.direccion == e) for e in "XY")
    d, N = (sx.d + sy.d) / 2, 1.5 * 900 - 0.8 * 50
    k, rho = min(1 + math.sqrt(0.2 / d), 2), math.sqrt(sx.As / (5e6 * sx.d) * sy.As / (5e6 * sy.d))
    vc = max(0.12 * k * (100 * rho * 25) ** (1 / 3), 0.035 * k ** 1.5 * 5) * 1e3

    def u(a):
        per, area = 1.6 + 2 * math.pi * a, 0.16 + 1.6 * a + math.pi * a * a
        return 1.15 * N * (1 - area / 25) / (per * d) / (vc * 2 * d / a)
    assert r["punzonamiento_sup"].aprovechamiento == pytest.approx(max(u(2 * d * i / 400) for i in range(1, 401)), rel=2e-3)
    assert r["punzonamiento_sup"].aprovechamiento > 1
    # La flexión superior que no cabe falla; antes no se decía nada
    r = comprobar(zap(Lx=6, Ly=6, h=.25, D=6, acciones=[G(50), W(-1900)]))
    assert estados(r)["flexion_sup_x"] == "NO CUMPLE"


def _losa(P11, **k):
    X = (2.5, 7.5, 12.5)
    ap = [Apoyo(nombre=f"P{i}{j}", x=x, y=y, bx=.4, by=.4) for i, x in enumerate(X) for j, y in enumerate(X)]
    hs = [Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo=a.nombre, N=100 if a.nombre == "P11" else 600) for a in ap]),
          Hipotesis(nombre="W", tipo="Q", categoria="viento", cargas=[CargaApoyo(apoyo="P11", N=P11)])]
    return Losa(**{**dict(Lx=15, Ly=15, h=.4, D=1.5, malla=.6, ks=15000, apoyos=ap, hipotesis=hs, estratos=[arena(espesor=20, phi=34, E=60)]), **k})


def test_3_pilar_traccionado_en_losa():
    c = comprobar_losa(_losa(-700))["punzonamiento_sup"]
    assert "P11" in c.detalle and c.aprovechamiento > 1
    # Cota superior de la tensión: toda la tracción, sin descontar el peso de dentro del perímetro
    d = 0.4 - 0.05 - 0.02
    a = 2 * d
    assert 0.6 < c.Ed / (1.15 * (1.5 * 700 - 100) / ((1.6 + 2 * math.pi * a) * d)) <= 1.02
    assert "punzonamiento_sup" not in estados(comprobar_losa(_losa(-10)))


@pytest.mark.parametrize("c", [5, 15, 40])
@pytest.mark.parametrize("agua", [0.0, 2.5])
def test_4_grieta_de_traccion_y_presion_minima(c, agua):
    m = Muro(H=5, e_coronacion=.3, e_base=.5, puntera=1.2, talon=3.2, canto=.6, tierras_puntera=.4, agua_trasdos=agua,
             relleno=Estrato(nombre="R", espesor=10, gamma=19, gamma_sat=20, phi=30, c=c), estratos=[arena(espesor=20, phi=36, E=60)])
    tp = {}
    for k_min in (0.0, 0.25):
        d = _Disenador(m, m.estratos[0], True)
        d.min_pressure_ratio = k_min
        tp = d._active_thrust_parts()
        n, P, M = 20000, 0.0, 0.0
        for i in range(n):                                  # integración directa de la presión
            z = (i + 0.5) * 5.6 / n
            seco = min(z, 5.6 - agua)
            s = 19 * seco + (20 - 9.81) * (z - seco)
            p = max(s / 3 - 2 * c / math.sqrt(3), k_min * s, 0.0) * 5.6 / n
            P, M = P + p, M + p * (5.6 - z)
        assert tp["P_h_earth"] == pytest.approx(P, rel=1e-4, abs=1e-6)
        assert tp["z_earth"] == pytest.approx(M / P if P else 0.0, rel=1e-4, abs=1e-6)
    assert _Disenador(m, m.estratos[0], True).min_pressure_ratio == 0.25


def test_5_estrato_blando_bajo_la_zona_de_influencia():
    blando = Estrato(nombre="Blando", espesor=6, gamma=16, cu=12, E=4)
    r = comprobar(zap(Lx=2, Ly=2, D=1, acciones=[G(1100)], estratos=[arena(espesor=4.1, phi=38, E=80), blando]))
    V = 1.35 * (1100 + 2 * 2 * .6 * 25 + .4 * (4 - .16) * 18)
    ds, Rd = (V - 19 * 4) / 5.1 ** 2, (math.pi + 2) * 12 * 1.2 / 2.15
    c = r["hundimiento_profundo"]
    assert (c.Ed, c.Rd) == pytest.approx((ds, Rd)) and c.aprovechamiento > 1.6
    sin = comprobar(zap(Lx=2, Ly=2, D=1, acciones=[G(1100)], estratos=[arena(espesor=4.1, phi=38), arena(nombre="?", phi=None)]))
    assert estados(sin)["hundimiento_profundo"] == "NO COMPROBADO"
    # Muro: reparto en una sola dirección
    m = Muro(H=3, e_coronacion=.3, e_base=.3, puntera=.5, talon=1.2, canto=.4, relleno=Estrato(nombre="R", espesor=5, gamma=18, phi=30),
             estratos=[arena(espesor=3.2, phi=38), blando])
    c = comprobar_muro(m)["hundimiento_profundo"]
    d = _Disenador(m, m.estratos[0], True)
    ref = []
    for caso in d._cases():
        a = d._factored_actions(*caso)
        b = 2 - 2 * abs(a.e_x)
        ic = 0.5 * (1 + math.sqrt(max(1 - a.H_d / ((b + 3.2) * 12), 0)))
        ref.append((a.V_d - 19 * .4 * b) / (b + 3.2) / ((math.pi + 2) * 12 * ic / 2.15))
    assert c.aprovechamiento == pytest.approx(max(ref), rel=1e-3)


def test_6_tension_admisible_bruta_con_agua():
    r = comprobar(zap(D=3.5, nivel_freatico=0., q_adm=200, estratos=[arena(phi=None)]))
    peso = 5 * .6 * 25 + (5 - .16) * 2.9 * 18
    assert r["q_adm"].Ed == pytest.approx((800 + peso) / 5)
    assert r["q_adm"].estado.value == "NO CUMPLE"


def test_7_fisuracion_directa_con_70_mm():
    z = zap(Lx=2.5, Ly=2.5, h=.7, recubrimiento=70, q_adm=800, acciones=[G(1200)], armado_x=Armado(diametro=16, separacion=250))
    c = comprobar(z)["fisuracion_x"]
    n = math.ceil((2500 - 140 - 16) / 250) + 1
    As, d = n * math.pi * 64 / 2.5, 622.0
    ae = 200 / (22 * 3.3 ** .3)
    x = d * (-ae * As / (1000 * d) + math.sqrt((ae * As / (1000 * d)) ** 2 + 2 * ae * As / (1000 * d)))
    w = crack_width_EC2(CrackWidthInput(bar_diameter_mm=16, cover_mm=70, fct_eff_MPa=.3 * 25 ** (2 / 3), sigma_s_MPa=c.Ed,
                                        Ecm_MPa=22000 * 3.3 ** .3, rho_p_eff=As / 1000 / min(2.5 * 78, (700 - x) / 3, 350))).wk_mm
    assert c.estado.value == "NO CUMPLE" and w > 0.5
    assert f"wk = {w:.2f}".replace(".", ",") in c.detalle


def test_8_separacion_de_las_barras_dadas():
    est = estados(comprobar(zap(armado_x=Armado(diametro=32, separacion=600), armado_y=Armado(diametro=25, separacion=20))))
    assert est["separacion_x"] == est["separacion_y"] == "NO CUMPLE"
    assert estados(comprobar(zap(armado_x=Armado(diametro=16, separacion=200))))["separacion_x"] == "CUMPLE"


def test_9_la_tension_del_estudio_no_tapa_un_estrato_que_falla():
    r = comprobar(zap(q_adm=400, estratos=[arena(espesor=2, phi=18), arena(nombre="x", phi=None)], acciones=[G(1500)]))
    assert estados(r)["hundimiento"] == "NO CUMPLE"


def test_10_datos_que_no_hacen_falta_no_dan_error():
    r = comprobar(zap(D=1, nivel_freatico=2.5, estratos=[Estrato(nombre="a", espesor=2.4, gamma=18, phi=30, E=30), arena()]))
    assert r["hundimiento"].Rd > 0
    r = comprobar_pilotaje(pil(estratos=[dict(nombre="Grava", espesor=40, gamma=20, qs=60, qp=4000, nh=10)], acciones=[G(100), W(-1500)]))
    assert r["arranque_bloque"].Rd > 0


def test_11_aviso_si_el_terreno_definido_no_llega():
    corto = "sin que haya reconocimiento"
    assert any(corto in a for a in comprobar(zap(estratos=[arena(espesor=.5)])).avisos)
    assert not any(corto in a for a in comprobar(zap()).avisos)


def test_12_muro_sobre_un_talud_alto():
    kw = dict(H=2, e_coronacion=.3, e_base=.4, puntera=.8, talon=1.8, canto=.5, tierras_puntera=.5,
              relleno=Estrato(nombre="R", espesor=5, gamma=19, phi=32), estratos=[Estrato(nombre="S", espesor=60, gamma=19, phi=36, c=3, E=60)])
    r = comprobar_muro(Muro(**kw, talud_frontal=TaludFrontal(beta=26, berma=3, altura=25)))
    assert r.circulo.F < 0.94                               # círculo hallado aparte en la auditoría: 0,938
    sin = comprobar_muro(Muro(**kw, talud_frontal=TaludFrontal(beta=26, berma=3)))
    assert estados(sin)["global"] == "NO COMPROBADO"


def test_13_el_momento_en_la_cara_del_pilar_no_depende_de_la_malla(monkeypatch):
    def M(malla):
        l = Losa(Lx=10, Ly=8, h=.6, D=1, ks=2e4, variacion_ks=1, malla=malla, estratos=[arena(espesor=20, E=None)],
                 apoyos=[Apoyo(nombre=n, x=x, y=y, bx=.5, by=.5) for n, x, y in (("A", 1.5, 1.5), ("B", 5.2, 4.1), ("C", 8.5, 6.5))],
                 hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo=n, N=N) for n, N in (("A", 600), ("B", 1500), ("C", 700))])])
        return max(x["M_inf"] for x in comprobar_losa(l).modelos if x["tipo"] == "ELU")
    monkeypatch.setattr(lc, "ELEMENTOS_MAX", 10 ** 4)
    auto = M(None)
    assert M(1.0) == pytest.approx(auto, rel=0.06)
    # Contra la losa entera con malla fina, sin la corrección local
    monkeypatch.setattr(lc._Refino, "__call__", lambda self, a: np.zeros((len(lc._contorno(self.l, self.p, a)[0]), 3, 3)))
    assert M(1.0) < 0.85 * auto
    assert M(0.5 / 3) == pytest.approx(auto, rel=0.05)


@pytest.mark.parametrize("x, y", [(3.5, 0.25), (0.6, 0.6)])
def test_13_momento_en_pilar_de_borde_y_de_esquina(x, y, monkeypatch):
    """Contra la losa entera con malla fina, sin la corrección local."""
    monkeypatch.setattr(lc, "ELEMENTOS_MAX", 10 ** 4)

    def M(malla):
        l = Losa(Lx=7, Ly=6, h=1.1, D=1.1, ks=14000, variacion_ks=1, malla=malla, estratos=[arena(espesor=30, E=None)],
                 apoyos=[Apoyo(nombre="A", x=x, y=y, bx=.5, by=.5)],
                 hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="A", N=2000)])])
        return max(m["M_inf"] for m in comprobar_losa(l).modelos if m["tipo"] == "ELU")
    auto = M(0.25)
    monkeypatch.setattr(lc._Refino, "__call__", lambda self, a: np.zeros((len(lc._contorno(self.l, self.p, a)[0]), 3, 3)))
    assert auto == pytest.approx(M(0.125), rel=0.04)
    assert M(0.25) < 0.95 * auto


def test_13_elementos_mucho_mayores_que_el_pilar_dejan_la_flexion_incompleta():
    l = Losa(Lx=10, Ly=8, h=.6, D=1, ks=2e4, variacion_ks=1, malla=1.0, estratos=[arena(espesor=20, E=None)],
             apoyos=[Apoyo(nombre="A", x=5, y=4, bx=.4, by=.4)], hipotesis=[Hipotesis(nombre="G", tipo="G", cargas=[CargaApoyo(apoyo="A", N=500)])])
    assert estados(comprobar_losa(l))["flexion_malla"] == "NO COMPROBADO"


def test_16_aviso_si_la_unica_permanente_lleva_horizontal():
    def avisa(**k):
        return any("única permanente" in a for a in comprobar(zap(acciones=[G(400, **k)])).avisos)
    assert avisa(Vx=100) and avisa(Mx=50)
    assert not avisa() and not avisa(Vx=100, origen="peso")


def test_18_capa_sin_cohesion_que_aflora_bajo_el_agua():
    z = zap(Lx=6, Ly=3, nivel_freatico=1, acciones=[G(1200)], talud_frontal=TaludFrontal(beta=10, altura=12, berma=1, lado="+x"),
            estratos=[Estrato(nombre=n, espesor=e, gamma=g, gamma_sat=21, phi=p, c=c, E=30)
                      for n, e, g, p, c in (("1", 3, 19, 36, 25), ("2", 3, 20, 24, 0), ("3", 60, 17, 32, 25))])
    F = talud.estabilidad_global(z, zc.peso(z))[0].F
    indefinido = (1 - 9.81 / 21) * math.tan(math.radians(24)) / z.coeficientes.gamma_M_global / math.tan(math.radians(10))
    assert F == pytest.approx(indefinido, rel=0.04)              # antes, 1,12


def test_19_el_circulo_no_atraviesa_el_muro():
    m = Muro(H=1.5, e_coronacion=.3, e_base=.4, puntera=.8, talon=1.0, canto=.5, tierras_puntera=.5, relleno=arena(phi=30, E=None),
             estratos=[arena(espesor=80, phi=36, c=3)], talud_frontal=TaludFrontal(beta=18, berma=1, altura=2))
    c, _ = global_muro(m)
    assert c.F > 1.3                                             # antes, 0,67 cortando el alzado
    x = np.linspace(max(c.x_salida, 0), max(min(c.x_entrada, m.B), 0), 200)
    y = c.yc - np.sqrt(c.R ** 2 - (x - c.xc) ** 2)
    assert np.all((x <= 0) | (y <= 1e-6) | ((x < m.puntera) & (y >= m.canto - 1e-6)))
    # Y ningún círculo del talud solo da menos: barrido aparte de salida, entrada y flecha, sin pasar del borde de la zapata
    s = Seccion(m)
    x1, x2, f = (v.ravel() for v in np.meshgrid(np.linspace(-9, -1.2, 60), np.linspace(-6, 0, 60), np.linspace(0.02, 0.5, 40)))
    x1, x2, f = (v[x2 > x1 + 0.7] for v in (x1, x2, f))
    y1, y2 = s.delante(x1), s.delante(x2)
    L = np.hypot(x2 - x1, y2 - y1)
    R = L * (0.25 + f ** 2) / (2 * f)
    xc, yc = (x1 + x2) / 2 - (y2 - y1) / L * (R - f * L), (y1 + y2) / 2 + (x2 - x1) / L * (R - f * L)
    F = bishop(xc, yc, R, (x1 + x2) / 2, s.delante, s.peso, lambda x, y: s.resistencia(x, y, False), s.presion, n=200)[0]
    # Sobre la puntera, la columna pesa solo lo que queda por encima del círculo
    assert s.peso(np.array([0.4]), np.array([0.7]))[0] == pytest.approx(0.3 * 19)
    assert s.peso(np.array([0.4]), np.array([0.0]))[0] == pytest.approx(0.5 * 19 + 0.5 * m.gamma_hormigon)
    assert c.F <= 1.005 * np.nanmin(F)


def test_14_rozamiento_en_la_base():
    acc = [G(400), W(Vx=60)]
    V = comprobar(zap(acciones=acc))["deslizamiento"].Rd * 1.1 / math.tan(math.radians(24))
    for kw, delta in ((dict(phi_cv=30), 30), (dict(), 24)):
        assert comprobar(zap(acciones=acc, estratos=[arena(**kw)]))["deslizamiento"].Rd == pytest.approx(V * math.tan(math.radians(delta)) / 1.1)


def test_15_la_patilla_solo_reduce_con_recubrimiento_suficiente():
    from foundationcalc.zapatas.calculo import alfa_patilla
    assert [alfa_patilla(*x) for x in ((16, 184, 50), (20, 180, 50), (12, 60, 50), (25, 50, 100))] == [0.7, 1.0, 1.0, 1.0]


# ------------------------------------------------- 16: permanentes de distinto origen
def _peso_y_empuje(Vx, **k):
    from foundationcalc.zapatas import Accion, Estrato, Zapata

    return Zapata(**{**dict(Lx=2.4, Ly=2.0, h=.5, D=1.0, pilar_x=.4, pilar_y=.4, gamma_relleno=18,
                            estratos=[Estrato(espesor=20, gamma=19, phi=30, c=0, E=40)],
                            acciones=[Accion(nombre="Peso", tipo="G", N=400), Accion(nombre="Empuje", tipo="G", Vx=Vx)]), **k})


def test_16_empuje_mayorado_con_el_peso_sin_mayorar():
    import math

    from foundationcalc.zapatas import comprobar
    from foundationcalc.zapatas.calculo import peso, tension_efectiva

    z = _peso_y_empuje(170)
    assert tension_efectiva(z, 1.0) == 19
    V, H = 400 + peso(z), 1.35 * 170
    # Deslizamiento con φ'cv = 3/4·φ' (sin dar φ'cv)
    r = comprobar(z)
    assert r["deslizamiento"].aprovechamiento == pytest.approx(H / (V * math.tan(math.radians(22.5)) / 1.10), rel=1e-6)
    # Hundimiento, Anexo D con las dos cargas del mismo caso
    B, L = 2.4 - 2 * H * .5 / V, 2.0
    Nq = math.exp(math.pi * math.tan(math.radians(30))) * math.tan(math.radians(60)) ** 2
    Ng = 2 * (Nq - 1) * math.tan(math.radians(30))
    lado, otro = min(B, L), max(B, L)
    mB, mL = (2 + lado / otro) / (1 + lado / otro), (2 + otro / lado) / (1 + otro / lado)
    m = mB if B <= L else mL                    # H paralela a B
    i = 1 - H / V
    R = B * L * (19 * Nq * (1 + lado / otro * .5) * i ** m + .5 * 19 * lado * Ng * (1 - .3 * lado / otro) * i ** (m + 1)) / 2.15
    assert r["hundimiento"].aprovechamiento == pytest.approx(V / R, rel=0.01)
    assert r["hundimiento"].estado.value == "NO CUMPLE"


def test_16_origen_declarado_y_por_defecto():
    from foundationcalc.zapatas import Accion
    from foundationcalc.zapatas.combinaciones import generar

    def elu(*acc):
        return {(c.N, c.Vx, c.g_peso) for c in generar(_peso_y_empuje(0, acciones=list(acc)))["ELU"]}

    peso, otro = Accion(nombre="A", tipo="G", N=100), Accion(nombre="B", tipo="G", N=100, Vx=10)
    unidos = {(270, 13.5, 1.35), (200, 10, 1.0)}
    assert elu(peso, otro.model_copy(update={"origen": "Peso"})) == unidos
    assert len(elu(peso, otro)) == 4 and (200, 10, 1.0) in elu(peso, otro)
    assert any(c[1] == 13.5 and c[2] == 1.0 for c in elu(peso, otro))
    assert len(elu(otro)) == 2                                             # única permanente y comprime: va con el peso
    assert len(elu(Accion(nombre="T", tipo="G", N=-100))) == 4             # un tiro permanente, no
    with pytest.raises(ValueError, match="origen"):
        elu(*[Accion(nombre=f"E{i}", tipo="G", Vx=1) for i in range(8)])


def test_16_losa_y_coeficiente_favorable_del_hormigon():
    from foundationcalc.losas import Apoyo, CargaApoyo, Estrato, Hipotesis, Losa
    from foundationcalc.losas.calculo import combinaciones, como_zapata
    from foundationcalc.zapatas.combinaciones import generar

    hs = [Hipotesis(nombre="P", tipo="G", cargas=[CargaApoyo(apoyo="A", N=400), CargaApoyo(apoyo="B", N=200)]),
          Hipotesis(nombre="E", tipo="G", cargas=[CargaApoyo(apoyo="A", Vx=100)])]
    l = Losa(Lx=6, Ly=4, h=.5, D=1, ks=2e4, apoyos=[Apoyo(nombre="A", x=1, y=2, bx=.4, by=.4), Apoyo(nombre="B", x=5, y=2, bx=.4, by=.4)],
             hipotesis=hs, estratos=[Estrato(espesor=20, gamma=19, phi=30)])
    assert {c.f for c in combinaciones(l)["ELU"]} == {(a, b) for a in (1.35, .8) for b in (1.35, .8)}
    assert all(c.g == c.f[0] for c in combinaciones(l)["ELU"])              # el peso propio va con P, aunque su resultante tenga momento
    geo = generar(como_zapata(l))["ELU"]
    assert {(round(c.N / 600, 2), round(c.Vx / 100, 2)) for c in geo} == {(a, b) for a in (1.35, 1.0) for b in (1.35, 1.0)}


def test_17_psi2_del_terreno_en_muros():
    from foundationcalc.muros import Muro

    assert Muro.model_fields["psi2"].default == 0.7


def test_19_el_talud_corta_el_nivel_freatico_en_muros():
    m = Muro(H=3, e_coronacion=.3, e_base=.4, puntera=.8, talon=1.6, canto=.5, tierras_puntera=.5, relleno=arena(phi=30, E=None),
             estratos=[arena(espesor=80, phi=36, c=5)], talud_frontal=TaludFrontal(beta=15, berma=1, altura=6), freatico_bajo_base=1)
    s, x = Seccion(m), np.array([-15.0])
    assert s.agua(x) == pytest.approx(s.superficie(x))           # antes quedaba 2,6 m por encima, sin contar su peso
    assert global_muro(m)[0].F > 0.6


@pytest.mark.parametrize("altura", [5, 12, 25])
def test_20_la_capa_delgada_no_depende_de_la_altura_del_talud(altura):
    """Capa de 0,8 m sin cohesión y mojada que aflora con β = 12°. Talud indefinido con u = γw·h: 0,80; el tramo es corto
    y los extremos lo sujetan un poco."""
    capas = [Estrato(nombre="A", espesor=3, gamma=20, gamma_sat=21, phi=36, c=20), Estrato(nombre="B", espesor=.8, gamma=19, gamma_sat=20, phi=34),
             Estrato(nombre="C", espesor=60, gamma=20, gamma_sat=21, phi=36, c=20)]
    z = Zapata(Lx=2, Ly=2, h=.6, D=1.5, pilar_x=.4, pilar_y=.4, estratos=capas, nivel_freatico=2.5, acciones=[Accion(nombre="G", tipo="G", N=600)],
               talud_frontal=TaludFrontal(beta=12, altura=altura, berma=2, lado="+x"))
    m = Muro(H=3, e_coronacion=.3, e_base=.4, puntera=.8, talon=2, canto=.5, tierras_puntera=.5, freatico_bajo_base=1.5,
             relleno=Estrato(espesor=5, gamma=19, gamma_sat=20, phi=30), estratos=capas, talud_frontal=TaludFrontal(beta=12, altura=altura, berma=2))
    assert 0.78 < talud.estabilidad_global(z, 150.0)[0].F < 0.90
    assert 0.78 < global_muro(m)[0].F < 0.90


def test_21_la_inercia_del_muro_no_lleva_kv():
    """EN 1998-5 §4.1.3.3: FH = 0,5·α·S·W, sin (1 + kv). Bishop por rebanadas aparte, en el círculo que da el programa."""
    m = Muro(H=3, e_coronacion=.3, e_base=.4, puntera=.8, talon=2, canto=.5, tierras_puntera=.5, relleno=Estrato(espesor=5, gamma=19, phi=30),
             estratos=[Estrato(espesor=60, gamma=19, phi=36, c=1)], talud_frontal=TaludFrontal(beta=20, altura=12, berma=12), sismo=SismoMuro(ag=1 / 3, S=1.2))
    r, sit = global_muro(m, sismo=True)
    assert "rotura del talud" in sit and r.x_entrada <= 0
    b, x = (r.x_entrada - r.x_salida) / 8000, r.x_salida + (np.arange(8000) + .5) * (r.x_entrada - r.x_salida) / 8000
    y = r.yc - np.sqrt(r.R ** 2 - (x - r.xc) ** 2)
    sup = 1.0 - np.clip((-x - 12) * math.tan(math.radians(20)), 0, 12)
    W, sen = 19 * (sup - y) * b, (x - r.xc) / r.R
    F = []
    for kv in (.1, -.1):
        motor, f = ((1 + kv) * W * sen + .2 * W * (r.yc - (sup + y) / 2) / r.R).sum(), 1.0
        t = math.tan(math.radians(36)) / 1.25
        for _ in range(60):
            f = ((b / 1.25 + (1 + kv) * W * t) / (np.sqrt(1 - sen ** 2) + sen * t / f)).sum() / motor
        F.append(f)
    assert r.F == pytest.approx(min(F), rel=5e-3)


@pytest.mark.parametrize("ag, indefinido", [(None, 1.68), (0.2, 1.37)])
def test_22_los_circulos_no_atraviesan_la_zapata(ag, indefinido):
    """Talud de 2 m, más bajo que el plano de apoyo a 2,5 m, sin berma. Antes daba F = 0,50 cortando el hormigón."""
    from foundationcalc.zapatas import AccionSismica, Sismo
    from foundationcalc.zapatas.sismo import combinaciones
    z = Zapata(Lx=2, Ly=2, h=.6, D=2.5, pilar_x=.4, pilar_y=.4, estratos=[Estrato(espesor=60, gamma=19, phi=28)],
               acciones=[Accion(nombre="G", tipo="G", N=200)], talud_frontal=TaludFrontal(beta=10, altura=2, berma=0, lado="+x"),
               sismo=ag and Sismo(ag=ag, S=1.2, acciones=[AccionSismica(nombre="E", Vx=5)]))
    F = talud.estabilidad_global(z, 200.0, True, combinaciones(z) if ag else None)[0].F
    assert indefinido * .97 < F < indefinido * 1.05


def test_24_la_losa_no_deja_salir_el_terreno_por_su_frente():
    """Losa de 6 m con la carga hacia el lado contrario al talud: daba 0,85 con un arco que cruzaba el hormigón."""
    z = Zapata(Lx=6, Ly=6, h=.6, D=.8, pilar_x=.4, pilar_y=.4, estratos=[Estrato(espesor=60, gamma=19, phi=22, c=10)],
               acciones=[Accion(nombre="G", tipo="G", N=900)], talud_frontal=TaludFrontal(beta=15, altura=2, berma=.5, lado="+x"))
    W = zc.peso(z)
    z = z.model_copy(update={"acciones": [Accion(nombre="G", tipo="G", N=900, My=-.32 * 6 * (900 + W))]})
    c = talud.estabilidad_global(z, W, False)[0]
    assert c.xc - math.sqrt(max(c.R ** 2 - (c.yc + .8) ** 2, 0)) < 2e-3 or c.x_entrada < 1e-3
    assert 1.05 < c.F < 1.12


def test_25_circulos_que_acaban_en_vertical_sobre_la_zapata():
    """Sin drenaje: el arco sale casi vertical por el hueco sobre la zapata y se descartaba. Daba 1,04 (CUMPLE).
    Equilibrio de momentos con φ = 0, escrito aparte, en un círculo que pasa por el borde de la carga."""
    z = Zapata(Lx=3, Ly=2, h=.6, D=2.5, pilar_x=.4, pilar_y=.4, estratos=[Estrato(espesor=60, gamma=19, gamma_sat=21, phi=34, c=20, cu=60)],
               acciones=[Accion(nombre="G", tipo="G", N=900)], talud_frontal=TaludFrontal(beta=25, altura=2, berma=.5, lado="+x"))
    W = zc.peso(z)
    z = z.model_copy(update={"acciones": [Accion(nombre="G", tipo="G", N=900, My=.15 * 3 * (900 + W))]})
    c, _, _, sit = talud.estabilidad_global(z, W)
    assert sit == "sin drenaje" and c.F == pytest.approx(0.910, abs=.005)
    n = 200000
    b = (c.x_entrada - c.x_salida) / n
    x = c.x_salida + (np.arange(n) + .5) * b
    y = c.yc - np.sqrt(c.R ** 2 - (x - c.xc) ** 2)
    planta = (x >= 0) & (x <= 3)
    techo = np.where(planta, -2.5, -np.clip((-x - .5) * math.tan(math.radians(25)), 0, 2))
    p, sen = (900 + W) / (2.1 * 2), (x - c.xc) / c.R
    motor = ((19 * np.maximum(techo - y, 0) + p * (planta & (x <= 2.1))) * b * sen).sum()
    resiste = (60 / 1.8 * b / np.sqrt(1 - sen ** 2) * ~(planta & (y > -2.5))).sum()
    assert c.F == pytest.approx(resiste / motor, rel=3e-3)


def _zapata_con_sismo(cu, firme=None, ag=0.2, h=5):
    from foundationcalc.zapatas import AccionSismica, Sismo
    estratos = [Estrato(espesor=firme or 60, gamma=19, gamma_sat=21, phi=30, c=10, cu=cu, E=30)]
    if firme:
        estratos.append(Estrato(espesor=60, gamma=21, phi=38, E=100))
    return Zapata(Lx=2, Ly=2, h=.6, D=1.5, pilar_x=.4, pilar_y=.4, estratos=estratos, acciones=[Accion(nombre="G", tipo="G", N=400)],
                  talud_frontal=TaludFrontal(beta=15, altura=h, berma=1, lado="+x"), sismo=Sismo(ag=ag, S=1.2, acciones=[AccionSismica(nombre="E", Vx=0)]))


def test_26_sismo_sin_drenaje_no_da_circulos_de_kilometros():
    """Con φ = 0 la resistencia crece con R² y la inercia con R³: daba F = 0,001 con R = 150 km."""
    from foundationcalc.zapatas.sismo import combinaciones
    z = _zapata_con_sismo(100)
    c = talud.estabilidad_global(z, zc.peso(z), True, combinaciones(z))[0]
    assert c.F == pytest.approx(1.676, abs=.01) and c.R < 30


def test_26_si_cumple_solo_por_el_tope_de_profundidad_es_incompleto():
    comp = zc._global_sismo(_zapata_con_sismo(50, h=3))
    assert comp.estado.name == "NO_COMPROBADO" and "estrato firme" in comp.detalle
    assert zc._global_sismo(_zapata_con_sismo(50, firme=8, h=3)).estado.name == "CUMPLE"


def test_26_muro_en_arcilla_con_sismo():
    from foundationcalc.muros.sismo import comprobaciones

    def ver(*estratos):
        m = Muro(H=3.8, e_coronacion=.3, e_base=.45, puntera=.8, talon=1.9, canto=.5, tierras_puntera=.5, relleno=Estrato(espesor=5, gamma=19, phi=32),
                 estratos=list(estratos), sismo=SismoMuro(ag=.2, S=1.2))
        return next(c for c in comprobaciones(m) if c.clave == "sismo_global")

    arcilla = dict(gamma=19, phi=28, c=8, cu=40)
    assert "estrato firme" in ver(Estrato(espesor=60, **arcilla)).detalle
    assert ver(Estrato(espesor=5, **arcilla), Estrato(espesor=60, gamma=21, phi=38)).estado.name == "CUMPLE"


def test_28_muro_en_arcilla_con_sismo_circulo_tendido():
    """El pésimo tiene el centro muy alto: al doble de profundidad daba 1,186 (CUMPLE) y hay un círculo con 0,86."""
    from foundationcalc.muros.sismo import comprobaciones
    m = Muro(H=2, e_coronacion=.3, e_base=.4, puntera=.8, talon=1, canto=.5, tierras_puntera=.5, relleno=Estrato(espesor=5, gamma=19, gamma_sat=20, phi=30),
             estratos=[Estrato(espesor=80, gamma=19, gamma_sat=20, phi=26, c=3, cu=40)], sismo=SismoMuro(ag=.3, S=1.2))
    assert global_muro(m, sismo=True, hondo=2.0)[0].F < 0.861
    assert next(c for c in comprobaciones(m) if c.clave == "sismo_global").estado.name == "NO_COMPROBADO"


def test_30_la_profundidad_declarada_es_la_buscada():
    """Talud de 8°, más tendido que alto el muro: se buscaba hasta 26,7 m y se declaraban 20,1."""
    from foundationcalc.muros.terreno import tope
    m = Muro(H=5, e_coronacion=.3, e_base=.5, puntera=1, talon=2.6, canto=.5, tierras_puntera=.5, relleno=Estrato(espesor=6, gamma=19, phi=30),
             estratos=[Estrato(espesor=80, gamma=19, phi=26, c=3, cu=60)], sismo=SismoMuro(ag=.2, S=1.2), talud_frontal=TaludFrontal(beta=8, altura=5, berma=0))
    r = global_muro(m, sismo=True)[0]
    assert tope(m) == pytest.approx(1.5 * 5 / math.tan(math.radians(8)) / 2)
    assert r.R - r.yc <= tope(m) + 1e-6


def test_29_el_cumple_dice_hasta_que_profundidad():
    """Con cu = 150 hasta el infinito, F es 1,60; 1,18 al doble de profundidad y 0,85 al triple: el CUMPLE ha de decir hasta dónde vale."""
    from foundationcalc.zapatas import AccionSismica, Sismo
    z = Zapata(Lx=3, Ly=2, h=.6, D=2.5, pilar_x=.4, pilar_y=.4, estratos=[Estrato(espesor=60, gamma=19, gamma_sat=21, phi=30, c=10, cu=150)],
               acciones=[Accion(nombre="G", tipo="G", N=900)], talud_frontal=TaludFrontal(beta=15, altura=10, berma=1, lado="+x"),
               sismo=Sismo(ag=.2, S=1.2, acciones=[AccionSismica(nombre="E", Vx=0)]))
    comp = zc._global_sismo(z)
    assert comp.estado.name == "CUMPLE" and "F baja a 1," in comp.detalle and "m bajo el apoyo" in comp.detalle


def test_27_zapata_rigida_el_terreno_no_sale_por_su_frente():
    """Carga hacia el lado contrario al talud: daba 0,72 con un arco que cruzaba el apoyo por delante de la carga."""
    z = Zapata(Lx=2, Ly=2, h=.6, D=.8, pilar_x=.4, pilar_y=.4, estratos=[Estrato(espesor=60, gamma=19, gamma_sat=21, phi=22, c=20)],
               acciones=[Accion(nombre="G", tipo="G", origen="peso", N=400, My=-331.7)], talud_frontal=TaludFrontal(beta=10, altura=5, berma=0, lado="+x"))
    c = talud.estabilidad_global(z, zc.peso(z))[0]
    assert c.F == pytest.approx(0.938, abs=.01)
    assert c.xc - math.sqrt(c.R ** 2 - (c.yc + .8) ** 2) < 2e-3
