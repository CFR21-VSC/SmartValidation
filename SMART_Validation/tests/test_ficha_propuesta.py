import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ficha import esquema  # noqa: E402
from ficha.esquema import huella_valor, origen  # noqa: E402
from ficha.propuesta import armar_propuesta, fusionar, huella_propuesta, indicadores  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def leer_fixture(nombre):
    with open(os.path.join(FIX, nombre), encoding="utf-8") as f:
        return f.read()


def entrada(**cambios):
    base = {"proyecto": {"name": None, "system_name": None, "system_type": None, "cliente": None, "code": None},
            "system_info": {}, "categoria": {"vigente": None, "origen": None, "decidida_por": None, "decidida_en": None},
            "firmas": {"disponible": True, "documentos": {}}, "documentos": [], "firmantes": [], "pruebas": []}
    base.update(cambios)
    return base


def doc(tipo, code, json_data, title=None, version=None):
    return {"doc_type": tipo, "code": code, "title": title, "version": version, "rev": None, "json_data": json_data}


def firmas(sealed_at=None, **estados):
    return {"disponible": True, "documentos": {t: {"estado": e, "sealed_at": sealed_at} for t, e in estados.items()}}


def propuesta_con(version=None, categoria=None, roles=None):
    docs, fi = [], {"disponible": True, "documentos": {}}
    if roles is not None:
        filas = [[r, "x"] for r in roles]
        urs = {"secciones": [{"tipo": "tabla", "titulo": "Usuarios", "columnas": ["Rol", "Descripcion"], "filas": filas}]}
        import json
        docs.append(doc("URS", "URS-T", json.dumps(urs)))
        fi = firmas(URS="aprobado")
    return armar_propuesta(entrada(system_info={"versionSistema": version} if version else {},
                                   categoria={"vigente": categoria, "origen": None, "decidida_por": None, "decidida_en": None},
                                   documentos=docs, firmas=fi))


def auto():
    return origen("declarado", "Datos del proyecto")


def manual(por):
    return origen("editado", None, por, 1.0)


def guardada_con(version=None, categoria=None, estado=None, procesos=None, roles=None):
    g = esquema.ficha_vacia()
    if version:
        g["areas"]["identificacion"]["version_sistema"] = {"valor": version[0], "origen": version[1]}
    if categoria:
        g["areas"]["identificacion"]["categoria_gamp"] = {"valor": categoria[0], "origen": categoria[1]}
    if estado:
        g["areas"]["mantenimiento"]["estado_validado"] = {"valor": estado, "origen": origen("editado", None, "adm_a", 1.0)}
    g["listas"]["procesos"] = procesos or []
    g["listas"]["roles_usuarios"] = roles or []
    return g


def fila_manual(datos):
    return {"id": "r0000aaaa", "datos": datos, "origen": manual("adm_a")}


def test_propuesta_basica_desde_el_proyecto():
    p = armar_propuesta(entrada(proyecto={"name": "Proyecto Aurora", "system_name": "LIMS Aurora", "cliente": "Laboratorio Ejemplo S.A.", "code": "LAB-SIS-014", "system_type": "LIMS"},
                                system_info={"versionSistema": "4.2.1", "tipoSistema": "Cloud", "proveedor": "Aurora Software S.R.L."}))
    a = p["ficha"]["areas"]
    assert a["identificacion"]["nombre_sistema"]["valor"] == "LIMS Aurora"
    assert a["identificacion"]["codigo_sistema"]["valor"] == "LAB-SIS-014"
    assert a["identificacion"]["cliente"]["valor"] == "Laboratorio Ejemplo S.A."
    assert a["identificacion"]["funcion_gxp"]["valor"] == "LIMS"
    assert a["identificacion"]["version_sistema"]["valor"] == "4.2.1"
    assert a["instalacion"]["alojamiento"]["valor"] == "nube_proveedor"
    assert a["proveedor"]["razon_social"]["valor"] == "Aurora Software S.R.L."
    assert a["identificacion"]["version_sistema"]["origen"] == {"tipo": "declarado", "ref": "Datos del proyecto", "por": None, "en": None}
    assert a["instalacion"]["planta"] == {"valor": None, "origen": {"tipo": "pendiente", "ref": None, "por": None, "en": None}}
    assert all(d["origen"]["por"] is None for ar in a.values() for d in ar.values())


def test_nombre_cae_en_system_name_y_luego_en_name():
    assert armar_propuesta(entrada(proyecto={"name": "P", "system_name": "S"}))["ficha"]["areas"]["identificacion"]["nombre_sistema"]["valor"] == "S"
    assert armar_propuesta(entrada(proyecto={"name": "P", "system_name": " "}))["ficha"]["areas"]["identificacion"]["nombre_sistema"]["valor"] == "P"
    assert armar_propuesta(entrada(proyecto={"name": "P"}, system_info={"nombreSistema": "N"}))["ficha"]["areas"]["identificacion"]["nombre_sistema"]["valor"] == "N"


@pytest.mark.parametrize("tipo,esperado", [("On-premise", "local"), ("Cloud", "nube_proveedor"), ("Hybrid", "hibrido"), ("Standalone", "otro")])
def test_alojamiento(tipo, esperado):
    assert armar_propuesta(entrada(system_info={"tipoSistema": tipo}))["ficha"]["areas"]["instalacion"]["alojamiento"]["valor"] == esperado


def test_systeminfo_con_forma_rara_no_rompe():
    for raro in (None, [], "x", {"versionSistema": 5}, {"versionSistema": ["4"]}, {"tipoSistema": "Otro raro"}):
        p = armar_propuesta(entrada(system_info=raro))
        assert p["ficha"]["areas"]["identificacion"]["version_sistema"]["valor"] is None
        assert p["ficha"]["areas"]["instalacion"]["alojamiento"]["valor"] is None


def test_entrada_con_basura_no_rompe():
    p = armar_propuesta({"proyecto": "x", "documentos": [None, 5, {"doc_type": 3}], "firmantes": "z", "pruebas": [None, "a"], "firmas": []})
    assert p["documentos"] == [] and p["resumen_pruebas"]["total"] == 0 and "sin_firmas" in p["avisos"]


def test_categoria_viene_de_categoria_vigente_con_quien_y_cuando():
    p = armar_propuesta(entrada(categoria={"vigente": "GAMP 4", "origen": "manual_panel", "decidida_por": "adm_a", "decidida_en": "2025-11-14T10:00:00+00:00"}))
    d = p["ficha"]["areas"]["identificacion"]["categoria_gamp"]
    assert d["valor"] == "GAMP 4" and d["origen"]["tipo"] == "editado" and d["origen"]["por"] is None
    assert d["origen"]["ref"] == "Decidida por adm_a el 2025-11-14"
    sin = armar_propuesta(entrada(categoria={"vigente": "GAMP 5", "origen": None, "decidida_por": None, "decidida_en": None}))
    assert sin["ficha"]["areas"]["identificacion"]["categoria_gamp"]["origen"]["tipo"] == "declarado"


def test_criticidad_y_roles_solo_de_documentos_aprobados():
    hlra, urs = leer_fixture("hlra-drp-sis-001.json"), leer_fixture("urs-drp-sis-001.json")
    docs = [doc("HLRA", "HLRA-X", hlra), doc("URS", "URS-X", urs)]
    ok = armar_propuesta(entrada(documentos=docs, firmas=firmas(HLRA="aprobado", URS="aprobado")))
    crit = ok["ficha"]["areas"]["identificacion"]["criticidad_gxp"]
    assert crit["valor"] == "baja" and crit["origen"]["tipo"] == "documento" and crit["origen"]["por"] is None
    assert [f["datos"]["rol"] for f in ok["ficha"]["listas"]["roles_usuarios"]] == ["Usuario Final", "Auditor QA", "Administrador", "Gerente"]
    assert ok["ficha"]["listas"]["roles_usuarios"][0]["origen"]["ref"].startswith("URS") and "usuarios del sistema" in ok["ficha"]["listas"]["roles_usuarios"][0]["origen"]["ref"]
    en_revision = armar_propuesta(entrada(documentos=docs, firmas=firmas(HLRA="en_revision", URS="en_aprobacion")))
    assert en_revision["ficha"]["areas"]["identificacion"]["criticidad_gxp"]["valor"] is None
    assert en_revision["ficha"]["listas"]["roles_usuarios"] == []
    sin_firmas = armar_propuesta(entrada(documentos=docs, firmas={"disponible": False, "documentos": {}}))
    assert sin_firmas["ficha"]["areas"]["identificacion"]["criticidad_gxp"]["valor"] is None and "sin_firmas" in sin_firmas["avisos"]


def test_ref_de_criticidad_se_completa_con_el_codigo_de_la_base():
    sin_codigo = '{"secciones": [{"tipo": "box-resultado-rai", "nivel": "ALTO"}]}'
    p = armar_propuesta(entrada(documentos=[doc("HLRA", "HLRA-LAB-007", sin_codigo)], firmas=firmas(HLRA="aprobado")))
    assert p["ficha"]["areas"]["identificacion"]["criticidad_gxp"]["origen"]["ref"] == "HLRA-LAB-007, resultado de criticidad"
    p = armar_propuesta(entrada(documentos=[doc("HLRA", "LAB-007", sin_codigo)], firmas=firmas(HLRA="aprobado")))
    assert p["ficha"]["areas"]["identificacion"]["criticidad_gxp"]["origen"]["ref"] == "HLRA LAB-007, resultado de criticidad"
    p = armar_propuesta(entrada(documentos=[doc("HLRA", None, sin_codigo)], firmas=firmas(HLRA="aprobado")))
    assert p["ficha"]["areas"]["identificacion"]["criticidad_gxp"]["origen"]["ref"] == "HLRA, resultado de criticidad"


def test_dos_documentos_del_mismo_tipo_no_se_proponen():
    sin_codigo = '{"secciones": [{"tipo": "box-resultado-rai", "nivel": "ALTO"}]}'
    p = armar_propuesta(entrada(documentos=[doc("HLRA", "A", sin_codigo), doc("HLRA", "B", sin_codigo)], firmas=firmas(HLRA="aprobado")))
    assert p["ficha"]["areas"]["identificacion"]["criticidad_gxp"]["valor"] is None


def test_documento_aprobado_con_json_roto_deja_pendiente_sin_error():
    p = armar_propuesta(entrada(documentos=[doc("HLRA", "H", "{roto"), doc("URS", "U", "[1]")], firmas=firmas(HLRA="aprobado", URS="aprobado")))
    assert p["ficha"]["areas"]["identificacion"]["criticidad_gxp"]["valor"] is None and p["ficha"]["listas"]["roles_usuarios"] == []


def test_ids_de_filas_automaticas_son_estables():
    urs = leer_fixture("urs-drp-sis-001.json")
    e = entrada(documentos=[doc("URS", "URS-X", urs)], firmas=firmas(URS="aprobado"))
    a = [f["id"] for f in armar_propuesta(e)["ficha"]["listas"]["roles_usuarios"]]
    b = [f["id"] for f in armar_propuesta(copy.deepcopy(e))["ficha"]["listas"]["roles_usuarios"]]
    assert a == b and len(set(a)) == 4 and all(len(i) == 9 and i[0] == "r" for i in a)


def test_tabla_de_documentos_con_firmantes_y_estado():
    p = armar_propuesta(entrada(documentos=[doc("URS", "URS-LAB-001", None, title="Requisitos de usuario", version=2), doc("VP", "VP-1", None)],
                                firmas=firmas(sealed_at="2026-12-02T15:04:05+00:00", URS="aprobado"),
                                firmantes=[{"doc_type": "URS", "display_name": "M. Ríos", "role_label": "Redactor", "phase": "approval"},
                                           {"doc_type": "VP", "display_name": "Otra persona", "role_label": None, "phase": None}]))
    fila = p["documentos"][0]
    assert fila["codigo"] == "URS-LAB-001" and fila["tipo"] == "URS" and fila["titulo"] == "Requisitos de usuario" and fila["version"] == 2
    assert fila["estado_firma"] == "aprobado" and fila["fecha_sellado"].startswith("2026-12-02")
    assert fila["firmantes"] == [{"nombre": "M. Ríos", "rol": "Redactor", "fase": "approval"}]
    assert p["documentos"][1]["estado_firma"] == "sin_dato" and p["documentos"][1]["fecha_sellado"] is None and p["documentos"][1]["firmantes"] == [
        {"nombre": "Otra persona", "rol": None, "fase": None}]


def test_estado_propuesto_vigente_solo_con_un_vsr_aprobado():
    uno = armar_propuesta(entrada(documentos=[doc("VSR", "VSR-1", None)], firmas=firmas(sealed_at="2026-03-14T00:00:00+00:00", VSR="aprobado")))
    assert uno["estado_propuesto"] == {"valor": "vigente", "ref": "VSR sellado en Firmas el 2026-03-14T00:00:00+00:00"}
    assert uno["ficha"]["areas"]["mantenimiento"]["estado_validado"]["valor"] == "en_validacion"
    dos = armar_propuesta(entrada(documentos=[doc("VSR", "VSR-1", None), doc("VSR", "VSR-2", None)], firmas=firmas(VSR="aprobado")))
    assert dos["estado_propuesto"] is None and "varios_vsr" in dos["avisos"]
    assert armar_propuesta(entrada(documentos=[doc("VSR", "V", None)], firmas=firmas(VSR="en_aprobacion")))["estado_propuesto"] is None


def test_la_propuesta_siempre_es_en_validacion():
    for e in (entrada(), entrada(documentos=[doc("URS", "U", None)], firmas=firmas(URS="aprobado"))):
        d = armar_propuesta(e)["ficha"]["areas"]["mantenimiento"]["estado_validado"]
        assert d["valor"] == "en_validacion" and d["origen"]["tipo"] == "documento" and d["origen"]["ref"] == "Estado del ciclo"


def test_resumen_de_pruebas():
    r = armar_propuesta(entrada(pruebas=[{"status": "PASS", "finalized": 1}, {"status": "NO PASA", "finalized": 0}, {"status": "PASA CON OBSERVACIONES", "finalized": 1},
                                         {"status": "", "finalized": 0}, {"status": None, "finalized": None}, {"status": "raro", "finalized": 0}]))["resumen_pruebas"]
    assert r == {"total": 6, "ejecutadas": 4, "pasan": 1, "no_pasan": 1, "con_observaciones": 1, "finalizadas": 2}


# Paridad con resultadoLegible de ui/screens/resumen.js (tabla fija de los mismos casos).
@pytest.mark.parametrize("status,grupo", [
    ("PASS", "pasan"), ("pasa", "pasan"), (" Pass ", "pasan"), ("FAIL", "no_pasan"), ("NO PASA", "no_pasan"), ("nok", "no_pasan"),
    ("OBS", "con_observaciones"), ("PASS_OBS", "con_observaciones"), ("Pasa con observaciones", "con_observaciones"),
    ("N/A", None), ("NA", None), ("NO APLICA", None), ("cualquier cosa", None)])
def test_clasificacion_de_resultados_igual_que_la_pantalla(status, grupo):
    r = armar_propuesta(entrada(pruebas=[{"status": status, "finalized": 0}]))["resumen_pruebas"]
    esperado = {"total": 1, "ejecutadas": 1, "pasan": 0, "no_pasan": 0, "con_observaciones": 0, "finalizadas": 0}
    if grupo:
        esperado[grupo] = 1
    assert r == esperado


def test_finalizadas_solo_con_uno_o_verdadero():
    r = armar_propuesta(entrada(pruebas=[{"status": "PASS", "finalized": True}, {"status": "PASS", "finalized": 2}, {"status": "PASS", "finalized": "1"}]))["resumen_pruebas"]
    assert r["finalizadas"] == 1


# --- fusion ---
def test_sin_guardada_la_efectiva_es_la_propuesta():
    p = propuesta_con(version="4.2.1")
    f = fusionar(None, p["ficha"], vsr_sellado=None)
    assert f["es_propuesta"] is True and f["efectiva"] == p["ficha"] and f["conflictos"] == []
    f["efectiva"]["areas"]["identificacion"]["version_sistema"]["valor"] = "x"
    assert p["ficha"]["areas"]["identificacion"]["version_sistema"]["valor"] == "4.2.1"


def test_dato_automatico_se_actualiza_solo():
    f = fusionar(guardada_con(version=("4.2.0", auto())), propuesta_con(version="4.2.1")["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"]["valor"] == "4.2.1"
    assert f["conflictos"] == [] and f["es_propuesta"] is False


def test_dato_pendiente_guardado_toma_lo_propuesto():
    f = fusionar(guardada_con(), propuesta_con(version="4.2.1")["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"]["valor"] == "4.2.1" and f["conflictos"] == []


def test_edicion_manual_no_se_pisa_y_genera_conflicto():
    f = fusionar(guardada_con(version=("4.2.0", manual("adm_a"))), propuesta_con(version="4.2.1")["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"]["valor"] == "4.2.0"
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"]["origen"]["por"] == "adm_a"
    assert len(f["conflictos"]) == 1
    c = f["conflictos"][0]
    assert c["clave"] == "identificacion.version_sistema" and c["guardado"] == "4.2.0" and c["propuesto"] == "4.2.1"
    assert c["origen_propuesto"] == {"tipo": "declarado", "ref": "Datos del proyecto", "por": None, "en": None}


def test_misma_propuesta_que_lo_editado_no_es_conflicto():
    assert fusionar(guardada_con(version=("4.2.1", manual("adm_a"))), propuesta_con(version="4.2.1")["ficha"], vsr_sellado=None)["conflictos"] == []


def test_propuesta_pendiente_nunca_borra_lo_editado():
    f = fusionar(guardada_con(version=("4.2.0", manual("adm_a"))), propuesta_con(version=None)["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"]["valor"] == "4.2.0" and f["conflictos"] == []


def test_dato_vaciado_a_mano_tambien_es_manual():
    f = fusionar(guardada_con(version=(None, manual("adm_a"))), propuesta_con(version="4.2.1")["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"]["valor"] is None and len(f["conflictos"]) == 1


def test_descarte_oculta_el_conflicto_hasta_que_la_propuesta_cambie():
    g = guardada_con(version=("4.2.0", manual("adm_a")))
    g["descartes"]["identificacion.version_sistema"] = huella_valor("4.2.1")
    assert fusionar(g, propuesta_con(version="4.2.1")["ficha"], vsr_sellado=None)["conflictos"] == []
    assert len(fusionar(g, propuesta_con(version="4.3.0")["ficha"], vsr_sellado=None)["conflictos"]) == 1
    assert fusionar(g, propuesta_con(version="4.2.1")["ficha"], vsr_sellado=None)["efectiva"]["descartes"] == g["descartes"]


def test_categoria_es_de_solo_lectura_y_siempre_la_vigente():
    f = fusionar(guardada_con(categoria=("GAMP 3", manual("adm_a"))), propuesta_con(categoria="GAMP 4")["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["categoria_gamp"]["valor"] == "GAMP 4" and f["conflictos"] == []


def fila_auto(rol, ref="URS-T, usuarios del sistema"):
    return {"id": "ra" + rol[:6], "datos": {"rol": rol, "cantidad": None}, "origen": origen("documento", ref, None, None)}


def roles_de(f):
    return [x["datos"]["rol"] for x in f["efectiva"]["listas"]["roles_usuarios"]]


def tipos_de(f):
    return [x["origen"]["tipo"] for x in f["efectiva"]["listas"]["roles_usuarios"]]


def prop_roles(*roles):
    return propuesta_con(roles=list(roles))["ficha"]


def test_otras_listas_manuales_se_conservan():
    g = guardada_con(procesos=[fila_manual({"nombre": "Liberación"})])
    f = fusionar(g, prop_roles("Analista"), vsr_sellado=False)
    assert [x["datos"]["nombre"] for x in f["efectiva"]["listas"]["procesos"]] == ["Liberación"]


def test_lista_tocada_con_nombre_nuevo_en_la_propuesta_es_conflicto():
    g = guardada_con(roles=[fila_manual({"rol": "Supervisor", "cantidad": 8})])
    f = fusionar(g, prop_roles("Analista", "Administrador"), vsr_sellado=False)
    assert roles_de(f) == ["Supervisor"]
    assert [c["clave"] for c in f["conflictos"]] == ["lista:roles_usuarios"]
    assert [d["rol"] for d in f["conflictos"][0]["propuesto"]] == ["Analista", "Administrador"]
    assert f["conflictos"][0]["guardado"] == [{"rol": "Supervisor", "cantidad": 8}]


def test_roles_con_los_mismos_nombres_no_son_conflicto():
    g = guardada_con(roles=[fila_manual({"rol": "analista", "cantidad": 3}), fila_manual({"rol": "Administrador", "cantidad": None})])
    f = fusionar(g, prop_roles("Analista", "Administrador"), vsr_sellado=False)
    assert f["conflictos"] == [] and [x["datos"]["cantidad"] for x in f["efectiva"]["listas"]["roles_usuarios"]] == [3, None]


def test_L3_propuesta_que_ya_esta_contenida_no_es_conflicto():
    g = guardada_con(roles=[fila_auto("A"), fila_auto("B"), fila_manual({"rol": "Supervisor", "cantidad": 1})])
    f = fusionar(g, prop_roles("A", "B"), vsr_sellado=False)
    assert f["conflictos"] == [] and roles_de(f) == ["A", "B", "Supervisor"] and tipos_de(f) == ["documento", "documento", "editado"]


def test_L4_conflicto_descartado_no_reaparece_hasta_que_la_propuesta_cambie():
    from ficha.propuesta import huella_lista
    g = guardada_con(roles=[fila_manual({"rol": "Supervisor", "cantidad": 8})])
    p = prop_roles("Analista")
    assert len(fusionar(g, p, vsr_sellado=False)["conflictos"]) == 1
    g["descartes"]["lista:roles_usuarios"] = huella_lista("roles_usuarios", p["listas"]["roles_usuarios"])
    assert fusionar(g, p, vsr_sellado=False)["conflictos"] == []
    assert len(fusionar(g, prop_roles("Analista", "Otro"), vsr_sellado=False)["conflictos"]) == 1


def test_L1_fila_quitada_a_mano_no_vuelve():
    from ficha.propuesta import huella_lista
    p = prop_roles("A", "B")
    g = guardada_con(roles=[fila_auto("A")])
    g["descartes"]["lista:roles_usuarios"] = huella_lista("roles_usuarios", p["listas"]["roles_usuarios"])
    f = fusionar(g, p, vsr_sellado=False)
    assert roles_de(f) == ["A"] and f["conflictos"] == []
    g = guardada_con(roles=[])
    g["descartes"]["lista:roles_usuarios"] = huella_lista("roles_usuarios", p["listas"]["roles_usuarios"])
    f = fusionar(g, p, vsr_sellado=False)
    assert roles_de(f) == [] and f["conflictos"] == []


def test_L2_fila_automatica_que_la_propuesta_ya_no_trae_queda_pendiente():
    g = guardada_con(roles=[fila_auto("A"), fila_manual({"rol": "C", "cantidad": 1})])
    f = fusionar(g, propuesta_con()["ficha"], vsr_sellado=False)
    assert roles_de(f) == ["A", "C"] and tipos_de(f) == ["pendiente", "editado"] and f["conflictos"] == []
    assert indicadores(f["efectiva"])["origen"]["con_fuente"] == 0


def test_L2_con_firmas_sin_dato_se_conserva_y_se_avisa():
    g = guardada_con(roles=[fila_auto("A"), fila_manual({"rol": "C", "cantidad": 1})])
    f = fusionar(g, propuesta_con()["ficha"], vsr_sellado=None)
    assert tipos_de(f) == ["documento", "editado"] and f["avisos"] == ["sin_firmas"]


def test_L5_lista_no_tocada_se_reemplaza_por_la_propuesta_conocida_tambien_vacia():
    g = guardada_con(roles=[fila_auto("Viejo")])
    assert roles_de(fusionar(g, prop_roles("Analista"), vsr_sellado=False)) == ["Analista"]
    f = fusionar(g, propuesta_con()["ficha"], vsr_sellado=False)
    assert roles_de(f) == [] and f["conflictos"] == []
    assert roles_de(fusionar(guardada_con(roles=[]), prop_roles("Analista"), vsr_sellado=None)) == ["Analista"]


def test_lista_no_tocada_con_firmas_sin_dato_se_conserva():
    f = fusionar(guardada_con(roles=[fila_auto("Viejo")]), propuesta_con()["ficha"], vsr_sellado=None)
    assert roles_de(f) == ["Viejo"] and f["avisos"] == ["sin_firmas"]


def test_avisos_no_se_repiten():
    from ficha.propuesta import unir_avisos
    assert unir_avisos(["sin_firmas", "varios_vsr"], ["sin_firmas"], []) == ["sin_firmas", "varios_vsr"]
    g = guardada_con(estado="vigente", roles=[fila_auto("A")])
    assert fusionar(g, propuesta_con()["ficha"], vsr_sellado=None)["avisos"] == ["sin_firmas"]


def test_varios_hlra_y_varios_urs():
    h = '{"secciones": [{"tipo": "box-resultado-rai", "nivel": "ALTO"}]}'
    p = armar_propuesta(entrada(documentos=[doc("HLRA", "A", h), doc("HLRA", "B", h), doc("URS", "U1", None), doc("URS", "U2", None)],
                                firmas=firmas(HLRA="aprobado", URS="aprobado")))
    assert "varios_hlra" in p["avisos"] and "varios_urs" in p["avisos"]
    assert armar_propuesta(entrada(documentos=[doc("HLRA", "A", h)], firmas=firmas(HLRA="aprobado")))["avisos"] == []


def test_escalar_vaciado_a_mano_con_por_se_conserva():
    vaciado = {"valor": None, "origen": origen("editado", None, "adm_a", 1.0)}
    g = guardada_con()
    g["areas"]["identificacion"]["version_sistema"] = vaciado
    f = fusionar(g, propuesta_con(version=None)["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"] == vaciado and f["conflictos"] == []


def test_guardada_con_forma_rara_no_rompe():
    f = fusionar({"areas": "x", "listas": [], "descartes": 5}, propuesta_con(version="1")["ficha"], vsr_sellado=None)
    assert f["efectiva"]["areas"]["identificacion"]["version_sistema"]["valor"] == "1" and f["conflictos"] == []


# --- estado ---
@pytest.mark.parametrize("guardado,vsr,esperado,aviso", [
    ("vigente", True, "vigente", None), ("vigente", None, "vigente", "sin_firmas"),
    ("vigente", False, "en_validacion", "vsr_ya_no_sellado"), ("en_validacion", True, "en_validacion", None),
    ("vencido", True, "en_validacion", None), ("suspendido", None, "en_validacion", None), (None, None, "en_validacion", None)])
def test_regla_del_estado(guardado, vsr, esperado, aviso):
    f = fusionar(guardada_con(estado=guardado), propuesta_con()["ficha"], vsr_sellado=vsr)
    assert f["efectiva"]["areas"]["mantenimiento"]["estado_validado"]["valor"] == esperado
    assert f["avisos"] == ([aviso] if aviso else [])


def test_vigente_confirmado_conserva_quien_lo_confirmo_y_al_perder_el_vsr_vuelve_al_origen_automatico():
    f = fusionar(guardada_con(estado="vigente"), propuesta_con()["ficha"], vsr_sellado=True)
    assert f["efectiva"]["areas"]["mantenimiento"]["estado_validado"]["origen"]["por"] == "adm_a"
    f = fusionar(guardada_con(estado="vigente"), propuesta_con()["ficha"], vsr_sellado=False)
    assert f["efectiva"]["areas"]["mantenimiento"]["estado_validado"]["origen"]["por"] is None


# --- indicadores ---
def test_indicador_de_origen_comprobado():
    ef = esquema.ficha_vacia()
    ef["areas"]["instalacion"]["planta"] = {"valor": "Pilar", "origen": origen("declarado", "Cliente", "adm_a", 1.0)}
    ef["areas"]["instalacion"]["area"] = {"valor": "Control de Calidad", "origen": origen("editado", None, "adm_a", 1.0)}
    ef["areas"]["proveedor"]["soporte"] = {"valor": "8 h hábiles", "origen": origen("editado", "Contrato, cl. 6", "adm_a", 1.0)}
    ef["areas"]["identificacion"]["categoria_gamp"] = {"valor": "GAMP 4", "origen": origen("declarado", "Clasificación GAMP")}
    ef["areas"]["responsables"]["dueno_sistema"] = {"valor": None, "origen": origen("pendiente")}
    ef["areas"]["ia"]["detalle"] = {"valor": None, "origen": origen("documento", "X")}     # sin valor: no cuenta
    # 21 campos editables en el catalogo; solo planta cuenta (la categoria es de solo lectura, el editado no cuenta)
    o = indicadores(ef)["origen"]
    assert o == {"con_fuente": 1, "total": 21}
    ef["listas"]["roles_usuarios"] = [{"id": "r1", "datos": {"rol": "A", "cantidad": None}, "origen": origen("documento", "URS", None, None)},
                                      {"id": "r2", "datos": {"rol": "B", "cantidad": 2}, "origen": origen("editado", None, "adm_a", 1.0)},
                                      {"id": "r3", "datos": {"rol": None, "cantidad": None}, "origen": origen("documento", "URS", None, None)}]
    assert indicadores(ef)["origen"] == {"con_fuente": 2, "total": 24}
    assert indicadores(ef)["proxima_revision"] == {"valor": None, "origen": origen("pendiente")}


def test_indicadores_devuelven_los_datos_de_la_ficha():
    ef = esquema.ficha_vacia()
    ef["areas"]["identificacion"]["version_sistema"] = {"valor": "1.0", "origen": origen("declarado", "Datos del proyecto")}
    i = indicadores(ef)
    assert i["version_validada"]["valor"] == "1.0" and i["categoria_gamp"]["valor"] is None and i["criticidad_gxp"]["origen"]["tipo"] == "pendiente"
    assert indicadores({})["origen"] == {"con_fuente": 0, "total": 21}


def test_huella_de_propuesta_no_depende_de_la_hora():
    a = propuesta_con(version="1")["ficha"]
    b = copy.deepcopy(a)
    b["areas"]["identificacion"]["version_sistema"]["origen"]["en"] = 99.0
    assert huella_propuesta(a) == huella_propuesta(b) == huella_propuesta(propuesta_con(version="1")["ficha"])
    assert huella_propuesta(a) != huella_propuesta(propuesta_con(version="2")["ficha"])
    assert huella_propuesta(propuesta_con(roles=["A"])["ficha"]) != huella_propuesta(propuesta_con(roles=["B"])["ficha"])
