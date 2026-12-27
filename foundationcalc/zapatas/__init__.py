"""Zapata aislada de principio a fin: acciones → combinaciones → comprobaciones → armado → memoria."""

from .calculo import comprobar, dimensionar
from .centradora import Centradora, ResultadoCentradora
from .entrada import calcular_lote, cargar, guardar, leer_csv, pilares_a_csv, tabla_lote
from .memoria import memoria_centradora_pdf, memoria_pdf
from .modelo import (
    PSI, Accion, AccionSismica, Armado, ArmadoCalculado, Coeficientes, CombinacionDirecta, Comprobacion, Estado, Estrato, TaludFrontal, Resultado, Sismo, Zapata,
)
from .modelo_nsr10 import AccionNSR10, CombinacionNSR10, CriteriosNSR10, ResultadoNSR10, ZapataNSR10

__all__ = [
    "ZapataNSR10", "AccionNSR10", "CombinacionNSR10", "CriteriosNSR10", "ResultadoNSR10",
    "Centradora", "ResultadoCentradora", "memoria_centradora_pdf", "PSI", "Accion", "AccionSismica", "Sismo", "Armado", "ArmadoCalculado", "Coeficientes", "CombinacionDirecta", "Comprobacion", "Estado",
    "Estrato", "TaludFrontal", "Resultado", "Zapata", "calcular_lote", "cargar", "comprobar", "dimensionar",
    "guardar", "leer_csv", "memoria_pdf", "pilares_a_csv", "tabla_lote",
]
