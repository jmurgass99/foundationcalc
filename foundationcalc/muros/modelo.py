"""Datos y resultados del muro en ménsula (EN 1997-1 / EN 1992-1-1, España).

Unidades: m, kN, kPa, kN/m³; E en MPa; hormigón y acero en MPa; diámetros,
separaciones y recubrimientos en mm. Todo por metro de muro.
"""

from __future__ import annotations

import math
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ..analysis.global_stability import CirculoCritico
from ..zapatas.modelo import Armado, Coeficientes, Comprobacion, Estado, Estrato, TaludFrontal, _Base


class CoeficientesMuro(Coeficientes):
    """Por defecto, Anejo Nacional español para edificación: DA-2 y, en estabilidad global, DA-3."""

    gamma_Re: float = Field(2.00, ge=1, description="Empuje pasivo en muros, AN/UNE-EN 1997-1 Tabla A.13")
    gamma_M_global: float = Field(
        1.80, ge=1, description="tan φ', c' y cu en estabilidad global, AN/UNE-EN 1997-1 Tabla A.4b "
                                "(1,80 edificación; 1,50 obras viarias; 1,40 marítimas)")
    gamma_Q_global: float = Field(1.30, ge=1, description="AN/UNE-EN 1997-1 Tabla A.3b")

    cte_E_pasivo: float = Field(0.60, gt=0, le=0.60, description="Parte del empuje pasivo que se cuenta, como máximo, CTE DB SE-C 6.2.5")

    @classmethod
    def espana(cls, uso: Literal["edificacion", "otras"] = "edificacion") -> "CoeficientesMuro":
        """``otras`` = obras viarias: γR;v = 1,85, γM = 1,50 en estabilidad global y sin el CTE, que es de edificación."""
        return cls() if uso == "edificacion" else cls(gamma_Rv=1.85, gamma_M_global=1.50, criterio_equilibrio="ec7")


class SismoMuro(_Base):
    """Situación sísmica del muro, EN 1998-5 §7.3.2."""

    norma: Literal["EN 1998-5"] = Field("EN 1998-5", description="Preparado para añadir otras")
    ag: float = Field(..., gt=0, lt=1, description="a_g/g: aceleración de cálculo en roca, con el factor de importancia")
    S: float = Field(..., ge=1, le=2, description="Coeficiente de suelo")
    r: float = Field(1.0, ge=1, le=2, description="Reducción de kh, Tabla 7.1: 1 en muros de hormigón que trabajan a flexión")
    kv_kh: float = Field(0.5, ge=0, le=0.5, description="kv/kh: 0,50 si a_vg/a_g > 0,6; 0,33 si no (§7.3.2.2(4))")
    licuefaccion_descartada: bool = Field(False, description="True si un estudio la ha descartado")
    gamma_phi: float = Field(1.25, ge=1, description="De tan φ' y c', valor recomendado de EN 1998-5 §3.1")
    gamma_cu: float = Field(1.40, ge=1, description="De cu, valor recomendado de EN 1998-5 §3.1")

    @property
    def kh(self) -> float:
        return self.ag * self.S / self.r


class Muro(_Base):
    """Muro en ménsula en T. Los estratos se cuentan desde el plano de apoyo hacia abajo."""

    nombre: str = "M1"
    H: float = Field(..., gt=0.5, description="Altura del alzado sobre la zapata")
    e_coronacion: float = Field(..., ge=0.15)
    e_base: float = Field(..., ge=0.15)
    puntera: float = Field(..., ge=0)
    talon: float = Field(..., gt=0)
    canto: float = Field(..., ge=0.25)
    tierras_puntera: float = Field(0.0, ge=0, description="Tierras sobre la puntera")
    talud: float = Field(0.0, ge=0, le=30, description="Inclinación del relleno (grados)")
    talud_longitud: Optional[float] = Field(
        None, gt=0, description="Longitud horizontal del talud desde el muro; vacío = indefinido")
    sobrecarga: float = Field(0.0, ge=0)
    psi2: float = Field(0.7, ge=0, le=1, description="ψ2 de la sobrecarga, para fisuración; 0,7 en CTE DB SE Tabla 4.2, acciones variables del terreno")
    relleno: Estrato
    tipo_relleno: Optional[Literal["granular", "fino"]] = Field(
        None, description="Suelo del relleno: «granular» (gravas y arenas) o «fino» (limos y arcillas, también con c' = 0). "
                          "Vacío = sin declarar: las comprobaciones del CTE no pueden dar CUMPLE")
    estratos: list[Estrato] = Field(..., min_length=1)
    talud_frontal: Optional[TaludFrontal] = Field(None, description="Terreno descendente junto a la cimentación; vacío = horizontal")
    q_Rk: Optional[float] = Field(
        None, gt=0, description="Resistencia CARACTERÍSTICA al hundimiento del estudio geotécnico (kPa), sin coeficientes; "
                                "se divide por γR;v en ELU y por 3 con acciones características (CTE). No es la tensión admisible")
    agua_trasdos: float = Field(0.0, ge=0, description="Nivel sobre el plano de apoyo; 0 = trasdós drenado")
    agua_delante: float = Field(0.0, ge=0)
    freatico_bajo_base: Optional[float] = Field(
        None, ge=0, description="Profundidad del freático bajo el plano de apoyo si el trasdós está drenado")
    pasivo: bool = Field(False, description="Contar el empuje pasivo delante de la zapata")
    relleno_nuevo: bool = Field(True, description="El relleno eleva el terreno original: también produce asiento")
    fck: float = Field(25.0, ge=20, le=50)
    fyk: float = Field(500.0, ge=400, le=600)
    recubrimiento: float = Field(40.0, ge=20, description="Alzado, mm")
    recubrimiento_zapata: float = Field(50.0, ge=20, description="mm; 70 si se hormigona contra el terreno")
    gamma_hormigon: float = Field(25.0, gt=0)
    wk_max: Literal[0.1, 0.2, 0.3, 0.4] = Field(0.3, description="mm; 0,1 en ambientes XS3, XA2 y XA3 (Anejo español)")
    cuantia_horizontal: Optional[float] = Field(
        None, ge=0.001, le=0.02, description="Horizontal del alzado, total de las dos caras. Vacío: 3,2 por mil con B 500 y "
                                             "4 por mil con menos límite elástico (AN/UNE-EN 1992-1-1, 9.6.3)")
    asiento_limite: float = Field(50.0, gt=0, description="mm")
    giro_limite: float = Field(1 / 300, gt=0, description="Asiento diferencial entre puntera y talón, dividido por B")
    armado_alzado: Optional[Armado] = Field(None, description="Vacío = lo elige el programa")
    armado_superior: Optional[Armado] = None
    armado_inferior: Optional[Armado] = None
    sismo: Optional[SismoMuro] = Field(None, description="Vacío = no se comprueba la situación sísmica")
    enfoque: Literal["DA2", "DA2*"] = Field("DA2", description="Hundimiento: coeficientes en acciones (DA2) o en efectos (DA2*)")
    coeficientes: CoeficientesMuro = Field(default_factory=CoeficientesMuro)

    @property
    def B(self) -> float:
        return self.puntera + self.e_base + self.talon

    @property
    def D(self) -> float:
        """Profundidad del plano de apoyo bajo el terreno de delante."""
        return self.canto + self.tierras_puntera

    @property
    def relleno_fino(self) -> bool:
        """Limo o arcilla, porque se declara o porque lo delatan c' o cu."""
        return self.tipo_relleno == "fino" or self.relleno.c > 0 or self.relleno.cu is not None

    @property
    def rho_horizontal(self) -> float:
        return self.cuantia_horizontal or (0.0032 if self.fyk >= 500 else 0.0040)

    @model_validator(mode="after")
    def _coherencia(self):
        if any(a and a.n for a in (self.armado_alzado, self.armado_superior, self.armado_inferior)):
            raise ValueError("en muros el armado se da por diámetro y separación, sin número de barras")
        if self.e_coronacion > self.e_base:
            raise ValueError("el alzado no puede ser más grueso en coronación que en la base")
        if self.relleno.phi is None:
            raise ValueError("falta φ' del relleno: sin él no hay empuje")
        if self.talud >= self.relleno.phi:
            raise ValueError("el talud no puede ser igual o mayor que φ' del relleno")
        if self.talud_frontal and self.pasivo:
            raise ValueError("con talud descendente delante no se puede contar el empuje pasivo")
        if self.agua_trasdos > self.H + self.canto:
            raise ValueError("el agua del trasdós queda por encima del muro")
        if self.agua_delante > min(self.agua_trasdos, self.D):
            raise ValueError("el agua de delante no puede superar la del trasdós ni el terreno de delante")
        if self.agua_trasdos > 0 and self.freatico_bajo_base is not None:
            raise ValueError("da el nivel del trasdós o la profundidad del freático bajo la base, no ambos")
        if self.agua_trasdos > 0 and self.relleno.gamma_sat is None:
            raise ValueError("hay agua en el trasdós: falta gamma_sat del relleno")
        if self.agua_trasdos > 0 or self.freatico_bajo_base is not None:
            falta = [e.nombre for e in self.estratos if e.gamma_sat is None]
            if falta:
                raise ValueError(f"hay agua bajo la base: falta gamma_sat en {', '.join(falta)}")
        return self


class ArmadoMuro(BaseModel):
    posicion: str
    diametro: float
    separacion: float
    As_nec: float = Field(..., description="mm²/m")
    d: Optional[float] = Field(None, description="m")
    nota: str = ""

    @property
    def As(self) -> float:
        """mm²/m"""
        return math.pi * self.diametro ** 2 / 4 * 1000 / self.separacion

    @property
    def texto(self) -> str:
        return f"Ø{self.diametro:.0f} c/{self.separacion:.0f} mm"


class ResultadoMuro(BaseModel):
    muro: Muro
    comprobaciones: list[Comprobacion]
    armados: list[ArmadoMuro]
    avisos: list[str]
    circulo: Optional[CirculoCritico] = None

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
