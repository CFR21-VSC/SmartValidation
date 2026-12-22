"""Segunda lectura del HLRA: contrato `Verificacion` del perfil, fuentes de cada item, interruptor, brechas inferidas y correcciones.
Datos inventados; sin base ni red salvo donde se indica."""
import os
import sys
from types import SimpleNamespace

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import config, redactor_base_rutas as rr, redactor_perfiles, redactor_verif_hlra as vh, verificador_items as vi  # noqa: E402
from agentes import redactor_perfil_frs, redactor_perfil_hlra, redactor_perfil_urs  # noqa: E402
from agentes.redactor_base_perfil import Verificacion  # noqa: E402
from test_redactor_hlra_modelo import R1, R2, R3, R4, o, paquete  # noqa: E402


def fila(id_, clase, texto, origenes, **kw):
    return {"id": id_, "clase": clase, "texto": texto, "origenes": origenes, "campos": kw.pop("campos", {}), "estado": "propuesto",
            "confirmado": kw.pop("confirmado", {}), **kw}


# ── T1: contrato, items y fuentes ────────────────────────────────────────────────────────────────────

def test_items_solo_clases_verificables():
    p = paquete()
    filas = [fila(f"f{k}", c, "Texto de prueba suficientemente largo", [o(R1)]) for k, c in enumerate(
        ("alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha", "estrategia", "conclusion"))]
    r = vh.items(filas, p)
    assert [x["fila_id"] for x in r] == ["f0", "f1", "f2", "f3", "f4"]
    assert vh.VERIFICACION.clases == vh.CLASES and "estrategia" not in vh.CLASES and "conclusion" not in vh.CLASES
    assert all(set(x) == {"fila_id", "texto", "fuentes"} for x in r)


def test_fuentes_son_las_del_item_y_ninguna_otra():
    p = paquete()
    f = fila("a", "funcion", "Control de acceso", [o(R1), o(R1), o(R4)])
    fuentes = vh.fuentes_de(f, p)
    assert len(fuentes) == 2                                # el repetido no se manda dos veces
    assert "Control de acceso" in fuentes[0] and "Bloquea la cuenta tras 5 intentos fallidos." in fuentes[0]
    assert "Se bloquea tras 5 intentos." in fuentes[0]
    assert "Respaldo semanal" in fuentes[1]
    todo = " ".join(fuentes)
    assert "Registro de muestras" not in todo and "El respaldo se hace cada noche" not in todo      # R2 y R3 no las cita
    # ficha, descripcion y un origen que no existe
    g = fila("b", "alcance_incluido", "Sin componentes de IA en el sistema", [o("ia", "ficha"), o("", "descripcion"), o("zz:no")])
    fs = vh.fuentes_de(g, p)
    assert len(fs) == 2 and "Sin componentes de IA" in fs[0] and "gestión de muestras" in fs[1]
    assert vh.fuentes_de(fila("c", "funcion", "x", [o("zz:no")]), p) == []


def test_el_texto_es_el_vigente_y_el_hash_cambia_si_se_edita():
    f = fila("a", "funcion", "Control de acceso", [o(R1)])
    assert vh.texto_de_verificacion(f) == "Control de acceso"
    h = vh.hash_texto(vh.texto_visto(f))
    assert len(h) == 16 and h == vh.hash_texto(vh.texto_visto(dict(f)))
    assert vh.hash_texto(vh.texto_visto({**f, "texto": "Control de acceso editado"})) != h
    # lo que se mide es el texto saneado: un delimitador del mensaje no pasa
    assert "<texto" not in vh.texto_visto({**f, "texto": "uno <texto> dos"})


def test_el_perfil_de_hlra_declara_la_verificacion_y_los_otros_no():
    assert isinstance(redactor_perfil_hlra.PERFIL.verificacion, Verificacion)
    assert redactor_perfil_urs.PERFIL.verificacion is None and redactor_perfil_frs.PERFIL.verificacion is None
    assert redactor_perfil_hlra.PERFIL.verificacion.agente in config.AGENTES_VERIFICABLES
    assert vh.MAXIMO == 8 + 8 + 7 + 10 + 12 and vh.TIPICO < vh.MAXIMO


def test_el_registro_rechaza_una_verificacion_mal_formada():
    import dataclasses
    malo = dataclasses.replace(redactor_perfil_hlra.PERFIL, verificacion=dataclasses.replace(vh.VERIFICACION, agente="otro"))
    with pytest.raises(ValueError):
        redactor_perfiles._validar(malo)
    redactor_perfiles._validar(redactor_perfil_hlra.PERFIL)


# ── T1: interruptor ──────────────────────────────────────────────────────────────────────────────────

def servidor(prod, redactores="HLRA"):
    return SimpleNamespace(config=SimpleNamespace(_IS_PROD=prod))


@pytest.fixture
def limpio(monkeypatch):
    for k in ("VERIFICADOR_HABILITADO", "VERIFICADOR_AGENTES", "REDACTORES_HABILITADOS", "REDACTOR_URS_HABILITADO"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(rr.alm, "tabla_disponible", lambda: True)
    return monkeypatch


def test_interruptor_apagado_en_produccion_por_defecto(limpio):
    limpio.setenv("REDACTORES_HABILITADOS", "HLRA")
    p = redactor_perfil_hlra.PERFIL
    assert rr.habilitada_verificacion(servidor(True), p) is False             # produccion sin valor: apagado
    assert rr.habilitada_verificacion(servidor(False), p) is True              # fuera de produccion: encendido
    limpio.setenv("VERIFICADOR_HABILITADO", "1")
    assert rr.habilitada_verificacion(servidor(True), p) is True
    limpio.setenv("VERIFICADOR_AGENTES", "NINGUNO")
    assert rr.habilitada_verificacion(servidor(True), p) is False
    limpio.setenv("VERIFICADOR_AGENTES", "lector,hlra")
    assert rr.habilitada_verificacion(servidor(True), p) is True


def test_interruptor_lista_desconocida_apaga(limpio):
    limpio.setenv("REDACTORES_HABILITADOS", "HLRA")
    limpio.setenv("VERIFICADOR_HABILITADO", "1")
    limpio.setenv("VERIFICADOR_AGENTES", "HLRA,inventado")
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_hlra.PERFIL) is False
    limpio.setenv("VERIFICADOR_AGENTES", "")
    limpio.setenv("VERIFICADOR_HABILITADO", "quizas")                          # un valor que no se reconoce apaga
    assert rr.habilitada_verificacion(servidor(False), redactor_perfil_hlra.PERFIL) is False


def test_el_interruptor_exige_el_tipo_habilitado_y_un_perfil_con_verificacion(limpio):
    limpio.setenv("VERIFICADOR_HABILITADO", "1")
    limpio.setenv("REDACTORES_HABILITADOS", "URS")                             # HLRA apagado como redactor: tampoco se verifica
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_hlra.PERFIL) is False
    limpio.setenv("REDACTORES_HABILITADOS", "URS,HLRA,FRS")
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_urs.PERFIL) is False      # URS no declara verificacion
    assert rr.habilitada_verificacion(servidor(True), redactor_perfil_hlra.PERFIL) is True


def test_la_fila_publica_no_expone_las_claves_reservadas_en_confirmado():
    item = {"id": "a" * 32, "tanda": "T01", "orden": 0, "clase": "funcion", "grupo": "G", "texto": "Control de acceso", "origenes": [],
            "campos": {}, "estado": "propuesto", "confirmado": {"criticidad": "ALTO", "_verif": {"v": "parcial"}, "_pregunta": {"inf": True}}}
    assert redactor_perfil_hlra.fila_publica(item, None)["confirmado"] == {"criticidad": "ALTO"}


# ── T4: brechas inferidas, preguntas y cascada ───────────────────────────────────────────────────────────────────────────

import copy  # noqa: E402

from agentes import redactor_afirmaciones as af, redactor_base_almacen as ba  # noqa: E402
from test_redactor_hlra_documento import armar as armar_hlra, brecha as brecha_doc, items_base  # noqa: E402
from test_redactor_hlra_modelo import _it  # noqa: E402

R5 = "d1:i5"
CAMPOS_BRECHA = {"titulo": "Respaldo sin evidencia", "control": "Definir un procedimiento que registre cada verificación del respaldo.",
                 "impacto": "Posible pérdida de datos.", "severidad": "mayor", "tema": "respaldo_restauracion", "contradiccion": False}


def paquete_con_ausencia():
    p = copy.deepcopy(paquete())
    p["documentos"][0]["items"].append(_it(R5, "Verificación del respaldo", "El manual no describe cómo se verifica el respaldo del sistema.", ["No se verifica el respaldo."]))
    return p


def brecha_fila(origenes, **campos):
    return fila("b1", "brecha", "El manual no describe la verificación del respaldo.", origenes, campos={**CAMPOS_BRECHA, **campos})


def test_brecha_con_contradiccion_es_declarada():
    f = brecha_fila([o(R1), o(R4)], contradiccion=True)
    assert vh.es_inferida(f, paquete()) is False and vh.brecha_declarada(f["campos"], []) is True


def test_brecha_con_ausencia_documentada_es_declarada():
    f = brecha_fila([o(R5)])
    assert vh.es_inferida(f, paquete_con_ausencia()) is False
    assert vh.brecha_declarada(CAMPOS_BRECHA, ["Respaldo. No hay verificación del respaldo en ningún procedimiento."]) is True
    assert vh.brecha_declarada(CAMPOS_BRECHA, ["Sin verificación del respaldo; carece de evidencia"]) is True


def test_brecha_sin_ausencia_es_inferida():
    p = paquete_con_ausencia()
    assert vh.es_inferida(brecha_fila([o(R3)]), p) is True                  # la fuente dice lo que se hace, no lo que falta
    # una ausencia documentada de OTRA cosa no declara esta brecha
    assert vh.brecha_declarada(CAMPOS_BRECHA, ["No tiene exportación de reportes en formato hoja de calculo."]) is False
    assert vh.es_inferida(brecha_fila([o(R1)]), p) is True
    assert vh.es_inferida(brecha_fila([o("zz:no")]), p) is True            # sin fuentes que la declaren: se pregunta
    assert vh.es_inferida(brecha_fila([o(R3)]), None) is True              # sin paquete: se pregunta
    assert vh.es_inferida(fila("a", "funcion", "Control de acceso", [o(R1)]), p) is False      # solo las brechas


def test_la_marca_de_declarada_o_inferida_la_decide_el_codigo_no_el_modelo():
    # el modelo no tiene un campo para declarar la brecha como declarada: solo `contradiccion`, que el codigo exige respaldada en dos documentos
    assert "declarada" not in " ".join(CAMPOS_BRECHA) and vh.brecha_declarada({"contradiccion": "si"}, []) is False


def test_dependientes_son_las_viñetas_de_estrategia_que_nombran_el_item():
    est = lambda i, t: {"id": i, "clase": "estrategia", "texto": t, "texto_original": t}      # noqa: E731
    filas = [fila("f", "funcion", "Control de acceso", []), fila("b", "brecha", "d", [], campos=CAMPOS_BRECHA),
             est("e1", "Verificar en la calificación la función: Control de acceso."), est("e2", "Cubrir la brecha: Respaldo sin evidencia."),
             est("e3", "Verificar en la calificación la función: Otra función."), est("e4", "Revisar la evidencia del proveedor sobre: Control de acceso.")]
    assert vh.dependientes(filas[0], filas) == ["e1", "e4"] and vh.dependientes(filas[1], filas) == ["e2"]
    assert vh.dependientes(fila("x", "proceso", "P", []), filas) == [] and vh.VERIFICACION.dependientes is vh.dependientes
    # editada por la persona: se sigue encontrando por el texto original
    editada = {**filas[0], "texto": "Control de acceso editado", "texto_original": "Control de acceso"}
    assert vh.dependientes(editada, filas) == ["e1", "e4"]


def test_respuesta_no_marca_origen_persona():
    item = {"id": "a" * 32, "tanda": "T01", "orden": 0, "clase": "brecha", "grupo": "G", "texto": "t", "origenes": [o(R3)],
            "campos": CAMPOS_BRECHA, "estado": "propuesto", "confirmado": {"_pregunta": {"inf": True, "resp": "no", "por": "ana", "en": 1796000000.0}}}
    p = paquete()
    assert redactor_perfil_hlra.fila_publica(item, p)["fuente"].endswith(" | Confirmada por ana, 2026-11-30")
    sin_resp = {**item, "confirmado": {"_pregunta": {"inf": True}}}
    assert "Confirmada" not in redactor_perfil_hlra.fila_publica(sin_resp, p)["fuente"]
    si = {**item, "confirmado": {"_pregunta": {"inf": True, "resp": "si", "por": "ana", "en": 1.0}}}
    assert "Confirmada" not in redactor_perfil_hlra.fila_publica(si, p)["fuente"]


# Las pruebas de almacen con el perfil real del HLRA: la pregunta, la cascada y el documento.

def _sembrar_hlra(db):
    from agentes.redactor_base_almacen import crear, tomar_siguiente, agregar_items, finalizar, filas_de
    kw = dict(clave="k" * 64, huella_fuentes="h" * 64, modo="nuevo", base_rev=None, modelo="claude-sonnet-5-5", versiones={}, plan=[{"id": "T01"}],
              estimado_usd=0.3, techo_usd=1.0, usuario="adm")
    tid = crear(db, "P1", tipo="HLRA", **kw)
    assert tomar_siguiente(db, "d")["id"] == tid
    base = {"origenes": [o(R3)], "grupo": "G"}
    items = [{**base, "clase": "funcion", "texto": "Control de acceso", "campos": {"impacto": "x", "criticidad_propuesta": "ALTO", "verif_oq": "Sí"}},
             {**base, "clase": "brecha", "texto": "El manual no describe la verificación del respaldo.", "campos": CAMPOS_BRECHA,
              "marcas": {"_pregunta": {"inf": True}}},
             {**base, "clase": "estrategia", "texto": "Cubrir la brecha: Respaldo sin evidencia.", "campos": {}},
             {**base, "clase": "estrategia", "texto": "Verificar en la calificación la función: Control de acceso.", "campos": {}}]
    assert agregar_items(db, tid, "P1", "T01", items, "d")
    assert finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    return tid, {(f["clase"], f["texto"][:6]): f["id"] for f in filas_de(db, tid)}


@pytest.fixture
def basedb(tmp_path):
    import sqlite3
    from agentes import bitacora, lector_documentos, lector_lecturas, mapeador_almacen
    from test_agentes_filas_dict import DbDict
    c = sqlite3.connect(str(tmp_path / "v.db"), isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at REAL)")
    c.execute("INSERT INTO projects VALUES ('P1', 1.0)")
    for m in (bitacora, mapeador_almacen, lector_documentos, lector_lecturas):
        m.crear_tabla(c)
    ba.crear_tablas(c)
    yield DbDict(c)
    c.close()


def test_inferida_no_entra_sin_respuesta(basedb):
    tid, por = _sembrar_hlra(basedb)
    b = por[("brecha", "El man")]
    P = redactor_perfil_hlra.PERFIL
    assert ba.pendientes_de_confirmar(basedb, P, tid)["sin_decidir"] == 4           # el guardado responde 409 faltan_confirmaciones por esto
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(basedb, P, "P1", tid, [b], {"decision": "aceptar", "confirmar": {"severidad": "mayor"}}, "ana")
    assert e.value.razon == "verif_pendiente"
    with pytest.raises(ba.ErrorRedactor):
        ba.decidir(basedb, P, "P1", tid, [b], {"decision": "editar", "texto": "El manual no describe la verificación del respaldo ni su frecuencia.",
                                               "confirmar": {"severidad": "mayor"}}, "ana")
    # la pregunta es solo de la brecha inferida: la funcion se decide como siempre
    assert ba.decidir(basedb, P, "P1", tid, [por[("funcion", "Contro")]], {"decision": "aceptar", "confirmar": {"criticidad": "ALTO"}}, "ana") == 1


def test_respuesta_si_descarta(basedb):
    tid, por = _sembrar_hlra(basedb)
    r = ba.responder_pregunta(basedb, redactor_perfil_hlra.PERFIL, "P1", tid, por[("brecha", "El man")], "si", "ana")
    assert r["estado"] == "descartado"
    est = {f["id"]: f for f in ba.filas_de(basedb, tid)}
    assert est[por[("estrategia", "Cubrir")]]["estado"] == "descartado"          # la viñeta que la nombra se va con ella
    assert est[por[("estrategia", "Verifi")]]["estado"] == "propuesto"


def test_respuesta_no_se_no_entra(basedb):
    tid, por = _sembrar_hlra(basedb)
    P = redactor_perfil_hlra.PERFIL
    ba.responder_pregunta(basedb, P, "P1", tid, por[("brecha", "El man")], "no_se", "ana")
    filas = ba.filas_de(basedb, tid)
    assert next(f for f in filas if f["id"] == por[("brecha", "El man")])["estado"] == "descartado"
    assert ba.resumen_verificacion(filas)["sin_confirmar"] == 1 and ba.pendientes_de_confirmar(basedb, P, tid)["sin_decidir"] == 2   # no frena el guardado


def test_cascada_descarta_estrategia_que_nombra_la_brecha(basedb):
    tid, por = _sembrar_hlra(basedb)
    P = redactor_perfil_hlra.PERFIL
    b = por[("brecha", "El man")]
    ba.responder_pregunta(basedb, P, "P1", tid, b, "no_se", "ana")
    e = next(f for f in ba.filas_de(basedb, tid) if f["id"] == por[("estrategia", "Cubrir")])
    assert e["estado"] == "descartado" and e["confirmado"]["_verif"]["cascada_de"] == b


def test_recuperar_restaura_estrategia(basedb):
    tid, por = _sembrar_hlra(basedb)
    P = redactor_perfil_hlra.PERFIL
    b, e = por[("brecha", "El man")], por[("estrategia", "Cubrir")]
    ba.responder_pregunta(basedb, P, "P1", tid, b, "no_se", "ana")
    assert ba.responder_pregunta(basedb, P, "P1", tid, b, "no", "ana")["estado"] == "propuesto"      # re-respondible: la viñeta vuelve
    est = {f["id"]: f for f in ba.filas_de(basedb, tid)}
    assert est[e]["estado"] == "propuesto" and est[e]["confirmado"] == {} and est[b]["confirmado"]["_pregunta"]["resp"] == "no"
    # y una brecha descartada por la segunda lectura se recupera con su viñeta
    ba.decidir(basedb, P, "P1", tid, [b], {"decision": "descartar"}, "ana")
    assert ba.decidir(basedb, P, "P1", tid, [b], {"decision": "pendiente"}, "ana") == 1


def test_con_el_interruptor_apagado_no_hay_marcas_y_el_documento_es_igual():
    """Las claves reservadas no entran al documento: con o sin ellas, `armar` da lo mismo."""
    its = items_base(1)
    marcados = copy.deepcopy(its)
    for it in marcados:
        it["confirmado"] = {**it["confirmado"], "_verif": {"v": "parcial", "f": [[0, 3]], "d": {"salida": "guardar_igual"}},
                            "_pregunta": {"inf": True, "resp": "no"}}
    assert armar_hlra(its) == armar_hlra(marcados)


# ── T7: la correccion que propone el codigo (fuente candidata) ──────────────────────────────────────────────────────────

R6 = "d2:i6"
TEXTO_F = "Control de acceso con firmas electrónicas obligatorias"


def paquete_con_firmas(repetir=0):
    p = copy.deepcopy(paquete())
    p["documentos"][1]["items"].append(_it(R6, "Firmas del sistema", "Firmas electrónicas con doble factor para aprobar.", ["Firmas electrónicas con doble factor."]))
    for k in range(repetir):          # el termino pasa a ser de uso corriente: esta en muchas fuentes
        p["documentos"][0]["items"].append(_it(f"d1:x{k}", f"Otra {k}", "Usa firmas electrónicas.", ["Firmas electrónicas."]))
    return p


def parcial(texto, frag, origenes, clase="funcion", **kw):
    visto = vi._san(texto)
    i = visto.index(frag)
    v = {"v": "parcial", "m": "termino_de_otra_fuente", "f": [[i, i + len(frag)]], "th": vh.hash_texto(visto), "vv": "x"}
    return fila("f1", clase, texto, origenes, confirmado={"_verif": v}, **kw)


def test_candidata_unica_se_propone():
    f = parcial(TEXTO_F, "firmas electrónicas", [o(R2)])
    c = vh.candidatas(f, paquete_con_firmas())
    assert c == [{"tipo": "manual", "ref": R6, "rotulo": "SOP-USO-001: Firmas del sistema"}]
    assert vh.VERIFICACION.candidatas is vh.candidatas


def test_sin_candidata_solo_corregir_quitar_guardar():
    p = paquete_con_firmas()
    assert vh.candidatas(parcial("Control de acceso con biometría facial", "biometría facial", [o(R2)]), p) == []      # no esta en ninguna fuente
    assert vh.candidatas(parcial(TEXTO_F, "firmas electrónicas", [o(R2)]), paquete_con_firmas(repetir=3)) == []       # uso corriente: en muchas fuentes
    assert vh.candidatas(parcial(TEXTO_F, "firmas electrónicas", [o(R6)]), p) == []                                    # ya la cita
    sin_marca = fila("f1", "funcion", TEXTO_F, [o(R2)])
    assert vh.candidatas(sin_marca, p) == []
    sin_ver = fila("f1", "funcion", TEXTO_F, [o(R2)], confirmado={"_verif": {"v": "sin_verificar", "c": "tope", "m": "ninguno", "f": [], "th": "0" * 16}})
    assert vh.candidatas(sin_ver, p) == []
    # el texto cambio despues de verificarlo: los desplazamientos ya no valen
    editado = {**parcial(TEXTO_F, "firmas electrónicas", [o(R2)]), "texto": "Otro texto distinto " + TEXTO_F}
    assert vh.candidatas(editado, p) == []


def test_una_brecha_solo_cita_items_de_manual():
    p = paquete_con_firmas()
    p["ficha"] = {**p["ficha"], "roles_usuarios": {"detalle": "Firmas electrónicas con doble factor"}}
    p["documentos"][1]["items"].pop()                       # el item de manual ya no esta: solo queda la ficha como fuente
    f = parcial(TEXTO_F, "firmas electrónicas", [o(R2)], clase="brecha", campos=CAMPOS_BRECHA)
    assert vh.candidatas(f, p) == []
    g = {**f, "clase": "funcion"}
    assert [c["tipo"] for c in vh.candidatas(g, p)] == ["ficha"] and vh.candidatas(g, p)[0]["rotulo"] == "Ficha: roles"


def test_agregar_origen_pasa_los_mismos_controles():
    p = paquete_con_firmas()
    f = parcial(TEXTO_F, "firmas electrónicas", [o(R2)])
    bueno = {"tipo": "manual", "ref": R6}
    assert vh.agregar_origen(f, bueno, p) == [o(R2), o(R6)] and f["origenes"] == [o(R2)]      # no muta la fila
    for malo in (None, "x", {"tipo": "manual"}, {"tipo": "manual", "ref": R6, "x": 1}, {"tipo": "otro", "ref": R6},
                 {"tipo": "proceso", "ref": "PR1"}, {"tipo": "manual", "ref": 3}, {"tipo": "manual", "ref": "d9:no"},
                 {"tipo": "manual", "ref": R3},          # existe, pero no es una candidata: no vale lo que mande el cliente
                 {"tipo": "descripcion", "ref": "D"}, {"tipo": "ficha", "ref": "ia"}):
        assert vh.agregar_origen(f, malo, p) is None
    lleno = parcial(TEXTO_F, "firmas electrónicas", [o(R2), o(R1), o(R3)])
    assert vh.agregar_origen(lleno, bueno, p) is None                                          # ORIGENES_MAX = 3: no entra, la salida es corregir
    assert len(lleno["origenes"]) == 3


def test_el_almacen_agrega_el_origen_con_la_funcion_del_perfil(basedb):
    from agentes.redactor_base_almacen import agregar_items, crear, filas_de, finalizar, tomar_siguiente
    kw = dict(clave="k" * 64, huella_fuentes="h" * 64, modo="nuevo", base_rev=None, modelo="m", versiones={}, plan=[{"id": "T01"}], estimado_usd=0.1,
              techo_usd=1.0, usuario="adm")
    tid = crear(basedb, "P1", tipo="HLRA", **kw)
    tomar_siguiente(basedb, "d")
    agregar_items(basedb, tid, "P1", "T01", [{"clase": "funcion", "grupo": "G", "texto": TEXTO_F, "origenes": [o(R2)],
                                              "campos": {"impacto": "x", "criticidad_propuesta": "ALTO", "verif_oq": "Sí"}}], "d")
    (fid,) = [x["id"] for x in filas_de(basedb, tid)]
    p = paquete_con_firmas()
    visto = vi._san(TEXTO_F)
    i = visto.index("firmas electrónicas")
    assert ba.guardar_veredictos(basedb, redactor_perfil_hlra.PERFIL, tid, "P1",
                                 {fid: {"v": "parcial", "m": "termino_de_otra_fuente", "f": [[i, i + 19]], "c": None, "th": vh.hash_texto(visto), "vv": "x"}}, "d")
    finalizar(basedb, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    P = redactor_perfil_hlra.PERFIL
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir_verificacion(basedb, P, "P1", tid, fid, "confirmar_fuente", "ana", origen={"tipo": "manual", "ref": R3}, paquete=p)
    assert e.value.razon == "origen"
    ba.decidir_verificacion(basedb, P, "P1", tid, fid, "confirmar_fuente", "ana", origen={"tipo": "manual", "ref": R6}, paquete=p)
    f = filas_de(basedb, tid)[0]
    assert f["origenes"] == [o(R2), o(R6)] and f["confirmado"]["_verif"]["d"]["salida"] == "confirmar_fuente"


# ── T5: estimado que incluye la segunda lectura ───────────────────────────────────────────────────────

def test_estimar_verificacion_sale_del_paquete_y_es_un_solo_numero():
    p = paquete()
    e = vh.estimar(p, config.modelo_de(vi.AGENTE), None)
    assert set(e) == {"estimado_usd", "techo_usd", "lotes", "items_estimados"}
    assert e["items_estimados"] == vh.TIPICO and e["lotes"] == 2             # 20 items = dos lotes de hasta 15
    assert 0 < e["estimado_usd"] < e["techo_usd"] and e["techo_usd"] < 5
    # un paquete con fuentes mas largas cuesta mas, y el calculo es el mismo para el mismo paquete
    p2 = paquete()
    p2["documentos"][0]["items"][0]["detalle"] = "x" * 2000
    assert vh.estimar(p2, config.modelo_de(vi.AGENTE), None)["techo_usd"] > e["techo_usd"]
    assert vh.estimar(p, config.modelo_de(vi.AGENTE), None) == e


def test_estimar_techo_cubre_el_maximo_de_items():
    p = paquete()
    e = vh.estimar(p, config.modelo_de(vi.AGENTE), None)
    from agentes import lector_lecturas as ll
    un_lote = ll.techo_usd(vi.AGENTE, config.modelo_de(vi.AGENTE), 100)
    assert e["techo_usd"] >= un_lote * -(-vh.MAXIMO // vi.LOTE_MAX) * 0.5      # cubre los lotes de un HLRA lleno (no menos que la mitad de un lote cada uno)


def test_el_perfil_declara_el_estimador():
    assert redactor_perfil_hlra.PERFIL.verificacion.estimar is vh.estimar


# ── T6: fila publica con el veredicto ────────────────────────────────────────────────────────────────

def _item_verificado(texto, th_de=None, **verif):
    visto = vi._san(texto)
    v = {"v": "parcial", "m": "termino_de_otra_fuente", "f": [[0, 7]], "th": vh.hash_texto(th_de if th_de is not None else visto), "vv": "x", "en": 1.0, **verif}
    return {"id": "a" * 32, "tanda": "T01", "orden": 0, "clase": "alcance_incluido", "grupo": "G", "texto": texto, "origenes": [o(R1)], "campos": {},
            "estado": "propuesto", "confirmado": {"_verif": v}}


def test_la_fila_publica_resalta_solo_si_el_texto_es_el_que_vio_el_verificador():
    item = _item_verificado("Control de acceso del sistema")
    v = redactor_perfil_hlra.fila_publica(item, None)["verif"]
    assert v["texto_visto"] == "Control de acceso del sistema" and v["fragmentos"] == [[0, 7]] and v["desactualizado"] is False and v["abierto"] is True
    editado = {**item, "texto": "Otro texto distinto del anterior"}
    v2 = redactor_perfil_hlra.fila_publica(editado, None)["verif"]
    assert v2["desactualizado"] is True and v2["texto_visto"] is None and v2["fragmentos"] == []


def test_la_fila_publica_no_trae_veredicto_ni_pregunta_si_no_hubo_segunda_lectura():
    item = {**_item_verificado("Control de acceso del sistema"), "confirmado": {}}
    f = redactor_perfil_hlra.fila_publica(item, None)
    assert "verif" not in f and "pregunta" not in f


def test_la_pregunta_abierta_y_respondida():
    item = {**_item_verificado("Control de acceso del sistema"), "confirmado": {"_pregunta": {"inf": True}}}
    assert redactor_perfil_hlra.fila_publica(item, None)["pregunta"]["abierta"] is True
    item["confirmado"] = {"_pregunta": {"inf": True, "resp": "no_se", "por": "ana", "en": 5.0}}
    assert redactor_perfil_hlra.fila_publica(item, None)["pregunta"] == {"resp": "no_se", "abierta": False, "por": "ana", "en": 5.0}
