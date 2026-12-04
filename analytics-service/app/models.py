"""Tipos de resultado del motor: dataclasses de Python puro (sin pydantic ni FastAPI).

Cada tipo conserva `model_dump()` (mismo nombre que usaba pydantic) para devolver un dict listo para JSON.
Las validaciones del pedido (tipos de campos, documentos obligatorios) estan en motor.py, hechas a mano.
"""
from dataclasses import asdict, dataclass, field
from typing import Optional


class _Resultado:
    def model_dump(self) -> dict:
        return asdict(self)


@dataclass
class TraceabilityGap(_Resultado):
    ursId: str
    description: str
    phase: str        # IQ / OQ / PQ / MTR / RA
    severity: str     # CRITICO / MAYOR / MENOR


@dataclass
class CoherenceIssue(_Resultado):
    docType: str
    issue: str
    severity: str
    tcId: Optional[str] = None


@dataclass
class ExecutionGap(_Resultado):
    tcId: str
    docType: str
    issue: str        # SIN_RESULTADO / RESULTADO_INVALIDO


@dataclass
class TraceabilityStats(_Resultado):
    ursTotal: int
    ursWithTC: int
    ursCoverage: float
    orphanedURS: list
    orphanedTC: list
    risksMitigated: int
    risksTotal: int
    unmitigatedRisks: list
    tcByPhase: dict


@dataclass
class MatrixRow(_Resultado):
    ursId: str
    description: str = ''
    tipo: str = 'F'        # F = Funcional, NF = No Funcional
    raVinculado: str = '—'
    raScore: str = '—'
    tcIQ: list = field(default_factory=list)
    tcOQ: list = field(default_factory=list)
    tcPQ: list = field(default_factory=list)
    covered: bool = False
    covIQ: bool = False
    covOQ: bool = False
    covPQ: bool = False


@dataclass
class RegRequirement(_Resultado):
    regulation: str          # cita corta de la norma (ANMAT: sale del catálogo normativo)
    article: str             # "Punto 4.1"
    requirement: str         # descripcion del requerimiento
    docsRequired: list       # tipos de doc necesarios (ALL)
    docsAny: list            # al menos uno de estos
    docsPresent: list        # tipos encontrados en el paquete
    satisfied: bool
    severity: str            # CRITICO / MAYOR / MENOR
    gap: str = ''            # que falta


@dataclass
class CascadeIssue(_Resultado):
    fromDoc: str      # Documento origen (ej. "HLRA")
    toDoc: str        # Documento destino (ej. "VP")
    issue: str        # Descripcion del hallazgo
    severity: str     # CRITICO / MAYOR / MENOR
    detail: str = ''  # Justificacion GxP
