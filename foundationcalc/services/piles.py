"""Servicios de diseño de pilotes."""
from __future__ import annotations
from dataclasses import dataclass


@dataclass(frozen=True)
class PileAxialInput:
    D: float              # diámetro (m)
    L: float              # longitud (m)
    fc_MPa: float = 25.0
    layers_qu_kPa: tuple[float, ...] = ()    # compresión simple qu por capa (cu = qu/2)
    layers_thickness: tuple[float, ...] = ()
    Nq_tip: float = 9.0
    layers_cu_kPa: tuple[float, ...] = ()    # resistencia al corte sin drenaje cu por capa

    @property
    def cu_kPa(self) -> tuple[float, ...]:
        if self.layers_cu_kPa and self.layers_qu_kPa:
            raise ValueError("da layers_cu_kPa o layers_qu_kPa, no ambos")
        cu = self.layers_cu_kPa or tuple(q / 2 for q in self.layers_qu_kPa)
        if len(cu) != len(self.layers_thickness):
            raise ValueError("hace falta un espesor por cada capa")
        return cu


@dataclass(frozen=True)
class PileAxialResult:
    Q_skin_kN: float
    Q_tip_kN: float
    Q_ultimate_kN: float
    Q_allowable_kN: float
    FS: float
    notes: list[str]


def design_pile_axial(inp: PileAxialInput) -> PileAxialResult:
    """Capacidad axial de pilote en suelo cohesivo (método α, FS global de 3).

    No es EN 1997-1: para Eurocódigo con Anejo español, usa ``foundationcalc.pilotes``.
    """
    import math
    perimeter = math.pi * inp.D
    Q_skin = 0.0
    depth, cu_tip = 0.0, 0.0
    for cu, t in zip(inp.cu_kPa, inp.layers_thickness):
        alpha = 0.5  # típico para arcillas medianas
        t = min(t, inp.L - depth)            # no contar terreno bajo la punta
        if t <= 0:
            break
        Q_skin += alpha * cu * perimeter * t
        cu_tip = cu
        depth += t
    A_tip = math.pi * inp.D ** 2 / 4
    if depth < inp.L - 1e-9:
        raise ValueError("las capas no llegan a la punta del pilote")
    Q_tip = inp.Nq_tip * cu_tip * A_tip
    Q_ult = Q_skin + Q_tip
    FS = 3.0
    Q_allow = Q_ult / FS
    return PileAxialResult(
        Q_skin_kN=Q_skin, Q_tip_kN=Q_tip,
        Q_ultimate_kN=Q_ult, Q_allowable_kN=Q_allow, FS=FS,
        notes=[f"Q_skin = {Q_skin:.1f} kN, Q_tip = {Q_tip:.1f} kN",
               f"Q_admisible = {Q_allow:.1f} kN (FS = {FS})"],
    )
