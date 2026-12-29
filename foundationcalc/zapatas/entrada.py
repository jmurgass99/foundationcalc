"""Lectura de proyectos JSON y tablas CSV (pilares, zapatas y acciones) y cálculo por lotes."""

from __future__ import annotations

import csv
import io
import json
import multiprocessing
import os
import re
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Optional, Union

from pydantic import ValidationError

from .calculo import comprobar, dimensionar
from .modelo import Accion, Armado, CombinacionDirecta, Comprobacion, Estado, Resultado, Zapata
from .modelo_nsr10 import BARRAS, AccionNSR10, CombinacionNSR10, ZapataNSR10, numero_barra

COLUMNAS = ("pilar", "nombre", "tipo", "categoria", "origen", "grupo", "N", "Mx", "My", "Vx", "Vy")
COLUMNAS_NSR10 = ("pilar", "nombre", "tipo", "grupo", "direccion", "servicio", "factor_D", "sismo", "N", "Mx", "My", "Vx", "Vy")
MEDIDAS = ("Lx", "Ly", "h")
GEOMETRIA = ("pilar_x", "pilar_y", *MEDIDAS, "D", "exc_x", "exc_y")
ARMADOS = ("armado_x", "armado_y", "armado_sup_x", "armado_sup_y")
PENDIENTE = "pendiente"           # dato que falta: con texto, el resultado no puede ser CUMPLE
OPCIONALES = GEOMETRIA + ARMADOS + (PENDIENTE,)
_ESFUERZOS = ("N", "Mx", "My", "Vx", "Vy")
_TIPOS_COMB = {"elu": "ELU", "equ": "EQU", "els-car": "ELS-car", "els-cp": "ELS-cp"}

# P1 trae sus medidas y se comprueba; P2 no, y se dimensiona.
PLANTILLA_CSV = """pilar;nombre;tipo;categoria;grupo;N;Mx;My;Vx;Vy;pilar_x;pilar_y;Lx;Ly;h;D;armado_x;armado_y
P1;;;;;;;;;;0,40;0,40;2,20;2,20;0,55;1,50;Ø16 c/175 mm;Ø16 c/175 mm
P1;G;G;;;700;0;30;15;0;;;;;;;;
P1;Q;Q;residencial;;300;0;15;8;0;;;;;;;;
P1;V+x;Q;viento;viento;0;0;90;40;0;;;;;;;;
P1;V-x;Q;viento;viento;0;0;-90;-40;0;;;;;;;;
P2;;;;;;;;;;0,50;0,40;;;;;;
P2;G;G;;;1150;0;0;0;0;;;;;;;;
P2;Q;Q;residencial;;480;0;0;0;0;;;;;;;;
"""

# Mismas reglas. servicio: viento de B.2.3 entre viento de B.2.4; dirección, solo en sismo.
PLANTILLA_CSV_NSR10 = """pilar;nombre;tipo;grupo;direccion;servicio;N;Mx;My;Vx;Vy;pilar_x;pilar_y;Lx;Ly;h;D;armado_x;armado_y
P1;;;;;;;;;;;0,40;0,40;2,20;2,20;0,50;1,50;No. 5 c/175 mm;No. 5 c/175 mm
P1;D;D;;;;450;0;15;8;0;;;;;;;;
P1;L;L;;;;200;0;8;4;0;;;;;;;;
P1;W+x;W;viento;;0,64;0;0;40;18;0;;;;;;;;
P1;W-x;W;viento;;0,64;0;0;-40;-18;0;;;;;;;;
P1;Ex;E;;x;;20;0;60;25;0;;;;;;;;
P1;Ey;E;;y;;20;60;0;0;25;;;;;;;;
P2;;;;;;;;;;;0,50;0,40;;;;;;
P2;D;D;;;;700;0;0;0;0;;;;;;;;
P2;L;L;;;;300;0;0;0;0;;;;;;;;
P2;Ex;E;;x;;0;0;50;20;0;;;;;;;;
P2;Ey;E;;y;;0;50;0;0;20;;;;;;;;
"""

DIAMETROS = (6, 8, 10, 12, 14, 16, 20, 25, 32, 40)
_ARMADO = re.compile(r"(?:(?P<n>\d+)?\s*[ØøφϕΦ∅⌀])?\s*(?P<phi>\d+)\s*(?:mm)?\s*(?:c\s*/|@)\s*(?P<s>\d+(?:[.,]\d+)?)\s*(?P<u>mm|cm|m)?"
                     r"(?:\s+con patilla)?", re.IGNORECASE)
# Barras en octavos de pulgada: «12 No. 4 c/190 mm», «#5@20»
_BARRA = re.compile(r"(?P<n>\d+)?\s*(?:No\.?|N[°º.]|#)\s*(?P<phi>\d+)\s*(?:c\s*/|@)\s*(?P<s>\d+(?:[.,]\d+)?)\s*(?P<u>mm|cm|m)?(?:\s+con gancho)?", re.IGNORECASE)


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


def leer_armado(texto: str) -> Armado:
    """«Ø16 c/200 mm», «Ø16c/20» o «7Ø16 c/25 cm».

    Sin unidad, una separación menor que 50 son centímetros y el resto milímetros: ni 5 cm o menos ni 50 cm o más se arman en una zapata.
    """
    m = _ARMADO.fullmatch(texto.strip())
    barra = None if m else _BARRA.fullmatch(texto.strip())
    m = m or barra
    if not m:
        raise ValueError(f"armado «{texto.strip()}» no reconocido: escríbelo como Ø16 c/200 mm, 7Ø16 c/20 cm o No. 4 c/20 cm, con una sola capa")
    phi, s, u = int(m["phi"]), float(m["s"].replace(",", ".")), (m["u"] or "").lower()
    if barra:
        if phi not in BARRAS:
            raise ValueError(f"armado «{texto.strip()}»: la barra No. {phi} no está en la tabla ({min(BARRAS)} a {max(BARRAS)})")
        phi = BARRAS[phi][0]
    elif phi not in DIAMETROS:
        raise ValueError(f"armado «{texto.strip()}»: Ø{phi} no es un diámetro comercial")
    s *= {"mm": 1, "cm": 10, "m": 1000}[u or ("cm" if s < 50 else "mm")]
    if not 50 <= s <= 500:
        raise ValueError(f"armado «{texto.strip()}»: una separación de {s:g} mm no es creíble; revisa la unidad")
    return Armado(diametro=phi, separacion=round(s, 6), n=int(m["n"]) if m["n"] else None)


def texto_armado(a: Optional[Armado]) -> str:
    """Inversa de ``leer_armado``."""
    if a is None:
        return ""
    if a.diametro not in DIAMETROS and (num := numero_barra(a.diametro)):
        return f"{a.n or ''} No. {num} c/".lstrip() + f"{a.separacion:g} mm".replace(".", ",")
    return f"{a.n or ''}Ø{a.diametro:g} c/{a.separacion:g} mm".replace(".", ",")


def leer_texto(crudo: bytes) -> str:
    """Texto de un CSV guardado por Excel: UTF-8, UTF-16 o la codificación de Windows en español."""
    if crudo[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return crudo.decode("utf-16")
    try:
        return crudo.decode("utf-8-sig")
    except UnicodeDecodeError:
        return crudo.decode("cp1252")


def _fila_ec(f: dict, i: int, nombre: str, tipo: str, v: dict):
    if tipo.lower() in _TIPOS_COMB:
        return CombinacionDirecta(nombre=nombre, tipo=_TIPOS_COMB[tipo.lower()], **v)
    if tipo.upper() in ("G", "Q"):
        return Accion(nombre=nombre, tipo=tipo.upper(), categoria=(f.get("categoria") or "").strip() or None,
                      origen=(f.get("origen") or "").strip() or None, grupo=(f.get("grupo") or "").strip() or None, **v)
    raise ValueError(f"tipo «{tipo}» no válido: usa G, Q, ELU, EQU, ELS-car o ELS-cp. El sismo no entra aquí; "
                     "usa analysis.seismic_footing")


def _fila_nsr10(f: dict, i: int, nombre: str, tipo: str, v: dict):
    dato = {k: (f.get(k) or "").strip() for k in ("grupo", "direccion", "servicio", "factor_D", "sismo")}
    tipos = {t.lower(): t for t in ("D", "L", "Lr", "Gr", "Le", "W", "E")}
    if tipo.lower() in ("resistencia", "servicio"):
        if not dato["factor_D"] or dato["sismo"].lower() not in ("si", "sí", "no"):
            raise ValueError("una combinación necesita factor_D (el de la carga muerta) y sismo (sí o no)")
        return CombinacionNSR10(nombre=nombre, tipo=tipo.lower(), factor_D=_numero(dato["factor_D"], "columna factor_D"), sismo=dato["sismo"].lower() != "no", **v)
    if tipo.lower() in tipos:
        return AccionNSR10(nombre=nombre, tipo=tipos[tipo.lower()], grupo=dato["grupo"] or None, direccion=dato["direccion"].lower() or None,
                           servicio=_numero(dato["servicio"], "columna servicio") if dato["servicio"] else None, **v)
    raise ValueError(f"tipo «{tipo}» no válido con la NSR-10: usa D, L, Lr, Gr (granizo), Le, W, E, resistencia o servicio")


def leer_csv(texto: str, norma: str = "EC", solo_medidas: bool = False) -> dict[str, dict]:
    """Agrupa las filas por pilar: {pilar: {"acciones": [...], "combinaciones": [...], "pilar_x": ..., "Lx": ..., "armado_x": ...}}.

    Admite «;» con coma decimal (Excel en español), «,» con punto decimal y tabulador. Los datos de la zapata (``OPCIONALES``) van
    en cualquier fila de su pilar, o en una propia sin acción; si se repiten, tienen que coincidir. ``norma``: «EC» o «NSR-10», que
    cambia las columnas (``COLUMNAS`` o ``COLUMNAS_NSR10``) y los tipos de acción. ``solo_medidas``: basta la columna pilar, para las
    tablas sin acciones. En ``pendiente`` se escribe lo que falta por saber de esa zapata: mientras tenga texto, no puede dar CUMPLE.
    """
    texto = texto.lstrip("\ufeff")
    cab = texto.splitlines()[0] if texto.strip() else ""
    sep = max(";\t,", key=cab.count)
    lector = csv.DictReader(io.StringIO(texto), delimiter=sep)
    campos = [(c or "").strip() for c in (lector.fieldnames or [])]
    lector.fieldnames = campos
    faltan = [c for c in (("pilar",) if solo_medidas else ("pilar", "nombre", "tipo", "N")) if c not in campos]
    if faltan:
        raise ValueError(f"faltan columnas en el CSV: {', '.join(faltan)}")
    columnas, fila = (COLUMNAS_NSR10, _fila_nsr10) if norma == "NSR-10" else (COLUMNAS, _fila_ec)
    sobran = [c for c in campos if c and c not in columnas + OPCIONALES]
    if sobran:
        raise ValueError(f"columnas no reconocidas en el CSV: {', '.join(sobran)}")
    out: dict[str, dict] = {}
    for i, f in enumerate(lector, start=2):
        if not any((v or "").strip() for v in f.values() if isinstance(v, str)):
            continue
        if None in f:
            raise ValueError(f"fila {i}: hay más valores que columnas (¿coma decimal con separador «,»?)")
        pilar, tipo = (f["pilar"] or "").strip(), (f.get("tipo") or "").strip()
        if not pilar:
            raise ValueError(f"fila {i}: falta el nombre del pilar")
        p = out.setdefault(pilar, {"acciones": [], "combinaciones": []})
        for k in OPCIONALES:
            if (f.get(k) or "").strip():
                try:
                    nuevo = leer_armado(f[k]) if k in ARMADOS else f[k].strip() if k == PENDIENTE else _numero(f[k], f"columna {k}")
                except ValueError as err:
                    raise ValueError(f"fila {i}: {err}") from None
                if p.setdefault(k, nuevo) != nuevo:
                    raise ValueError(f"fila {i}: {k} distinto del dado antes para «{pilar}»")
        if any((f.get(k) or "").strip() for k in OPCIONALES) and not any((f.get(k) or "").strip() for k in columnas[1:]):
            continue                                        # fila con solo los datos de la zapata
        v = {k: _numero(f.get(k), f"fila {i}, columna {k}") for k in _ESFUERZOS}
        nombre = (f["nombre"] or "").strip() or f"fila {i}"
        try:
            a = fila(f, i, nombre, tipo, v)
            p["acciones" if isinstance(a, (Accion, AccionNSR10)) else "combinaciones"].append(a)
        except ValidationError as err:
            raise ValueError(f"fila {i}: {err.errors()[0]['msg']}") from None
        except ValueError as err:
            raise ValueError(f"fila {i}: {err}") from None
    if not out:
        raise ValueError("el CSV no tiene filas")
    return out


def pilares_a_csv(pilares: dict[str, dict]) -> str:
    """Inversa de ``leer_csv``: una fila con los datos de cada zapata y otra por acción, con «;» y coma decimal."""
    nsr = any(isinstance(a, (AccionNSR10, CombinacionNSR10)) for p in pilares.values() for a in [*p["acciones"], *p["combinaciones"]])
    columnas = COLUMNAS_NSR10 if nsr else COLUMNAS
    cols = [*columnas, *(k for k in OPCIONALES if any(k in p for p in pilares.values()))]
    num = lambda v: str(v).replace(".", ",")      # noqa: E731
    s = io.StringIO()
    w = csv.DictWriter(s, cols, restval="", delimiter=";", lineterminator="\n")
    w.writeheader()
    for nombre, p in pilares.items():
        datos = {k: texto_armado(p[k]) if k in ARMADOS else p[k] if k == PENDIENTE else num(p[k]) for k in OPCIONALES if k in p}
        if datos:
            w.writerow({"pilar": nombre} | datos)
        for a in [*p["acciones"], *p["combinaciones"]]:
            extra = {k: getattr(a, k, None) for k in columnas[3:-5]}
            w.writerow({"pilar": nombre, "nombre": a.nombre, "tipo": a.tipo}
                       | {k: "" if x is None else "sí" if x is True else "no" if x is False else x if isinstance(x, str) else num(x) for k, x in extra.items()}
                       | {k: num(getattr(a, k)) for k in _ESFUERZOS})
    return "\ufeff" + s.getvalue()


@dataclass
class FilaLote:
    pilar: str
    resultado: Optional[Resultado] = None
    error: str = ""
    comprobada: bool = False            # con medidas dadas; False = las ha elegido el programa
    notas: list[str] = field(default_factory=list)


def _preparar(base: Zapata | ZapataNSR10, pilar: str, datos: dict, dimensiona: Optional[bool]) -> tuple[Zapata, bool, list[str]]:
    """(zapata, se dimensiona, notas) de un pilar del lote."""
    dadas = [k for k in MEDIDAS if k in datos]
    if dadas and len(dadas) < len(MEDIDAS):
        raise ValueError(f"faltan {', '.join(k for k in MEDIDAS if k not in datos)}: da Lx, Ly y h para comprobar la zapata, o ninguna para dimensionarla")
    dim = not dadas if dimensiona is None else dimensiona
    campos = base.model_dump(exclude={"acciones", "combinaciones", "nombre"}) | {k: v for k, v in datos.items() if k != PENDIENTE} | {"nombre": pilar}
    if dim:                             # solo cuenta la proporción
        campos["Lx"], campos["Ly"] = max(campos["Lx"], campos["pilar_x"] + 0.1), max(campos["Ly"], campos["pilar_y"] + 0.1)
    z = type(base).model_validate({k: [x.model_dump() for x in v] if k in ("acciones", "combinaciones") else v.model_dump() if isinstance(v, Armado) else v
                               for k, v in campos.items()})
    return z, dim, [] if dim or dadas else ["medidas del proyecto, no de la tabla"]


def _calcular(z: Zapata | ZapataNSR10, dim: bool, opciones: dict) -> tuple[Optional[Resultado], str]:
    try:
        return (dimensionar(z, **opciones) if dim else comprobar(z)), ""
    except ValueError as err:
        return None, _motivo(err)


def _motivo(err: ValueError) -> str:
    return err.errors()[0]["msg"].removeprefix("Value error, ") if isinstance(err, ValidationError) else str(err)


def _en_paralelo(tareas: list[tuple], procesos: int, avance: Callable[[], None]) -> list[tuple[Optional[Resultado], str]]:
    # «spawn» en todos los sistemas: la página web tiene hilos, y copiar un proceso con hilos puede bloquearlo.
    with ProcessPoolExecutor(min(procesos, len(tareas)), mp_context=multiprocessing.get_context("spawn")) as ej:
        futuros = [ej.submit(_calcular, *t) for t in tareas]
        out = []
        for f in futuros:
            out.append(f.result())
            avance()
        return out


def procesos_disponibles() -> int:
    return max(1, min(os.cpu_count() or 1, 8))


def calcular_lote(base: Zapata | ZapataNSR10, tabla: Union[str, dict[str, dict]], dimensiona: Optional[bool] = None, procesos: int = 1,
                  progreso: Optional[Callable[[int, int], None]] = None, **opciones) -> list[FilaLote]:
    """Calcula cada pilar de ``tabla`` (texto CSV o lo que devuelve ``leer_csv``). Lo que la tabla no da sale de ``base``.

    ``dimensiona``: None, comprueba las zapatas que traen Lx, Ly y h y dimensiona las demás; True, dimensiona todas; False, comprueba
    todas, con las medidas de ``base`` si faltan. ``procesos`` > 1 reparte el cálculo a partir de 8 zapatas. ``progreso`` recibe
    (hechas, total). Un pilar con error no detiene a los demás: queda en la lista con su motivo.
    """
    if isinstance(base, Zapata) and base.sismo:
        raise ValueError("el lote no admite sismo: sus esfuerzos son de un solo pilar y se repetirían en todos. Quítalo del proyecto y comprueba "
                         "aparte cada zapata con sismo")
    filas, tareas, destino, pendientes = [], [], [], []
    for pilar, datos in (leer_csv(tabla, getattr(base, "norma", "EC")) if isinstance(tabla, str) else tabla).items():
        try:
            z, dim, notas = _preparar(base, pilar, datos, dimensiona)
        except ValueError as err:
            filas.append(FilaLote(pilar, error=_motivo(err)))
            continue
        filas.append(FilaLote(pilar, comprobada=not dim, notas=notas))
        destino.append(filas[-1])
        pendientes.append(datos.get(PENDIENTE))
        tareas.append((z, dim, opciones))
    hechas = 0

    def avance():
        nonlocal hechas
        hechas += 1
        if progreso:
            progreso(hechas, len(tareas))

    res = None
    if procesos > 1 and len(tareas) >= 8:
        try:
            res = _en_paralelo(tareas, procesos, avance)
        except (BrokenProcessPool, OSError):                # sin permiso o sin memoria para más procesos: de una en una
            hechas = 0
    if res is None:
        res = []
        for t in tareas:
            res.append(_calcular(*t))
            avance()
    for f, (r, error), falta in zip(destino, res, pendientes):
        f.resultado, f.error = r, error
        if r and falta:
            r.comprobaciones.append(Comprobacion(clave="datos_pendientes", nombre="Datos de partida", norma="Columna «pendiente» del cuadro",
                                                 estado=Estado.NO_COMPROBADO, detalle=falta))
            f.notas.append(f"pendiente: {falta}")
    return filas


def _observaciones(f: FilaLote) -> str:
    r, z = f.resultado, f.resultado.zapata
    out = list(f.notas)
    if z.exc_x or z.exc_y:
        out.append(f"pilar descentrado {z.exc_x:g} m en X y {z.exc_y:g} m en Y".replace(".", ","))
    inf = [a for a in r.armados if a.cara == "inferior"]
    dado = {("inferior", "X"): z.armado_x, ("inferior", "Y"): z.armado_y, ("superior", "X"): z.armado_sup_x, ("superior", "Y"): z.armado_sup_y}
    if f.comprobada and (prop := [a.direccion for a in inf if not dado[a.cara, a.direccion]]):
        out.append(f"armado inferior {' e '.join(prop)} propuesto por el programa, no comprobado")
    if pat := [a.direccion for a in inf if a.patilla and dado[a.cara, a.direccion]]:
        out.append(f"el anclaje cuenta con patilla en {' e '.join(pat)}")
    out += [f"superior {a.direccion}: {a.texto}" + ("" if dado[a.cara, a.direccion] else " (propuesta)") for a in r.armados if a.cara == "superior"]
    if sin := [c.nombre for c in r.comprobaciones if c.estado.value == "NO COMPROBADO"]:
        out.append("sin comprobar: " + ", ".join(sin))
    return "; ".join(out)


def tabla_lote(filas: Iterable[FilaLote]) -> list[dict]:
    out = []
    for f in filas:
        if f.resultado is None:
            out.append({"Pilar": f.pilar, "Estado": "ERROR", "Observaciones": f.error})
            continue
        r, z = f.resultado, f.resultado.zapata
        inf = {a.direccion: a.texto for a in r.armados if a.cara == "inferior"}
        c = r.critica
        out.append({
            "Pilar": f.pilar, "Estado": r.estado, "Cálculo": "comprobada" if f.comprobada else "dimensionada",
            "Lx (m)": z.Lx, "Ly (m)": z.Ly, "h (m)": z.h, "D (m)": z.D,
            "Armado X": inf.get("X", ""), "Armado Y": inf.get("Y", ""),
            "Aprov. máx.": round(c.aprovechamiento, 2) if c else None, "Crítica": c.nombre if c else "",
            "Hormigón (m³)": round(z.Lx * z.Ly * z.h, 2),
            "Observaciones": _observaciones(f), "Avisos": " ".join(r.avisos),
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


def leer_proyecto(texto: Union[str, bytes]) -> Zapata | ZapataNSR10:
    """Zapata de un JSON. Con ``"norma": "NSR-10"`` se lee con esos datos; sin ``norma``, Eurocódigo y CTE."""
    try:
        norma = json.loads(texto).get("norma")
    except (ValueError, AttributeError):
        norma = None                                        # el error, con su sitio, lo da el modelo
    return (Zapata if norma is None else ZapataNSR10).model_validate_json(texto)


def cargar(ruta: Union[str, Path]) -> Zapata | ZapataNSR10:
    return leer_proyecto(Path(ruta).read_text(encoding="utf-8"))


def guardar(z: Zapata | ZapataNSR10, ruta: Union[str, Path]) -> None:
    Path(ruta).write_text(z.model_dump_json(indent=2, exclude_none=True), encoding="utf-8")
