"""Zapata aislada (foundationcalc.zapatas) contra oráculos que no usan su código:
soluciones cerradas, integración bruta y desarrollos a mano escritos aquí."""

from __future__ import annotations

import io
import math

import numpy as np
import pytest
from pydantic import ValidationError

from foundationcalc.zapatas import (
    Accion, AccionSismica, Armado, Coeficientes, CombinacionDirecta, Estado, Estrato, Sismo, Zapata, calcular_lote, cargar, comprobar,
    dimensionar, guardar, leer_csv, memoria_pdf, pilares_a_csv, tabla_lote,
)
from foundationcalc.zapatas.calculo import hundimiento_critico, tension_efectiva
from foundationcalc.zapatas.combinaciones import generar
from foundationcalc.zapatas.entrada import PLANTILLA_CSV, leer_armado, leer_texto, texto_armado
from foundationcalc.zapatas.presiones import resolver, vuelo

ARENA = Estrato(nombre="Arena", espesor=10, gamma=19, gamma_sat=20, phi=32, E=40)


def zapata(**kw) -> Zapata:
    base = dict(Lx=2.5, Ly=2.0, h=0.6, D=1.5, pilar_x=0.4, pilar_y=0.4, estratos=[ARENA],
                acciones=[Accion(nombre="G", tipo="G", N=800)])
    return Zapata(**(base | kw))


# ------------------------------------------------------------------ presiones
def test_nucleo_es_navier():
    p = resolver(1000, 0.2, 0.1, 3, 2)
    q = 1000 / 6
    assert p.q_max == pytest.approx(q * (1 + 6 * 0.2 / 3 + 6 * 0.1 / 2))
    assert p.q_min == pytest.approx(q * (1 - 6 * 0.2 / 3 - 6 * 0.1 / 2))


def test_despegue_uniaxial_es_el_triangulo():
    p = resolver(1000, 0.8, 0, 3, 2)
    assert p.q_max == pytest.approx(2 * 1000 / (3 * (1.5 - 0.8) * 2), rel=1e-3)


def test_despegue_biaxial_con_contacto_triangular_es_el_tetraedro():
    # e ≥ L/4 en los dos ejes: contacto triangular de catetos 4·(L/2 − e) y q_max = 6V/(a·b).
    p = resolver(1000, 0.7, 0.6, 2.4, 2.0)
    assert p.q_max == pytest.approx(6 * 1000 / (4 * 0.5 * 4 * 0.4), rel=3e-3)


@pytest.mark.parametrize("ex,ey", [(0.4, 0.4), (0.6, 0.1), (-0.5, 0.45), (0.9, -0.05)])
def test_equilibrio_por_integracion_bruta(ex, ey):
    Lx, Ly, V = 2.4, 2.0, 1000.0
    p = resolver(V, ex, ey, Lx, Ly)
    n = 1200
    x = ((np.arange(n) + 0.5) / n - 0.5) * Lx
    y = ((np.arange(n) + 0.5) / n - 0.5) * Ly
    X, Y = np.meshgrid(x, y, indexing="ij")
    q = np.maximum(p.a + p.b * X + p.c * Y, 0)
    dA = Lx * Ly / n ** 2
    assert q.sum() * dA == pytest.approx(V, rel=2e-3)
    assert (q * X).sum() * dA == pytest.approx(V * ex, abs=2e-3 * V)
    assert (q * Y).sum() * dA == pytest.approx(V * ey, abs=2e-3 * V)
    # y el momento del vuelo, integrado a lo bruto
    m = ((q - 20) * (X - 0.14) * (X > 0.14)).sum() * dA
    assert vuelo(p, 20, "x", 1, 0.14, 0.14)[1] == pytest.approx(m, rel=1e-2)


def test_servicios_antiguos_resuelven_el_despegue_biaxial():
    """Con e = L/4 en los dos ejes devolvían 4·N/A (Navier) en vez de 6·N/A."""
    from foundationcalc.services.footings import IsolatedFootingInput, _compute_pressures
    viejo, _ = _compute_pressures(IsolatedFootingInput(L_x=2, L_y=2, thickness=0.5, N=1000, M_x=500, M_y=500))
    assert resolver(1000, 0.5, 0.5, 2, 2).q_max == pytest.approx(1500, rel=3e-3)       # 6·1000/(2·2)
    assert viejo["q_max"] == pytest.approx(1500, rel=3e-3)

    from foundationcalc import BasePressureAnalysis, Column, RectangularFoundation
    from foundationcalc.core.loading import CombinationEntry, LoadCombination, PointLoad
    c = BasePressureAnalysis(RectangularFoundation(length=2000, width=2000),
                             Column(length=400, width=400, pos_x=1000, pos_y=1000)).calculate_pressures(
        LoadCombination(name="c", entries=[CombinationEntry(load=PointLoad(fz=1000, mx=500, my=500))]), include_self_weight=False)
    assert c.q4 == c.q_max == pytest.approx(1500, rel=3e-3)
    assert c.active_area_m2 == pytest.approx(2.0, rel=1e-2) and c.q_min == 0


# -------------------------------------------------------------- combinaciones
def test_combinaciones_a_mano():
    z = zapata(acciones=[
        Accion(nombre="G", tipo="G", N=100), Accion(nombre="Q", tipo="Q", categoria="residencial", N=10),
        Accion(nombre="W+", tipo="Q", categoria="viento", grupo="w", My=1),
        Accion(nombre="W-", tipo="Q", categoria="viento", grupo="w", My=-1)])
    c = generar(z)
    esperadas = set()
    for g in (1.35, 1.0):
        esperadas |= {(g * 100, 0.0), (g * 100 + 15, 0.0)}
        for s in (1, -1):
            esperadas |= {(g * 100, 1.5 * s), (g * 100 + 15, 0.9 * s), (g * 100 + 10.5, 1.5 * s)}
    assert {(round(x.N, 6), round(x.My, 6)) for x in c["ELU"]} == {(round(a, 6), round(b, 6)) for a, b in esperadas}
    assert {(round(x.N, 6), round(x.My, 6)) for x in c["ELS-cp"]} == {(100, 0), (103, 0)}
    assert not any("W+" in x.nombre and "W-" in x.nombre for x in c["ELU"])


# ----------------------------------------------------------------- geotecnia
def test_hundimiento_drenado_a_mano_con_freatico():
    z = zapata(nivel_freatico=1.0, acciones=[Accion(nombre="G", tipo="G", N=800, My=60, Vx=50)])
    # Peso eficaz: 2,5·2·0,6·25 + 0,9·(5 − 0,16)·18 − 9,81·0,5·5
    W = 75 + 78.408 - 24.525
    V, M, H = 1.35 * (800 + W), 1.35 * (60 + 50 * 0.6), 1.35 * 50
    e = M / V
    lx, ly = 2.5 - 2 * e, 2.0
    B, L, A = min(lx, ly), max(lx, ly), lx * ly
    f = math.radians(32)
    Nq = math.exp(math.pi * math.tan(f)) * math.tan(math.pi / 4 + f / 2) ** 2
    Ng = 2 * (Nq - 1) * math.tan(f)
    assert lx > ly                                   # H va según L'
    m = (2 + L / B) / (1 + L / B)
    k = 1 - H / V
    q = 19 * 1.0 + (20 - 9.81) * 0.5
    r = q * Nq * (1 + B / L * math.sin(f)) * k ** m + 0.5 * (20 - 9.81) * B * Ng * (1 - 0.3 * B / L) * k ** (m + 1)
    c = comprobar(z)["hundimiento"]
    peor = hundimiento_critico(z)
    assert "1,35·G" in peor["comb"]
    assert c.Rd == pytest.approx(r * A / 2.15, rel=1e-6)
    assert c.Ed == pytest.approx(V, rel=1e-6)


def test_factores_de_capacidad_phi_25():
    # Valores de tabla del Anexo D para φ' = 25°
    z = zapata(estratos=[ARENA.model_copy(update={"phi": 25.0, "c": 30.0})])
    h = hundimiento_critico(z)
    assert (h["Nq"], h["Nc"], h["Ng"]) == pytest.approx((10.66, 20.72, 9.01), abs=0.01)


def test_hundimiento_sin_drenaje_a_mano():
    z = zapata(estratos=[Estrato(nombre="Arcilla", espesor=10, gamma=19, cu=80, E=15)])
    V = 1.35 * (800 + 75 + 78.408)
    R = ((math.pi + 2) * 80 * (1 + 0.2 * 2 / 2.5) + 19 * 1.5) * 5
    c = comprobar(z)["hundimiento"]
    assert (c.Ed, c.Rd) == pytest.approx((V, R / 2.15), rel=1e-9)


def test_estrato_debil_bajo_la_base_gobierna():
    fuerte = ARENA.model_copy(update={"espesor": 2.0})
    debil = Estrato(nombre="Fango", espesor=5, gamma=16, cu=20, E=3)
    solo = comprobar(zapata())["hundimiento"]
    con = comprobar(zapata(estratos=[fuerte, debil]))["hundimiento"]
    assert con.estado is Estado.NO_CUMPLE and "Fango" in con.detalle and con.Rd < solo.Rd


def test_deslizamiento_y_excentricidad_a_mano():
    z = zapata(acciones=[Accion(nombre="G", tipo="G", N=400), Accion(nombre="W", tipo="Q", categoria="viento", Vx=100)])
    r = comprobar(z)
    V = 400 + 153.408
    assert r["deslizamiento"].Rd == pytest.approx(V * math.tan(math.radians(24)) / 1.1)        # 3/4·φ'
    assert r["deslizamiento"].Ed == pytest.approx(150)
    assert r["excentricidad"].Ed == pytest.approx(150 * 0.6 / V)


def test_vuelco_a_mano():
    z = zapata(acciones=[Accion(nombre="G", tipo="G", N=100), Accion(nombre="W", tipo="Q", categoria="viento", My=120, Vx=50),
                         Accion(nombre="Q", tipo="Q", categoria="oficinas", N=200)])
    v = comprobar(z)["vuelco"]
    assert v.Ed == pytest.approx(1.5 * (120 + 50 * 0.6))
    assert v.Rd == pytest.approx(0.9 * (100 + 153.408) * 1.25)          # la sobrecarga favorable no cuenta


def test_tension_efectiva_por_estratos():
    z = zapata(nivel_freatico=3, estratos=[Estrato(espesor=2, gamma=18, gamma_sat=19), Estrato(espesor=5, gamma=20, gamma_sat=21)])
    assert tension_efectiva(z, 5) == pytest.approx(2 * 18 + 20 + 2 * (21 - 9.81))


def test_asiento_a_mano():
    z = zapata()
    q = (800 + 153.408) / 5 - 19 * 1.5
    s, t, dz = 0.0, 0.0, 0.01
    while True:
        zm = t + dz / 2
        m, n = 1.0 / zm, 1.25 / zm                    # Newmark para un cuarto de zapata, en forma de arcotangente
        R = math.sqrt(m * m + n * n + 1)
        I = (math.atan(m * n / R) + m * n / R * (1 / (1 + m * m) + 1 / (1 + n * n))) / (2 * math.pi)
        if 4 * I * q < 0.2 * 19 * (1.5 + zm):
            break
        s, t = s + 4 * I * q * dz / 40, t + dz
    assert comprobar(z)["asiento"].Ed == pytest.approx(s, rel=0.03)


# ------------------------------------------------------------------ hormigón
def test_hormigon_a_mano_carga_centrada():
    z = zapata(armado_x=Armado(diametro=16, separacion=200), armado_y=Armado(diametro=16, separacion=200))
    r = comprobar(z)
    N = 1.35 * 800
    # El peso repartido se equilibra con el terreno: solo cuenta N/A, salvo el hueco del pilar, que no existe en p − w
    p = N / 5
    vx = 1.25 - 0.14
    assert r["flexion_x"].Ed == pytest.approx(p * 2 * vx ** 2 / 2, rel=1e-6)
    n = math.ceil((2000 - 100 - 16) / 200) + 1
    As, d = n * math.pi * 64, 0.6 - 0.058
    fyd, fcd = 500 / 1.15, 25 / 1.5
    zb = min(d * 1e3 - As * fyd / (2 * 2000 * fcd), 0.95 * d * 1e3)
    assert r["flexion_x"].Rd == pytest.approx(As * fyd * zb / 1e6, rel=1e-6)
    k = 1 + math.sqrt(200 / 542)
    vrd = max(0.12 * k * (100 * As / (2000 * 542) * 25) ** (1 / 3), 0.035 * k ** 1.5 * 5)
    assert r["cortante_x"].Ed == pytest.approx(p * 2 * (1.25 - 0.2 - d), rel=1e-6)
    assert r["cortante_x"].Rd == pytest.approx(vrd * 2000 * 542 / 1e3, rel=1e-6)


def test_punzonamiento_a_mano():
    z = zapata(Lx=3.0, Ly=3.0, armado_x=Armado(diametro=16, separacion=150), armado_y=Armado(diametro=16, separacion=150))
    r = comprobar(z)
    d = 0.6 - 0.05 - 0.016
    n = math.ceil((3000 - 116) / 150) + 1
    As = n * math.pi * 64
    rho = math.sqrt(As / 3000 / 542 * As / 3000 / 526)
    k = 1 + math.sqrt(0.2 / d)
    v = max(0.12 * k * (100 * rho * 25) ** (1 / 3), 0.035 * k ** 1.5 * 5) * 1e3
    peor = 0
    for a in np.linspace(0.1 * d, 2 * d, 2000):
        u = 1.6 + 2 * math.pi * a
        red = 1080 * (1 - (0.16 + 1.6 * a + math.pi * a * a) / 9)
        peor = max(peor, 1.15 * red / (u * d) / (v * 2 * d / a))
    assert r["punzonamiento"].aprovechamiento == pytest.approx(peor, rel=2e-3)
    assert r["biela"].Rd == pytest.approx(0.4 * 0.6 * 0.9 * 25 / 1.5 * 1e3)


def test_despegue_pide_armadura_superior():
    z = zapata(Lx=5, Ly=2, h=0.4, D=3.0, acciones=[Accion(nombre="G", tipo="G", N=300),
                                                Accion(nombre="W", tipo="Q", categoria="viento", My=700)])
    r = comprobar(z)
    assert any(a.cara == "superior" and a.direccion == "X" for a in r.armados)
    assert any("cara superior" in a for a in r.avisos)


# --------------------------------------------------------- estados y búsqueda
def test_lo_que_falta_no_se_da_por_bueno():
    r = comprobar(zapata(estratos=[Estrato(espesor=10, gamma=19, phi=35)]))
    assert r["asiento"].estado is Estado.NO_COMPROBADO and r.estado == "INCOMPLETO"
    r = comprobar(zapata(acciones=[], combinaciones=[CombinacionDirecta(nombre="C1", tipo="ELU", N=1000)]))
    for k in ("vuelco", "asiento", "fisuracion_x"):
        assert r[k].estado is Estado.NO_COMPROBADO
    assert r.estado == "INCOMPLETO"


def test_levantamiento_no_cumple():
    r = comprobar(zapata(acciones=[Accion(nombre="G", tipo="G", N=50), Accion(nombre="W", tipo="Q", categoria="viento", N=-400)]))
    assert r.estado == "NO CUMPLE" and r["hundimiento"].estado is Estado.NO_CUMPLE


def test_gamma_de_edificacion_y_otras():
    assert Coeficientes.espana().gamma_Rv == 2.15 and Coeficientes.espana("otras").gamma_Rv == 1.85


@pytest.mark.parametrize("rel", [1.0, 1.5, 0.6])
@pytest.mark.parametrize("N,My", [(300, 0), (900, 150), (2500, 100)])
def test_dimensionar_cumple_y_no_sobra(rel, N, My):
    z = zapata(acciones=[Accion(nombre="G", tipo="G", N=N), Accion(nombre="W", tipo="Q", categoria="viento", My=My)])
    r = dimensionar(z, relacion=rel)
    assert r.estado == "CUMPLE"
    if r.zapata.h > 0.4:            # con el mismo lado y 5 cm menos de canto ya no cumple
        menos = r.zapata.model_copy(update={"h": round(r.zapata.h - 0.05, 3)})
        assert comprobar(menos).estado != "CUMPLE"


def test_dimensionar_imposible_lo_dice():
    with pytest.raises(ValueError, match="ninguna zapata"):
        dimensionar(zapata(acciones=[Accion(nombre="G", tipo="G", N=50000)]), L_max=3)


# ------------------------------------------------------------ entrada y salida
def test_entradas_mal_formadas():
    with pytest.raises(ValidationError):
        zapata(profundidad=2)                       # campo inexistente
    with pytest.raises(ValidationError, match="gamma_sat"):
        zapata(nivel_freatico=2, estratos=[Estrato(espesor=5, gamma=18, phi=30)])
    with pytest.raises(ValidationError, match="categoría"):
        Accion(nombre="Q", tipo="Q", N=1)


def test_csv_español_y_errores():
    p = leer_csv(PLANTILLA_CSV)
    assert list(p) == ["P1", "P2"] and p["P2"]["pilar_x"] == 0.5
    assert p == leer_csv(PLANTILLA_CSV.replace(",", ".").replace(";", ","))
    with pytest.raises(ValueError, match="fila 2.*ambiguo"):
        leer_csv("pilar;nombre;tipo;N\nP1;G;G;1.200,5")
    with pytest.raises(ValueError, match="fila 2.*sismo"):
        leer_csv("pilar;nombre;tipo;N\nP1;E;E;100")
    with pytest.raises(ValueError, match="no reconocidas"):
        leer_csv("pilar;nombre;tipo;N;Mz\nP1;G;G;1;2")


def test_lote_un_pilar_malo_no_para_el_resto():
    t = tabla_lote(calcular_lote(zapata(), PLANTILLA_CSV + "P3;Q;Q;residencial;;100;0;0;0;0;0,4;0,4\n"))
    assert [f["Estado"] for f in t] == ["CUMPLE", "CUMPLE", "ERROR"]
    assert "permanente" in t[2]["Observaciones"]


def test_json_ida_y_vuelta_y_pdf(tmp_path):
    z = zapata(nivel_freatico=1.2)
    guardar(z, tmp_path / "z.json")
    assert cargar(tmp_path / "z.json") == z
    malo = comprobar(zapata(acciones=[Accion(nombre="G", tipo="G", N=50, My=900)]))
    pdf = memoria_pdf([comprobar(z), malo], proyecto="Prueba <&>")
    assert pdf.startswith(b"%PDF") and len(pdf) > 5000


def test_linea_de_ordenes(tmp_path, capsys):
    from foundationcalc.zapatas.__main__ import main
    p, c = str(tmp_path / "p.json"), str(tmp_path / "p.csv")
    assert main([p, "--csv", c, "--plantilla"]) == 0
    assert main([p, "--plantilla"]) == 2                               # no sobrescribe
    assert main([p, "--csv", c, "--pdf", str(tmp_path / "m.pdf"), "--salida", str(tmp_path / "r.csv")]) == 0
    assert (tmp_path / "m.pdf").exists() and "P2;CUMPLE" in (tmp_path / "r.csv").read_text(encoding="utf-8")


def test_pagina_web():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string("from foundationcalc.dashboard.zapata_page import pagina\npagina()", default_timeout=60).run()
    assert not at.exception
    next(b for b in at.button if b.label == "Dimensionar").click().run()
    assert not at.exception and "CUMPLE" in at.success[0].value


# ------------------------------------------------------------ cuadro de zapatas en una sola tabla
CAB = "pilar;nombre;tipo;categoria;N;My;Lx;Ly;h;D;armado_x;armado_y\n"


@pytest.mark.parametrize("texto,phi,s,n", [
    ("Ø16 c/200 mm", 16, 200, None), ("ø16c/20", 16, 200, None), ("7Ø16 c/25 cm", 16, 250, 7), ("12Ø12 c/125 mm con patilla", 12, 125, 12),
    ("16 c/12,5", 16, 125, None), ("Φ20 c/0,15 m", 20, 150, None), ("Ø16 @ 150", 16, 150, None)])
def test_armado_escrito_como_en_un_plano(texto, phi, s, n):
    a = leer_armado(texto)
    assert (a.diametro, a.separacion, a.n) == (phi, s, n) and leer_armado(texto_armado(a)) == a


@pytest.mark.parametrize("texto", ["16", "7Ø16", "Ø15 c/200", "Ø16 c/20 mm", "Ø16 c/200 cm", "Ø16 c/20 + Ø12 c/20", "16/20", "HEB200"])
def test_armado_dudoso_da_error(texto):
    with pytest.raises(ValueError, match="armado"):
        leer_armado(texto)


def test_cuadro_da_lo_mismo_que_cada_zapata_por_separado():
    csv = CAB + ("A;;;;;;2,6;2,2;0,6;1,2;Ø16 c/15;Ø16 c/175 mm\nA;G;G;;700;60;;;;;;\nA;Q;Q;residencial;250;30;;;;;;\n"
                 "B;G;G;;300;0;1,2;1,2;0,45;;14Ø12 c/80;\nC;G;G;;500;20;;;;;;\n")
    base = zapata()
    a, b, c = calcular_lote(base, csv)
    acc = [Accion(nombre="G", tipo="G", N=700, My=60), Accion(nombre="Q", tipo="Q", categoria="residencial", N=250, My=30)]
    assert a.resultado == comprobar(zapata(nombre="A", Lx=2.6, Ly=2.2, D=1.2, acciones=acc, armado_x=Armado(diametro=16, separacion=150),
                                           armado_y=Armado(diametro=16, separacion=175)))
    assert b.resultado == comprobar(zapata(nombre="B", Lx=1.2, Ly=1.2, h=0.45, acciones=[Accion(nombre="G", tipo="G", N=300)],
                                           armado_x=Armado(diametro=12, separacion=80, n=14)))
    assert c.resultado == dimensionar(zapata(nombre="C", acciones=[Accion(nombre="G", tipo="G", N=500, My=20)]))
    t = tabla_lote([a, b, c])
    assert [f["Cálculo"] for f in t] == ["comprobada", "comprobada", "dimensionada"]
    assert "armado inferior Y propuesto" in t[1]["Observaciones"] and "propuesto" not in t[0]["Observaciones"] + t[2]["Observaciones"]


def test_cuadro_no_inventa_medidas():
    fila = "A;G;G;;300;0;{};;;\n"
    falta, = calcular_lote(zapata(), CAB + fila.format("2;2;"))
    assert falta.resultado is None and "faltan h" in falta.error
    # Una zapata menor que el pilar es un error de datos: al comprobar no se agranda
    chica, = calcular_lote(zapata(), CAB + fila.format("0,3;0,3;0,5"))
    assert chica.resultado is None and "no cabe" in chica.error
    chica, = calcular_lote(zapata(Lx=0.6, Ly=0.6), "pilar;nombre;tipo;N;pilar_x;pilar_y\nA;G;G;300;0,8;0,8\n", dimensiona=False)
    assert "no cabe" in chica.error
    base, = calcular_lote(zapata(), "pilar;nombre;tipo;N\nA;G;G;300\n", dimensiona=False)
    assert base.comprobada and "medidas del proyecto" in tabla_lote([base])[0]["Observaciones"]
    with pytest.raises(ValueError, match="fila 3.*h distinto"):
        leer_csv(CAB + "A;G;G;;300;0;2;2;0,5;;;\nA;Q;Q;viento;0;9;2;2;0,6;;;\n")
    with pytest.raises(ValueError, match="fila 2.*diámetro"):
        leer_csv(CAB + "A;G;G;;300;0;2;2;0,5;;Ø15 c/200;\n")


def test_lote_rechaza_el_sismo_de_un_solo_pilar():
    base = zapata(sismo=Sismo(ag=0.1, S=1.2, acciones=[AccionSismica(nombre="E", My=50)]))
    with pytest.raises(ValueError, match="sismo"):
        calcular_lote(base, PLANTILLA_CSV)


def test_tabla_ida_y_vuelta_y_codificaciones_de_excel():
    p = leer_csv(PLANTILLA_CSV)
    assert leer_csv(pilares_a_csv(p)) == p
    for cod in ("utf-8-sig", "utf-16", "cp1252"):
        assert leer_csv(leer_texto(PLANTILLA_CSV.encode(cod))) == p


def test_lote_en_paralelo_igual_que_en_serie():
    csv = CAB + "".join(f"P{i};G;G;;{200 + 50 * i};10;2;2;{'0,5' if i != 4 else ''};;;\n" for i in range(10))
    pasos = []
    par = calcular_lote(zapata(), csv, procesos=2, progreso=lambda i, n: pasos.append((i, n)))
    assert par == calcular_lote(zapata(), csv)
    assert par[4].error and pasos == [(i, 9) for i in range(1, 10)]


def test_memoria_del_lote_nombra_las_que_fallan():
    pypdf = pytest.importorskip("pypdf")
    filas = calcular_lote(zapata(), CAB + "A;G;G;;300;0;2;2;0,5;;;\nMALA;G;G;;300;0;2;2;;;;\n")
    pdf = memoria_pdf([f.resultado for f in filas if f.resultado], resumen=tabla_lote(filas))
    paginas = [" ".join(p.extract_text().split()) for p in pypdf.PdfReader(io.BytesIO(pdf)).pages]
    assert "MALA" in paginas[0] and "ERROR" in paginas[0] and "faltan h" in paginas[0] and "Zapata A" in paginas[1]


def test_pagina_web_cuadro():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_string("from foundationcalc.dashboard.zapata_page import pagina\npagina()", default_timeout=60).run()
    subir = next(u for u in at.get("file_uploader") if u.label == "CSV de zapatas")
    subir.upload("obra.csv", PLANTILLA_CSV.encode("cp1252"), "text/csv").run()
    assert not at.exception and not at.error
    next(b for b in at.button if b.label == "Calcular el cuadro").click().run()
    assert not at.exception and not at.error
    t = next(d.value for d in at.dataframe if "Cálculo" in d.value.columns)
    assert list(t["Cálculo"]) == ["comprobada", "dimensionada"] and list(t["Estado"]) == ["CUMPLE", "CUMPLE"]
    next(b for b in at.button if b.label.startswith("Preparar memoria")).click().run()
    assert not at.exception and at.session_state["lote_pdf"].startswith(b"%PDF")
    next(r for r in at.radio if r.label == "Qué hacer").set_value(True).run()
    assert any("vuelve a calcular" in i.value for i in at.info)
