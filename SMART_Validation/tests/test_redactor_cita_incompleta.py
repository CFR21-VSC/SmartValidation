"""Control `cita_incompleta`: el rol, la sigla o la cifra con unidad que un item agrega esta en OTRA fuente del proyecto y no en la que cita.
Reemplaza al hallazgo viejo de esa clave; la correccion es un paso estructurado («origen», fila, tipo, ref) que calcula el servidor con su propio
paquete. Datos inventados; el hallazgo y la correccion llevan solo codigos, ids y rotulos seguros."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import _frs_helper as fh  # noqa: E402
import test_redactor_frs_documento as tfd  # noqa: E402
import test_redactor_hlra_documento as th  # noqa: E402
import test_redactor_urs_documento as tu  # noqa: E402
from agentes import redactor_afirmaciones as af, redactor_base_autoverificar as av  # noqa: E402
from agentes import redactor_frs_autoverificar as fa, redactor_hlra_autoverificar as ha, redactor_urs_autoverificar as ua  # noqa: E402
from agentes import redactor_perfil_frs, redactor_perfil_hlra, redactor_perfil_urs  # noqa: E402

CITA, ACTOR, TERMINO = "cita_incompleta", "actor_sin_fuente", "termino_sin_fuente"
MANUAL_A = [{"tipo": "manual", "ref": "d1:a"}]


def _paquete(**detalles):
    """El paquete de prueba del URS con el detalle de algunos items cambiado (d1:b, d2:c...) y el mapa sin el rol «Analista»."""
    pq = copy.deepcopy(tu.PAQUETE)
    pq["mapa"]["pasos"][0]["quien"] = "Operador"
    for ref, detalle in detalles.items():
        for d in pq["documentos"]:
            for i in d["items"]:
                if i["ref"] == ref.replace("_", ":"):
                    i["detalle"] = detalle
    pq["documentos"][0]["items"][1]["seccion"] = "4.5"
    return pq


def _it(texto, origenes=None, clase="funcional", ident="i1", **extra):
    return {"id": ident, "clase": clase, "orden": 1, "estado": "aceptado", "texto": texto, "origenes": MANUAL_A if origenes is None else origenes,
            "campos": {}, **extra}


def _hallazgos(modulo, paquete, items, ids=None):
    ctx = {"paquete": paquete, "ids": ids or {it["id"]: "URS-001" for it in items}, "items": items, "fixes": {}}
    return modulo.terminos(ctx), ctx["fixes"]


def _urs(texto, paquete, origenes=None, clase="funcional"):
    return _hallazgos(ua, paquete, [_it(texto, origenes, clase)])


# ── la regla: cada clave termina en uno de tres estados ──────────────────────────────────────────────────────────
def test_actor_que_esta_en_otro_item_del_mismo_manual_da_cita_incompleta_con_correccion():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq)
    assert (CITA, "URS-001") in hs and (ACTOR, "URS-001") not in hs                     # reemplaza al hallazgo viejo de esa clave
    assert fixes[(CITA, "URS-001")] == {"a": "agregar MAN 4.5 pag 37", "aplicar": [("origen", "i1", "manual", "d1:b")]}


def test_actor_que_no_esta_en_ninguna_fuente_sigue_siendo_actor_sin_fuente():
    hs, fixes = _urs("El supervisor aprueba cada alta de muestra", _paquete())
    assert (ACTOR, "URS-001") in hs and not any(h[0] == CITA for h in hs) and not fixes


def test_si_el_actor_esta_en_la_fuente_citada_no_hay_ningun_hallazgo():
    hs, _ = _urs("El supervisor aprueba cada alta de muestra", _paquete(d1_a="El supervisor aprueba el alta."))
    assert not [h for h in hs if h[0] in (CITA, ACTOR)]


def test_claves_en_las_dos_situaciones_dan_los_dos_hallazgos():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    hs, _ = _urs("El supervisor y el gerente aprueban cada alta de muestra", pq)
    assert (CITA, "URS-001") in hs and (ACTOR, "URS-001") in hs


def test_dos_candidatos_en_distintos_documentos_no_da_correccion():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.", d2_c="El supervisor revisa cada acceso.")
    hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq, origenes=[{"tipo": "mapa", "ref": "P7"}])
    assert (CITA, "URS-001") in hs and not fixes


def test_dos_candidatos_pero_uno_en_el_documento_ya_citado_elige_ese():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.", d2_c="El supervisor revisa cada acceso.")
    _hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq)                    # cita d1:a, del mismo manual que d1:b
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "manual", "d1:b")]


def test_si_no_entra_en_el_tope_de_origenes_no_hay_correccion():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    tres = [{"tipo": "manual", "ref": "d1:a"}, {"tipo": "manual", "ref": "d2:c"}, {"tipo": "mapa", "ref": "P7"}]
    hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq, origenes=tres)
    assert (CITA, "URS-001") in hs and not fixes


def test_ficha_solo_se_sugiere_en_no_funcional_y_si_el_rol_no_hace_una_accion():
    pq = _paquete()
    pq["ficha"].pop("interfaces")                                                           # sin otra parte de la ficha que declare los roles
    hs, fixes = _urs("Mostrar la lista visible para el analista", pq)                      # el rol solo esta en la ficha, que un funcional no puede citar
    assert (ACTOR, "URS-001") in hs and not [h for h in hs if h[0] == CITA] and not fixes
    hs, fixes = _urs("Mostrar la lista visible para el analista", pq, clase="no_funcional")
    assert fixes[(CITA, "URS-001")] == {"a": "agregar ficha roles usuarios", "aplicar": [("origen", "i1", "ficha", "roles_usuarios")]}


def test_la_ficha_no_se_propone_cuando_el_rol_tiene_una_accion_y_el_servidor_tampoco_la_aplica():
    pq = _paquete()
    pq["ficha"].pop("interfaces")
    hs, fixes = _urs("El analista registra cada alta de muestra", pq, clase="no_funcional")
    assert (CITA, "URS-001") in hs and not fixes                                           # la ficha dice quien existe, no que haga la accion
    nuevas = _aplicar([_fila("El analista registra cada alta de muestra", clase="no_funcional")], [("origen", "i1", "ficha", "roles_usuarios")], pq)
    assert nuevas[0]["origenes"] == MANUAL_A


def test_una_unidad_que_solo_enumera_roles_no_se_propone_para_un_rol_con_accion():
    pq = _paquete(d1_b="Perfiles: analista, supervisor, operador y gerente.")
    hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq)
    assert (CITA, "URS-001") in hs and not fixes
    hs, fixes = _urs("Mostrar la lista visible para el supervisor", pq)                    # sin accion: la lista de roles si trae al rol
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "manual", "d1:b")]
    nuevas = _aplicar([_fila()], [("origen", "i1", "manual", "d1:b")], pq)
    assert nuevas[0]["origenes"] == MANUAL_A


def test_una_sigla_que_trae_otra_fuente_da_cita_incompleta():
    pq = _paquete(d1_b="Los resultados se envian al equipo ZEBRA por red.")
    hs, fixes = _urs("Enviar cada resultado al equipo ZEBRA", pq)
    assert (CITA, "URS-001") in hs and (TERMINO, "URS-001") not in hs
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "manual", "d1:b")]


def test_una_cifra_con_unidad_solo_cuenta_con_la_misma_unidad():
    pq = _paquete(d1_b="La cuenta se bloquea tras 3 intentos fallidos.")
    hs, fixes = _urs("Bloquear la cuenta tras 3 intentos fallidos", pq)
    assert (CITA, "URS-001") in hs and (TERMINO, "URS-001") not in hs and fixes[(CITA, "URS-001")]["aplicar"][0][3] == "d1:b"
    pq2 = _paquete(d1_b="Hay 3 usuarios con permiso de baja.")                              # el 3 esta, pero con otra unidad
    hs2, fixes2 = _urs("Bloquear la cuenta tras 3 intentos fallidos", pq2)
    assert (TERMINO, "URS-001") in hs2 and not any(h[0] == CITA for h in hs2) and not fixes2


def test_punto_abierto_y_descartado_no_se_juzgan_como_cita():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    hs, _ = _hallazgos(ua, pq, [_it("Las fuentes difieren sobre quien es el supervisor", clase="punto_abierto"),
                                _it("El supervisor aprueba", ident="i2", estado="descartado")], ids={"i1": "URS-001", "i2": "URS-002"})
    assert not [h for h in hs if h[0] == CITA]


def test_el_hallazgo_y_la_correccion_no_copian_texto():
    pq = _paquete(d1_b="El supervisor ZETA-CANARIO aprueba cada baja de muestra.")
    hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq)
    fx = fixes[(CITA, "URS-001")]
    visto = json.dumps([hs, [[list(k), v] for k, v in fixes.items()]]).lower()
    assert av._RE_CORRECCION.fullmatch(fx["a"]) and "canario" not in visto and "supervisor" not in visto
    assert [h for h in hs if h[0] == CITA] == [(CITA, "URS-001")]


def test_un_rotulo_con_forma_dudosa_cae_en_un_rotulo_generico():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    pq["documentos"][0]["sigla"] = "man <script>"
    _hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq)
    assert fixes[(CITA, "URS-001")]["a"] == "agregar 1 fuente"


# ── ajustes de la medicion sobre datos reales ────────────────────────────────────────────────────────────────────────
def test_siglas_genericas_del_dominio_no_cuentan_como_clave_sin_fuente():
    claves = [c for c in af.claves_sin_fuente("Registrar cada CAPA, OOS y OOT segun el SOP, el POE y las BPF de QA y QC", "") if c[0] == "sigla"]
    assert claves == []
    hs, _ = _urs("Registrar cada CAPA y cada OOS segun el SOP", _paquete())
    assert not [h for h in hs if h[0] in (CITA, TERMINO)]


def test_una_palabra_en_mayusculas_que_es_palabra_comun_en_alguna_fuente_no_es_sigla():
    assert af.claves_sin_fuente("Marcar el estado como DENTRO", "", comunes={"dentro"}) == []
    assert af.claves_sin_fuente("Marcar el estado como DENTRO", "") == [("sigla", "dentro")]
    pq = _paquete(d1_a="El valor queda dentro del rango definido.")                        # la palabra comun tiene que estar en la fuente que el item cita
    hs, fixes = _urs("Marcar el estado como DENTRO", pq)
    assert not [h for h in hs if h[0] in (CITA, TERMINO)] and not fixes
    pq2 = _paquete(d1_b="Los resultados se envian al equipo ZEBRA por red.")              # una sigla de verdad (solo en mayusculas) sigue dando hallazgo
    hs, _ = _urs("Enviar cada resultado al equipo ZEBRA", pq2)
    assert (CITA, "URS-001") in hs


def test_una_etiqueta_coordinada_con_otra_que_esta_en_la_fuente_citada_no_es_sigla_sin_fuente():
    assert af.claves_sin_fuente("Mostrar DENTRO o FUERA", "La pantalla muestra DENTRO") == []
    assert af.claves_sin_fuente("Mostrar FUERA o DENTRO", "La pantalla muestra DENTRO") == []
    assert af.claves_sin_fuente("Mostrar DENTRO o FUERA", "") == [("sigla", "dentro"), ("sigla", "fuera")]
    assert af.claves_sin_fuente("Mostrar FUERA", "La pantalla muestra DENTRO") == [("sigla", "fuera")]


def test_entre_varias_candidatas_del_mismo_documento_gana_la_que_mas_comparte_con_el_texto_del_item():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.", d1_t="El supervisor revisa la tabla.")
    _hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq)
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "manual", "d1:b")]


def test_si_tras_el_desempate_siguen_empatadas_no_hay_correccion():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.", d1_t="El supervisor aprueba cada baja de muestra.")
    hs, fixes = _urs("El supervisor aprueba cada alta de muestra", pq)
    assert (CITA, "URS-001") in hs and not fixes


def test_un_cargo_con_su_area_es_una_sola_clave():
    pq = _paquete(d1_b="El jefe de depósito aprueba cada baja de muestra.", d1_t="El jefe de compras revisa la tabla.")
    pq["documentos"][0]["items"][2]["detalle"] = "El depósito recibe cada muestra."          # d1:r no se usa: no cuenta
    pq["documentos"][1]["items"][0]["detalle"] = "El depósito recibe cada muestra."
    it = _it("El jefe de depósito aprueba cada alta de muestra")
    ev = af.analizar_item(it, pq, ua.CITA, {})
    assert len(ev["claves"]) == 1 and ev["cita"]
    hs, fixes = _urs("El jefe de depósito aprueba cada alta de muestra", pq)
    assert fixes[(CITA, "URS-001")]["aplicar"] == [("origen", "i1", "manual", "d1:b")]
    assert (ACTOR, "URS-001") not in hs


# ── la correccion: aplicar_origenes valida cada paso con el paquete del propio proyecto ───────────────────────────
def _fila(texto="El supervisor aprueba cada alta de muestra", origenes=None, clase="funcional"):
    return _it(texto, origenes, clase)


def _aplicar(filas, pasos, paquete, perfil=redactor_perfil_urs.PERFIL):
    return av.aplicar_origenes(filas, pasos, paquete, perfil)


def test_correccion_vuelve_a_verificar_sin_hallazgo():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    filas = [_fila()]
    hs, fixes = _hallazgos(ua, pq, filas)
    nuevas = _aplicar(filas, fixes[(CITA, "URS-001")]["aplicar"], pq)
    assert nuevas[0]["origenes"] == MANUAL_A + [{"tipo": "manual", "ref": "d1:b"}]
    hs2, _ = _hallazgos(ua, pq, nuevas)
    assert not [h for h in hs2 if h[0] in (CITA, ACTOR, TERMINO)]
    assert filas[0]["origenes"] == MANUAL_A                                            # las filas que se pasan no cambian


def test_origen_inexistente_o_repetido_no_se_aplica():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    pasos = [("origen", "i1", "manual", "zz:9"),            # no existe en el paquete
             ("origen", "i1", "manual", "d1:a"),            # ya citado
             ("origen", "i1", "ficha", "roles_usuarios"),   # un funcional no cita la ficha
             ("origen", "otra", "manual", "d1:b"),          # fila inexistente
             ("origen", "i1", "manual", "d2:c"),            # existe pero no trae lo que falta
             ("origen", "i1", "mapa", "P7"),                # idem
             ("origen", "i1", "otro", "d1:b"), ("origen", "i1", "manual"), ("texto", "a", "b"), "xx", None]
    nuevas = _aplicar([_fila()], pasos, pq)
    assert nuevas[0]["origenes"] == MANUAL_A


def test_el_origen_de_otro_proyecto_no_se_aplica():
    otro = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    otro["documentos"][0]["items"].append({**otro["documentos"][0]["items"][0], "ref": "x9:z", "detalle": "El supervisor firma."})
    propio = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    assert _aplicar([_fila()], [("origen", "i1", "manual", "x9:z")], propio)[0]["origenes"] == MANUAL_A      # el ref es de otro paquete
    assert len(_aplicar([_fila()], [("origen", "i1", "manual", "x9:z")], otro)[0]["origenes"]) == 2


def test_el_tope_se_vuelve_a_comprobar_al_aplicar():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    tres = [{"tipo": "manual", "ref": "d2:c"}, {"tipo": "mapa", "ref": "P7"}, {"tipo": "manual", "ref": "d1:a"}]
    assert _aplicar([_fila(origenes=tres)], [("origen", "i1", "manual", "d1:b")], pq)[0]["origenes"] == tres


def test_dos_pasos_se_aplican_en_orden_y_el_segundo_se_valida_con_el_primero_ya_puesto():
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.", d2_c="El supervisor revisa cada acceso.")
    nuevas = _aplicar([_fila(origenes=[{"tipo": "mapa", "ref": "P7"}])], [("origen", "i1", "manual", "d1:b"), ("origen", "i1", "manual", "d2:c")], pq)
    assert [o["ref"] for o in nuevas[0]["origenes"]] == ["P7", "d1:b"]                 # d2:c ya no aporta: el rol ya esta cubierto


def test_un_perfil_sin_control_de_cita_no_agrega_nada():
    import dataclasses
    perfil = dataclasses.replace(redactor_perfil_urs.PERFIL, autoverificacion=av.Declaracion())
    pq = _paquete(d1_b="El supervisor aprueba cada baja de muestra.")
    assert _aplicar([_fila()], [("origen", "i1", "manual", "d1:b")], pq, perfil)[0]["origenes"] == MANUAL_A


# ── los tres perfiles ───────────────────────────────────────────────────────────────────────────────────────────
def _frs(texto, urs, paquete, origenes=None):
    it = tfd.item_de("funcional", texto, urs=urs)
    it["origenes"] = origenes or []
    return _hallazgos(fa, paquete, [it], ids={it["id"]: "FRS-001"}), it


def test_frs_propone_la_fuente_que_trae_la_cifra_y_el_manual_se_rotula():
    (hs, fixes), it = _frs("Bloquear la cuenta tras 5 intentos fallidos", ("URS-001",), fh.paquete_frs())
    assert (CITA, "FRS-001") in hs and (TERMINO, "FRS-001") not in hs
    assert fixes[(CITA, "FRS-001")] == {"a": "agregar MAN 3.1 pag 2", "aplicar": [("origen", it["id"], "manual", "d1:i3")]}


def test_actor_heredado_del_urs_no_da_cita_incompleta():
    fila = fh._fila_urs("URS-005", "MAN §3.1 (pág. 2)", "permitir desbloquear la cuenta de un usuario", "M", "ALTO")
    pq = fh.paquete_frs(urs_extra=(fila,))
    pq["documentos"][0]["items"][2]["detalle"] += " El supervisor desbloquea la cuenta."
    (hs, fixes), _ = _frs("El supervisor desbloquea la cuenta", ("URS-005",), pq)                  # el URS cita el item que nombra al rol
    assert not [h for h in hs if h[0] in (CITA, ACTOR)] and not fixes
    (hs, fixes), it = _frs("El supervisor desbloquea la cuenta", ("URS-001",), pq)                 # otro URS: el rol esta en un item que no hereda
    assert (CITA, "FRS-001") in hs and fixes[(CITA, "FRS-001")]["aplicar"] == [("origen", it["id"], "manual", "d1:i3")]


def test_frs_el_origen_que_ya_hereda_no_se_sugiere_ni_se_aplica():
    fila = fh._fila_urs("URS-005", "MAN §3.1 (pág. 2)", "permitir bloquear la cuenta de un usuario", "M", "ALTO")
    pq = fh.paquete_frs(urs_extra=(fila,))
    pq["documentos"][0]["items"][2]["detalle"] += " El supervisor desbloquea la cuenta."
    it = tfd.item_de("funcional", "El supervisor desbloquea la cuenta", urs=("URS-005",))
    nuevas = av.aplicar_origenes([it], [("origen", it["id"], "manual", "d1:i3")], pq, redactor_perfil_frs.PERFIL)
    assert nuevas[0]["origenes"] == []


def test_hlra_alcance_con_cita_parcial_propone_la_fuente_del_resto():
    pq = th.paquete()
    pq["descripcion"] += " El supervisor aprueba los resultados del laboratorio."
    it = th.item(1, "alcance_incluido", "El supervisor aprueba cada resultado", None)
    it["origenes"] = [{"tipo": "manual", "ref": "d1:i2"}]
    ctx = {"paquete": pq, "ids": {"i1": "FC-01"}, "items": [it], "fixes": {}}
    hs = ha.terminos(ctx)
    assert (CITA, "FC-01") in hs and (ACTOR, "FC-01") not in hs
    assert ctx["fixes"][(CITA, "FC-01")] == {"a": "agregar descripcion", "aplicar": [("origen", "i1", "descripcion", "D")]}
    nuevas = av.aplicar_origenes([it], ctx["fixes"][(CITA, "FC-01")]["aplicar"], pq, redactor_perfil_hlra.PERFIL)
    assert nuevas[0]["origenes"][-1] == {"tipo": "descripcion", "ref": "D"}


def test_hlra_una_brecha_solo_cita_items_de_manual():
    pq = th.paquete()
    pq["descripcion"] += " El supervisor aprueba los resultados del laboratorio."
    it = th.item(1, "brecha", "El supervisor no documenta el respaldo", {"titulo": "Respaldo sin documentar"})
    it["origenes"] = [{"tipo": "manual", "ref": "d1:i3"}]
    ctx = {"paquete": pq, "ids": {"i1": "GAP-001"}, "items": [it], "fixes": {}}
    hs = ha.terminos(ctx)
    assert (ACTOR, "GAP-001") in hs and not [h for h in hs if h[0] == CITA] and not ctx["fixes"]      # la descripcion no es citable por una brecha: hallazgo viejo


def test_los_tres_perfiles_declaran_el_control_y_el_guardado_lo_conoce():
    for m in (ua, fa, ha):
        assert m.DECLARACION.cita is m.CITA and m.terminos in m.DECLARACION.calculos
    for tipo in ("urs", "frs", "hlra"):
        assert "cita_incompleta" in af.texto_de_verificacion(tipo)


def test_el_resto_del_documento_no_cambia_el_hallazgo_de_otra_clave_si_una_cita_esta_completa():
    pq = _paquete()
    hs, _ = _urs("El supervisor aprueba cada alta de muestra", pq, origenes=[{"tipo": "manual", "ref": "d1:a"}, {"tipo": "manual", "ref": "d1:b"}])
    assert (ACTOR, "URS-001") in hs


# ── de punta a punta por las rutas reales del URS: 422 con hallazgo y correccion -> guardar con `corregir` -> 200 ──────────────
from test_lector_rutas import auditoria, pedir  # noqa: E402
from test_redactor_urs_rutas import _fixture, guardar_req, listo_y_aceptado, proyecto_listo, salida_tanda, sembrar, ruta  # noqa: E402

TEXTO_ROL = "Registrar cada muestra recibida para su aprobación por el supervisor del laboratorio"


def _guion_con_rol():
    g = [salida_tanda(1), salida_tanda(2), salida_tanda(3)]
    g[0]["requisitos"][0]["texto"] = TEXTO_ROL
    return g


@pytest.fixture(scope="module")
def srv_cita():
    yield from _fixture(_guion_con_rol())


def _fuente_de(doc, ident):
    """El texto de la columna «Fuente» de la fila de un requisito del documento URS guardado."""
    def filas(x):
        if isinstance(x, list):
            if x and isinstance(x[0], dict) and x[0].get("text") == ident:
                yield x
            for v in x:
                yield from filas(v)
        elif isinstance(x, dict):
            for v in x.values():
                yield from filas(v)
    fila = next(filas(doc))
    return fila[1]["text"] if isinstance(fila[1], dict) else fila[1]


def _proyecto_con_rol_en_la_funcion_2(s):
    import test_redactor_urs_rutas as rr
    pid = rr.nuevo(s)
    sembrar(s, pid, urs=False, detalles={2: "El supervisor del laboratorio aprueba cada muestra recibida."})
    return pid


def test_ruta_cita_incompleta_se_corrige_y_se_guarda_con_auditoria_solo_de_codigos(srv_cita):
    s = srv_cita
    pid = _proyecto_con_rol_en_la_funcion_2(s)
    tid = listo_y_aceptado(s, pid, modo="nuevo")
    r = guardar_req(s, pid, tid)
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion", r.text
    hs = [h for h in r.json()["hallazgos"] if h["codigo"] == CITA]
    assert hs == [{"codigo": CITA, "donde": "URS-001", "correccion": {"a": "agregar MAN 2.1 pag 2"}}] and "supervisor" not in r.text.lower()
    assert not [h for h in r.json()["hallazgos"] if h["codigo"] == ACTOR]
    r2 = guardar_req(s, pid, tid, corregir=[{"codigo": CITA, "donde": "URS-001"}])
    assert r2.status_code == 200, r2.text
    doc = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/documents/URS").json()
    fuente = _fuente_de(doc, "URS-001")
    assert "MAN §1.1" in fuente and "MAN §2.1" in fuente, fuente                  # el requisito sale citando las dos fuentes
    assert "MAN §2.1" not in _fuente_de(doc, "URS-003")
    acciones = auditoria(s, pid)
    corregida = [a for a in acciones if a["action"] == "redactor_urs_autoverificacion_corregida"]
    assert len(corregida) == 1 and "1 fuente(s)" in corregida[0]["detail"] and "supervisor" not in json.dumps(acciones).lower()


def test_ruta_el_cliente_no_elige_la_fuente_y_guardar_igual_deja_el_hallazgo_registrado(srv_cita):
    s = srv_cita
    pid = _proyecto_con_rol_en_la_funcion_2(s)
    tid = listo_y_aceptado(s, pid, modo="nuevo")
    for malo in ([{"codigo": CITA, "donde": "URS-001", "origen": {"tipo": "manual", "ref": "x:y"}}], [{"codigo": CITA, "donde": "d1:b"}]):
        r = guardar_req(s, pid, tid, corregir=malo)
        assert r.status_code == 400, r.text                                         # forma invalida: nada se aplica
    r = guardar_req(s, pid, tid, autoverificacion_aceptada=[{"codigo": CITA, "donde": "URS-001"}])
    assert r.status_code == 200, r.text
    doc = pedir(s, "adm_a", "GET", f"/api/projects/{pid}/documents/URS").json()
    assert "MAN §2.1" not in _fuente_de(doc, "URS-001") and CITA in json.dumps(doc)
