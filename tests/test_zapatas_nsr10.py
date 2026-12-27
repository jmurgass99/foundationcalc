"""Zapatas con la NSR-10: ejemplo publicado, cálculos a mano y casos que no pueden darse por buenos."""

import math

import pytest

from foundationcalc.zapatas import (
    AccionNSR10, Armado, Centradora, CombinacionNSR10, Estrato, ZapataNSR10, calcular_lote, cargar, comprobar, dimensionar, guardar, leer_csv, memoria_pdf, pilares_a_csv,
)
from foundationcalc.zapatas import nsr10
from foundationcalc.zapatas.__main__ import _ejemplo, _ejemplo_nsr10, main
from foundationcalc.zapatas.entrada import PLANTILLA_CSV, PLANTILLA_CSV_NSR10, leer_armado, texto_armado

SUELO = Estrato(nombre="Arena", espesor=10, gamma=18, gamma_sat=20, phi=32, E=40)
E0 = [dict(nombre="E", tipo="E")]                      # sismo nulo, declarado
FT, IN, KIP = 0.3048, 0.0254, 4.4482216


def zapata(acciones=None, sismo=True, **k):
    acc = [dict(nombre="D", tipo="D", N=500)] if acciones is None else acciones
    base = dict(Lx=2.0, Ly=2.0, h=0.5, D=1.5, pilar_x=0.4, pilar_y=0.4, estratos=[SUELO], disipacion="DMI", licuefaccion_descartada=True)
    if "combinaciones" not in k:
        base["acciones"] = acc + (E0 if sismo else [])
    return ZapataNSR10(**(base | k))


def estado(r, clave):
    return r[clave].estado.value


# --------------------------------------------------------------- contraste publicado
def test_ejemplo_del_aci_zapata_cuadrada():
    """concrete.org, «318-Example-1»: 12×12 ft, h = 30 in, columna 24 in, f'c 4 ksi, D = 541 y L = 194 kip. Peso de la zapata despreciado.

    Las ecuaciones de cortante, flexión y aplastamiento de esa edición (318-14) son las del Título C; los factores métricos (0,17 y 0,33)
    difieren de los de psi hasta un 2 %. El ejemplo usa la d de la capa superior en todo.
    """
    r = comprobar(zapata([dict(nombre="D", tipo="D", N=541 * KIP), dict(nombre="L", tipo="L", N=194 * KIP)], Lx=12 * FT, Ly=12 * FT, h=30 * IN, D=30 * IN,
                         pilar_x=24 * IN, pilar_y=24 * IN, fc=27.58, fy=413.7, recubrimiento=76.2, gamma_hormigon=1e-6,
                         armado_x=Armado(diametro=25.4, separacion=270, n=13), armado_y=Armado(diametro=25.4, separacion=270, n=13)))
    kft = KIP * FT
    assert r["cortante_y"].Ed == pytest.approx(231 * KIP, rel=0.01)
    assert r["cortante_y"].Rd == pytest.approx(348 * KIP, rel=0.03)
    assert r["flexion_y"].Ed == pytest.approx(1005 * kft, rel=0.01)
    arm = next(a for a in r.armados if a.direccion == "Y")
    assert arm.d == pytest.approx(25.5 * IN, rel=1e-3) and arm.As_nec == pytest.approx(8.91 * 645.16, rel=0.01)
    assert nsr10.cuantia_minima(420) * 144 * 30 == pytest.approx(7.8, rel=0.01)         # con 413,7 MPa exactos la norma pide 0,0020
    assert r["aplastamiento"].Ed == pytest.approx(960 * KIP, rel=0.002) and r["aplastamiento"].Rd == pytest.approx(2546 * KIP, rel=0.002)
    # Cortante en dos direcciones con la d del ejemplo: φVc = 958 kip en un perímetro de 198 in
    assert 0.75 * nsr10.cortante_dos_direcciones(27.58, 198 * IN, 25.5 * IN, 1) * 1e3 * 198 * IN * 25.5 * IN == pytest.approx(958 * KIP, rel=0.01)
    p = r["punzonamiento"]                              # con la d media, 26 in
    q, lado = 960 * KIP / (144 * FT ** 2), 50 * IN
    assert p.Ed * 4 * lado * 26 * IN == pytest.approx(960 * KIP - q * lado ** 2, rel=0.003)
    # ld = 28,5 in con cb/db limitado a 2,5
    assert nsr10.longitud_desarrollo(25.4, 27.58, 413.7, 100) == pytest.approx(28.5 * 25.4, rel=0.01)


# ------------------------------------------------------------------------- a mano
def test_combinaciones_del_decreto_092():
    z = zapata([dict(nombre="D", tipo="D", N=100), dict(nombre="L", tipo="L", N=10), dict(nombre="R", tipo="Lr", N=1), dict(nombre="G", tipo="Gr", N=2),
                dict(nombre="W", tipo="W", N=1000, servicio=0.64)], sismo=False)
    c = nsr10.generar(z)
    res, ser = ({round(x.N, 4) for x in c[k]} for k in ("resistencia", "servicio"))
    assert {140, 120 + 16 + 0.5, 120 + 16 + 1, 120 + 3.2 + 10, 120 + 3.2 + 500, 120 + 1000 + 10 + 1, 90 + 1000} <= res
    assert max(res) == 1131 and 1600 not in {x - 90 for x in res}                          # 1,0·W, no el 1,6·W de 2010
    assert {110, 102, 100 + 7.5 + 1.5, 740, 100 + 0.75 * 640 + 7.5 + 1.5, 60 + 640} <= ser and max(ser) == 740
    assert not any(b in x.nombre and "·R" in x.nombre for x in c["resistencia"] for b in ("·G",))      # cubierta: una u otra


def test_sismo_cien_y_treinta():
    z = zapata([dict(nombre="D", tipo="D", N=100), dict(nombre="X", tipo="E", direccion="x", My=10), dict(nombre="Y", tipo="E", direccion="y", Mx=20)], sismo=False)
    pares = {(round(c.My, 6), round(c.Mx, 6)) for c in nsr10.generar(z)["resistencia"] if c.g_peso == 0.9}
    assert pares == {(s * 10, t * 6) for s in (1, -1) for t in (1, -1)} | {(s * 3, t * 20) for s in (1, -1) for t in (1, -1)}


def test_pedestal_sube_el_brazo_y_pesa():
    a = [dict(nombre="D", tipo="D", N=300, Vx=20)]
    c = next(c for c in nsr10.generar(zapata(a, pedestal=0.8))["resistencia"] if c.g_peso == 1.4)
    assert c.My == pytest.approx(1.4 * 20 * 0.8) and c.N == pytest.approx(1.4 * (300 + 0.16 * 0.8 * 24))


def test_vuelco_y_deslizamiento_a_mano():
    z = zapata([dict(nombre="D", tipo="D", N=200), dict(nombre="W", tipo="W", My=60, Vx=40)], mu=0.4)
    P = 4 * 0.5 * 24 + (4 - 0.16) * 1.0 * 18
    r = comprobar(z)
    M = 60 + 40 * 0.5
    esperado = max(M / (0.6 * (200 + P) * 1.0), 1.5 * M / (200 + P), M / (0.9 * (200 + P)))
    assert r["vuelco"].aprovechamiento == pytest.approx(esperado)
    assert r["deslizamiento"].aprovechamiento == pytest.approx(max(40 / (0.4 * 0.6 * (200 + P)), 1.6 * 40 / (0.4 * (200 + P))))


def test_levantamiento_no_se_resta_del_peso():
    """Una succión vuelca: en D + W se le exige el factor entero, no el del axil neto."""
    z = zapata([dict(nombre="D", tipo="D", N=100), dict(nombre="W", tipo="W", N=-100)])
    P = 4 * 0.5 * 24 + 3.84 * 18
    assert comprobar(z)["vuelco"].aprovechamiento == pytest.approx(max(100 / (0.6 * (100 + P)), 150 / (100 + P)))


def test_presion_admisible_es_la_maxima():
    z = zapata([dict(nombre="D", tipo="D", N=400, My=40)], q_adm=200)
    V = 400 + 4 * 0.5 * 24 + 3.84 * 18
    assert comprobar(z)["q_adm"].Ed == pytest.approx(V / 4 + 6 * 40 / 8)


def test_capacidad_portante_con_los_dos_factores():
    r = comprobar(zapata())
    V = 500 + 4 * 0.5 * 24 + 3.84 * 18

    def qu(phi):
        f = math.radians(phi)
        nq = math.exp(math.pi * math.tan(f)) * math.tan(math.pi / 4 + f / 2) ** 2
        return 27 * nq * (1 + math.sin(f)) + 0.5 * 18 * 2 * 2 * (nq - 1) * math.tan(f) * 0.7
    assert r["hundimiento"].Rd == pytest.approx(4 * qu(32) / 3) and r["hundimiento"].Ed == pytest.approx(V)
    assert r["hundimiento_fsb"].Rd == pytest.approx(4 * qu(math.degrees(math.atan(math.tan(math.radians(32)) / 1.5))))


def test_flexion_a_mano_y_transicion_de_phi():
    e = nsr10._Eje(zapata(), "x")
    d, As = 0.4, 2000.0
    a = As * 420 / (0.85 * 21 * 2000)
    assert e.resistente(As, d)[0] == pytest.approx(0.9 * As * 420 * (400 - a / 2) / 1e6)
    c = 0.003 * 400 / (0.003 + 0.0035)                 # εt = 0,0035
    As = 0.85 * 21 * 2000 * 0.85 * c / 420
    phi = 0.65 + 0.25 * (0.0035 - 0.0021) / (0.005 - 0.0021)
    assert e.resistente(As, d) == pytest.approx((phi * As * 420 * (400 - 0.425 * c) / 1e6, 0.0035))
    M = 0.9 * 1500 * 420 * (400 - 1500 * 420 / (0.85 * 21 * 2000) / 2) / 1e6
    assert e.as_flexion(M, d) == pytest.approx(1500)
    assert [nsr10.beta1(f) for f in (21, 28, 35, 70)] == pytest.approx([0.85, 0.85, 0.80, 0.65])
    assert [nsr10.cuantia_minima(f) for f in (280, 420, 550)] == pytest.approx([0.0020, 0.0018, 0.0014])


def test_banda_central_en_zapata_rectangular():
    r = comprobar(zapata(Lx=3.0, Ly=1.5))
    q = (1.4 * 500) / 4.5
    assert r["flexion_x"].Ed == pytest.approx(q * 1.5 * 1.3 ** 2 / 2, rel=2e-3)
    assert r["flexion_y"].Ed == pytest.approx(q * 3.0 * 0.55 ** 2 / 2 * 2 * 2 / 3, rel=2e-3)


def test_aplastamiento_en_las_dos_caras():
    """C.15.8.1.1: la columna no tiene la ayuda de √(A2/A1)."""
    acc, k = [dict(nombre="D", tipo="D", N=1300), dict(nombre="L", tipo="L", N=600)], dict(Lx=3.0, Ly=3.0, h=0.8)
    r = comprobar(zapata(acc, **k))
    assert r["aplastamiento"].estado.value == "CUMPLE" and estado(r, "aplastamiento_columna") == "NO COMPROBADO" and r.estado == "INCOMPLETO"
    r = comprobar(zapata(acc, fc_columna=35, **k))
    assert r["aplastamiento_columna"].Rd == pytest.approx(0.65 * 0.85 * 35e3 * 0.16) and r["aplastamiento_columna"].Ed == pytest.approx(1.2 * 1300 + 1.6 * 600)
    assert r.estado == "CUMPLE"


def test_phi_de_cortante_con_sismo_en_dos_direcciones():
    acc = [dict(nombre="D", tipo="D", N=900), dict(nombre="E", tipo="E", N=150, My=170, Vx=60)]
    dmi, des = (comprobar(zapata(acc, sismo=False, Lx=2.8, Ly=2.8, h=0.6, disipacion=x))["punzonamiento"] for x in ("DMI", "DES"))
    assert "E" in des.combinacion and des.Ed == dmi.Ed and des.Rd == pytest.approx(dmi.Rd * 0.60 / 0.75)


def test_segunda_capa_apoya_en_la_primera():
    r = comprobar(zapata(armado_x=Armado(diametro=25.4, separacion=150), armado_y=Armado(diametro=12.7, separacion=100)))
    assert {a.direccion: a.d for a in r.armados} == pytest.approx({"X": 0.5 - 0.075 - 0.0127, "Y": 0.5 - 0.075 - 0.0254 - 0.00635})


# ------------------------------------------------------------ nunca CUMPLE por falta de datos
def test_completa_cumple():
    assert comprobar(zapata()).estado == "CUMPLE"


@pytest.mark.parametrize("cambio,clave", [
    (dict(sismo=False), "sismo"), (dict(licuefaccion_descartada=False), "licuefaccion"), (dict(disipacion=None), "disipacion"),
    (dict(estratos=[Estrato(espesor=9, gamma=18, phi=32)]), "asiento"), (dict(estratos=[Estrato(espesor=9, gamma=18, E=30)]), "hundimiento"),
    (dict(estratos=[Estrato(espesor=9, gamma=18, cu=200, E=30)]), "hundimiento"),        # con sismo no vale el no drenado
])
def test_lo_que_falta_deja_incompleto(cambio, clave):
    r = comprobar(zapata(**cambio))
    assert r.estado == "INCOMPLETO" and estado(r, clave) == "NO COMPROBADO"


def test_solo_con_estudio_geotecnico():
    r = comprobar(zapata(estratos=[Estrato(espesor=9, gamma=18)], q_adm=250, mu=0.35, q_adm_incluye_asentamiento=True))
    assert r.estado == "CUMPLE"


def test_traccion_y_refuerzo_superior():
    acc = [dict(nombre="D", tipo="D", N=60), dict(nombre="W", tipo="W", N=-160)]
    r = comprobar(zapata(acc, Lx=3.0, Ly=3.0, h=0.35, D=2.0, armado_x=Armado(diametro=15.9, separacion=150), armado_y=Armado(diametro=15.9, separacion=150)))
    assert estado(r, "traccion_union") == "NO COMPROBADO" and estado(r, "punzonamiento_sup") == "NO COMPROBADO" and r.estado != "CUMPLE"
    acc[1]["tipo"] = "E"
    r = comprobar(zapata(acc, sismo=False, Lx=3.0, Ly=3.0, h=0.35, D=2.0, disipacion="DES", armado_x=Armado(diametro=15.9, separacion=150)))
    assert estado(r, "flexion_sup_x") == "NO COMPROBADO"            # C.21.12.2.4: arriba hace falta refuerzo aunque baste el concreto
    assert any(a.cara == "superior" and a.direccion == "Y" for a in r.armados) and r["cortante_y"].detalle.endswith("0,60")


def test_viento_sin_relacion_de_servicio_avisa():
    r = comprobar(zapata([dict(nombre="D", tipo="D", N=500), dict(nombre="W", tipo="W", Vx=10)]))
    assert any("relación de servicio" in a for a in r.avisos)


def test_combinaciones_importadas():
    def comb(*fs, **v):
        return [CombinacionNSR10(nombre=f"{t}{f}", tipo=t, factor_D=f, sismo=True, N=300 * f, **v) for t, f in fs]
    completas = (("resistencia", 1.2), ("resistencia", 0.9), ("servicio", 1.0), ("servicio", 0.6))
    sismicas = comb(*completas, My=20, Vx=10)
    solo_sismo = comprobar(zapata(combinaciones=sismicas))
    assert solo_sismo.estado == "INCOMPLETO" and estado(solo_sismo, "combinaciones_gravedad") == "NO COMPROBADO"
    normales = [CombinacionNSR10(nombre=f"n{t}", tipo=t, factor_D=f, N=300 * f) for t, f in (completas[0], completas[2])]
    assert comprobar(zapata(combinaciones=sismicas + normales)).estado == "CUMPLE"
    assert estado(comprobar(zapata(combinaciones=sismicas[:3] + normales)), "vuelco") == "NO COMPROBADO"
    with pytest.raises(ValueError, match="servicio"):
        zapata(combinaciones=comb(*completas[:2]))


def test_columna_de_borde_no_se_da_por_buena():
    r = comprobar(zapata([dict(nombre="D", tipo="D", N=150)], exc_x=0.7))
    assert estado(r, "punzonamiento") != "CUMPLE"


def test_agua_que_levanta():
    ligera = zapata([dict(nombre="D", tipo="D", N=1)], D=3.0, h=0.3, gamma_relleno=8, nivel_freatico=0.0)
    assert estado(comprobar(ligera), "vuelco") == "NO CUMPLE"


@pytest.mark.parametrize("cambio", [
    dict(acciones=[dict(nombre="G", tipo="G", N=1)]), dict(acciones=[dict(nombre="L", tipo="L", N=1)]), dict(fck=25), dict(criterios=dict(fs_capacidad=2.0)),
    dict(acciones=[dict(nombre="D", tipo="D", N=1, servicio=0.6)]), dict(q_Rk=300)])
def test_entradas_que_se_rechazan(cambio):
    with pytest.raises(ValueError):
        zapata(**cambio)


def test_no_se_mezcla_con_el_eurocodigo():
    with pytest.raises(ValueError):
        leer_csv(PLANTILLA_CSV, "NSR-10")
    with pytest.raises(ValueError):
        leer_csv(PLANTILLA_CSV_NSR10)
    with pytest.raises(ValueError):
        Centradora(L=5, b=0.4, h=0.6, medianera=_ejemplo_nsr10(), interior=_ejemplo_nsr10())
    assert AccionNSR10(nombre="g", tipo="Gr").tipo == "Gr"


# ----------------------------------------------------------- dimensionar, ficheros y página
@pytest.mark.parametrize("rel,N,M", [(1.0, 700, 0), (1.5, 400, 60)])
def test_dimensionar_cumple_y_no_sobra(rel, N, M):
    z = zapata([dict(nombre="D", tipo="D", N=N, My=M), dict(nombre="L", tipo="L", N=N / 2)])
    r = dimensionar(z, relacion=rel)
    assert r.estado == "CUMPLE"
    t = r.zapata
    menor = t.model_copy(update=dict(Lx=round(t.Lx - 0.1 * rel - 0.05, 2), Ly=round(t.Ly - 0.1, 2)))
    assert comprobar(menor).estado == "NO CUMPLE"


def test_ficheros_y_linea_de_ordenes(tmp_path, capsys):
    p, c, pdf = tmp_path / "z.json", tmp_path / "z.csv", tmp_path / "z.pdf"
    assert main([str(p), "--csv", str(c), "--plantilla", "--norma", "NSR-10"]) == 0
    assert cargar(p) == _ejemplo_nsr10()
    assert main([str(p), "--csv", str(c), "--pdf", str(pdf)]) == 1                      # INCOMPLETO: falta la licuación
    assert pdf.read_bytes().startswith(b"%PDF") and "INCOMPLETO" in capsys.readouterr().out
    guardar(_ejemplo(), p)
    assert cargar(p) == _ejemplo()


def test_lote_igual_que_cada_zapata():
    base = _ejemplo_nsr10().model_copy(update=dict(licuefaccion_descartada=True))
    filas = calcular_lote(base, PLANTILLA_CSV_NSR10)
    assert [(f.comprobada, f.resultado.estado) for f in filas] == [(True, "CUMPLE"), (False, "CUMPLE")]
    pilares = leer_csv(PLANTILLA_CSV_NSR10, "NSR-10")
    assert leer_csv(pilares_a_csv(pilares), "NSR-10") == pilares
    assert memoria_pdf([f.resultado for f in filas]).startswith(b"%PDF")
    combinacion = "pilar;nombre;tipo;factor_D;sismo;N\nP;a;resistencia;1,2;no;10\n"
    leida = leer_csv(combinacion, "NSR-10")
    assert leida["P"]["combinaciones"][0].factor_D == 1.2 and leer_csv(pilares_a_csv(leida), "NSR-10") == leida
    with pytest.raises(ValueError, match="factor_D"):
        leer_csv(combinacion.replace("1,2", ""), "NSR-10")


@pytest.mark.parametrize("texto,db,s,n", [("12 No. 4 c/190 mm", 12.7, 190, 12), ("#5@20", 15.9, 200, None), ("No. 6 c/25 cm con gancho", 19.1, 250, None)])
def test_barras_en_octavos(texto, db, s, n):
    a = leer_armado(texto)
    assert (a.diametro, a.separacion, a.n) == (db, s, n) and leer_armado(texto_armado(a)) == a


def test_pagina_web_nsr10():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string("from foundationcalc.dashboard.zapata_page import pagina\npagina()", default_timeout=60).run()
    next(r for r in at.radio if r.label == "Norma").set_value("NSR-10").run()
    assert not at.exception and not at.error
    next(b for b in at.button if b.label == "Dimensionar").click().run()
    assert not at.exception and "INCOMPLETO" in at.warning[0].value
    next(c for c in at.checkbox if "licuación" in c.label).check().run()
    next(b for b in at.button if b.label == "Comprobar").click().run()
    assert not at.exception and "CUMPLE" in at.success[0].value
    next(u for u in at.get("file_uploader") if u.label == "CSV de zapatas").upload("obra.csv", PLANTILLA_CSV_NSR10.encode("cp1252"), "text/csv").run()
    next(b for b in at.button if b.label == "Calcular el cuadro").click().run()
    assert not at.exception and not at.error


def test_segunda_capa_tambien_con_eurocodigo():
    z = _ejemplo()
    d = {a.direccion: a.d for a in comprobar(z.model_copy(update=dict(armado_x=Armado(diametro=25, separacion=150), armado_y=Armado(diametro=12, separacion=100)))).armados
         if a.cara == "inferior"}
    assert d["X"] - d["Y"] == pytest.approx((25 / 2 + 12 / 2) / 1000)
