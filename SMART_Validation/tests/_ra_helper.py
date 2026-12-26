"""Ayudas de las pruebas del redactor del RA: documentos guardados inventados (URS, FRS, HLRA) y un paquete de referencia sin base.
Todo el texto es inventado; reutiliza el escenario del FRS (`_frs_helper`) sin editarlo."""
import copy
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _frs_helper import P, docs_ok as _docs_frs_ok, mundo_frs_ok, urs_doc as _urs_doc, urs_guardado  # noqa: E402,F401
from agentes import redactor_frs_urs as fu_urs  # noqa: E402


def urs_doc(**kw):
    """El URS guardado del escenario (URS-001..003, URS-NF-001..002 en alcance; URS-004 fuera). URS-NF-001, que los guiones del RA excluyen,
    es de criticidad media (uno de criticidad alta sin riesgo se vuelve a pedir) y no pide un registro de auditoria (uno asi no se excluye):
    el historial de cambios lo pide URS-001, que siempre tiene riesgos."""
    doc = _urs_doc(**kw)
    nf = next(f for s in doc["secciones"] for f in s.get("filas") or [] if isinstance(f, list) and f[0].get("text") == "URS-NF-001")
    nf[4]["text"] = "MEDIO"
    nf[2] = nf[2].replace("el registro de auditoría", "los informes emitidos")
    uno = next(f for s in doc["secciones"] for f in s.get("filas") or [] if isinstance(f, list) and f[0].get("text") == "URS-001")
    uno[2] += " y su historial de cambios"
    return doc


def _fila_frs(ident, urs_ids, texto, tipo="M", crit="CRÍTICO"):
    return [{"text": ident, "bold": True}, {"text": " | ".join(urs_ids), "italics": True, "fontSize": 8}, texto,
            {"text": tipo, "bold": True, "alignment": "center"}, {"text": crit, "bold": True, "alignment": "center"}]


def frs_doc(extra=()):
    """El FRS guardado del escenario: tres requisitos funcionales (uno traza dos URS) y una interfaz."""
    filas = [{"subheader": "7.1 Registro de muestras"},
             _fila_frs("FRS-001", ["URS-001"], "El sistema registra cada muestra con su código único."),
             _fila_frs("FRS-002", ["URS-001", "URS-002"], "El sistema da de baja una muestra con su motivo.", "M", "ALTO"),
             {"subheader": "7.2 Accesos"},
             _fila_frs("FRS-003", ["URS-003"], "El sistema bloquea la cuenta tras 5 intentos fallidos.", "D", "MEDIO")] + list(extra)
    return {"schemaVersion": "1.0", "type": "FRS", "package": {"code": "P1", "systemName": "Sistema Ejemplo"},
            "document": {"code": "FRS-P1", "version": "1.0", "gampCategory": "GAMP 4", "status": "Borrador"},
            "secciones": [{"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "columnas": ["FRS-ID", "URS Origen", "El sistema DEBERÁ...", "Tipo", "Criticidad"],
                           "filas": filas},
                          {"tipo": "tabla", "titulo": "REQUERIMIENTOS DE INTERFAZ", "columnas": ["FRS-IF-ID", "URS Origen", "Descripción", "Protocolo", "Criticidad"],
                           "filas": [_fila_frs("FRS-IF-001", ["URS-002"], "El sistema envía el aviso de baja al sistema de planta.", "A definir", "ALTO")]}]}


def hlra_doc(s=4, p=2, d=2):
    """Un HLRA v2 inventado: factores S/P/D, dos funciones críticas y un gap."""
    return {"document": {"escalaRiesgo": "v2", "gampCategory": "GAMP 4"},
            "secciones": [{"tipo": "formula-rai", "titulo": "ANÁLISIS DE CRITICIDAD OPERATIVA", "factores": [
                {"var": "S", "valor": s}, {"var": "P", "valor": p}, {"var": "D", "valor": d}]},
                {"tipo": "box-resultado-rai", "nivel": "MEDIO"},
                {"tipo": "tabla", "titulo": "FUNCIONES CRÍTICAS GxP", "columnas": ["Función", "Impacto GxP", "Criticidad", "Verif. OQ"],
                 "filas": [["Registro de muestras", "Trazabilidad", "Crítica", "Sí"], ["Reportes", "Informes", "Media", "No"]]},
                {"tipo": "tarjeta-gap", "id": "GAP-001", "titulo": "Sin copia de seguridad documentada", "severidad": "ALTO",
                 "norma": "Anexo 11", "bloques": [{"texto": "Texto."}]}]}


def docs_ra_ok():
    """Documentos del motor para un proyecto GAMP 4 listo para el RA: URS y FRS guardados."""
    d = _docs_frs_ok()
    d["FRS"] = frs_doc()
    return d


def mundo_ra_ok():
    return mundo_frs_ok()


PAQUETE = {
    "sistema": {"nombre": "LIMS Prueba", "cliente": "Cliente Ejemplo", "version": "2.0", "proveedor": "Proveedor Ejemplo", "codigo": "RA-P1"},
    "gamp": "4", "urs": fu_urs.urs_de_documento(urs_doc()),
    "frs": {"existe": True, "requisitos": [{"id": "FRS-001", "urs": ["URS-001"], "texto": "registra cada muestra", "clase": "funcional"}]},
    "hlra": {"existe": True, "funciones": [{"ref": "H1", "funcion": "Registro de muestras", "criticidad": "CRITICO"}], "gaps": [], "nivel": "MEDIO"},
    "documentos": [], "mapa": {"pasos": []}, "ficha": {}, "sin_decidir": 0}


def paquete():
    return copy.deepcopy(PAQUETE)
