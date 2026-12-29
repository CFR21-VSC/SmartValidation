"""Puntos abiertos del FRS: lo que dos fuentes dicen distinto no se elige ni se calla. Verificacion, perfil, documento y autoverificacion.
Proveedor SIMULADO; datos inventados."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_afirmaciones as af, redactor_frs_documento as dfr, redactor_frs_modelo as mod, redactor_perfil_frs as pf  # noqa: E402
import _autoverificar_helper as H  # noqa: E402
import test_redactor_frs_documento as tfd  # noqa: E402
from test_redactor_frs_modelo import PAQUETE, T01, T02, ver  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401

PUNTO = "Las fuentes difieren sobre el motivo que exige la baja de una muestra"


# El paquete del escenario con dos fuentes que SI hablan de lo mismo (quien aprueba la baja de una muestra) y dicen algo distinto.
PAQUETE_C = copy.deepcopy(PAQUETE)
_DET = {"d1:i1": "La baja de una muestra la aprueba el analista responsable del lote.",
        "d1:i2": "La baja de una muestra la aprueba el supervisor de calidad del laboratorio."}
for _i in PAQUETE_C["documentos"][0]["items"]:
    if _i["ref"] in _DET:
        _i["detalle"] = _DET[_i["ref"]]
CITAS = {"d1:i1": "la baja de una muestra la aprueba el analista responsable del lote",
         "d1:i2": "la baja de una muestra la aprueba el supervisor de calidad del laboratorio"}


def punto(texto=PUNTO, refs=("d1:i1", "d1:i2"), hecho="muestra", citas=None):
    """Una contradiccion: el hecho en disputa y, por cada fuente, la cita literal del valor."""
    return {"texto": texto, "hecho": hecho, "origenes": [{"tipo": "manual", "ref": r, "cita": (citas or CITAS).get(r, "Cita de cualquier fuente.")} for r in refs]}


def con_puntos(*puntos, tanda="T01"):
    d = tfd.salida_frs(tanda)
    return {**d, "contradicciones": list(puntos)}


def verificar(*puntos, tanda=T01):
    return ver(con_puntos(*puntos, tanda=tanda["id"]), tanda, PAQUETE_C)


def solo_puntos(v):
    """Lo que el modelo del FRS devuelve ya no es un punto abierto sino una contradiccion que el URS no declaro."""
    return [i for i in v["items"] if i["clase"] == af.CLASE_CONTRADICCION]


def como_punto(i):
    """El mismo item como un punto abierto del URS que el FRS hereda (lo unico que el FRS publica como punto)."""
    return {**i, "clase": af.CLASE_PUNTO}


def test_el_frs_no_crea_puntos_abiertos_solo_contradicciones_no_declaradas():
    esq = mod.esquema_salida()
    assert "puntos_abiertos" not in esq["properties"] and "contradicciones" in esq["properties"] and esq["required"] == ["requisitos", "sin_funcion", "logica_no_documentada", "contradicciones"]
    v = ver({**tfd.salida_frs("T01"), "puntos_abiertos": [punto()]}, T01)       # una respuesta con la clave vieja: no crea ningun punto
    assert not any(i["clase"] in (af.CLASE_PUNTO, af.CLASE_CONTRADICCION) for i in v["items"]) or v["forma_ok"] is False
    assert af.CLASE_CONTRADICCION == "contradiccion_no_declarada" and af.CLASE_CONTRADICCION in pf.PERFIL.largos


def test_un_punto_con_dos_fuentes_y_palabras_neutras_se_acepta_sin_urs_de_origen():
    v = verificar(punto())
    assert v["descartados"] == {} and len(v["items"]) == 4
    (p,) = solo_puntos(v)
    assert p["campos"] == {} and p["grupo"] == "Registro de muestras" and p["tanda"] == "T01" and len(p["origenes"]) == 2


def test_una_respuesta_sin_la_lista_de_puntos_sigue_valiendo():
    v = ver(tfd.salida_frs("T01"))
    assert v["forma_ok"] and solo_puntos(v) == []


@pytest.mark.parametrize("p,motivo", [
    (punto(refs=("d1:i1",)), "punto_sin_dos_fuentes"),
    (punto(refs=("d1:i1", "d1:i1")), "punto_sin_dos_fuentes"),
    (punto("El manual y el procedimiento dicen cosas distintas sobre la baja"), "punto_no_neutro"),
    (punto(PUNTO + " aunque es recomendable la más estricta"), "juicio_de_aptitud"),
    (punto(PUNTO + " según la norma GAMP 5"), "norma_citada"),
    (punto(PUNTO + " y plantean 45 minutos"), "cifra_sin_origen"),
    (punto(PUNTO + " como indica URS-001"), "contiene_id"),
    (punto("Las fuentes difieren"), "largo"),
    (punto(refs=("d1:no_existe", "d1:i1")), "ref_inexistente"),
    (punto(refs=("d1:i3", "d1:i1")), "ref_fuera_de_tanda"),
])
def test_un_punto_que_no_cumple_se_descarta_con_su_motivo(p, motivo):
    v = verificar(p)
    assert solo_puntos(v) == [] and v["descartados"] == {motivo: 1}, v["descartados"]


def test_forma_invalida_duplicado_y_maximo():
    v = verificar({"texto": PUNTO}, {"texto": PUNTO, "origenes": "x"})
    assert solo_puntos(v) == [] and v["descartados"] == {"forma": 2}
    v = verificar(punto(), punto())
    assert len(solo_puntos(v)) == 1 and v["descartados"] == {"duplicado": 1}
    temas = ["los intentos", "el bloqueo", "el registro", "el alta", "la baja", "el cierre", "la apertura"]
    v = verificar(*[punto(f"Las fuentes difieren sobre {t} de la muestra") for t in temas])
    assert len(solo_puntos(v)) == af.PUNTO_MAX and v["descartados"] == {"demasiados_puntos": 2}


def test_el_texto_editado_de_un_punto_se_verifica_como_punto():
    fila = {"clase": af.CLASE_CONTRADICCION, "origenes": punto()["origenes"], "campos": {}}
    assert mod.verificar_texto_editado(PUNTO + " y el aviso a planta", fila, T01, PAQUETE) is None
    assert mod.verificar_texto_editado("Registrar cada baja con su motivo en el sistema", fila, T01, PAQUETE) == "punto_no_neutro"


def test_el_perfil_acepta_el_punto_sin_campos_y_el_documento_no_lo_cuenta_como_requisito():
    (p,) = solo_puntos(verificar(punto()))
    assert pf.campos_de_item(p) == {} and pf.campos_de_item(como_punto(p)) == {}
    with pytest.raises(pf.ErrorPerfil):
        pf.campos_de_item({**p, "campos": {"urs_origen": ["URS-001"], "protocolo": "", "rotulo": "", "notificacion": ""}})
    assert pf.PERFIL.largos[af.CLASE_PUNTO] == (af.PUNTO_MIN, 300)
    fila = pf.fila_publica({**p, "id": "i1", "orden": 1, "estado": "pendiente"}, PAQUETE)
    assert fila["clase"] == af.CLASE_CONTRADICCION and fila["fuente"]


def _con_punto_en_items(items):
    (p,) = solo_puntos(verificar(punto()))
    return items + [{**como_punto(p), "id": "fila_p", "orden": 9, "estado": "aceptado"}]


def test_sin_puntos_el_documento_es_el_de_siempre_y_con_ellos_trae_la_seccion_antes_de_los_criterios():
    items = tfd.items_escenario()
    a = pf.armar(items, tfd.PAQUETE, inventario=tfd.inventario(), meta=tfd.META)
    assert af.TITULO_PUNTOS not in [s.get("titulo") for s in a["documento"]["secciones"]]
    b = pf.armar(_con_punto_en_items(items), tfd.PAQUETE, inventario=tfd.inventario(), meta=tfd.META)
    assert b["ids"] == a["ids"] and set(b["ids"]) == set(a["ids"])
    titulos = [s.get("titulo") for s in b["documento"]["secciones"]]
    assert titulos.index(af.TITULO_PUNTOS) == titulos.index(dfr.TITULO_CRITERIOS) - 1
    s = tfd.seccion(b["documento"], af.TITULO_PUNTOS)
    assert s["columnas"] == ["Punto abierto", "Fuentes"] and s["intro"] == af.INTRO_PUNTOS and s["filas"][0][0] == PUNTO and s["filas"][0][1]
    sin = dict(b["documento"], secciones=[x for x in b["documento"]["secciones"] if x.get("titulo") != af.TITULO_PUNTOS])
    assert sin["secciones"] == a["documento"]["secciones"]
    assert "asistencia de ia" not in json.dumps(b["documento"], ensure_ascii=False).lower()


def _caso(refs_requisito):
    c = H.caso_frs()
    items = [copy.deepcopy(i) for i in c["items"]]
    for i in items:
        i["origenes"] = []
    items[0]["origenes"] = [{"tipo": "manual", "ref": r} for r in refs_requisito]
    (p,) = solo_puntos(verificar(punto()))
    items.append({**como_punto(p), "id": "fila_p", "orden": 99, "estado": "aceptado"})
    r = pf.armar(items, c["paquete"], inventario=c["inventario"], meta=tfd.META)
    return {**c, "documento": r["documento"], "items": items, "ids": r["ids"]}


def _codigos(c):
    r = H.verificar(c)
    r = r[0] if isinstance(r, tuple) else r
    return [(h["codigo"], h["donde"]) for h in r]


def test_un_origen_en_un_punto_y_en_un_requisito_se_marca_y_uno_distinto_no():
    assert any(x == af.CODIGO_ORIGEN_EN_PUNTO for x, _ in _codigos(_caso(["d1:i2"])))
    assert not any(x == af.CODIGO_ORIGEN_EN_PUNTO for x, _ in _codigos(_caso(["d1:i3"])))


def test_una_contradiccion_no_declarada_no_entra_al_documento_cuenta_como_tratado_y_como_aviso():
    items = tfd.items_escenario()
    (c,) = solo_puntos(verificar(punto()))
    con = items + [{**c, "id": "fila_c", "orden": 9, "estado": "aceptado"}]
    a = pf.armar(items, tfd.PAQUETE, inventario=tfd.inventario(), meta=tfd.META)
    b = pf.armar(con, tfd.PAQUETE, inventario=tfd.inventario(), meta=tfd.META)
    assert b["documento"]["secciones"] == a["documento"]["secciones"]            # no se publica: el URS no la declaro
    cob = pf.cobertura(con, tfd.PAQUETE)
    assert cob["contradicciones_no_declaradas"] == 1 and pf.cobertura(items, tfd.PAQUETE)["contradicciones_no_declaradas"] == 0


def test_una_contradiccion_no_declarada_nace_como_cualquier_item_y_la_persona_la_acepta_o_la_descarta(db):
    """En todos los redactores un item nace propuesto y solo la persona lo decide (fuera de alcance tambien es una decision suya)."""
    from agentes import redactor_base_almacen as ba
    from test_redactor_base_almacen import KW
    (c,) = solo_puntos(verificar(punto()))
    tid = ba.crear(db, "P1", tipo="FRS", **KW)
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    assert ba.agregar_items(db, tid, "P1", "T01", [c, {**c, "texto": c["texto"] + " otra"}], "d")
    assert ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    filas = ba.filas_de(db, tid)
    assert [f["estado"] for f in filas] == ["propuesto", "propuesto"] and {f["clase"] for f in filas} == {af.CLASE_CONTRADICCION}
    assert ba.decidir(db, pf.PERFIL, "P1", tid, [filas[0]["id"]], {"decision": "aceptar"}, "ana") == 1
    assert ba.decidir(db, pf.PERFIL, "P1", tid, [filas[1]["id"]], {"decision": "descartar"}, "ana") == 1
    f = {x["id"]: x for x in ba.filas_de(db, tid)}
    assert f[filas[0]["id"]]["estado"] == "aceptado" and f[filas[0]["id"]]["decidido_por"] == "ana"
    assert f[filas[1]["id"]]["estado"] == "descartado" and f[filas[1]["id"]]["decidido_por"] == "ana"


def test_la_contradiccion_exige_cita_literal_de_cada_fuente_citas_distintas_y_un_hecho_comun():
    assert verificar(punto())["descartados"] == {}
    inventada = punto(citas={**CITAS, "d1:i2": "Una frase que esa fuente no dice."})
    assert verificar(inventada)["descartados"] == {"cita_no_literal": 1}
    assert verificar(punto(citas={**CITAS, "d1:i2": CITAS["d1:i1"]}))["descartados"] == {"cita_no_literal": 1}      # no esta en la fuente b
    assert verificar(punto(hecho="alarma"))["descartados"] == {"sin_hecho_comun": 1}
    assert verificar(punto(hecho="x"))["descartados"] == {"forma": 1}
    assert {"cita_no_literal", "citas_iguales", "sin_hecho_comun", "ya_declarado_en_urs"} <= set(mod.MOTIVOS_DESCARTE)
    esq = mod.esquema_salida()
    assert esq["$defs"]["contradiccion"]["required"] == ["hecho", "origenes", "texto"] and "cita" in esq["$defs"]["origen_citado"]["properties"]


def test_dos_fuentes_que_no_se_oponen_no_dan_contradiccion():
    """Una dice algo de un hecho y la otra otra cosa: sin una palabra del hecho en las dos citas, se descarta con motivo cerrado."""
    p = punto(hecho="alarma")
    assert verificar(p)["descartados"] == {"sin_hecho_comun": 1}


def test_una_contradiccion_que_el_urs_ya_declaro_no_se_crea_en_el_frs():
    p = copy.deepcopy(tfd.PAQUETE) if hasattr(tfd, "PAQUETE") else None
    paquete = copy.deepcopy(PAQUETE_C)
    from agentes import redactor_perfil_frs as perf
    fuente = perf.columna_fuente(punto()["origenes"], paquete)
    paquete["urs"]["puntos_abiertos"] = [{"texto": PUNTO + " segun el URS", "fuente": fuente}]
    v = ver(con_puntos(punto(), tanda="T01"), T01, paquete)
    assert v["descartados"] == {"ya_declarado_en_urs": 1} and not solo_puntos(v)


def test_el_mismo_conjunto_de_fuentes_en_otra_tanda_es_la_misma_contradiccion():
    (c,) = solo_puntos(verificar(punto()))
    nuevo = {**c, "texto": c["texto"] + " otra vez", "tanda": "T02"}
    previa = {"id": "x", "tanda": "T01", "estado": "propuesto", "clase": c["clase"], "texto": c["texto"], "origenes": c["origenes"]}
    ok, desc = mod.repetidos([nuevo], [previa["texto"]], None, previas=[previa])
    assert ok == [] and desc == {"duplicado": 1}


def _con_fuentes(monkeypatch, textos, citas, hecho="retencion"):
    """_motivo_contradiccion con el texto de cada origen dado a mano: {ref: texto de la fuente}."""
    monkeypatch.setattr(mod, "_texto_del_origen", lambda o, paquete: textos[o["ref"]])
    p = {"hecho": hecho, "texto": PUNTO, "origenes": [{"tipo": "manual", "ref": r, "cita": c} for r, c in citas.items()]}
    return mod._motivo_contradiccion(p, {})


def test_una_cita_que_es_un_trozo_de_otra_palabra_o_cifra_no_es_literal(monkeypatch):
    textos = {"a": "El tiempo de retencion es de 130 minutos por lote.", "b": "El tiempo de retencion es de 60 minutos por lote."}
    assert _con_fuentes(monkeypatch, textos, {"a": "retencion es de 30 minutos por lote", "b": "retencion es de 60 minutos por lote"}) == "cita_no_literal"
    assert _con_fuentes(monkeypatch, textos, {"a": "retencion es de 130 minutos por lote", "b": "retencion es de 60 minutos por lote"}) is None


def test_una_cita_que_omite_la_negacion_que_la_precede_en_la_fuente_no_es_literal(monkeypatch):
    textos = {"a": "En el sistema no se permite borrar el registro de retencion.", "b": "En el sistema se permite borrar el registro de retencion."}
    assert _con_fuentes(monkeypatch, textos, {"a": "se permite borrar el registro de retencion", "b": "sistema se permite borrar el registro de retencion"}) == "cita_no_literal"
    assert _con_fuentes(monkeypatch, textos, {"a": "no se permite borrar el registro de retencion", "b": "sistema se permite borrar el registro de retencion"}) is None


def test_si_no_se_puede_leer_un_origen_la_contradiccion_se_descarta(monkeypatch):
    def falla(o, paquete):
        raise KeyError("origen")
    monkeypatch.setattr(mod, "_texto_del_origen", falla)
    p = {"hecho": "retencion", "texto": PUNTO, "origenes": [{"tipo": "manual", "ref": r, "cita": "tiempo de retencion " + r} for r in ("a", "b")]}
    assert mod._motivo_contradiccion(p, {}) == "cita_no_literal"


# ── «Misma cuestion»: una contradiccion solo vale si las dos citas hablan de lo mismo (textos inventados) ────────────────────────

def _cuestion(monkeypatch, a, b, hecho):
    """Las dos citas son la fuente completa de cada origen: lo unico que decide es si hablan de la misma cuestion."""
    return _con_fuentes(monkeypatch, {"a": a, "b": b}, {"a": a.rstrip("."), "b": b.rstrip(".")}, hecho=hecho)


def test_30_dias_en_un_manual_contra_90_dias_en_un_procedimiento_sigue_saliendo(monkeypatch):
    a = "Las cuentas inactivas se bloquean a los 30 días."
    b = "Una cuenta inactiva se bloquea a los 90 días."
    assert _cuestion(monkeypatch, a, b, "inactiva") is None


def test_el_mismo_sujeto_con_otro_rol_sin_cifras_sigue_saliendo(monkeypatch):
    a = "La liberación del lote la aprueba el jefe de calidad."
    b = "La liberación del lote la aprueba el director técnico."
    assert _cuestion(monkeypatch, a, b, "liberación") is None


def test_3_intentos_contra_2_intentos_sigue_saliendo(monkeypatch):
    a = "El usuario se bloquea tras 3 intentos fallidos."
    b = "La cuenta se bloquea luego de 2 intentos fallidos."
    assert _cuestion(monkeypatch, a, b, "intentos") is None


def test_un_archivo_incompleto_ignorado_contra_una_recepcion_periodica_se_descarta_por_magnitud_ni_sujeto(monkeypatch):
    a = "El sistema ignora sin aviso el archivo incompleto que llega del equipo."
    b = "La recepción de datos del equipo se hace cada 60 minutos."
    assert _cuestion(monkeypatch, a, b, "equipo") == "sin_magnitud_ni_sujeto_comun"


def test_el_motivo_al_reabrir_un_registro_contra_una_cita_que_no_trata_la_reapertura_se_descarta(monkeypatch):
    a = "Al reabrir un registro cerrado se exige consignar un motivo obligatorio."
    b = "El sistema conserva cada registro con su fecha y su usuario."
    assert _cuestion(monkeypatch, a, b, "registro") == "sin_magnitud_ni_sujeto_comun"


def test_misma_unidad_y_distinto_tema_se_descarta(monkeypatch):
    a = "Los registros de auditoría se retienen 30 días."
    b = "La contraseña debe cambiarse cada 90 días."
    assert mod._misma_cuestion("días", [a, b]) is False
    assert mod._misma_cuestion("inactiva", ["Las cuentas inactivas se bloquean a los 30 días.", "Una cuenta inactiva se bloquea a los 90 días."]) is True


def test_una_raiz_comun_sin_la_misma_unidad_y_valores_distintos_no_alcanza():
    assert mod._misma_cuestion("lotes", ["El usuario libera el lote.", "El usuario consulta el informe."]) is False
    assert mod._misma_cuestion("usuario", ["El usuario conserva su historial 30 días.", "El usuario cambia su clave cada 90 días."]) is False     # raiz generica del dominio
    assert mod._misma_cuestion("historial", ["El historial dura 30 días.", "El historial del lote se retiene 90 días."]) is True      # raiz propia y misma unidad con valores distintos
    assert mod._misma_cuestion("historial", ["El historial queda disponible. Otro dato dura 30 días.", "El historial del lote se retiene 90 días."]) is False   # no esta en la oracion de la cifra
    assert mod._misma_cuestion("usuario", ["El usuario conserva su historial 30 días.", "El usuario cambia su clave cada 30 días."]) is False   # mismo valor: no se oponen


def test_una_raiz_comun_y_sin_cifras_alcanza_si_difieren_en_un_actor_o_en_una_frecuencia():
    assert mod._misma_cuestion("aprueba", ["La baja la aprueba el jefe de calidad.", "La baja la aprueba el director técnico."]) is True
    assert mod._misma_cuestion("respaldo", ["El respaldo diario de la base.", "El respaldo semanal de la base."]) is True
    assert mod._misma_cuestion("respaldo", ["El respaldo se hace por turno.", "El respaldo se hace cada lote."]) is True
    assert mod._misma_cuestion("aprueba", ["Cada baja la aprueba el jefe de calidad.", "Esa solicitud la aprueba el jefe."]) is False     # mismo actor
    assert mod._misma_cuestion("aprueba", ["La baja la aprueba el jefe de calidad.", "El pedido lo aprueba la persona asignada."]) is False               # una sola nombra actor
    assert mod._misma_cuestion("respaldo", ["El respaldo diario de la base.", "El respaldo de la base se verifica."]) is False                 # una sola frecuencia


def test_una_raiz_comun_con_actor_o_frecuencia_distinta_sigue_saliendo_de_punta_a_punta(monkeypatch):
    assert _cuestion(monkeypatch, "La baja la aprueba el jefe de calidad.", "La baja la aprueba el director técnico.", "aprueba") is None
    assert _cuestion(monkeypatch, "El respaldo diario de la base.", "El respaldo semanal de la base.", "respaldo") is None


def test_el_motivo_nuevo_esta_en_los_motivos_de_descarte_y_la_ui_lo_conoce():
    assert "sin_magnitud_ni_sujeto_comun" in mod.MOTIVOS_DESCARTE
    with open(os.path.join(os.path.dirname(AQUI), "ui", "redactar-logica.js"), encoding="utf-8") as f:
        assert "sin_magnitud_ni_sujeto_comun" in f.read()


def test_el_descarte_por_misma_cuestion_se_cuenta_y_no_copia_texto():
    paquete = copy.deepcopy(PAQUETE_C)
    paquete["documentos"][0]["items"][1]["detalle"] = "El historial de cada muestra se consulta en pantalla."
    cita = "el historial de cada muestra se consulta en pantalla"
    v = ver(con_puntos(punto(hecho="muestra", citas={**CITAS, "d1:i2": cita})), T01, paquete)
    assert v["descartados"] == {"sin_magnitud_ni_sujeto_comun": 1} and not solo_puntos(v)
    assert "historial" not in json.dumps(v)


# ── _ya_en_urs: el URS escribe la fuente por sigla, el FRS por codigo y version ──────────────────────────────────────

def _orig(*refs):
    return [{"tipo": "manual", "ref": r} for r in refs]


def _con_abiertos(*fuentes):
    p = copy.deepcopy(PAQUETE_C)
    p["urs"]["puntos_abiertos"] = [{"texto": PUNTO if k == 0 else f"{PUNTO} numero {k}", "fuente": f} for k, f in enumerate(fuentes)]
    return p


def test_ya_en_urs_compara_el_formato_del_frs_con_el_del_urs():
    p = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6)")
    assert pf.columna_fuente(_orig("d1:i1", "d1:i2"), p) == "MAN-X-001 v1 §4.2 pág. 3 | MAN-X-001 v1 §4.5 pág. 6"      # no coincide con lo del URS
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), p, PUNTO) is True
    assert mod._ya_en_urs(_orig("d1:i2", "d1:i1"), p, PUNTO) is True                      # el orden no importa


def test_ya_en_urs_por_el_punto_completo_descarta_con_el_motivo_y_se_cuenta():
    paquete = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6)")
    v = ver(con_puntos(punto(), tanda="T01"), T01, paquete)
    assert v["descartados"] == {"ya_declarado_en_urs": 1} and not solo_puntos(v)


def test_ya_en_urs_un_punto_nuevo_o_un_urs_sin_puntos_no_descarta():
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), _con_abiertos(), PUNTO) is False
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), _con_abiertos("MAN §4.2 (pág. 3) | MAN §3.1 (pág. 2)"), PUNTO) is False      # solo una fuente en comun
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), _con_abiertos("MAN §4.2 (pág. 3)"), PUNTO) is False
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), _con_abiertos("MAN §9.9 (pág. 20) | MAN §8.1 (pág. 11)"), PUNTO) is False
    v = ver(con_puntos(punto(), tanda="T01"), T01, _con_abiertos("MAN §4.2 (pág. 3) | MAN §3.1 (pág. 2)"))
    assert v["descartados"] == {} and len(solo_puntos(v)) == 1


def test_ya_en_urs_un_subconjunto_de_al_menos_dos_fuentes_ya_esta_declarado():
    p = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6) | MAN §3.1 (pág. 2)")
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), p, PUNTO) is True


def test_ya_en_urs_pagina_con_y_sin_parentesis_y_el_mapa():
    p = _con_abiertos("MAN pág. 12 | MAN §4.2 (pág. 3)")
    p["documentos"][0]["items"].append({**copy.deepcopy(p["documentos"][0]["items"][0]), "ref": "d1:i7", "clave": "i7", "seccion": "", "pagina": 12})
    assert mod._ya_en_urs(_orig("d1:i7", "d1:i1"), p, PUNTO) is True                      # «MAN pág. 12»: sin seccion y sin parentesis
    pm = _con_abiertos("MAN §4.2 (pág. 3) | Mapa P1")
    assert mod._ya_en_urs([{"tipo": "manual", "ref": "d1:i1"}, {"tipo": "mapa", "ref": "P1"}], pm, PUNTO) is True
    assert mod._ya_en_urs([{"tipo": "manual", "ref": "d1:i1"}, {"tipo": "mapa", "ref": "P2"}], pm, PUNTO) is False


def test_ya_en_urs_con_dos_versiones_del_documento_en_el_paquete():
    p = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6)")
    d2 = copy.deepcopy(p["documentos"][0])
    d2.update(documento_id="d2", version="2")
    for k, it in enumerate(d2["items"]):
        it["ref"] = f"d2:i{k + 1}"
    p["documentos"].append(d2)
    # la sigla es la misma en las dos versiones y la pieza del URS no dice cual: cualquiera de las dos es la misma cita
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), p, PUNTO) is True
    assert mod._ya_en_urs(_orig("d2:i1", "d2:i2"), p, PUNTO) is True
    assert mod._ya_en_urs(_orig("d1:i1", "d2:i2"), _con_abiertos("MAN §4.2 (pág. 3) | MAN §9.9 (pág. 20)"), PUNTO) is False


# ── _puntos_heredados y _urs_en_punto_abierto: el mismo desencuentro de formato (URS «MAN §4.2 (pág. 3)», FRS «MAN-X-001 v1 §4.2 pág. 3») ──

def _item_con_origenes(*refs, clase="funcional"):
    return {"clase": clase, "estado": "propuesto", "texto": "Texto de prueba del requisito.", "origenes": _orig(*refs), "campos": {}}


def test_puntos_heredados_compara_las_fuentes_del_frs_con_las_del_urs_en_forma_canonica():
    p = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6)")
    # el requisito del FRS cita el item por origen: su columna sale «MAN-X-001 v1 §4.2 pág. 3» y el punto del URS dice «MAN §4.2 (pág. 3)»
    heredados = dfr._puntos_heredados([_item_con_origenes("d1:i1")], [], p)
    assert [h["texto"] for h in heredados] == [PUNTO]
    assert dfr._puntos_heredados([_item_con_origenes("d1:i1")], [], _con_abiertos("MAN §9.9 (pág. 20) | MAN §8.1 (pág. 11)")) == []


def test_puntos_heredados_no_repite_el_punto_que_la_tanda_ya_declaro_con_las_mismas_fuentes():
    p = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6)")
    propio = [{"texto": PUNTO + " de la muestra", "origenes": _orig("d1:i1", "d1:i2")}]
    assert dfr._puntos_heredados([_item_con_origenes("d1:i1")], propio, p) == []


def test_puntos_heredados_con_las_mismas_fuentes_pero_otro_tema_se_heredan_los_dos():
    p = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6)")
    propio = [{"texto": "Las fuentes difieren sobre la frecuencia del respaldo del servidor.", "origenes": _orig("d1:i1", "d1:i2")}]
    assert [h["texto"] for h in dfr._puntos_heredados([_item_con_origenes("d1:i1")], propio, p)] == [PUNTO]


def test_ya_en_urs_con_las_mismas_fuentes_pero_otro_tema_no_descarta_y_el_punto_sale():
    paquete = _con_abiertos("MAN §4.2 (pág. 3) | MAN §4.5 (pág. 6)")
    paquete["urs"]["puntos_abiertos"][0]["texto"] = "Las fuentes difieren sobre la frecuencia del respaldo del servidor."
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), paquete, PUNTO) is False
    v = ver(con_puntos(punto(), tanda="T01"), T01, paquete)
    assert v["descartados"] == {} and len(solo_puntos(v)) == 1
    assert mod._ya_en_urs(_orig("d1:i1", "d1:i2"), paquete) is False          # sin texto no se puede decir que sea el mismo tema


def test_urs_en_punto_abierto_compara_las_fuentes_del_frs_con_las_del_urs_en_forma_canonica():
    p = copy.deepcopy(PAQUETE_C)
    p["urs"]["puntos_abiertos"] = []
    punto_frs = _item_con_origenes("d1:i1", "d1:i2", clase=af.CLASE_PUNTO)
    sin = [{"id": "URS-X", "tipo": "D", "criticidad": "MEDIO", "fuente": "MAN §4.2 (pág. 3)"},
           {"id": "URS-Y", "tipo": "D", "criticidad": "MEDIO", "fuente": "MAN §9.9 (pág. 20)"}]
    assert [r["id"] for r in dfr._urs_en_punto_abierto(sin, [punto_frs], p)] == ["URS-X"]
