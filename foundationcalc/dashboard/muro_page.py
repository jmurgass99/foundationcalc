"""Página web del muro en ménsula."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from foundationcalc.dashboard.zapata_page import _COLS_EST, _error, _filas, tabla_comprobaciones, talud_frontal
from foundationcalc.muros import CoeficientesMuro, Estrato, Muro, ResultadoMuro, SismoMuro, comprobar_muro, memoria_muro_pdf

EJEMPLO = Muro(
    H=5.0, e_coronacion=0.30, e_base=0.50, puntera=1.0, talon=3.0, canto=0.60, tierras_puntera=0.40, sobrecarga=10.0,
    relleno=Estrato(nombre="Relleno granular", espesor=6.0, gamma=19.0, gamma_sat=21.0, phi=30.0),
    estratos=[Estrato(nombre="Grava arenosa", espesor=15.0, gamma=20.0, gamma_sat=21.0, phi=35.0, E=50.0)])


def _sismo(base: SismoMuro | None, v: int) -> dict | None:
    with st.expander("Sismo (EN 1998-5)", expanded=base is not None):
        if not st.checkbox("Comprobar la situación sísmica", base is not None, key=f"muro_sis_si{v}"):
            return None
        st.caption("Comprobación voluntaria: no sustituye a la de la norma sismorresistente vigente en España (NCSE-02 en edificación). Solo con el trasdós drenado.")
        b = base or SismoMuro(ag=0.1, S=1.2)
        c = st.columns(4)

        def num(sitio, etiqueta, campo, paso, maximo, **kw):
            d[campo] = sitio.number_input(etiqueta, value=float(getattr(b, campo)), step=paso, max_value=maximo, key=f"muro_sis_{campo}{v}", **kw)

        d: dict = {}
        num(c[0], "a_g/g, con el factor de importancia", "ag", 0.01, 0.99, min_value=0.01)
        num(c[1], "Coeficiente de suelo S", "S", 0.05, 2.0, min_value=1.0)
        num(c[2], "Reducción r (Tabla 7.1)", "r", 0.1, 2.0, min_value=1.0,
            help="1 en muros de hormigón que trabajan a flexión. Más de 1 supone aceptar un desplazamiento permanente")
        num(c[3], "kv/kh", "kv_kh", 0.01, 0.5, min_value=0.0, help="0,50 si a_vg/a_g pasa de 0,6; 0,33 si no")
        d["licuefaccion_descartada"] = st.checkbox("Un estudio ha descartado la licuefacción", b.licuefaccion_descartada, key=f"muro_sis_l{v}")
        return {**b.model_dump(), **d}


def _datos(b: Muro, v: int) -> dict:
    def num(sitio, etiqueta, campo, paso=0.05, **kw):
        x = getattr(b, campo)
        d[campo] = sitio.number_input(etiqueta, value=None if x is None else float(x), step=paso, min_value=0.0,
                                      key=f"muro_{campo}{v}", **kw)

    d: dict = {}
    c = st.columns(4)
    d["nombre"] = c[0].text_input("Nombre", b.nombre, key=f"muro_nombre{v}")
    num(c[1], "Altura del alzado H (m)", "H", 0.1)
    num(c[2], "Espesor en coronación (m)", "e_coronacion")
    num(c[3], "Espesor en la base (m)", "e_base")
    c = st.columns(4)
    num(c[0], "Puntera (m)", "puntera", 0.1)
    num(c[1], "Talón (m)", "talon", 0.1)
    num(c[2], "Canto de la zapata (m)", "canto")
    num(c[3], "Tierras sobre la puntera (m)", "tierras_puntera", 0.1)
    c = st.columns(4)
    num(c[0], "Sobrecarga (kPa)", "sobrecarga", 1.0)
    num(c[1], "Talud del relleno (°)", "talud", 1.0)
    num(c[2], "Longitud del talud (m)", "talud_longitud", 0.5, help="Horizontal desde el muro; vacío = indefinido")
    d["pasivo"] = c[3].checkbox("Contar el empuje pasivo", b.pasivo, key=f"muro_pasivo{v}")
    c = st.columns(3)
    num(c[0], "Agua en el trasdós (m)", "agua_trasdos", 0.1, help="Sobre el plano de apoyo; 0 = trasdós drenado")
    num(c[1], "Agua delante (m)", "agua_delante", 0.1, help="Sobre el plano de apoyo")
    num(c[2], "Freático bajo la base (m)", "freatico_bajo_base", 0.1, help="Solo con el trasdós drenado; vacío si no hay")
    def suelto(sitio, etiqueta, x, paso, **kw):
        return sitio.number_input(etiqueta, value=None if x is None else float(x), step=paso, min_value=0.0, key=f"muro_tal_{etiqueta}{v}", **kw)

    d["talud_frontal"] = talud_frontal(st, suelto, b.talud_frontal, f"muro{v}", True)
    num(st, "Resistencia característica al hundimiento q_Rk (kPa)", "q_Rk", 10.0,
        help="Del estudio geotécnico, sin coeficientes: se divide por γR;v en ELU y por 3 con acciones características (CTE). No es la tensión admisible")

    st.markdown("**Terreno** (kN/m³, grados, kPa; E en MPa). La primera fila es el relleno del trasdós; las demás, los "
                "estratos desde el plano de apoyo hacia abajo. Lo que dejes vacío no se comprueba.")
    est = pd.DataFrame([e.model_dump() for e in [b.relleno, *b.estratos]], columns=_COLS_EST)
    est = est.astype({k: float for k in _COLS_EST[1:]})
    numero = st.column_config.NumberColumn
    filas = _filas(st.data_editor(est, num_rows="dynamic", width="stretch", key=f"muro_est{v}", column_config={
        "gamma": numero("γ"), "gamma_sat": numero("γ sat"), "phi": numero("φ'"), "phi_cv": numero("φ'cv", help="De estado crítico, para el deslizamiento. Vacío = 3/4·φ'"), "c": numero("c'"),
        "espesor": numero("espesor (m)"), "E": numero("E (MPa)")}))
    if filas:
        d["relleno"], d["estratos"] = filas[0], filas[1:]

    tipos = {"granular": "Granular: gravas y arenas", "fino": "Limo o arcilla, aunque c' = 0"}
    d["tipo_relleno"] = st.selectbox("Suelo del relleno", list(tipos), None if b.tipo_relleno is None else list(tipos).index(b.tipo_relleno),
                                     format_func=tipos.get, key=f"muro_tipo{v}", placeholder="Elige el suelo del relleno",
                                     help="Con limos o arcillas el CTE pide un coeficiente de empuje no inferior a 1, que no se calcula. "
                                          "Sin este dato, las comprobaciones del CTE no pueden dar CUMPLE")

    d["sismo"] = _sismo(b.sismo, v)

    with st.expander("Materiales, límites y coeficientes parciales"):
        c = st.columns(4)
        num(c[0], "fck (MPa)", "fck", 5.0)
        num(c[1], "fyk (MPa)", "fyk", 100.0)
        num(c[2], "Recubrimiento del alzado (mm)", "recubrimiento", 5.0)
        num(c[3], "Recubrimiento de la zapata (mm)", "recubrimiento_zapata", 5.0, help="70 mm si se hormigona contra el terreno")
        c = st.columns(4)
        d["wk_max"] = c[0].selectbox("Fisura wk (mm)", [0.1, 0.2, 0.3, 0.4], [0.1, 0.2, 0.3, 0.4].index(b.wk_max), key=f"muro_wk{v}")
        num(c[1], "ψ2 de la sobrecarga", "psi2", 0.1)
        num(c[2], "Asiento límite (mm)", "asiento_limite", 5.0)
        d["relleno_nuevo"] = c[3].checkbox("El relleno eleva el terreno original", b.relleno_nuevo, key=f"muro_nuevo{v}",
                                           help="Añade el asiento que produce el propio relleno")
        opciones = {"DA2": "DA-2, coeficientes en las acciones", "DA2*": "DA-2*, coeficientes en los efectos"}
        d["enfoque"] = st.selectbox("Hundimiento", list(opciones), list(opciones).index(b.enfoque), format_func=opciones.get,
                                    key=f"muro_enfoque{v}", help="El Anejo español no dice cuál usar. DA-2 es más conservador.")
        etiquetas = {"gamma_G": "γG", "gamma_G_fav": "γG favorable, terreno", "gamma_G_fav_hormigon": "γG favorable, hormigón", "gamma_Q": "γQ", "gamma_Rv": "γR;v hundimiento",
                     "gamma_Rh": "γR;h deslizamiento", "gamma_Re": "γR;e pasivo", "gamma_M_global": "γM estabilidad global",
                     "gamma_Q_global": "γQ estabilidad global", "equ_G_dst": "EQU γG,dst", "equ_G_stb": "EQU γG,stb",
                     "equ_Q_dst": "EQU γQ,dst", "cte_E_dst": "CTE vuelco, γE dst", "cte_E_stb": "CTE vuelco, γE stb",
                     "cte_R_desliz": "CTE γR deslizamiento", "cte_Rv": "CTE γR hundimiento", "cte_E_pasivo": "CTE parte del pasivo", "gamma_c": "γc", "gamma_s": "γs", "alpha_cc": "αcc"}
        g = b.coeficientes.model_dump()
        c = st.columns(4)
        d["coeficientes"] = g | {k: c[i % 4].number_input(t, value=float(g[k]), step=0.05, key=f"muro_{k}{v}")
                             for i, (k, t) in enumerate(etiquetas.items())}
        d["coeficientes"]["criterio_equilibrio"] = st.selectbox(
            "Norma en vuelco, deslizamiento y hundimiento", ["envolvente", "ec7", "cte"], ["envolvente", "ec7", "cte"].index(g["criterio_equilibrio"]), key=f"muro_crit{v}",
            format_func={"envolvente": "Eurocódigo 7 y CTE: tienen que cumplir los dos", "ec7": "Solo Eurocódigo 7 (Anejo español)", "cte": "Solo CTE DB SE-C"}.get,
            help="En edificación en España el CTE es obligatorio. Vuelco 1,8/0,9, deslizamiento 1,5 y hundimiento 3, con acciones características")
        o = CoeficientesMuro.espana("otras")
        st.caption("Por defecto, Anejo Nacional español para edificación. En obras viarias, "
                   f"γR;v = {o.gamma_Rv:g} y γM = {o.gamma_M_global:g} en estabilidad global.")
    return {**b.model_dump(), **d}


def _mostrar(r: ResultadoMuro) -> None:
    {"CUMPLE": st.success, "NO CUMPLE": st.error, "INCOMPLETO": st.warning}[r.estado](
        f"**{r.estado}** · H = {r.muro.H:g} m, B = {r.muro.B:g} m")
    tabla_comprobaciones(r.comprobaciones)
    st.dataframe(pd.DataFrame([{"Posición": a.posicion, "Armado": a.texto, "As (cm²/m)": a.As / 100,
                                "As necesaria (cm²/m)": a.As_nec / 100, "Notas": a.nota} for a in r.armados]),
                 hide_index=True, width="stretch")
    for a in r.avisos:
        st.warning(a)


def pagina() -> None:
    st.header("Muro en ménsula")
    st.caption("EN 1997-1 (DA-2; estabilidad global con DA-3) y EN 1992-1-1, con Anejo Nacional español, y CTE DB SE-C. Por metro de muro.")
    v = st.session_state.setdefault("muro_v", 0)
    f = st.file_uploader("Abrir un muro guardado (JSON)", type="json", key="muro_abrir")
    if f is not None and st.session_state.get("muro_fichero") != f.file_id:
        try:
            st.session_state["muro_base"] = Muro.model_validate_json(f.getvalue())
            st.session_state["muro_fichero"] = f.file_id
            st.session_state["muro_v"] = v = v + 1
        except ValidationError as err:
            st.error(_error(err))
    d = _datos(st.session_state.get("muro_base", EJEMPLO), v)
    pulsado = st.button("Comprobar", type="primary")
    try:
        m = Muro.model_validate(d)
    except ValidationError as err:
        st.error(_error(err))
        return
    if pulsado:
        st.session_state["muro_res"] = (m, comprobar_muro(m))
    guardado = st.session_state.get("muro_res")
    if guardado and guardado[0] == m:
        _mostrar(guardado[1])
        st.download_button("Descargar memoria (PDF)", memoria_muro_pdf(guardado[1]), f"{m.nombre}.pdf", "application/pdf")
        st.download_button("Guardar este muro (JSON)", m.model_dump_json(indent=2, exclude_none=True), f"{m.nombre}.json",
                           "application/json")
    elif guardado:
        st.info("Has cambiado los datos: vuelve a calcular.")
