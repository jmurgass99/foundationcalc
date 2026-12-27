"""Datos de entrada y resultados de la zapata aislada (EN 1997-1 / EN 1992-1-1, España).

Unidades: m, kN, kN·m, kPa, kN/m³; E en MPa; resistencias de hormigón y acero en
MPa; diámetros, separaciones y recubrimiento en mm.

Convenio de signos (el mismo de ``analysis.base_pressure``): N positivo comprime
la zapata; un My positivo y un Vx positivo desplazan la resultante hacia +X; un
Mx positivo y un Vy positivo, hacia +Y. Los esfuerzos se dan en la base del
pilar, es decir, en la cara superior de la zapata.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

# ψ0, ψ1, ψ2 — CTE DB SE Tabla 4.2 y EN 1990 Tabla A1.1 (edificación). ψ1 no se usa. Editables acción a acción.
PSI: dict[str, tuple[float, float, float]] = {
    "residencial": (0.7, 0.5, 0.3),
    "oficinas": (0.7, 0.5, 0.3),
    "publica_concurrencia": (0.7, 0.7, 0.6),
    "comercial": (0.7, 0.7, 0.6),
    "almacen": (1.0, 0.9, 0.8),
    "trafico_ligero": (0.7, 0.7, 0.6),
    "cubierta": (0.0, 0.0, 0.0),
    "nieve": (0.5, 0.2, 0.0),
    "nieve_altitud": (0.7, 0.5, 0.2),
    "viento": (0.6, 0.5, 0.0),
    "temperatura": (0.6, 0.5, 0.0),
}


class _Base(BaseModel):
    # Un nombre de campo mal escrito en el JSON debe dar error, no usar el valor por defecto en silencio.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Coeficientes(_Base):
    """Coeficientes parciales. Por defecto, DA-2 con el Anejo Nacional español (edificación)."""

    gamma_G: float = Field(1.35, ge=1)
    gamma_G_fav: float = Field(1.00, gt=0, le=1, description="En las comprobaciones del terreno, AN/UNE-EN 1997-1 Tabla A.3")
    gamma_G_fav_hormigon: float = Field(0.80, gt=0, le=1, description="En las del hormigón, CTE DB SE Tabla 4.1; 1,00 en EN 1990")
    gamma_Q: float = Field(1.50, ge=1)
    gamma_Rv: float = Field(2.15, ge=1, description="Hundimiento, AN/UNE-EN 1997-1 Tabla A.5 (2,15 edificación; 1,85 otras)")
    gamma_Rh: float = Field(1.10, ge=1, description="Deslizamiento, AN/UNE-EN 1997-1 Tabla A.5")
    equ_G_dst: float = Field(1.10, ge=1)
    equ_G_stb: float = Field(0.90, gt=0, le=1)
    equ_Q_dst: float = Field(1.50, ge=1)
    gamma_M_global: float = Field(1.80, ge=1, description="tan φ', c' y cu en estabilidad global, AN/UNE-EN 1997-1 Tabla A.4b "
                                                          "(1,80 edificación; 1,50 otras)")
    gamma_Q_global: float = Field(1.30, ge=1, description="AN/UNE-EN 1997-1 Tabla A.3b")
    criterio_equilibrio: Literal["envolvente", "ec7", "cte"] = Field(
        "envolvente", description="Vuelco, deslizamiento y hundimiento: EN 1997-1 con el Anejo español (ec7), CTE DB SE-C (cte) o los dos "
                                  "(envolvente). En zapatas, losas y muros; el CTE es obligatorio en edificación en España")
    cte_E_dst: float = Field(1.80, ge=1, description="Vuelco, efecto desestabilizador, CTE DB SE-C Tabla 2.1")
    cte_E_stb: float = Field(0.90, gt=0, le=1, description="Vuelco, efecto estabilizador, CTE DB SE-C Tabla 2.1")
    cte_R_desliz: float = Field(1.50, ge=1, description="γR en deslizamiento, CTE DB SE-C Tabla 2.1")
    cte_Rv: float = Field(3.00, ge=1, description="γR en hundimiento, con acciones características, CTE DB SE-C Tabla 2.1")
    gamma_c: float = Field(1.50, ge=1)
    gamma_s: float = Field(1.15, ge=1)
    alpha_cc: float = Field(1.00, gt=0, le=1)

    @classmethod
    def espana(cls, uso: Literal["edificacion", "otras"] = "edificacion") -> "Coeficientes":
        return cls() if uso == "edificacion" else cls(gamma_Rv=1.85, gamma_M_global=1.50, criterio_equilibrio="ec7")

    @classmethod
    def recomendados_ec7(cls) -> "Coeficientes":
        """Valores recomendados de EN 1997-1 Anexo A para DA-2 (γR;v = 1,40), sin el CTE."""
        return cls(gamma_Rv=1.40, criterio_equilibrio="ec7")


class Esfuerzos(_Base):
    N: float = 0.0
    Mx: float = 0.0
    My: float = 0.0
    Vx: float = 0.0
    Vy: float = 0.0


class Accion(Esfuerzos):
    """Esfuerzos característicos de una hipótesis simple en la base del pilar."""

    nombre: str
    tipo: Literal["G", "Q"]
    categoria: Optional[str] = Field(None, description="Clave de PSI; obligatoria en acciones variables sin psi propio")
    psi: Optional[tuple[float, float, float]] = None
    grupo: Optional[str] = Field(
        None, description="Las variables del mismo grupo son incompatibles entre sí (p. ej. viento +X y viento -X)")

    origen: Optional[str] = Field(
        None, description="Solo permanentes. Las de distinto origen se mayoran por separado (p. ej. un empuje de tierras y el peso "
                          "que lo estabiliza). «peso» es el de la estructura, junto al peso propio y el relleno")

    @model_validator(mode="after")
    def _psi_definido(self):
        if self.tipo == "Q" and self.psi is None and self.categoria not in PSI:
            raise ValueError(f"acción «{self.nombre}»: categoría {self.categoria!r} no válida. Usa una de {', '.join(PSI)}.")
        return self

    @property
    def psis(self) -> tuple[float, float, float]:
        return self.psi if self.psi is not None else PSI[self.categoria]


class CombinacionDirecta(Esfuerzos):
    """Combinación ya mayorada que viene del programa de estructuras.

    ``tipo``: ELU (persistente), EQU, ELS-car (característica) o ELS-cp
    (cuasipermanente). El peso propio y el relleno los añade el programa.
    """

    nombre: str
    tipo: Literal["ELU", "EQU", "ELS-car", "ELS-cp"]


class Estrato(_Base):
    """Estrato con valores característicos. Lo que se deja vacío no se inventa: su comprobación queda sin hacer."""

    nombre: str = "Terreno"
    espesor: float = Field(..., gt=0)
    gamma: float = Field(..., gt=0, description="Peso específico aparente")
    gamma_sat: Optional[float] = Field(None, gt=9.81)
    phi: Optional[float] = Field(None, gt=0, lt=50, description="φ' (grados)")
    phi_cv: Optional[float] = Field(
        None, gt=0, lt=50, description="φ' de estado crítico (grados), para el deslizamiento (EN 1997-1 §6.5.3(10)); vacío = "
                                       "δ = 3/4·φ', CTE DB SE-C 4.2.3.1(4)")
    c: float = Field(0.0, ge=0, description="c' (kPa)")
    cu: Optional[float] = Field(None, gt=0, description="cu (kPa); si se da, se comprueba además a corto plazo")
    E: Optional[float] = Field(None, gt=0, description="Módulo de deformación (MPa)")


class TaludFrontal(_Base):
    """Terreno que desciende junto a la cimentación.

    Sin más datos, el hundimiento se calcula como si el talud naciera en el borde de la zapata y sin tierras al lado
    (ξ = β, q = 0). Si el pie queda enterrado o retranqueado, ``xi`` y ``q`` admiten la superficie libre equivalente.
    """

    beta: float = Field(..., gt=0, le=45, description="Inclinación β (grados)")
    xi: Optional[float] = Field(None, ge=0, le=45, description="Ángulo ξ de la superficie libre equivalente (grados); vacío = β")
    q: float = Field(0.0, ge=0, description="Presión sobre la superficie equivalente (kPa); solo con ξ")
    berma: float = Field(0.0, ge=0, description="Distancia del borde de la zapata a la coronación del talud (m), para la estabilidad global")
    altura: Optional[float] = Field(None, gt=0, description="Altura del talud (m), para la estabilidad global. Vacío: esa comprobación "
                                                            "queda sin hacer")
    lado: Optional[Literal["+x", "-x", "+y", "-y"]] = Field(
        None, description="Lado de la zapata o losa hacia el que baja el terreno; vacío = el más desfavorable. En muros no se usa")

    @model_validator(mode="after")
    def _equivalente(self):
        if self.xi is None and self.q:
            raise ValueError("la presión q del talud solo vale junto con el ángulo equivalente ξ")
        if self.xi is not None and self.xi > self.beta:
            raise ValueError("el ángulo equivalente ξ no puede superar el del talud")
        return self

    @property
    def angulo(self) -> float:
        return self.beta if self.xi is None else self.xi


class AccionSismica(Esfuerzos):
    """Esfuerzos de cálculo del sismo solo (AEd), sin las cargas gravitatorias. Se toman con los dos signos, todas las componentes a la vez."""

    nombre: str


class Sismo(_Base):
    """Situación sísmica, EN 1998-5. Los esfuerzos salen del análisis de la estructura."""

    norma: Literal["EN 1998-5"] = Field("EN 1998-5", description="Preparado para añadir otras")
    ag: float = Field(..., gt=0, lt=1, description="a_g/g: aceleración de cálculo en roca, con el factor de importancia")
    S: float = Field(..., ge=1, le=2, description="Coeficiente de suelo")
    acciones: list[AccionSismica] = Field(default_factory=list, description="AEd en la base del pilar; se combinan con G + ψ2·Q")
    combinaciones: list[AccionSismica] = Field(default_factory=list, description="O las combinaciones sísmicas completas, con lo gravitatorio y su signo")
    sobrerresistencia: float = Field(1.0, ge=1, description="Multiplica las acciones sísmicas: γRd·Ω de EN 1998-1 §4.4.2.6, si no está ya incluido")
    terreno: Optional[Literal["arena_media_densa", "arena_suelta_seca", "arena_suelta_saturada", "arcilla_no_sensible", "arcilla_sensible"]] = Field(
        None, description="Para el γRd del Anexo F; vacío = ese anejo queda sin comprobar")
    licuefaccion_descartada: bool = Field(False, description="True si un estudio la ha descartado")
    gamma_phi: float = Field(1.25, ge=1, description="De tan φ' y c', valor recomendado de EN 1998-5 §3.1")
    gamma_cu: float = Field(1.40, ge=1, description="De cu, valor recomendado de EN 1998-5 §3.1")

    @model_validator(mode="after")
    def _una(self):
        if bool(self.acciones) == bool(self.combinaciones):
            raise ValueError("en el sismo, da acciones sísmicas o combinaciones completas: una de las dos")
        return self


class Armado(_Base):
    diametro: float = Field(..., gt=0)
    separacion: float = Field(..., gt=0)
    n: Optional[int] = Field(None, ge=2, description="Número real de barras; vacío = el que cabe en el ancho con esa separación")


class Zapata(_Base):
    """Zapata aislada rectangular. El pilar puede ir descentrado, por ejemplo en medianería o esquina."""

    nombre: str = "Z1"
    Lx: float = Field(..., gt=0)
    Ly: float = Field(..., gt=0)
    h: float = Field(..., gt=0.2)
    D: float = Field(..., gt=0, description="Profundidad del plano de apoyo")
    pilar_x: float = Field(..., gt=0)
    pilar_y: float = Field(..., gt=0)
    exc_x: float = Field(0.0, description="Posición del eje del pilar respecto al centro de la zapata, según X (m)")
    exc_y: float = Field(0.0, description="Lo mismo según Y")
    viga: Optional[Literal["x", "y"]] = Field(
        None, description="La carga llega por una viga que cruza toda la zapata en esa dirección, con el ancho de pilar_x o pilar_y. "
                          "Lo pone el cálculo de vigas centradoras")
    fck: float = Field(25.0, ge=12, le=50)
    fyk: float = Field(500.0, ge=400, le=600)
    recubrimiento: float = Field(50.0, ge=20, description="Recubrimiento (mm); 70 si se hormigona contra el terreno")
    gamma_hormigon: float = Field(25.0, gt=0)
    gamma_relleno: float = Field(18.0, ge=0)
    estratos: list[Estrato] = Field(..., min_length=1)
    nivel_freatico: Optional[float] = Field(None, ge=0, description="Profundidad desde la superficie")
    q_adm: Optional[float] = Field(
        None, gt=0, description="Tensión admisible BRUTA del estudio geotécnico (kPa), para cuando no hay φ', c' o cu")
    talud_frontal: Optional[TaludFrontal] = Field(None, description="Terreno descendente junto a la cimentación; vacío = horizontal")
    q_Rk: Optional[float] = Field(
        None, gt=0, description="Resistencia CARACTERÍSTICA al hundimiento del estudio geotécnico (kPa), sin coeficientes; "
                                "se divide por γR;v en ELU y por 3 con acciones características (CTE). No es la tensión admisible")
    acciones: list[Accion] = Field(default_factory=list)
    combinaciones: list[CombinacionDirecta] = Field(default_factory=list)
    hormigonada_in_situ: bool = Field(True, description="True: δ = φ'cv, o 3/4 φ' si no se conoce. False (prefabricada lisa): 2/3 de eso")
    asiento_limite: float = Field(25.0, gt=0, description="mm")
    wk_max: Literal[0.1, 0.2, 0.3, 0.4] = Field(0.3, description="mm; 0,1 en ambientes XS3, XA2 y XA3 (Anejo español)")
    sismo: Optional[Sismo] = Field(None, description="Vacío = no se comprueba la situación sísmica")
    armado_x: Optional[Armado] = Field(None, description="Barras paralelas a X; vacío = lo elige el programa")
    armado_y: Optional[Armado] = None
    armado_sup_x: Optional[Armado] = Field(
        None, description="Barras de la cara superior paralelas a X. Vacío: si hacen falta, el programa las propone; pero si se ha dado el armado "
                          "inferior, la zapata ya está armada y la comprobación queda sin hacer")
    armado_sup_y: Optional[Armado] = None
    coeficientes: Coeficientes = Field(default_factory=Coeficientes)

    @model_validator(mode="after")
    def _coherencia(self):
        if (self.pilar_x >= self.Lx and self.viga != "x") or (self.pilar_y >= self.Ly and self.viga != "y"):
            raise ValueError("el pilar no cabe en la zapata")
        if abs(self.exc_x) + self.pilar_x / 2 > self.Lx / 2 + 1e-9 or abs(self.exc_y) + self.pilar_y / 2 > self.Ly / 2 + 1e-9:
            raise ValueError("el pilar se sale de la zapata: revisa su excentricidad")
        if bool(self.acciones) == bool(self.combinaciones):
            raise ValueError("da acciones características o combinaciones ya mayoradas: una de las dos, no ambas")
        if self.acciones and not any(a.tipo == "G" for a in self.acciones):
            raise ValueError("falta la acción permanente (tipo G)")
        if self.sismo and self.sismo.acciones and self.combinaciones:
            raise ValueError("con combinaciones ya mayoradas, el sismo tiene que venir también en combinaciones completas")
        for k, ancho in (("armado_x", self.Ly), ("armado_sup_x", self.Ly), ("armado_y", self.Lx), ("armado_sup_y", self.Lx)):
            a = getattr(self, k)
            if a and a.n and (a.n - 1) * a.separacion + a.diametro > ancho * 1e3 - 2 * self.recubrimiento + 1:
                raise ValueError(f"{k}: {a.n} barras cada {a.separacion:g} mm no caben en {ancho:g} m")
        nombres = [a.nombre for a in self.acciones]
        if len(set(nombres)) != len(nombres):
            raise ValueError("hay acciones con el nombre repetido")
        if self.combinaciones and not any(c.tipo == "ELU" for c in self.combinaciones):
            raise ValueError("falta al menos una combinación de tipo ELU")
        if self.nivel_freatico is not None:
            z = 0.0
            for e in self.estratos:
                z += e.espesor
                if z > self.nivel_freatico and e.gamma_sat is None:
                    raise ValueError(f"estrato «{e.nombre}» bajo el nivel freático: falta gamma_sat")
            if self.estratos[-1].gamma_sat is None:
                raise ValueError("el último estrato se prolonga bajo el nivel freático: falta su gamma_sat")
        return self


class Estado(str, Enum):
    CUMPLE = "CUMPLE"
    NO_CUMPLE = "NO CUMPLE"
    NO_COMPROBADO = "NO COMPROBADO"


class Comprobacion(BaseModel):
    clave: str
    nombre: str
    norma: str
    estado: Estado
    Ed: Optional[float] = None
    Rd: Optional[float] = None
    unidad: str = ""
    aprovechamiento: Optional[float] = None
    combinacion: str = ""
    detalle: str = ""


class ArmadoCalculado(BaseModel):
    direccion: str
    cara: str = "inferior"
    diametro: float
    separacion: float
    n_barras: int
    As: float = Field(..., description="mm² totales")
    As_nec: float
    d: float = Field(..., description="m")
    patilla: bool = False

    @property
    def texto(self) -> str:
        return f"{self.n_barras}Ø{self.diametro:.0f} c/{self.separacion:.0f} mm" + (" con patilla" if self.patilla else "")


class Resultado(BaseModel):
    zapata: Zapata
    comprobaciones: list[Comprobacion]
    armados: list[ArmadoCalculado]
    avisos: list[str]
    n_combinaciones: int

    @property
    def estado(self) -> str:
        """«INCOMPLETO» si nada falla pero alguna comprobación no se ha podido hacer: nunca se da por buena."""
        estados = {c.estado for c in self.comprobaciones}
        if Estado.NO_CUMPLE in estados:
            return "NO CUMPLE"
        return "INCOMPLETO" if Estado.NO_COMPROBADO in estados else "CUMPLE"

    def __getitem__(self, clave: str) -> Comprobacion:
        for c in self.comprobaciones:
            if c.clave == clave:
                return c
        raise KeyError(clave)

    @property
    def critica(self) -> Optional[Comprobacion]:
        con = [c for c in self.comprobaciones if c.aprovechamiento is not None]
        return max(con, key=lambda c: c.aprovechamiento) if con else None
