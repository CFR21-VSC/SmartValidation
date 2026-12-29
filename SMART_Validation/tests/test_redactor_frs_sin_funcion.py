"""FRS por funciones: un URS puede cerrarse sin FRS con un destino declarado (procedimiento, infraestructura o proveedor) que propone el
modelo y confirma una persona. Contrato, verificacion, repesca, revision, documento y autoverificacion. Datos inventados."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import _autoverificar_helper as H  # noqa: E402
import test_redactor_frs_documento as tf  # noqa: E402
from _frs_helper import req, urs_doc  # noqa: E402
from agentes import redactor_frs_documento as dfr, redactor_frs_modelo as mod, redactor_perfil_frs as pf  # noqa: E402

PAQUETE, TANDAS = tf.PAQUETE, tf.TANDAS
T01, T02, T03, T04 = TANDAS
TITULO = "REQUERIMIENTOS DE USUARIO QUE NO SE RESUELVEN CON UNA FUNCIÓN DEL SISTEMA"


def ver(sin_funcion, requisitos=(), tanda=T01):
    return mod.verificar({"requisitos": list(requisitos), "sin_funcion": sin_funcion, "contradicciones": []}, tanda, PAQUETE)


def fila_destino(urs, destino, ident="d1", tanda="T02", confirmado=None, estado="aceptado"):
    return {"id": ident, "tanda": tanda, "orden": 7, "clase": "sin_funcion", "grupo": "Accesos", "texto": "texto del requisito de usuario",
            "origenes": [], "campos": {"urs_origen": [urs], "destino": destino}, "estado": estado,
            "confirmado": {"destino": destino} if confirmado is None else confirmado}


def items_con_destino(*destinos, quitar_tandas=("T02",)):
    """Los items del escenario sin los requisitos de `quitar_tandas`, mas las filas de destino pedidas."""
    return [i for i in tf.items_escenario() if i["tanda"] not in quitar_tandas] + list(destinos)


# ── Esquema ──────────────────────────────────────────────────────────────────

def test_el_esquema_exige_sin_funcion_definido_una_sola_vez():
    esq = mod.esquema_salida()
    assert esq["required"] == ["requisitos", "sin_funcion", "logica_no_documentada", "contradicciones"] and esq["additionalProperties"] is False
    assert esq["properties"]["sin_funcion"] == {"type": "array", "items": {"$ref": "#/$defs/sin_funcion"}}
    assert esq["$defs"]["sin_funcion"] == {"type": "object", "additionalProperties": False, "required": ["destino", "urs"],
                                           "properties": {"urs": {"type": "string"},
                                                          "destino": {"type": "string", "enum": ["procedimiento", "infraestructura", "proveedor"]}}}
    texto = json.dumps(esq)
    assert texto.count('"#/$defs/sin_funcion"') == 1 and "anyOf" not in texto and '"type": ["' not in texto


# ── Verificacion ─────────────────────────────────────────────────────────────

def test_una_entrada_valida_es_un_item_con_el_texto_del_urs():
    v = ver([{"urs": "URS-002", "destino": "procedimiento"}], [req()])
    it = [i for i in v["items"] if i["clase"] == "sin_funcion"]
    assert v["forma_ok"] and v["descartados"] == {} and len(it) == 1
    assert it[0]["campos"] == {"urs_origen": ["URS-002"], "destino": "procedimiento"} and it[0]["origenes"] == []
    assert it[0]["texto"] == "dar de baja una muestra con su motivo y avisar al sistema de planta" and it[0]["grupo"] == T01["grupo"]
    assert it[0]["tanda"] == "T01"


@pytest.mark.parametrize("entrada,motivo", [
    ({"urs": "URS-003", "destino": "proveedor"}, "urs_fuera_de_tanda"), ({"urs": "URS-099", "destino": "proveedor"}, "urs_inexistente"),
    ({"urs": "URS-004", "destino": "proveedor"}, "urs_fuera_de_alcance"), ({"urs": "URS-002", "destino": "otro"}, "forma"),
    ({"urs": "URS-002"}, "forma"), ({"urs": "URS-002", "destino": "proveedor", "motivo": "texto libre"}, "forma"), ("URS-002", "forma")])
def test_una_entrada_invalida_se_descarta_con_su_motivo(entrada, motivo):
    v = ver([entrada])
    assert v["items"] == [] and v["descartados"] == {motivo: 1}


def test_gana_la_cobertura_de_un_requisito_funcional_valido():
    v = ver([{"urs": "URS-001", "destino": "procedimiento"}], [req()])
    assert [i["clase"] for i in v["items"]] == ["funcional"] and v["descartados"] == {"destino_con_funcion": 1}
    malo = req(texto="registro con 99 dígitos de cada muestra")                    # descartado: no cubre nada
    v = ver([{"urs": "URS-001", "destino": "procedimiento"}], [malo])
    assert [i["clase"] for i in v["items"]] == ["sin_funcion"] and v["descartados"] == {"cifra_sin_origen": 1}


def test_duplicadas_quedan_en_una():
    v = ver([{"urs": "URS-002", "destino": "procedimiento"}, {"urs": "URS-002", "destino": "proveedor"}])
    assert [i["campos"]["destino"] for i in v["items"]] == ["procedimiento"] and v["descartados"] == {"duplicado": 1}


def test_una_respuesta_sin_la_lista_se_sigue_leyendo_y_una_lista_que_no_es_lista_no():
    assert mod.verificar({"requisitos": []}, T01, PAQUETE)["forma_ok"] is True
    assert mod.verificar({"requisitos": [], "sin_funcion": "x"}, T01, PAQUETE)["forma_ok"] is False


def test_repetidos_no_confunde_un_destino_con_un_requisito():
    destino = ver([{"urs": "URS-002", "destino": "procedimiento"}])["items"][0]
    funcional = ver([], [req(texto="dar de baja una muestra con su motivo y avisar al sistema de planta", urs=("URS-002",))])["items"][0]
    previa = {**destino, "id": "x", "estado": "propuesto"}
    out, desc = mod.repetidos([funcional], [previa["texto"]], [], previas=[previa])
    assert out == [funcional] and desc == {}
    out, desc = mod.repetidos([destino], [funcional["texto"]], [])
    assert out == [destino] and desc == {}


# ── Cobertura y repesca ──────────────────────────────────────────────────────

def test_un_urs_con_destino_no_se_vuelve_a_pedir():
    items = items_con_destino(fila_destino("URS-003", "proveedor", estado="propuesto", confirmado={}))
    assert pf.repesca(items, PAQUETE, TANDAS) == []
    cob = dfr.cobertura_de(items, PAQUETE)
    assert cob["urs_sin_frs"] == [] and cob["total_sin_frs"] == 0 and cob["total_con_destino"] == 1
    assert cob["urs_con_destino"] == [{"id": "URS-003", "tipo": "D", "criticidad": "MEDIO", "destino": "proveedor"}]


def test_el_destino_que_confirmo_la_persona_pisa_al_sugerido():
    items = items_con_destino(fila_destino("URS-003", "proveedor", confirmado={"destino": "infraestructura"}))
    assert dfr.cobertura_de(items, PAQUETE)["urs_con_destino"][0]["destino"] == "infraestructura"


def test_descartada_la_fila_el_urs_vuelve_a_contar_sin_frs():
    items = items_con_destino(fila_destino("URS-003", "proveedor", estado="descartado"))
    cob = dfr.cobertura_de(items, PAQUETE)
    assert [u["id"] for u in cob["urs_sin_frs"]] == ["URS-003"] and cob["urs_con_destino"] == []
    assert [t["items"] for t in pf.repesca(items, PAQUETE, TANDAS)] == [["URS-003"]]


def test_la_cobertura_lista_los_funcionales_sin_detalle_de_una_fuente():
    cob = dfr.cobertura_de(tf.items_escenario(), PAQUETE)
    assert cob["requisitos_sin_fuente"] == [["URS-001"], ["URS-NF-001"], ["URS-NF-002"]] and cob["total_requisitos_sin_fuente"] == 3


# ── Revision ─────────────────────────────────────────────────────────────────

def test_el_destino_es_un_campo_que_la_persona_confirma():
    (campo,) = pf.PERFIL.campos_item
    assert (campo.nombre, campo.rotulo, campo.tipo, campo.clases) == ("destino", "Destino", "opcion", ("sin_funcion",))
    assert campo.opciones == ("procedimiento", "infraestructura", "proveedor")
    assert campo.se_exige_a("sin_funcion") and not campo.se_exige_a("funcional")
    campos = {"urs_origen": ["URS-002"], "destino": "proveedor"}
    assert pf.campos_de_item({"clase": "sin_funcion", "campos": campos}) == campos
    for malo in ({"urs_origen": ["URS-002"], "destino": "otro"}, {"urs_origen": [], "destino": "proveedor"}, {"urs_origen": ["URS-002"]}):
        with pytest.raises(pf.ErrorPerfil):
            pf.campos_de_item({"clase": "sin_funcion", "campos": malo})


def test_la_fila_publica_trae_la_herencia_y_su_texto_no_se_edita():
    fila = {**fila_destino("URS-003", "proveedor", estado="propuesto", confirmado={}), "doc_id": None}
    pub = pf.fila_publica(fila, PAQUETE)
    assert pub["campos"]["destino"] == "proveedor" and pub["campos"]["criticidad_heredada"] == "MEDIO" and pub["confirmado"] == {}
    assert mod.verificar_texto_editado("otro texto suficientemente largo", fila, T02, PAQUETE) == "forma"


# ── Documento ────────────────────────────────────────────────────────────────

def seccion(doc, titulo=TITULO):
    return next((s for s in doc["secciones"] if s.get("titulo") == titulo), None)


def test_sin_destinos_no_hay_seccion():
    assert seccion(tf.armar()["documento"]) is None


def test_el_documento_declara_los_destinos_y_no_los_pone_como_pendientes():
    doc = tf.armar(items=items_con_destino(fila_destino("URS-003", "infraestructura")))["documento"]
    s = seccion(doc)
    assert s["columnas"] == ["URS", "Tipo", "Criticidad", "Destino"] and sum(s["widths"]) == 455
    assert [[f[0]["text"], f[1]["text"], f[2]["text"], f[3]] for f in s["filas"]] == [
        ["URS-003", "D", "MEDIO", "Infraestructura (se evalúa en el IRA)"]]
    texto = json.dumps(doc, ensure_ascii=False)
    assert "Pendiente:" not in texto and "5 de 5" not in texto and "4 de 5 URS con al menos un requisito" in texto
    assert "o un destino declarado fuera del FRS" in texto
    lectura = dfr.frs_de_documento(doc)
    assert lectura["ignoradas"] == 0 and "URS-003" not in [u for r in lectura["requisitos"] for u in r["urs"]]
    assert [r["id"] for r in lectura["requisitos"]] == [r["id"] for r in dfr.frs_de_documento(tf.armar(items=items_con_destino())["documento"])["requisitos"]]


def test_solo_destinos_no_arma_un_frs():
    with pytest.raises(dfr.ErrorDocumento):
        tf.armar(items=[fila_destino("URS-003", "proveedor")])


# ── Autoverificacion ─────────────────────────────────────────────────────────

def caso(items):
    r = tf.armar(items=items)
    return {"tipo": "FRS", "documento": r["documento"], "paquete": PAQUETE, "inventario": tf.inventario(), "base": None, "items": items,
            "ids": r["ids"], "documentos": {"URS": urs_doc()}, "confirmaciones": {}}


def hallazgos(c, doc=None):
    return {(h["codigo"], h["donde"]) for h in (H.verificar(c) if doc is None else H.verificar(c, doc=doc))}


def test_un_urs_obligatorio_con_destino_no_da_hallazgos():
    c = caso(items_con_destino(fila_destino("URS-NF-002", "infraestructura"), quitar_tandas=("T04",)))
    assert hallazgos(c) == set()


def test_un_urs_critico_cerrado_con_destino_lo_decide_la_persona():
    c = caso(items_con_destino(fila_destino("URS-NF-001", "procedimiento"), quitar_tandas=("T03",)))
    assert hallazgos(c) == {("critico_sin_funcion", "URS-NF-001")}


def test_un_urs_con_destino_y_ademas_requisito_se_informa():
    c = caso(tf.items_escenario() + [fila_destino("URS-003", "proveedor")])
    assert hallazgos(c) == {("destino_y_frs_a_la_vez", "URS-003")}


def test_un_destino_borrado_del_documento_vuelve_a_ser_un_silencio():
    c = caso(items_con_destino(fila_destino("URS-003", "proveedor")))
    d = copy.deepcopy(c["documento"])
    d["secciones"] = [s for s in d["secciones"] if s.get("titulo") != TITULO]
    assert ("urs_en_alcance_fuera_en_silencio", "URS-003") in hallazgos(c, d)
