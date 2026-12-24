"""Página web de la viga centradora: zapata de medianería, zapata interior y viga."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from foundationcalc.dashboard.zapata_page import _COLS_ACC, _COLS_EST, _ESFUERZOS, _error, _filas, tabla_comprobaciones
from foundationcalc.zapatas import PSI, Accion, Centradora, Estrato, Zapata, memoria_centradora_pdf
from foundationcalc.zapatas import centradora as calc


def _ejemplo() -> Centradora:
    t = [Estrato(espesor=30, gamma=19, phi=34, E=40)]

    def cargas(g, q):
        return [Accion(nombre="G", tipo="G", N=g), Accion(nombre="Q", tipo="Q", categoria="residencial", N=q)]

    m = Zapata(nombre="Medianería", Lx=1.8, Ly=2.6, h=0.6, D=1.2, pilar_x=0.3, pilar_y=0.4, exc_x=-0.75, estratos=t, acciones=cargas(500, 200))
    i = Zapata(nombre="Interior", Lx=2.4, Ly=2.4, h=0.6, D=1.2, pilar_x=0.4, pilar_y=0.4, estratos=t, acciones=cargas(900, 400))
    return Centradora(medianera=m, interior=i, L=5.0, b=0.5, h=0.8)


def _datos(base: Centradora, v: int) -> dict:
    def num(sitio, etiqueta, valor, paso=0.05, clave="", **kw):
        return sitio.number_input(etiqueta, value=None if valor is None else float(valor), step=paso, min_value=0.0, key=f"vc{clave}{etiqueta}{v}", **kw)

    m = base.medianera
    c = st.columns(4)
    d: dict = {"nombre": c[0].text_input("Nombre", base.nombre, key=f"vcnombre{v}"), "eje": base.eje,
               "L": num(c[1], "Distancia entre ejes de pilares (m)", base.L, 0.1),
               "b": num(c[2], "Viga, ancho (m)", base.b), "h": num(c[3], "Viga, canto (m)", base.h)}
    x, y = ("x", "y") if base.eje == "x" else ("y", "x")
    st.caption(f"La viga va según {x.upper()}. El pilar de medianería está en el lado {'-' if base.sentido > 0 else '+'}{x.upper()} de su zapata.")
    comun = {}
    c = st.columns(4)
    comun["D"] = num(c[0], "Profundidad de apoyo D (m)", m.D, 0.1)
    comun["nivel_freatico"] = num(c[1], "Nivel freático (m, vacío si no hay)", m.nivel_freatico, 0.1)
    comun["fck"] = num(c[2], "fck (MPa)", m.fck, 5.0)
    comun["fyk"] = num(c[3], "fyk (MPa)", m.fyk, 100.0)
    c = st.columns(4)
    comun["recubrimiento"] = num(c[0], "Recubrimiento de las zapatas (mm)", m.recubrimiento, 5.0)
    d["recubrimiento"] = num(c[1], "Recubrimiento de la viga (mm)", base.recubrimiento, 5.0)
    d["cot_theta"] = num(c[2], "cot θ de las bielas", base.cot_theta, 0.1, help="Entre 1 y 2,5")
    comun["wk_max"] = c[3].selectbox("Fisura wk (mm)", [0.1, 0.2, 0.3, 0.4], [0.1, 0.2, 0.3, 0.4].index(m.wk_max), key=f"vcwk{v}")

    for clave, titulo in (("medianera", "Zapata y pilar de medianería"), ("interior", "Zapata y pilar interior")):
        z = getattr(base, clave)
        st.markdown(f"**{titulo}** (kN, kN·m; N positivo comprime)")
        c = st.columns(6)
        f = {f"L{x}": num(c[0], "Lado según la viga (m)", getattr(z, f"L{x}"), 0.1, clave), f"L{y}": num(c[1], "Lado perpendicular (m)", getattr(z, f"L{y}"), 0.1, clave),
             "h": num(c[2], "Canto (m)", z.h, clave=clave), f"pilar_{x}": num(c[3], "Pilar según la viga (m)", getattr(z, f"pilar_{x}"), clave=clave),
             f"pilar_{y}": num(c[4], "Pilar perpendicular (m)", getattr(z, f"pilar_{y}"), clave=clave)}
        if clave == "medianera":
            borde = num(c[5], "Del borde a la cara del pilar (m)", max(round(base.lado(z) / 2 - base.e - base.pilar(z) / 2, 3), 0.0), clave=clave)
            f[f"exc_{x}"] = -base.sentido * ((f[f"L{x}"] or 0) / 2 - (borde or 0) - (f[f"pilar_{x}"] or 0) / 2)
        acc = pd.DataFrame([a.model_dump(include=set(_COLS_ACC)) for a in z.acciones], columns=_COLS_ACC)
        acc = acc.astype({k: float for k in _ESFUERZOS} | {k: object for k in _COLS_ACC[:5]})
        filas = _filas(st.data_editor(acc, num_rows="dynamic", width="stretch", key=f"vcacc{clave}{v}", column_config={
            "tipo": st.column_config.SelectboxColumn(options=["G", "Q"], required=True),
            "categoria": st.column_config.SelectboxColumn("categoría (ψ)", options=list(PSI))}))
        psi = {a.nombre: a.psi for a in z.acciones if a.psi is not None}
        f["acciones"] = [{**a, "psi": psi[a["nombre"]]} if a.get("nombre") in psi else a for a in filas]
        d[clave] = {**z.model_dump(), **f, "combinaciones": []}
    st.caption("Cada acción lleva el mismo nombre en los dos pilares: así se combinan a la vez.")
    st.markdown("**Terreno**, de arriba abajo (kN/m³, grados, kPa; E en MPa)")
    est = pd.DataFrame([e.model_dump() for e in m.estratos], columns=_COLS_EST).astype({k: float for k in _COLS_EST[1:]})
    comun["estratos"] = _filas(st.data_editor(est, num_rows="dynamic", width="stretch", key=f"vcest{v}"))
    for clave in ("medianera", "interior"):
        d[clave].update(comun)
    for k in ("superior", "inferior", "cercos"):
        a = getattr(base, k)
        d[k] = a.model_dump() if a else None
    return d


def _mostrar(r) -> None:
    c = r.datos
    {"CUMPLE": st.success, "NO CUMPLE": st.error, "INCOMPLETO": st.warning}[r.estado](
        f"**{r.estado}** · viga {c.b:g} × {c.h:g} m: {r.superior.texto} arriba, {r.inferior.texto} abajo, {r.cercos.texto} · "
        + " · ".join(f"{z.nombre} {z.Lx:g} × {z.Ly:g} × {z.h:g} m" for z in (c.medianera, c.interior)))
    st.markdown("**Viga**")
    tabla_comprobaciones(r.comprobaciones)
    a, b = st.columns(2)
    a.caption("Momento ELU (kN·m), positivo si tracciona abajo")
    a.line_chart(pd.DataFrame({"mínimo": r.M[0], "máximo": r.M[1]}, index=r.s))
    b.caption("Cortante ELU (kN)")
    b.line_chart(pd.DataFrame({"mínimo": r.V[0], "máximo": r.V[1]}, index=r.s))
    for t, z in (("Zapata de medianería", r.medianera), ("Zapata interior", r.interior)):
        st.markdown(f"**{t}**: " + ", ".join(f"{x.direccion} {x.cara} {x.texto}" for x in z.armados))
        tabla_comprobaciones(z.comprobaciones)
    for aviso in dict.fromkeys(r.avisos + r.medianera.avisos + r.interior.avisos):
        st.warning(aviso)


def pagina() -> None:
    st.header("Viga centradora")
    st.caption("Zapata de medianería unida a una interior. EN 1997-1 DA-2 con Anejo Nacional español y EN 1992-1-1. Sin sismo.")
    f = st.file_uploader("Abrir proyecto (JSON)", type="json", key="vc_abrir")
    if f is not None and st.session_state.get("vc_fichero") != f.file_id:
        try:
            st.session_state["vc_base"] = Centradora.model_validate_json(f.getvalue())
            st.session_state["vc_version"] = st.session_state.get("vc_version", 0) + 1
        except ValidationError as err:
            st.error(_error(err))
        st.session_state["vc_fichero"] = f.file_id
    base = st.session_state.setdefault("vc_base", _ejemplo())
    d = _datos(base, st.session_state.get("vc_version", 0))
    c = st.columns([1, 1, 3])
    dim = c[0].button("Dimensionar", type="primary", width="stretch", help="Parte de estas medidas y agranda lo que no cumple")
    com = c[1].button("Comprobar", width="stretch")
    try:
        x = Centradora.model_validate(d)
    except ValidationError as err:
        st.error(_error(err))
        return
    if dim or com:
        st.session_state.pop("vc_res", None)
        try:
            st.session_state["vc_res"] = (x, calc.dimensionar(x) if dim else calc.comprobar(x))
        except ValueError as err:
            st.error(_error(err))
    guardado = st.session_state.get("vc_res")
    if guardado and guardado[0] == x:
        r = guardado[1]
        _mostrar(r)
        st.download_button("Descargar memoria (PDF)", memoria_centradora_pdf(r), f"{x.nombre}.pdf", "application/pdf")
        st.download_button("Guardar esta solución (JSON)", r.datos.model_dump_json(indent=2, exclude_none=True), f"{x.nombre}.json", "application/json")
    elif guardado:
        st.info("Has cambiado los datos: vuelve a calcular.")
