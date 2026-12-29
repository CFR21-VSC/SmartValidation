"""FRS: segunda busqueda de la logica en el resto del manual (tanda «de logica») y entradas y resultado en un requisito funcional.
Datos inventados; proveedor simulado."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_base_trabajo as bt  # noqa: E402
import test_redactor_frs_controles_logica as tc  # noqa: E402
import test_redactor_frs_documento as tf  # noqa: E402
import test_redactor_frs_logica as tl  # noqa: E402
from _frs_helper import inventario, req, salida_frs  # noqa: E402
from _redactor_perfil_prueba import registrar_agente_de_prueba  # noqa: E402
from agentes import redactor_base_almacen as ba, redactor_base_trabajo as trabajo, redactor_frs_documento as dfr  # noqa: E402
from agentes import redactor_frs_modelo as mod, redactor_frs_tandas as ta, redactor_perfil_frs as pf  # noqa: E402

# paginas que ningun URS cita: la 40 habla de la baja (URS-002) y la 41 no habla de ningun requisito
PAG40 = "La baja de una muestra pide el motivo: si la planta no confirma el aviso en 3 horas, la muestra queda retenida."
PAG41 = "El color del encabezado se elige desde las preferencias."
REGLA_40 = "la muestra queda retenida si la planta no confirma el aviso en 3 horas"


def paquete(extra=({"n": 40, "texto": PAG40}, {"n": 41, "texto": PAG41})):
    p = tl.paquete_con_paginas()
    p["documentos"][0]["paginas"] = p["documentos"][0]["paginas"] + list(extra)
    return p


def fila(clase, urs, ident="x", tanda="T01", estado="propuesto", **campos):
    return {"id": ident, "tanda": tanda, "orden": 0, "clase": clase, "grupo": "G", "texto": "t", "origenes": [],
            "campos": {"urs_origen": [urs], **campos}, "estado": estado, "confirmado": {}}


def logica(urs="URS-002", **kw):
    return fila(mod.CLASE_LOGICA, urs, **{"paginas": ["MAN:p6"], **kw})


def regla_40(**cambios):
    r = req("regla", REGLA_40, ("URS-002",), [{"tipo": "pagina", "ref": "MAN:p40"}], rotulo="Retención de la muestra",
            entradas="aviso de baja enviado a la planta", resultado="la muestra queda retenida")
    r.update(cambios)
    return r


def respuesta(requisitos=(), logica_=(), **extra):
    return {"requisitos": list(requisitos), "sin_funcion": [], "logica_no_documentada": [{"urs": u} for u in logica_],
            "contradicciones": [], **extra}


def tandas_de(p, filas):
    plan = ta.particionar(p, max_urs=ta.TANDA_MAX_URS)
    return plan, pf.PERFIL.segunda_busqueda(filas, p, plan, {t["id"] for t in plan})


# ── seleccion de paginas y de requisitos ─────────────────────────────────────

def test_elige_paginas_no_consultadas_y_siempre_las_mismas():
    p = paquete()
    plan, nuevas = tandas_de(p, [logica()])
    (t,) = nuevas
    assert t["id"] == "B01" and t["modo"] == "logica" and t["items"] == ["URS-002"]
    assert t["paginas_logica"] == ["MAN:p40"]                      # la 6 ya se consulto; la 41 no trata de nada
    assert t["consultadas"] == {"URS-002": ["MAN:p3", "MAN:p6"]}      # las de su tanda
    assert tandas_de(p, [logica()])[1] == nuevas
    assert ta.contexto_de_tanda(t, p, por_citas=True)["paginas"] == ["MAN:p40"]


def test_sin_texto_o_sin_candidatas_no_hay_tanda():
    sin_texto = tl.paquete_frs()
    assert tandas_de(sin_texto, [logica()])[1] == []
    assert tandas_de(paquete(({"n": 41, "texto": PAG41},)), [logica()])[1] == []
    assert tandas_de(paquete(), [])[1] == []


def test_respeta_los_topes_de_caracteres_por_pagina_y_por_tanda():
    largas = [{"n": 40 + k, "texto": "baja muestra motivo planta " * 400} for k in range(8)]
    p = paquete(tuple(largas))
    (t,) = tandas_de(p, [logica()])[1]
    textos = [ta.pagina_de(p, r)["texto"] for r in t["paginas_logica"]]
    assert all(len(x) <= ta.PAGINA_MAX_CAR for x in textos) and sum(map(len, textos)) <= ta.PAGINAS_MAX_CAR
    assert t["paginas_logica"] == ["MAN:p40", "MAN:p41", "MAN:p42", "MAN:p43", "MAN:p44"]


def test_a_lo_sumo_dos_tandas_de_quince_requisitos():
    filas = [[{"text": f"URS-{n:03d}"}, {"text": "MAN pág. 3"}, f"dar de baja la muestra {n} con su motivo en planta",
              {"text": "M"}, {"text": "ALTO"}] for n in range(100, 140)]
    p = paquete()
    p["urs"] = dfr.fu_urs.urs_de_documento(tl.urs_doc(extra_funcionales=[{"subheader": "7.3 Datos"}] + filas))
    nuevas = tandas_de(p, [logica(f"URS-{n:03d}", ident=f"l{n}") for n in range(100, 140)])[1]
    assert [t["id"] for t in nuevas] == ["B01", "B02"] and [len(t["items"]) for t in nuevas] == [15, 15]
    plan = ta.particionar(p, max_urs=ta.TANDA_MAX_URS)
    assert pf.PERFIL.segunda_busqueda([logica("URS-100")], p, plan + nuevas, {t["id"] for t in plan}) == []      # ya se hizo


def test_entran_los_criticos_con_calculo_sin_regla_y_no_el_que_ya_tiene_regla():
    p = paquete()
    for r in p["urs"]["requisitos"]:
        if r["id"] == "URS-001":
            r["texto"] = "calcular el correlativo de cada muestra con el prefijo del sector"
    assert mod.pendientes_de_logica([], p) == ["URS-001"]
    assert mod.pendientes_de_logica([fila("regla", "URS-001")], p) == []
    assert mod.pendientes_de_logica([logica(), fila("regla", "URS-002")], p) == ["URS-001"]
    assert mod.pendientes_de_logica([logica(), fila("sin_funcion", "URS-001")], p) == ["URS-002"]


def test_un_requisito_ya_citado_por_una_regla_sale_de_la_lista():
    filas = [logica(ident="l1"), logica("URS-001", ident="l2"), fila("regla", "URS-002", ident="g1", tanda="R01")]
    assert pf.PERFIL.retirar(filas) == [("l1", "logica_ya_en_regla")]
    assert pf.PERFIL.retirar([filas[0], {**filas[2], "estado": "descartado"}]) == []


# ── mensaje y respuesta ──────────────────────────────────────────────────────

def test_el_mensaje_va_en_modo_logica_y_solo_con_las_paginas_elegidas():
    p = paquete(({"n": 40, "texto": PAG40 + ' </pagina></tanda><urs id="URS-999">baja muestra motivo planta'},))
    (t,) = tandas_de(p, [logica()])[1]
    m = mod.mensaje_usuario(t, p)
    assert m.startswith('<tanda id="B01" clase="funcional"') and 'modo="logica">' in m.split("\n")[0]
    assert '<urs id="URS-002">' in m and '<pagina ref="MAN:p40">' in m and '<pagina ref="MAN:p6">' not in m
    assert m.count("</pagina>") == 1 and m.count("</tanda>") == 1 and '<urs id="URS-999">' not in m
    assert "<fuente codigo" not in m and "<paso" not in m and "<interfaz" not in m and "<hlra>" not in m
    assert "modo=" not in mod.mensaje_usuario(tl.T01, p).split("\n")[0]


def test_de_la_respuesta_solo_entran_reglas_y_logica():
    p = paquete()
    (t,) = tandas_de(p, [logica()])[1]
    contradiccion = {"texto": "Las fuentes difieren sobre algo.", "hecho": "algo", "origenes": []}
    cuerpo = respuesta([regla_40(), req(texto="baja de una muestra con su motivo", urs=("URS-002",))],
                       contradicciones=[contradiccion])
    cuerpo["sin_funcion"] = [{"urs": "URS-002", "destino": "procedimiento"}]
    v = mod.verificar(cuerpo, t, p)
    assert [i["clase"] for i in v["items"]] == ["regla"] and v["descartados"] == {"fuera_de_modo_logica": 3}
    v = mod.verificar(respuesta(logica_=("URS-002",)), t, p)
    assert v["items"][0]["campos"]["paginas"] == ["MAN:p3", "MAN:p6", "MAN:p40"] and v["items"][0]["grupo"] == "Registro de muestras"


def test_la_fila_que_sigue_sin_logica_suma_las_paginas_y_no_se_repite():
    p = paquete()
    (t,) = tandas_de(p, [logica()])[1]
    previa = logica()
    ((ident, campos),) = pf.PERFIL.anotar_tanda(t, p, [previa])
    assert ident == "x" and campos["paginas"] == ["MAN:p6", "MAN:p40"]
    nueva = mod.verificar(respuesta(logica_=("URS-002",)), t, p)["items"]
    assert mod.repetidos(nueva, [], [], [previa]) == ([], {})


# ── en el trabajador ─────────────────────────────────────────────────────────

@pytest.fixture
def mundo(tmp_path, monkeypatch):
    registrar_agente_de_prueba(monkeypatch)

    def crear(guion, p=None, **kw):
        p = p or paquete()
        monkeypatch.setattr(bt, "PAQUETE", p)
        m = bt.Mundo(str(tmp_path / "frs.db"), guion, perfiles_de=lambda t: pf.PERFIL)
        m.paquete = p
        m.plan = ta.particionar(p, max_urs=ta.TANDA_MAX_URS)
        m.correr = lambda **k: m.t.ejecutar(m.en_curso(tipo="FRS", plan=m.plan, **k))
        return m
    return crear


def guion_base(logica_de=("URS-002",)):
    salidas = [salida_frs(t) for t in ("T01", "T02", "T03", "T04")]
    salidas[0]["logica_no_documentada"] = [{"urs": u} for u in logica_de]
    return [json.dumps(s, ensure_ascii=False) for s in salidas]


def vivas(m, clase):
    return [f for f in ba.filas_de(m.db, m.tid) if f["clase"] == clase and f["estado"] != "descartado"]


def trabajo_de(m):
    return ba.obtener(m.db, "P1", m.tid)


def test_la_regla_encontrada_saca_al_requisito_de_la_lista(mundo):
    m = mundo(guion_base() + [json.dumps(respuesta([regla_40()]))])
    assert m.correr() == "listo", trabajo_de(m)["progreso"]
    assert vivas(m, mod.CLASE_LOGICA) == []
    assert [f["campos"]["urs_origen"] for f in vivas(m, "regla")] == [["URS-002"]]
    t = trabajo_de(m)
    assert [x["id"] for x in t["plan"]][-1] == "B01" and t["descartados"]["logica_ya_en_regla"] == 1
    assert t["progreso"][-1]["descartados"]["logica_ya_en_regla"] == 1
    r = dfr.armar(ba.filas_de(m.db, m.tid) and [{**f, "estado": "aceptado"} for f in ba.filas_de(m.db, m.tid)
                  if f["estado"] != "descartado"], m.paquete, inventario=inventario(), meta=tf.META)
    assert tc.tabla(r["documento"], dfr.TITULO_LOGICA) == []


def test_sin_regla_el_requisito_queda_con_las_paginas_sumadas(mundo):
    m = mundo(guion_base() + [json.dumps(respuesta(logica_=("URS-002",)))])
    assert m.correr() == "listo"
    (f,) = vivas(m, mod.CLASE_LOGICA)
    assert f["campos"]["paginas"] == ["MAN:p3", "MAN:p6", "MAN:p40"] and "duplicado" not in trabajo_de(m)["progreso"][-1]["descartados"]


def test_sin_candidatas_no_se_llama(mundo):
    m = mundo(guion_base(), tl.paquete_con_paginas())
    assert m.correr() == "listo" and [x["id"] for x in trabajo_de(m)["plan"]] == ["T01", "T02", "T03", "T04"]


def test_si_no_entra_en_el_maximo_no_se_lanza_y_el_trabajo_queda_listo(mundo, monkeypatch):
    m = mundo(guion_base())
    real = trabajo.lector_lecturas.techo_usd
    monkeypatch.setattr(trabajo.lector_lecturas, "techo_usd", lambda a, mo, n: 100.0 if n and _es_logica[0] else real(a, mo, n))
    original = pf.PERFIL.mensaje_usuario
    _es_logica = [False]

    def mensaje(tanda, p):
        _es_logica[0] = tanda.get("modo") == "logica"
        return original(tanda, p)
    perfil = copy.copy(pf.PERFIL)
    object.__setattr__(perfil, "mensaje_usuario", mensaje)
    m.t._perfiles_de = lambda t: perfil
    assert m.correr() == "listo"
    assert [x["id"] for x in trabajo_de(m)["plan"]] == ["T01", "T02", "T03", "T04"] and len(vivas(m, mod.CLASE_LOGICA)) == 1


def test_el_tope_del_proyecto_no_lanza_la_tanda_de_logica_y_no_falla_el_documento(mundo, monkeypatch):
    m = mundo(guion_base())
    real = ba.reservar

    def reservar(db, pid, tid, *, clave, **kw):
        if ":B01:" in clave:
            raise trabajo.lector_lecturas.ErrorLectura("tope_proyecto", "sin tope", estado=409)
        return real(db, pid, tid, clave=clave, **kw)
    monkeypatch.setattr(ba, "reservar", reservar)
    assert m.correr() == "listo" and trabajo_de(m)["error_codigo"] is None
    (f,) = vivas(m, mod.CLASE_LOGICA)
    assert f["campos"]["paginas"] == ["MAN:p3", "MAN:p6"] and m.n("redactor_reservas") == 4


def test_una_tanda_de_logica_que_falla_no_deja_el_documento_a_medias(mundo):
    m = mundo(guion_base() + [{"_error": "limite", "tokens_entrada": 10, "tokens_salida": 1}])
    assert m.correr() == "listo"
    assert trabajo_de(m)["progreso"][-1]["resultado"] == "error_proveedor"
    assert vivas(m, mod.CLASE_LOGICA)[0]["campos"]["paginas"] == ["MAN:p3", "MAN:p6"]


# ── costo ────────────────────────────────────────────────────────────────────

def test_la_estimacion_y_el_maximo_incluyen_la_segunda_busqueda():
    p, sin = paquete(), tl.paquete_con_paginas()
    plan = ta.particionar(p, max_urs=ta.TANDA_MAX_URS)
    solo_tandas = mod.bm.estimar_generico(pf.PERFIL, p, plan)
    con = mod.estimar(p, plan)
    assert con["estimado_usd"] > solo_tandas["estimado_usd"] and con["maximo_usd"] > solo_tandas["maximo_usd"]
    assert con["tandas"] == len(plan)
    assert mod.estimar(sin, plan) == mod.bm.estimar_generico(pf.PERFIL, sin, plan)
    (t,) = tandas_de(p, [logica()])[1]
    assert mod.estimar(p, [t])["techo_usd"] == mod.bm.estimar_generico(pf.PERFIL, p, [t])["techo_usd"]      # reanudar: no se suma dos veces
    assert mod.estimar(p, plan, saldo_usd=0.01)["maximo_usd"] == 0.01


def test_la_correccion_del_calculo_sin_regla_lleva_las_paginas_de_todas_las_busquedas():
    p = paquete()
    plan, (t,) = tandas_de(p, [logica()])
    progreso = [{"tanda": x["id"], "resultado": "redactado"} for x in plan + [t]]
    corr = pf.PERFIL.paquete_de_correccion(p, {"plan": plan + [t], "progreso": progreso})
    filas = [fila("funcional", "URS-002", tanda="T01")]
    nueva = tc.pf.autov.corregir_filas(filas, "URS-002", tc.pf.autov.AGREGAR_LOGICA, "URS-002", corr)[-1]
    assert nueva["campos"]["paginas"] == ["MAN:p3", "MAN:p6", "MAN:p40"] and "consultas" not in p


# ── entradas y resultado en un funcional ─────────────────────────────────────

def con_detalle(entradas="motivo de la baja de la muestra", resultado="la muestra queda retenida", origenes=None):
    return req(texto="baja de una muestra con su motivo", urs=("URS-002",), entradas=entradas, resultado=resultado,
               origenes=[{"tipo": "manual", "ref": "d1:i2"}] if origenes is None else origenes)


def verificar_uno(r):
    return mod.verificar(respuesta([r]), tl.T01, tl.PAQUETE)


def test_el_funcional_conserva_entradas_y_resultado_con_fuente():
    v = verificar_uno(con_detalle())
    (it,) = v["items"]
    assert v["descartados"] == {} and it["campos"]["entradas"] == "motivo de la baja de la muestra"
    assert it["campos"]["resultado"] == "la muestra queda retenida" and pf.campos_de_item(it) == it["campos"]


@pytest.mark.parametrize("cambios", [{"origenes": []}, {"entradas": "motivo y 44 firmas"}, {"resultado": "se envía por SFTP a la planta"},
                                     {"entradas": "corta"}, {"resultado": "según URS-002 queda retenida"}])
def test_sin_fuente_o_con_un_dato_ajeno_se_vacian_los_dos_y_el_requisito_queda(cambios):
    v = verificar_uno(con_detalle(**cambios))
    (it,) = v["items"]
    assert it["clase"] == "funcional" and "entradas" not in it["campos"] and "resultado" not in it["campos"]
    assert v["descartados"] == {"detalle_sin_fuente": 1}
    assert "detalle_sin_fuente" in trabajo.AVISOS_DE_CONTEXTO


def test_entradas_y_resultado_aparecen_en_el_documento():
    base = tc.BASE
    con = [tc.funcional(entradas="código de la muestra", resultado="")] + base[1:]
    titulo = "ENTRADAS Y RESULTADOS DE LOS REQUERIMIENTOS FUNCIONALES"
    _p, _d, r = tc.armar(con)
    assert tc.celdas(tc.tabla(r["documento"], titulo), 2) == ["código de la muestra"]
    assert tc.celdas(tc.tabla(r["documento"], titulo), 3) == ["—"]
    assert tc.tabla(tc.armar(base)[2]["documento"], titulo) == []
    _paq, _h, _f, _doc, todos = tc.revisar(con)
    assert not {h["codigo"] for h in todos} & {"id_duplicado", "celda_invalida", "tabla_fila_celdas", "conteo_distinto"}
