"""La conclusion del HLRA la arma el codigo con los items vigentes y la persona puede revisarla y editarla. Funciones puras, almacen en memoria y,
al final, las rutas reales con proveedor simulado. Datos inventados."""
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
import test_redactor_hlra_documento as th  # noqa: E402
from agentes import redactor_base_almacen as ba, redactor_base_autoverificar as av, redactor_hlra_documento as do, redactor_hlra_modelo as mod  # noqa: E402
from agentes import redactor_perfil_hlra as ph  # noqa: E402
from test_redactor_base_almacen import KW  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401
from test_redactor_hlra_modelo import paquete  # noqa: E402

TEXTO_BASE = ("Las fuentes relevadas describen 2 funciones críticas: Control de acceso, Registro de muestras; 1 brecha: Respaldo con frecuencia distinta.")


# ── Texto: determinista y sin lo que ya no esta ─────────────────────────────────────────────────────────────────

def test_el_mismo_conjunto_de_items_da_siempre_el_mismo_texto():
    a, b = do.armar_conclusion(th.items_base(2), paquete()), do.armar_conclusion(copy.deepcopy(th.items_base(2)), paquete())
    assert a == b and a["texto"].startswith("Las fuentes relevadas describen 2 funciones críticas")
    assert "2 brechas: Respaldo con frecuencia distinta, Respaldo con frecuencia distinta" in a["texto"]


def test_quitar_una_brecha_cambia_el_texto_y_los_conteos():
    its = th.items_base(3)
    assert "3 brechas" in do.armar_conclusion(its, paquete())["texto"]
    its[-1]["estado"] = "descartado"
    t = do.armar_conclusion(its, paquete())["texto"]
    assert "2 brechas" in t and "3 brechas" not in t
    for i in its:
        if i["clase"] == "brecha":
            i["estado"] = "descartado"
    assert "brecha" not in do.armar_conclusion(its, paquete())["texto"]


def test_la_huella_cambia_con_el_conjunto_y_con_el_nombre_pero_no_con_el_orden_de_decision():
    its = th.items_base(2)
    h = do.huella_conclusion(its)
    assert do.huella_conclusion(copy.deepcopy(its)) == h
    quitado = copy.deepcopy(its)
    quitado[-1]["estado"] = "descartado"
    assert do.huella_conclusion(quitado) != h
    renombrado = copy.deepcopy(its)
    renombrado[3]["texto"] = "Control de acceso por roles"
    assert do.huella_conclusion(renombrado) != h
    alcance = copy.deepcopy(its)
    alcance[0]["estado"] = "descartado"           # el alcance no entra en la conclusion
    assert do.huella_conclusion(alcance) == h


def test_el_documento_guardado_tiene_la_misma_estructura_con_y_sin_conclusion_calculada():
    its = th.items_base(1)
    sin = th.armar(its)["documento"]["secciones"]
    con_ = th.armar(its + [th.item(23, "conclusion", "Texto viejo del modelo")])["documento"]["secciones"]
    s1 = next(s for s in sin if s["tipo"] == "caja-conclusion")
    s2 = next(s for s in con_ if s["tipo"] == "caja-conclusion")
    assert set(s1) == set(s2) == {"tipo", "titulo", "parrafos"} and s2["titulo"] == "CONCLUSIÓN" and len(s2["parrafos"]) == 4
    assert s2["parrafos"][0].startswith("El sistema ") and s2["parrafos"][2].startswith("El IRO calculado")
    assert s2["parrafos"][3] == "Se identificaron 1 brecha(s), cada una con su control compensatorio."
    assert s2["parrafos"][1] == TEXTO_BASE and "Texto viejo" not in json.dumps(s2)
    assert [s["tipo"] for s in sin] == [s["tipo"] for s in con_][:len(sin)] or len(con_) == len(sin)


def test_una_aceptada_con_texto_guardado_por_el_modelo_se_recalcula_y_una_editada_aunque_este_aceptada_se_conserva():
    viejo = th.item(23, "conclusion", "Texto viejo del modelo", estado="aceptado")
    assert th.armar(th.items_base(1) + [viejo])["documento"]["secciones"][-2]["parrafos"][1] == TEXTO_BASE
    editada_y_aceptada = {**viejo, "editado": True, "texto": "Texto escrito por la persona sobre el sistema"}
    assert th.armar(th.items_base(1) + [editada_y_aceptada])["documento"]["secciones"][-2]["parrafos"][1] == "Texto escrito por la persona sobre el sistema"


# ── El modelo ya no la escribe ──────────────────────────────────────────────────────────────────────────────────

def test_el_esquema_y_la_instruccion_no_piden_conclusion():
    for calificado in (False, True):
        esq = mod.esquema_salida(calificado)
        assert "conclusion" not in esq["properties"] and "conclusion" not in esq["required"]
        assert "conclusion" not in json.dumps(esq).lower()
    texto = (mod.texto_sistema() + mod.texto_sistema_calificado()).lower()
    assert "conclusion" not in texto and "conclusión" not in texto


def test_una_respuesta_vieja_con_conclusion_del_modelo_se_acepta_y_el_texto_se_ignora():
    from test_redactor_hlra_modelo import conclusion, salida, ver
    sin = ver(salida())
    vieja = ver(salida(conclusion=conclusion("Texto que el modelo escribia antes y que el codigo no usa para nada, de largo suficiente.")))
    for v in (sin, vieja):
        assert v["forma_ok"] is True and [i["texto"] for i in v["items"] if i["clase"] == "conclusion"] == [do.armar_conclusion(v["items"], paquete())["texto"]]
    assert "Texto que el modelo" not in json.dumps(vieja["items"], ensure_ascii=False)


# ── Almacen: lo que ve la persona sale de los items vigentes ───────────────────────────────────────────────────

PERFIL = ph.PERFIL
BRECHAS = ("Respaldo sin frecuencia fija", "Acceso compartido entre usuarios", "Registro de cambios incompleto")


def _item(clase, texto, campos=None):
    return {"clase": clase, "grupo": clase, "texto": texto, "origenes": [{"tipo": "manual", "ref": "aaaaaaaa:0123456789abcdef"}],
            "campos": campos or {}}


def sembrar(db):
    """Trabajo en curso con dos funciones, tres brechas, la vineta que cubre la primera brecha y la conclusion que armo el codigo."""
    tid = ba.crear(db, "P1", tipo="HLRA", **KW)
    assert ba.tomar_siguiente(db, "d")["id"] == tid
    items = [_item("funcion", "Control de acceso"), _item("funcion", "Registro de muestras")]
    items += [_item("brecha", f"Descripcion larga de la brecha {k} del sistema", {"titulo": t}) for k, t in enumerate(BRECHAS)]
    items += [_item("estrategia", f"Cubrir la brecha: {BRECHAS[0]}."), _item("conclusion", "texto inicial")]
    assert ba.agregar_items(db, tid, "P1", "T01", items, "d")
    return tid


def filas(db, tid):
    return ba.filas_de(db, tid)


def por_texto(db, tid, clave):
    return next(f for f in filas(db, tid) if f["clase"] == "brecha" and f["campos"].get("titulo") == clave or f["texto"] == clave)


def vista(db, tid, paq=None):
    """La conclusion tal como la pide la pantalla (propuesta) y la fila publica."""
    p = ba.propuesta(db, PERFIL, "P1", tid, paquete=paq if paq is not None else paquete())
    c = next(f for f in p["filas"] if f["clase"] == "conclusion")
    return c, ph.fila_publica(c, paq if paq is not None else paquete())


def veredicto(db, tid, fila, v):
    return {"v": v, "m": "contradice_la_fuente" if v == "no_sostenido" else "ninguno", "f": [], "c": None,
            "th": ba.huella_texto_visto(ba.vi._san(fila["texto"])), "vv": "x"}


def test_la_pantalla_muestra_la_conclusion_calculada_con_los_items_vigentes(db):
    tid = sembrar(db)
    c, pub = vista(db, tid)
    assert c["texto"].startswith("Las fuentes relevadas describen 2 funciones críticas: Control de acceso, Registro de muestras; 3 brechas: ")
    assert all(b in c["texto"] for b in BRECHAS) and "texto inicial" not in c["texto"]
    assert pub["derivado"] == {"editada": False, "desactualizada": False} and pub["texto"] == c["texto"] and pub["editado"] is False
    assert ba.filas_de(db, tid)[-1]["texto"] == "texto inicial"            # lo guardado no se toca al mirar


def test_quitar_una_brecha_por_decision_cambia_la_conclusion_y_volver_a_pendiente_la_restaura(db):
    tid = sembrar(db)
    b = por_texto(db, tid, BRECHAS[1])
    ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    assert ba.decidir(db, PERFIL, "P1", tid, [b["id"]], {"decision": "descartar"}, "ana") == 1
    c, _ = vista(db, tid)
    assert "2 brechas" in c["texto"] and BRECHAS[1] not in c["texto"] and "3 brechas" not in c["texto"]
    assert ba.decidir(db, PERFIL, "P1", tid, [b["id"]], {"decision": "pendiente"}, "ana") == 1
    assert "3 brechas" in vista(db, tid)[0]["texto"] and BRECHAS[1] in vista(db, tid)[0]["texto"]


def test_quitar_por_segunda_lectura_y_por_cascada_cambia_la_conclusion_y_recuperar_la_restaura(db):
    tid = sembrar(db)
    b0, f0 = por_texto(db, tid, BRECHAS[0]), por_texto(db, tid, "Control de acceso")
    r = {b0["id"]: veredicto(db, tid, b0, "no_sostenido"), f0["id"]: veredicto(db, tid, f0, "no_sostenido")}
    assert ba.guardar_veredictos(db, PERFIL, tid, "P1", r, "d") is True
    ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    est = next(f for f in filas(db, tid) if f["clase"] == "estrategia")
    assert est["estado"] == "descartado" and est["confirmado"]["_verif"]["cascada_de"] == b0["id"]          # la vineta se fue por cascada
    c, _ = vista(db, tid)
    assert "1 función crítica: Registro de muestras" in c["texto"] and "Control de acceso" not in c["texto"]
    assert "2 brechas" in c["texto"] and BRECHAS[0] not in c["texto"]
    ba.recuperar(db, "P1", tid, b0["id"], "ana")
    ba.recuperar(db, "P1", tid, f0["id"], "ana")
    assert vista(db, tid)[0]["texto"].startswith("Las fuentes relevadas describen 2 funciones críticas") and "3 brechas" in vista(db, tid)[0]["texto"]


def test_quitar_una_brecha_por_la_pregunta_de_brecha_inferida_tambien_la_saca(db):
    tid = sembrar(db)
    b = por_texto(db, tid, BRECHAS[2])
    ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    con_pregunta = ba._json({"_pregunta": {"inf": True}})
    db.execute("UPDATE redactor_items SET confirmado_json = ? WHERE id = ?", (con_pregunta, b["id"]))
    assert ba.responder_pregunta(db, PERFIL, "P1", tid, b["id"], "si", "ana")["estado"] == "descartado"
    assert "2 brechas" in vista(db, tid)[0]["texto"]
    assert ba.responder_pregunta(db, PERFIL, "P1", tid, b["id"], "no", "ana")["estado"] == "propuesto"
    assert "3 brechas" in vista(db, tid)[0]["texto"]


def test_sin_paquete_vigente_se_muestra_lo_guardado_y_no_se_inventa_un_texto_sin_interfaces(db):
    tid = sembrar(db)
    p = ba.propuesta(db, PERFIL, "P1", tid, paquete=None)
    c = next(f for f in p["filas"] if f["clase"] == "conclusion")
    assert c["texto"] == "texto inicial" and "derivado" not in c


def test_la_conclusion_editada_conserva_su_texto_y_queda_desactualizada_si_cambian_los_items(db):
    tid = sembrar(db)
    ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    cid = next(f["id"] for f in filas(db, tid) if f["clase"] == "conclusion")
    mio = "El sistema relevado queda con los controles de acceso y de respaldo descritos en las fuentes."
    assert ba.decidir(db, PERFIL, "P1", tid, [cid], {"decision": "editar", "texto": mio}, "ana") == 1
    c, pub = vista(db, tid)
    assert c["texto"] == mio and pub["derivado"] == {"editada": True, "desactualizada": False} and pub["editado"] is True
    assert "_concl" not in json.dumps(pub["confirmado"])                      # la marca interna no viaja al navegador
    b = por_texto(db, tid, BRECHAS[1])
    ba.decidir(db, PERFIL, "P1", tid, [b["id"]], {"decision": "descartar"}, "ana")
    c, pub = vista(db, tid)
    assert c["texto"] == mio and pub["derivado"] == {"editada": True, "desactualizada": True}          # no se pisa en silencio
    ba.decidir(db, PERFIL, "P1", tid, [b["id"]], {"decision": "pendiente"}, "ana")
    assert vista(db, tid)[1]["derivado"]["desactualizada"] is False          # volvio al mismo conjunto
    ba.decidir(db, PERFIL, "P1", tid, [cid], {"decision": "pendiente"}, "ana")      # y volver a pendiente la devuelve al texto calculado
    c, pub = vista(db, tid)
    assert c["texto"].startswith("Las fuentes relevadas describen") and pub["derivado"] == {"editada": False, "desactualizada": False}


def test_una_conclusion_editada_en_un_trabajo_anterior_sin_marca_no_se_da_por_desactualizada(db):
    tid = sembrar(db)
    ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    cid = next(f["id"] for f in filas(db, tid) if f["clase"] == "conclusion")
    db.execute("UPDATE redactor_items SET texto_editado = ?, estado = 'editado' WHERE id = ?", ("Texto de la persona de una version anterior", cid))
    b = por_texto(db, tid, BRECHAS[1])
    ba.decidir(db, PERFIL, "P1", tid, [b["id"]], {"decision": "descartar"}, "ana")
    c, pub = vista(db, tid)
    assert c["texto"] == "Texto de la persona de una version anterior" and pub["derivado"] == {"editada": True, "desactualizada": False}


# ── Autoverificacion: la conclusion editada tiene que seguir diciendo la verdad ─────────────────────────────────

def _editada(texto, huella=None, n_brechas=2):
    its = th.items_base(n_brechas)
    c = th.item(40, "conclusion", texto, estado="editado")
    c["editado"] = True
    c["confirmado"] = {"_concl": {"h": huella if huella is not None else do.huella_conclusion(its)}}
    return H.caso_hlra(its + [c])


def _codigos(c):
    hs, fx = av.verificar(H.PERFILES["HLRA"], c["documento"], paquete=c["paquete"], inventario={}, base=None, items=c["items"], ids=c["ids"],
                          documentos={}, confirmaciones=c["confirmaciones"])
    return {h["codigo"] for h in hs}, fx, hs


BUENA = "El sistema queda con 2 funciones críticas y 2 brechas relevadas, que se cubren en la calificación como indica la estrategia."


def test_una_conclusion_editada_que_dice_la_verdad_no_da_hallazgos():
    codigos, _fx, _hs = _codigos(_editada(BUENA))
    assert not {c for c in codigos if c.startswith("conclusion_")} and "mencion_sin_cita" not in codigos
    codigos, _fx, _hs = _codigos(_editada("El sistema queda con dos funciones críticas y dos brechas; ver FC-01, FC-02 y GAP-001."))
    assert not {c for c in codigos if c.startswith("conclusion_")}


def test_editada_y_con_items_distintos_a_los_de_la_edicion_es_desactualizada_con_las_dos_salidas():
    its = th.items_base(2)
    c = _editada(BUENA, huella=do.huella_conclusion(th.items_base(3)))
    codigos, fx, hs = _codigos(c)
    assert "conclusion_desactualizada" in codigos
    clave = ("conclusion_desactualizada", "CONCLUSION")
    assert clave in fx and fx[clave]["a"] == "conclusion calculada"
    corregido = av.aplicar_correcciones(c["documento"], [fx[clave]])
    parrafos = next(s for s in corregido["secciones"] if s["tipo"] == "caja-conclusion")["parrafos"]
    assert parrafos[1] == do.armar_conclusion(its, c["paquete"])["texto"] and BUENA not in parrafos
    c2 = {**c, "documento": corregido}
    assert not {x for x in _codigos(c2)[0] if x.startswith("conclusion_")}                 # volver a la calculada resuelve el hallazgo
    # y guardar igual: el hallazgo es de los que la persona puede aceptar (sin segunda lectura que lo impida)
    assert all(h["donde"] for h in hs)


def test_editada_que_cita_un_id_que_no_esta_es_hallazgo_con_salida():
    for texto in ("El sistema tiene las brechas GAP-007 y GAP-001 relevadas en las fuentes del análisis.",
                  "El sistema tiene la función FC-09 como crítica en las fuentes del análisis relevado."):
        codigos, fx, _ = _codigos(_editada(texto))
        assert "conclusion_cita_inexistente" in codigos and ("conclusion_cita_inexistente", "CONCLUSION") in fx
    assert "conclusion_cita_inexistente" not in _codigos(_editada("Las brechas GAP-001 y GAP-002 y la función FC-01 quedan relevadas."))[0]


def test_editada_con_un_conteo_que_no_coincide_es_hallazgo_con_salida():
    for texto in ("El sistema tiene 5 brechas relevadas en las fuentes del análisis del sistema.",
                  "El sistema tiene tres funciones críticas relevadas en las fuentes del análisis.",
                  "El sistema tiene 1 interfaz relevada y 2 funciones críticas en las fuentes del análisis."):
        codigos, fx, _ = _codigos(_editada(texto))
        assert "conclusion_conteo" in codigos and ("conclusion_conteo", "CONCLUSION") in fx, texto


def test_la_conclusion_calculada_nunca_da_hallazgos_de_conclusion_con_ninguna_cantidad_de_brechas():
    for n in (0, 1, 3):
        its = th.items_base(n) + [th.item(40, "conclusion", "texto del modelo viejo")]
        codigos, _fx, _hs = _codigos(H.caso_hlra(its))
        assert not {c for c in codigos if c.startswith("conclusion_")}


def test_descartar_con_la_decision_de_la_persona_arrastra_la_vineta_que_nombra_la_brecha(db):
    tid = sembrar(db)
    ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    b0 = por_texto(db, tid, BRECHAS[0])
    est = next(f for f in filas(db, tid) if f["clase"] == "estrategia")
    assert ba.decidir(db, PERFIL, "P1", tid, [b0["id"]], {"decision": "descartar"}, "ana") == 1
    e = next(f for f in filas(db, tid) if f["id"] == est["id"])
    assert e["estado"] == "descartado" and e["confirmado"]["_verif"]["cascada_de"] == b0["id"]
    assert ba.decidir(db, PERFIL, "P1", tid, [b0["id"]], {"decision": "pendiente"}, "ana") == 1
    assert next(f for f in filas(db, tid) if f["id"] == est["id"])["estado"] == "propuesto"


# ── Rutas reales: editar, desactualizar y las dos salidas del guardado ─────────────────────────────────────────

from _redactor_helper import CONFIRMACIONES_GAMP4  # noqa: E402,F401
from test_lector_rutas import pedir, sql  # noqa: E402
from test_redactor_hlra_rutas import confirmar, decidir, guardar, hasta_listo, propuesta, rh  # noqa: E402
from test_redactor_hlra_rutas import CONFIRMA_POR_CLASE  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402
from _redactor_helper import salida_hlra  # noqa: E402


@pytest.fixture(scope="module")
def srv():
    yield from _fixture([salida_hlra()])


MIO = "El sistema relevado queda con los controles de acceso y de respaldo descritos en las fuentes del análisis."


def _aceptar_lo_que_queda(s, pid, tid):
    """Acepta lo no descartado (la conclusion editada ya entra) con la confirmacion que pide cada clase; devuelve cuantas filas entran."""
    filas_ = [f for f in propuesta(s, pid, tid)["filas"] if f["estado"] in ("propuesto",)]
    valores = {"funcion": "CRITICO", "proceso": "Alta", "brecha": "mayor"}
    sueltos = [f["id"] for f in filas_ if f["clase"] not in valores]
    if sueltos:
        assert decidir(s, pid, tid, sueltos).status_code == 200
    for clase, valor in valores.items():
        ids = [f["id"] for f in filas_ if f["clase"] == clase]
        if ids:
            assert decidir(s, pid, tid, ids, confirmar={CONFIRMA_POR_CLASE[clase]: valor}).status_code == 200, clase
    assert confirmar(s, pid, tid).status_code == 200
    return len([f for f in propuesta(s, pid, tid)["filas"] if f["estado"] != "descartado"])


def _conclusion_doc(s, pid):
    doc = json.loads(sql(s, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["json_data"])
    return next(x for x in doc["secciones"] if x["titulo"] == "CONCLUSIÓN")["parrafos"], doc


def _editada_y_desactualizada(s):
    """Trabajo listo con la conclusion editada por la persona y despues la brecha descartada (cambio el conjunto de items)."""
    pid, tid = hasta_listo(s)
    c = next(f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == "conclusion")
    assert c["derivado"] == {"editada": False, "desactualizada": False} and c["texto"].startswith("Las fuentes relevadas describen 2 funciones críticas")
    assert decidir(s, pid, tid, [c["id"]], "editar", texto=MIO).status_code == 200
    br = next(f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == "brecha")
    assert decidir(s, pid, tid, [br["id"]], "descartar").status_code == 200
    c = next(f for f in propuesta(s, pid, tid)["filas"] if f["clase"] == "conclusion")
    assert c["texto"] == MIO and c["derivado"] == {"editada": True, "desactualizada": True}
    return pid, tid, _aceptar_lo_que_queda(s, pid, tid)


def test_ruta_la_conclusion_sin_editar_se_guarda_calculada_con_lo_que_queda_aunque_el_modelo_haya_dejado_otra(srv):
    pid, tid = hasta_listo(srv)
    c = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "conclusion")
    con = __import__("sqlite3").connect(srv.db_path)           # un trabajo anterior: la conclusion tenia lo que escribia el modelo
    con.execute("UPDATE redactor_items SET texto = ? WHERE id = ?", ("Texto que escribia el modelo en una version anterior del redactor", c["id"]))
    con.commit()
    con.close()
    br = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "brecha")
    assert decidir(srv, pid, tid, [br["id"]], "descartar").status_code == 200
    n = _aceptar_lo_que_queda(srv, pid, tid)
    r = guardar(srv, pid, tid, n)
    assert r.status_code == 200, r.text
    parrafos, _ = _conclusion_doc(srv, pid)
    assert parrafos[1].startswith("Las fuentes relevadas describen 2 funciones críticas")
    assert "brecha" not in parrafos[1] and "Texto que escribia" not in json.dumps(parrafos) and parrafos[3] == "No se identificaron brechas en las fuentes del análisis."


def test_ruta_editada_y_desactualizada_el_guardado_ofrece_volver_a_la_calculada(srv):
    pid, tid, n = _editada_y_desactualizada(srv)
    r = guardar(srv, pid, tid, n)
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion" and r.json()["salteable"] is True, r.text
    h = next(x for x in r.json()["hallazgos"] if x["codigo"] == "conclusion_desactualizada")
    assert h["donde"] == "CONCLUSION" and h["correccion"] == {"a": "conclusion calculada"} and MIO not in r.text
    assert sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'HLRA'", (pid,))[0]["n"] == 0
    r2 = pedir(srv, "adm_a", "POST", rh(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": n, "corregir": [{"codigo": "conclusion_desactualizada", "donde": "CONCLUSION"}]})
    assert r2.status_code == 200, r2.text
    parrafos, _ = _conclusion_doc(srv, pid)
    assert parrafos[1].startswith("Las fuentes relevadas describen 2 funciones críticas") and MIO not in json.dumps(parrafos)


def test_ruta_editada_y_desactualizada_se_puede_guardar_igual_con_decision_registrada(srv):
    pid, tid, n = _editada_y_desactualizada(srv)
    r = pedir(srv, "adm_a", "POST", rh(pid, f"trabajos/{tid}/guardar"),
              json={"confirmo_total": n, "autoverificacion_aceptada": [{"codigo": "conclusion_desactualizada", "donde": "CONCLUSION"}]})
    assert r.status_code == 200, r.text
    parrafos, doc = _conclusion_doc(srv, pid)
    assert parrafos[1] == MIO                                                    # su texto se conserva
    assert [x["codigo"] for x in doc["autoverificacion_aceptada"]] == ["conclusion_desactualizada"]
    assert any(a["action"] == "redactor_hlra_autoverificacion_aceptada" for a in __import__("test_lector_rutas").auditoria(srv, pid))


def test_ruta_editada_sin_cambio_de_items_se_guarda_sin_hallazgos(srv):
    pid, tid = hasta_listo(srv)
    c = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "conclusion")
    assert decidir(srv, pid, tid, [c["id"]], "editar", texto=MIO).status_code == 200
    n = _aceptar_lo_que_queda(srv, pid, tid)
    r = guardar(srv, pid, tid, n)
    assert r.status_code == 200, r.text
    assert _conclusion_doc(srv, pid)[0][1] == MIO


def test_ruta_editar_una_palabra_de_la_conclusion_calculada_se_acepta_aunque_el_conteo_no_este_en_ninguna_fuente(srv):
    pid, tid = hasta_listo(srv)
    c = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "conclusion")
    assert "describen 2 funciones críticas" in c["texto"]
    nuevo = c["texto"].replace("describen", "detallan")
    assert nuevo != c["texto"]
    r = decidir(srv, pid, tid, [c["id"]], "editar", texto=nuevo)
    assert r.status_code == 200, r.text
    assert next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "conclusion")["texto"] == nuevo


def test_ruta_una_cifra_inventada_en_la_conclusion_editada_sigue_rechazandose(srv):
    pid, tid = hasta_listo(srv)
    c = next(f for f in propuesta(srv, pid, tid)["filas"] if f["clase"] == "conclusion")
    r = decidir(srv, pid, tid, [c["id"]], "editar", texto=c["texto"].replace("describen 2", "describen 9"))
    assert r.status_code == 400 and r.json()["reason"] == "cifra_sin_origen", r.text


def test_dos_hallazgos_sobre_la_misma_conclusion_editada_se_corrigen_siempre_con_la_calculada_en_cualquier_orden():
    its = th.items_base(2)
    c = _editada("El sistema es viable de validar y tiene 5 brechas relevadas en las fuentes del análisis.")
    codigos, fx, _ = _codigos(c)
    claves = [("conclusion_con_juicio", "CONCLUSION"), ("conclusion_conteo", "CONCLUSION")]
    assert "conclusion_con_juicio" in codigos and "conclusion_conteo" in codigos and all(k in fx for k in claves)
    calculada = do.armar_conclusion(its, c["paquete"])["texto"]
    for orden in (claves, claves[::-1]):
        corregido = av.aplicar_correcciones(c["documento"], [fx[k] for k in orden])
        assert next(s for s in corregido["secciones"] if s["tipo"] == "caja-conclusion")["parrafos"][1] == calculada, orden


def test_una_o_uno_como_articulo_no_cuenta_como_conteo_pero_un_numero_que_no_coincide_si():
    ok = "Se registra una brecha de acceso entre las identificadas en las fuentes del análisis del sistema."
    assert "conclusion_conteo" not in _codigos(_editada(ok, n_brechas=3))[0]
    assert "conclusion_conteo" not in _codigos(_editada("Hay uno de los controles de respaldo relevado en las fuentes del análisis.", n_brechas=3))[0]
    for mal in ("El sistema tiene 2 brechas relevadas en las fuentes del análisis del sistema.",
                "El sistema tiene dos brechas relevadas en las fuentes del análisis del sistema.",
                "El sistema tiene 1 brecha relevada en las fuentes del análisis del sistema."):
        assert "conclusion_conteo" in _codigos(_editada(mal, n_brechas=3))[0], mal


def test_descartar_en_lote_lee_las_filas_una_sola_vez_y_sin_dependientes_no_las_lee(db, monkeypatch):
    import dataclasses
    tid = sembrar(db)
    ba.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=0.1, duenio="d")
    llamadas = []
    original = ba.filas_de
    monkeypatch.setattr(ba, "filas_de", lambda *a, **k: llamadas.append(1) or original(*a, **k))
    ids = [por_texto(db, tid, BRECHAS[1])["id"], por_texto(db, tid, BRECHAS[2])["id"]]
    llamadas.clear()
    assert ba.decidir(db, PERFIL, "P1", tid, ids, {"decision": "descartar"}, "ana") == 2
    assert len(llamadas) == 1                                                       # con verificacion: una lectura por lote, no una por item
    assert ba.decidir(db, PERFIL, "P1", tid, ids, {"decision": "pendiente"}, "ana") == 2
    llamadas.clear()
    sin = dataclasses.replace(PERFIL, verificacion=None)
    assert ba.decidir(db, sin, "P1", tid, ids, {"decision": "descartar"}, "ana") == 2
    assert llamadas == []                                                           # sin dependientes (URS, FRS) no se lee ni se arrastra
    n = [f["estado"] for f in original(db, tid) if f["clase"] == "estrategia"]
    assert n == ["propuesto"]
