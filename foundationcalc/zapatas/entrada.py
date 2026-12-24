"""Lectura de proyectos JSON y tablas CSV (una fila por pilar y acción) y cálculo por lotes."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Union

from pydantic import ValidationError

from .calculo import comprobar, dimensionar
from .modelo import Accion, CombinacionDirecta, Resultado, Zapata

COLUMNAS = ("pilar", "nombre", "tipo", "categoria", "origen", "grupo", "N", "Mx", "My", "Vx", "Vy")
OPCIONALES = ("pilar_x", "pilar_y")
_TIPOS_COMB = {"elu": "ELU", "equ": "EQU", "els-car": "ELS-car", "els-cp": "ELS-cp"}

PLANTILLA_CSV = """pilar;nombre;tipo;categoria;grupo;N;Mx;My;Vx;Vy;pilar_x;pilar_y
P1;G;G;;;700;0;30;15;0;0,40;0,40
P1;Q;Q;residencial;;300;0;15;8;0;0,40;0,40
P1;V+x;Q;viento;viento;0;0;90;40;0;0,40;0,40
P1;V-x;Q;viento;viento;0;0;-90;-40;0;0,40;0,40
P2;G;G;;;1150;0;0;0;0;0,50;0,40
P2;Q;Q;residencial;;480;0;0;0;0;0,50;0,40
"""


def _numero(texto: Optional[str], donde: str) -> float:
    t = (texto or "").strip().replace(" ", "")
    if not t:
        return 0.0
    if "," in t and "." in t:
        raise ValueError(f"{donde}: «{t}» es ambiguo; quita el separador de miles")
    try:
        return float(t.replace(",", "."))
    except ValueError:
        raise ValueError(f"{donde}: «{t}» no es un número") from None


def leer_csv(texto: str) -> dict[str, dict]:
    """Agrupa las filas por pilar: {pilar: {"acciones" | "combinaciones": [...], "pilar_x": ..., "pilar_y": ...}}.

    Admite «;» con coma decimal (Excel en español), «,» con punto decimal y tabulador.
    """
    texto = texto.lstrip("\ufeff")
    cab = texto.splitlines()[0] if texto.strip() else ""
    sep = max(";\t,", key=cab.count)
    lector = csv.DictReader(io.StringIO(texto), delimiter=sep)
    campos = [(c or "").strip() for c in (lector.fieldnames or [])]
    lector.fieldnames = campos
    faltan = [c for c in ("pilar", "nombre", "tipo", "N") if c not in campos]
    if faltan:
        raise ValueError(f"faltan columnas en el CSV: {', '.join(faltan)}")
    sobran = [c for c in campos if c and c not in COLUMNAS + OPCIONALES]
    if sobran:
        raise ValueError(f"columnas no reconocidas en el CSV: {', '.join(sobran)}")
    out: dict[str, dict] = {}
    for i, f in enumerate(lector, start=2):
        if not any((v or "").strip() for v in f.values() if isinstance(v, str)):
            continue
        if None in f:
            raise ValueError(f"fila {i}: hay más valores que columnas (¿coma decimal con separador «,»?)")
        pilar, tipo = (f["pilar"] or "").strip(), (f["tipo"] or "").strip()
        if not pilar:
            raise ValueError(f"fila {i}: falta el nombre del pilar")
        p = out.setdefault(pilar, {"acciones": [], "combinaciones": []})
        v = {k: _numero(f.get(k), f"fila {i}, columna {k}") for k in ("N", "Mx", "My", "Vx", "Vy")}
        nombre = (f["nombre"] or "").strip() or f"fila {i}"
        try:
            if tipo.lower() in _TIPOS_COMB:
                p["combinaciones"].append(CombinacionDirecta(nombre=nombre, tipo=_TIPOS_COMB[tipo.lower()], **v))
            elif tipo.upper() in ("G", "Q"):
                p["acciones"].append(Accion(nombre=nombre, tipo=tipo.upper(), categoria=(f.get("categoria") or "").strip() or None,
                                            origen=(f.get("origen") or "").strip() or None,
                                            grupo=(f.get("grupo") or "").strip() or None, **v))
            else:
                raise ValueError(f"tipo «{tipo}» no válido: usa G, Q, ELU, EQU, ELS-car o ELS-cp. El sismo no entra aquí; "
                                 "usa analysis.seismic_footing")
        except ValidationError as err:
            raise ValueError(f"fila {i}: {err.errors()[0]['msg']}") from None
        except ValueError as err:
            raise ValueError(f"fila {i}: {err}") from None
        for k in OPCIONALES:
            if (f.get(k) or "").strip():
                nuevo = _numero(f[k], f"fila {i}, columna {k}")
                if p.setdefault(k, nuevo) != nuevo:
                    raise ValueError(f"fila {i}: {k} distinto del dado antes para «{pilar}»")
    if not out:
        raise ValueError("el CSV no tiene filas")
    return out


@dataclass
class FilaLote:
    pilar: str
    resultado: Optional[Resultado] = None
    error: str = ""


def calcular_lote(base: Zapata, csv_texto: str, dimensiona: bool = True, **opciones) -> list[FilaLote]:
    """Aplica a cada pilar del CSV el terreno, los materiales y los coeficientes de ``base``.

    Un pilar con error no detiene a los demás: queda en la lista con su motivo.
    """
    filas = []
    for pilar, datos in leer_csv(csv_texto).items():
        try:
            campos = base.model_dump(exclude={"acciones", "combinaciones", "nombre"}) | datos | {"nombre": pilar}
            campos["Lx"], campos["Ly"] = max(campos["Lx"], campos["pilar_x"] + 0.1), max(campos["Ly"], campos["pilar_y"] + 0.1)
            z = Zapata.model_validate({k: ([x.model_dump() for x in v] if k in ("acciones", "combinaciones") else v)
                                       for k, v in campos.items()})
            filas.append(FilaLote(pilar, dimensionar(z, **opciones) if dimensiona else comprobar(z)))
        except ValidationError as err:
            filas.append(FilaLote(pilar, error=err.errors()[0]["msg"].removeprefix("Value error, ")))
        except ValueError as err:
            filas.append(FilaLote(pilar, error=str(err)))
    return filas


def tabla_lote(filas: Iterable[FilaLote]) -> list[dict]:
    out = []
    for f in filas:
        if f.resultado is None:
            out.append({"Pilar": f.pilar, "Estado": "ERROR", "Observaciones": f.error})
            continue
        r, z = f.resultado, f.resultado.zapata
        inf = {a.direccion: a.texto for a in r.armados if a.cara == "inferior"}
        sup = [f"superior {a.direccion}: {a.texto}" for a in r.armados if a.cara == "superior"]
        sin = [c.nombre for c in r.comprobaciones if c.estado.value == "NO COMPROBADO"]
        c = r.critica
        out.append({
            "Pilar": f.pilar, "Estado": r.estado, "Lx (m)": z.Lx, "Ly (m)": z.Ly, "h (m)": z.h,
            "Armado X": inf.get("X", ""), "Armado Y": inf.get("Y", ""),
            "Aprov. máx.": round(c.aprovechamiento, 2) if c else None, "Crítica": c.nombre if c else "",
            "Hormigón (m³)": round(z.Lx * z.Ly * z.h, 2),
            "Observaciones": "; ".join(sup + (["sin comprobar: " + ", ".join(sin)] if sin else [])),
        })
    return out


def tabla_a_csv(tabla: list[dict]) -> str:
    """CSV con «;» y coma decimal, listo para Excel en español."""
    cols = list(dict.fromkeys(k for f in tabla for k in f))
    s = io.StringIO()
    w = csv.writer(s, delimiter=";", lineterminator="\n")
    w.writerow(cols)
    for f in tabla:
        w.writerow([str(v).replace(".", ",") if isinstance(v, float) else ("" if v is None else v) for v in (f.get(c) for c in cols)])
    return "\ufeff" + s.getvalue()


def cargar(ruta: Union[str, Path]) -> Zapata:
    return Zapata.model_validate_json(Path(ruta).read_text(encoding="utf-8"))


def guardar(z: Zapata, ruta: Union[str, Path]) -> None:
    Path(ruta).write_text(z.model_dump_json(indent=2, exclude_none=True), encoding="utf-8")
