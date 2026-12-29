"""Numeracion de las secciones y subsecciones de los documentos que arman los redactores (URS, HLRA y FRS), con la misma regla que el
renderer (agentes/numeracion_secciones.py). Documentos armados por el codigo, no escritos a mano; datos inventados.
Tambien escribe los JSON que lee la prueba de Node con el renderer real (tests/ui/urs-generado.test.cjs, hlra-generado.test.cjs y
frs-generado.test.cjs)."""
import copy
import json
import os
import sys
import tempfile

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from agentes import numeracion_secciones as nu, redactor_frs_documento as fdo, redactor_frs_modelo as fmod, redactor_hlra_documento as hdo  # noqa: E402
from agentes import redactor_urs_documento as udo  # noqa: E402
import _sello_generado as _sello  # noqa: E402
import test_redactor_frs_documento as tf  # noqa: E402
import test_redactor_hlra_documento as th  # noqa: E402
import test_redactor_urs_documento as tu  # noqa: E402


def verificar(doc):
    """N.M de cada subtitulo: N es la seccion que lo contiene y las M van 1, 2, 3... por seccion, sin saltos ni repetidos."""
    por_seccion = {}
    for contenedor, texto in nu.subtitulos_de(doc):
        partes = nu.partes_de_subtitulo(texto)
        assert partes is not None, f"subtitulo sin N.M: {texto!r}"
        assert contenedor is not None and partes[0] == contenedor, f"{texto!r} cuelga de la seccion {contenedor}"
        por_seccion.setdefault(contenedor, []).append(partes[1])
    for n, ms in por_seccion.items():
        assert ms == list(range(1, len(ms) + 1)), f"seccion {n}: {ms}"
    return por_seccion


# ── la regla ────────────────────────────────────────────────────────────────

def test_la_regla_es_la_del_renderer():
    secs = [{"tipo": "texto", "titulo": "A"}, {"tipo": "subseccion", "titulo": "1.1 x"}, {"tipo": "tabla"},
            {"tipo": "caja-nota", "titulo": "B"}, {"tipo": "tabla", "titulo": "C", "numero": None},
            {"tipo": "tabla-firmas-final", "titulo": "X"}, {"tipo": "tabla", "titulo": "D"}, {"tipo": "tabla", "titulo": "E", "numero": 9},
            {"tipo": "tabla", "titulo": "F"}]
    assert [n for _s, n in nu.secciones_numeradas(secs, "URS")] == [1, None, None, 2, None, 3, 9, 10]
    assert [n for _s, n in nu.secciones_numeradas(secs, "AEX")] == [1, None, None, 2, None, 3, 4, 9, 10]
    assert nu.numero_por_titulo(secs, "D") == 3 and nu.partes_de_subtitulo("5.12 Algo") == (5, 12) and nu.partes_de_subtitulo("Algo") is None


# ── URS ─────────────────────────────────────────────────────────────────────

def _urs(reqs, gamp="4", **kw):
    p = copy.deepcopy(tu.PAQUETE)
    p["gamp"] = gamp
    return udo.armar(reqs, p, inventario=kw.pop("inventario", tu.inv()), base=kw.pop("base", None), meta=tu.META, puntos=kw.pop("puntos", None))["documento"]


FUNC = [tu.rq("r1"), tu.rq("r2", "dar de baja una muestra con su motivo", origenes=[{"tipo": "manual", "ref": "d1:b"}]),
        tu.rq("r3", "registrar cada acceso al sistema", grupo="Accesos", origenes=[{"tipo": "manual", "ref": "d2:c"}]),
        tu.rq("r4", "consultar una muestra por su código", grupo="Reportes", tipo="D")]
NF = [tu.nf("n1"), tu.nf("n2", "conservar la información durante el plazo legal", tema="auditoria")]
FUERA = [tu.rq("f1", "exportar los reportes mensuales al formato definido", grupo="Reportes", fuera=True)]
PUNTOS = [{"texto": "Las fuentes difieren sobre el código de cada muestra recibida",
           "origenes": [{"tipo": "manual", "ref": "d1:a"}, {"tipo": "manual", "ref": "d2:c"}]}]


def casos_urs():
    return {"gamp3_completo": _urs(FUNC + NF + FUERA, "3"), "gamp4_completo": _urs(FUNC + NF + FUERA, "4"),
            "gamp5_completo": _urs(FUNC + NF + FUERA, "5"), "sin_no_funcionales": _urs(FUNC), "con_fuera_sin_nf": _urs(FUNC + FUERA),
            "solo_no_funcionales": _urs(NF), "con_puntos_abiertos": _urs(FUNC + NF + FUERA, "4", puntos=PUNTOS)}


@pytest.mark.parametrize("nombre", list(casos_urs()))
def test_urs_nuevo_los_subtitulos_cuelgan_de_su_seccion(nombre):
    doc = casos_urs()[nombre]
    por = verificar(doc)
    assert {2, 5} <= set(por) and por[5] == [1, 2, 3] and por[2] == [1, 2]
    n_func = nu.numero_por_titulo(doc, udo.TITULO_FUNCIONALES)
    assert n_func == 7 and nu.numero_por_titulo(doc, udo.TITULO_NO_FUNCIONALES) == 8
    texto = json.dumps(doc, ensure_ascii=False)
    assert "\x00" not in texto and "\\u0000" not in texto
    assert f"sección {n_func}" in texto
    if nombre != "solo_no_funcionales":
        assert 7 in por


def test_urs_agregar_sobre_un_urs_existente():
    base = tu.base_con_7_y_una_fuera()
    verificar(base)
    # agregar a las tablas existentes, con un modulo nuevo y requisitos fuera de alcance (se inserta otra tabla)
    out = _urs([tu.rq("a1", "registrar la baja de usuarios", grupo="Usuarios"), tu.rq("a2", "controlar el acceso", grupo="Accesos",
                origenes=[{"tipo": "manual", "ref": "d2:c"}]), tu.rq("a3", "exportar los reportes semanales", grupo="Reportes", fuera=True)],
               base=base, inventario=tu.inv("URS-009"))
    verificar(out)
    # un URS existente que no tiene tabla de no funcionales: se crea al final y sus grupos cuelgan de su numero real
    sin_nf = copy.deepcopy(base)
    out2 = _urs([tu.nf("m1"), tu.nf("m2", "conservar la información durante el plazo legal"), tu.rq("m3", "registrar otra operación"),
                 tu.rq("m4", "otra operación fuera", grupo="Reportes", fuera=True)], base=sin_nf, inventario=tu.inv("URS-009"))
    por = verificar(out2)
    n_nf = nu.numero_por_titulo(out2, udo.TITULO_NO_FUNCIONALES)
    assert n_nf in por and por[n_nf] == [1]
    # el numero real de la tabla se calcula con la estructura FINAL: la tabla fuera de alcance que se inserta antes no lo corre
    assert nu.numero_por_titulo(out2, udo.TITULO_FUERA_AGREGADOS) is not None


def test_urs_agregar_donde_la_tabla_esta_en_otra_posicion():
    """Un URS cuya tabla de funcionales no es la 7 (se le agrego una seccion antes): el grupo nuevo cuelga de la posicion real."""
    base = tu.base_con_7_y_una_fuera()
    base["secciones"].insert(0, {"tipo": "texto", "titulo": "ANTECEDENTES", "contenido": "x"})
    out = _urs([tu.rq("z1", "registrar una operación nueva", grupo="Calidad")], base=base, inventario=tu.inv("URS-009"))
    n = nu.numero_por_titulo(out, udo.TITULO_FUNCIONALES)
    nuevos = [f["subheader"] for f in next(s for s in out["secciones"] if s.get("titulo") == udo.TITULO_FUNCIONALES)["filas"]
              if isinstance(f, dict) and "Calidad" in f["subheader"]]
    assert n == 8 and nuevos and nuevos[0].startswith("8.")


def test_la_referencia_al_gap_usa_la_seccion_real_del_hlra():
    doc = _urs([tu.rq("r1", "x registrar", nota="GAP-002"), tu.rq("r2", "otro registrar", grupo="Accesos")])
    assert "HLRA §13 GAP-002" in json.dumps(doc, ensure_ascii=False)
    p = copy.deepcopy(tu.PAQUETE)
    p["hlra"]["gaps"][0].pop("seccion")
    d = udo.armar([tu.rq("r1", "x registrar", nota="GAP-002")], p, inventario=tu.inv(), base=None, meta=tu.META)["documento"]
    texto = json.dumps(d, ensure_ascii=False)
    assert "HLRA GAP-002" in texto and "§10" not in texto


# ── HLRA ────────────────────────────────────────────────────────────────────

def _hlra(items=None, gamp="4", **pq):
    return th.armar(items, gamp=gamp, **pq)["documento"]


def items_con(n_brechas):
    its = th.items_base(n_brechas)
    return its


def casos_hlra():
    sin_excluido = [i for i in th.items_base(1) if i["clase"] != "alcance_excluido"]
    return {"gamp3": _hlra(th.items_base(1), "3", ppq="Opcional"), "gamp4": _hlra(), "gamp5": _hlra(gamp="5"), "sin_brechas": _hlra(th.items_base(0)),
            "tres_brechas": _hlra(th.items_base(3)), "sin_alcance_excluido": _hlra(sin_excluido), "gamp5_sin_brechas": _hlra(th.items_base(0), "5")}


@pytest.mark.parametrize("nombre", list(casos_hlra()))
def test_hlra_los_subtitulos_cuelgan_de_alcance(nombre):
    doc = casos_hlra()[nombre]
    assert verificar(doc) == {2: [1, 2]}
    assert nu.numero_por_titulo(doc, "ALCANCE") == 2


def test_hlra_con_brechas_corren_las_secciones_siguientes_y_el_urs_cita_la_real():
    doc = casos_hlra()["tres_brechas"]
    nums = {s.get("id") or s.get("titulo"): n for s, n in nu.secciones_numeradas(doc)}
    assert [nums[f"GAP-00{k}"] for k in (1, 2, 3)] == [13, 14, 15] and nums["ESTRATEGIA DE VALIDACIÓN"] == 16
    from agentes import redactor_urs_fuentes as fu
    assert [g["seccion"] for g in fu.hlra_de_documento(doc)["gaps"]] == [13, 14, 15]


# ── FRS ─────────────────────────────────────────────────────────────────────

def _items_con_error():
    """Los items del escenario mas un manejo de errores (que agrega la seccion 9 antes de los criterios)."""
    from _frs_helper import req
    nuevo = fmod.verificar({"requisitos": [req("error", "bloqueo de la sesión y aviso al usuario del motivo", ("URS-003",), rotulo="Sesión vencida",
                                                notificacion="Al usuario, en pantalla")]}, tf.TANDAS[1], tf.PAQUETE)["items"]
    assert len(nuevo) == 1
    return tf.items_escenario() + [{**nuevo[0], "id": "filaerr", "orden": 9, "estado": "aceptado"}]


def _items_con_destino():
    """El escenario con el URS de accesos cerrado sin FRS (agrega la tabla de destinos antes de los criterios)."""
    destino = {"id": "filadest", "tanda": "T02", "orden": 0, "clase": "sin_funcion", "grupo": "Accesos", "texto": "texto del URS", "origenes": [],
               "campos": {"urs_origen": ["URS-003"], "destino": "proveedor"}, "confirmado": {"destino": "proveedor"}, "estado": "aceptado"}
    return [i for i in tf.items_escenario() if i["tanda"] != "T02"] + [destino]


def _items_con_logica():
    """El escenario mas un calculo (con la pagina que lo describe) y un URS con logica no documentada: agrega las dos tablas nuevas."""
    regla = {"id": "filaregla", "tanda": "T01", "orden": 8, "clase": "regla", "grupo": "Cálculos y reglas",
             "texto": "se toma el prefijo del sector y se le agrega un correlativo", "origenes": [{"tipo": "manual", "ref": "d1:i1"}],
             "campos": {"urs_origen": ["URS-001"], "protocolo": "", "rotulo": "Código de muestra", "notificacion": "",
                        "entradas": "prefijo del sector y correlativo", "resultado": "código único de la muestra"}, "estado": "aceptado"}
    logica = {"id": "filalogica", "tanda": "T01", "orden": 9, "clase": "logica_no_documentada", "grupo": "Registro de muestras",
              "texto": "texto del URS", "origenes": [], "campos": {"urs_origen": ["URS-002"]}, "estado": "aceptado"}
    return tf.items_escenario() + [regla, logica]


def casos_frs():
    sin_if = [i for i in tf.items_escenario() if i["clase"] != "interfaz"]
    solo_func = [i for i in tf.items_escenario() if i["clase"] == "funcional"]
    p5 = tf.paquete_frs(gamp="5")
    return {"gamp4_completo": tf.armar()["documento"], "gamp5_completo": tf.armar(paquete=p5)["documento"],
            "sin_interfaces": tf.armar(items=sin_if)["documento"], "con_errores": tf.armar(items=_items_con_error())["documento"],
            "solo_funcionales": tf.armar(items=solo_func)["documento"],
            "con_destinos": tf.armar(items=_items_con_destino())["documento"],
            "con_logica": tf.armar(items=_items_con_logica())["documento"],
            "con_puntos_abiertos": tf.armar(puntos=[{"texto": "Las fuentes difieren sobre el motivo que exige la baja de una muestra",
                                                    "origenes": [{"tipo": "manual", "ref": "d1:i1"}, {"tipo": "manual", "ref": "d1:i2"}]}])["documento"]}


@pytest.mark.parametrize("nombre", list(casos_frs()))
def test_frs_los_subtitulos_cuelgan_de_su_seccion(nombre):
    doc = casos_frs()[nombre]
    por = verificar(doc)
    sin_accesos = nombre == "con_destinos"             # esa variante cierra sin FRS el unico URS del grupo «Accesos»
    assert por[2] == [1, 2] and por[6] == list(range(1, 4 if sin_accesos else 5))       # Registro de muestras, Accesos, Auditoría y Desempeño (los URS no funcionales)
    assert nu.numero_por_titulo(doc, fdo.TITULO_FUNCIONALES) == 6
    texto = json.dumps(doc, ensure_ascii=False)
    assert "\x00" not in texto and "\\u0000" not in texto
    assert "6.1 Registro de muestras" in texto and f"6.{3 if sin_accesos else 4} Desempeño" in texto


def test_frs_las_secciones_de_reglas_y_logica_corren_la_numeracion():
    nums = {s.get("titulo"): n for s, n in nu.secciones_numeradas(casos_frs()["con_logica"])}
    assert [nums[fdo.TITULO_DESEMPENO], nums[fdo.TITULO_REGLAS], nums[fdo.TITULO_LOGICA], nums[fdo.TITULO_CRITERIOS], nums["REFERENCIAS"]] == [8, 9, 10, 11, 12]


def test_frs_las_secciones_opcionales_corren_la_numeracion_sin_saltos():
    casos = casos_frs()
    titulos = lambda d: [t for t in (s.get("titulo") for s in d["secciones"]) if t]    # noqa: E731
    nums = lambda d: {s.get("titulo"): n for s, n in nu.secciones_numeradas(d)}          # noqa: E731
    base, err, sin_if = nums(casos["gamp4_completo"]), nums(casos["con_errores"]), nums(casos["sin_interfaces"])
    assert base[fdo.TITULO_DESEMPENO] == 8 and base[fdo.TITULO_CRITERIOS] == 9 and base["REFERENCIAS"] == 10
    assert err[fdo.TITULO_ERRORES] == 9 and err[fdo.TITULO_CRITERIOS] == 10 and err["REFERENCIAS"] == 11
    assert sin_if[fdo.TITULO_DESEMPENO] == 7 and sin_if[fdo.TITULO_CRITERIOS] == 8
    # la verificacion de los criterios nombra la seccion de interfaces con su numero real, y no la nombra si no hay interfaces
    crit = lambda d: json.dumps(next(s for s in d["secciones"] if s.get("titulo") == fdo.TITULO_CRITERIOS), ensure_ascii=False)    # noqa: E731
    assert "Sección 7" in crit(casos["gamp4_completo"]) and "Sección" not in crit(casos["sin_interfaces"])


# ── JSON para Node ──────────────────────────────────────────────────────────

def test_escribe_los_json_para_la_prueba_de_javascript():
    carpeta = os.environ.get("SV_NUMERACION_DIR") or tempfile.gettempdir()
    os.makedirs(carpeta, exist_ok=True)
    for nombre, docs in (("sv_urs_numeracion.json", casos_urs()), ("sv_hlra_numeracion.json", casos_hlra()), ("sv_frs_numeracion.json", casos_frs())):
        base = tu.base_con_7_y_una_fuera()
        if nombre.startswith("sv_urs"):
            docs = dict(docs, agregar_sobre_existente=_urs([tu.rq("a1", "registrar la baja de usuarios", grupo="Usuarios"),
                                                           tu.rq("a3", "exportar los reportes semanales", grupo="Reportes", fuera=True)],
                                                          base=base, inventario=tu.inv("URS-009")))
            con_puntos = _urs(FUNC + NF + FUERA, "4", puntos=PUNTOS)
            docs = dict(docs, agregar_con_puntos=_urs([tu.rq("a1", "registrar la baja de usuarios", grupo="Usuarios")], base=con_puntos, inventario=tu.inv("URS-020"),
                                                      puntos=PUNTOS + [{"texto": "Las fuentes difieren sobre el orden de los pasos de la recepción", "origenes": PUNTOS[0]["origenes"]}]))
        ruta = os.path.join(carpeta, nombre)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(docs, f, ensure_ascii=False)
        _sello.escribir(ruta)
        print("RUTA_JSON=" + ruta)
