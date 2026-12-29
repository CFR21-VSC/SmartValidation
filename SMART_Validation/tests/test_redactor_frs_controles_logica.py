"""FRS: controles sobre la logica a confirmar, el destino «procedimiento» de temas de acceso y los calculos sin regla, cada uno con sus dos
salidas (aplicar la correccion o guardar igual), y el registro de las paginas consultadas. Datos inventados; proveedor simulado."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

import test_redactor_frs_documento as tf  # noqa: E402
import test_redactor_frs_logica as tl  # noqa: E402
from _frs_helper import inventario, req, sembrar_frs, urs_doc  # noqa: E402
from _redactor_helper import sembrar_documento  # noqa: E402
from agentes import redactor_base_autoverificar as av, redactor_base_guardar as gu, redactor_frs_documento as dfr  # noqa: E402
from agentes import redactor_frs_modelo as mod, redactor_frs_raices as rz, redactor_frs_tandas as ta, redactor_perfil_frs as pf  # noqa: E402
from agentes import redactor_frs_urs as fu_urs  # noqa: E402
from test_lector_rutas import auditoria, nuevo, pedir, sql  # noqa: E402
from test_redactor_frs_rutas import aceptar_todo, crear, decidir, esperar, propuesta, rf  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402

A2, A3, A4 = "logica_posible_en_otra_regla", "acceso_a_procedimiento", "calculo_sin_regla"
NUEVOS = {A2, A3, A4}
TEXTOS = {"URS-001": "registrar cada muestra con su código único",
          "URS-002": "calcular el promedio de las réplicas de cada muestra",
          "URS-003": "bloquear la cuenta tras 5 intentos fallidos",
          "URS-NF-001": "conservar los cambios durante 5 años"}
CALCULO = {**TEXTOS, "URS-NF-001": "rechazar los cambios fuera del límite durante 5 años"}      # un critico que pide una decision


def urs_con(textos=TEXTOS):
    d = urs_doc()
    for s in d["secciones"]:
        for f in s.get("filas") or []:
            if isinstance(f, list) and f[0]["text"] in textos:
                f[2] = textos[f[0]["text"]]
    return d


def paquete_con(doc):
    p = tl.paquete_con_paginas()
    p["urs"] = fu_urs.urs_de_documento(doc)
    return p


def fila(clase, urs, ident, texto="registro de cada muestra con su código único", tanda="T01", origenes=(), **campos):
    base = {"urs_origen": list(urs)}
    if clase in ("funcional", "interfaz"):
        base.update({"protocolo": "", "rotulo": "", "notificacion": ""})
    if clase == "regla":
        base.update({"protocolo": "", "rotulo": "Promedio de réplicas", "notificacion": "", "entradas": "réplicas de cada muestra",
                     "resultado": "promedio de la muestra"})
    base.update(campos)
    return {"id": ident, "tanda": tanda, "orden": 1, "clase": clase, "grupo": "Registro de muestras", "texto": texto,
            "origenes": [dict(o) for o in origenes], "campos": base, "estado": "aceptado", "confirmado": {}}


def funcional(ident="f1", urs=("URS-001",), **kw):
    return fila("funcional", urs, ident, **kw)


def regla(urs=("URS-001",), ident="g1"):
    return fila("regla", urs, ident, texto="se promedian las réplicas de cada muestra antes de informar",
                origenes=[{"tipo": "pagina", "ref": "MAN:p3"}])


def logica(urs="URS-002", ident="l1", paginas=("MAN:p6",)):
    return fila("logica_no_documentada", (urs,), ident, texto=TEXTOS[urs], paginas=list(paginas))


def destino(urs="URS-003", ident="s1", a="procedimiento"):
    return fila("sin_funcion", (urs,), ident, texto=TEXTOS[urs], destino=a)


def armar(items, doc=None):
    doc = doc or urs_con()
    paquete = paquete_con(doc)
    r = dfr.armar(items, paquete, inventario=inventario(), meta=tf.META)
    return paquete, doc, r


def revisar(items, doc=None):
    paquete, doc, r = armar(items, doc)
    hs, fixes = av.verificar(pf.PERFIL, r["documento"], paquete=paquete, inventario=inventario(), items=items, ids=r["ids"],
                             documentos={"URS": doc})
    return paquete, {(h["codigo"], h["donde"]) for h in hs if h["codigo"] in NUEVOS}, fixes, r["documento"], hs


def corregir(paquete, items, fixes, clave):
    return av.aplicar_items(items, fixes[clave]["aplicar"], paquete, pf.PERFIL)


def tabla(doc, titulo):
    return next((s["filas"] for s in doc["secciones"] if s.get("titulo") == titulo), [])


def celdas(filas, k):
    return [f[k]["text"] if isinstance(f[k], dict) else f[k] for f in filas]


BASE = [funcional(), funcional("f2", ("URS-002",), texto="baja de una muestra con su motivo"), funcional("f3", ("URS-NF-001",))]


# ── raices ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("texto", ["gestionar los Roles de cada operador", "pedir una CONTRASEÑA nueva", "cerrar las sesiones inactivas",
                                   "autenticar al operador", "conservar la pista de auditoría", "llevar el registro de los cambios",
                                   "bloquear la cuenta del operador", "restringir el acceso"])
def test_temas_de_acceso(texto):
    assert rz.trata_de_acceso(texto)


@pytest.mark.parametrize("texto", ["rotular cada envase", "imprimir el perfilado del lote", "cambiar el color del bloque", "firmeza del comprimido"])
def test_temas_que_no_son_de_acceso(texto):
    assert not rz.trata_de_acceso(texto)


@pytest.mark.parametrize("texto", ["Calcular el total", "aplicar la fórmula del lote", "promediar las lecturas", "corregir por humedad",
                                   "aplicar la corrección por peso", "redondear a dos decimales", "avisar al superar el umbral",
                                   "respetar los límites", "fuera de tolerancia", "según el criterio de aceptación", "rechazar el lote",
                                   "validar de forma automática el ingreso", "validación automática del lote"])
def test_temas_de_calculo_o_decision(texto):
    assert rz.trata_de_calculo(texto)


@pytest.mark.parametrize("texto", ["registrar cada muestra", "llevar acciones correctivas", "validar el diseño con QA", "delimitar el área",
                                   "enviar el aviso de baja"])
def test_temas_que_no_son_de_calculo(texto):
    assert not rz.trata_de_calculo(texto)


def test_la_afinidad_es_conservadora():
    urs = TEXTOS["URS-002"]
    assert rz.afinidad(urs, "se promedian las réplicas de cada muestra") == 3
    assert rz.afinidad(urs, "se registra cada muestra") == 0                          # una sola raiz en comun no alcanza
    assert rz.afinidad("calcular el promedio de las réplicas", "el sistema permite los datos del usuario") == 0
    largo = "calcular el promedio de las réplicas, el desvío, la recta, la pendiente, el intercepto y el coeficiente de cada curva"
    assert rz.afinidad(largo, "se promedian las réplicas de cada curva") == 0          # tres de muchas tampoco


# ── A1. textos ───────────────────────────────────────────────────────────────

def test_la_logica_a_confirmar_no_manda_al_proveedor():
    _p, _d, r = armar(BASE + [logica()])
    t = next(s for s in r["documento"]["secciones"] if s.get("titulo") == dfr.TITULO_LOGICA)
    textos = t["intro"] + " " + " ".join(f[4] for f in t["filas"])
    assert "proveedor" not in textos.lower()
    assert t["filas"][0][4] == "Confirmar en el manual completo o verificar el comportamiento en la prueba OQ"
    assert "confirmarse en el manual completo o verificarse el comportamiento en la prueba OQ" in t["intro"]


# ── A2. logica posible en otra regla ─────────────────────────────────────────

def test_la_logica_afin_a_una_regla_de_otro_urs_se_informa_y_se_puede_vincular():
    items = BASE + [regla(), logica()]
    paquete, hs, fixes, _doc, _todos = revisar(items)
    assert hs == {(A2, "URS-002.regla-1")}
    nuevas = corregir(paquete, items, fixes, (A2, "URS-002.regla-1"))
    assert [i["id"] for i in nuevas] == ["f1", "f2", "f3", "g1"] and items[-1]["id"] == "l1"      # no muta la entrada
    assert nuevas[-1]["campos"]["urs_origen"] == ["URS-001", "URS-002"] and items[-2]["campos"]["urs_origen"] == ["URS-001"]
    assert av.aplicar_items(nuevas, fixes[(A2, "URS-002.regla-1")]["aplicar"], paquete, pf.PERFIL) == nuevas      # repetir no duplica
    _p, hs2, _f, doc, _t = revisar(nuevas)
    assert hs2 == set() and tabla(doc, dfr.TITULO_LOGICA) == []
    assert celdas(tabla(doc, dfr.TITULO_REGLAS), 4) == ["URS-001 | URS-002"]


def test_la_logica_sin_afinidad_o_de_un_urs_que_la_regla_ya_cita_no_se_informa():
    assert revisar(BASE + [regla(), logica("URS-001")])[1] == set()
    assert revisar(BASE + [regla(("URS-002",)), logica()])[1] == set()
    assert revisar(BASE + [logica()])[1] == set()
    textos = {**TEXTOS, "URS-002": "dar de baja una muestra con su motivo"}
    assert revisar(BASE + [regla(), logica()], urs_con(textos))[1] == set()


def test_si_el_urs_no_entra_en_la_regla_solo_queda_guardar_igual(monkeypatch):
    monkeypatch.setattr(mod, "URS_MAX", 1)
    _p, hs, fixes, _d, _t = revisar(BASE + [regla(), logica()])
    assert hs == {(A2, "URS-002.regla-1")} and (A2, "URS-002.regla-1") not in fixes


# ── A3. acceso a procedimiento ───────────────────────────────────────────────

def test_un_tema_de_acceso_a_procedimiento_se_informa_con_cualquier_criticidad():
    items = BASE + [destino()]
    paquete, hs, fixes, _doc, _t = revisar(items)
    assert hs == {(A3, "URS-003")}                                        # URS-003 es de criticidad media
    nuevas = corregir(paquete, items, fixes, (A3, "URS-003"))
    assert [i["id"] for i in nuevas] == ["f1", "f2", "f3"]
    assert av.aplicar_items(nuevas, fixes[(A3, "URS-003")]["aplicar"], paquete, pf.PERFIL) == nuevas
    _p, hs2, _f, doc, todos = revisar(nuevas)
    assert hs2 == set() and tabla(doc, dfr.TITULO_SIN_FUNCION) == []
    assert any("URS-003" in f[2] for f in tabla(doc, dfr.TITULO_CRITERIOS) if f[2].startswith("Pendiente:"))


def test_sin_destino_el_urs_obligatorio_lo_toma_el_control_de_urs_sin_frs():
    items = [funcional(), funcional("f3", ("URS-NF-001",)), destino("URS-002")]
    textos = {**TEXTOS, "URS-002": "asignar el permiso de baja"}
    paquete, hs, fixes, _doc, _t = revisar(items, urs_con(textos))
    assert (A3, "URS-002") in hs
    _p, _h2, _f, _d, todos = revisar(corregir(paquete, items, fixes, (A3, "URS-002")), urs_con(textos))
    assert {"codigo": "urs_obligatorio_sin_frs", "donde": "URS-002"} in todos


def test_otro_destino_u_otro_tema_no_se_informan():
    assert revisar(BASE + [destino(a="infraestructura")])[1] == set()
    textos = {**TEXTOS, "URS-003": "archivar el informe impreso"}
    assert revisar(BASE + [destino()], urs_con(textos))[1] == set()


# ── A4. calculo sin regla ────────────────────────────────────────────────────

def test_un_critico_de_calculo_sin_regla_ni_logica_se_informa_y_pasa_a_confirmar():
    items = BASE
    paquete, hs, fixes, _doc, _t = revisar(items, urs_con(CALCULO))
    assert hs == {(A4, "URS-NF-001")}
    nuevas = corregir(paquete, items, fixes, (A4, "URS-NF-001"))
    assert len(nuevas) == 4 and len(items) == 3
    agregada = nuevas[-1]
    assert agregada["clase"] == "logica_no_documentada" and agregada["campos"]["urs_origen"] == ["URS-NF-001"]
    assert pf.campos_de_item(agregada) == agregada["campos"]
    assert av.aplicar_items(nuevas, fixes[(A4, "URS-NF-001")]["aplicar"], paquete, pf.PERFIL) == nuevas      # repetir no duplica
    _p, hs2, _f, doc, todos = revisar(nuevas, urs_con(CALCULO))
    assert hs2 == set() and celdas(tabla(doc, dfr.TITULO_LOGICA), 0) == ["URS-NF-001"]
    # probar un critico sin saber su logica lo sigue decidiendo la persona (control que ya existia)
    assert {"codigo": "critico_con_logica_no_documentada", "donde": "URS-NF-001"} in todos


def test_las_paginas_del_agregado_son_las_de_su_tanda_solo_si_la_tanda_respondio():
    doc = urs_con(CALCULO)
    paquete = paquete_con(doc)
    tanda = next(t for t in ta.particionar(paquete, max_urs=ta.TANDA_MAX_URS) if "URS-NF-001" in t["items"])
    esperadas = ta.contexto_de_tanda(tanda, paquete, por_citas=True)["paginas"]
    assert esperadas
    respondio = [funcional(), funcional("f3", ("URS-NF-001",), tanda=tanda["id"])]
    _p, _h, fixes, _d, _t = revisar(respondio, doc)
    nuevas = corregir(paquete, respondio, fixes, (A4, "URS-NF-001"))
    assert nuevas[-1]["campos"]["paginas"] == esperadas
    sin = [funcional()]
    _p, _h, fixes, _d, _t = revisar(sin, doc)
    nuevas = corregir(paquete, sin, fixes, (A4, "URS-NF-001"))
    assert "paginas" not in nuevas[-1]["campos"]


def test_no_criticos_y_criticos_con_regla_logica_o_destino_no_se_informan():
    textos = {**TEXTOS, "URS-002": "calcular el total", "URS-003": "rechazar el ingreso"}
    assert revisar(BASE, urs_con(textos))[1] == set()                      # calculo en URS alto y medio: no
    doc = urs_con(CALCULO)
    assert revisar(BASE + [regla(("URS-NF-001",))], doc)[1] == set()
    assert revisar(BASE + [logica("URS-NF-001")], doc)[1] == set()
    assert revisar(BASE[:2] + [destino("URS-NF-001")], doc)[1] == set()


# ── A6. paginas consultadas ──────────────────────────────────────────────────

def test_la_pagina_que_entro_recortada_se_marca():
    doc = urs_con()
    paquete = paquete_con(doc)
    paquete["documentos"][0]["paginas"] = [{"n": 3, "texto": "corta"}, {"n": 6, "texto": "palabra " * 2000}]
    r = dfr.armar(BASE + [logica(paginas=("MAN:p3", "MAN:p6"))], paquete, inventario=inventario(), meta=tf.META)
    assert tabla(r["documento"], dfr.TITULO_LOGICA)[0][3] == "MAN:p3, MAN:p6 (parcial)"


def _repesca_de(paquete, urs_id):
    (t,) = ta.repesca([{"id": urs_id}], paquete, ta.particionar(paquete, max_urs=ta.TANDA_MAX_URS), max_urs=ta.TANDA_MAX_URS)
    return t


def test_en_repesca_la_fila_de_logica_nueva_suma_las_paginas_de_las_dos_tandas(monkeypatch):
    paquete = tl.PAQUETE
    original = ta.contexto_de_tanda(tl.T01, paquete, por_citas=True)["paginas"]
    real = ta.contexto_de_tanda

    def con_otra(tanda, pq, por_citas=False):
        r = real(tanda, pq, por_citas=por_citas)
        return {**r, "paginas": ["MAN:p30"]} if tanda["id"].startswith("R") else r
    monkeypatch.setattr(mod.tf, "contexto_de_tanda", con_otra)
    (it,) = tl.ver(logica=[{"urs": "URS-002"}], tanda=_repesca_de(paquete, "URS-002"))["items"]
    assert it["campos"]["paginas"] == original + ["MAN:p30"]


def test_la_repesca_suma_sus_paginas_a_la_fila_que_ya_estaba_y_una_tanda_comun_no():
    paquete = tl.PAQUETE
    previa = logica(paginas=("MAN:p30",))
    repesca = _repesca_de(paquete, "URS-002")
    esperadas = ["MAN:p30"] + [p for p in ta.contexto_de_tanda(repesca, paquete, por_citas=True)["paginas"] if p != "MAN:p30"]
    ((fid, campos),) = pf.PERFIL.anotar_tanda(repesca, paquete, [previa, logica("URS-001", "l2")])
    assert fid == "l1" and campos == {**previa["campos"], "paginas": esperadas} and previa["campos"]["paginas"] == ["MAN:p30"]
    assert pf.PERFIL.anotar_tanda(repesca, paquete, [{**previa, "campos": campos}]) == []          # repetir no duplica
    assert pf.PERFIL.anotar_tanda(tl.T01, paquete, [previa]) == []


# ── salidas en el servidor ───────────────────────────────────────────────────

def _guion():
    t01 = [req(), req(texto="baja de una muestra con su motivo", urs=("URS-002",)),
           req("regla", "se promedian las réplicas de cada muestra antes de informar", ("URS-001",),
               [{"tipo": "manual", "ref": "{DOC}:aaaa000000000001"}], rotulo="Promedio de réplicas", entradas="réplicas de cada muestra",
               resultado="promedio de la muestra")]
    vacia = {"requisitos": [], "sin_funcion": [], "logica_no_documentada": []}
    return [{**vacia, "requisitos": t01, "logica_no_documentada": [{"urs": "URS-002"}]},
            {**vacia, "sin_funcion": [{"urs": "URS-003", "destino": "procedimiento"}]},
            {**vacia, "requisitos": [req(texto="conservación de los cambios durante 5 años", urs=("URS-NF-001",))]},
            {**vacia, "requisitos": [req(texto="respuesta de cada consulta en menos de 2 segundos", urs=("URS-NF-002",))]}]


@pytest.fixture(scope="module")
def srv():
    yield from _fixture(_guion())


def _listo(s):
    pid = nuevo(s)
    sembrar_frs(s, pid, urs=False)
    sembrar_documento(s, pid, "URS", urs_con(CALCULO))
    tid = crear(s, pid)
    assert esperar(s, pid, tid)["estado"] == "listo"
    filas = propuesta(s, pid, tid)["filas"]
    for f in filas:
        if f["clase"] == "sin_funcion":
            r = decidir(s, pid, tid, [f["id"]], confirmar={"destino": "procedimiento"})
            assert r.status_code == 200, r.text
    aceptar_todo(s, pid, tid)
    return pid, tid, len(filas)


def _guardar(s, pid, tid, total, **cuerpo):
    return pedir(s, "adm_a", "POST", rf(pid, f"trabajos/{tid}/guardar"), json={"confirmo_total": total, **cuerpo})


def _guardado(s, pid):
    f = sql(s, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (pid,))
    return json.loads(f[0]["json_data"]) if f else None


def _asientos(s, pid):
    acciones = [a["action"] for a in auditoria(s, pid)]
    return acciones.count("redactor_frs_autoverificacion_corregida"), acciones.count("redactor_frs_autoverificacion_aceptada")


def test_aplicar_las_correcciones_escribe_una_vez_y_asienta_una_vez(srv):
    s = srv
    pid, tid, total = _listo(s)
    r = _guardar(s, pid, tid, total)
    assert r.status_code == 422, r.text
    hallazgos = r.json()["hallazgos"]
    con = {h["codigo"]: h for h in hallazgos if "correccion" in h}
    assert set(con) == NUEVOS, hallazgos
    lista = [{"codigo": h["codigo"], "donde": h["donde"]} for h in con.values()]
    r = _guardar(s, pid, tid, total, corregir=lista)
    assert r.status_code == 422, r.text
    quedan = r.json()["hallazgos"]
    assert [(h["codigo"], h["donde"]) for h in quedan] == [("critico_con_logica_no_documentada", "URS-NF-001")]
    assert _guardado(s, pid) is None and _asientos(s, pid) == (0, 0)
    r = _guardar(s, pid, tid, total, corregir=lista, autoverificacion_aceptada=[{"codigo": h["codigo"], "donde": h["donde"]} for h in quedan])
    assert r.status_code == 200, r.text
    doc = _guardado(s, pid)
    assert celdas(tabla(doc, dfr.TITULO_REGLAS), 4) == ["URS-001 | URS-002"]
    assert celdas(tabla(doc, dfr.TITULO_LOGICA), 0) == ["URS-NF-001"] and tabla(doc, dfr.TITULO_SIN_FUNCION) == []
    assert _asientos(s, pid) == (1, 1)
    r = _guardar(s, pid, tid, total, corregir=lista)
    assert r.status_code == 409 and r.json()["reason"] == "ya_guardado"
    assert _asientos(s, pid) == (1, 1)


def test_guardar_igual_deja_todo_como_estaba_y_registrado(srv):
    s = srv
    pid, tid, total = _listo(s)
    lista = [{"codigo": h["codigo"], "donde": h["donde"]} for h in _guardar(s, pid, tid, total).json()["hallazgos"]]
    assert NUEVOS <= {h["codigo"] for h in lista}
    r = _guardar(s, pid, tid, total, autoverificacion_aceptada=lista)
    assert r.status_code == 200, r.text
    doc = _guardado(s, pid)
    assert celdas(tabla(doc, dfr.TITULO_LOGICA), 0) == ["URS-002"] and celdas(tabla(doc, dfr.TITULO_REGLAS), 4) == ["URS-001"]
    assert celdas(tabla(doc, dfr.TITULO_SIN_FUNCION), 0) == ["URS-003"]
    assert NUEVOS <= {h["codigo"] for h in doc["autoverificacion_aceptada"]}
    assert _asientos(s, pid) == (0, 1)
    assert _guardar(s, pid, tid, total, autoverificacion_aceptada=lista).status_code == 409 and _asientos(s, pid) == (0, 1)


def test_una_correccion_destapada_por_otra_tambien_se_aplica():
    """Al pasar un calculo a «a confirmar» puede aparecer su regla candidata: si la persona pide tambien esa correccion, se aplica."""
    textos = {**TEXTOS, "URS-NF-001": "calcular el promedio de las réplicas de cada muestra"}
    doc_urs = urs_con(textos)
    items = BASE + [funcional("f4", ("URS-NF-002",)), funcional("f5", ("URS-003",)), regla()]
    paquete, hs, fixes, _doc, _t = revisar(items, doc_urs)
    assert hs == {(A4, "URS-NF-001")}
    agregadas = corregir(paquete, items, fixes, (A4, "URS-NF-001"))
    assert (A2, "URS-NF-001.regla-1") in revisar(agregadas, doc_urs)[1]

    class Db:
        pass
    escrito, asientos = {}, []
    filas = copy.deepcopy(items)
    mp = pytest.MonkeyPatch()
    mp.setattr(gu.alm, "obtener", lambda *a: {"guardado_en": None, "estado": "listo", "modo": "nuevo", "huella_fuentes": "h", "id": "t1"})
    mp.setattr(gu.alm, "filas_de", lambda *a: filas)
    mp.setattr(gu.alm, "huella_revision", lambda *a, **k: "r")
    mp.setattr(gu.alm, "pendientes_de_confirmar", lambda *a, **k: {})
    mp.setattr(gu.alm, "marcar_guardado", lambda *a, **k: None)
    mp.setattr(gu.fu, "huella_paquete", lambda p: "h")
    mp.setattr(gu.rfu, "tabla_disponible", lambda: False)

    def escribir(db, pid, tipo, documento, expected_rev=None):
        escrito["doc"] = documento
        return {"ok": True, "rev": 1, "code": "FRS-P1", "created": True}
    perfil = copy.copy(pf.PERFIL)
    object.__setattr__(perfil, "frenan_al_guardar", ())
    try:
        kw = dict(confirmo_total=len(filas), leer_documentos=lambda *a: {"URS": doc_urs}, leer_fuentes=lambda *a: {"ok": True, "paquete": paquete},
                  leer_documento=lambda *a: None, calcular_pack=lambda *a: (200, {"idInventory": inventario()}),
                  analizar=lambda *a: {}, diferencias=lambda *a: {}, escribir=escribir,
                  auditar=lambda db, u, accion, p, texto: asientos.append(accion),
                  meta_de=lambda *a: tf.META)
        lista = [(A4, "URS-NF-001"), (A2, "URS-NF-001.regla-1")]
        r = gu.guardar(Db(), perfil, "p", "t1", "u", "ip", corregir=lista, **kw)
    finally:
        mp.undo()
    assert r["ok"], r
    assert celdas(tabla(escrito["doc"], dfr.TITULO_REGLAS), 4) == ["URS-001 | URS-NF-001"] and tabla(escrito["doc"], dfr.TITULO_LOGICA) == []
    assert asientos.count("redactor_frs_autoverificacion_corregida") == 1
