"""Página web de zapatas aisladas: una zapata o un lote de pilares desde CSV."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from foundationcalc.zapatas import PSI, AccionSismica, Coeficientes, Resultado, Zapata, comprobar, dimensionar, memoria_pdf
from foundationcalc.zapatas.__main__ import _ejemplo
from foundationcalc.zapatas.entrada import PLANTILLA_CSV, calcular_lote, tabla_a_csv, tabla_lote

_COLS_ACC = ["nombre", "tipo", "categoria", "origen", "grupo", "N", "Mx", "My", "Vx", "Vy"]
_COLS_EST = ["nombre", "espesor", "gamma", "gamma_sat", "phi", "phi_cv", "c", "cu", "E"]
_ESFUERZOS = ("N", "Mx", "My", "Vx", "Vy")


def _error(err: Exception) -> str:
    if isinstance(err, ValidationError):
        return "; ".join(
            f"{'.'.join(str(x) for x in e['loc']) or 'datos'}: {e['msg'].removeprefix('Value error, ')}" for e in err.errors())
    return str(err)


def _filas(df: pd.DataFrame) -> list[dict]:
    """Filas no vacías del editor, sin las celdas en blanco."""
    out = []
    for f in df.to_dict("records"):
        f = {k: v for k, v in f.items() if not (v is None or v == "" or pd.isna(v))}
        if f:
            out.append(f)
    return out


def talud_frontal(st, num, base, clave: str, muro: bool = False) -> dict | None:
    """Controles del terreno descendente. ``num(sitio, etiqueta, valor, paso, clave, **kw)`` crea cada número."""
    with st.expander("Terreno descendente junto a la cimentación", expanded=base is not None):
        if not st.checkbox("El terreno baja delante o al lado", base is not None, key=f"tal_si{clave}"):
            return None
        c = st.columns(3)
        d = {"beta": num(c[0], "Inclinación β (°)", base.beta if base else 26.6, 1.0),
             "xi": num(c[1], "Ángulo equivalente ξ (°)", base.xi if base else None, 1.0,
                       help="Vacío = β, como si el talud naciera en el borde de la zapata"),
             "q": num(c[2], "Presión sobre la superficie equivalente (kPa)", base.q if base else 0.0, 1.0, help="Solo junto con ξ")}
        c = st.columns(2 if muro else 3)
        d["berma"] = num(c[0], "Distancia al talud (m)", base.berma if base else 0.0, 0.5)
        d["altura"] = num(c[1], "Altura del talud (m)", base.altura if base else None, 0.5,
                          help="Sin ella no se puede comprobar la estabilidad global y el resultado queda INCOMPLETO")
        if not muro:
            lados = [None, "+x", "-x", "+y", "-y"]
            d["lado"] = c[2].selectbox("Lado hacia el que baja", lados, lados.index(base.lado if base else None), key=f"tal_lado{clave}",
                                       format_func=lambda x: x.upper() if x else "El más desfavorable")
        return d


_TERRENOS = {None: "Sin definir", "arena_media_densa": "Arena media a densa", "arena_suelta_seca": "Arena suelta seca",
             "arena_suelta_saturada": "Arena suelta saturada", "arcilla_no_sensible": "Arcilla no sensible", "arcilla_sensible": "Arcilla sensible"}


def _sismo(num, base, v: int) -> dict | None:
    with st.expander("Sismo (EN 1998-5)", expanded=base is not None):
        if not st.checkbox("Comprobar la situación sísmica", base is not None, key=f"sis_si{v}"):
            return None
        st.caption("Comprobación voluntaria: no sustituye a la de la norma sismorresistente vigente en España (NCSE-02 en edificación).")
        c = st.columns(4)
        d = {"ag": num(c[0], "a_g/g, con el factor de importancia", base.ag if base else 0.1, 0.01),
             "S": num(c[1], "Coeficiente de suelo S", base.S if base else 1.2, 0.05),
             "sobrerresistencia": num(c[2], "Sobrerresistencia γRd·Ω", base.sobrerresistencia if base else 1.0, 0.1,
                                      help="EN 1998-1 §4.4.2.6. Déjalo en 1 si los esfuerzos ya la incluyen")}
        ts = list(_TERRENOS)
        d["terreno"] = c[3].selectbox("Terreno (Anexo F, Tabla F.2)", ts, ts.index(base.terreno if base else None), format_func=_TERRENOS.get, key=f"sis_t{v}")
        completas = bool(base and base.combinaciones)
        st.markdown("Combinaciones sísmicas completas" if completas else "Esfuerzos de cálculo del sismo solo, en la base del pilar. Se toman con los dos signos.")
        cols = ["nombre", *_ESFUERZOS]
        filas = (base.combinaciones or base.acciones) if base else [AccionSismica(nombre="Ex", My=50, Vx=40), AccionSismica(nombre="Ey", Mx=50, Vy=40)]
        t = pd.DataFrame([a.model_dump() for a in filas], columns=cols).astype({k: float for k in _ESFUERZOS})
        d["combinaciones" if completas else "acciones"] = _filas(st.data_editor(t, num_rows="dynamic", width="stretch", key=f"sis_acc{v}"))
        d["licuefaccion_descartada"] = st.checkbox("Un estudio ha descartado la licuefacción", bool(base and base.licuefaccion_descartada), key=f"sis_l{v}")
        if base:
            d.update(gamma_phi=base.gamma_phi, gamma_cu=base.gamma_cu)
        return d


def _datos(base: Zapata, v: int) -> dict:
    """Formulario. Devuelve los campos de ``Zapata``; ``v`` cambia al abrir otro proyecto y reinicia los controles."""
    def num(sitio, etiqueta, valor, paso=0.05, minimo=0.0, **kw):
        return sitio.number_input(etiqueta, value=None if valor is None else float(valor), step=paso, min_value=minimo,
                                  key=f"{etiqueta}{v}", **kw)

    d: dict = {}
    c = st.columns(4)
    d["nombre"] = c[0].text_input("Nombre", base.nombre, key=f"nombre{v}")
    d["pilar_x"] = num(c[1], "Pilar, lado X (m)", base.pilar_x)
    d["pilar_y"] = num(c[2], "Pilar, lado Y (m)", base.pilar_y)
    d["D"] = num(c[3], "Profundidad de apoyo D (m)", base.D, 0.1)
    c = st.columns(4)
    d["Lx"] = num(c[0], "Lx (m)", base.Lx, 0.1, help="Al dimensionar solo se conserva la proporción Lx/Ly")
    d["Ly"] = num(c[1], "Ly (m)", base.Ly, 0.1)
    d["h"] = num(c[2], "Canto h (m)", base.h)
    d["nivel_freatico"] = num(c[3], "Nivel freático (m, vacío si no hay)", base.nivel_freatico, 0.1)

    c = st.columns(4)
    for k, x in enumerate("xy"):
        d[f"exc_{x}"] = c[k].number_input(f"Pilar descentrado según {x.upper()} (m)", value=float(getattr(base, f"exc_{x}")), step=0.05, key=f"exc_{x}{v}",
                                          help="Del centro de la zapata al eje del pilar. En medianería: (L - lado del pilar)/2. "
                                               "Al dimensionar se conserva la distancia al borde próximo")

    st.markdown("**Esfuerzos característicos en la base del pilar** (kN, kN·m; N positivo comprime)")
    acc = pd.DataFrame([a.model_dump(include=set(_COLS_ACC)) for a in base.acciones], columns=_COLS_ACC)
    acc = acc.astype({k: float for k in _ESFUERZOS} | {k: object for k in _COLS_ACC[:5]})
    numero = st.column_config.NumberColumn
    acc = st.data_editor(acc, num_rows="dynamic", width="stretch", key=f"acc{v}", column_config={
        "tipo": st.column_config.SelectboxColumn(options=["G", "Q"], required=True),
        "categoria": st.column_config.SelectboxColumn("categoría (ψ)", options=list(PSI)),
        "origen": st.column_config.TextColumn(help="Solo en G. Las permanentes de distinto origen se mayoran por separado: un empuje de "
                                                   "tierras y el peso que lo estabiliza. «peso» es el de la estructura. Vacío: va con el peso si solo comprime"),
        "grupo": st.column_config.TextColumn(help="Las variables del mismo grupo no actúan a la vez (viento +X, viento -X…)")})
    if base.combinaciones:
        st.info("El proyecto trae combinaciones ya mayoradas. Se usan esas mientras la tabla de acciones esté vacía.")
    st.markdown("**Terreno**, de arriba abajo (kN/m³, grados, kPa; E en MPa). Lo que dejes vacío no se comprueba.")
    est = pd.DataFrame([e.model_dump() for e in base.estratos], columns=_COLS_EST)
    est = est.astype({k: float for k in _COLS_EST[1:]})
    est = st.data_editor(est, num_rows="dynamic", width="stretch", key=f"est{v}", column_config={
        "gamma": numero("γ"), "gamma_sat": numero("γ sat"), "phi": numero("φ'"), "phi_cv": numero("φ'cv", help="De estado crítico, para el deslizamiento. Vacío = 3/4·φ'"), "c": numero("c'"),
        "espesor": numero("espesor (m)"), "E": numero("E (MPa)")})
    d["estratos"] = _filas(est)
    d["acciones"] = [{**f} for f in _filas(acc)]
    d["combinaciones"] = [] if d["acciones"] else [x.model_dump() for x in base.combinaciones]
    psi = {a.nombre: a.psi for a in base.acciones if a.psi is not None}
    for f in d["acciones"]:
        if f.get("nombre") in psi:
            f["psi"] = psi[f["nombre"]]

    d["talud_frontal"] = talud_frontal(st, num, base.talud_frontal, str(v))
    d["sismo"] = _sismo(num, base.sismo, v)
    with st.expander("Materiales, límites y coeficientes parciales"):
        c = st.columns(4)
        d["fck"] = num(c[0], "fck (MPa)", base.fck, 5.0)
        d["fyk"] = num(c[1], "fyk (MPa)", base.fyk, 100.0)
        d["recubrimiento"] = num(c[2], "Recubrimiento (mm)", base.recubrimiento, 5.0, help="70 mm si se hormigona contra el terreno")
        d["gamma_relleno"] = num(c[3], "γ relleno (kN/m³)", base.gamma_relleno, 0.5)
        c = st.columns(4)
        d["asiento_limite"] = num(c[0], "Asiento límite (mm)", base.asiento_limite, 5.0)
        d["wk_max"] = c[1].selectbox("Fisura wk (mm)", [0.1, 0.2, 0.3, 0.4], [0.1, 0.2, 0.3, 0.4].index(base.wk_max), key=f"wk{v}")
        d["q_adm"] = num(c[2], "Tensión admisible bruta (kPa)", base.q_adm, 10.0,
                         help="Solo si el estudio geotécnico la da; se comprueba en ELS además del hundimiento")
        d["hormigonada_in_situ"] = c[3].checkbox("Hormigonada in situ", base.hormigonada_in_situ, key=f"insitu{v}")
        d["q_Rk"] = num(st, "Resistencia característica al hundimiento q_Rk (kPa)", base.q_Rk, 10.0,
                        help="Sin coeficientes: se divide por γR;v en ELU y por 3 con acciones características (CTE). No es la tensión admisible")
        g = base.coeficientes.model_dump()
        etiquetas = {"gamma_G": "γG", "gamma_G_fav": "γG favorable, terreno", "gamma_G_fav_hormigon": "γG favorable, hormigón", "gamma_Q": "γQ", "gamma_Rv": "γR;v hundimiento",
                     "gamma_Rh": "γR;h deslizamiento", "equ_G_dst": "EQU γG,dst", "equ_G_stb": "EQU γG,stb",
                     "equ_Q_dst": "EQU γQ,dst", "cte_E_dst": "CTE vuelco, γE dst", "cte_E_stb": "CTE vuelco, γE stb",
                     "cte_R_desliz": "CTE γR deslizamiento", "cte_Rv": "CTE γR hundimiento", "gamma_c": "γc", "gamma_s": "γs", "alpha_cc": "αcc"}
        c = st.columns(4)
        d["coeficientes"] = g | {k: num(c[i % 4], t, g[k]) for i, (k, t) in enumerate(etiquetas.items())}
        d["coeficientes"]["criterio_equilibrio"] = st.selectbox(
            "Norma en vuelco, deslizamiento y hundimiento", ["envolvente", "ec7", "cte"], ["envolvente", "ec7", "cte"].index(g["criterio_equilibrio"]), key=f"crit{v}",
            format_func={"envolvente": "Eurocódigo 7 y CTE: tienen que cumplir los dos", "ec7": "Solo Eurocódigo 7 (Anejo español)", "cte": "Solo CTE DB SE-C"}.get,
            help="En edificación en España el CTE es obligatorio. Vuelco 1,8/0,9, deslizamiento 1,5 y hundimiento 3, con acciones características")
        st.caption("Por defecto, Anejo Nacional español para edificación. En otras obras, γR;v = 1,85.")
        if g != Coeficientes().model_dump():
            st.caption("Este proyecto usa coeficientes distintos de los que vienen por defecto.")
    d["gamma_hormigon"] = base.gamma_hormigon
    for k in ("armado_x", "armado_y", "armado_sup_x", "armado_sup_y"):
        a = getattr(base, k)
        d[k] = a.model_dump() if a else None
    return d


def tabla_comprobaciones(comprobaciones) -> None:
    icono = {"CUMPLE": "✅", "NO CUMPLE": "❌", "NO COMPROBADO": "⚠️"}
    st.dataframe(pd.DataFrame([{
        "": icono[c.estado.value], "Comprobación": c.nombre, "Aprov.": c.aprovechamiento, "Ed": c.Ed, "Rd": c.Rd,
        "Unidad": c.unidad, "Combinación": c.combinacion, "Detalle": c.detalle, "Norma": c.norma} for c in comprobaciones]),
        hide_index=True, width="stretch", height=38 * (len(comprobaciones) + 1), column_config={
            "Aprov.": st.column_config.ProgressColumn(format="%.2f", min_value=0, max_value=1),
            "Ed": st.column_config.NumberColumn(format="%.2f"), "Rd": st.column_config.NumberColumn(format="%.2f")})


def _mostrar(r: Resultado) -> None:
    z = r.zapata
    {"CUMPLE": st.success, "NO CUMPLE": st.error, "INCOMPLETO": st.warning}[r.estado](
        f"**{r.estado}** · {z.Lx:g} × {z.Ly:g} × {z.h:g} m · "
        + " · ".join(f"{a.direccion} {a.cara}: {a.texto}" for a in r.armados))
    tabla_comprobaciones(r.comprobaciones)
    for a in r.avisos:
        st.warning(a)


def _una(base: Zapata, v: int) -> None:
    d = _datos(base, v)
    c = st.columns([1, 1, 3])
    dim = c[0].button("Dimensionar", type="primary", width="stretch")
    com = c[1].button("Comprobar", width="stretch")
    try:
        z = Zapata.model_validate(d)
    except ValidationError as err:
        st.error(_error(err))
        return
    st.session_state["zapata_actual"] = z
    if dim or com:
        st.session_state.pop("zapata_res", None)
        try:
            st.session_state["zapata_res"] = (z, dimensionar(z) if dim else comprobar(z))
        except ValueError as err:
            st.error(_error(err))
    guardado = st.session_state.get("zapata_res")
    if guardado and guardado[0] == z:
        r = guardado[1]
        _mostrar(r)
        st.download_button("Descargar memoria (PDF)", memoria_pdf(r), f"{z.nombre}.pdf", "application/pdf")
        st.download_button("Guardar esta solución (JSON)", r.zapata.model_dump_json(indent=2, exclude_none=True),
                           f"{z.nombre}.json", "application/json")
    elif guardado:
        st.info("Has cambiado los datos: vuelve a calcular.")


def _lote() -> None:
    base = st.session_state.get("zapata_actual")
    if base is None:
        st.error("Corrige antes los datos de la pestaña «Una zapata»: el lote usa su terreno, materiales y coeficientes.")
        return
    st.write("Sube los esfuerzos de todos los pilares. El terreno, los materiales, D y los coeficientes salen de la otra pestaña.")
    st.download_button("Plantilla CSV", "\ufeff" + PLANTILLA_CSV, "pilares.csv", "text/csv")
    f = st.file_uploader("CSV de pilares", type=["csv", "txt"])
    if f is None:
        return
    crudo = f.getvalue()
    try:
        texto = crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = crudo.decode("cp1252")
    try:
        filas = calcular_lote(base, texto)
    except ValueError as err:
        st.error(_error(err))
        return
    tabla = tabla_lote(filas)
    st.dataframe(pd.DataFrame(tabla), hide_index=True, width="stretch")
    st.download_button("Descargar tabla (CSV)", tabla_a_csv(tabla), "zapatas.csv", "text/csv")
    rs = [x.resultado for x in filas if x.resultado]
    if rs:
        st.download_button("Descargar memoria de todas (PDF)", memoria_pdf(rs), "zapatas.pdf", "application/pdf")


def pagina() -> None:
    st.header("Zapata aislada")
    st.caption("EN 1997-1 DA-2 con Anejo Nacional español y EN 1992-1-1. Situación persistente y, si das sus esfuerzos, sísmica.")
    f = st.file_uploader("Abrir proyecto (JSON)", type="json")
    if f is not None and st.session_state.get("zapata_fichero") != f.file_id:
        try:
            st.session_state["zapata_base"] = Zapata.model_validate_json(f.getvalue())
            st.session_state["zapata_version"] = st.session_state.get("zapata_version", 0) + 1
        except ValidationError as err:
            st.error(_error(err))
        st.session_state["zapata_fichero"] = f.file_id
    st.session_state.setdefault("zapata_base", _ejemplo())
    una, lote = st.tabs(["Una zapata", "Lote de pilares (CSV)"])
    st.session_state.pop("zapata_actual", None)
    with una:
        _una(st.session_state["zapata_base"], st.session_state.get("zapata_version", 0))
    with lote:
        _lote()
