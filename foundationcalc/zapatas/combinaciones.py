"""Combinaciones EN 1990 (6.10, característica y cuasipermanente) para una zapata."""

from __future__ import annotations

from itertools import product
from typing import Iterator, NamedTuple

from .modelo import Accion, Zapata

COMPONENTES = ("N", "Mx", "My", "Vx", "Vy")
PESO = "peso"
ORIGENES_MAX = 6


class Comb(NamedTuple):
    nombre: str
    N: float
    Mx: float
    My: float
    Vx: float
    Vy: float
    g_peso: float       # coeficiente del peso propio y del relleno


def _num(x: float) -> str:
    return f"{x:.2f}".replace(".", ",")


def selecciones(variables: list[Accion]) -> Iterator[list[tuple[Accion, bool]]]:
    """Subconjuntos compatibles de variables, con cada una como dominante: [(acción, es_dominante)]."""
    grupos: dict[str, list[Accion]] = {}
    for a in variables:
        grupos.setdefault(f"g:{a.grupo}" if a.grupo else f"a:{a.nombre}", []).append(a)
    for eleccion in product(*[[None, *g] for g in grupos.values()]):
        activas = [a for a in eleccion if a is not None]
        if not activas:
            yield []
        for dom in activas:
            yield [(a, a is dom) for a in activas]


def _sumar(terminos: list[tuple[float, Accion]], g_peso: float) -> Comb:
    terminos = [(f, a) for f, a in terminos if f]
    v = [sum(f * getattr(a, k) for f, a in terminos) for k in COMPONENTES]
    nombre = " + ".join(f"{_num(f)}·{a.nombre}" for f, a in terminos)
    return Comb(nombre, *v, g_peso)


def _unicas(combs: list[Comb]) -> list[Comb]:
    vistas: dict[tuple, Comb] = {}
    for c in combs:
        vistas.setdefault(tuple(round(x, 6) for x in c[1:]), c)
    return list(vistas.values())


def solo_peso(a) -> bool:
    return a.N >= 0 and not any(abs(getattr(a, k)) > 1e-9 for k in COMPONENTES[1:])


def origenes(permanentes: list, vertical=None, comprime=lambda a: a.N > 0) -> list[str]:
    """Origen de cada permanente. ``PESO`` es el de la estructura, el mismo del peso propio y del relleno.

    EN 1990, Tabla A1.2(B), nota 3: un coeficiente común solo vale para acciones del mismo origen. Si no se declara, va
    con el peso la que solo comprime en vertical, o la única permanente si comprime; las demás se toman independientes.
    """
    vertical = vertical or solo_peso
    unica = len(permanentes) == 1 and comprime(permanentes[0])
    return [(a.origen or "").strip().lower() or (PESO if unica or vertical(a) else f"sin declarar: {a.nombre}") for a in permanentes]


def aviso_origen(permanentes: list, vertical, comprime=lambda a: a.N > 0) -> list[str]:
    """Aviso si la única permanente reúne vertical y horizontal o momento y no declara origen: va con un solo coeficiente."""
    if len(permanentes) != 1 or (permanentes[0].origen or "").strip() or vertical(permanentes[0]) or not comprime(permanentes[0]):
        return []
    return [f"«{permanentes[0].nombre}» es la única permanente y lleva horizontal o momento: se mayora entera con un solo coeficiente, como "
            "peso de la estructura. Si la horizontal o el momento vienen de un empuje de tierras o de agua, el resultado puede quedar del "
            f"lado inseguro: sepáralos en otra acción. Si todo viene del peso, declara el origen «{PESO}»."]


def reparto_permanentes(orig: list[str], mayor: float, menor: float) -> Iterator[tuple[list[float], float]]:
    """(coeficiente de cada permanente, coeficiente del peso propio) con cada origen mayorado o no por separado."""
    distintos = [PESO, *dict.fromkeys(o for o in orig if o != PESO)]
    if len(distintos) > ORIGENES_MAX:
        raise ValueError(f"hay {len(distintos)} orígenes distintos de cargas permanentes: agrúpalos con el campo «origen» "
                         f"(«{PESO}» para las que nacen del peso de la estructura)")
    for fs in product((mayor, menor), repeat=len(distintos)):
        f = dict(zip(distintos, fs))
        yield [f[o] for o in orig], f[PESO]


def generar(z: Zapata) -> dict[str, list[Comb]]:
    """Devuelve las combinaciones ELU (terreno), ELU-hormigon, ELS-car y ELS-cp. El vuelco (EQU) se combina aparte, borde a borde.

    Las dos de ELU solo cambian en el coeficiente de lo permanente favorable: ver ``Coeficientes.gamma_G_fav_hormigon``.
    """
    g = z.coeficientes
    out: dict[str, list[Comb]] = {"ELU": [], "ELU-hormigon": [], "ELS-car": [], "ELS-cp": []}
    if z.combinaciones:
        for c in z.combinaciones:
            v = [getattr(c, k) for k in COMPONENTES]
            if c.tipo == "ELU":
                # Del programa de estructuras no se sabe si G entra como favorable: el peso se prueba con los dos.
                for k, fav in (("ELU", g.gamma_G_fav), ("ELU-hormigon", g.gamma_G_fav_hormigon)):
                    out[k] += [Comb(c.nombre + f" + {_num(f)}·PP", *v, f) for f in (g.gamma_G, fav)]
            elif c.tipo != "EQU":
                out[c.tipo].append(Comb(c.nombre, *v, 1.0))
        return out
    G = [a for a in z.acciones if a.tipo == "G"]
    Q = [a for a in z.acciones if a.tipo == "Q"]
    orig = origenes(G)
    for sel in selecciones(Q):
        variables = [(g.gamma_Q * (1.0 if dom else a.psis[0]), a) for a, dom in sel]
        for k, fav in (("ELU", g.gamma_G_fav), ("ELU-hormigon", g.gamma_G_fav_hormigon)):
            for fs, f_peso in reparto_permanentes(orig, g.gamma_G, fav):
                out[k].append(_sumar(list(zip(fs, G)) + variables, f_peso))
        out["ELS-car"].append(_sumar([(1.0, a) for a in G] + [(1.0 if dom else a.psis[0], a) for a, dom in sel], 1.0))
        out["ELS-cp"].append(_sumar([(1.0, a) for a in G] + [(a.psis[2], a) for a, _ in sel], 1.0))
    return {k: _unicas(v) for k, v in out.items()}
