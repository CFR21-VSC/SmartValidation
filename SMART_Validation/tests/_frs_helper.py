"""Ayudas de las pruebas del redactor de FRS: el escenario sintetico de referencia (URS guardado, ficha, levantamiento, mapa, inventario y
salida guionada del modelo). Todo inventado; no usa ningun fixture de paquetes reales."""
import copy
import json
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_frs_urs as fu_urs  # noqa: E402


def _fila_urs(ident, fuente, texto, tipo, crit):
    color = {"CRÍTICO": "#C0392B", "ALTO": "#E67E22", "MEDIO": "#717D8A"}[crit]
    return [{"text": ident, "bold": True, "color": "#1F3C56"}, {"text": fuente, "italics": True, "fontSize": 8}, texto,
            {"text": tipo, "bold": True, "alignment": "center", "color": "#1F3C56"},
            {"text": crit, "bold": True, "alignment": "center", "color": color}]


_COLS = ["URS-ID", "Fuente", "El sistema DEBERÁ...", "Tipo", "Criticidad"]


def urs_doc(extra_funcionales=(), extra_fuera=()):
    """El URS guardado del escenario: tres funcionales en dos grupos, dos no funcionales y uno fuera de alcance."""
    funcionales = [
        {"subheader": "7.1 Registro de muestras"},
        _fila_urs("URS-001", "MAN §4.2 (pág. 3) | Mapa P1", "registrar cada muestra con su código único", "M", "CRÍTICO"),
        _fila_urs("URS-002", "MAN §4.5 (pág. 6)", "dar de baja una muestra con su motivo y avisar al sistema de planta", "M", "ALTO"),
        {"subheader": "7.2 Accesos"},
        _fila_urs("URS-003", "MAN §3.1 (pág. 2)", "bloquear la cuenta tras 5 intentos fallidos", "D", "MEDIO")] + list(extra_funcionales)
    return {
        "schemaVersion": "1.0", "type": "URS", "package": {"code": "P1", "systemName": "Sistema Ejemplo", "client": "Cliente Ejemplo"},
        "document": {"code": "URS-P1", "version": "1.0", "gampCategory": "GAMP 4", "processOwner": "", "status": "Borrador",
                     "extras": {"Total de requerimientos": "5 requerimientos (3 Funcionales + 2 No Funcionales)"}},
        "secciones": [
            {"tipo": "texto", "titulo": "PROPÓSITO", "bloques": [{"texto": "Texto."}]},
            {"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "compact": True, "columnas": _COLS, "widths": [50, 80, 220, 30, 75],
             "filas": funcionales},
            {"tipo": "tabla", "titulo": "REQUERIMIENTOS NO FUNCIONALES", "compact": True, "columnas": _COLS, "widths": [55, 80, 215, 30, 75],
             "filas": [{"subheader": "8.1 Auditoría"},
                       _fila_urs("URS-NF-001", "MAN §7.1 (pág. 9)", "conservar el registro de auditoría durante 5 años", "M", "CRÍTICO"),
                       {"subheader": "8.2 Desempeño"},
                       _fila_urs("URS-NF-002", "MAN §8.1 (pág. 11)", "responder cada consulta en menos de 2 segundos", "M", "ALTO")]},
            {"tipo": "tabla", "titulo": "REQUISITOS FUERA DEL ALCANCE DE ESTA VERSIÓN", "alcanceRequisitos": "fuera-del-alcance",
             "compact": True, "columnas": _COLS, "widths": [50, 80, 220, 30, 75],
             "filas": [_fila_urs("URS-004", "MAN §9.9 (pág. 20)", "exportar los reportes mensuales al formato definido", "D", "MEDIO")]
             + list(extra_fuera)}]}


def urs_guardado():
    return fu_urs.urs_de_documento(urs_doc())
