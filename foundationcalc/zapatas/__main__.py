"""Línea de órdenes: ``foundationcalc-zapatas proyecto.json [--csv pilares.csv] [--pdf memoria.pdf]``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from .calculo import comprobar, dimensionar
from .entrada import PLANTILLA_CSV, PLANTILLA_CSV_NSR10, FilaLote, calcular_lote, cargar, guardar, leer_texto, procesos_disponibles, tabla_a_csv, tabla_lote
from .memoria import memoria_pdf
from .modelo import Accion, Estrato, Zapata
from .modelo_nsr10 import AccionNSR10, ZapataNSR10


def _ejemplo() -> Zapata:
    return Zapata(
        nombre="P1", Lx=2.0, Ly=2.0, h=0.5, D=1.5, pilar_x=0.4, pilar_y=0.4,
        estratos=[Estrato(nombre="Arena media", espesor=10, gamma=19, gamma_sat=20, phi=32, E=40)],
        acciones=[Accion(nombre="G", tipo="G", N=700, My=30, Vx=15),
                  Accion(nombre="Q", tipo="Q", categoria="residencial", N=300, My=15, Vx=8)])


def _ejemplo_nsr10() -> ZapataNSR10:
    return ZapataNSR10(
        nombre="P1", Lx=2.2, Ly=2.2, h=0.5, D=1.5, pilar_x=0.4, pilar_y=0.4, disipacion="DMO",
        estratos=[Estrato(nombre="Arena media", espesor=10, gamma=18, gamma_sat=20, phi=32, E=40)],
        acciones=[AccionNSR10(nombre="D", tipo="D", N=450, My=15, Vx=8), AccionNSR10(nombre="L", tipo="L", N=200, My=8, Vx=4),
                  AccionNSR10(nombre="W+x", tipo="W", grupo="viento", servicio=0.64, My=40, Vx=18),
                  AccionNSR10(nombre="W-x", tipo="W", grupo="viento", servicio=0.64, My=-40, Vx=-18),
                  AccionNSR10(nombre="Ex", tipo="E", direccion="x", N=20, My=60, Vx=25),
                  AccionNSR10(nombre="Ey", tipo="E", direccion="y", N=20, Mx=60, Vy=25)])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="foundationcalc-zapatas", description="Zapatas aisladas según Eurocódigo y CTE (España) o NSR-10 (Colombia); la norma va en el JSON")
    ap.add_argument("proyecto", help="JSON con terreno, materiales y acciones")
    ap.add_argument("--csv", help="tabla con las acciones de varios pilares y, si se quiere, las medidas y el armado de sus zapatas. "
                                   "Las que traen Lx, Ly y h se comprueban y las demás se dimensionan")
    modo = ap.add_mutually_exclusive_group()
    modo.add_argument("--solo-comprobar", action="store_true", help="no dimensiona ninguna: donde la tabla no da medidas, usa las del JSON")
    modo.add_argument("--dimensionar", action="store_true", help="dimensiona todas, aunque la tabla dé medidas")
    ap.add_argument("--pdf", help="escribe la memoria")
    ap.add_argument("--salida", help="escribe la tabla resumen en CSV")
    ap.add_argument("--plantilla", action="store_true", help="crea el JSON (y el CSV, con --csv) de ejemplo y termina")
    ap.add_argument("--norma", choices=["EC", "NSR-10"], default="EC", help="norma de los ficheros que crea --plantilla")
    a = ap.parse_args(argv)
    try:
        if a.plantilla:
            rutas = [Path(p) for p in (a.proyecto, a.csv) if p]
            existe = [str(p) for p in rutas if p.exists()]
            if existe:
                raise ValueError(f"ya existe {', '.join(existe)}; no se sobrescribe")
            nsr = a.norma == "NSR-10"
            guardar(_ejemplo_nsr10() if nsr else _ejemplo(), a.proyecto)
            if a.csv:
                Path(a.csv).write_text(PLANTILLA_CSV_NSR10 if nsr else PLANTILLA_CSV, encoding="utf-8-sig")
            return 0
        z = cargar(a.proyecto)
        if a.csv:
            filas = calcular_lote(z, leer_texto(Path(a.csv).read_bytes()), False if a.solo_comprobar else True if a.dimensionar else None,
                                  procesos=procesos_disponibles())
        else:
            filas = [FilaLote(z.nombre, comprobar(z) if a.solo_comprobar else dimensionar(z), comprobada=a.solo_comprobar)]
        tabla = tabla_lote(filas)
        for f in tabla:
            print(" | ".join(f"{k}: {v}" for k, v in f.items() if v not in ("", None) and k != "Avisos"))
        if any(f.get("Avisos") for f in tabla):
            print("Hay avisos: están en la memoria (--pdf) y en la tabla (--salida).")
        if a.salida:
            Path(a.salida).write_text(tabla_a_csv(tabla), encoding="utf-8")
        buenas = [f.resultado for f in filas if f.resultado]
        if a.pdf:
            Path(a.pdf).write_bytes(memoria_pdf(buenas, proyecto=Path(a.proyecto).stem, resumen=tabla if a.csv else None))
    except (OSError, ValueError, ValidationError) as err:
        print(f"Error: {err}", file=sys.stderr)
        return 2
    return 0 if all(f["Estado"] == "CUMPLE" for f in tabla) else 1


if __name__ == "__main__":
    sys.exit(main())
