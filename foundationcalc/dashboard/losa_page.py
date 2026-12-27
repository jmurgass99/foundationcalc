"""Página web de la losa de cimentación."""

from __future__ import annotations

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from pydantic import ValidationError

from foundationcalc.dashboard.zapata_page import _COLS_EST, _error, _filas, tabla_comprobaciones, talud_frontal
from foundationcalc.losas import Losa, ResultadoLosa, comprobar_losa, dimensionar_canto, memoria_losa_pdf
from foundationcalc.losas.ejemplo import EJEMPLO
from foundationcalc.losas.memoria import MAPAS
from foundationcalc.zapatas import PSI

_ESF = ["N", "Mx", "My", "Vx", "Vy"]


def _datos(b: Losa, v: int) -> dict:
    def num(sitio, etiqueta, campo, paso=0.05, **kw):
        x = getattr(b, campo)
        d[campo] = sitio.number_input(etiqueta, value=None if x is None else float(x), step=paso, min_value=0.0, key=f"los_{campo}{v}", **kw)

    numero, texto = st.column_config.NumberColumn, st.column_config.SelectboxColumn
    d: dict = {}
    c = st.columns(5)
    d["nombre"] = c[0].text_input("Nombre", b.nombre, key=f"los_nombre{v}")
    num(c[1], "Lx (m)", "Lx", 0.1)
    num(c[2], "Ly (m)", "Ly", 0.1)
    num(c[3], "Canto h (m)", "h")
    num(c[4], "Profundidad de apoyo D (m)", "D", 0.1)
    c = st.columns(4)
    num(c[0], "Nivel freático (m, vacío si no hay)", "nivel_freatico", 0.1)
    num(c[1], "Balasto de la losa ks (kN/m³)", "ks", 1000.0,
        help="Ya corregido al tamaño de la losa, no el de la placa de 30 cm. Vacío = solo medio elástico, con E")
    num(c[2], "Variación de ks (×/÷)", "variacion_ks", 0.5, help="El armado cubre ks/variación, ks y ks·variación")
    num(c[3], "Tensión admisible bruta (kPa)", "q_adm", 10.0, help="Solo si el estudio no da φ', c' o cu")

    num(st, "Resistencia característica al hundimiento q_Rk (kPa)", "q_Rk", 10.0,
        help="Sin coeficientes: se divide por γR;v en ELU y por 3 con acciones características (CTE). No es la tensión admisible")
    def suelto(sitio, etiqueta, x, paso, **kw):
        return sitio.number_input(etiqueta, value=None if x is None else float(x), step=paso, min_value=0.0, key=f"los_tal_{etiqueta}{v}", **kw)

    d["talud_frontal"] = talud_frontal(st, suelto, b.talud_frontal, f"los{v}")
    with st.expander("Zonas con otro balasto", expanded=bool(b.zonas_ks)):
        cols = ["x0", "x1", "y0", "y1", "ks"]
        zk = pd.DataFrame([z.model_dump() for z in b.zonas_ks], columns=cols).astype(float)
        d["zonas_ks"] = _filas(st.data_editor(zk, num_rows="dynamic", width="stretch", key=f"los_zk{v}"))

    st.markdown("**Pilares y muros**: centro medido desde la esquina inferior izquierda, y lados (m)")
    ap = pd.DataFrame([a.model_dump() for a in b.apoyos])
    d["apoyos"] = _filas(st.data_editor(ap, num_rows="dynamic", width="stretch", key=f"los_ap{v}", height=220))

    st.markdown("**Hipótesis de carga**. q es la carga uniforme en toda la losa (kPa), sin el peso propio.")
    hip = pd.DataFrame([h.model_dump(include={"nombre", "tipo", "categoria", "origen", "grupo", "q"}) for h in b.hipotesis],
                       columns=["nombre", "tipo", "categoria", "origen", "grupo", "q"]).astype({"categoria": object, "origen": object, "grupo": object})
    hs = _filas(st.data_editor(hip, num_rows="dynamic", width="stretch", key=f"los_hip{v}", column_config={
        "tipo": texto(options=["G", "Q", "ELU", "EQU", "ELS-car", "ELS-cp"], required=True,
                      help="G y Q: características. Las demás: combinaciones ya mayoradas"),
        "categoria": texto("categoría (ψ)", options=list(PSI)),
        "origen": st.column_config.TextColumn(help="Solo en G. Las permanentes de distinto origen se mayoran por separado: un empuje de "
                                                   "tierras y el peso que lo estabiliza. «peso» es el de la estructura. Vacío: va con el peso si solo comprime"),
        "grupo": st.column_config.TextColumn(help="Las variables del mismo grupo no actúan a la vez")}))
    st.markdown("**Cargas en los apoyos** (kN, kN·m; N positivo comprime; se puede pegar desde una hoja de cálculo)")
    car = pd.DataFrame([{"hipotesis": h.nombre, **x.model_dump()} for h in b.hipotesis for x in h.cargas],
                       columns=["hipotesis", "apoyo", *_ESF]).astype({k: float for k in _ESF})
    cs = _filas(st.data_editor(car, num_rows="dynamic", width="stretch", key=f"los_car{v}", height=260))
    psi = {h.nombre: h.psi for h in b.hipotesis if h.psi is not None}
    por: dict = {}
    for f in cs:
        por.setdefault(f.pop("hipotesis", None), []).append(f)
    for h in hs:
        h["cargas"] = por.pop(h.get("nombre"), [])
        if h.get("nombre") in psi:
            h["psi"] = psi[h["nombre"]]
    if por:
        raise ValueError(f"hay cargas de hipótesis que no existen: {', '.join(str(k) for k in por)}")
    d["hipotesis"] = hs

    st.markdown("**Terreno**, desde la superficie (kN/m³, grados, kPa; E en MPa). Lo que dejes vacío no se comprueba.")
    est = pd.DataFrame([e.model_dump() for e in b.estratos], columns=_COLS_EST).astype({k: float for k in _COLS_EST[1:]})
    d["estratos"] = _filas(st.data_editor(est, num_rows="dynamic", width="stretch", key=f"los_est{v}", column_config={
        "gamma": numero("γ"), "gamma_sat": numero("γ sat"), "phi": numero("φ'"), "phi_cv": numero("φ'cv", help="De estado crítico, para el deslizamiento. Vacío = 3/4·φ'"), "c": numero("c'"),
        "espesor": numero("espesor (m)"), "E": numero("E (MPa)")}))

    with st.expander("Materiales, límites, mallas y coeficientes parciales"):
        c = st.columns(4)
        num(c[0], "fck (MPa)", "fck", 5.0)
        num(c[1], "fyk (MPa)", "fyk", 100.0)
        num(c[2], "Recubrimiento (mm)", "recubrimiento", 5.0)
        d["wk_max"] = c[3].selectbox("Abertura de fisura (mm)", [0.1, 0.2, 0.3, 0.4], [0.1, 0.2, 0.3, 0.4].index(b.wk_max), key=f"los_wk{v}")
        c = st.columns(4)
        num(c[0], "Asiento límite (mm)", "asiento_limite", 5.0)
        num(c[1], "Distorsión límite, 1/…", "distorsion_limite", 50.0)
        num(c[2], "Tamaño de elemento (m)", "malla", help="Vacío = automático")
        d["armadura_punzonamiento"] = c[3].checkbox("Armar a punzonamiento", b.armadura_punzonamiento, key=f"los_punz{v}",
                                                    help="Dimensiona cercos en los pilares interiores que no cumplan solo con el hormigón")
        for k, cara in enumerate(("inferior", "superior")):
            a = getattr(b, f"base_{cara}")
            q = st.columns(4)
            fi = q[0].number_input(f"Malla {cara}, Ø (mm)", value=a.diametro if a else None, step=1.0, min_value=6.0, key=f"los_f{k}{v}",
                                   help="Vacío = la elige el programa")
            s = q[1].number_input(f"Malla {cara}, separación (mm)", value=a.separacion if a else None, step=25.0, min_value=50.0,
                                  key=f"los_s{k}{v}")
            d[f"base_{cara}"] = {"diametro": fi, "separacion": s} if fi and s else None
        etiquetas = {"gamma_G": "γG", "gamma_G_fav": "γG favorable, terreno", "gamma_G_fav_hormigon": "γG favorable, hormigón", "gamma_Q": "γQ", "gamma_Rv": "γR;v hundimiento",
                     "gamma_Rh": "γR;h deslizamiento", "cte_Rv": "CTE γR hundimiento", "gamma_c": "γc", "gamma_s": "γs", "alpha_cc": "αcc"}
        g = b.coeficientes.model_dump()
        c = st.columns(4)
        d["coeficientes"] = {**g, **{k: c[i % 4].number_input(x, value=float(g[k]), step=0.05, key=f"los_{k}{v}")
                                     for i, (k, x) in enumerate(etiquetas.items())}}
        d["coeficientes"]["criterio_equilibrio"] = st.selectbox(
            "Norma en vuelco, deslizamiento y hundimiento", ["envolvente", "ec7", "cte"], ["envolvente", "ec7", "cte"].index(g["criterio_equilibrio"]), key=f"los_crit{v}",
            format_func={"envolvente": "Eurocódigo 7 y CTE: tienen que cumplir los dos", "ec7": "Solo Eurocódigo 7 (Anejo español)", "cte": "Solo CTE DB SE-C"}.get,
            help="En edificación en España el CTE es obligatorio. Vuelco 1,8/0,9, deslizamiento 1,5 y hundimiento 3, con acciones características")
    return {**b.model_dump(), **d}


def _planta(r: ResultadoLosa, clave: str):
    l = r.losa
    fig, ax = plt.subplots(figsize=(9, min(9 * l.Ly / l.Lx + 0.6, 9)))
    im = ax.imshow(r.mapas[clave], origin="lower", extent=(0, l.Lx, 0, l.Ly), cmap="Blues", interpolation="nearest")
    for a in l.apoyos:
        ax.add_patch(plt.Rectangle((a.x - a.bx / 2, a.y - a.by / 2), a.bx, a.by, fc="0.5", ec="k", lw=0.6))
        ax.annotate(a.nombre, (a.x, a.y + a.by / 2), textcoords="offset points", xytext=(0, 2), ha="center", fontsize=7)
    if clave != "asiento":
        cara, eje = ("inferior" if "inf" in clave else "superior"), clave[-1].upper()
        for i, z in enumerate(r.refuerzos, 1):
            if (z.cara, z.direccion) == (cara, eje):
                ax.add_patch(plt.Rectangle((z.x0, z.y0), z.x1 - z.x0, z.y1 - z.y0, fill=False, ec="#b3261e", lw=1.3))
                ax.annotate(str(i), (z.x0, z.y1), textcoords="offset points", xytext=(3, -9), color="#b3261e", fontsize=8, weight="bold")
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    fig.colorbar(im, ax=ax, shrink=0.8)
    fig.tight_layout()
    return fig


def _mostrar(r: ResultadoLosa) -> None:
    l = r.losa
    {"CUMPLE": st.success, "NO CUMPLE": st.error, "INCOMPLETO": st.warning}[r.estado](
        f"**{r.estado}** · {l.Lx:g} × {l.Ly:g} × {l.h:g} m")
    tabla_comprobaciones(r.comprobaciones)
    if r.base_inferior and r.base_superior:
        st.markdown("**Mallas corridas en las dos direcciones**: " + "; ".join(
            f"{c} Ø{a.diametro:.0f} c/{a.separacion:.0f} mm" for c, a in (("inferior", r.base_inferior), ("superior", r.base_superior))))
    if r.refuerzos:
        st.dataframe(pd.DataFrame([{"Nº": i, "Cara": z.cara, "Barras": z.direccion, "Refuerzo": z.texto, "x (m)": f"{z.x0:.1f} a {z.x1:.1f}",
                                    "y (m)": f"{z.y0:.1f} a {z.y1:.1f}", "As total (cm²/m)": round(z.As / 100, 2),
                                    "Necesaria": round(z.As_nec / 100, 2)} for i, z in enumerate(r.refuerzos, 1)]), hide_index=True, width="stretch")
    if r.cercos:
        st.markdown("**Armadura de punzonamiento**")
        st.dataframe(pd.DataFrame([{"Pilar": c.pilar, "Cercos": c.texto, "Asw por fila (cm²)": round(c.Asw / 100, 2),
                                    "Necesaria": round(c.Asw_nec / 100, 2)} for c in r.cercos]), hide_index=True, width="stretch")
    if r.mapas:
        k = st.selectbox("Mapa", [k for k in MAPAS if k in r.mapas], format_func=MAPAS.get, key="los_mapa")
        fig = _planta(r, k)
        st.pyplot(fig)
        plt.close(fig)
    for a in r.avisos:
        st.warning(a)


def pagina() -> None:
    st.header("Losa de cimentación")
    st.caption("EN 1997-1 DA-2 con Anejo Nacional español y EN 1992-1-1. Losa rectangular sin huecos sobre terreno elástico, "
               "situación persistente (sin sismo ni situaciones accidentales).")
    v = st.session_state.setdefault("los_v", 0)
    f = st.file_uploader("Abrir una losa guardada (JSON)", type="json", key="los_abrir")
    if f is not None and st.session_state.get("los_fichero") != f.file_id:
        try:
            st.session_state["los_base"] = Losa.model_validate_json(f.getvalue())
            st.session_state["los_v"] = v = v + 1
        except ValidationError as err:
            st.error(_error(err))
        st.session_state["los_fichero"] = f.file_id
    try:
        d = _datos(st.session_state.get("los_base", EJEMPLO), v)
        l = Losa.model_validate(d)
    except ValueError as err:
        st.error(_error(err))
        return
    c = st.columns([1, 1, 3])
    com = c[0].button("Comprobar", type="primary", width="stretch")
    dim = c[1].button("Buscar canto", width="stretch", help="El menor que cumple, desde el canto dado")
    if com or dim:
        st.session_state.pop("los_res", None)
        try:
            with st.spinner("Calculando…"):
                r = dimensionar_canto(l) if dim else comprobar_losa(l)
            st.session_state["los_res"] = (l, r, memoria_losa_pdf(r))
        except ValueError as err:
            st.error(_error(err))
    guardado = st.session_state.get("los_res")
    if guardado and guardado[0] == l:
        _, r, pdf = guardado
        _mostrar(r)
        st.download_button("Descargar memoria (PDF)", pdf, f"{l.nombre}.pdf", "application/pdf")
        st.download_button("Guardar esta losa (JSON)", r.losa.model_dump_json(indent=2, exclude_none=True), f"{l.nombre}.json", "application/json")
    elif guardado:
        st.info("Has cambiado los datos: vuelve a calcular.")
