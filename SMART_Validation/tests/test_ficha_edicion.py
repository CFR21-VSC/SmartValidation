import copy
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ficha import edicion, esquema, propuesta as prop_mod  # noqa: E402
from ficha.esquema import ErrorFicha, huella_valor, origen  # noqa: E402


def efectiva_vacia():
    return esquema.ficha_vacia()


def efectiva_con(datos):
    ef = esquema.ficha_vacia()
    for clave, (valor, org) in datos.items():
        a, k = clave.split(".")
        ef["areas"][a][k] = {"valor": valor, "origen": org}
    return ef


def fila_manual(datos, id, por="adm_b"):
    return {"id": id, "datos": datos, "origen": origen("editado", None, por, 1.0)}


def efectiva_con_lista(nombre, filas):
    ef = esquema.ficha_vacia()
    ef["listas"][nombre] = filas
    return ef


def prop(version=None):
    p = esquema.ficha_vacia()
    if version:
        p["areas"]["identificacion"]["version_sistema"] = {"valor": version, "origen": origen("declarado", "Datos del proyecto")}
    return p


def cuerpo(campos=None, listas=None, resoluciones=None, propuesta_hash=None, base_rev=1, motivo=None, confirmar_estado=None):
    cambios = {}
    if campos is not None:
        cambios["campos"] = campos
    if listas is not None:
        cambios["listas"] = listas
    return {"base_rev": base_rev, "motivo": motivo, "cambios": cambios,
            "resoluciones": resoluciones or {}, "propuesta_hash": propuesta_hash, "confirmar_estado": confirmar_estado}


def aplicar(ef, c, conflictos=(), propuesta=None, usuario="adm_a", ahora=1.0, es_alta=False, hash_actual="h"):
    return edicion.aplicar(ef, list(conflictos), c, usuario=usuario, ahora=ahora, es_alta=es_alta,
                           propuesta=propuesta if propuesta is not None else prop(), propuesta_hash_actual=hash_actual)


def propuesta_con_roles(roles):
    tabla = {"secciones": [{"tipo": "tabla", "titulo": "Usuarios", "columnas": ["Rol", "Descripcion"],
                            "filas": [[r, "x"] for r in roles]}]}
    entrada = {"proyecto": {}, "system_info": {}, "categoria": {"vigente": None, "origen": None},
               "firmas": {"disponible": True, "documentos": {"URS": {"estado": "aprobado", "sealed_at": None}}},
               "documentos": [{"doc_type": "URS", "code": "URS-T", "json_data": json.dumps(tabla)}],
               "firmantes": [], "pruebas": []}
    return prop_mod.armar_propuesta(entrada)["ficha"]


def test_edicion_pone_origen_editado_con_autor_y_fecha():
    nueva, cambios = aplicar(efectiva_vacia(), cuerpo(campos={"instalacion.planta": {"valor": " Pilar ", "fuente": None}}, motivo="Dato del cliente."),
                             usuario="adm_a", ahora=1000.0)
    d = nueva["areas"]["instalacion"]["planta"]
    assert d == {"valor": "Pilar", "origen": {"tipo": "editado", "ref": None, "por": "adm_a", "en": 1000.0}} and cambios == ["instalacion.planta"]


def test_fuente_declarada_define_el_tipo_pero_conserva_autor():
    nueva, _ = aplicar(efectiva_vacia(), cuerpo(campos={"instalacion.planta": {"valor": "Pilar", "fuente": {"tipo": "declarado", "ref": "Cliente"}}}),
                       es_alta=True)
    assert nueva["areas"]["instalacion"]["planta"]["origen"] == {"tipo": "declarado", "ref": "Cliente", "por": "adm_a", "en": 1.0}


def test_es_alta_sin_fuente_no_cambia_el_origen():
    for alta in (True, False):
        nueva, _ = aplicar(efectiva_vacia(), cuerpo(campos={"instalacion.planta": {"valor": "Pilar"}}), es_alta=alta)
        assert nueva["areas"]["instalacion"]["planta"]["origen"] == {"tipo": "editado", "ref": None, "por": "adm_a", "en": 1.0}


def test_mismo_valor_no_cambia_el_origen_ni_cuenta_como_cambio():
    ef = efectiva_con({"instalacion.planta": ("Pilar", origen("declarado", "Cliente", "adm_b", 5.0))})
    nueva, cambios = aplicar(ef, cuerpo(campos={"instalacion.planta": {"valor": "Pilar", "fuente": None}}), ahora=9.0)
    assert nueva["areas"]["instalacion"]["planta"] == ef["areas"]["instalacion"]["planta"] and cambios == []


def test_no_muta_la_efectiva_recibida():
    ef = efectiva_con_lista("procesos", [fila_manual({"nombre": "A"}, "r0000aaaa")])
    ef["areas"]["instalacion"]["planta"] = {"valor": "X", "origen": origen("declarado", "Cliente", "u", 1.0)}
    copia = copy.deepcopy(ef)
    aplicar(ef, cuerpo(campos={"instalacion.planta": {"valor": "Pilar"}},
                       listas={"procesos": [{"id": None, "datos": {"nombre": "Z"}}]}))
    assert ef == copia


def test_valor_vaciado_a_mano_se_guarda_editado_con_autor_nunca_pendiente():
    ef = efectiva_con({"instalacion.planta": ("Pilar", origen("declarado", "Datos del proyecto"))})
    nueva, cambios = aplicar(ef, cuerpo(campos={"instalacion.planta": {"valor": "  "}}), usuario="adm_a", ahora=4.0)
    assert nueva["areas"]["instalacion"]["planta"] == {"valor": None, "origen": {"tipo": "editado", "ref": None, "por": "adm_a", "en": 4.0}}
    assert cambios == ["instalacion.planta"]


def test_vaciar_un_dato_ya_vacio_no_cambia_nada():
    nueva, cambios = aplicar(efectiva_vacia(), cuerpo(campos={"instalacion.planta": {"valor": None}}))
    assert nueva == efectiva_vacia() and cambios == []


@pytest.mark.parametrize("campos", [{"identificacion.categoria_gamp": {"valor": "GAMP 3"}}, {"mantenimiento.estado_validado": {"valor": "vigente"}},
                                    {"inventada.x": {"valor": "a"}}, {"instalacion.alojamiento": {"valor": "luna"}},
                                    {"instalacion.planta": {"valor": "x" * 121}}, {"instalacion.planta": {"valor": 5}},
                                    {"instalacion.planta": {"valor": "a", "fuente": {"tipo": "prueba", "ref": "no es un caso"}}}])
def test_cambios_invalidos_se_rechazan_con_el_campo(campos):
    with pytest.raises(ErrorFicha) as x:
        aplicar(efectiva_vacia(), cuerpo(campos=campos), es_alta=True)
    assert x.value.campo in campos


def test_los_errores_no_repiten_el_texto_recibido():
    with pytest.raises(ErrorFicha) as x:
        aplicar(efectiva_vacia(), cuerpo(campos={"instalacion.alojamiento": {"valor": "CANARIO-9"}}))
    assert "CANARIO-9" not in x.value.mensaje


def test_cuerpo_con_claves_de_mas_o_origen_del_cliente_se_rechaza():
    for extra in ({"origen": {"tipo": "prueba"}}, {"cambios": {"campos": {}, "origen": 1}}, {"project_id": "OTRO"}):
        with pytest.raises(ErrorFicha):
            aplicar(efectiva_vacia(), {**cuerpo(), **extra})
    with pytest.raises(ErrorFicha):
        aplicar(efectiva_vacia(), cuerpo(campos={"instalacion.planta": {"valor": "x", "origen": {"tipo": "prueba"}}}))
    with pytest.raises(ErrorFicha):
        aplicar(efectiva_vacia(), cuerpo(listas={"procesos": [{"id": None, "datos": {"nombre": "A"}, "origen": {"tipo": "prueba"}}]}))


def test_lista_nueva_filas_con_id_del_servidor_y_filas_omitidas_desaparecen():
    ef = efectiva_con_lista("procesos", [fila_manual({"nombre": "A"}, "r0000aaaa"), fila_manual({"nombre": "B"}, "r0000bbbb")])
    nueva, cambios = aplicar(ef, cuerpo(listas={"procesos": [{"id": "r0000aaaa", "datos": {"nombre": "A"}}, {"id": None, "datos": {"nombre": "C", "gxp": "si"}}]}),
                             ahora=2.0)
    filas = nueva["listas"]["procesos"]
    assert [f["datos"]["nombre"] for f in filas] == ["A", "C"] and filas[0]["id"] == "r0000aaaa" and re.fullmatch(r"r[0-9a-f]{8}", filas[1]["id"])
    assert filas[0]["origen"] == ef["listas"]["procesos"][0]["origen"] and filas[1]["origen"]["por"] == "adm_a" and cambios == ["lista:procesos"]
    assert filas[1]["datos"] == {"nombre": "C", "gxp": "si", "criticidad": None, "decision": None, "justificacion": None}


def test_fila_cambiada_toma_origen_de_quien_edita_y_sin_cambios_no_hay_cambio():
    ef = efectiva_con_lista("procesos", [fila_manual({"nombre": "A"}, "r0000aaaa")])
    nueva, cambios = aplicar(ef, cuerpo(listas={"procesos": [{"id": "r0000aaaa", "datos": {"nombre": "A2"}}]}), ahora=3.0)
    assert nueva["listas"]["procesos"][0]["origen"] == {"tipo": "editado", "ref": None, "por": "adm_a", "en": 3.0} and cambios == ["lista:procesos"]
    nueva2, cambios2 = aplicar(ef, cuerpo(listas={"procesos": [{"id": "r0000aaaa", "datos": {"nombre": "A"}}]}))
    assert nueva2 == ef and cambios2 == []


def test_fila_con_fuente_toma_el_tipo_declarado():
    nueva, _ = aplicar(efectiva_vacia(), cuerpo(listas={"procesos": [{"id": None, "datos": {"nombre": "A"}, "fuente": {"tipo": "documento", "ref": "SOP-1 p. 2"}}]}))
    assert nueva["listas"]["procesos"][0]["origen"] == {"tipo": "documento", "ref": "SOP-1 p. 2", "por": "adm_a", "en": 1.0}


def test_id_de_fila_ajeno_o_inventado_se_rechaza_y_el_tope_de_filas():
    with pytest.raises(ErrorFicha):
        aplicar(efectiva_vacia(), cuerpo(listas={"procesos": [{"id": "r12345678", "datos": {"nombre": "A"}}]}), es_alta=True)
    with pytest.raises(ErrorFicha):
        aplicar(efectiva_vacia(), cuerpo(listas={"procesos": [{"id": None, "datos": {"nombre": str(i)}} for i in range(61)]}), es_alta=True)
    nueva, _ = aplicar(efectiva_vacia(), cuerpo(listas={"procesos": [{"id": None, "datos": {"nombre": str(i)}} for i in range(60)]}))
    assert len(nueva["listas"]["procesos"]) == 60


@pytest.mark.parametrize("listas", [{"inventada": []}, {"procesos": [{"id": None, "datos": {"nombre": "A", "zzz": "x"}}]},
                                    {"procesos": [{"id": None, "datos": {"gxp": "talvez"}}]}, {"procesos": [{"id": None, "datos": {}}]},
                                    {"procesos": [{"id": None, "datos": {"nombre": "A"}}, {"id": "r0000aaaa", "datos": {"nombre": "B"}}]}])
def test_listas_invalidas_se_rechazan_con_el_campo_de_la_lista(listas):
    with pytest.raises(ErrorFicha) as x:
        aplicar(efectiva_vacia(), cuerpo(listas=listas))
    assert x.value.campo.startswith("lista:") or x.value.campo.startswith("procesos.")


def test_fila_repetida_se_rechaza():
    ef = efectiva_con_lista("procesos", [fila_manual({"nombre": "A"}, "r0000aaaa")])
    f = {"id": "r0000aaaa", "datos": {"nombre": "A"}}
    with pytest.raises(ErrorFicha) as x:
        aplicar(ef, cuerpo(listas={"procesos": [f, f]}))
    assert x.value.campo == "lista:procesos"


def test_resolver_usar_propuesta_toma_valor_y_origen_propuestos_a_nombre_de_quien_elige():
    c = [{"clave": "identificacion.version_sistema", "guardado": "4.2.0", "propuesto": "4.2.1", "origen_propuesto": origen("declarado", "Datos del proyecto")}]
    ef = efectiva_con({"identificacion.version_sistema": ("4.2.0", origen("editado", None, "adm_b", 1.0))})
    nueva, cambios = aplicar(ef, cuerpo(resoluciones={"identificacion.version_sistema": "usar_propuesta"}, propuesta_hash="h"), conflictos=c,
                             propuesta=prop(version="4.2.1"), ahora=7.0)
    assert nueva["areas"]["identificacion"]["version_sistema"] == {"valor": "4.2.1", "origen": {"tipo": "declarado", "ref": "Datos del proyecto", "por": "adm_a", "en": 7.0}}
    assert cambios == ["identificacion.version_sistema"]


def test_resolver_mantener_guarda_la_huella_del_descarte():
    c = [{"clave": "identificacion.version_sistema", "guardado": "4.2.0", "propuesto": "4.2.1", "origen_propuesto": origen("declarado", "x")}]
    ef = efectiva_con({"identificacion.version_sistema": ("4.2.0", origen("editado", None, "adm_b", 1.0))})
    nueva, cambios = aplicar(ef, cuerpo(resoluciones={"identificacion.version_sistema": "mantener"}, propuesta_hash="h"), conflictos=c,
                             propuesta=prop(version="4.2.1"), ahora=7.0)
    assert nueva["descartes"]["identificacion.version_sistema"] == huella_valor("4.2.1") and nueva["areas"]["identificacion"]["version_sistema"]["valor"] == "4.2.0"
    assert cambios == []


def test_resolucion_sin_conflicto_real_o_con_propuesta_vieja_se_rechaza():
    with pytest.raises(ErrorFicha) as x:
        aplicar(efectiva_vacia(), cuerpo(resoluciones={"instalacion.planta": "mantener"}, propuesta_hash="h"))
    assert x.value.campo == "resoluciones"
    c = [{"clave": "identificacion.version_sistema", "guardado": "a", "propuesto": "b", "origen_propuesto": origen("declarado", "x")}]
    with pytest.raises(ErrorFicha) as y:
        aplicar(efectiva_con({"identificacion.version_sistema": ("a", origen("editado", None, "u", 1.0))}),
                cuerpo(resoluciones={"identificacion.version_sistema": "mantener"}, propuesta_hash="vieja"), conflictos=c,
                propuesta=prop(version="b"), hash_actual="nueva")
    assert y.value.campo == "propuesta_hash"
    with pytest.raises(ErrorFicha) as z:                      # resolver sin mandar la huella de la propuesta vista
        aplicar(efectiva_vacia(), cuerpo(resoluciones={"identificacion.version_sistema": "mantener"}), conflictos=c)
    assert z.value.campo == "propuesta_hash"


def test_resolucion_con_valor_desconocido_se_rechaza():
    with pytest.raises(ErrorFicha) as x:
        edicion.validar_cuerpo(cuerpo(resoluciones={"identificacion.version_sistema": "borrar"}, propuesta_hash="h"))
    assert x.value.campo == "resoluciones"


def test_la_misma_clave_en_cambios_y_resoluciones_se_rechaza():
    c = [{"clave": "identificacion.version_sistema", "guardado": "a", "propuesto": "b", "origen_propuesto": origen("declarado", "x")}]
    ef = efectiva_con({"identificacion.version_sistema": ("a", origen("editado", None, "u", 1.0))})
    with pytest.raises(ErrorFicha) as x:
        aplicar(ef, cuerpo(campos={"identificacion.version_sistema": {"valor": "z"}},
                           resoluciones={"identificacion.version_sistema": "mantener"}, propuesta_hash="h"), conflictos=c, propuesta=prop(version="b"))
    assert x.value.campo == "resoluciones"
    cl = [{"clave": "lista:roles_usuarios", "guardado": [], "propuesto": [], "origen_propuesto": origen("documento", "URS")}]
    with pytest.raises(ErrorFicha) as y:
        aplicar(efectiva_vacia(), cuerpo(listas={"roles_usuarios": [{"id": None, "datos": {"rol": "A"}}]},
                                         resoluciones={"lista:roles_usuarios": "mantener"}, propuesta_hash="h"), conflictos=cl)
    assert y.value.campo == "resoluciones"


# ---- listas automaticas (Ruling L / C5) ----

def _fila_auto(prop_ficha, rol):
    return next(f for f in prop_ficha["listas"]["roles_usuarios"] if f["datos"]["rol"] == rol)


def test_quitar_una_fila_automatica_escribe_el_descarte_y_pone_autor_en_lo_cambiado():
    p = propuesta_con_roles(["Operador", "Revisor", "Gerente"])
    ef = copy.deepcopy(p)
    ids = {f["datos"]["rol"]: f["id"] for f in ef["listas"]["roles_usuarios"]}
    nueva, cambios = aplicar(ef, cuerpo(listas={"roles_usuarios": [
        {"id": ids["Operador"], "datos": {"rol": "Operador", "cantidad": 5}},
        {"id": ids["Revisor"], "datos": {"rol": "Revisor"}}]}, propuesta_hash="h"), propuesta=p, ahora=8.0)
    assert cambios == ["lista:roles_usuarios"]
    assert nueva["descartes"]["lista:roles_usuarios"] == prop_mod.huella_lista("roles_usuarios", p["listas"]["roles_usuarios"])
    filas = {f["datos"]["rol"]: f for f in nueva["listas"]["roles_usuarios"]}
    assert set(filas) == {"Operador", "Revisor"}
    assert filas["Operador"]["origen"]["por"] == "adm_a" and filas["Operador"]["origen"]["en"] == 8.0
    assert filas["Revisor"]["origen"] == ef["listas"]["roles_usuarios"][1]["origen"] and filas["Revisor"]["origen"]["por"] is None


def test_guardar_sin_tocar_filas_de_la_lista_automatica_no_escribe_descarte():
    p = propuesta_con_roles(["Operador"])
    nueva, cambios = aplicar(copy.deepcopy(p), cuerpo(campos={"instalacion.planta": {"valor": "Pilar"}}), propuesta=p)
    assert "lista:roles_usuarios" not in nueva["descartes"] and cambios == ["instalacion.planta"]


def test_fila_quitada_a_mano_no_vuelve_en_la_lectura_siguiente_con_fusionar():
    p = propuesta_con_roles(["Operador", "Revisor", "Gerente"])
    leida = prop_mod.fusionar(None, p, vsr_sellado=None)
    ef = leida["efectiva"]
    quedan = [{"id": f["id"], "datos": f["datos"]} for f in ef["listas"]["roles_usuarios"] if f["datos"]["rol"] != "Gerente"]
    guardada, _ = aplicar(ef, cuerpo(listas={"roles_usuarios": quedan}, propuesta_hash="h"), propuesta=p)
    de_nuevo = prop_mod.fusionar(guardada, p, vsr_sellado=True)
    roles = [f["datos"]["rol"] for f in de_nuevo["efectiva"]["listas"]["roles_usuarios"]]
    assert roles == ["Operador", "Revisor"] and de_nuevo["conflictos"] == []
    # y la fila quitada sigue sin volver con la misma propuesta en lecturas posteriores
    otra = prop_mod.fusionar(de_nuevo["efectiva"], p, vsr_sellado=True)
    assert [f["datos"]["rol"] for f in otra["efectiva"]["listas"]["roles_usuarios"]] == ["Operador", "Revisor"] and otra["conflictos"] == []


def test_si_la_propuesta_trae_un_rol_nuevo_tras_quitar_otro_hay_conflicto_de_lista():
    p = propuesta_con_roles(["Operador", "Gerente"])
    ef = prop_mod.fusionar(None, p, vsr_sellado=None)["efectiva"]
    quedan = [{"id": f["id"], "datos": f["datos"]} for f in ef["listas"]["roles_usuarios"] if f["datos"]["rol"] == "Operador"]
    guardada, _ = aplicar(ef, cuerpo(listas={"roles_usuarios": quedan}, propuesta_hash="h"), propuesta=p)
    p2 = propuesta_con_roles(["Operador", "Gerente", "Auditor"])
    r = prop_mod.fusionar(guardada, p2, vsr_sellado=True)
    assert [c["clave"] for c in r["conflictos"]] == ["lista:roles_usuarios"]


def _conflicto_lista(p):
    return [{"clave": "lista:roles_usuarios", "guardado": [], "propuesto": [f["datos"] for f in p["listas"]["roles_usuarios"]],
             "origen_propuesto": p["listas"]["roles_usuarios"][0]["origen"]}]


def test_resolver_mantener_en_una_lista_guarda_la_huella_y_el_conflicto_no_reaparece():
    p = propuesta_con_roles(["Operador"])
    ef = esquema.ficha_vacia()
    ef["listas"]["roles_usuarios"] = [fila_manual({"rol": "Otro", "cantidad": None}, "r0000aaaa")]
    guardada, cambios = aplicar(ef, cuerpo(resoluciones={"lista:roles_usuarios": "mantener"}, propuesta_hash="h"), conflictos=_conflicto_lista(p), propuesta=p)
    assert guardada["descartes"]["lista:roles_usuarios"] == prop_mod.huella_lista("roles_usuarios", p["listas"]["roles_usuarios"]) and cambios == []
    assert [f["datos"]["rol"] for f in guardada["listas"]["roles_usuarios"]] == ["Otro"]
    assert prop_mod.fusionar(guardada, p, vsr_sellado=True)["conflictos"] == []


def test_resolver_usar_propuesta_en_una_lista_agrega_lo_que_falta_a_nombre_de_quien_elige():
    p = propuesta_con_roles(["Operador", "Revisor"])
    ef = esquema.ficha_vacia()
    ef["listas"]["roles_usuarios"] = [fila_manual({"rol": "revisor", "cantidad": 3}, "r0000aaaa")]
    guardada, cambios = aplicar(ef, cuerpo(resoluciones={"lista:roles_usuarios": "usar_propuesta"}, propuesta_hash="h"), conflictos=_conflicto_lista(p), propuesta=p, ahora=6.0)
    filas = guardada["listas"]["roles_usuarios"]
    assert [f["datos"]["rol"] for f in filas] == ["revisor", "Operador"] and filas[0]["datos"]["cantidad"] == 3
    assert filas[1]["origen"] == {"tipo": "documento", "ref": _fila_auto(p, "Operador")["origen"]["ref"], "por": "adm_a", "en": 6.0}
    assert filas[1]["id"] == _fila_auto(p, "Operador")["id"] and cambios == ["lista:roles_usuarios"]
    assert prop_mod.fusionar(guardada, p, vsr_sellado=True)["conflictos"] == []


# ---- validar_cuerpo ----

def test_validar_cuerpo_normaliza_y_completa_claves():
    assert edicion.validar_cuerpo({"base_rev": 0}) == {"base_rev": 0, "motivo": None, "cambios": {"campos": {}, "listas": {}},
                                                       "resoluciones": {}, "propuesta_hash": None, "confirmar_estado": None}
    assert edicion.validar_cuerpo({"base_rev": 2, "cambios": {}, "confirmar_estado": "vigente"})["confirmar_estado"] == "vigente"


@pytest.mark.parametrize("cuerpo_malo,campo", [
    (None, "cuerpo"), ([], "cuerpo"), ("x", "cuerpo"), ({}, "base_rev"),
    ({"base_rev": True}, "base_rev"), ({"base_rev": -1}, "base_rev"), ({"base_rev": 1.5}, "base_rev"), ({"base_rev": "1"}, "base_rev"),
    ({"base_rev": 1, "motivo": 5}, "motivo"), ({"base_rev": 1, "project_id": "OTRO"}, "cuerpo"),
    ({"base_rev": 1, "cambios": []}, "cambios"), ({"base_rev": 1, "cambios": {"x": 1}}, "cambios"),
    ({"base_rev": 1, "cambios": {"campos": []}}, "cambios"), ({"base_rev": 1, "cambios": {"listas": {"a": {}}}}, "lista:a"),
    ({"base_rev": 1, "cambios": {"campos": {"a.b": {}}}}, "a.b"), ({"base_rev": 1, "cambios": {"campos": {"a.b": 3}}}, "a.b"),
    ({"base_rev": 1, "resoluciones": []}, "resoluciones"), ({"base_rev": 1, "resoluciones": {"a": 1}}, "resoluciones"),
    ({"base_rev": 1, "propuesta_hash": 3}, "propuesta_hash"), ({"base_rev": 1, "propuesta_hash": "x" * 200}, "propuesta_hash"),
    ({"base_rev": 1, "confirmar_estado": "vencido"}, "confirmar_estado"), ({"base_rev": 1, "confirmar_estado": True}, "confirmar_estado"),
])
def test_validar_cuerpo_rechaza_formas_invalidas(cuerpo_malo, campo):
    with pytest.raises(ErrorFicha) as x:
        edicion.validar_cuerpo(cuerpo_malo)
    assert x.value.campo == campo


def test_aplicar_acepta_confirmar_estado_en_el_cuerpo_sin_aplicarlo():
    nueva, cambios = aplicar(efectiva_vacia(), cuerpo(confirmar_estado="vigente"))
    assert nueva == efectiva_vacia() and cambios == []


# ---- confirmar_estado ----

def test_confirmar_estado_exige_vsr_sellado_y_un_estado_propuesto():
    ef = efectiva_vacia()
    ep = {"valor": "vigente", "ref": "VSR sellado en Omega el 2026-03-14"}
    copia = copy.deepcopy(ef)
    nueva = edicion.confirmar_estado(ef, usuario="adm_a", ahora=3.0, vsr_sellado=True, estado_propuesto=ep)
    assert nueva["areas"]["mantenimiento"]["estado_validado"] == {"valor": "vigente", "origen": {"tipo": "documento", "ref": ep["ref"], "por": "adm_a", "en": 3.0}}
    assert ef == copia
    for vsr, prop_ in ((None, ep), (False, ep), (True, None), (True, {"valor": "vencido", "ref": "x"}), (True, {"valor": "vigente"})):
        with pytest.raises(ErrorFicha) as x:
            edicion.confirmar_estado(ef, usuario="a", ahora=1.0, vsr_sellado=vsr, estado_propuesto=prop_)
        assert x.value.campo == "confirmar_estado"


# ---- ronda de retoques ----

def test_mismo_valor_con_fuente_distinta_es_una_edicion_real():
    ef = efectiva_con({"instalacion.planta": ("Pilar", origen("editado", None, "adm_b", 5.0))})
    fuente = {"tipo": "documento", "ref": "SOP-7 p. 3"}
    r = aplicar(ef, cuerpo(campos={"instalacion.planta": {"valor": "Pilar", "fuente": fuente}}), ahora=9.0)
    assert r[0]["areas"]["instalacion"]["planta"] == {"valor": "Pilar", "origen": {"tipo": "documento", "ref": "SOP-7 p. 3", "por": "adm_a", "en": 9.0}}
    assert r[1] == ["instalacion.planta"] and r.cambio is True
    # misma fuente que ya tiene: no cambia nada
    ef2 = r[0]
    r2 = aplicar(ef2, cuerpo(campos={"instalacion.planta": {"valor": "Pilar", "fuente": fuente}}), ahora=10.0)
    assert r2[0] == ef2 and r2[1] == [] and r2.cambio is False


def test_fila_igual_con_fuente_distinta_cambia_su_origen():
    ef = efectiva_con_lista("procesos", [fila_manual({"nombre": "A"}, "r0000aaaa")])
    fuente = {"tipo": "declarado", "ref": "Cliente"}
    r = aplicar(ef, cuerpo(listas={"procesos": [{"id": "r0000aaaa", "datos": {"nombre": "A"}, "fuente": fuente}]}), ahora=2.0)
    assert r[0]["listas"]["procesos"][0]["origen"] == {"tipo": "declarado", "ref": "Cliente", "por": "adm_a", "en": 2.0} and r[1] == ["lista:procesos"]


def test_tocar_la_lista_con_propuesta_exige_la_huella_vigente():
    p = propuesta_con_roles(["Operador"])
    ef = copy.deepcopy(p)
    lista = {"roles_usuarios": [{"id": ef["listas"]["roles_usuarios"][0]["id"], "datos": {"rol": "Operador", "cantidad": 2}}]}
    for ph in (None, "vieja"):
        with pytest.raises(ErrorFicha) as x:
            aplicar(ef, cuerpo(listas=lista, propuesta_hash=ph), propuesta=p, hash_actual="nueva")
        assert x.value.campo == "propuesta_hash"
    assert aplicar(ef, cuerpo(listas=lista, propuesta_hash="nueva"), propuesta=p, hash_actual="nueva").cambio is True
    # otras listas y escalares no la piden
    assert aplicar(ef, cuerpo(listas={"procesos": [{"id": None, "datos": {"nombre": "A"}}]}), propuesta=p).cambio is True


def test_huella_vieja_en_el_camino_de_listas_se_rechaza():
    p = propuesta_con_roles(["Operador"])
    with pytest.raises(ErrorFicha) as x:
        aplicar(esquema.ficha_vacia(), cuerpo(resoluciones={"lista:roles_usuarios": "mantener"}, propuesta_hash="vieja"),
                conflictos=_conflicto_lista(p), propuesta=p, hash_actual="nueva")
    assert x.value.campo == "propuesta_hash"


def test_usar_propuesta_con_fila_automatica_renombrada_que_conserva_el_id_agrega_la_propuesta():
    p = propuesta_con_roles(["Operador"])
    id_auto = p["listas"]["roles_usuarios"][0]["id"]
    ef = esquema.ficha_vacia()
    ef["listas"]["roles_usuarios"] = [{"id": id_auto, "datos": {"rol": "Otro nombre", "cantidad": None}, "origen": origen("editado", None, "adm_b", 1.0)}]
    r = aplicar(ef, cuerpo(resoluciones={"lista:roles_usuarios": "usar_propuesta"}, propuesta_hash="h"), conflictos=_conflicto_lista(p), propuesta=p, ahora=6.0)
    filas = r[0]["listas"]["roles_usuarios"]
    assert [f["datos"]["rol"] for f in filas] == ["Otro nombre", "Operador"] and filas[1]["id"] != id_auto
    assert len({f["id"] for f in filas}) == 2 and r[1] == ["lista:roles_usuarios"] and "lista:roles_usuarios" in r[0]["descartes"]


def test_usar_propuesta_de_lista_que_no_agrega_nada_no_escribe_descarte_ni_cambia():
    p = propuesta_con_roles(["Operador"])
    ef = esquema.ficha_vacia()
    ef["listas"]["roles_usuarios"] = [fila_manual({"rol": "OPERADOR", "cantidad": 1}, "r0000aaaa")]
    r = aplicar(ef, cuerpo(resoluciones={"lista:roles_usuarios": "usar_propuesta"}, propuesta_hash="h"), conflictos=_conflicto_lista(p), propuesta=p)
    assert r[0] == ef and r[1] == [] and r.cambio is False


def test_mantener_escalar_deja_cambios_vacio_pero_marca_cambio():
    c = [{"clave": "identificacion.version_sistema", "guardado": "a", "propuesto": "b", "origen_propuesto": origen("declarado", "x")}]
    ef = efectiva_con({"identificacion.version_sistema": ("a", origen("editado", None, "u", 1.0))})
    r = aplicar(ef, cuerpo(resoluciones={"identificacion.version_sistema": "mantener"}, propuesta_hash="h"), conflictos=c, propuesta=prop(version="b"))
    assert r[1] == [] and r.cambio is True and "identificacion.version_sistema" in r[0]["descartes"]


def test_mezcla_de_mantener_y_usar_propuesta_en_claves_distintas():
    c = [{"clave": "identificacion.version_sistema", "guardado": "a", "propuesto": "b", "origen_propuesto": origen("declarado", "x")},
         {"clave": "instalacion.planta", "guardado": "P1", "propuesto": "P2", "origen_propuesto": origen("declarado", "y")}]
    ef = efectiva_con({"identificacion.version_sistema": ("a", origen("editado", None, "u", 1.0)),
                       "instalacion.planta": ("P1", origen("editado", None, "u", 1.0))})
    r = aplicar(ef, cuerpo(resoluciones={"identificacion.version_sistema": "mantener", "instalacion.planta": "usar_propuesta"}, propuesta_hash="h"),
                conflictos=c, propuesta=prop(version="b"), ahora=3.0)
    assert r[0]["areas"]["identificacion"]["version_sistema"]["valor"] == "a" and r[0]["descartes"] == {"identificacion.version_sistema": huella_valor("b")}
    assert r[0]["areas"]["instalacion"]["planta"]["valor"] == "P2" and r[1] == ["instalacion.planta"] and r.cambio is True


def test_cambio_es_falso_sin_cambios_y_verdadero_con_cambios():
    assert aplicar(efectiva_vacia(), cuerpo()).cambio is False
    assert aplicar(efectiva_vacia(), cuerpo(campos={"instalacion.planta": {"valor": "P"}})).cambio is True


def test_confirmar_estado_ya_vigente_no_reescribe_autor_y_fecha():
    ef = efectiva_con({"mantenimiento.estado_validado": ("vigente", origen("documento", "VSR", "adm_b", 1.0))})
    with pytest.raises(ErrorFicha) as x:
        edicion.confirmar_estado(ef, usuario="adm_a", ahora=9.0, vsr_sellado=True, estado_propuesto={"valor": "vigente", "ref": "VSR"})
    assert x.value.campo == "confirmar_estado" and x.value.mensaje == "ya_vigente"


def test_fusionar_la_fila_automatica_pendiente_recupera_su_origen_si_la_propuesta_la_vuelve_a_traer():
    p1 = propuesta_con_roles(["Operador", "Revisor"])
    ef = prop_mod.fusionar(None, p1, vsr_sellado=None)["efectiva"]
    # una persona cambia la cantidad de Operador: la lista queda «tocada»
    ids = {f["datos"]["rol"]: f["id"] for f in ef["listas"]["roles_usuarios"]}
    g, _ = aplicar(ef, cuerpo(listas={"roles_usuarios": [{"id": ids["Operador"], "datos": {"rol": "Operador", "cantidad": 3}},
                                                          {"id": ids["Revisor"], "datos": {"rol": "Revisor"}}]}, propuesta_hash="h"), propuesta=p1)
    sin = prop_mod.fusionar(g, propuesta_con_roles(["Operador"]), vsr_sellado=True)["efectiva"]
    rev = next(f for f in sin["listas"]["roles_usuarios"] if f["datos"]["rol"] == "Revisor")
    assert rev["origen"]["tipo"] == "pendiente"
    vuelve = prop_mod.fusionar(sin, p1, vsr_sellado=True)["efectiva"]
    rev2 = next(f for f in vuelve["listas"]["roles_usuarios"] if f["datos"]["rol"] == "Revisor")
    assert rev2["origen"] == next(f for f in p1["listas"]["roles_usuarios"] if f["datos"]["rol"] == "Revisor")["origen"]


def test_filas_faltantes_compara_por_nombre_sin_acentos_ni_mayusculas_y_no_por_id():
    p = propuesta_con_roles(["Operador", "Revisión"])
    guardadas = [{"id": p["listas"]["roles_usuarios"][0]["id"], "datos": {"rol": "Otro", "cantidad": None}},
                 {"id": "r0000aaaa", "datos": {"rol": "REVISION", "cantidad": None}}]
    assert [f["datos"]["rol"] for f in prop_mod.filas_faltantes("roles_usuarios", guardadas, p["listas"]["roles_usuarios"])] == ["Operador"]
    assert prop_mod.filas_faltantes("procesos", [], p["listas"]["roles_usuarios"]) == []


def test_conocidos_delimita_el_codigo_y_no_acepta_prefijos_enganosos():
    from ficha.edicion import Conocidos
    c = Conocidos(documentos=["URS-001"], pruebas=["TC-OQ-001"])
    for ok in ("URS-001", " urs-001 ", "URS-001, p. 7", "URS-001 p. 7", "URS-001: cap. 2"):
        c.verificar("k", {"tipo": "documento", "ref": ok})
    for mal in ("URS-0011", "URS-001A", "URS-001-2", "URS-00", "XURS-001", "URS-001.1"):
        with pytest.raises(ErrorFicha):
            c.verificar("k", {"tipo": "documento", "ref": mal})
    c.verificar("k", {"tipo": "prueba", "ref": "TC-OQ-001"})
    with pytest.raises(ErrorFicha) as e:
        c.verificar("k", {"tipo": "prueba", "ref": "TC-OQ-0011"})
    assert "TC-OQ-0011" not in e.value.mensaje
    c.verificar("k", {"tipo": "declarado", "ref": "cualquier cosa"})


def test_codigo_corto_solo_vale_por_igualdad_exacta():
    from ficha.edicion import Conocidos
    c = Conocidos(documentos=["A", "AB", "ABC"])
    c.verificar("k", {"tipo": "documento", "ref": "A"})
    c.verificar("k", {"tipo": "documento", "ref": "AB"})
    c.verificar("k", {"tipo": "documento", "ref": "ABC (lo que sea)"})
    for mal in ("A (lo que sea)", "A, p. 1", "AB, p. 1"):
        with pytest.raises(ErrorFicha):
            c.verificar("k", {"tipo": "documento", "ref": mal})


def test_codigos_con_acentos_se_comparan_normalizados_nfc_nfd():
    import unicodedata
    from ficha.edicion import Conocidos
    nfc = unicodedata.normalize("NFC", "PLAN-Ñandú-01")
    nfd = unicodedata.normalize("NFD", nfc)
    assert nfc != nfd
    Conocidos(documentos=[nfc]).verificar("k", {"tipo": "documento", "ref": nfd + ", p. 2"})
    Conocidos(documentos=[nfd]).verificar("k", {"tipo": "documento", "ref": nfc})


def test_mensaje_de_prueba_dice_ejecucion_registrada_y_es_caso_es_la_regla_unica():
    from ficha.edicion import Conocidos
    with pytest.raises(ErrorFicha) as e:
        Conocidos(pruebas=["TC-OQ-001"]).verificar("k", {"tipo": "prueba", "ref": "TC-OQ-002"})
    assert e.value.mensaje == "La prueba indicada no tiene ejecución registrada en este proyecto."
    assert esquema.es_caso("TC-OQ-001") and not esquema.es_caso("t1") and not esquema.es_caso("TC-OQ-0011")


# ------------------------------------------------------------------ componentes: codigo del servidor
def _comp(categoria, nombre, id=None, **extra):
    return {"id": id, "datos": {"categoria": categoria, "nombre": nombre, **extra}}


def _guardar_componentes(ef, filas):
    nueva, cambios = aplicar(ef, cuerpo(listas={"componentes": filas}))
    return nueva, cambios


def _codigos(ficha):
    return [f["datos"]["codigo"] for f in ficha["listas"]["componentes"]]


def _eco(ficha, quitar=()):
    return [{"id": f["id"], "datos": {k: v for k, v in f["datos"].items() if k != "codigo"}}
            for f in ficha["listas"]["componentes"] if f["datos"]["codigo"] not in quitar]


def test_alta_de_componentes_con_codigos_correlativos_por_categoria():
    g, cambios = _guardar_componentes(efectiva_vacia(), [
        _comp("software", "A"), _comp("infraestructura", "B"), _comp("seguridad", "C"), _comp("software", "D")])
    assert _codigos(g) == ["COMP-SW-01", "COMP-INF-01", "COMP-SEC-01", "COMP-SW-02"] and cambios == ["lista:componentes"]
    assert g["codigos_componentes"] == {"software": 2, "infraestructura": 1, "seguridad": 1}


def test_un_codigo_borrado_no_se_reutiliza_ni_despues_de_fusionar():
    g, _ = _guardar_componentes(efectiva_vacia(), [_comp("software", "A"), _comp("software", "B")])
    sin, _ = _guardar_componentes(g, _eco(g, quitar=("COMP-SW-02",)))
    vacia, _ = _guardar_componentes(sin, [])
    releida = prop_mod.fusionar(vacia, prop(), vsr_sellado=None)["efectiva"]
    otra, _ = _guardar_componentes(releida, [_comp("software", "C"), _comp("infraestructura", "I")])
    assert _codigos(otra) == ["COMP-SW-03", "COMP-INF-01"]


def test_borrar_y_crear_en_el_mismo_guardado_no_reutiliza():
    g, _ = _guardar_componentes(efectiva_vacia(), [_comp("seguridad", "A")])
    otra, _ = _guardar_componentes(g, [_comp("seguridad", "B")])
    assert _codigos(otra) == ["COMP-SEC-02"]


def test_sin_contador_guardado_se_parte_del_codigo_mas_alto():
    g, _ = _guardar_componentes(efectiva_vacia(), [_comp("software", "A")])
    del g["codigos_componentes"]
    otra, _ = _guardar_componentes(g, _eco(g) + [_comp("software", "B")])
    assert _codigos(otra) == ["COMP-SW-01", "COMP-SW-02"]


def test_guardar_sin_cambios_conserva_codigo_y_origen_y_editar_conserva_el_codigo():
    g, _ = _guardar_componentes(efectiva_vacia(), [_comp("software", "A")])
    igual, cambios = _guardar_componentes(g, _eco(g))
    assert cambios == [] and igual == g
    filas = _eco(g)
    filas[0]["datos"]["version"] = "2"
    otra, _ = _guardar_componentes(g, filas)
    assert _codigos(otra) == ["COMP-SW-01"] and otra["listas"]["componentes"][0]["datos"]["version"] == "2"


@pytest.mark.parametrize("nueva_categoria", ["infraestructura", None])
def test_la_categoria_de_una_fila_creada_no_cambia(nueva_categoria):
    g, _ = _guardar_componentes(efectiva_vacia(), [_comp("software", "A")])
    filas = _eco(g)
    filas[0]["datos"]["categoria"] = nueva_categoria
    with pytest.raises(ErrorFicha) as x:
        _guardar_componentes(g, filas)
    assert x.value.campo == "lista:componentes" and "categoría" in x.value.mensaje


def test_un_componente_nuevo_necesita_categoria():
    with pytest.raises(ErrorFicha):
        _guardar_componentes(efectiva_vacia(), [_comp(None, "A")])


@pytest.mark.parametrize("codigo", ["COMP-SW-77", "COMP-SW-01", "", None])
def test_el_codigo_que_manda_el_cliente_se_rechaza(codigo):
    with pytest.raises(ErrorFicha) as x:
        _guardar_componentes(efectiva_vacia(), [_comp("software", "A", codigo=codigo)])
    assert x.value.campo == "lista:componentes"
    g, _ = _guardar_componentes(efectiva_vacia(), [_comp("software", "A")])
    filas = _eco(g)
    filas[0]["datos"]["codigo"] = codigo
    with pytest.raises(ErrorFicha):
        _guardar_componentes(g, filas)


def test_el_cuerpo_no_puede_mandar_el_contador():
    c = cuerpo(listas={})
    c["codigos_componentes"] = {"software": 0}
    with pytest.raises(ErrorFicha):
        aplicar(efectiva_vacia(), c)


def test_despues_del_99_el_numero_crece_y_no_se_reutiliza():
    ef = efectiva_vacia()
    ef["codigos_componentes"]["software"] = 98
    g, _ = _guardar_componentes(ef, [_comp("software", "A"), _comp("software", "B"), _comp("software", "C")])
    assert _codigos(g) == ["COMP-SW-99", "COMP-SW-100", "COMP-SW-101"]
    sin, _ = _guardar_componentes(g, _eco(g, quitar=("COMP-SW-101",)))
    del sin["codigos_componentes"]           # aun sin contador, el codigo de tres digitos se reconoce
    otra, _ = _guardar_componentes(sin, _eco(sin) + [_comp("software", "D")])
    assert _codigos(otra) == ["COMP-SW-99", "COMP-SW-100", "COMP-SW-101"]
    con, _ = _guardar_componentes(g, _eco(g, quitar=("COMP-SW-101",)))
    otra, _ = _guardar_componentes(con, _eco(con) + [_comp("software", "E")])
    assert _codigos(otra) == ["COMP-SW-99", "COMP-SW-100", "COMP-SW-102"]


def test_los_enteros_de_acceso_se_guardan_como_numero():
    nueva, _ = aplicar(efectiva_vacia(), cuerpo(campos={"acceso.bloqueo_intentos": {"valor": 0}}))
    assert nueva["areas"]["acceso"]["bloqueo_intentos"]["valor"] == 0


# ------------------------------------------------------------------ tamaño y redactores
def _campos_nuevos(relleno):
    valores = {}
    for clave, spec in esquema.catalogo()["campos"].items():
        if clave.split(".")[0] not in ("respaldo", "acceso", "proteccion", "hora", "entornos"):
            continue
        tipo = spec["tipo"]
        valor = (relleno * spec["max"] if tipo == "texto" else spec["valores"][0] if tipo == "lista"
                 else spec["max"] if tipo == "entero" else "2026-12-10")
        valores[clave] = {"valor": valor, "fuente": {"tipo": "declarado", "ref": relleno * 200}}
    return valores


def _ficha_llena(relleno):
    cols = esquema.catalogo()["listas"]["componentes"]
    categorias = cols["categoria"]["valores"]
    filas = []
    for i in range(40):
        datos = {c: (relleno * s["max"] if s["tipo"] == "texto" else max(s["valores"], key=len))
                 for c, s in cols.items() if s.get("editable", True)}
        datos["categoria"] = categorias[i % 3]
        filas.append({"id": None, "datos": datos, "fuente": {"tipo": "declarado", "ref": relleno * 200}})
    return aplicar(efectiva_vacia(), cuerpo(campos=_campos_nuevos(relleno), listas={"componentes": filas}))[0]


def test_una_ficha_con_40_componentes_completos_entra_en_el_tope(tmp_path):
    tam = len(json.dumps(_ficha_llena("x"), sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert tam <= esquema.MAX_BYTES_FICHA, tam


def _otras_listas(cantidades, relleno, fraccion):
    """Filas de las demas listas, con cada texto (y la referencia de la fuente) a `fraccion` de su largo maximo."""
    listas = {}
    for nombre, n in cantidades.items():
        cols = esquema.catalogo()["listas"][nombre]
        datos = {c: (relleno * int(s["max"] * fraccion) if s["tipo"] == "texto" else max(s["valores"], key=len) if s["tipo"] == "lista"
                     else s["max"] if s["tipo"] == "entero" else "2026-12-10") for c, s in cols.items()}
        listas[nombre] = [{"id": None, "datos": dict(datos), "fuente": {"tipo": "declarado", "ref": relleno * int(200 * fraccion)}}
                          for _ in range(n)]
    return listas


def test_el_caso_pesado_realista_entra_en_el_tope():
    """40 componentes y los campos nuevos al largo maximo en caracteres de 2 bytes, mas las otras listas pobladas a
    medio largo. Con las otras listas tambien al maximo no entra."""
    listas = _otras_listas({"roles_usuarios": 10, "procesos": 10, "interfaces": 10, "documentos_cliente": 15}, "ñ", 0.5)
    ficha, _ = aplicar(_ficha_llena("ñ"), cuerpo(listas=listas, propuesta_hash="h"))
    assert len(ficha["listas"]["componentes"]) == 40 and len(ficha["listas"]["documentos_cliente"]) == 15
    tam = len(json.dumps(ficha, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    assert 64 * 1024 < tam <= esquema.MAX_BYTES_FICHA == 128 * 1024, tam


def test_lo_nuevo_no_entra_en_lo_que_ven_los_redactores():
    from agentes import redactor_frs_fuentes, redactor_hlra_fuentes, redactor_urs_fuentes
    antes = efectiva_vacia()
    antes["areas"]["instalacion"]["alojamiento"] = {"valor": "local", "origen": origen("declarado", "Cliente")}
    despues = copy.deepcopy(antes)
    llena = _ficha_llena("x")
    for area in ("respaldo", "acceso", "proteccion", "hora", "entornos"):
        despues["areas"][area] = llena["areas"][area]
    despues["listas"]["componentes"] = llena["listas"]["componentes"]
    despues["codigos_componentes"] = llena["codigos_componentes"]
    for ver in (redactor_urs_fuentes.ficha_para_redactor, redactor_urs_fuentes.declaracion_de_integridad,
                redactor_hlra_fuentes.ficha_para_hlra, redactor_frs_fuentes._ficha):
        assert ver(despues) == ver(antes)
