"""Importación de reacciones de ETABS y SAP2000: signos, unidades, envolventes, espectros y datos que faltan."""

import io
import math

import pytest

from foundationcalc.zapatas import (
    Estrato, Zapata, ZapataNSR10, calcular_lote, guardar, hipotesis_a_csv, importar, leer_csv, leer_hipotesis, leer_reacciones, pilares_a_csv, plantilla_hipotesis,
    tabla_lote,
)
from foundationcalc.zapatas.__main__ import main
from foundationcalc.zapatas.etabs import _espectro, _vertices

ETABS = ["Story", "Label", "Unique Name", "Output Case", "Case Type", "Step Type", "Step Number", "FX", "FY", "FZ", "MX", "MY", "MZ"]
UNI = [""] * 7 + ["kN"] * 3 + ["kN-m"] * 3
SAP = ["Joint", "OutputCase", "CaseType", "StepType", "StepNum", "F1", "F2", "F3", "M1", "M2", "M3"]
SUELO = Estrato(nombre="Arena", espesor=10, gamma=18, gamma_sat=20, phi=32, E=40)


def fila(nudo, caso, clase, v, paso="", num="", planta="Base"):
    return [planta, f"C{nudo}", nudo, caso, clase, paso, num, *v]


def texto(filas, cab=ETABS, uni=UNI):
    return "\n".join(["TABLE:  Joint Reactions"] + [",".join(map(str, f)) for f in ([cab, uni] if uni else [cab]) + filas]).encode()


def leer(*filas, **k):
    return leer_reacciones(texto(list(filas)), **k)


def hip(tabla, norma="EC", **tipos):
    """tipos: caso=«tipo» o caso=dict(...)"""
    return [h | (t if isinstance(t := tipos.get(h["caso"], ""), dict) else {"tipo": t}) for h in plantilla_hipotesis(tabla, norma)]


def base(**k):
    return Zapata(**(dict(Lx=2.5, Ly=2.5, h=0.6, D=1.5, pilar_x=0.4, pilar_y=0.4, estratos=[SUELO], acciones=[dict(nombre="G", tipo="G", N=1)]) | k))


G = fila(1, "DEAD", "LinStatic", (0, 0, 700, 0, 0, 0))


@pytest.mark.parametrize("carga", [(40.0, 0.0), (0.0, 40.0), (-25.0, 10.0)])
def test_signos_con_el_equilibrio_de_una_mensula(carga):
    """Pilar de altura H con una horizontal P en cabeza: la zapata recibe P y el momento P·H, que lleva la resultante hacia donde empuja P."""
    (Px, Py), H, N = carga, 4.0, 500.0
    # Reacción = −carga; momento en la base de (0,0,H)×(Px,Py,0) = (−H·Py, H·Px, 0), y la reacción es el opuesto.
    t = leer(fila(1, "V", "LinStatic", (-Px, -Py, N, H * Py, -H * Px, 0)))
    a = importar(t, hip(t, V="G")).pilares["1"]["acciones"][0]
    assert (a.N, a.Vx, a.Vy, a.My, a.Mx) == (N, Px, Py, H * Px, H * Py)


def test_unidades_de_su_fila_y_no_supuestas():
    uni = [""] * 7 + ["tonf"] * 3 + ["kgf-cm"] * 3
    t = leer_reacciones(texto([fila(1, "D", "LinStatic", (1, 2, 100, 1000, 0, 0))], uni=uni))
    v = t.nudos["1"][0].valores
    assert v[2] == pytest.approx(980.665) and v[3] == pytest.approx(0.0980665)
    uni = [""] * 7 + ["kip"] * 3 + ["kip-ft"] * 3
    assert leer_reacciones(texto([fila(1, "D", "LinStatic", (0, 0, 1, 1, 0, 0))], uni=uni)).nudos["1"][0].valores[3] == pytest.approx(1.3558179)
    with pytest.raises(ValueError, match="fila de unidades"):
        leer_reacciones(texto([G], uni=None))
    assert leer_reacciones(texto([G], uni=None), unidades="tonf-m").nudos["1"][0].valores[2] == pytest.approx(700 * 9.80665)
    with pytest.raises(ValueError, match="no reconocida"):
        leer_reacciones(texto([G], uni=[""] * 7 + ["slug"] * 6))


def test_combinacion_no_se_mayora_dos_veces():
    t = leer(G, fila(1, "COMB1", "Combination", (0, 0, 1000, 0, 0, 0)))
    with pytest.raises(ValueError, match="se mayoraría dos veces"):
        importar(t, hip(t, DEAD="G", COMB1="G"))
    with pytest.raises(ValueError, match="caso simple"):
        importar(t, hip(t, DEAD="ELU", COMB1="ELU"))
    with pytest.raises(ValueError, match="contar las cargas dos veces"):
        importar(t, hip(t, DEAD="G", COMB1="ELU"))
    p = importar(t, hip(t, DEAD="omitir", COMB1="ELU")).pilares["1"]
    assert [c.N for c in p["combinaciones"]] == [1000] and "pendiente" not in p


def test_envolvente_da_todos_los_vertices():
    t = leer(fila(1, "ENV", "Combination", (30, 0, 1200, 10, 60, 0), "Max"), fila(1, "ENV", "Combination", (-20, 0, 800, 10, -50, 0), "Min"))
    imp = importar(t, hip(t, ENV="ELU"))
    v = {(c.N, c.My, c.Vx) for c in imp.pilares["1"]["combinaciones"]}
    assert v == {(n, my, vx) for n in (1200, 800) for my in (-60, 50) for vx in (-30, 20)}
    assert all(c.Mx == 10 and c.Vy == 0 for c in imp.pilares["1"]["combinaciones"]) and "ENV" in " ".join(imp.avisos)


def test_falta_el_minimo_de_una_envolvente():
    t = leer(fila(1, "ENV", "Combination", (30, 0, 1200, 0, 60, 0), "Max"))
    assert "solo trae el máximo" in importar(t, hip(t, ENV="ELU")).pilares["1"]["pendiente"]


def test_no_lineal_con_maximo_igual_al_minimo_es_un_solo_estado():
    v = (0, 0, 500, 0, 3, 0)
    t = leer(fila(1, "D", "NonStatic", v, "Max"), fila(1, "D", "NonStatic", v, "Min"))
    assert len(importar(t, hip(t, D="G")).pilares["1"]["acciones"]) == 1
    t = leer(fila(1, "D", "NonStatic", v, "Max"), fila(1, "D", "NonStatic", (0, 0, 400, 0, 0, 0), "Min"))
    with pytest.raises(ValueError, match="valores distintos"):
        importar(t, hip(t, D="G"))


def test_pasos_de_un_caso_son_alternativas():
    t = leer(G, *[fila(1, "W", "LinStatic", (fx, 0, 0, 0, -4 * fx, 0), "Step By Step", i) for i, fx in enumerate((10, -10, 5), 1)])
    ac = importar(t, hip(t, DEAD="G", W=dict(tipo="Q", categoria="viento"))).pilares["1"]["acciones"][1:]
    assert [a.Vx for a in ac] == [-10, 10, -5] and {a.grupo for a in ac} == {"W"}
    t = leer(G, G)
    with pytest.raises(ValueError, match="repetidas"):
        importar(t, hip(t, DEAD="G"))


def test_espectro_100_30_con_todos_los_signos():
    ex, ey = (50, 5, 20, 8, 100, 0), (6, 40, 10, 90, 12, 0)
    t = leer(G, fila(1, "SX", "LinRespSpec", ex, "Max"), fila(1, "SY", "LinRespSpec", ey, "Max"))
    h = hip(t, "NSR-10", DEAD="D", SX=dict(tipo="E", direccion="x", factor="0,5"), SY=dict(tipo="E", direccion="y", factor="0,5"))
    ac = [a for a in importar(t, h, "NSR-10").pilares["1"]["acciones"] if a.tipo == "E"]
    assert len(ac) == 32 and all(a.direccion is None for a in ac)
    # 100 % X + 30 % Y, reducido: N = 0,5·(20 + 3), Vx = 0,5·(50 + 1,8), My = 0,5·(100 + 3,6)
    x = [a for a in ac if a.nombre.startswith("SX")]
    assert {round(a.N, 6) for a in x} == {11.5} and {round(a.Vx, 6) for a in x} == {25.9, -25.9} and {round(a.My, 6) for a in x} == {51.8, -51.8}
    assert len({(a.Mx, a.My, a.Vx, a.Vy) for a in x}) == 16


def test_espectro_solo_como_sismo():
    t = leer(G, fila(1, "SX", "LinRespSpec", (50, 5, 20, 8, 100, 0), "Max"))
    for norma, tipos in (("EC", dict(DEAD="G", SX=dict(tipo="Q", categoria="viento"))), ("NSR-10", dict(DEAD="D", SX="W")), ("NSR-10", dict(DEAD="D", SX="servicio"))):
        with pytest.raises(ValueError, match="espectro|caso simple"):
            importar(t, hip(t, norma, **tipos), norma)
    p = importar(t, hip(t, DEAD="G", SX="sismo")).pilares
    assert "sismo sin comprobar" in p["1"]["pendiente"] and len(p["1"]["acciones"]) == 1


def test_vertices_del_espectro_contienen_cualquier_estado():
    m = (3.0, 0.0, 7.0, 2.0, 0.0)
    v = [x for _, x in _espectro(m)]
    assert len(v) == 4 and len({tuple(s * c for c in x) for x in v for s in (1, -1)}) == 8
    assert len(_vertices([(1, 2, 3, 4, 5), (0, 0, 0, 0, 0)])) == 32


@pytest.mark.parametrize("quitar, motivo", [("tipo", "sin clasificar: Q"), ("nudo", "sin reacción del caso Q"), ("celda", "celdas vacías en el caso Q")])
def test_dato_que_falta_da_incompleto(quitar, motivo):
    q = (0, 0, "" if quitar == "celda" else 300, 0, 0, 0)
    t = leer(G, fila(1, "Q", "LinStatic", q), fila(2, "DEAD", "LinStatic", (0, 0, 700, 0, 0, 0)), *([] if quitar == "nudo" else [fila(2, "Q", "LinStatic", q)]))
    h = hip(t, DEAD="G", Q="" if quitar == "tipo" else dict(tipo="Q", categoria="oficinas"))
    pilares = importar(t, h).pilares
    r = {f.pilar: f for f in calcular_lote(base(), pilares, dimensiona=False)}["2"]
    assert motivo in pilares["2"]["pendiente"]
    assert r.resultado.estado == "INCOMPLETO" and r.resultado["datos_pendientes"].detalle == pilares["2"]["pendiente"]
    # Sobrevive al CSV, que es lo que se guarda y se vuelve a abrir
    ida = leer_csv(pilares_a_csv(pilares))
    assert ida["2"]["pendiente"] == pilares["2"]["pendiente"] and motivo in tabla_lote([r])[0]["Observaciones"]


def test_completo_da_lo_mismo_que_la_tabla_a_mano():
    t = leer(fila(1, "DEAD", "LinStatic", (-15, 0, 700, 0, -30, 0)), fila(1, "LIVE", "LinStatic", (-8, 0, 300, 0, -15, 0)))
    pilares = importar(t, hip(t, DEAD="G", LIVE=dict(tipo="Q", categoria="residencial"))).pilares
    a = calcular_lote(base(), pilares, dimensiona=False)[0].resultado
    mano = "pilar;nombre;tipo;categoria;N;My;Vx\n1;DEAD;G;;700;30;15\n1;LIVE;Q;residencial;300;15;8\n"
    b = calcular_lote(base(), mano, dimensiona=False)[0].resultado
    assert a.model_dump() == b.model_dump() and a.estado == "CUMPLE"


def test_columnas_que_faltan():
    corta = [c for c in ETABS if c not in ("MX", "MY", "MZ", "Case Type")]
    f = [x for c, x in zip(ETABS, G) if c in corta]
    t = leer_reacciones(texto([f], corta, [""] * 6 + ["kN"] * 3))
    p = importar(t, hip(t, DEAD="G")).pilares["1"]["pendiente"]
    assert "no trae MX, MY" in p and "Case Type" in p and "celdas vacías" not in p


def test_nombres_plantas_y_modos():
    t = leer(G, fila(2, "DEAD", "LinStatic", (0, 0, 1, 0, 0, 5), planta="Story1"), fila(1, "Modal", "LinModal", (1, 1, 1, 1, 1, 1), "Mode", 1))
    assert list(t.casos) == ["DEAD"] and "varias plantas" in " ".join(t.avisos) and "torsión" in " ".join(t.avisos)
    assert list(leer(G, por="etiqueta").nudos) == ["C1"]
    otra = fila(2, "DEAD", "LinStatic", (0, 0, 1, 0, 0, 0))
    otra[1] = "C1"
    with pytest.raises(ValueError, match="nombre repetido"):
        leer(G, otra, por="etiqueta")


def _excel(**hojas):
    openpyxl = pytest.importorskip("openpyxl")
    w = openpyxl.Workbook()
    w.remove(w.active)
    for nombre, filas in hojas.items():
        h = w.create_sheet(nombre.replace("_", " "))
        for f in filas:
            h.append(f)
    b = io.BytesIO()
    w.save(b)
    return b.getvalue()


def _sap(f1=10, base_fx=10, base_fz=500):
    cab = ["OutputCase", "CaseType", "StepType", "StepNum", "GlobalFX", "GlobalFY", "GlobalFZ", "GlobalMX", "GlobalMY", "GlobalMZ"]
    return _excel(Base_Reactions=[["TABLE:  Base Reactions"], cab, ["Text"] * 3 + ["Unitless"] + ["KN"] * 3 + ["KN-m"] * 3,
                                  ["DEAD", "LinStatic", None, None, base_fx, 0, base_fz, 0, 0, 0]],
                  Joint_Reactions=[["TABLE:  Joint Reactions"], SAP, ["Text"] * 4 + ["Unitless"] + ["KN"] * 3 + ["KN-m"] * 3,
                                   ["7", "DEAD", "LinStatic", None, None, f1, 0, 500, 0, 6.2, 0]],
                  Program_Control=[["TABLE:  Program Control"], ["ProgramName", "CurrUnits"], ["Text", "Text"], ["SAP2000", "kip, in, F"]])


def test_excel_de_sap2000_y_suma_con_la_base():
    t = leer_reacciones(_sap())
    assert t.nudos["7"][0].valores[:5] == (10, 0, 500, 0, 6.2) and not t.avisos and not t.pendientes
    assert "faltan apoyos" in " ".join(leer_reacciones(_sap(base_fz=900)).avisos)
    assert "ejes locales girados" in " ".join(leer_reacciones(_sap(f1=0, base_fx=10)).pendientes)


def test_tabla_equivocada():
    with pytest.raises(ValueError, match="Joint Reactions"):
        leer_reacciones(b"Output Case,FX,FY,FZ\n,kN,kN,kN\nD,0,0,1\n")
    with pytest.raises(ValueError, match="xls antiguo"):
        leer_reacciones(b"\xd0\xcf\x11\xe0basura")


def test_hipotesis_de_un_caso_que_ya_no_existe():
    t = leer(G)
    with pytest.raises(ValueError, match="no está en las reacciones"):
        importar(t, [*hip(t, DEAD="G"), dict(caso="Q", tipo="Q", categoria="oficinas")])
    h = hip(t, DEAD="G")
    assert leer_hipotesis(hipotesis_a_csv(h)) == h


def test_linea_de_ordenes(tmp_path, capsys):
    rea, hipo, med, cua, pry = (tmp_path / n for n in ("r.csv", "h.csv", "m.csv", "c.csv", "p.json"))
    rea.write_bytes(texto([G]))
    guardar(base(), pry)
    orden = [str(pry), "--etabs", str(rea), "--hipotesis", str(hipo), "--csv", str(med), "--cuadro", str(cua)]
    med.write_text("pilar;Lx;Ly;h;armado_x;armado_y\n1;2,40;2,40;0,60;Ø16 c/150 mm;Ø16 c/150 mm\n", encoding="utf-8")
    assert main(orden) == 0 and "Rellena" in capsys.readouterr().out
    assert main(orden) == 1 and "ERROR" in capsys.readouterr().out          # nada clasificado: no hay cargas
    hipo.write_text(hipo.read_text(encoding="utf-8").replace("LinStatic;;", "LinStatic;G;"), encoding="utf-8")
    assert main(orden) == 0
    p = leer_csv(cua.read_text(encoding="utf-8"))["1"]
    assert p["Lx"] == 2.4 and p["acciones"][0].N == 700
    med.write_text("pilar;Lx;Ly;h\n9;2;2;0,5\n", encoding="utf-8")
    assert main(orden) == 2 and "no están en las reacciones" in capsys.readouterr().err
    assert main([str(pry), "--cuadro", str(cua)]) == 2


def test_nsr10_espectral_de_principio_a_fin():
    t = leer(G, fila(1, "SX", "LinRespSpec", (20, 2, 10, 4, 60, 0), "Max"))
    b = ZapataNSR10(Lx=2.5, Ly=2.5, h=0.6, D=1.5, pilar_x=0.4, pilar_y=0.4, estratos=[SUELO], disipacion="DMI", licuefaccion_descartada=True,
                    acciones=[dict(nombre="D", tipo="D", N=1)])
    r = calcular_lote(b, importar(t, hip(t, "NSR-10", DEAD="D", SX=dict(tipo="E", direccion="x")), "NSR-10").pilares, dimensiona=False)[0].resultado
    # Deslizamiento de servicio a mano: 0,6·D + 0,7·E con el axial del sismo levantando y las dos horizontales a la vez. FS 1: el margen va en 0,6·D
    peso = 2.5 * 2.5 * 0.6 * 24 + (2.5 * 2.5 - 0.16) * 0.9 * 18
    V, H = 0.6 * (700 + peso) - 0.7 * 10, 0.7 * math.hypot(20, 2)
    assert r["deslizamiento"].aprovechamiento == pytest.approx(H / (V * math.tan(math.radians(24))), rel=0.01)


def test_pagina_web():
    testing = pytest.importorskip("streamlit.testing.v1")
    at = testing.AppTest.from_string("from foundationcalc.dashboard.zapata_page import pagina\npagina()", default_timeout=120).run()
    at.radio(key="lote_origen").set_value(True).run()
    assert not at.exception and len(at.get("file_uploader")) == 4
    at.get("file_uploader")[1].set_value(("r.csv", texto([G]), "text/csv")).run()
    assert not at.exception and not at.error and not [b for b in at.button if b.label == "Calcular el cuadro"]
    h = hipotesis_a_csv(hip(leer(G), DEAD="G"))
    at.get("file_uploader")[2].set_value(("h.csv", h.encode(), "text/csv")).run()
    [b for b in at.button if b.label == "Calcular el cuadro"][0].click().run()
    assert not at.exception and not at.error and at.session_state["lote_res"][2][0]["Pilar"] == "1"
