"""Losas de cimentación rectangulares sobre terreno elástico, EN 1997-1 y EN 1992-1-1 con Anejo Nacional español."""

from ..zapatas.modelo import Armado, Coeficientes, Estrato, TaludFrontal
from .calculo import comprobar_losa, dimensionar_canto
from .memoria import memoria_losa_pdf
from .modelo import Apoyo, CargaApoyo, Hipotesis, Losa, ResultadoLosa, ZonaBalasto

__all__ = ["Apoyo", "Armado", "CargaApoyo", "Coeficientes", "Estrato", "TaludFrontal", "Hipotesis", "Losa", "ResultadoLosa", "ZonaBalasto",
           "comprobar_losa", "dimensionar_canto", "memoria_losa_pdf"]
