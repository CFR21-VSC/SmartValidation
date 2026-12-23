"""Control `actor_sin_fuente`: un rol o area que el item nombra y que ninguna de las fuentes que cita nombra. Lista cerrada, palabra completa, sin
acentos ni mayusculas. Datos inventados; el hallazgo lleva solo codigo e id, y su salida es volver a editar o «Guardar igual»."""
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
import _frs_helper as fh  # noqa: E402
import test_redactor_frs_documento as tfd  # noqa: E402
import test_redactor_hlra_documento as th  # noqa: E402
import test_redactor_urs_documento as tu  # noqa: E402
from agentes import redactor_afirmaciones as af, redactor_base_autoverificar as av  # noqa: E402
from agentes import redactor_frs_autoverificar as fa, redactor_hlra_autoverificar as ha, redactor_urs_autoverificar as ua  # noqa: E402

COD = "actor_sin_fuente"


# ── la funcion que decide ────────────────────────────────────────────────────────────────────────────────────────
def test_actor_en_texto_y_en_fuente_no_da_hallazgo():
    assert af.actores_sin_fuente("El analista registra cada muestra", "El analista carga la muestra en el sistema.") == []


def test_actor_agregado_da_la_clave_cerrada_y_ningun_fragmento():
    r = af.actores_sin_fuente("El supervisor aprueba cada resultado", "Cada resultado se aprueba antes de liberarse.")
    assert r == ["supervisor"] and all(k in af.ACTORES for k in r)


@pytest.mark.parametrize("texto,fuente", [
    ("Los analistas registran la muestra", "Un analista registra la muestra"), ("La analista registra la muestra", "Los analistas registran la muestra"),
    ("Las supervisoras aprueban", "El supervisor aprueba"), ("Los administradores crean cuentas", "La administradora crea cuentas"),
    ("Los auditores consultan", "Un auditor consulta"), ("Los técnicos calibran", "El técnico calibra")])
def test_variante_de_genero_y_numero_no_da_hallazgo(texto, fuente):
    assert af.actores_sin_fuente(texto, fuente) == []


def test_variante_sin_fuente_si_da_hallazgo():
    assert af.actores_sin_fuente("Los analistas registran la muestra", "La muestra se registra.") == ["analista"]


def test_palabra_completa_y_sin_acentos():
    assert af.actores_sin_fuente("Registra el analisis de la muestra", "x") == []                  # «analisis» no es «analista»
    assert af.actores_sin_fuente("El ANALISTA registra", "x") == ["analista"]
    assert af.actores_sin_fuente("El técnico registra", "El tecnico lo hace") == []


def test_equivalencias_qa_y_qc():
    assert af.actores_sin_fuente("QA aprueba el informe", "Garantía de Calidad aprueba el informe") == []
    assert af.actores_sin_fuente("QA aprueba el informe", "Aseguramiento de la calidad aprueba el informe") == []
    assert af.actores_sin_fuente("Garantía de calidad aprueba el informe", "QA aprueba el informe") == []
    assert af.actores_sin_fuente("QC revisa el informe", "Control de calidad revisa el informe") == []
    assert af.actores_sin_fuente("Control de calidad revisa el informe", "QC revisa el informe") == []
    assert af.actores_sin_fuente("QA aprueba el informe", "Control de calidad aprueba el informe") == ["calidad_qa"]
    assert af.actores_sin_fuente("QC revisa el informe", "Garantía de calidad revisa") == ["calidad_qc"]


def test_deposito_es_almacen_y_sistemas_es_ti():
    assert af.actores_sin_fuente("El personal del depósito recibe la muestra", "El almacén recibe la muestra.") == []
    assert af.actores_sin_fuente("El área de sistemas mantiene el servidor", "El equipo de TI mantiene el servidor.") == []
    assert af.actores_sin_fuente("El área de TI mantiene el servidor", "Sistemas mantiene el servidor.") == []
    assert af.actores_sin_fuente("El personal del depósito recibe la muestra", "Se recibe la muestra.") == ["deposito"]


def test_responsable_suelto_no_cuenta_y_con_de_algo_si():
    assert af.actores_sin_fuente("El responsable aprueba el cambio", "Se aprueba el cambio.") == []
    assert af.actores_sin_fuente("Es responsable el sistema del registro", "x") == []
    assert af.actores_sin_fuente("El responsable de garantía de calidad aprueba el cambio", "Se aprueba el cambio.") == ["responsable", "calidad_qa"]
    assert af.actores_sin_fuente("El responsable del proceso aprueba el cambio", "El responsable firma el cambio.") == []


@pytest.mark.parametrize("texto", [
    "Los usuarios registran la muestra", "El usuario inicia sesión", "El sistema registra la muestra", "El personal registra la muestra",
    "Una persona carga la muestra", "La empresa define el criterio", "El mantenimiento del sistema es mensual", "Un entorno de producción aislado",
    "Los sistemas computarizados se validan", "Un verificador de integridad calcula el hash", "Informe técnico del equipo",
    "Una empresa farmacéutica contrata el servicio", "Las técnicas de muestreo se documentan"])
def test_lo_que_no_es_actor_no_da_hallazgo(texto):
    assert af.actores_sin_fuente(texto, "Fuente sin ningún rol.") == []


def test_actores_de_la_lista_cerrada_se_detectan():
    for texto, clave in [("El operador carga", "operador"), ("El operario carga", "operario"), ("El revisor revisa", "revisor"),
                         ("El aprobador firma", "aprobador"), ("El jefe de turno firma", "jefe"), ("El gerente firma", "gerente"),
                         ("La directora técnica firma", "direccion_tecnica"), ("El farmacéutico firma", "farmaceutico"),
                         ("El inspector firma", "inspector"), ("El verificador firma", "verificador"), ("El usuario clave firma", "usuario_clave"),
                         ("El área de producción firma", "produccion"), ("El área de mantenimiento firma", "mantenimiento"),
                         ("El departamento de ingeniería firma", "ingenieria"), ("Asuntos regulatorios firma", "asuntos_regulatorios"),
                         ("El personal de laboratorio firma", "laboratorio"), ("El proveedor firma", "proveedor"), ("QC firma", "calidad_qc")]:
        assert clave in af.actores_sin_fuente(texto, "Sin roles."), texto


def test_actores_declarados_solo_si_el_item_cita_la_ficha_o_el_mapa():
    pq = tu.PAQUETE
    assert "Analista" in af.actores_declarados([{"tipo": "ficha", "ref": "roles_usuarios"}], pq)
    assert "Analista" in af.actores_declarados([{"tipo": "mapa", "ref": "P7"}], pq)
    assert af.actores_declarados([{"tipo": "manual", "ref": "d1:a"}], pq) == ""
    assert af.actores_declarados(None, {}) == ""


@pytest.mark.parametrize("texto,fuente", [
    ("El aprobador firma el informe", "Quien aprueba el informe lo firma."), ("El aprobador firma el informe", "Los jefes aprueban el informe."),
    ("El aprobador firma el informe", "Informe aprobado por el jefe de area."), ("El aprobador firma el informe", "Requiere aprobacion de la jefatura."),
    ("El aprobador firma el informe", "La aprobacion por parte del jefe es obligatoria."),
    ("El revisor controla el informe", "El jefe revisa el informe."), ("El revisor controla el informe", "Los jefes revisan el informe."),
    ("El revisor controla el informe", "Pasa por revision por el jefe."),
    ("El verificador controla el lote", "El jefe verifica el lote."), ("El verificador controla el lote", "Los jefes verifican el lote."),
    ("El auditor controla el registro", "El jefe audita el registro."), ("El auditor controla el registro", "Los jefes auditan el registro.")])
def test_el_verbo_equivalente_en_la_fuente_habilita_al_actor(texto, fuente):
    assert af.actores_sin_fuente(texto, fuente) == []


def test_el_verbo_de_un_actor_no_habilita_a_otro():
    assert af.actores_sin_fuente("El revisor controla el informe", "El jefe aprueba el informe.") == ["revisor"]
    assert af.actores_sin_fuente("El aprobador firma el informe", "El jefe revisa el informe.") == ["aprobador"]
    assert af.actores_sin_fuente("El auditor controla el registro", "El jefe verifica el registro.") == ["auditor"]


@pytest.mark.parametrize("texto", [
    "Un aprobador no definido firma el informe", "Informe sin aprobador definido", "El documento no define quien aprueba el informe",
    "No se define quien aprueba el informe", "No esta definido el aprobador del informe", "El revisor no esta definido", "Sin revisor asignado",
    "No se define quien revisa el informe", "No define quien verifica el lote", "El auditor no esta identificado"])
def test_declarar_que_el_actor_no_esta_definido_no_es_hallazgo(texto):
    assert af.actores_sin_fuente(texto, "El informe se emite al cierre del lote.") == []


def test_declarar_un_actor_no_definido_no_exime_a_los_otros_actores():
    assert af.actores_sin_fuente("El aprobador no esta definido y el supervisor firma", "El informe se emite.") == ["supervisor"]
    assert af.actores_sin_fuente("El aprobador firma y el aprobador no esta definido", "El informe se emite.") == ["aprobador"]


def test_el_hallazgo_no_copia_texto():
    ctx = {"paquete": {}, "ids": {"i1": "URS-007"}, "items": [{"id": "i1", "clase": "funcional", "orden": 1, "estado": "aceptado",
                                                              "texto": "El supervisor ZETA aprueba", "campos": {}}]}
    r = af.hallazgos_de_actores(ctx, lambda it, p: "Se aprueba.", campos_texto=frozenset(), clases=("funcional",))
    assert r == [(COD, "URS-007")] and "ZETA" not in str(r)


def test_descartados_otras_clases_y_puntos_abiertos_no_se_miran():
    base = [{"id": "a", "clase": "funcional", "orden": 1, "estado": "descartado", "texto": "El supervisor aprueba", "campos": {}},
            {"id": "b", "clase": "conclusion", "orden": 2, "estado": "aceptado", "texto": "El supervisor aprueba", "campos": {}},
            {"id": "c", "clase": "funcional", "orden": 3, "estado": "aceptado", "texto": "Las fuentes difieren sobre quién es el supervisor", "campos": {}}]
    ctx = {"paquete": {}, "ids": {}, "items": base}
    assert af.hallazgos_de_actores(ctx, lambda it, p: "x", campos_texto=frozenset(), clases=("funcional",)) == []


def test_el_actor_en_un_campo_de_texto_del_item_tambien_cuenta():
    it = {"id": "a", "clase": "brecha", "orden": 1, "estado": "aceptado", "texto": "El respaldo no está documentado",
          "campos": {"control": "El supervisor verifica el respaldo", "severidad": "El auditor"}}
    ctx = {"paquete": {}, "ids": {"a": "GAP-001"}, "items": [it]}
    assert af.hallazgos_de_actores(ctx, lambda i, p: "x", campos_texto=frozenset(("control",)), clases=("brecha",)) == [(COD, "GAP-001")]
    it["campos"]["control"] = "Verificar el respaldo"
    assert af.hallazgos_de_actores(ctx, lambda i, p: "x", campos_texto=frozenset(("control",)), clases=("brecha",)) == []


def test_el_nombre_del_sistema_no_cuenta_como_actor_agregado():
    ctx = {"paquete": {"sistema": {"nombre": "Portal del Proveedor"}}, "ids": {"a": "URS-001"},
           "items": [{"id": "a", "clase": "funcional", "orden": 1, "estado": "aceptado", "texto": "Mostrar el Portal del Proveedor", "campos": {}}]}
    assert af.hallazgos_de_actores(ctx, lambda i, p: "x", campos_texto=frozenset(), clases=("funcional",)) == []


def test_un_nombre_de_funcion_que_la_fuente_trae_no_es_hallazgo():
    assert af.actores_sin_fuente("Módulo de Auditor de cambios", "El Módulo de Auditor de cambios guarda el historial.") == []


# ── URS ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _urs_item(texto, origenes, clase="funcional"):
    return {"id": "i1", "clase": clase, "orden": 1, "estado": "aceptado", "texto": texto, "origenes": origenes, "campos": {}}


def _urs(texto, origenes, paquete=None):
    ctx = {"paquete": paquete or tu.PAQUETE, "ids": {"i1": "URS-001"}, "items": [_urs_item(texto, origenes)]}
    return [h for h in ua.terminos(ctx) if h[0] == COD]


def test_urs_actor_agregado_da_hallazgo_con_el_id_y_el_de_la_fuente_no():
    manual = [{"tipo": "manual", "ref": "d1:a"}]
    assert _urs("El supervisor aprueba cada alta de muestra", manual) == [(COD, "URS-001")]
    pq = copy.deepcopy(tu.PAQUETE)
    pq["documentos"][0]["items"][0]["detalle"] = "El supervisor aprueba cada alta."
    assert _urs("El supervisor aprueba cada alta de muestra", manual, pq) == []


def test_urs_rol_declarado_en_la_ficha_citada_no_es_hallazgo_y_sin_citar_la_ficha_si():
    assert _urs("El analista registra cada alta de muestra", [{"tipo": "ficha", "ref": "roles_usuarios"}]) == []
    # el rol esta en la ficha y en el mapa del proyecto, y el item cita otra fuente: ya no es un actor inventado sino una cita incompleta
    assert _urs("El analista registra cada alta de muestra", [{"tipo": "manual", "ref": "d1:a"}]) == []
    ctx = {"paquete": tu.PAQUETE, "ids": {"i1": "URS-001"}, "items": [_urs_item("El analista registra cada alta de muestra", [{"tipo": "manual", "ref": "d1:a"}])]}
    assert ("cita_incompleta", "URS-001") in ua.terminos(ctx)


def test_urs_actor_del_mapa_citado_no_es_hallazgo():
    assert _urs("El analista recibe la muestra", [{"tipo": "mapa", "ref": "P7"}]) == []


def test_urs_un_no_funcional_tambien_se_mira():
    ctx = {"paquete": tu.PAQUETE, "ids": {"i1": "URS-NF-001"},
           "items": [_urs_item("El auditor consulta el historial de cambios", [{"tipo": "manual", "ref": "d2:c"}], "no_funcional")]}
    assert [h for h in ua.terminos(ctx) if h[0] == COD] == [(COD, "URS-NF-001")]


# ── FRS ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _frs(texto, urs=("URS-001",), paquete=None, clase="funcional"):
    it = tfd.item_de(clase, texto, urs=urs)
    ctx = {"paquete": paquete or fh.paquete_frs(), "ids": {it["id"]: "FRS-001"}, "items": [it]}
    return [h for h in fa.terminos(ctx) if h[0] == COD]


def test_frs_actor_que_no_esta_ni_en_el_urs_ni_en_sus_fuentes_da_hallazgo():
    assert _frs("El supervisor aprueba cada muestra registrada") == [(COD, "FRS-001")]


def test_frs_actor_que_esta_en_el_urs_de_origen_no_es_hallazgo():
    fila = fh._fila_urs("URS-005", "MAN §3.1 (pág. 2)", "permitir que el supervisor apruebe la baja de una muestra", "M", "ALTO")
    pq = fh.paquete_frs(urs_extra=(fila,))
    assert _frs("Aprobar la baja por el supervisor", urs=("URS-005",), paquete=pq) == []
    assert _frs("Aprobar la baja por el supervisor", urs=("URS-001",), paquete=pq) == [(COD, "FRS-001")]


def test_frs_actor_del_mapa_que_hereda_del_urs_no_es_hallazgo():
    assert _frs("El analista recibe cada muestra", urs=("URS-001",)) == []          # URS-001 cita «Mapa P1» (quien: Analista)


def test_frs_en_cualquier_clase_de_requisito():
    for clase in ("interfaz", "desempeno", "error"):
        assert _frs("El supervisor recibe el aviso", clase=clase) == [(COD, "FRS-001")], clase


# ── HLRA ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _hlra(clase, texto, origenes, descripcion=None, campos=None):
    pq = th.paquete()
    if descripcion:
        pq["descripcion"] += " " + descripcion
    it = th.item(1, clase, texto, campos)
    it["origenes"] = origenes
    ctx = {"paquete": pq, "ids": {"i1": "FC-01"}, "items": [it]}
    return [h for h in ha.terminos(ctx) if h[0] == COD]


DESC = [{"tipo": "descripcion", "ref": "D"}]


@pytest.mark.parametrize("clase", ["alcance_incluido", "alcance_excluido", "proceso", "funcion", "brecha"])
def test_hlra_actor_agregado_en_las_clases_que_afirman_algo(clase):
    assert _hlra(clase, "El supervisor aprueba cada resultado", DESC) == [(COD, "FC-01")]
    assert _hlra(clase, "El supervisor aprueba cada resultado", DESC, descripcion="El supervisor aprueba los resultados.") == []


@pytest.mark.parametrize("clase", ["conclusion", "estrategia"])
def test_hlra_conclusion_y_estrategia_no_se_miran(clase):
    assert _hlra(clase, "El supervisor aprueba cada resultado", DESC) == []


def test_hlra_actor_en_el_impacto_de_una_funcion():
    assert _hlra("funcion", "Control de acceso", DESC, campos={"impacto": "El auditor no puede verificar quien ingreso"}) == [(COD, "FC-01")]


def test_hlra_el_control_de_una_brecha_no_se_mira_pero_el_resto_si():
    assert _hlra("brecha", "El respaldo no esta documentado", DESC, campos={"control": "El supervisor verifica el respaldo"}) == []
    assert _hlra("brecha", "El respaldo no esta documentado", DESC, campos={"impacto": "El supervisor no puede verificar el respaldo"}) == [(COD, "FC-01")]
    assert _hlra("brecha", "El supervisor no documenta el respaldo", DESC, campos={"control": "Documentar"}) == [(COD, "FC-01")]
    assert _hlra("funcion", "Control de acceso", DESC, campos={"funcion_sistema": "El supervisor controla el acceso"}) == [(COD, "FC-01")]


# ── de punta a punta por los perfiles: codigo, id, sin correccion ───────────────────────────────────────────────
def test_hlra_por_el_perfil_da_el_hallazgo_sin_correccion_ni_texto():
    it = th.funcion(31, "Aprobacion de resultados")
    it.update(texto="El supervisor aprueba los resultados", origenes=DESC)
    c = H.caso_hlra(th.items_base(1) + [it])
    kw = {k: v for k, v in c.items() if k not in ("tipo", "documento", "reqs")}
    hs, fixes = av.verificar(H.PERFILES["HLRA"], c["documento"], **kw)
    h = [x for x in hs if x["codigo"] == COD]
    assert len(h) == 1 and h[0]["donde"].startswith("FC-") and "supervisor" not in json.dumps(hs).lower()
    assert not [k for k in fixes if k[0] == COD]


def test_los_tres_perfiles_declaran_el_control():
    from agentes import redactor_perfil_frs, redactor_perfil_hlra, redactor_perfil_urs  # noqa: F401
    for m in (ha, fa, ua):
        assert m.terminos in m.DECLARACION.calculos


def test_la_huella_de_cada_tipo_cubre_el_control():
    for tipo in ("urs", "frs", "hlra"):
        assert "actores_sin_fuente" in af.texto_de_verificacion(tipo)


# ── «Guardar igual» de punta a punta con las rutas reales ───────────────────────────────────────────────────────
from _redactor_helper import o, salida_hlra  # noqa: E402
from test_lector_rutas import pedir  # noqa: E402
from test_redactor_hlra_conclusion import _aceptar_lo_que_queda, _conclusion_doc  # noqa: E402
from test_redactor_hlra_rutas import hasta_listo, rh  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401
from test_redactor_base_guardar import _huella  # noqa: E402,F401


@pytest.fixture(scope="module")
def srv():
    yield from _fixture([salida_hlra(alcance_incluido=[{"texto": "El supervisor aprueba el registro de muestras y el control de acceso", "origenes": [o(1), o(2)]}])])


def test_ruta_el_actor_agregado_frena_sin_correccion_y_se_guarda_igual_con_decision_registrada(srv):
    pid, tid = hasta_listo(srv)
    n = _aceptar_lo_que_queda(srv, pid, tid)
    r = pedir(srv, "adm_a", "POST", rh(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": n})
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion" and r.json()["salteable"] is True, r.text
    hs = [h for h in r.json()["hallazgos"] if h["codigo"] == COD]
    assert len(hs) == 1 and "correccion" not in hs[0] and "supervisor" not in r.text.lower()
    r2 = pedir(srv, "adm_a", "POST", rh(pid, f"trabajos/{tid}/guardar"),
               json={"confirmo_total": n, "autoverificacion_aceptada": [{"codigo": COD, "donde": hs[0]["donde"]}]})
    assert r2.status_code == 200, r2.text
    _p, doc = _conclusion_doc(srv, pid)
    assert [x["codigo"] for x in doc["autoverificacion_aceptada"]] == [COD]
    assert any(a["action"] == "redactor_hlra_autoverificacion_aceptada" for a in __import__("test_lector_rutas").auditoria(srv, pid))


# ── «equipo(s) de» no es un area; el proveedor declarado en la ficha es base; el fallo de la base no se salta en silencio ──────────
def test_equipos_de_laboratorio_es_un_instrumento_y_no_un_actor():
    assert af.actores_sin_fuente("Los equipos de laboratorio se calibran cada año", "Se calibran.") == []
    assert af.actores_sin_fuente("El equipo de mantenimiento se calibra", "Se calibra.") == []
    assert af.actores_sin_fuente("El área de laboratorio calibra", "Se calibra.") == ["laboratorio"]


def _ctx_proveedor(sistema, texto="El proveedor entrega cada versión validada"):
    return {"paquete": {"sistema": sistema}, "ids": {"a": "URS-001"},
            "items": [{"id": "a", "clase": "funcional", "orden": 1, "estado": "aceptado", "texto": texto, "campos": {}}]}


def _actores(ctx):
    return af.hallazgos_de_actores(ctx, lambda i, p: "Se entrega cada versión validada.", campos_texto=frozenset(), clases=("funcional",))


def test_el_proveedor_declarado_en_la_ficha_del_paquete_es_base():
    assert _actores(_ctx_proveedor({"nombre": "Sistema Ejemplo", "proveedor": "Proveedor Ejemplo SA"})) == []
    assert _actores(_ctx_proveedor({"nombre": "Sistema Ejemplo", "proveedor": "Proveedor Ejemplo SA"}, "Proveedor Ejemplo SA entrega cada versión")) == []


def test_sin_proveedor_declarado_el_actor_sigue_siendo_hallazgo_si_el_paquete_trae_el_dato():
    assert _actores(_ctx_proveedor({"nombre": "Sistema Ejemplo", "proveedor": ""})) == [(COD, "URS-001")]


def test_si_el_dato_del_proveedor_no_viaja_en_el_paquete_proveedor_no_se_juzga():
    assert _actores(_ctx_proveedor({"nombre": "Sistema Ejemplo"})) == []
    assert _actores({**_ctx_proveedor({}), "paquete": {}}) == []


def test_si_la_base_de_un_item_falla_el_item_no_se_salta_y_da_autoverificacion_fallo_con_su_id():
    ctx = _ctx_proveedor({"nombre": "Sistema Ejemplo", "proveedor": ""}, "El analista registra la muestra")
    ctx["items"].append({"id": "b", "clase": "funcional", "orden": 2, "estado": "aceptado", "texto": "El supervisor aprueba", "campos": {}})
    ctx["ids"]["b"] = "URS-002"

    def base(it, p):
        if it["id"] == "a":
            raise KeyError("fuente")
        return "Se aprueba."
    r = af.hallazgos_de_actores(ctx, base, campos_texto=frozenset(), clases=("funcional",))
    assert r == [("autoverificacion_fallo", "URS-001"), (COD, "URS-002")] and "analista" not in str(r)


def test_el_donde_de_un_item_sin_id_usa_un_separador_que_el_guardado_admite_y_no_se_pierde():
    from agentes import redactor_base_guardar as bg
    ctx = {"paquete": {"sistema": {"nombre": "Sistema Ejemplo", "proveedor": ""}}, "ids": {},
           "items": [{"id": "a", "clase": "alcance_incluido", "orden": 3, "estado": "aceptado", "texto": "El supervisor aprueba", "campos": {}}]}
    (cod, donde), = af.hallazgos_de_actores(ctx, lambda i, p: "Se aprueba.", campos_texto=frozenset(), clases=("alcance_incluido",))
    assert (cod, donde) == (COD, "alcance_incluido-3")
    assert bg._seguro_donde(donde) == donde                       # el cliente recibe la ubicacion, no «0»
    assert bg.normalizar_hallazgos([{"codigo": cod, "donde": donde}]) == [(cod, donde)]      # y la aceptacion la devuelve igual
    assert bg._seguro_donde("alcance_incluido:3") == "0"          # el formato anterior era el que la perdia


def test_de_punta_a_punta_el_item_sin_id_conserva_su_ubicacion_al_frenar_y_al_guardar_igual(db):
    from test_redactor_base_guardar import Mundo, _perfil_con, listo, rev  # noqa: F401
    ctx0 = {"paquete": {"sistema": {"nombre": "Sistema Ejemplo", "proveedor": ""}}, "ids": {},
            "items": [{"id": "a", "clase": "alcance_incluido", "orden": 3, "estado": "aceptado", "texto": "El supervisor aprueba", "campos": {}}]}
    perfil = _perfil_con("Texto sin cifra.", corregible=False,
                         calculo=lambda c: af.hallazgos_de_actores(ctx0, lambda i, p: "Se aprueba.", campos_texto=frozenset(), clases=("alcance_incluido",)))
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil)
    assert r["status"] == 422 and r["hallazgos"] == [{"codigo": COD, "donde": "alcance_incluido-3"}] and m.escrito == []
    r = m.guardar(db, tid, perfil=perfil, aceptados=[(COD, "alcance_incluido-3")])
    assert r["ok"] is True and r["autoverificacion_aceptada"] == [{"codigo": COD, "donde": "alcance_incluido-3"}]
