"""Puntos abiertos del URS: lo que dos fuentes dicen distinto no se elige ni se calla. Esquema, verificacion, perfil, documento y
autoverificacion. Proveedor SIMULADO; datos inventados."""
import copy
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_afirmaciones as af, redactor_perfil_urs as pu, redactor_urs_documento as udo, redactor_urs_modelo as mo  # noqa: E402
from agentes import redactor_base_autoverificar as av  # noqa: E402
import _autoverificar_helper as H  # noqa: E402
import test_redactor_urs_documento as tu  # noqa: E402
import test_redactor_urs_modelo as tm  # noqa: E402
from test_gasto_proyecto import _uniones  # noqa: E402

PUNTO = "Las fuentes difieren sobre el tiempo de vencimiento de la sesión"


def punto(texto=PUNTO, refs=("d1:sesion", "d1:acceso")):
    return {"texto": texto, "origenes": [{"tipo": "manual", "ref": r} for r in refs]}


def salida(reqs=(), puntos=None):
    d = {"requisitos": list(reqs)}
    if puntos is not None:
        d["puntos_abiertos"] = list(puntos)
    return json.dumps(d, ensure_ascii=False)


def verificar(puntos, reqs=()):
    return mo.verificar(salida(reqs, puntos), tm.TANDA, tm.PAQUETE)


# ── esquema ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_esquema_pide_puntos_abiertos_y_define_el_origen_una_sola_vez():
    e = mo.esquema_salida()
    assert e["required"] == ["requisitos", "puntos_abiertos"] and _uniones(e) == 0
    assert set(e["$defs"]) == {"origen"}
    p = e["properties"]["puntos_abiertos"]["items"]
    assert p["required"] == ["texto", "origenes"] and p["additionalProperties"] is False
    assert p["properties"]["origenes"]["items"] == {"$ref": "#/$defs/origen"}
    assert e["properties"]["requisitos"]["items"]["properties"]["origenes"]["items"] == {"$ref": "#/$defs/origen"}


# ── verificacion ────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_un_punto_con_dos_fuentes_y_palabras_neutras_se_acepta_como_item_de_clase_punto():
    r = verificar([punto()])
    assert r["descartados"] == {} and len(r["requisitos"]) == 1
    p = r["requisitos"][0]
    assert p["clase"] == af.CLASE_PUNTO and p["grupo"] == "Accesos" and p["tanda"] == "T01" and len(p["origenes"]) == 2


def test_una_respuesta_sin_la_lista_de_puntos_sigue_valiendo():
    r = mo.verificar(salida([tm.req("registrar cada acceso al sistema", ["d1:acceso"])]), tm.TANDA, tm.PAQUETE)
    assert r["forma_ok"] and len(r["requisitos"]) == 1


@pytest.mark.parametrize("p,motivo", [
    (punto(refs=("d1:sesion",)), "punto_sin_dos_fuentes"),
    (punto(refs=("d1:sesion", "d1:sesion")), "punto_sin_dos_fuentes"),
    (punto("El manual y el procedimiento dicen cosas distintas sobre la sesión"), "punto_no_neutro"),
    (punto(PUNTO + " pero es viable usar el más largo"), "juicio_de_aptitud"),
    (punto(PUNTO + " según la norma GAMP 5"), "norma_citada"),
    (punto(PUNTO + " y fijan 45 minutos"), "cifra_sin_origen"),
    (punto(PUNTO + " como indica URS-001"), "contiene_id"),
    (punto("Las fuentes difieren"), "largo"),
    (punto(refs=("d1:no_existe", "d1:acceso")), "ref_inexistente"),
    (punto(refs=("d1:de_otra_tanda", "d1:acceso")), "ref_fuera_de_tanda"),
])
def test_un_punto_que_no_cumple_se_descarta_con_su_motivo(p, motivo):
    r = verificar([p])
    assert r["requisitos"] == [] and r["descartados"] == {motivo: 1}, r["descartados"]


def test_forma_invalida_del_punto_se_descarta():
    r = verificar([{"texto": PUNTO}, {"texto": PUNTO, "origenes": "x"}])
    assert r["requisitos"] == [] and r["descartados"] == {"forma": 2}


def test_un_punto_repetido_en_la_respuesta_se_descarta_y_hay_un_maximo_por_respuesta():
    r = verificar([punto(), punto()])
    assert len(r["requisitos"]) == 1 and r["descartados"] == {"duplicado": 1}
    temas = ["los intentos", "el bloqueo", "el registro", "el alta", "la baja", "el cierre", "la apertura"]
    r = verificar([punto(f"Las fuentes difieren sobre {t} de la sesión") for t in temas])
    assert len(r["requisitos"]) == af.PUNTO_MAX and r["descartados"] == {"demasiados_puntos": 2}


def test_el_texto_editado_de_un_punto_se_verifica_como_punto():
    fila = {"clase": af.CLASE_PUNTO, "origenes": punto()["origenes"]}
    assert mo.verificar_texto_editado(PUNTO + " y del bloqueo", fila, tm.TANDA, tm.PAQUETE) is None
    assert mo.verificar_texto_editado("Registrar cada acceso al sistema del laboratorio", fila, tm.TANDA, tm.PAQUETE) == "punto_no_neutro"
    assert mo.verificar_texto_editado(PUNTO + " y elegir el más largo es viable", fila, tm.TANDA, tm.PAQUETE) == "juicio_de_aptitud"


# ── perfil ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_el_perfil_guarda_el_punto_sin_campos_y_no_le_pide_tipo_ni_criticidad():
    item = pu.verificar(salida([], [punto()]), tm.TANDA, tm.PAQUETE)["items"][0]
    assert item["clase"] == af.CLASE_PUNTO and item["campos"] == {}
    assert pu.enriquecer([item], tm.PAQUETE) == [item]
    assert pu.campos_de_item(item) == {}
    assert all(not c.se_exige_a(af.CLASE_PUNTO) for c in pu.CAMPOS_ITEM)
    assert all(c.se_exige_a("funcional") and c.se_exige_a("no_funcional") for c in pu.CAMPOS_ITEM)
    assert pu.PERFIL.largos[af.CLASE_PUNTO] == (af.PUNTO_MIN, mo.TEXTO_MAX)
    with pytest.raises(pu.ErrorPerfil):
        pu.campos_de_item({**item, "campos": {"tipo_propuesto": "M"}})


def test_la_fila_publica_del_punto_muestra_sus_fuentes():
    item = {**pu.verificar(salida([], [punto()]), tm.TANDA, tm.PAQUETE)["items"][0], "id": "i1", "orden": 1, "estado": "pendiente"}
    fila = pu.fila_publica(item, tm.PAQUETE)
    assert fila["clase"] == af.CLASE_PUNTO and fila["fuente"] and fila["tipo_propuesto"] is None


def test_la_cobertura_cuenta_como_tratado_lo_que_cita_un_punto_abierto():
    def fila(clase, ref, estado="aceptado"):
        return {"clase": clase, "estado": estado, "origenes": [{"tipo": "manual", "ref": ref}]}
    paquete = copy.deepcopy(tu.PAQUETE)
    base = pu.cobertura([], paquete)
    nombres = {f["ref"] for f in base["funciones_sin_requisito"]}
    assert "d1:a" in nombres and "d1:b" in nombres
    con = pu.cobertura([fila(af.CLASE_PUNTO, "d1:a"), fila("funcional", "d1:b", "descartado")], paquete)
    sin = {f["ref"] for f in con["funciones_sin_requisito"]}
    assert "d1:a" not in sin and "d1:b" in sin          # el punto trata d1:a; un requisito descartado no trata d1:b


# ── documento ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _pun(*textos):
    return [{"texto": t, "origenes": [{"tipo": "manual", "ref": "d1:a"}, {"tipo": "manual", "ref": "d2:c"}]} for t in textos]


def _seccion(doc):
    return [s for s in doc["secciones"] if s.get("titulo") == af.TITULO_PUNTOS]


def test_sin_puntos_el_documento_es_el_de_siempre():
    a = udo.armar(tu.REQS_5, tu.PAQUETE, inventario=tu.inv(), base=None, meta=tu.META)["documento"]
    b = udo.armar(tu.REQS_5, tu.PAQUETE, inventario=tu.inv(), base=None, meta=tu.META, puntos=[])["documento"]
    assert a == b and _seccion(a) == []


def test_un_urs_nuevo_trae_la_seccion_con_el_texto_neutro_y_sus_fuentes():
    d = udo.armar(tu.REQS_5, tu.PAQUETE, inventario=tu.inv(), base=None, meta=tu.META, puntos=_pun(PUNTO))["documento"]
    (s,) = _seccion(d)
    assert s["tipo"] == "tabla" and s["columnas"] == ["Punto abierto", "Fuentes"] and s["intro"] == af.INTRO_PUNTOS
    assert s["filas"][0][0] == PUNTO and "MAN" in s["filas"][0][1] and "SOP-USO" in s["filas"][0][1]
    titulos = [x.get("titulo") for x in d["secciones"]]
    assert titulos.index(af.TITULO_PUNTOS) < titulos.index("EXCLUSIONES EXPLÍCITAS")
    texto = json.dumps(d, ensure_ascii=False).lower()
    assert "asistencia de ia" not in texto and "inteligencia artificial" not in texto


def test_agregar_suma_puntos_sin_repetir_los_que_ya_estan():
    base = udo.armar(tu.REQS_5, tu.PAQUETE, inventario=tu.inv(), base=None, meta=tu.META, puntos=_pun(PUNTO))["documento"]
    nuevo = "Las fuentes difieren sobre el orden de los pasos de la recepción"
    r = udo.armar([tu.rq("z1", "registrar la baja de usuarios", grupo="Usuarios")], tu.PAQUETE, inventario=tu.inv("URS-020"),
                  base=copy.deepcopy(base), meta=tu.META, puntos=_pun(PUNTO.upper(), nuevo))
    (s,) = _seccion(r["documento"])
    assert [f[0] for f in s["filas"]] == [PUNTO, nuevo]
    sin = udo.armar([tu.rq("z1", "registrar la baja de usuarios", grupo="Usuarios")], tu.PAQUETE, inventario=tu.inv("URS-020"),
                    base=udo.armar(tu.REQS_5, tu.PAQUETE, inventario=tu.inv(), base=None, meta=tu.META)["documento"], meta=tu.META,
                    puntos=_pun(PUNTO))
    assert len(_seccion(sin["documento"])) == 1 and len(_seccion(sin["documento"])[0]["filas"]) == 1


def test_los_documentos_fuente_incluyen_los_que_solo_cita_un_punto():
    base = [tu.rq("r1", origenes=[{"tipo": "manual", "ref": "d1:a"}])]
    d = udo.armar(base, tu.PAQUETE, inventario=tu.inv(), base=None, meta=tu.META, puntos=_pun(PUNTO))["documento"]
    assert "SOP-USO-LIMS-001" in d["document"]["extras"]["Documentos fuente"]


# ── autoverificacion ────────────────────────────────────────────────────────────────────────────────────────────────────────────
PUNTO_M = "Las fuentes difieren sobre el alta de las muestras del sistema"      # el tema figura en las dos fuentes que cita (d1:a y d2:c)


def _caso(req_refs):
    """URS con un requisito citando `req_refs` y un punto abierto que cita d1:a y d2:c."""
    r = H.caso_urs([tu.rq("r1", origenes=[{"tipo": "manual", "ref": x} for x in req_refs])])
    p = copy.deepcopy(r["paquete"])
    doc = udo.armar(r["reqs"], p, inventario=tu.inv(), base=None, meta=tu.META, puntos=_pun(PUNTO_M))
    items = [{"id": "r1", "clase": "funcional", "estado": "aceptado", "orden": 1, "texto": r["reqs"][0]["texto"],
              "origenes": r["reqs"][0]["origenes"], "campos": {}},
             {"id": "p1", "clase": af.CLASE_PUNTO, "estado": "aceptado", "orden": 2, "texto": PUNTO_M, "origenes": _pun(PUNTO_M)[0]["origenes"], "campos": {}}]
    return {**r, "documento": doc["documento"], "items": items}


def _codigos(c):
    return [(h["codigo"], h["donde"]) for h in H.verificar(c)[0]] if isinstance(H.verificar(c), tuple) else [(h["codigo"], h["donde"]) for h in H.verificar(c)]


def test_un_origen_en_un_punto_abierto_y_en_un_requisito_se_marca():
    assert (af.CODIGO_ORIGEN_EN_PUNTO, "URS-001") in _codigos(_caso(["d1:a"]))
    assert af.CODIGO_ORIGEN_EN_PUNTO not in [c for c, _ in _codigos(_caso(["d1:b"]))]


def test_un_punto_descartado_no_bloquea_los_requisitos_y_el_punto_aceptado_no_rompe_el_documento():
    c = _caso(["d1:b"])
    assert _codigos(c) == [], _codigos(c)
    c["items"][1]["estado"] = "descartado"
    c2 = _caso(["d1:a"])
    c2["items"][1]["estado"] = "descartado"
    assert af.CODIGO_ORIGEN_EN_PUNTO not in [x for x, _ in _codigos(c2)]


def test_la_autoverificacion_aplica_las_reglas_de_terminos_al_texto_del_punto():
    c = _caso(["d1:b"])
    c["items"][1]["texto"] = PUNTO_M + " (módulo SERIE-X)"
    assert ("termino_sin_fuente", "p1") not in _codigos(c)       # sin id de documento: «clase:orden»
    assert any(x == "termino_sin_fuente" for x, _ in _codigos(c))


def test_el_urs_arma_un_solo_punto_por_par_de_fuentes_aunque_vengan_de_varias_tandas():
    from agentes import redactor_perfil_urs as pu
    r = H.caso_urs([tu.rq("r1", origenes=[{"tipo": "manual", "ref": "d1:b"}])])
    items = [{"id": "r1", "clase": "funcional", "estado": "aceptado", "orden": 1, "texto": r["reqs"][0]["texto"], "origenes": r["reqs"][0]["origenes"],
              "confirmado": {"tipo": "M", "criticidad": "ALTO"}, "grupo": "Muestras", "campos": {}}]
    for k, (txt, refs) in enumerate([(PUNTO_M, ("d1:a", "d2:c")), (PUNTO_M + " segun las dos fuentes", ("d2:c", "d1:a")), (PUNTO_M + " en otra tanda", ("d1:a", "d2:c"))]):
        items.append({"id": f"p{k}", "clase": af.CLASE_PUNTO, "estado": "aceptado", "orden": 2 + k, "texto": txt,
                      "origenes": [{"tipo": "manual", "ref": x} for x in refs], "campos": {}})
    d = pu.armar(items, r["paquete"], inventario=tu.inv(), base=None, meta=tu.META)["documento"]
    tabla = next(s for s in d["secciones"] if s.get("titulo") == "PUNTOS ABIERTOS")
    assert len(tabla["filas"]) == 1
