"""Reacciones en la base exportadas de ETABS o SAP2000 (tabla «Joint Reactions») al cuadro de zapatas.

La tabla no dice qué es cada caso (permanente, viento, combinación ya mayorada…): lo dice una segunda tabla, la de hipótesis, que se
rellena una vez y sirve para las exportaciones siguientes. Nada se deduce del nombre.

Ejes y signos. Los dos programas dan la reacción que el apoyo hace sobre la estructura, en ejes globales, con Z hacia arriba y
momentos según la regla de la mano derecha (CSI, «Support Reactions»). Sobre la zapata actúa la opuesta. Con el convenio de ``modelo``,
en el que Mx y Vy positivos llevan la resultante hacia +Y y My y Vx, hacia +X:

    N = FZ,   Vx = −FX,   Vy = −FY,   Mx = +MX,   My = −MY

Máximos y mínimos. Una envolvente, un caso con varios pasos o una combinación con espectro no dan esfuerzos simultáneos. Se toman todos
los vértices de la caja [mín, máx] de cada componente: contiene cualquier estado simultáneo real, así que queda del lado seguro.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import Iterable, Optional, Union

from pydantic import ValidationError

from .entrada import _TIPOS_COMB, _fila_ec, _fila_nsr10, _numero, leer_texto
from .modelo import Accion
from .modelo_nsr10 import AccionNSR10

COMPONENTES = ("FX", "FY", "FZ", "MX", "MY", "MZ")
_CORTO = ("N", "Mx", "My", "Vx", "Vy")
_CABECERAS = {
    "nudo": ("unique name", "joint"), "etiqueta": ("label", "joint label"), "planta": ("story",),
    "caso": ("output case", "outputcase", "load case/combo"), "clase": ("case type", "casetype"),
    "paso": ("step type", "steptype"),
    "FX": ("fx", "f1", "globalfx"), "FY": ("fy", "f2", "globalfy"), "FZ": ("fz", "f3", "globalfz"),
    "MX": ("mx", "m1", "globalmx"), "MY": ("my", "m2", "globalmy"), "MZ": ("mz", "m3", "globalmz")}
_FUERZA = {"n": 1e-3, "kn": 1.0, "mn": 1e3, "kgf": 9.80665e-3, "tonf": 9.80665, "lb": 4.4482216152605e-3, "kip": 4.4482216152605}
_LONGITUD = {"mm": 1e-3, "cm": 1e-2, "m": 1.0, "in": 0.0254, "ft": 0.3048}
_COMUNES = ("caso", "clase", "tipo", "grupo", "factor")
HIPOTESIS_EC = (*_COMUNES, "categoria", "origen")
HIPOTESIS_NSR10 = (*_COMUNES, "direccion", "servicio", "factor_D", "sismo")
_IGUAL = 1e-3               # kN o kN·m: por debajo, máximo y mínimo son el mismo valor
_VARIANTES_MAX = 32         # más pasos que estos se sustituyen por su caja


@dataclass
class Reaccion:
    caso: str
    clase: str              # «LinStatic», «LinRespSpec», «Combination»…; vacío si la tabla no lo trae
    paso: str               # «max», «min», vacío u otro
    valores: tuple[Optional[float], ...]        # FX, FY, FZ, MX, MY, MZ en kN y kN·m, tal como los da el programa


@dataclass
class Tabla:
    nudos: dict[str, list[Reaccion]]
    avisos: list[str] = field(default_factory=list)
    pendientes: list[str] = field(default_factory=list)         # afectan a todas las zapatas

    @property
    def casos(self) -> dict[str, str]:
        """{caso: clase}, en el orden de la tabla."""
        return {r.caso: r.clase for rs in self.nudos.values() for r in rs}


@dataclass
class Importacion:
    pilares: dict[str, dict]                    # lo mismo que devuelve ``leer_csv``
    avisos: list[str]


# ---------------------------------------------------------------- lectura
def _texto(x) -> str:
    if x is None:
        return ""
    return str(int(x)) if isinstance(x, float) and x.is_integer() else str(x).strip()


def _hojas(datos: bytes) -> list[tuple[str, list[list]]]:
    if datos[:2] == b"PK":
        try:
            from openpyxl import load_workbook
        except ImportError:
            raise ValueError("para leer Excel hace falta openpyxl (pip install foundationcalc[etabs]), o guarda la hoja como CSV") from None
        try:
            libro = load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
            return [(h.title, [list(f) for f in h.iter_rows(values_only=True)]) for h in libro.worksheets if "reaction" in h.title.lower() or len(libro.worksheets) == 1]
        except (KeyError, OSError, ValueError) as err:
            raise ValueError(f"no se puede leer el Excel: {err}") from None
    if datos[:4] == b"\xd0\xcf\x11\xe0":
        raise ValueError("es un .xls antiguo: guárdalo como .xlsx")
    texto = leer_texto(datos)
    lineas = texto.splitlines()[:5]
    sep = max(";\t,", key=lambda s: max((x.count(s) for x in lineas), default=0))
    return [("CSV", [list(f) for f in csv.reader(io.StringIO(texto), delimiter=sep)])]


def _cabecera(filas: list[list]) -> Optional[tuple[int, dict[str, int]]]:
    for i, f in enumerate(filas[:10]):
        celdas = [_texto(x).lower() for x in f]
        col = {k: next(celdas.index(n) for n in nombres if n in celdas) for k, nombres in _CABECERAS.items() if any(n in celdas for n in nombres)}
        if "caso" in col and "FZ" in col:
            return i, col
    return None


def _unidad(texto: str, momento: bool, donde: str) -> float:
    partes = texto.lower().replace("·", "-").replace("*", "-").replace(" ", "").split("-")
    if len(partes) == 1 + momento and partes[0] in _FUERZA and (not momento or partes[1] in _LONGITUD):
        return _FUERZA[partes[0]] * (_LONGITUD[partes[1]] if momento else 1.0)
    raise ValueError(f"unidad «{texto}» no reconocida en la columna {donde}")


def _valor(x, donde: str) -> Optional[float]:
    if isinstance(x, (int, float)) and not isinstance(x, bool):
        return float(x)
    return _numero(x, donde) if _texto(x) else None


def _escalas(filas: list[list], i: int, col: dict[str, int], unidades: Optional[str]) -> tuple[dict[str, float], int]:
    """(factor a kN o kN·m de cada componente, primera fila de datos). Las unidades son las de su fila, no las de «Program Control»."""
    presentes = [c for c in COMPONENTES if c in col]
    fila = filas[i + 1] if len(filas) > i + 1 else []
    celdas = {c: _texto(fila[col[c]]) if col[c] < len(fila) else "" for c in presentes}
    if celdas and all(t and t[0].isalpha() for t in celdas.values()):
        return {c: _unidad(t, c[0] == "M", c) for c, t in celdas.items()}, i + 2
    if not unidades:
        raise ValueError("la tabla no trae la fila de unidades: expórtala con ella o indica las unidades, por ejemplo kN-m")
    fuerza = unidades.split("-")[0]
    return {c: _unidad(unidades, True, c) if c[0] == "M" else _unidad(fuerza, False, c) for c in presentes}, i + 1


def leer_reacciones(origen: Union[str, Path, bytes], unidades: Optional[str] = None, por: str = "nudo") -> Tabla:
    """Lee la tabla «Joint Reactions» de un Excel o CSV de ETABS o SAP2000.

    ``unidades``: solo si la tabla no trae su fila de unidades, p. ej. «kN-m» o «tonf-m». ``por``: «nudo» nombra cada zapata con el
    «Unique Name» (o «Joint» en SAP2000), que no se repite; «etiqueta», con el «Label» de ETABS.
    """
    hojas = _hojas(origen if isinstance(origen, bytes) else Path(origen).read_bytes())
    halladas = [(t, f, *h) for t, f in hojas if (h := _cabecera(f)) and ("nudo" in h[1] or "etiqueta" in h[1])]
    exactas = [h for h in halladas if h[0].strip().lower() == "joint reactions"]
    halladas = exactas or halladas
    if len(halladas) != 1:
        que = f"hay varias tablas de reacciones por nudo ({', '.join(h[0] for h in halladas)})" if halladas else "no hay ninguna tabla con reacciones por nudo"
        raise ValueError(f"{que}: exporta «Joint Reactions», con sus columnas Output Case y FZ")
    _, filas, i, col = halladas[0]
    clave = "nudo" if por == "nudo" else "etiqueta"
    if clave not in col:
        raise ValueError(f"la tabla no trae la columna {'Unique Name o Joint' if por == 'nudo' else 'Label'}")
    escala, inicio = _escalas(filas, i, col, unidades)

    t = Tabla({})
    nombres: dict[str, set[str]] = {}
    plantas: set[str] = set()
    torsion = 0.0
    for n, f in enumerate(filas[inicio:], start=inicio + 1):
        celda = lambda k: _texto(f[col[k]]) if k in col and col[k] < len(f) else ""      # noqa: E731, B023
        nudo, caso, clase, paso = celda(clave), celda("caso"), celda("clase"), celda("paso").lower()
        if not nudo and not caso:
            continue
        if not nudo or not caso:
            raise ValueError(f"fila {n}: falta el nudo o el caso")
        if clase.lower() in ("linmodal", "modal", "linbuckling", "buckling"):
            continue                                        # formas modales: no son acciones
        if "paso" not in col and caso.lower().endswith((" max", " min")):
            caso, paso = caso[:-4].strip(), caso[-3:].lower()
        v = tuple((None if (x := _valor(f[col[c]] if col[c] < len(f) else None, f"fila {n}, columna {c}")) is None else x * escala[c])
                  if c in col else None for c in COMPONENTES)
        t.nudos.setdefault(nudo, []).append(Reaccion(caso, clase, paso, v))
        nombres.setdefault(nudo, set()).add(f"{celda('planta')}/{celda('nudo')}")
        plantas.add(celda("planta"))
        torsion = max(torsion, abs(v[5] or 0.0))
    if not t.nudos:
        raise ValueError("la tabla de reacciones no tiene filas")
    if rep := [k for k, s in nombres.items() if len(s) > 1]:
        raise ValueError(f"nombre repetido en nudos distintos: {', '.join(rep[:5])}. Usa el Unique Name")
    if falta := [c for c in COMPONENTES[:5] if c not in col]:
        t.pendientes.append(f"la tabla exportada no trae {', '.join(falta)}")
    if not all(t.casos.values()):
        t.pendientes.append("la tabla no trae Case Type en todos los casos: no se puede comprobar si un caso es una combinación ya mayorada")
    if len(plantas) > 1:
        t.avisos.append(f"Hay apoyos en varias plantas ({', '.join(sorted(plantas))}): quita del cuadro los que no lleven zapata.")
    if torsion > 1:
        t.avisos.append(f"La torsión MZ (hasta {torsion:.1f} kN·m) no se comprueba.".replace(".", ",", 1))
    _contra_base(hojas, t, locales="etiqueta" not in col and "planta" not in col)
    return t


def _contra_base(hojas, t: Tabla, locales: bool) -> None:
    """Si el fichero trae «Base Reactions», la suma de los nudos tiene que dar lo mismo en los casos lineales estáticos."""
    base = [(f, *h) for nombre, f in hojas if "base reaction" in nombre.lower() and (h := _cabecera(f)) and all(c in h[1] for c in COMPONENTES[:3])]
    comparados, faltan, girados = 0, [], []
    if base:
        filas, i, col = base[0]
        escala, inicio = _escalas(filas, i, col, None)
        clases = t.casos
        for f in filas[inicio:]:
            caso = _texto(f[col["caso"]])
            if clases.get(caso, "").lower() != "linstatic" or ("paso" in col and _texto(f[col["paso"]])):
                continue
            total = [(_valor(f[col[c]], c) or 0.0) * escala[c] for c in COMPONENTES[:3]]
            suma = [sum(r.valores[k] or 0.0 for rs in t.nudos.values() for r in rs if r.caso == caso) for k in range(3)]
            comparados += 1
            mal = [abs(a - b) > 0.01 * max(1.0, *(abs(x) for x in total)) for a, b in zip(total, suma)]
            if mal[2]:
                faltan.append(caso)
            elif mal[0] or mal[1]:
                girados.append(caso)
    if faltan:
        t.avisos.append(f"La suma de los nudos no da la reacción vertical del modelo en {', '.join(faltan)}: faltan apoyos en la tabla.")
    if girados:
        t.pendientes.append(f"la suma de los nudos da la reacción vertical del modelo, pero no la horizontal, en {', '.join(girados)}: "
                            "revisa si hay apoyos con los ejes locales girados")
    if locales and not comparados:
        t.avisos.append("Tabla de SAP2000 (F1, F2, F3): se supone que los ejes locales de los apoyos no están girados respecto a los globales. "
                        "Exporta también «Base Reactions» y se comprueba con la suma.")


# -------------------------------------------------------------- hipótesis
def plantilla_hipotesis(tabla: Tabla, norma: str = "EC") -> list[dict[str, str]]:
    """Una fila por caso, con el tipo en blanco: lo que no se rellene deja las zapatas en INCOMPLETO."""
    cols = HIPOTESIS_NSR10 if norma == "NSR-10" else HIPOTESIS_EC
    return [dict.fromkeys(cols, "") | {"caso": k, "clase": c} for k, c in tabla.casos.items()]


def hipotesis_a_csv(filas: Iterable[dict], norma: str = "EC") -> str:
    s = io.StringIO()
    w = csv.DictWriter(s, HIPOTESIS_NSR10 if norma == "NSR-10" else HIPOTESIS_EC, delimiter=";", lineterminator="\n")
    w.writeheader()
    w.writerows(filas)
    return "\ufeff" + s.getvalue()


def leer_hipotesis(texto: str, norma: str = "EC") -> list[dict[str, str]]:
    texto = texto.lstrip("\ufeff")
    cab = texto.splitlines()[0] if texto.strip() else ""
    lector = csv.DictReader(io.StringIO(texto), delimiter=max(";\t,", key=cab.count))
    campos = [(c or "").strip() for c in lector.fieldnames or []]
    lector.fieldnames = campos
    if falta := [c for c in ("caso", "tipo") if c not in campos]:
        raise ValueError(f"faltan columnas en la tabla de hipótesis: {', '.join(falta)}")
    if sobran := [c for c in campos if c and c not in (HIPOTESIS_NSR10 if norma == "NSR-10" else HIPOTESIS_EC)]:
        raise ValueError(f"columnas no reconocidas en la tabla de hipótesis: {', '.join(sobran)}")
    return [{k: (v or "").strip() for k, v in f.items() if k} for f in lector if (f.get("caso") or "").strip()]


# ------------------------------------------------------------ conversión
def _sobre_zapata(v: tuple[Optional[float], ...]) -> tuple[float, ...]:
    fx, fy, fz, mx, my = (x or 0.0 for x in v[:5])
    return tuple(x + 0.0 for x in (fz, mx, -my, -fx, -fy))        # + 0.0 quita el −0


def _vertices(puntos: list[tuple[float, ...]]) -> list[tuple[str, tuple[float, ...]]]:
    """Vértices de la caja que contiene los puntos, con su nombre: «N+ My−»."""
    ejes = []
    for k, xs in zip(_CORTO, zip(*puntos)):
        a, b = max(xs), min(xs)
        ejes.append([("", a)] if a - b <= _IGUAL else [(f"{k}+", a), (f"{k}−", b)])
    return [(" ".join(n for n, _ in e if n), tuple(x for _, x in e)) for e in product(*ejes)]


def _es_espectro(clase: str) -> bool:
    return "respspec" in clase.lower() or "response spectrum" in clase.lower()


def _estados(rs: list[Reaccion]) -> tuple[list[tuple[str, tuple[float, ...]]], str]:
    """(estados posibles de un caso en un nudo, lo que falta). Un caso con espectro se trata aparte."""
    puntos = [_sobre_zapata(r.valores) for r in rs]
    pasos = [r.paso for r in rs]
    if len(rs) == 1 and pasos[0] not in ("max", "min"):
        return [("", puntos[0])], ""
    if set(pasos) & {"max", "min"}:
        if sorted(pasos) == ["max", "min"]:
            return _vertices(puntos), ""
        if len(rs) > 2 or len(set(pasos)) < len(pasos):
            raise ValueError("filas repetidas para el mismo nudo")
        return _vertices(puntos), f"solo trae el {'máximo' if pasos[0] == 'max' else 'mínimo'}"
    if "" in pasos:
        raise ValueError("filas repetidas para el mismo nudo")
    return ([(f"paso {i}", p) for i, p in enumerate(puntos, 1)] if len(puntos) <= _VARIANTES_MAX else _vertices(puntos)), ""


def _espectro(m: tuple[float, ...]) -> list[tuple[str, tuple[float, ...]]]:
    """Todos los signos de cada componente, salvo el cambio de signo global, que ya lo hace la combinación."""
    m = tuple(abs(x) for x in m)
    primero = next((i for i, x in enumerate(m) if x > _IGUAL), None)
    ejes = [[(f"{k}+", x), (f"{k}−", -x)] if x > _IGUAL and i != primero else [("", x)] for i, (k, x) in enumerate(zip(_CORTO, m))]
    return [(" ".join(n for n, _ in e if n), tuple(x for _, x in e)) for e in product(*ejes)]


def _nombre(caso: str, variante: str) -> str:
    return f"{caso} ({variante})" if variante else caso


def _hipotesis_validas(tabla: Tabla, hipotesis: list[dict], norma: str) -> tuple[dict[str, dict], list[str]]:
    clases, vistas, sin_tipo = tabla.casos, {}, []
    for h in hipotesis:
        h = {k: _texto(v) for k, v in h.items()}
        caso, tipo = h["caso"], h.get("tipo", "").lower()
        if caso in vistas:
            raise ValueError(f"caso «{caso}» repetido en la tabla de hipótesis")
        vistas[caso] = h
        if caso not in clases:
            if tipo and tipo != "omitir":
                raise ValueError(f"el caso «{caso}» de la tabla de hipótesis no está en las reacciones")
            continue
        directa = tipo in _TIPOS_COMB if norma != "NSR-10" else tipo in ("resistencia", "servicio")
        clase = clases[caso].lower()
        if not tipo or tipo in ("omitir", "sismo"):
            continue
        if clase.startswith("combin") and not directa:
            raise ValueError(f"«{caso}» es una combinación del modelo y no puede entrar como acción de tipo {h['tipo']}: se mayoraría dos veces. "
                             "Exporta los casos simples o declárala como combinación")
        if directa and (clase == "linstatic" or _es_espectro(clase)):
            raise ValueError(f"«{caso}» es un caso simple ({clases[caso]}), no una combinación: dale su tipo de acción")
        if directa and h.get("factor"):
            raise ValueError(f"«{caso}»: el factor solo vale en casos simples")
        if _es_espectro(clase) and tipo != "e":
            raise ValueError(f"«{caso}» es un espectro de respuesta: " + ("solo puede ser de tipo E" if norma == "NSR-10" else "decláralo «sismo»"))
    for c in clases:
        if not vistas.get(c, {}).get("tipo"):
            sin_tipo.append(c)
    return vistas, sin_tipo


def _sismo_espectral(espectros: list[tuple[str, str, tuple[float, ...]]], v_accion) -> list:
    """100 % en una dirección y 30 % en la otra (A.3.6.3), componente a componente, y después todos los signos.

    Se suman aquí y no en la combinación para no cruzar los signos de una dirección con los de la otra: la caja es la misma.
    """
    out = []
    ejes = {k: [(n, m) for n, d, m in espectros if d == k] for k in ("x", "y", "")}
    casos = [(n, m) for n, m in ejes[""]]
    for p, q in (("x", "y"), ("y", "x")):
        for n, m in ejes[p]:
            casos += [(f"{n} + 0,30·{n2}", tuple(abs(a) + 0.3 * abs(b) for a, b in zip(m, m2))) for n2, m2 in ejes[q]] or [(n, m)]
    for n, m in casos:
        out += [v_accion(_nombre(n, var), x) for var, x in _espectro(m)]
    return out


def importar(tabla: Tabla, hipotesis: list[dict], norma: str = "EC", medidas: Optional[dict[str, dict]] = None) -> Importacion:
    """Cuadro de zapatas con las reacciones de ``tabla``. ``medidas``: lo que devuelve ``leer_csv``, para las dimensiones y el armado.

    ``hipotesis``: una fila por caso (``plantilla_hipotesis``). ``tipo`` es el de las acciones o combinaciones del cuadro, «omitir» o, con
    Eurocódigo, «sismo», que el cuadro no calcula y deja la zapata en INCOMPLETO. ``factor`` multiplica un caso simple, p. ej. 1/R.
    """
    nsr = norma == "NSR-10"
    hip, sin_tipo = _hipotesis_validas(tabla, hipotesis, norma)
    fila = _fila_nsr10 if nsr else _fila_ec
    comunes = list(tabla.pendientes)
    if sin_tipo:
        comunes.append(f"casos sin clasificar: {', '.join(sin_tipo)}")
    avisos = list(tabla.avisos)
    if omitidos := [c for c in tabla.casos if hip.get(c, {}).get("tipo", "").lower() == "omitir"]:
        avisos.append(f"Casos omitidos por indicación tuya: {', '.join(omitidos)}.")
    if sismos := [c for c in tabla.casos if hip.get(c, {}).get("tipo", "").lower() == "sismo"]:
        if nsr:
            raise ValueError("con la NSR-10, el sismo se declara con el tipo E")
        comunes.append(f"sismo sin comprobar ({', '.join(sismos)}): el cuadro no lo admite con Eurocódigo")
    usados = [c for c in tabla.casos if hip.get(c, {}).get("tipo") and c not in omitidos and c not in sismos]
    espectrales = [c for c in usados if _es_espectro(tabla.casos[c])]
    if espectrales and any(hip[c]["tipo"].lower() == "e" and c not in espectrales and hip[c].get("direccion") for c in usados):
        raise ValueError("no mezcles sismo espectral y estático por direcciones: omite uno de los dos")
    if cajas := {r.caso for rs in tabla.nudos.values() for r in rs if r.paso in ("max", "min") and r.caso in usados}:
        avisos.append(f"Con máximos y mínimos no simultáneos se toman todas sus combinaciones, del lado seguro: {', '.join(c for c in usados if c in cajas)}. "
                      "Para ajustar más, exporta los casos simples.")
    medidas = medidas or {}
    if ajenos := [p for p in medidas if p not in tabla.nudos]:
        raise ValueError(f"pilares de la tabla de medidas que no están en las reacciones: {', '.join(ajenos)}")
    if con := [p for p, d in medidas.items() if d["acciones"] or d["combinaciones"]]:
        raise ValueError(f"la tabla de medidas trae también acciones ({', '.join(con[:5])}): quítalas, porque salen de las reacciones")

    out: dict[str, dict] = {}
    for nudo, rs in tabla.nudos.items():
        faltas, elementos, espectros = list(comunes), [], []
        for caso in usados:
            h, propias = hip[caso], [r for r in rs if r.caso == caso]
            if not propias:
                faltas.append(f"sin reacción del caso {caso}")
                continue
            if any(x is None for r in propias for x, c in zip(r.valores, COMPONENTES[:5]) if not any(c in p for p in tabla.pendientes)):
                faltas.append(f"celdas vacías en el caso {caso}")
            f = _numero(h["factor"], f"factor de «{caso}»") if h.get("factor") else 1.0
            if f <= 0:
                raise ValueError(f"«{caso}»: el factor tiene que ser positivo")

            def crear(nombre, v, **cambios):
                try:
                    return fila(h | cambios, 0, nombre, h["tipo"], dict(zip(_CORTO, (f * x for x in v))))      # noqa: B023
                except ValidationError as err:
                    raise ValueError(f"«{caso}»: {err.errors()[0]['msg'].removeprefix('Value error, ')}") from None      # noqa: B023
                except ValueError as err:
                    raise ValueError(f"«{caso}»: {err}") from None      # noqa: B023

            if caso in espectrales:
                if len(propias) != 1:
                    raise ValueError(f"nudo {nudo}, caso «{caso}»: filas repetidas para el mismo nudo")
                crear(caso, (0.0,) * 5)                      # valida la dirección
                espectros.append((caso, h.get("direccion", "").lower(), tuple(f * x for x in _sobre_zapata(propias[0].valores))))
                continue
            try:
                estados, falta = _estados(propias)
            except ValueError as err:
                raise ValueError(f"nudo {nudo}, caso «{caso}»: {err}") from None
            if falta:
                faltas.append(f"el caso {caso} {falta}")
            if len(estados) > 1 and h["tipo"].upper() in ("G", "D"):
                raise ValueError(f"nudo {nudo}: la carga permanente «{caso}» da valores distintos según el paso; exporta solo el estado final")
            # Los estados de un caso no actúan a la vez. En el sismo, cada uno ya es una alternativa.
            extra = {"grupo": h.get("grupo") or caso} if len(estados) > 1 and h["tipo"].upper() != "E" else {}
            elementos += [crear(_nombre(caso, n), v, **extra) for n, v in estados]
        if espectros:
            elementos += _sismo_espectral(espectros, lambda n, v: AccionNSR10(nombre=n, tipo="E", **dict(zip(_CORTO, v))))
        p = {"acciones": [a for a in elementos if isinstance(a, (Accion, AccionNSR10))],
             "combinaciones": [a for a in elementos if not isinstance(a, (Accion, AccionNSR10))]}
        p |= {k: v for k, v in medidas.get(nudo, {}).items() if k not in p}
        if faltas:
            p["pendiente"] = "; ".join(filter(None, [p.get("pendiente"), *faltas]))
        out[nudo] = p
    if any(p["acciones"] and p["combinaciones"] for p in out.values()):
        raise ValueError("hay casos simples y combinaciones a la vez: declara unos y pon «omitir» en los otros, para no contar las cargas dos veces")
    return Importacion(out, avisos)


__all__ = ["Tabla", "Importacion", "leer_reacciones", "plantilla_hipotesis", "hipotesis_a_csv", "leer_hipotesis", "importar"]
