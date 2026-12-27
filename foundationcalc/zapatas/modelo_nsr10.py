"""Datos de entrada de la zapata aislada con la NSR-10 (Colombia).

Mismas unidades y convenio de signos que ``modelo``: m, kN, kPa; f'c y fy en MPa; diámetros, separaciones y recubrimiento
en mm. Los esfuerzos se dan en la base de la columna o, si hay pedestal, en su cara superior.

Los tipos de acción no son los del Eurocódigo: aquí no hay «G» ni «Q», para que un fichero de una norma no se calcule con la otra.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field, model_validator

from .modelo import Armado, ArmadoCalculado, Esfuerzos, Estrato, Resultado, _Base

CUBIERTA = ("Lr", "Gr", "Le")

# Barra: (diámetro nominal, área nominal) en mm y mm², NSR-10 Tabla C.3.5.3-2
BARRAS: dict[int, tuple[float, float]] = {
    3: (9.5, 71.0), 4: (12.7, 129.0), 5: (15.9, 199.0), 6: (19.1, 284.0), 7: (22.2, 387.0), 8: (25.4, 510.0), 9: (28.7, 645.0), 10: (32.3, 819.0)}


def numero_barra(diametro: float) -> Optional[int]:
    return next((n for n, (d, _) in BARRAS.items() if abs(d - diametro) < 0.3), None)


def area_barra(diametro: float) -> float:
    n = numero_barra(diametro)
    return BARRAS[n][1] if n else 3.141592653589793 * diametro ** 2 / 4


class AccionNSR10(Esfuerzos):
    """Esfuerzos nominales de una hipótesis simple (B.2.2): D muerta, L viva, Lr cubierta, Gr granizo, Le empozamiento, W viento, E sismo."""

    nombre: str
    tipo: Literal["D", "L", "Lr", "Gr", "Le", "W", "E"] = Field(
        ..., description="W: con la velocidad de viento de B.2.4 (resistencia). E: fuerzas sísmicas reducidas, E = Fs/R")
    grupo: Optional[str] = Field(None, description="Las del mismo tipo y grupo no actúan a la vez (p. ej. viento +X y viento -X)")
    direccion: Optional[Literal["x", "y"]] = Field(
        None, description="Solo E: se combina 100 % en esta dirección con 30 % en la otra (A.3.6.3). Vacío = hipótesis sísmica ya completa")
    servicio: Optional[float] = Field(
        None, gt=0, le=1, description="Solo W: viento de B.2.3 entre viento de B.2.4, p. ej. (28/35)² = 0,64. Vacío = 1, del lado de la seguridad")

    @model_validator(mode="after")
    def _propios(self):
        if self.direccion and self.tipo != "E":
            raise ValueError(f"acción «{self.nombre}»: la dirección solo vale en acciones de tipo E")
        if self.servicio is not None and self.tipo != "W":
            raise ValueError(f"acción «{self.nombre}»: la relación de servicio solo vale en acciones de tipo W")
        return self


class CombinacionNSR10(Esfuerzos):
    """Combinación que viene del programa de estructuras, sin el peso de la zapata, del pedestal ni del relleno."""

    nombre: str
    tipo: Literal["resistencia", "servicio"] = Field(..., description="resistencia: B.2.4 (mayorada). servicio: B.2.3 (esfuerzos de trabajo)")
    factor_D: float = Field(..., gt=0, le=1.4, description="Coeficiente de la carga muerta en esta combinación; con él se añade el peso de la zapata")
    sismo: bool = Field(False, description="True si incluye E")


class CriteriosNSR10(_Base):
    """Factores de seguridad. Los del Título H no se pueden rebajar de sus mínimos; los de estabilidad son criterio propio."""

    fs_capacidad: float = Field(3.0, ge=2.5, description="Indirecto, Tabla H.4.7-1: 3,0 con D + L normal; 2,5 solo si L es la máxima")
    fs_capacidad_sismo: float = Field(1.5, ge=1.5, description="Indirecto con sismo de diseño, Tabla H.4.7-1")
    fsb: float = Field(1.50, ge=1.25, description="Básico sobre c' y tan φ', Tabla H.2.4-1")
    fsb_sismo: float = Field(1.10, ge=1.10, description="Básico con sismo de diseño, Tabla H.2.4-1")
    fsb_nd: float = Field(1.80, ge=1.40, description="Básico sobre su, Tabla H.2.4-1. Con sismo no se permite el análisis no drenado")
    fs_deslizamiento: float = Field(1.60, ge=1, description="El Título H no lo fija en zapatas. Se toma el de muros, Tabla H.6.9-1")
    fs_deslizamiento_sismo: float = Field(1.10, ge=1, description="El Título H no lo fija en zapatas. FSB de la Tabla H.2.4-1; en muros, 1,05")
    fs_vuelco: float = Field(1.50, ge=1, description="Criterio propio, en combinaciones con D completa. El Título H solo da valores para muros (3,0 y 2,0)")


class ZapataNSR10(_Base):
    """Zapata aislada rectangular de concreto reforzado, NSR-10 (Decreto 926 de 2010 con los Decretos 092, 340 y 945)."""

    norma: Literal["NSR-10"] = "NSR-10"
    nombre: str = "Z1"
    Lx: float = Field(..., gt=0)
    Ly: float = Field(..., gt=0)
    h: float = Field(..., gt=0.2)
    D: float = Field(..., gt=0, description="Profundidad del plano de apoyo")
    pilar_x: float = Field(..., gt=0, description="Columna o pedestal sobre la zapata; una columna circular, como el cuadrado de igual área (C.15.3)")
    pilar_y: float = Field(..., gt=0)
    pedestal: float = Field(0.0, ge=0, description="Altura del pedestal; los esfuerzos se dan en su cara superior")
    exc_x: float = Field(0.0, description="Posición del eje de la columna respecto al centro de la zapata, según X (m)")
    exc_y: float = 0.0
    fc: float = Field(21.0, ge=17, le=55, description="f'c (MPa)")
    fc_columna: Optional[float] = Field(None, ge=17, description="f'c de la columna o pedestal que apoya en la zapata (MPa). Vacío = el mínimo de la norma, 17 o 21")
    fy: float = Field(420.0, ge=280, le=550)
    recubrimiento: float = Field(75.0, ge=20, description="Recubrimiento (mm)")
    contra_suelo: bool = Field(True, description="Vaciada contra el suelo: recubrimiento de 75 mm (C.7.7.1). False = sobre concreto de limpieza")
    gamma_hormigon: float = Field(24.0, gt=0)
    gamma_relleno: float = Field(18.0, ge=0)
    estratos: list[Estrato] = Field(..., min_length=1)
    nivel_freatico: Optional[float] = Field(None, ge=0, description="Profundidad desde la superficie")
    q_adm: Optional[float] = Field(None, gt=0, description="Capacidad portante admisible BRUTA del estudio geotécnico (kPa), con su factor de seguridad")
    q_adm_sismo: Optional[float] = Field(None, gt=0, description="La misma con sismo, si el estudio la da. Vacío = q_adm")
    q_adm_incluye_asentamiento: bool = Field(False, description="True si el estudio la limitó también por asentamientos (H.4.2.3)")
    mu: Optional[float] = Field(None, gt=0, le=1, description="Coeficiente de fricción base-suelo del estudio. Vacío = tan(3/4·φ')")
    hormigonada_in_situ: bool = True
    acciones: list[AccionNSR10] = Field(default_factory=list)
    combinaciones: list[CombinacionNSR10] = Field(default_factory=list)
    asiento_limite: float = Field(25.0, gt=0, description="mm. Criterio propio: el diferencial de H.4.9.3 depende de las zapatas vecinas")
    licuefaccion_descartada: bool = Field(False, description="Con sismo: True si el estudio la ha descartado")
    disipacion: Optional[Literal["DMI", "DMO", "DES"]] = Field(None, description="Capacidad de disipación de energía de la estructura; necesaria con sismo")
    armado_x: Optional[Armado] = Field(None, description="Barras paralelas a X; vacío = lo elige el programa")
    armado_y: Optional[Armado] = None
    armado_sup_x: Optional[Armado] = None
    armado_sup_y: Optional[Armado] = None
    criterios: CriteriosNSR10 = Field(default_factory=CriteriosNSR10)

    @model_validator(mode="after")
    def _coherencia(self):
        if self.pilar_x >= self.Lx or self.pilar_y >= self.Ly:
            raise ValueError("la columna no cabe en la zapata")
        if abs(self.exc_x) + self.pilar_x / 2 > self.Lx / 2 + 1e-9 or abs(self.exc_y) + self.pilar_y / 2 > self.Ly / 2 + 1e-9:
            raise ValueError("la columna se sale de la zapata: revisa su excentricidad")
        if bool(self.acciones) == bool(self.combinaciones):
            raise ValueError("da acciones nominales o combinaciones ya hechas: una de las dos, no ambas")
        if self.acciones and not any(a.tipo == "D" for a in self.acciones):
            raise ValueError("falta la carga muerta (tipo D)")
        if self.combinaciones and {c.tipo for c in self.combinaciones} != {"resistencia", "servicio"}:
            raise ValueError("hacen falta combinaciones de resistencia (B.2.4) y de servicio (B.2.3)")
        nombres = [a.nombre for a in self.acciones]
        if len(set(nombres)) != len(nombres):
            raise ValueError("hay acciones con el nombre repetido")
        for k, ancho in (("armado_x", self.Ly), ("armado_sup_x", self.Ly), ("armado_y", self.Lx), ("armado_sup_y", self.Lx)):
            a = getattr(self, k)
            if a and a.n and (a.n - 1) * a.separacion + a.diametro > ancho * 1e3 - 2 * self.recubrimiento + 1:
                raise ValueError(f"{k}: {a.n} barras cada {a.separacion:g} mm no caben en {ancho:g} m")
        if self.nivel_freatico is not None:
            z = 0.0
            for i, e in enumerate(self.estratos):
                z += e.espesor
                if e.gamma_sat is None and (z > self.nivel_freatico or i == len(self.estratos) - 1):
                    raise ValueError(f"estrato «{e.nombre}» bajo el nivel freático: falta gamma_sat")
        return self

    @property
    def talud_frontal(self) -> None:
        """El terreno descendente no está preparado con esta norma; lo consultan las funciones comunes del terreno."""
        return None

    @property
    def sismica(self) -> bool:
        return any(a.tipo == "E" for a in self.acciones) or any(c.sismo for c in self.combinaciones)


class ArmadoNSR10(ArmadoCalculado):
    @property
    def texto(self) -> str:
        n = numero_barra(self.diametro)
        barra = f"No. {n}" if n else f"Ø{self.diametro:g}"
        return f"{self.n_barras} {barra} c/{self.separacion:.0f} mm" + (" con gancho" if self.patilla else "")


class ResultadoNSR10(Resultado):
    zapata: ZapataNSR10  # type: ignore[assignment]
    armados: list[ArmadoNSR10]  # type: ignore[assignment]


__all__ = ["AccionNSR10", "CombinacionNSR10", "CriteriosNSR10", "ZapataNSR10", "ArmadoNSR10", "ResultadoNSR10", "BARRAS"]
