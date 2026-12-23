"""Página web de pilotes con encepado."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from foundationcalc.dashboard.zapata_page import _COLS_ACC, _ESFUERZOS, _error, _filas, tabla_comprobaciones
from foundationcalc.pilotes import (Accion, CoeficientesPilote, EstratoPilote, Pilotaje, ResultadoPilotaje, comprobar_pilotaje,
                                    dimensionar_longitud, memoria_pilotes_pdf, resistencia_por_longitud)
from foundationcalc.pilotes.memoria import EJECUCION
from foundationcalc.zapatas import PSI

_COLS = ["nombre", "espesor", "gamma", "gamma_sat", "phi", "cu", "cu_incremento", "qs", "qp", "E", "nh", "beta_neg", "alpha"]

EJEMPLO = Pilotaje(
    D=0.60, L=14.0, ejecucion="lodos", nx=2, ny=2, sx=1.8, sy=1.8, pilar_x=0.6, pilar_y=0.6, canto=1.30, prof_base=1.5, fck=30,
    nivel_freatico=4.0, estratos=[
        EstratoPilote(nombre="Relleno", espesor=3, gamma=18, gamma_sat=20, phi=26, nh=2),
        EstratoPilote(nombre="Arcilla", espesor=8, gamma=19, gamma_sat=20, cu=60, phi=24, E=15),
        EstratoPilote(nombre="Grava", espesor=20, gamma=20, gamma_sat=21, phi=36, E=60, nh=10)],
    acciones=[Accion(nombre="Permanente", tipo="G", N=2400, My=80), Accion(nombre="Uso", tipo="Q", categoria="oficinas", N=900),
              Accion(nombre="Viento X", tipo="Q", categoria="viento", My=250, Vx=100)])


def _datos(b: Pilotaje, v: int) -> dict:
    def num(sitio, etiqueta, campo, paso=0.05, **kw):
        x = getattr(b, campo)
        entero = isinstance(paso, int)
        d[campo] = sitio.number_input(etiqueta, value=None if x is None else (int(x) if entero else float(x)), step=paso,
                                      min_value=1 if entero else 0.0, key=f"pil_{campo}{v}", **kw)

    d: dict = {}
    c = st.columns(4)
    d["nombre"] = c[0].text_input("Nombre", b.nombre, key=f"pil_nombre{v}")
    d["ejecucion"] = c[1].selectbox("Tipo de pilote", list(EJECUCION), list(EJECUCION).index(b.ejecucion),
                                    format_func=EJECUCION.get, key=f"pil_ejec{v}")
    num(c[2], "Diámetro D (m)", "D")
    num(c[3], "Longitud L (m)", "L", 0.5, help="Bajo el encepado")
    c = st.columns(4)
    num(c[0], "Pilotes en X", "nx", 1)
    num(c[1], "Pilotes en Y", "ny", 1)
    num(c[2], "Separación en X (m)", "sx", 0.1)
    num(c[3], "Separación en Y (m)", "sy", 0.1)
    c = st.columns(4)
    num(c[0], "Pilar, lado X (m)", "pilar_x")
    num(c[1], "Pilar, lado Y (m)", "pilar_y")
    num(c[2], "Canto del encepado (m)", "canto")
    num(c[3], "Vuelo del encepado (m)", "vuelo", help="Del borde del pilote al borde del encepado")
    c = st.columns(4)
    num(c[0], "Profundidad de la base del encepado (m)", "prof_base", 0.1)
    num(c[1], "Nivel freático (m, vacío si no hay)", "nivel_freatico", 0.1)
    d["en_roca"] = c[2].checkbox("Punta en roca", b.en_roca, key=f"pil_roca{v}", help="Solo cambia el tope estructural")
    d["arriostrado"] = c[3].checkbox("Con vigas de atado", b.arriostrado, key=f"pil_atado{v}",
                                     help="Absorben el desvío de ejecución donde no hay brazo entre pilotes")

    st.markdown("**Esfuerzos característicos en la base del pilar** (kN, kN·m; N positivo comprime)")
    acc = pd.DataFrame([a.model_dump(include=set(_COLS_ACC)) for a in b.acciones], columns=_COLS_ACC)
    acc = acc.astype({k: float for k in _ESFUERZOS} | {k: object for k in _COLS_ACC[:5]})
    numero = st.column_config.NumberColumn
    d["acciones"] = _filas(st.data_editor(acc, num_rows="dynamic", width="stretch", key=f"pil_acc{v}", column_config={
        "tipo": st.column_config.SelectboxColumn(options=["G", "Q"], required=True),
        "categoria": st.column_config.SelectboxColumn("categoría (ψ)", options=list(PSI)),
        "origen": st.column_config.TextColumn(help="Solo en G. Las permanentes de distinto origen se mayoran por separado: un empuje de "
                                                   "tierras y el peso que lo estabiliza. «peso» es el de la estructura. Vacío: va con el peso si solo comprime"),
        "grupo": st.column_config.TextColumn(help="Las variables del mismo grupo no actúan a la vez")}))
    d["combinaciones"] = [] if d["acciones"] else [x.model_dump() for x in b.combinaciones]
    psi = {a.nombre: a.psi for a in b.acciones if a.psi is not None}
    for f in d["acciones"]:
        if f.get("nombre") in psi:
            f["psi"] = psi[f["nombre"]]

    st.markdown("**Terreno**, desde la superficie (kN/m³, grados, kPa; E en MPa). Lo que dejes vacío no se comprueba.")
    est = pd.DataFrame([e.model_dump() for e in b.estratos], columns=_COLS).astype({k: float for k in _COLS[1:]})
    d["estratos"] = _filas(st.data_editor(est, num_rows="dynamic", width="stretch", key=f"pil_est{v}", column_config={
        "gamma": numero("γ"), "gamma_sat": numero("γ sat"), "phi": numero("φ'"), "espesor": numero("espesor (m)"),
        "cu_incremento": numero("Δcu/m", help="Aumento de cu con la profundidad dentro del estrato"),
        "qs": numero(help="Fuste unitario del estudio geotécnico, sin coeficientes; manda sobre φ' y cu"),
        "qp": numero(help="Punta unitaria del estudio geotécnico, sin coeficientes; manda sobre φ' y cu"),
        "E": numero("E (MPa)"),
        "nh": numero("nh (MN/m⁴)", help="Arenas sobre / bajo el freático: floja 2 / 1,2; media 5 / 3; compacta 10 / 6; densa 20 / 12"),
        "beta_neg": numero("β neg.", help="Rozamiento negativo, solo si el estrato asienta más que el pilote: arcilla blanda 0,25; "
                                          "arena floja 0,1; arena densa 0,8"),
        "alpha": numero("α", help="τ = α·cu; vacío = 100·cu/(100 + cu)")}))

    with st.expander("Materiales, límites y coeficientes parciales"):
        c = st.columns(4)
        num(c[0], "fck (MPa)", "fck", 5.0)
        num(c[1], "fyk (MPa)", "fyk", 100.0)
        num(c[2], "Recubrimiento del pilote (mm)", "recubrimiento", 5.0)
        num(c[3], "Recubrimiento del encepado (mm)", "recubrimiento_encepado", 5.0)
        c = st.columns(4)
        num(c[0], "Asiento límite (mm)", "asiento_limite", 5.0)
        num(c[1], "Desplazamiento límite (mm)", "desplazamiento_limite", 5.0)
        num(c[2], "Tope estructural (MPa)", "tope", 0.5, help="Vacío = Anejo español, Tabla A.22a")
        num(c[3], "Desvío de ejecución (m)", "excentricidad", 0.01, help="Vacío = 0,1·D, máximo 0,15 m")
        num(st, "γ de las tierras sobre el encepado (kN/m³)", "gamma_relleno", 0.5)
        etiquetas = {"gamma_G": "γG", "gamma_G_fav": "γG favorable, terreno", "gamma_G_fav_hormigon": "γG favorable, hormigón", "gamma_Q": "γQ", "gamma_b": "γb punta", "gamma_s": "γs fuste",
                     "gamma_st": "γs;t tracción", "modelo": "Modelo, compresión", "modelo_t": "Modelo, tracción",
                     "reduccion_traccion": "Fuste tracción/compresión", "gamma_horizontal": "γR rotura horizontal",
                     "gamma_c": "γc", "gamma_s_acero": "γs acero", "alpha_cc": "αcc", "kf": "kf in situ"}
        g = b.g.model_dump()
        c = st.columns(4)
        d["coeficientes"] = {k: c[i % 4].number_input(x, value=float(g[k]), step=0.05, key=f"pil_{k}{v}")
                             for i, (k, x) in enumerate(etiquetas.items())}
        o = CoeficientesPilote.espana(d["ejecucion"], "otras")
        st.caption("Por defecto, Anejo Nacional español para edificación. En otras estructuras, con este tipo de pilote, "
                   f"γb = {o.gamma_b:g}, γs = {o.gamma_s:g} y γs;t = {o.gamma_st:g}.")
    d["armado"] = b.armado.model_dump() if b.armado else None
    return {**b.model_dump(), **d}


def _mostrar(r: ResultadoPilotaje) -> None:
    p = r.pilotaje
    {"CUMPLE": st.success, "NO CUMPLE": st.error, "INCOMPLETO": st.warning}[r.estado](
        f"**{r.estado}** · {p.n} Ø{p.D * 1000:.0f} mm, L = {p.L:g} m")
    tabla_comprobaciones(r.comprobaciones)
    if r.armados:
        st.dataframe(pd.DataFrame([{"Posición": a.posicion, "Armado": a.texto, "As (cm² o cm²/m)": round(a.As / 100, 2),
                                    "Necesaria": round(a.As_nec / 100, 2), "Notas": a.nota} for a in r.armados]),
                     hide_index=True, width="stretch")
    for a in r.avisos:
        st.warning(a)
    fondo = sum(e.espesor for e in p.estratos) - p.prof_base - 3 * p.D
    Ls = [round(8 * p.D + i * (fondo - 8 * p.D) / 24, 1) for i in range(25)] if fondo > 8 * p.D else []
    curva = [(L, R) for L, R in resistencia_por_longitud(p, Ls) if R is not None]
    if curva:
        st.markdown("**Resistencia de cálculo por pilote según la longitud** (kN)")
        st.line_chart(pd.DataFrame(curva, columns=["Longitud (m)", "Rc;d (kN)"]), x="Longitud (m)", y="Rc;d (kN)", height=260)


def pagina() -> None:
    st.header("Pilotes")
    st.caption("EN 1997-1 DA-2 con Anejo Nacional español, resistencias unitarias del CTE DB SE-C y EN 1992-1-1. "
               "Pilotes iguales bajo un encepado rígido con pilar centrado, situación persistente (sin sismo ni situaciones accidentales).")
    v = st.session_state.setdefault("pil_v", 0)
    f = st.file_uploader("Abrir un pilotaje guardado (JSON)", type="json", key="pil_abrir")
    if f is not None and st.session_state.get("pil_fichero") != f.file_id:
        try:
            st.session_state["pil_base"] = Pilotaje.model_validate_json(f.getvalue())
            st.session_state["pil_v"] = v = v + 1
        except ValidationError as err:
            st.error(_error(err))
        st.session_state["pil_fichero"] = f.file_id
    d = _datos(st.session_state.get("pil_base", EJEMPLO), v)
    c = st.columns([1, 1, 3])
    com = c[0].button("Comprobar", type="primary", width="stretch")
    dim = c[1].button("Buscar longitud", width="stretch", help="La menor que cumple en el terreno definido")
    try:
        p = Pilotaje.model_validate(d)
    except ValidationError as err:
        st.error(_error(err))
        return
    if com or dim:
        st.session_state.pop("pil_res", None)
        try:
            st.session_state["pil_res"] = (p, dimensionar_longitud(p) if dim else comprobar_pilotaje(p))
        except ValueError as err:
            st.error(_error(err))
    guardado = st.session_state.get("pil_res")
    if guardado and guardado[0] == p:
        r = guardado[1]
        _mostrar(r)
        st.download_button("Descargar memoria (PDF)", memoria_pilotes_pdf(r), f"{p.nombre}.pdf", "application/pdf")
        st.download_button("Guardar esta solución (JSON)", r.pilotaje.model_dump_json(indent=2, exclude_none=True), f"{p.nombre}.json",
                           "application/json")
    elif guardado:
        st.info("Has cambiado los datos: vuelve a calcular.")
