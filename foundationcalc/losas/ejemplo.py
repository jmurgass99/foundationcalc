"""Losa de ejemplo de la página web y de la documentación."""

from ..zapatas.modelo import Estrato
from .modelo import Apoyo, CargaApoyo, Hipotesis, Losa

_X, _Y = (0.6, 5.6, 10.6, 15.6), (0.6, 5.6, 10.6)
_G = ((700, 1150, 1150, 700), (1200, 1900, 1900, 1200), (700, 1150, 1150, 700))


def _cargas(f: float) -> list[CargaApoyo]:
    return [CargaApoyo(apoyo=f"P{4 * j + i + 1}", N=round(_G[j][i] * f)) for j in range(3) for i in range(4)]


EJEMPLO = Losa(
    Lx=16.2, Ly=11.2, h=0.95, D=3.0, fck=30, nivel_freatico=4.0, ks=12000,
    apoyos=[Apoyo(nombre=f"P{4 * j + i + 1}", x=x, y=y, bx=0.5, by=0.5) for j, y in enumerate(_Y) for i, x in enumerate(_X)],
    hipotesis=[Hipotesis(nombre="Permanente", tipo="G", q=2.0, cargas=_cargas(1.0)),
               Hipotesis(nombre="Uso", tipo="Q", categoria="residencial", q=3.0, cargas=_cargas(0.35)),
               Hipotesis(nombre="Viento X", tipo="Q", categoria="viento",
                         cargas=[CargaApoyo(apoyo=f"P{4 * j + i + 1}", N=(-90, -30, 30, 90)[i], Vx=12) for j in range(3) for i in range(4)])],
    estratos=[Estrato(nombre="Relleno", espesor=2.0, gamma=18, gamma_sat=20, phi=26, E=8),
              Estrato(nombre="Arcilla firme", espesor=8.0, gamma=20, gamma_sat=21, phi=26, c=10, cu=110, E=30),
              Estrato(nombre="Grava", espesor=15.0, gamma=21, gamma_sat=22, phi=36, E=80)])
