"""Combinaciones EN 1990 (6.10, característica y cuasipermanente) para una zapata."""

from __future__ import annotations

from itertools import product
from typing import Iterator, NamedTuple

from .modelo import Accion, Zapata

COMPONENTES = ("N", "Mx", "My", "Vx", "Vy")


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


def generar(z: Zapata) -> dict[str, list[Comb]]:
    """Devuelve las combinaciones ELU, ELS-car y ELS-cp. El vuelco (EQU) se combina aparte, borde a borde."""
    g = z.coeficientes
    out: dict[str, list[Comb]] = {"ELU": [], "ELS-car": [], "ELS-cp": []}
    if z.combinaciones:
        for c in z.combinaciones:
            v = [getattr(c, k) for k in COMPONENTES]
            if c.tipo == "ELU":
                # Del programa de estructuras no se sabe si G entra como favorable: el peso se prueba con los dos.
                out["ELU"] += [Comb(c.nombre + f" + {_num(f)}·PP", *v, f) for f in (g.gamma_G, g.gamma_G_fav)]
            elif c.tipo != "EQU":
                out[c.tipo].append(Comb(c.nombre, *v, 1.0))
        return out
    G = [a for a in z.acciones if a.tipo == "G"]
    Q = [a for a in z.acciones if a.tipo == "Q"]
    for sel in selecciones(Q):
        for f in (g.gamma_G, g.gamma_G_fav):       # origen único: todas las permanentes con el mismo coeficiente
            out["ELU"].append(_sumar(
                [(f, a) for a in G] + [(g.gamma_Q * (1.0 if dom else a.psis[0]), a) for a, dom in sel], f))
        out["ELS-car"].append(_sumar([(1.0, a) for a in G] + [(1.0 if dom else a.psis[0], a) for a, dom in sel], 1.0))
        out["ELS-cp"].append(_sumar([(1.0, a) for a in G] + [(a.psis[2], a) for a, _ in sel], 1.0))
    return {k: _unicas(v) for k, v in out.items()}
