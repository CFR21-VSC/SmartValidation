"""Redactor de HLRA, T7: fuentes y requisitos previos. SQLite en memoria; todo el texto es inventado."""
import json

import pytest

from _hlra_helper import DESCRIPCION, DOC_MAN, MundoHlra, P, item, mundo_hlra_ok
from agentes import redactor_hlra_fuentes as fh


def reunir(m, docs=None):
    return fh.reunir(m.db, P, docs or {})


def test_proyecto_completo_arma_el_paquete():
    m = mundo_hlra_ok()
    r = reunir(m)
    assert r["ok"] is True and r["faltantes"] == []
    p = r["paquete"]
    assert p["gamp"] == "4" and p["arbol"]["preguntas"] and p["arbol"]["conclusion"] == "GAMP 4"
    assert p["sistema"]["nombre"] == "Sistema Ejemplo" and p["sistema"]["cliente"] == "Cliente Ejemplo"
    assert p["sistema"]["codigo"] == "HLRA-P1" and p["sistema"]["version"] == "" and p["sistema"]["proveedor"] == ""
    texto = json.dumps(p, ensure_ascii=False)
    assert "TEXTO-FUNDAMENTO-SECRETO" not in texto and "TEXTO-CITA-SECRETA" not in texto
    assert p["descripcion"].startswith("Sistema de gestión")


def test_version_y_proveedor_salen_de_la_ficha_si_estan():
    m = mundo_hlra_ok()
    f = {"esquema": 1, "areas": {"identificacion": {"version_sistema": {"valor": "2.4", "origen": {"tipo": "declarado"}}},
                                 "proveedor": {"razon_social": {"valor": "Proveedor Ejemplo SA", "origen": {"tipo": "declarado"}}},
                                 "responsables": {"dueno_proceso": {"valor": "Persona Ejemplo", "origen": {"tipo": "declarado"}}}},
         "listas": {}, "descartes": {}}
    from ficha import almacen as fa
    actual = fa.leer_actual(m.db, P)
    assert fa.guardar(m.db, P, actual["rev"], f, motivo=None, autor="adm", campos_cambiados=[]) == actual["rev"] + 1
    s = reunir(m)["paquete"]["sistema"]
    assert s["version"] == "2.4" and s["proveedor"] == "Proveedor Ejemplo SA" and s["dueno_proceso"] == "Persona Ejemplo"


def _solo(m, codigo):
    r = reunir(m)
    assert r["ok"] is False and r["faltantes"] == [codigo], r["faltantes"]


def test_faltantes_cerrados():
    m = mundo_hlra_ok()
    m.descripcion("corta")
    _solo(m, "descripcion_faltante")
    m = mundo_hlra_ok()
    m.con.execute("UPDATE projects SET gamp_category = NULL, gamp_origen = NULL WHERE id = ?", (P,))
    _solo(m, "categoria_sin_decidir")
    m = mundo_hlra_ok()
    m.categoria("GAMP 1")
    _solo(m, "categoria_fuera_de_matriz")
    m = mundo_hlra_ok()
    m.con.execute("DELETE FROM lector_levantamientos")
    _solo(m, "sin_levantamiento_listo")
    m = mundo_hlra_ok()
    m.con.execute("DELETE FROM agent_runs")
    _solo(m, "gampi_sin_corrida_aceptada")
    assert set(fh.FALTANTES) == {"descripcion_faltante", "categoria_sin_decidir", "categoria_fuera_de_matriz",
                                 "sin_levantamiento_listo", "gampi_sin_corrida_aceptada", "gampi_sin_decidir",
                                 "gampi_categoria_cambio", "hlra_existente"}


def test_solo_items_sin_decidir_no_alcanza():
    m = MundoHlra()
    m.categoria()
    m.descripcion()
    m.gampi()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    m.levantamiento("1" * 32, DOC_MAN, [item("aaaa000000000001", "Alta de muestras")], {})
    _solo(m, "sin_levantamiento_listo")


def _sin_corridas(m):
    m.con.execute("DELETE FROM agent_runs")
    return m


def test_corrida_rechazada_o_sin_decidir_no_sirve_y_dice_que_hay_que_decidir():
    for decision in ("rechazada", None):
        m = _sin_corridas(mundo_hlra_ok())
        m.gampi(decision=decision)
        _solo(m, "gampi_sin_decidir")


def test_la_categoria_cambiada_despues_de_la_decision_vuelve_a_faltar_con_su_codigo():
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(categoria="5", final="5")             # decidida (aceptada) pero de otra categoria que la vigente
    _solo(m, "gampi_categoria_cambio")
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(decision="modificada", categoria="3", final="5")
    _solo(m, "gampi_categoria_cambio")
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi()
    assert reunir(m)["ok"] is True
    m.categoria("GAMP 5")                          # se cambia a mano en la ficha despues de la decision
    _solo(m, "gampi_categoria_cambio")


def test_sin_ninguna_corrida_sigue_el_codigo_de_siempre():
    _solo(_sin_corridas(mundo_hlra_ok()), "gampi_sin_corrida_aceptada")


def test_abstencion_y_modificar_habilita_y_el_arbol_queda_como_decidido_por_la_persona():
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(decision="modificada", categoria=None, final="4", resultado="requiere_humano",
            respuestas={"Q1": "software", "Q2": "config_basica", "Q3": "sin_dato"})
    r = reunir(m)
    assert r["ok"] is True, r["faltantes"]
    a = r["paquete"]["arbol"]
    assert a["decidida_por_persona"] is True and a["conclusion"] is None and a["motivo_arbol"] == "otra_categoria"
    assert a["preguntas"]


def test_abstencion_sin_conclusion_y_sin_respuestas_habilita_con_arbol_vacio():
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(decision="modificada", categoria=None, final="4", resultado="requiere_humano", respuestas={"Q1": "sin_dato"})
    r = reunir(m)
    assert r["ok"] is True
    a = r["paquete"]["arbol"]
    assert a["decidida_por_persona"] is True and a["conclusion"] is None and a["motivo_arbol"] == "sin_conclusion"


def test_propuesta_distinta_y_modificar_habilita():
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(decision="modificada", categoria="3", final="4", respuestas={"Q1": "software", "Q2": "config_basica", "Q3": "sin_dato"})
    r = reunir(m)
    assert r["ok"] is True and r["paquete"]["arbol"]["decidida_por_persona"] is True and r["paquete"]["arbol"]["motivo_arbol"] == "otra_categoria"


def test_aceptar_con_el_arbol_concluyente_sigue_como_hoy():
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(decision="modificada", categoria="4", final="4")        # la persona modifico pero final == lo que concluye el arbol
    a = reunir(m)["paquete"]["arbol"]
    assert a["decidida_por_persona"] is False and a["conclusion"] == "GAMP 4"
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(resultado="requiere_humano")                            # alerta que deriva a una persona, pero con la categoria decidida
    assert reunir(m)["ok"] is True


def test_el_motivo_de_la_decision_no_entra_al_paquete():
    m = _sin_corridas(mundo_hlra_ok())
    cid = m.gampi(decision="modificada", categoria=None, final="4", resultado="requiere_humano", respuestas={"Q1": "sin_dato"})
    m.con.execute("UPDATE agent_runs SET decision_motivo = ? WHERE id = ?", ("MOTIVO-LIBRE-SECRETO de la persona", cid))
    assert "MOTIVO-LIBRE-SECRETO" not in json.dumps(reunir(m)["paquete"], ensure_ascii=False)


def test_no_exige_mapa_ni_urs_ni_vp():
    r = reunir(mundo_hlra_ok())
    assert r["ok"] is True and "mapa" not in r["paquete"]


def test_avisos():
    m = mundo_hlra_ok(sin_decidir=1)
    r = reunir(m)
    assert "items_sin_decidir" in r["avisos"] and r["paquete"]["sin_decidir"] == 1
    m = mundo_hlra_ok()
    assert set(reunir(m)["avisos"]) <= set(fh.AVISOS) and "hlra_existente" not in fh.AVISOS


def test_hlra_existente_bloquea_como_faltante():
    r = fh.reunir(mundo_hlra_ok().db, P, {"HLRA": {"secciones": []}})
    assert r["ok"] is False and r["faltantes"] == ["hlra_existente"] and r["paquete"] is None and "hlra_existente" not in r["avisos"]
    assert fh.reunir(mundo_hlra_ok().db, P, {"VP": {"secciones": []}})["ok"] is True


def test_corrida_aceptada_que_no_da_la_categoria_vigente_con_la_guia_de_hoy_queda_como_decidida_por_la_persona():
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(categoria="4", respuestas={"Q1": "software", "Q2": "config_basica", "Q3": "sin_dato"})      # las respuestas dan 3, no 4
    r = reunir(m)
    assert r["ok"] is True and r["paquete"]["arbol"]["decidida_por_persona"] is True
    m = _sin_corridas(mundo_hlra_ok())
    m.gampi(categoria="4")           # control: las respuestas que dan 4
    r = reunir(m)
    assert r["ok"] is True and r["paquete"]["arbol"]["decidida_por_persona"] is False


def test_la_ficha_del_hlra_trae_identificacion_proveedor_procesos_y_estado():
    from ficha import almacen as fa
    m = mundo_hlra_ok()
    f = {"esquema": 1, "areas": {
        "identificacion": {"funcion_gxp": {"valor": "Gestiona resultados de laboratorio", "origen": {"tipo": "declarado"}},
                           "criticidad_gxp": {"valor": "alta", "origen": {"tipo": "declarado"}},
                           "codigo_sistema": {"valor": "SIS-007", "origen": {"tipo": "declarado"}},
                           "version_sistema": {"valor": "2.4", "origen": {"tipo": "declarado"}},
                           "cliente": {"valor": "Cliente Ejemplo", "origen": {"tipo": "declarado"}}},
        "proveedor": {"razon_social": {"valor": "Proveedor Ejemplo SA", "origen": {"tipo": "declarado"}},
                      "evaluacion": {"valor": "aprobada_con_condiciones", "origen": {"tipo": "declarado"}},
                      "soporte": {"valor": "Soporte en horario de oficina", "origen": {"tipo": "declarado"}}},
        "instalacion": {"alojamiento": {"valor": "nube_proveedor", "origen": {"tipo": "declarado"}},
                        "alojamiento_detalle": {"valor": "Región sur del proveedor", "origen": {"tipo": "declarado"}}},
        "mantenimiento": {"estado_validado": {"valor": "en_validacion", "origen": {"tipo": "documento"}}},
        "responsables": {"dueno_proceso": {"valor": "Persona Ejemplo", "origen": {"tipo": "declarado"}}}},
        "listas": {"procesos": [{"datos": {"nombre": "Recepción de muestras", "gxp": "si", "criticidad": "alta",
                                           "decision": "Se incluye", "justificacion": "Afecta la trazabilidad"}},
                                {"datos": {"gxp": "si"}}]}, "descartes": {}}
    actual = fa.leer_actual(m.db, P)
    fa.guardar(m.db, P, actual["rev"], f, motivo=None, autor="adm", campos_cambiados=[])
    ficha = reunir(m)["paquete"]["ficha"]
    assert ficha["identificacion"] == {"funcion_gxp": "Gestiona resultados de laboratorio", "criticidad_gxp": "alta",
                                       "codigo_sistema": "SIS-007", "version_sistema": "2.4"}
    assert ficha["proveedor"] == {"razon_social": "Proveedor Ejemplo SA", "evaluacion": "aprobada_con_condiciones",
                                  "soporte": "Soporte en horario de oficina"}
    assert ficha["instalacion"]["alojamiento_detalle"] == "Región sur del proveedor" and ficha["mantenimiento"] == {"estado_validado": "en_validacion"}
    assert ficha["procesos"] == [{"nombre": "Recepción de muestras", "gxp": "si", "criticidad": "alta", "decision": "Se incluye",
                                  "justificacion": "Afecta la trazabilidad"}]
    assert "responsables" not in ficha and "Persona Ejemplo" not in json.dumps(ficha, ensure_ascii=False)       # sin nombres de personas
    from agentes import redactor_urs_fuentes as fu
    assert "procesos" not in fu.ficha_para_redactor(actual["datos"]) and "proveedor" not in fu.ficha_para_redactor(f)    # el extracto del URS no cambia
    from agentes import redactor_hlra_modelo as mod
    assert mod.p_sugerida("4", ficha["proveedor"]["evaluacion"]) == 2


def test_ficha_vacia_avisa():
    m = MundoHlra()
    m.categoria()
    m.descripcion()
    m.gampi()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    m.levantamiento("1" * 32, DOC_MAN, [item("aaaa000000000001", "Alta de muestras")], {"aaaa000000000001": "usa"})
    r = reunir(m)
    assert r["ok"] and "ficha_vacia" in r["avisos"]


def test_los_ids_de_item_del_paquete_son_los_de_items_por_documento():
    m = mundo_hlra_ok()
    refs = {i["ref"] for d in reunir(m)["paquete"]["documentos"] for i in d["items"]}
    assert f"{DOC_MAN}:aaaa000000000001" in refs and all(":" in r for r in refs)


def test_huella_cambia_con_la_descripcion_y_no_con_el_orden_de_claves():
    m = mundo_hlra_ok()
    p = reunir(m)["paquete"]
    h = fh.huella_paquete(p)
    assert fh.huella_paquete(dict(reversed(list(p.items())))) == h
    m.descripcion(DESCRIPCION + " Una frase más.")
    assert fh.huella_paquete(reunir(m)["paquete"]) != h


def test_arbol_sin_dato_no_se_muestra_y_texto_corto():
    m = mundo_hlra_ok()
    a = reunir(m)["paquete"]["arbol"]
    respuestas = [x["respuesta"] for x in a["preguntas"]]
    assert "Software comercial" in respuestas and not any(len(r) > 120 for r in respuestas)


def test_nombre_del_sistema_sale_de_la_ficha_si_el_proyecto_no_lo_trae():
    """Regresion de la corrida real: projects.system_name vacio y el nombre solo en la ficha dejaba «Nombre Comercial» en «—»."""
    from ficha import almacen as fa
    m = mundo_hlra_ok()
    m.con.execute("UPDATE projects SET system_name = NULL WHERE id = ?", (P,))
    f = {"esquema": 1, "areas": {"identificacion": {"nombre_sistema": {"valor": "LIMS Ficha", "origen": {"tipo": "declarado"}}}},
         "listas": {}, "descartes": {}}
    actual = fa.leer_actual(m.db, P)
    fa.guardar(m.db, P, actual["rev"], f, motivo=None, autor="adm", campos_cambiados=[])
    assert reunir(m)["paquete"]["sistema"]["nombre"] == "LIMS Ficha"
    m.con.execute("UPDATE projects SET system_name = 'Del Proyecto' WHERE id = ?", (P,))
    assert reunir(m)["paquete"]["sistema"]["nombre"] == "Del Proyecto"
