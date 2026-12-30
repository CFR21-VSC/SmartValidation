"""Redactor de URS, T4: armado del documento URS por codigo. Funcion pura; datos inventados."""
import copy
import importlib
import importlib.util
import json
import os
import re
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)                       # SMART_Validation
sys.path.insert(0, RAIZ)

from agentes import redactor_urs_documento as do, redactor_urs_modelo as mo  # noqa: E402


def _motor():
    """El motor de analisis cargado como lo hace server.py (paquete aparte), para leer el URS armado con el lector real."""
    nombre = "smart_motor_test_t4"
    if nombre in sys.modules:
        return sys.modules[nombre]
    paquete = os.path.join(os.path.dirname(RAIZ), "analytics-service", "app")
    spec = importlib.util.spec_from_file_location(nombre, os.path.join(paquete, "__init__.py"), submodule_search_locations=[paquete])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[nombre] = mod
    spec.loader.exec_module(mod)
    return mod


def it(ref, nombre, seccion="", pagina=37, decision="usa", motivo=None):
    return {"ref": ref, "clave": ref.split(":")[1], "tipo": "funciones", "modulo": "Muestras", "nombre": nombre, "detalle": "x",
            "citas": [], "seccion": seccion, "pagina": pagina, "decision": decision, "motivo": motivo}


PAQUETE = {
    "mapa": {"rev": 1, "pasos": [{"id": "P7", "orden": 1, "proceso": "Recibir", "quien": "Analista", "donde": "LIMS", "fuera_sistema": False,
                                  "dato": None, "dato_accion": None, "decision": None, "siguientes": [], "es_inicio": True,
                                  "es_fin": False, "funciones": []}]},
    "documentos": [
        {"documento_id": "a" * 32, "codigo": "MAN-LIMS-001", "sigla": "MAN", "titulo": "Manual de usuario LIMS Aurora", "version": "1.0",
         "levantamiento_id": "l" * 32, "declaraciones": {},
         "items": [it("d1:a", "Alta de muestras", seccion="4.2"), it("d1:b", "Baja de muestras", seccion=""),
                   it("d1:r", "Reportes mensuales", decision="no_usa", motivo="no se usa en el laboratorio"),
                   it("d1:t", "Tabla", seccion="Tabla 3")]},
        {"documento_id": "b" * 32, "codigo": "SOP-USO-LIMS-001", "sigla": "SOP-USO", "titulo": "Uso del sistema", "version": "2.0",
         "levantamiento_id": "m" * 32, "declaraciones": {}, "items": [it("d2:c", "Registro de accesos y de muestras", seccion="7.1", pagina=12)]}],
    "hlra": {"funciones": [{"ref": "H1", "funcion": "Control de acceso", "criticidad": "CRITICO"},
                           {"ref": "H2", "funcion": "Registro de muestras", "criticidad": "ALTO"},
                           {"ref": "H3", "funcion": "Reportes", "criticidad": None}],
             "gaps": [{"id": "GAP-002", "titulo": "Sin firma electrónica nativa", "severidad": "MAYOR", "norma": "Norma ejemplo Punto 14", "seccion": 13}]},
    "vp": {"limitaciones": ["El respaldo corre fuera del sistema."]},
    "ficha": {"roles_usuarios": [{"rol": "Analista", "cantidad": 4}], "interfaces": [{"nombre": "Equipo HPLC", "sentido": "entrada"}],
              "integridad": {"registros_electronicos": "no", "firma_electronica": "no"}},      # el control de integridad se prueba aparte
    "gamp": "4", "sin_decidir": 0}
META = {"codigo": "URS-LIMS-001", "version": "1.0", "fecha": "Diciembre 2026", "autor": "Persona Ejemplo", "proceso_owner": "Dueño Ejemplo",
        "package": {"systemName": "LIMS Aurora", "client": "Laboratorio Ejemplo"}}


def inv(urs="URS-001", nf="URS-NF-001", existing=()):
    return {"URS": {"nextId": urs, "existing": [e for e in existing if not e.startswith("URS-NF")]},
            "URS-NF": {"nextId": nf, "existing": [e for e in existing if e.startswith("URS-NF")]}}


def rq(rid, texto="registrar cada alta de muestra", grupo="Muestras", clase="funcional", origenes=None, tipo="M", crit="ALTO",
       tema="ninguno", fuera=False, nota=""):
    return {"req_id": rid, "clase": clase, "grupo": grupo, "texto": texto, "origenes": origenes or [{"tipo": "manual", "ref": "d1:a"}],
            "tipo": tipo, "criticidad": crit, "tema": tema, "nota_ref": nota, "fuera_alcance": fuera}


def nf(rid, texto="registrar cada acción en un historial de auditoría", tema="auditoria", **kw):
    return rq(rid, texto=texto, grupo="Requisitos no funcionales", clase="no_funcional", tema=tema,
              origenes=[{"tipo": "manual", "ref": "d2:c"}], **kw)


REQS_5 = [rq("r1"), rq("r2", "dar de baja una muestra con su motivo", origenes=[{"tipo": "manual", "ref": "d1:b"}]),
          rq("r3", "registrar cada acceso al sistema", grupo="Accesos", origenes=[{"tipo": "manual", "ref": "d2:c"}]),
          rq("r4", "permitir consultar una muestra por su código", crit="MEDIO", tipo="D"), nf("r5")]


def secciones(doc, titulo):
    return [s for s in doc["secciones"] if isinstance(s, dict) and do._norm(s.get("titulo")) == do._norm(titulo)]


def filas_de_datos(doc, titulo):
    return [f for f in secciones(doc, titulo)[0]["filas"] if isinstance(f, list)]


def ids_de(doc, titulo):
    return [do._txt(f[0]) for f in filas_de_datos(doc, titulo)]


def tabla_fuera(doc):
    return next(s for s in doc["secciones"] if isinstance(s, dict) and s.get("alcanceRequisitos") == "fuera-del-alcance")


def texto_de(doc, titulo):
    return json.dumps(secciones(doc, titulo)[0], ensure_ascii=False)


def armar(reqs, base=None, inventario=None):
    return do.armar(reqs, PAQUETE, inventario=inventario or inv(), base=base, meta=META)


def base_con_7_y_una_fuera():
    reqs = [rq(f"b{n}", f"registrar la operación número {n} de muestras", grupo="Muestras") for n in range(1, 4)]
    reqs += [rq(f"c{n}", f"controlar el acceso de tipo {n} al sistema", grupo="Accesos", origenes=[{"tipo": "manual", "ref": "d2:c"}])
             for n in range(1, 5)]
    reqs.append(rq("f1", "exportar los reportes mensuales al formato definido", grupo="Reportes", fuera=True))
    return armar(reqs)["documento"]


def test_agregar_conserva_ids_y_no_toca_fuera_de_alcance():
    base = base_con_7_y_una_fuera()
    assert ids_de(base, do.TITULO_FUNCIONALES) == [f"URS-00{n}" for n in range(1, 8)]
    assert [do._txt(f[0]) for f in tabla_fuera(base)["filas"]] == ["URS-008"]
    antes = copy.deepcopy(base)
    out = armar([rq("r1", "registrar cada alta de muestra en el sistema", grupo="Muestras"),
                 rq("r2", "controlar el acceso por rol de usuario", grupo="Accesos", origenes=[{"tipo": "manual", "ref": "d2:c"}]),
                 rq("r3", "exportar los reportes semanales", grupo="Reportes", fuera=True)], base=base, inventario=inv("URS-009"))
    assert out["ids"] == {"r1": "URS-009", "r2": "URS-010", "r3": "URS-011"}
    doc = out["documento"]
    previas = ids_de(antes, do.TITULO_FUNCIONALES)
    assert [i for i in ids_de(doc, do.TITULO_FUNCIONALES) if i in previas] == previas          # nada renumerado ni reordenado
    assert tabla_fuera(doc) == tabla_fuera(antes)                                               # la tabla marcada no se toca
    assert base == antes                                                                        # no muta la entrada
    # la fila nueva quedo al final de su grupo, no al final de la tabla
    filas = secciones(doc, do.TITULO_FUNCIONALES)[0]["filas"]
    pos = {do._txt(f[0]): k for k, f in enumerate(filas) if isinstance(f, list)}
    sub = [k for k, f in enumerate(filas) if isinstance(f, dict)]
    assert pos["URS-009"] < sub[1] < pos["URS-005"] and pos["URS-010"] == pos["URS-007"] + 1
    # el requisito agregado fuera de alcance va a una tabla marcada nueva, y el resumen cuenta todo
    marcadas = [s for s in doc["secciones"] if isinstance(s, dict) and s.get("alcanceRequisitos") == "fuera-del-alcance"]
    assert len(marcadas) == 2 and [do._txt(f[0]) for f in marcadas[1]["filas"]] == ["URS-011"]
    r = out["resumen"]
    assert r["functional"] == 9 and r["outOfScopeIds"] == ["URS-008", "URS-011"] and r["identified"] == 11 and doc["requirementsSummary"] == r


def test_numerar_desde_next_id_sin_saltos_ni_reutilizar_ocupados():
    reqs = [rq(f"r{n}") for n in range(1, 5)] + [nf("r5")]
    ids = do.numerar(reqs, {"URS": {"nextId": "URS-012"}, "URS-NF": {"nextId": "URS-NF-003"}}, ocupados={"URS-013"})
    assert sorted(ids.values()) == ["URS-012", "URS-014", "URS-015", "URS-016", "URS-NF-003"]
    assert ids["r5"] == "URS-NF-003"


def test_numerar_sigue_el_orden_de_los_grupos():
    reqs = [rq("a1", grupo="G1"), rq("b1", grupo="G2"), rq("a2", grupo="G1")]
    assert do.numerar(reqs, inv(), set()) == {"a1": "URS-001", "a2": "URS-002", "b1": "URS-003"}
    with pytest.raises(do.ErrorDocumento):
        do.numerar(reqs, {"URS": {"nextId": "RA-001"}, "URS-NF": {"nextId": "URS-NF-001"}}, set())


def test_fila_de_cinco_celdas_con_formato_del_skill():
    doc = armar([rq("r1", crit="CRITICO")])["documento"]
    fila = filas_de_datos(doc, do.TITULO_FUNCIONALES)[0]
    assert len(fila) == 5 and fila[0]["text"] == "URS-001" and fila[4] == {"text": "CRÍTICO", "bold": True, "alignment": "center", "color": "#C0392B"}
    assert fila[2] == "registrar cada alta de muestra" and fila[3]["text"] == "M" and fila[1]["italics"] is True
    d = armar([rq("r1", tipo="D", crit="MEDIO")])["documento"]
    f = filas_de_datos(d, do.TITULO_FUNCIONALES)[0]
    assert f[3]["color"] == "#717D8A" and f[4]["color"] == "#717D8A"
    assert armar([rq("r1", "Registrar cada alta de muestra")])["documento"] and \
        filas_de_datos(armar([rq("r1", "Registrar cada alta de muestra")])["documento"], do.TITULO_FUNCIONALES)[0][2].startswith("registrar")


def test_criticidad_manda_el_hlra_y_el_modelo_solo_si_el_hlra_calla():
    h = PAQUETE["hlra"]
    assert do.criticidad_sugerida({"hlra_ref": "H1", "criticidad_propuesta": "MEDIO"}, h) == ("CRITICO", "hlra")
    assert do.criticidad_sugerida({"hlra_ref": "", "criticidad_propuesta": "MEDIO"}, h) == ("MEDIO", "modelo")
    assert do.criticidad_sugerida({"hlra_ref": "H3", "criticidad_propuesta": "ALTO"}, h) == ("ALTO", "modelo")
    assert do.criticidad_sugerida({"hlra_ref": "H9", "criticidad_propuesta": "ALTO"}, h) == ("ALTO", "modelo")


def test_columna_fuente_con_y_sin_seccion_y_cita_normativa():
    P = PAQUETE
    assert do.columna_fuente([{"tipo": "manual", "ref": "d1:a"}], P) == "MAN §4.2 (pág. 37)"
    assert do.columna_fuente([{"tipo": "manual", "ref": "d1:b"}], P) == "MAN pág. 37"
    assert do.columna_fuente([{"tipo": "manual", "ref": "d1:t"}], P) == "MAN pág. 37"                      # «Tabla 3» no es una seccion
    assert do.columna_fuente([{"tipo": "mapa", "ref": "P7"}, {"tipo": "ficha", "ref": "roles_usuarios"}], P) == "Mapa P7 | Ficha: roles"
    assert do.columna_fuente([{"tipo": "manual", "ref": "d2:c"}], P, tema="auditoria") == "SOP-USO §7.1 (pág. 12) | ANMAT Pto.9"
    assert do.columna_fuente([{"tipo": "manual", "ref": "d1:a"}, {"tipo": "manual", "ref": "d1:a"}], P) == "MAN §4.2 (pág. 37)"
    with pytest.raises(do.ErrorDocumento):
        do.columna_fuente([{"tipo": "manual", "ref": "d1:nope"}], P)
    with pytest.raises(do.ErrorDocumento):
        do.columna_fuente([{"tipo": "mapa", "ref": "P99"}], P)


def test_tabla_tema_punto_apunta_a_puntos_que_existen_en_normas_confirmadas():
    normativa = do.normativa()
    assert do.norma_y_punto("ninguno") is None
    for tema in mo.TEMAS:
        if tema == "ninguno":
            continue
        norma, punto = do.norma_y_punto(tema)
        assert normativa.norma(norma)["estado"] == "confirmada" and normativa.punto_existe(norma, punto), tema
        assert norma in do.ETIQUETA_NORMA and do.grupo_de_tema(tema)
    assert set(do._temas()) == set(mo.TEMAS) - {"ninguno"}          # ni de mas ni de menos que el contrato del modelo
    with pytest.raises(do.ErrorDocumento):
        do.norma_y_punto("inventado")


def test_el_motor_lee_todas_las_filas_y_cuenta_los_excluidos():
    motor = _motor()
    lector, alcance = importlib.import_module(motor.__name__ + ".lector"), importlib.import_module(motor.__name__ + ".alcance")
    doc = armar(REQS_5 + [rq("r6", "exportar los reportes mensuales al formato definido", grupo="Reportes", fuera=True)])["documento"]
    r = do.resumen_de(doc)
    leidos = {x.canonico for x in lector.leer(doc, "urs").registros("requisitos")}
    assert leidos == set(r["functionalIds"]) | set(r["nonFunctionalIds"]) | set(r["outOfScopeIds"]) and len(leidos) == 6
    assert set(alcance.excluidos_de_urs(doc)) == set(r["outOfScopeIds"]) and len(r["outOfScopeIds"]) == 1


def test_resumen_suma_exacta_y_extras_coinciden():
    out = armar(REQS_5)
    r = out["resumen"]
    assert r["total"] == r["functional"] + r["nonFunctional"] == len(out["ids"]) == 5
    assert f'{r["total"]} requerimientos' in out["documento"]["document"]["extras"]["Total de requerimientos"]
    assert r["mandatory"] + r["desirable"] == r["total"] == r["critical"] + r["high"] + r["medium"]
    assert (r["mandatory"], r["desirable"], r["high"], r["medium"]) == (4, 1, 4, 1)
    assert r["identified"] == 5 and r["outOfScope"] == 0 and r["outOfScopeIds"] == []
    assert r["functionalIds"] == ["URS-001", "URS-002", "URS-003", "URS-004"]
    assert out["documento"]["requirementsSummary"] == r == do.resumen_de(out["documento"])


def test_exclusiones_desde_gaps_y_excluido_desde_no_usa():
    doc = armar(REQS_5)["documento"]
    assert "GAP-002" in texto_de(doc, "EXCLUSIONES EXPLÍCITAS") and "HLRA §13" in texto_de(doc, "EXCLUSIONES EXPLÍCITAS")
    alc = texto_de(doc, "ALCANCE")
    assert "Reportes mensuales" in alc and "no se usa en el laboratorio" in alc
    assert "Muestras" in alc and "Analista" in alc


def test_no_hay_ids_inventados_en_el_documento():
    out = armar(REQS_5)
    assert set(re.findall(r"URS(?:-NF)?-\d{3,4}", json.dumps(out["documento"], ensure_ascii=False))) <= set(out["ids"].values())


def test_no_funcionales_agrupados_por_tema_y_con_cita_normativa():
    doc = armar([nf("n1"), nf("n2", "cifrar la transmisión de los datos entre el cliente y el servidor", tema="cifrado_transmision"),
                 nf("n3", "mantener copias de respaldo del sistema", tema="respaldo_restauracion")])["documento"]
    filas = secciones(doc, do.TITULO_NO_FUNCIONALES)[0]["filas"]
    subs = [f["subheader"] for f in filas if isinstance(f, dict)]
    assert subs == ["8.1 Compliance regulatorio — Audit trail", "8.2 Seguridad y control de acceso", "8.3 Backup y recuperación"]
    datos = [f for f in filas if isinstance(f, list)]
    assert [f[0]["text"] for f in datos] == ["URS-NF-001", "URS-NF-002", "URS-NF-003"]
    assert datos[0][1]["text"].endswith("ANMAT Pto.9") and datos[1][1]["text"].endswith("ANMAT Pto.12") and datos[2][1]["text"].endswith("ANMAT Pto.7.2")


def test_funcionales_en_subheaders_numerados_por_grupo():
    filas = secciones(armar(REQS_5)["documento"], do.TITULO_FUNCIONALES)[0]["filas"]
    assert [f["subheader"] for f in filas if isinstance(f, dict)] == ["7.1 Muestras", "7.2 Accesos"]


def test_nota_de_gap_y_de_vp_se_agrega_como_nota_de_codigo():
    doc = armar([rq("r1", nota="GAP-002"), rq("r2", "registrar cada baja de muestra", nota="VP:1"), rq("r3", "consultar cada muestra", nota="GAP-777")])["documento"]
    textos = [f[2] for f in filas_de_datos(doc, do.TITULO_FUNCIONALES)]
    assert textos[0].endswith("(Ver HLRA §13 GAP-002.)") and "El respaldo corre fuera del sistema" in textos[1] and textos[2] == "consultar cada muestra"


def test_documento_nuevo_lleva_portada_control_de_cambios_y_marco():
    doc = armar(REQS_5)["documento"]
    d = doc["document"]
    assert doc["type"] == "URS" and d["code"] == "URS-LIMS-001" and d["status"] == "Borrador" and d["gampCategory"] == "GAMP 4"
    assert "ANMAT 4159/2023" in d["normativeFramework"] and d["extras"]["Documentos fuente"] == "MAN-LIMS-001 | SOP-USO-LIMS-001"
    assert doc["package"]["systemName"] == "LIMS Aurora" and doc["controlCambios"][0]["autor"] == "Persona Ejemplo"
    assert "mapa del proceso" in texto_de(doc, "PROPÓSITO")
    assert "Control de acceso" in json.dumps(doc["secciones"], ensure_ascii=False)


def test_fuera_de_alcance_va_a_tabla_marcada_con_su_id():
    doc = armar([rq("r1"), rq("r2", "exportar los reportes mensuales al formato definido", grupo="Reportes", fuera=True)])["documento"]
    t = tabla_fuera(doc)
    assert [do._txt(f[0]) for f in t["filas"]] == ["URS-002"] and ids_de(doc, do.TITULO_FUNCIONALES) == ["URS-001"]
    assert do.resumen_de(doc)["total"] == 1 and "fuera del alcance" in doc["document"]["extras"]["Total de requerimientos"]


def test_las_secciones_siguen_la_plantilla_del_editor():
    plantilla = json.load(open(os.path.join(RAIZ, "js", "validation-suite", "fixtures", "urs-template-vacio.json"), encoding="utf-8"))
    doc = armar(REQS_5)["documento"]
    por_titulo = {do._norm(s.get("titulo")): s for s in doc["secciones"] if s.get("titulo")}
    for s in plantilla["secciones"]:
        if s.get("titulo") and s.get("columnas"):
            mia = por_titulo[do._norm(s["titulo"])]
            assert mia["columnas"] == s["columnas"] and mia["widths"] == s["widths"], s["titulo"]
    assert [do._norm(s.get("titulo")) for s in doc["secciones"] if s.get("titulo")][:2] == [do._norm("PROPÓSITO"), do._norm("ALCANCE")]
    for s in doc["secciones"]:
        if s.get("widths") and s.get("tipo") == "tabla":
            assert sum(s["widths"]) == 455, s.get("titulo")
    assert doc["matrizAprobaciones"] == plantilla["matrizAprobaciones"] and doc["trazabilidad"] == plantilla["trazabilidad"]


def test_requisito_invalido_se_rechaza_sin_copiar_texto():
    malos = [{**rq("r1"), "tipo": "X"}, {**rq("r1"), "criticidad": "BAJO"}, {**rq("r1"), "tema": "auditoria"},
             {**rq("r1", clase="no_funcional"), "tema": "ninguno"}, {**rq("r1"), "texto": "  "}, {k: v for k, v in rq("r1").items() if k != "grupo"}]
    for m in malos:
        with pytest.raises(do.ErrorDocumento) as e:
            armar([m])
        assert "registrar" not in str(e.value)
    with pytest.raises(do.ErrorDocumento):
        armar([rq("r1"), rq("r1")])                                  # req_id repetido


def test_armar_no_muta_las_entradas():
    reqs, paq = copy.deepcopy(REQS_5), copy.deepcopy(PAQUETE)
    do.armar(reqs, paq, inventario=inv(), base=None, meta=META)
    assert reqs == REQS_5 and paq == PAQUETE


def test_base_sin_tablas_de_requisitos_las_crea_y_refresca_el_resumen():
    base = {"schemaVersion": "1.0", "type": "URS", "document": {"extras": {"Documentos fuente": "MAN-LIMS-001 v1.0"}}, "secciones": [
        {"tipo": "tabla", "titulo": "RESUMEN ESTADÍSTICO DE REQUERIMIENTOS", "columnas": ["Por tipo", "Por criticidad", "Por módulo"], "filas": []}]}
    out = armar([rq("r1"), nf("r2")], base=base)
    doc = out["documento"]
    assert ids_de(doc, do.TITULO_FUNCIONALES) == ["URS-001"] and ids_de(doc, do.TITULO_NO_FUNCIONALES) == ["URS-NF-001"]
    assert doc["document"]["extras"]["Documentos fuente"] == "MAN-LIMS-001 v1.0 | SOP-USO-LIMS-001"
    assert "TOTAL: 2 URS" in json.dumps(secciones(doc, do.TITULO_RESUMEN)[0], ensure_ascii=False)


def test_existentes_de_lee_ids_grupo_y_texto_sin_numeracion():
    from agentes import redactor_urs_documento as d
    doc = {"secciones": [
        {"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "columnas": [], "filas": [
            {"subheader": "7.1 Muestras"}, [{"text": "URS-001"}, "MAN pág. 3", "registrar cada muestra con su código", "M", "ALTO"],
            {"subheader": "7.2 Respaldo"}, [{"text": "URS-002"}, "MAN pág. 5", "copiar la base todos los días", "D", "MEDIO"]]},
        {"tipo": "tabla", "alcanceRequisitos": "fuera-del-alcance", "filas": [
            [{"text": "URS-010"}, "x", "algo fuera del alcance", "D", "MEDIO"]]},
        {"tipo": "texto", "texto": "no es una tabla"}]}
    assert d.existentes_de(doc) == [{"id": "URS-001", "grupo": "Muestras", "texto": "registrar cada muestra con su código"},
                                    {"id": "URS-002", "grupo": "Respaldo", "texto": "copiar la base todos los días"},
                                    {"id": "URS-010", "grupo": "", "texto": "algo fuera del alcance"}]
    assert d.existentes_de(None) == [] and d.existentes_de({}) == []


# ── Hallazgos de revision T1-T4 ──────────────────────────────────────────

def test_ids_no_funcionales_crecen_de_arriba_hacia_abajo_aunque_los_temas_se_intercalen():
    reqs = [nf("n1", "cifrar la transmisión entre el cliente y el servidor", tema="cifrado_transmision"),
            nf("n2", "registrar cada acción en un historial de auditoría", tema="auditoria"),
            nf("n3", "usar una conexión cifrada para todo el tráfico", tema="cifrado_transmision"),
            nf("n4", "conservar el historial de auditoría de cada usuario", tema="auditoria")]
    doc = armar(reqs)["documento"]
    ids = ids_de(doc, do.TITULO_NO_FUNCIONALES)
    assert ids == sorted(ids) == ["URS-NF-001", "URS-NF-002", "URS-NF-003", "URS-NF-004"]


def test_numerar_no_exige_next_id_de_una_clase_que_no_se_usa():
    assert do.numerar([rq("a")], {"URS": {"nextId": "URS-003"}}, set()) == {"a": "URS-003"}
    assert do.numerar([nf("b")], {"URS-NF": {"nextId": "URS-NF-002"}}, set()) == {"b": "URS-NF-002"}
    with pytest.raises(do.ErrorDocumento):
        do.numerar([nf("b")], {"URS": {"nextId": "URS-003"}}, set())


def test_la_nota_del_vp_no_duplica_el_punto_final():
    paq = copy.deepcopy(PAQUETE)
    paq["vp"]["limitaciones"] = ["El respaldo corre fuera del sistema."]
    out = do.armar([rq("r1", nota="VP:1")], paq, inventario=inv(), base=None, meta=META)
    texto = filas_de_datos(out["documento"], do.TITULO_FUNCIONALES)[0][2]
    assert texto.endswith("sistema.)") and ".." not in texto


def test_documentos_fuente_solo_los_que_originaron_un_requisito():
    doc = armar([rq("r1")])["documento"]                       # solo d1 (MAN)
    assert doc["document"]["extras"]["Documentos fuente"] == "MAN-LIMS-001"
    doc = armar([rq("r1"), rq("r2", origenes=[{"tipo": "mapa", "ref": "P7"}, {"tipo": "manual", "ref": "d2:c"}])])["documento"]
    assert doc["document"]["extras"]["Documentos fuente"] == "MAN-LIMS-001 | SOP-USO-LIMS-001"


def test_pagina_ausente_no_tira_el_armado():
    paq = copy.deepcopy(PAQUETE)
    paq["documentos"][0]["items"][0]["pagina"] = None
    out = do.armar([rq("r1")], paq, inventario=inv(), base=None, meta=META)
    fuente = filas_de_datos(out["documento"], do.TITULO_FUNCIONALES)[0][1]["text"]
    assert fuente == "MAN §4.2" and "None" not in fuente


def test_agregar_a_un_urs_con_otros_titulos_usa_sus_tablas_en_vez_de_crear_otras():
    base = {"schemaVersion": "1.0", "type": "URS", "document": {"extras": {}}, "secciones": [
        {"tipo": "tabla", "titulo": "7. Requisitos de usuario", "columnas": list(do._COLUMNAS_REQ), "filas": [
            {"subheader": "7.1 Muestras"}, [{"text": "URS-001"}, "MAN pág. 3", "registrar cada muestra con su código", "M", "ALTO"]]},
        {"tipo": "tabla", "titulo": "8. Requisitos de sistema", "columnas": list(do._COLUMNAS_REQ), "filas": [
            {"subheader": "8.1 Auditoría"}, [{"text": "URS-NF-001"}, "ANMAT Pto.9", "registrar cada acción en el historial", "M", "ALTO"]]},
        {"tipo": "tabla", "titulo": "Fuera", "alcanceRequisitos": "fuera-del-alcance", "columnas": [], "filas": [
            [{"text": "URS-009"}, "x", "algo fuera del alcance", "D", "MEDIO"]]}]}
    out = armar([rq("r1", "consultar cada muestra por su código"), nf("r2", "conservar el historial de cada usuario")], base=base,
                inventario=inv(urs="URS-002", nf="URS-NF-002", existing=["URS-001", "URS-009", "URS-NF-001"]))
    tablas = [s for s in out["documento"]["secciones"] if s.get("tipo") == "tabla" and not do._es_fuera(s) and s.get("filas")
              and any(isinstance(f, list) and do._RE_ID.fullmatch(do._txt(f[0])) for f in s["filas"])]
    assert [s["titulo"] for s in tablas] == ["7. Requisitos de usuario", "8. Requisitos de sistema"]
    assert [do._txt(f[0]) for f in tablas[0]["filas"] if isinstance(f, list)] == ["URS-001", "URS-002"]
    assert [do._txt(f[0]) for f in tablas[1]["filas"] if isinstance(f, list)] == ["URS-NF-001", "URS-NF-002"]


def test_los_errores_del_armado_no_copian_texto_de_los_requisitos():
    secreto = "texto-secreto-zeta"
    for malo in ({**rq("r1", f"registrar {secreto}"), "origenes": [{"tipo": "manual", "ref": "no:existe"}]},
                 {**rq("r1", f"registrar {secreto}", tema="auditoria")}, {**rq("r1", f"registrar {secreto}"), "tipo": "X"},
                 nf("r1", f"registrar {secreto}", tema="inventado")):
        with pytest.raises(do.ErrorDocumento) as e:
            armar([malo])
        assert secreto not in str(e.value) and secreto not in repr(e.value) and e.value.razon in str(e.value)


def test_el_documento_no_declara_asistencia_de_ia_ni_revision_humana():
    import inspect
    from agentes import redactor_urs_documento as _d
    fuente = inspect.getsource(_d).lower()
    for frase in ("asistencia de ia", "inteligencia artificial", "revisado y confirmado por una persona", "generado por ia"):
        assert frase not in fuente


def test_el_alcance_lista_todas_las_funciones_excluidas_sin_truncar():
    import copy
    p = copy.deepcopy(PAQUETE)
    p["documentos"][0]["items"] += [it(f"d1:x{n}", f"Función no usada {n}", decision="no_usa", motivo="no se usa") for n in range(60)]
    reqs = [rq("b1", "registrar la operación de muestras", grupo="Muestras")]
    doc = do.armar(reqs, p, inventario=inv(), base=None, meta=META)["documento"]
    sec = next(s for s in doc["secciones"] if s.get("tipo") == "lista-incluido-excluido")
    texto = " ".join(sec["excluido"])
    assert all(f"Función no usada {n}" in texto for n in range(60)) and "Otras" not in texto and "…" not in texto


# ── 2.3: la fuente de un requisito nacido de una carencia lo dice ──────────────────────────────────────────────
def test_la_columna_fuente_de_una_carencia_dice_que_surge_de_una_carencia_documentada():
    base = do.columna_fuente([{"tipo": "manual", "ref": "d1:a"}], PAQUETE)
    marcada = do.columna_fuente([{"tipo": "manual", "ref": "d1:a"}], PAQUETE, carencia=True)
    assert marcada == base + " | Surge de una carencia documentada"
    r = rq("r1", texto="registrar cada alta de muestra")
    r["carencia"] = True
    d = do.armar([r], PAQUETE, inventario=inv(), base=None, meta=META)["documento"]
    celdas = [str(c) for s in d["secciones"] for f in s.get("filas") or [] if isinstance(f, list) for c in f]
    assert any("Surge de una carencia documentada" in c for c in celdas)
    r2 = rq("r1", texto="registrar cada alta de muestra")
    d2 = do.armar([r2], PAQUETE, inventario=inv(), base=None, meta=META)["documento"]
    assert not any("carencia" in str(c) for s in d2["secciones"] for f in s.get("filas") or [] if isinstance(f, list) for c in f)
