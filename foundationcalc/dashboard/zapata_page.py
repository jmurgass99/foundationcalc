"""Página web de zapatas aisladas: una zapata o el cuadro de una obra desde CSV."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from foundationcalc.zapatas import PSI, AccionSismica, Coeficientes, Resultado, Zapata, ZapataNSR10, comprobar, dimensionar, memoria_pdf
from foundationcalc.zapatas.__main__ import _ejemplo, _ejemplo_nsr10
from foundationcalc.zapatas.etabs import hipotesis_a_csv, importar, leer_hipotesis, leer_reacciones, plantilla_hipotesis
from foundationcalc.zapatas.entrada import (
    ARMADOS, GEOMETRIA, OPCIONALES, PENDIENTE, PLANTILLA_CSV, PLANTILLA_CSV_NSR10, calcular_lote, leer_armado, leer_csv, leer_proyecto, leer_texto, pilares_a_csv, procesos_disponibles,
    tabla_a_csv, tabla_lote, texto_armado,
)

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


_COLS_NSR = ["nombre", "tipo", "grupo", "direccion", "servicio", *_ESFUERZOS]


def _datos_nsr10(base: ZapataNSR10, v: int) -> dict:
    """Formulario de la NSR-10. Devuelve los campos de ``ZapataNSR10``."""
    def num(sitio, etiqueta, valor, paso=0.05, minimo=0.0, **kw):
        return sitio.number_input(etiqueta, value=None if valor is None else float(valor), step=paso, min_value=minimo, key=f"nsr {etiqueta}{v}", **kw)

    d = base.model_dump()
    c = st.columns(4)
    d["nombre"] = c[0].text_input("Nombre", base.nombre, key=f"nsr nombre{v}")
    d["pilar_x"] = num(c[1], "Columna o pedestal, lado X (m)", base.pilar_x)
    d["pilar_y"] = num(c[2], "Columna o pedestal, lado Y (m)", base.pilar_y)
    d["pedestal"] = num(c[3], "Altura del pedestal (m)", base.pedestal, help="Los esfuerzos se dan en su cara superior")
    c = st.columns(4)
    d["Lx"] = num(c[0], "Lx (m)", base.Lx, 0.1, help="Al dimensionar solo se conserva la proporción Lx/Ly")
    d["Ly"] = num(c[1], "Ly (m)", base.Ly, 0.1)
    d["h"] = num(c[2], "Espesor h (m)", base.h)
    d["D"] = num(c[3], "Profundidad de apoyo D (m)", base.D, 0.1)
    c = st.columns(4)
    d["nivel_freatico"] = num(c[0], "Nivel freático (m, vacío si no hay)", base.nivel_freatico, 0.1)
    for k, x in enumerate("xy"):
        d[f"exc_{x}"] = num(c[k + 1], f"Columna descentrada según {x.upper()} (m)", getattr(base, f"exc_{x}"), minimo=None)
    disip = [None, "DMI", "DMO", "DES"]
    d["disipacion"] = c[3].selectbox("Disipación de energía", disip, disip.index(base.disipacion), format_func=lambda x: x or "Sin definir", key=f"nsr dis{v}")

    st.markdown("**Esfuerzos nominales** en la base de la columna o en la cara superior del pedestal (kN, kN·m; N positivo comprime)")
    acc = pd.DataFrame([a.model_dump() for a in base.acciones], columns=_COLS_NSR)
    acc = acc.astype({k: float for k in ("servicio", *_ESFUERZOS)} | {k: object for k in _COLS_NSR[:4]})
    acc = st.data_editor(acc, num_rows="dynamic", width="stretch", key=f"nsr acc{v}", column_config={
        "tipo": st.column_config.SelectboxColumn(options=["D", "L", "Lr", "Gr", "Le", "W", "E"], required=True,
                                                 help="Muerta, viva, cubierta, granizo, empozamiento, viento (velocidad de B.2.4) y sismo (Fs/R)"),
        "grupo": st.column_config.TextColumn(help="Las del mismo tipo y grupo no actúan a la vez"),
        "direccion": st.column_config.SelectboxColumn("dirección", options=["x", "y"], help="Solo sismo: 100 % en una y 30 % en la otra. Vacío: hipótesis ya completa"),
        "servicio": st.column_config.NumberColumn(help="Solo viento: el de B.2.3 entre el de B.2.4, p. ej. (28/35)² = 0,64. Vacío: 1")})
    if base.combinaciones:
        st.info("El proyecto trae combinaciones ya hechas. Se usan esas mientras la tabla de acciones esté vacía.")
    d["acciones"] = _filas(acc)
    if d["acciones"]:
        d["combinaciones"] = []
    st.markdown("**Terreno**, de arriba abajo (kN/m³, grados, kPa; E en MPa). Lo que dejes vacío no se comprueba.")
    est = pd.DataFrame([e.model_dump() for e in base.estratos], columns=_COLS_EST).astype({k: float for k in _COLS_EST[1:]})
    d["estratos"] = _filas(st.data_editor(est, num_rows="dynamic", width="stretch", key=f"nsr est{v}", column_config={
        "gamma": "γ", "gamma_sat": "γ sat", "phi": "φ'", "phi_cv": "φ'cv", "c": "c'", "cu": "su", "espesor": "espesor (m)", "E": "E (MPa)"}))
    c = st.columns(4)
    d["q_adm"] = num(c[0], "Capacidad admisible bruta (kPa)", base.q_adm, 10.0, help="La del estudio geotécnico, ya con su factor de seguridad")
    d["q_adm_sismo"] = num(c[1], "La misma con sismo (kPa)", base.q_adm_sismo, 10.0, help="Vacío: la de la izquierda")
    d["mu"] = num(c[2], "Fricción base-suelo μ", base.mu, help="Vacío: tan(3/4·φ')")
    d["asiento_limite"] = num(c[3], "Asentamiento límite (mm)", base.asiento_limite, 5.0)
    d["q_adm_incluye_asentamiento"] = st.checkbox("La capacidad admisible del estudio ya está limitada por asentamientos", base.q_adm_incluye_asentamiento, key=f"nsr as{v}")
    d["licuefaccion_descartada"] = st.checkbox("El estudio ha descartado la licuación", base.licuefaccion_descartada, key=f"nsr lic{v}")
    with st.expander("Materiales y factores de seguridad"):
        c = st.columns(4)
        d["fc"] = num(c[0], "f'c (MPa)", base.fc, 1.0)
        d["fy"] = num(c[1], "fy (MPa)", base.fy, 10.0)
        d["recubrimiento"] = num(c[2], "Recubrimiento (mm)", base.recubrimiento, 5.0)
        d["gamma_relleno"] = num(c[3], "γ relleno (kN/m³)", base.gamma_relleno, 0.5)
        d["fc_columna"] = num(c[0], "f'c de la columna (MPa)", base.fc_columna, 1.0, help="Vacío: el mínimo de la norma, 17 MPa, o 21 con sismo en DMO o DES")
        d["contra_suelo"] = st.checkbox("Vaciada contra el suelo (75 mm de recubrimiento)", base.contra_suelo, key=f"nsr cs{v}")
        etiquetas = {"fs_capacidad": "Capacidad, indirecto", "fs_capacidad_sismo": "Capacidad con sismo, indirecto", "fsb": "Básico", "fsb_sismo": "Básico con sismo",
                     "fsb_nd": "Básico no drenado", "fs_deslizamiento": "Deslizamiento", "fs_deslizamiento_sismo": "Deslizamiento con sismo", "fs_vuelco": "Volcamiento"}
        c = st.columns(4)
        d["criterios"] = {k: num(c[i % 4], t, getattr(base.criterios, k), 0.1) for i, (k, t) in enumerate(etiquetas.items())}
        st.caption("Los de capacidad son del Título H. Los de deslizamiento y volcamiento son criterio propio: el Título H no los fija en zapatas aisladas.")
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


def _una(base: Zapata | ZapataNSR10, v: int) -> None:
    d = _datos_nsr10(base, v) if isinstance(base, ZapataNSR10) else _datos(base, v)
    c = st.columns([1, 1, 3])
    dim = c[0].button("Dimensionar", type="primary", width="stretch")
    com = c[1].button("Comprobar", width="stretch")
    try:
        z = type(base).model_validate(d)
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


def _cuadro(pilares: dict[str, dict], v: int) -> dict[str, dict]:
    """Tabla editable con una fila por zapata. Devuelve los pilares con los datos que han quedado en ella."""
    df = pd.DataFrame([{"pilar": k} | {c: texto_armado(p.get(c)) if c in ARMADOS else p.get(c) for c in OPCIONALES} for k, p in pilares.items()],
                      columns=["pilar", *OPCIONALES]).astype({c: float for c in GEOMETRIA})
    texto = st.column_config.TextColumn
    ayuda = "Ø16 c/200 mm, Ø16c/20 o 7Ø16 c/25 cm. Vacío: el de la otra pestaña o, si no hay, lo propone el programa"
    df = st.data_editor(df, hide_index=True, disabled=["pilar"], width="stretch", key=f"cuadro{v}", column_config={
        c: st.column_config.NumberColumn(f"{c} (m)", format="%.2f") for c in GEOMETRIA} | {
        c: texto(t, help=ayuda) for c, t in zip(ARMADOS, ("armado X", "armado Y", "superior X", "superior Y"))} | {
        PENDIENTE: texto(help="Lo que falta por saber de esta zapata. Mientras tenga texto, el resultado no puede ser CUMPLE")})
    out = {}
    for f in _filas(df):
        nombre = f.pop("pilar")
        try:
            datos = {c: leer_armado(x) if c in ARMADOS else x for c, x in f.items() if str(x).strip()}
        except ValueError as err:
            raise ValueError(f"{nombre}: {err}") from None
        out[nombre] = {k: pilares[nombre][k] for k in ("acciones", "combinaciones")} | datos
    return out


def _de_csv(norma: str) -> tuple[tuple, dict[str, dict] | None]:
    st.download_button("Plantilla CSV", "\ufeff" + (PLANTILLA_CSV if norma == "EC" else PLANTILLA_CSV_NSR10), "zapatas_entrada.csv", "text/csv")
    f = st.file_uploader("CSV de zapatas", type=["csv", "txt"])
    if f is None:
        return (), None
    clave = (f.file_id, norma)
    ss = st.session_state
    return clave, ss["lote_pilares"] if ss.get("lote_fichero") == clave else leer_csv(leer_texto(f.getvalue()), norma)


def _de_etabs(norma: str) -> tuple[tuple, dict[str, dict] | None]:
    """Reacciones del modelo, qué es cada caso y, si se quiere, las medidas de las zapatas."""
    st.write("Exporta de ETABS la tabla «Joint Reactions» a Excel, con «Base Reactions» si puedes, y di qué es cada caso. "
             "Un caso sin tipo deja todas las zapatas en INCOMPLETO.")
    c = st.columns(3)
    f = c[0].file_uploader("Reacciones (xlsx o csv)", type=["xlsx", "csv", "txt"], key="etabs_reacciones")
    h = c[1].file_uploader("Hipótesis guardadas (CSV, opcional)", type=["csv", "txt"], key="etabs_hipotesis")
    m = c[2].file_uploader("Medidas de las zapatas (CSV, opcional)", type=["csv", "txt"], key="etabs_medidas")
    if f is None:
        return (), None
    c = st.columns(3)
    unidades = c[0].text_input("Unidades, si la tabla no las trae", placeholder="kN-m", key="etabs_unidades").strip() or None
    por = c[1].selectbox("Nombre de cada zapata", ["nudo", "etiqueta"], key="etabs_por",
                         format_func={"nudo": "Unique Name (Joint en SAP2000)", "etiqueta": "Label"}.get)
    tabla = leer_reacciones(f.getvalue(), unidades, por)
    guardadas = {x["caso"]: x for x in leer_hipotesis(leer_texto(h.getvalue()), norma)} if h else {}
    filas = [x | {k: v for k, v in guardadas.get(x["caso"], {}).items() if k != "clase"} for x in plantilla_hipotesis(tabla, norma)]
    tipos = ["D", "L", "Lr", "Gr", "Le", "W", "E", "resistencia", "servicio", "omitir"] if norma == "NSR-10" else [
        "G", "Q", "ELU", "EQU", "ELS-car", "ELS-cp", "sismo", "omitir"]
    df = st.data_editor(pd.DataFrame(filas), hide_index=True, disabled=["caso", "clase"], width="stretch",
                        key=f"etabs_casos_{f.file_id}_{h.file_id if h else ''}_{norma}_{por}", column_config={
                            "tipo": st.column_config.SelectboxColumn(options=tipos),
                            "factor": st.column_config.TextColumn(help="Multiplica un caso simple, p. ej. 1/R si el espectro no está reducido")})
    hipotesis = [{k: "" if v is None or pd.isna(v) else str(v) for k, v in x.items()} for x in df.to_dict("records")]
    st.download_button("Guardar las hipótesis (CSV)", hipotesis_a_csv(hipotesis, norma), "hipotesis.csv", "text/csv")
    imp = importar(tabla, hipotesis, norma, leer_csv(leer_texto(m.getvalue()), norma, solo_medidas=True) if m else None)
    for x in imp.avisos:
        st.info(x)
    if not any(x["tipo"] for x in hipotesis):
        return (), None
    return (f.file_id, norma, unidades, por, m.file_id if m else "", hipotesis_a_csv(hipotesis, norma)), imp.pilares


def _lote() -> None:
    base = st.session_state.get("zapata_actual")
    if base is None:
        st.error("Corrige antes los datos de la pestaña «Una zapata»: el cuadro usa su terreno, materiales y coeficientes.")
        return
    st.write("Sube una tabla con las acciones de todos los pilares y, si ya las tienes, las medidas y el armado de cada zapata. "
             "Lo que la tabla deja vacío, y el terreno, los materiales y los coeficientes, salen de la otra pestaña.")
    norma = getattr(base, "norma", "EC")
    ss = st.session_state
    etabs = st.radio("Origen de las cargas", [False, True], horizontal=True, key="lote_origen", format_func={
        False: "Tabla de zapatas (CSV)", True: "Reacciones de ETABS o SAP2000"}.get)
    try:
        clave, pilares = _de_etabs(norma) if etabs else _de_csv(norma)
        if pilares is None:
            return
        if ss.get("lote_fichero") != clave:
            ss.pop("lote_res", None)
            ss["lote_pilares"], ss["lote_fichero"], ss["lote_version"] = pilares, clave, ss.get("lote_version", 0) + 1
        pilares = _cuadro(ss["lote_pilares"], ss["lote_version"])
    except (ValueError, ValidationError) as err:
        ss.pop("lote_fichero", None)
        st.error(_error(err))
        return
    todas = st.radio("Qué hacer", [False, True], horizontal=True, key="lote_modo", format_func={
        False: "Comprobar las que tienen Lx, Ly y h, y dimensionar las demás", True: "Dimensionar todas"}.get)
    c = st.columns([1, 1, 3])
    calcular = c[0].button("Calcular el cuadro", type="primary", width="stretch")
    c[1].download_button("Guardar la tabla (CSV)", pilares_a_csv(pilares), "zapatas_entrada.csv", "text/csv", width="stretch",
                         help="Con los cambios hechos aquí, para volver a abrirla")
    datos = (base, pilares, todas)
    if calcular:
        ss.pop("lote_res", None)
        barra = st.progress(0.0, "Calculando…")
        try:
            filas = calcular_lote(base, pilares, True if todas else None, procesos=procesos_disponibles(),
                                  progreso=lambda i, n: barra.progress(i / n, f"{i} de {n} zapatas"))
        except ValueError as err:
            st.error(_error(err))
            return
        finally:
            barra.empty()
        ss["lote_res"] = (datos, filas, tabla_lote(filas))
        ss.pop("lote_pdf", None)
    if "lote_res" not in ss:
        return
    calculados, filas, tabla = ss["lote_res"]
    if calculados != datos:
        st.info("Has cambiado los datos: vuelve a calcular.")
        return
    estados = [x["Estado"] for x in tabla]
    st.markdown(" · ".join(f"**{estados.count(e)}** {e}" for e in ("CUMPLE", "NO CUMPLE", "INCOMPLETO", "ERROR") if e in estados))
    st.dataframe(pd.DataFrame(tabla), hide_index=True, width="stretch")
    st.download_button("Descargar resultados (CSV)", tabla_a_csv(tabla), "zapatas.csv", "text/csv")
    # Con muchas acciones, la memoria tarda más de un segundo por zapata: solo se escribe si se pide.
    if "lote_pdf" not in ss and st.button("Preparar memoria de todas (PDF)"):
        with st.spinner("Escribiendo la memoria…"):
            ss["lote_pdf"] = memoria_pdf([x.resultado for x in filas if x.resultado], resumen=tabla)
        st.rerun()
    if "lote_pdf" in ss:
        st.download_button("Descargar memoria de todas (PDF)", ss["lote_pdf"], "zapatas.pdf", "application/pdf")
    buenas = {x.pilar: x.resultado for x in filas if x.resultado}
    if buenas:
        _mostrar(buenas[st.selectbox("Ver el detalle de", list(buenas), key=f"lote_detalle{ss['lote_version']}")])


def pagina() -> None:
    st.header("Zapata aislada")
    f = st.file_uploader("Abrir proyecto (JSON)", type="json")
    if f is not None and st.session_state.get("zapata_fichero") != f.file_id:
        try:
            base = leer_proyecto(f.getvalue())
            st.session_state["zapata_base"] = base
            st.session_state["zapata_norma"] = getattr(base, "norma", "EC")
            st.session_state["zapata_version"] = st.session_state.get("zapata_version", 0) + 1
        except ValidationError as err:
            st.error(_error(err))
        st.session_state["zapata_fichero"] = f.file_id
    st.session_state.setdefault("zapata_base", _ejemplo())
    norma = st.radio("Norma", ["EC", "NSR-10"], horizontal=True, key="zapata_norma",
                     format_func={"EC": "Eurocódigo y CTE (España)", "NSR-10": "NSR-10 (Colombia)"}.get)
    if norma != getattr(st.session_state["zapata_base"], "norma", "EC"):            # al cambiar de norma se empieza de nuevo: las cargas no son las mismas
        st.session_state["zapata_base"] = _ejemplo() if norma == "EC" else _ejemplo_nsr10()
        st.session_state["zapata_version"] = st.session_state.get("zapata_version", 0) + 1
    st.caption("EN 1997-1 DA-2 con Anejo Nacional español y EN 1992-1-1. Situación persistente y, si das sus esfuerzos, sísmica." if norma == "EC" else
               "Títulos B, C y H, con las combinaciones del Decreto 092 de 2011. Al cambiar de norma se abre el ejemplo de la otra: los datos no se traducen.")
    una, lote = st.tabs(["Una zapata", "Cuadro de zapatas"])
    st.session_state.pop("zapata_actual", None)
    with una:
        _una(st.session_state["zapata_base"], st.session_state.get("zapata_version", 0))
    with lote:
        _lote()
