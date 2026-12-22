"""Perfil de prueba de la base comun de redactores (tipo HLRA con funciones falsas). Solo para pruebas: nada de datos reales.

El agente es `redactor_hlra`: `registrar_agente_de_prueba(monkeypatch)` lo agrega a las tablas de config mientras dura la prueba.
"""
import dataclasses
import json

from agentes import config, redactor_base_modelo as bm, versiones
from agentes.redactor_base_perfil import CampoConfirmar, ErrorPerfil, Perfil, Verificacion

AGENTE = "redactor_hlra"
MARCA = "FRASE-MARCADORA-DE-PRUEBA-7731"


def registrar_agente_de_prueba(monkeypatch):
    monkeypatch.setitem(config.MODELO_POR_AGENTE, AGENTE, "claude-sonnet-5-5")
    monkeypatch.setitem(config.ESFUERZO_POR_AGENTE, AGENTE, "medium")
    monkeypatch.setitem(config.MAX_TOKENS_SALIDA, AGENTE, 4000)
    monkeypatch.setitem(config.ESPERA_S_POR_AGENTE, AGENTE, 60)
    monkeypatch.setitem(config.TOKENS_SALIDA_TIPICOS, AGENTE, 2000)


def _verificar(texto, tanda, paquete):
    try:
        crudo = json.loads(texto)
    except ValueError:
        return {"forma_ok": False, "items": [], "documento": {}, "descartados": {}}
    if not isinstance(crudo, dict) or set(crudo) != {"items", "S"} or not isinstance(crudo["items"], list):
        return {"forma_ok": False, "items": [], "documento": {}, "descartados": {}}
    items = [{"tanda": tanda["id"], "clase": "funcion", "grupo": "HLRA", "texto": " ".join(str(t).split()),
              "origenes": [{"tipo": "manual", "ref": "x:y"}], "campos": {"impacto": "alto"}} for t in crudo["items"]]
    return {"forma_ok": True, "items": items, "documento": {"S": {"valor": crudo["S"]}}, "descartados": {}}


def _campos_de_item(item):
    c = item.get("campos")
    if not isinstance(c, dict):
        raise ErrorPerfil("campos")
    return dict(c)


def _versiones():
    return {"instrucciones": versiones.pieza("R-PRUEBA-INS-0.1", "a" * 64), "verificacion": versiones.pieza("R-PRUEBA-VER-0.1", "b" * 64)}


def _redactar(tanda, paquete, proveedor, *, modelo, tope_usd, reloj=None):
    kw = {} if reloj is None else {"reloj": reloj}
    return bm.redactar_tanda_generico(PERFIL, tanda, paquete, proveedor, modelo=modelo, tope_usd=tope_usd, **kw)


PERFIL = Perfil(
    tipo="HLRA", agente=AGENTE, documento="HLRA", modos=("nuevo",),
    decisiones=("aceptar", "editar", "descartar", "pendiente"), campos_item=(CampoConfirmar("S", "S", "entero", minimo=1, maximo=5),),
    campos_documento=lambda paquete=None: (CampoConfirmar("P", "P", "entero", minimo=1, maximo=3),),
    texto_sistema=lambda: "Sistema de prueba HLRA", esquema_salida=lambda: {"type": "object", "properties": {}},
    mensaje_usuario=lambda tanda, paquete: f"<tanda id=\"{tanda['id']}\">HLRA de prueba</tanda>",
    estimar=lambda paquete, tandas, modelo=None, saldo=None: bm.estimar_generico(PERFIL, paquete, tandas, modelo, saldo),
    verificar=_verificar, redactar_tanda=_redactar, verificar_texto_editado=lambda texto, item, tanda, paquete: None,
    repetidos=lambda items, previos, existentes, previas=(): (items, {}), campos_de_item=_campos_de_item,
    versiones_vigentes=_versiones)

PAQUETE = {"sistema": {"nombre": "Sistema de prueba"}, "gamp": "4", "documentos": []}
PLAN = [{"id": "T01", "clase": "hlra", "grupo": "HLRA", "items": [], "pasos": [], "existentes": []}]


def salida(textos=("Funcion critica numero uno de prueba",), s=3):
    return {"items": list(textos), "S": s}


def _items_verificables(filas, paquete):
    return [{"fila_id": f["id"], "texto": f["texto"], "fuentes": [f"Fuente de prueba que respalda: {f['texto']}", "Otra fuente de prueba"]}
            for f in filas if f["clase"] == "funcion"]


# El mismo perfil con segunda lectura (los textos de las fuentes son inventados).
PERFIL_VERIF = dataclasses.replace(PERFIL, verificacion=Verificacion(agente="HLRA", clases=("funcion",), items=_items_verificables))


def verificacion(*resultados):
    """La respuesta del verificador a un lote: [(id, veredicto, motivo, fragmentos)]."""
    return {"resultados": [{"id": i, "veredicto": v, "motivo": m, "fragmentos": list(f)} for i, v, m, f in resultados]}


def sostenido(*ids):
    return verificacion(*[(i, "sostenido", "ninguno", ()) for i in ids])
