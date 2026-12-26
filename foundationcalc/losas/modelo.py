"""Datos y resultados de la losa de cimentación.

Unidades y signos, los de ``zapatas.modelo``. Las coordenadas se miden desde
una esquina de la losa. Los esfuerzos se dan en la cara superior de la losa.
"""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from ..zapatas.modelo import PSI, Armado, Coeficientes, Comprobacion, Esfuerzos, Estado, Estrato, TaludFrontal, _Base

MURO = 4.0      # relación de lados a partir de la cual un apoyo se trata como muro


class Apoyo(_Base):
    """Huella de un pilar o de un muro paralelo a los ejes. ``x``, ``y``: su centro."""

    nombre: str
    x: float = Field(..., ge=0)
    y: float = Field(..., ge=0)
    bx: float = Field(..., gt=0)
    by: float = Field(..., gt=0)

    @property
    def es_muro(self) -> bool:
        return max(self.bx, self.by) >= MURO * min(self.bx, self.by)


class CargaApoyo(Esfuerzos):
    """Esfuerzos totales en un apoyo (en un muro, la suma en toda su longitud)."""

    apoyo: str


class Hipotesis(_Base):
    """Hipótesis simple (G o Q), o combinación ya mayorada del programa de estructuras (ELU, EQU, ELS-car, ELS-cp)."""

    nombre: str
    tipo: Literal["G", "Q", "ELU", "EQU", "ELS-car", "ELS-cp"]
    categoria: Optional[str] = None
    psi: Optional[tuple[float, float, float]] = None
    grupo: Optional[str] = Field(None, description="Las variables del mismo grupo son incompatibles entre sí")
    origen: Optional[str] = Field(
        None, description="Solo permanentes. Las de distinto origen se mayoran por separado (p. ej. un empuje de tierras y el peso "
                          "que lo estabiliza). «peso» es el de la estructura, junto al peso propio y el relleno")
    q: float = Field(0.0, description="Carga uniforme sobre toda la losa (kPa), sin su peso propio")
    cargas: list[CargaApoyo] = Field(default_factory=list)

    @model_validator(mode="after")
    def _psi_definido(self):
        if self.tipo == "Q" and self.psi is None and self.categoria not in PSI:
            raise ValueError(f"hipótesis «{self.nombre}»: categoría {self.categoria!r} no válida. Usa una de {', '.join(PSI)}.")
        return self

    @property
    def psis(self) -> tuple[float, float, float]:
        return self.psi if self.psi is not None else PSI[self.categoria]


class ZonaBalasto(_Base):
    """Rectángulo de la losa con su propio módulo de balasto."""

    x0: float = Field(..., ge=0)
    x1: float
    y0: float = Field(..., ge=0)
    y1: float
    ks: float = Field(..., gt=0, description="kN/m³")

    @model_validator(mode="after")
    def _orden(self):
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError("zona de balasto sin superficie: x1 e y1 deben ser mayores que x0 e y0")
        return self


class Losa(_Base):
    """Losa rectangular de canto constante."""

    nombre: str = "L1"
    Lx: float = Field(..., gt=0)
    Ly: float = Field(..., gt=0)
    h: float = Field(..., ge=0.25)
    D: float = Field(..., gt=0, description="Profundidad del plano de apoyo")
    apoyos: list[Apoyo] = Field(..., min_length=1)
    hipotesis: list[Hipotesis] = Field(..., min_length=1)
    estratos: list[Estrato] = Field(..., min_length=1)
    nivel_freatico: Optional[float] = Field(None, ge=0)
    q_adm: Optional[float] = Field(None, gt=0, description="Tensión admisible BRUTA del estudio geotécnico (kPa)")
    talud_frontal: Optional[TaludFrontal] = Field(None, description="Terreno descendente junto a la cimentación; vacío = horizontal")
    q_Rk: Optional[float] = Field(
        None, gt=0, description="Resistencia CARACTERÍSTICA al hundimiento del estudio geotécnico (kPa), sin coeficientes; "
                                "se divide por γR;v en ELU y por 3 con acciones características (CTE). No es la tensión admisible")
    ks: Optional[float] = Field(None, gt=0, description="Módulo de balasto (kN/m³) YA corregido al tamaño de la losa; "
                                                        "no el de la placa de 30 cm")
    variacion_ks: float = Field(2.0, ge=1, description="El armado cubre ks/variación, ks y ks·variación")
    zonas_ks: list[ZonaBalasto] = Field(default_factory=list, description="Zonas con otro balasto; fuera de ellas vale ks. "
                                                                          "Si se solapan, manda la última")
    fck: float = Field(30.0, ge=20, le=50)
    fyk: float = Field(500.0, ge=400, le=600)
    recubrimiento: float = Field(50.0, ge=20, description="mm")
    gamma_hormigon: float = Field(25.0, gt=0)
    hormigonada_in_situ: bool = True
    asiento_limite: float = Field(50.0, gt=0, description="mm")
    distorsion_limite: float = Field(500.0, gt=0, description="Denominador: 500 = 1/500")
    wk_max: Literal[0.1, 0.2, 0.3, 0.4] = Field(0.3, description="mm; 0,1 en ambientes XS3, XA2 y XA3 (Anejo español)")
    base_inferior: Optional[Armado] = Field(None, description="Malla corrida inferior; vacío = la elige el programa")
    base_superior: Optional[Armado] = None
    armadura_punzonamiento: bool = Field(False, description="Dimensiona cercos en los pilares interiores que no cumplan a punzonamiento")
    k_max_punz: float = Field(1.5, ge=1, le=2, description="Límite vRd,cs ≤ kmax·vRd,c (EN 1992-1-1/A1:2014, valor recomendado)")
    malla: Optional[float] = Field(None, gt=0, description="Tamaño de los elementos (m); vacío = automático")
    upl_G_dst: float = Field(1.0, ge=1, description="AN/UNE-EN 1997-1 Tabla A.15")
    upl_G_stb: float = Field(0.9, gt=0, le=1, description="AN/UNE-EN 1997-1 Tabla A.15")
    coeficientes: Coeficientes = Field(default_factory=Coeficientes)

    @property
    def directas(self) -> bool:
        return self.hipotesis[0].tipo not in ("G", "Q")

    @model_validator(mode="after")
    def _coherencia(self):
        nombres = [a.nombre for a in self.apoyos]
        if len(set(nombres)) != len(nombres):
            raise ValueError("hay apoyos con el nombre repetido")
        if any(a and a.n for a in (self.base_inferior, self.base_superior)):
            raise ValueError("en losas la malla se da por diámetro y separación, sin número de barras")
        for a in self.apoyos:
            if (a.x - a.bx / 2 < -1e-9 or a.x + a.bx / 2 > self.Lx + 1e-9
                    or a.y - a.by / 2 < -1e-9 or a.y + a.by / 2 > self.Ly + 1e-9):
                raise ValueError(f"el apoyo «{a.nombre}» se sale de la losa")
        hs = [h.nombre for h in self.hipotesis]
        if len(set(hs)) != len(hs):
            raise ValueError("hay hipótesis con el nombre repetido")
        simples = [h.tipo in ("G", "Q") for h in self.hipotesis]
        if any(simples) != all(simples):
            raise ValueError("da hipótesis características (G, Q) o combinaciones ya mayoradas, no las dos cosas")
        falta = "G" if all(simples) else "ELU"
        if not any(h.tipo == falta for h in self.hipotesis):
            raise ValueError(f"falta al menos una hipótesis de tipo {falta}")
        for h in self.hipotesis:
            for c in h.cargas:
                if c.apoyo not in nombres:
                    raise ValueError(f"hipótesis «{h.nombre}»: no existe el apoyo «{c.apoyo}»")
        if self.zonas_ks and self.ks is None:
            raise ValueError("hay zonas de balasto pero falta ks, el del resto de la losa")
        for zb in self.zonas_ks:
            if zb.x1 > self.Lx + 1e-9 or zb.y1 > self.Ly + 1e-9:
                raise ValueError("una zona de balasto se sale de la losa")
        if self.nivel_freatico is not None:
            z = 0.0
            for i, e in enumerate(self.estratos):
                z = float("inf") if i == len(self.estratos) - 1 else z + e.espesor
                if z > self.nivel_freatico and e.gamma_sat is None:
                    raise ValueError(f"estrato «{e.nombre}» bajo el nivel freático: falta gamma_sat")
        return self


class Refuerzo(BaseModel):
    """Barras añadidas a la malla corrida, intercaladas con ella, en un rectángulo de la losa."""

    cara: str
    direccion: str
    diametro: float
    separacion: float
    x0: float
    x1: float
    y0: float
    y1: float
    As_nec: float = Field(..., description="mm²/m, total con la malla")
    As: float

    @property
    def texto(self) -> str:
        return f"Ø{self.diametro:.0f} c/{self.separacion:.0f} mm"


class CercosPunzonamiento(BaseModel):
    """Ramas verticales alrededor de un pilar interior, en filas paralelas a su contorno."""

    pilar: str
    diametro: float
    ramas: int = Field(..., description="Por fila")
    filas: int
    s1: float = Field(..., description="m, de la cara del pilar a la primera fila")
    sr: float = Field(..., description="m, entre filas")
    r_out: float = Field(..., description="m, de la cara al perímetro donde basta el hormigón")
    Asw: float = Field(..., description="mm² por fila")
    Asw_nec: float

    @property
    def texto(self) -> str:
        return f"{self.filas} filas de {self.ramas}Ø{self.diametro:.0f}, la primera a {self.s1 * 100:.0f} cm y las demás cada {self.sr * 100:.0f} cm"


class ResultadoLosa(BaseModel):
    losa: Losa
    comprobaciones: list[Comprobacion]
    base_inferior: Optional[Armado] = None
    base_superior: Optional[Armado] = None
    refuerzos: list[Refuerzo] = Field(default_factory=list)
    cercos: list[CercosPunzonamiento] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)
    modelos: list[dict] = Field(default_factory=list, description="Presiones y momentos extremos con cada modelo de terreno")
    mapas: dict[str, list[list[float]]] = Field(default_factory=dict, description="Envolventes por elemento [fila y][columna x]")
    elemento: Optional[tuple[float, float]] = None
    n_combinaciones: int = 0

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
