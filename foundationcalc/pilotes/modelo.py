"""Datos y resultados de una cimentación por pilotes (EN 1997-1 / EN 1992-1-1, España).

Unidades: m, kN, kN·m, kPa, kN/m³; E en MPa; hormigón y acero en MPa; diámetros de
barra, separaciones y recubrimientos en mm.

Signos como en ``zapatas``: N positivo comprime; My y Vx positivos cargan los
pilotes de +X; Mx y Vy positivos, los de +Y. Los esfuerzos se dan en la base del
pilar, es decir, en la cara superior del encepado.
"""

from __future__ import annotations

import math
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ..zapatas.modelo import Accion, CombinacionDirecta, Comprobacion, Estado, Estrato, _Base

# AN/UNE-EN 1997-1 Tablas A.6 (hincados), A.7 (perforados) y A.8 (barrena): γb, γs, γs;t
_GAMMA_AN = {
    "edificacion": {"hincado": (1.55, 1.55, 1.80), "perforado": (1.55, 1.55, 1.80), "barrena": (1.55, 1.55, 1.80)},
    "otras": {"hincado": (1.25, 1.05, 1.05), "perforado": (1.35, 1.10, 1.10), "barrena": (1.45, 1.15, 1.15)},
}
# AN/UNE-EN 1997-1 Tabla A.22a: tensión media máxima en servicio (MPa), en suelo firme y en roca
TOPE = {
    "entubado": (5.0, 6.0),
    "lodos": (4.0, 5.0),
    "seco": (4.0, 5.0),
    "barrena": (3.5, None),
    "barrena_controlada": (4.0, None),
}
Ejecucion = Literal["entubado", "lodos", "seco", "barrena", "barrena_controlada", "hincado"]


class CoeficientesPilote(_Base):
    """Por defecto, DA-2 con el Anejo Nacional español (edificación)."""

    gamma_G: float = Field(1.35, ge=1)
    gamma_G_fav: float = Field(1.00, gt=0, le=1, description="En las comprobaciones del terreno, AN/UNE-EN 1997-1 Tabla A.3")
    gamma_G_fav_hormigon: float = Field(0.80, gt=0, le=1, description="En las del hormigón, CTE DB SE Tabla 4.1; 1,00 en EN 1990")
    gamma_Q: float = Field(1.50, ge=1)
    gamma_b: float = Field(1.55, ge=1, description="Punta, AN/UNE-EN 1997-1 Tablas A.6 a A.8")
    gamma_s: float = Field(1.55, ge=1, description="Fuste a compresión")
    gamma_st: float = Field(1.80, ge=1, description="Fuste a tracción")
    modelo: float = Field(1.40, ge=1, description="Coeficiente de modelo a compresión, AN 7.6.2.3(8)")
    modelo_t: float = Field(1.40, ge=1, description="Coeficiente de modelo a tracción, AN 7.6.3.3(6)")
    reduccion_traccion: float = Field(0.70, gt=0, le=1, description="Fuste a tracción / fuste a compresión, CTE DB SE-C 5.3.5")
    gamma_horizontal: float = Field(
        3.50, ge=1, description="Rotura horizontal del terreno, con acciones características (CTE DB SE-C Tabla 2.1)")
    gamma_c: float = Field(1.50, ge=1)
    gamma_s_acero: float = Field(1.15, ge=1)
    alpha_cc: float = Field(1.00, gt=0, le=1)
    kf: float = Field(1.25, ge=1, description="Aumento de γc en pilotes in situ, AN/UNE-EN 1992-1-1 2.4.2.5(2)")

    @classmethod
    def espana(cls, ejecucion: str = "seco", uso: Literal["edificacion", "otras"] = "edificacion") -> "CoeficientesPilote":
        familia = "hincado" if ejecucion == "hincado" else "barrena" if ejecucion.startswith("barrena") else "perforado"
        b, s, t = _GAMMA_AN[uso][familia]
        return cls(gamma_b=b, gamma_s=s, gamma_st=t)


class EstratoPilote(Estrato):
    """Estrato con valores característicos. Las profundidades se cuentan desde la superficie."""

    cu_incremento: float = Field(0.0, ge=0, description="Aumento de cu con la profundidad dentro del estrato (kPa/m)")
    alpha: Optional[float] = Field(None, gt=0, le=1, description="τ = α·cu; vacío = 100·cu/(100+cu), CTE F.33")
    qs: Optional[float] = Field(None, ge=0, description="Resistencia unitaria por fuste del estudio geotécnico (kPa), sin coeficientes")
    qp: Optional[float] = Field(None, ge=0, description="Resistencia unitaria por punta del estudio geotécnico (kPa), sin coeficientes")
    beta_neg: Optional[float] = Field(
        None, gt=0, le=1, description="β del rozamiento negativo (CTE 5.2.2: 0,25 arcillas y limos blandos; "
                                      "0,1 arenas flojas; 0,8 arenas densas). Solo en suelos que asientan más que el pilote y los de encima")
    nh: Optional[float] = Field(None, gt=0, description="Coeficiente de balasto horizontal en arenas (MN/m⁴), CTE Tabla F.5")


class ArmadoPilote(_Base):
    n: int = Field(..., ge=4)
    diametro: float = Field(..., gt=0)


class Pilotaje(_Base):
    """Grupo de pilotes verticales iguales, de sección circular, bajo un encepado rígido."""

    nombre: str = "P1"
    D: float = Field(..., ge=0.30, le=3.0, description="Diámetro nominal")
    L: float = Field(..., gt=0, description="Longitud bajo el encepado")
    ejecucion: Ejecucion
    nx: int = Field(1, ge=1, le=20)
    ny: int = Field(1, ge=1, le=20)
    sx: float = Field(0.0, ge=0, description="Separación entre ejes en X")
    sy: float = Field(0.0, ge=0, description="Separación entre ejes en Y")
    pilar_x: float = Field(..., gt=0)
    pilar_y: float = Field(..., gt=0)
    canto: float = Field(..., ge=0.40, description="Canto del encepado")
    vuelo: float = Field(0.25, ge=0.10, description="Del borde del pilote al borde del encepado")
    prof_base: float = Field(..., ge=0, description="Profundidad de la cara inferior del encepado")
    estratos: list[EstratoPilote] = Field(..., min_length=1)
    nivel_freatico: Optional[float] = Field(None, ge=0)
    acciones: list[Accion] = Field(default_factory=list)
    combinaciones: list[CombinacionDirecta] = Field(default_factory=list)
    en_roca: bool = Field(False, description="Punta en roca: usa la columna de roca del tope estructural")
    tope: Optional[float] = Field(None, gt=0, description="Tensión media máxima en servicio (MPa); vacío = AN Tabla A.22a")
    arriostrado: bool = Field(False, description="Con vigas de atado en las direcciones sin brazo entre pilotes")
    excentricidad: Optional[float] = Field(
        None, ge=0, description="Desvío de ejecución que se añade donde no hay brazo entre pilotes; "
                                "vacío = tolerancia del CTE 5.4.3 (0,1·D, máximo 0,15 m)")
    fck: float = Field(25.0, ge=20, le=50)
    fyk: float = Field(500.0, ge=400, le=600)
    recubrimiento: float = Field(75.0, ge=25, description="Del pilote, mm")
    recubrimiento_encepado: float = Field(50.0, ge=25)
    gamma_hormigon: float = Field(25.0, gt=0)
    gamma_relleno: float = Field(18.0, ge=0, description="Tierras sobre el encepado, hasta la superficie")
    asiento_limite: float = Field(25.0, gt=0, description="mm")
    desplazamiento_limite: float = Field(10.0, gt=0, description="Horizontal en cabeza, mm")
    armado: Optional[ArmadoPilote] = Field(None, description="Vacío = lo elige el programa")
    coeficientes: Optional[CoeficientesPilote] = Field(None, description="Vacío = Anejo español para edificación")

    @property
    def g(self) -> CoeficientesPilote:
        return self.coeficientes or CoeficientesPilote.espana(self.ejecucion)

    @property
    def n(self) -> int:
        return self.nx * self.ny

    @property
    def A(self) -> float:
        return math.pi * self.D ** 2 / 4

    @property
    def posiciones(self) -> list[tuple[float, float]]:
        return [((i - (self.nx - 1) / 2) * self.sx, (j - (self.ny - 1) / 2) * self.sy)
                for j in range(self.ny) for i in range(self.nx)]

    @property
    def separacion(self) -> float:
        """Separación mínima entre ejes; infinito con un solo pilote."""
        return min([self.sx] * (self.nx > 1) + [self.sy] * (self.ny > 1) + [math.inf])

    @property
    def lado_x(self) -> float:
        return max((self.nx - 1) * self.sx + self.D, self.pilar_x) + 2 * self.vuelo

    @property
    def lado_y(self) -> float:
        return max((self.ny - 1) * self.sy + self.D, self.pilar_y) + 2 * self.vuelo

    @property
    def Ec(self) -> float:
        """Ecm (kPa)"""
        return 22e6 * ((self.fck + 8) / 10) ** 0.3

    @model_validator(mode="after")
    def _coherencia(self):
        for num, s, eje in ((self.nx, self.sx, "X"), (self.ny, self.sy, "Y")):
            if num > 1 and s < 1.5 * self.D:
                raise ValueError(f"la separación entre pilotes en {eje} es menor de 1,5 diámetros")
        if bool(self.acciones) == bool(self.combinaciones):
            raise ValueError("da acciones características o combinaciones ya mayoradas: una de las dos, no ambas")
        if self.acciones and not any(a.tipo == "G" for a in self.acciones):
            raise ValueError("falta la acción permanente (tipo G)")
        nombres = [a.nombre for a in self.acciones]
        if len(set(nombres)) != len(nombres):
            raise ValueError("hay acciones con el nombre repetido")
        if self.combinaciones and not any(c.tipo == "ELU" for c in self.combinaciones):
            raise ValueError("falta al menos una combinación de tipo ELU")
        if self.en_roca and self.ejecucion.startswith("barrena") and self.tope is None:
            raise ValueError("el Anejo español no da tope estructural para barrena en roca: indica el valor de tope")
        if self.nivel_freatico is not None:
            techo = 0.0
            for i, e in enumerate(self.estratos):
                techo = math.inf if i == len(self.estratos) - 1 else techo + e.espesor
                if techo > self.nivel_freatico and e.gamma_sat is None:
                    raise ValueError(f"estrato «{e.nombre}» bajo el nivel freático: falta gamma_sat")
        con = [i for i, e in enumerate(self.estratos) if e.beta_neg is not None]
        if con:
            falta = [e.nombre for e in self.estratos[:con[-1]] if e.beta_neg is None]
            if falta:
                raise ValueError("lo que hay encima de un estrato que asienta también cuelga del pilote: falta beta_neg en "
                                 + ", ".join(falta))
            if len(con) == len(self.estratos):
                raise ValueError("todos los estratos tienen rozamiento negativo: el pilote no tiene dónde apoyar")
        return self


class ArmadoResultado(BaseModel):
    posicion: str
    texto: str
    As: float = Field(..., description="mm² (mm²/m en repartos y cercos)")
    As_nec: float
    nota: str = ""


class ResultadoPilotaje(BaseModel):
    pilotaje: Pilotaje
    comprobaciones: list[Comprobacion]
    armados: list[ArmadoResultado]
    avisos: list[str]
    resistencias: list[dict] = Field(default_factory=list, description="Desglose de Rb y Rs por situación")
    axiles: list[float] = Field(default_factory=list, description="Axil de cálculo de cada pilote en la combinación pésima")

    @property
    def estado(self) -> str:
        """«INCOMPLETO» si nada falla pero alguna comprobación no se ha podido hacer."""
        estados = {c.estado for c in self.comprobaciones}
        if Estado.NO_CUMPLE in estados:
            return "NO CUMPLE"
        return "INCOMPLETO" if Estado.NO_COMPROBADO in estados else "CUMPLE"

    def __getitem__(self, clave: str) -> Comprobacion:
        for c in self.comprobaciones:
            if c.clave == clave:
                return c
        raise KeyError(clave)
