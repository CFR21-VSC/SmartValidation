"""Redactor del RA: criterio de aceptacion y riesgos altos sin control al guardar, rotulo de la mitigacion que no baja el residual y
requisitos que el FRS mando a infraestructura (van al IRA, no al RA). Datos inventados (LIMS Prueba), sin proveedor."""
import copy

from _frs_helper import P
from _ra_helper import docs_ra_ok, frs_doc, mundo_ra_ok
from agentes import redactor_base_autoverificar as av, redactor_frs_documento as fdoc, redactor_frs_urs as fu_urs
from agentes import redactor_ra_documento as dra, redactor_ra_fuentes as rf, redactor_ra_infra as infra, redactor_ra_modelo as mod
from agentes import redactor_ra_tandas as tr
from test_redactor_ra_autoverificar import PERFIL, codigos, docs, items_base, pq, ver
from test_redactor_ra_documento import META, armar, exclusion, filas_fmea, inv, riesgo, seccion

CRITERIO, ALTO = "criterio_de_aceptacion_incumplido", "riesgo_alto_sin_control_ni_mitigacion"


def fila_por_id(armado, item_id):
    return next(f for f in filas_fmea(armado["documento"]) if f["id"] == armado["ids"][item_id])


# ── A1: el criterio de aceptacion del propio documento y los altos sin nada ──

def _sin_nada(fid="f9", S=4, P=2, D=3, urs=("URS-003",), **kw):
    """Un riesgo con RI `S*P*D` sin control ni mitigacion."""
    return riesgo(fid, urs, "Accesos", S, P, D, P, D, control="", origenes=(), tanda="T03",
                  texto=kw.pop("texto", f"Acceso de una persona dada de baja que sigue activo en la cuenta {fid}"), **kw)


def _ids(h, codigo):
    return sorted(x["donde"] for x in h if x["codigo"] == codigo)


def test_un_residual_no_bajo_sin_mitigacion_incumple_el_criterio_y_el_alto_sin_nada_tambien():
    items = items_base() + [_sin_nada("f9", 4, 2, 3), _sin_nada("f10", 3, 2, 2, orden=1)]        # RI 24 ALTO y RI 12 MEDIO
    a = dra.armar(items, pq(docs()), inventario=inv(), meta=META)
    alto, medio = a["ids"]["f9"], a["ids"]["f10"]
    h, fx = ver(items, todos=True)
    assert {alto, medio} <= set(_ids(h, CRITERIO))
    assert _ids(h, ALTO) == [alto]
    assert not [k for k in fx if k[0] in (CRITERIO, ALTO)]          # informativos: sin correccion automatica


def test_con_mitigacion_escrita_no_se_listan():
    items = items_base() + [_sin_nada("f9", 4, 2, 3, mitigacion="Revisar cada semana las cuentas activas", confirmado={"mitigacion": "aceptada"})]
    h, _fx = ver(items, todos=True)
    ident = dra.numerar(items, inv(), urs=pq(docs())["urs"])["f9"]
    assert ident not in _ids(h, CRITERIO) and ident not in _ids(h, ALTO)


def test_la_mitigacion_rechazada_no_cuenta():
    items = items_base() + [_sin_nada("f9", 4, 2, 3, mitigacion="Revisar cada semana las cuentas activas", confirmado={"mitigacion": "rechazada"})]
    h, _fx = ver(items, todos=True)
    ident = dra.numerar(items, inv(), urs=pq(docs())["urs"])["f9"]
    assert ident in _ids(h, CRITERIO) and ident in _ids(h, ALTO)


def test_la_lista_se_corta_en_100_y_avisa_el_resto():
    items = items_base() + [_sin_nada(f"g{n}", 3, 2, 2, orden=n + 2) for n in range(105)]
    h, _fx = ver(items, todos=True)
    assert len(_ids(h, CRITERIO)) == 100 and _ids(h, CRITERIO + "_resto") == ["0"]
    assert ALTO not in codigos(h) and ALTO + "_resto" not in codigos(h)


# ── A2: la mitigacion que no baja el residual ────────────────────────────────

def test_la_mitigacion_que_no_baja_el_residual_queda_marcada_pendiente():
    quieta = riesgo("f1", S=3, P=2, D=2, Pres=2, Dres=2, control="", origenes=(), mitigacion="Revisar cada semana las altas",
                    confirmado={"mitigacion": "aceptada"})
    baja = riesgo("f2", S=3, P=2, D=2, Pres=1, Dres=2, control="", origenes=(), mitigacion="Doble carga de cada alta",
                  confirmado={"mitigacion": "aceptada"}, orden=1, texto="Alta duplicada de una muestra en el registro diario")
    a = armar([quieta, baja, exclusion("f4", ("URS-003",))])
    f1, f2 = fila_por_id(a, "f1"), fila_por_id(a, "f2")
    assert f1["mitigacionPendiente"] is True and f1["control"] == "" and f1["mitigacion"] == "Revisar cada semana las altas"
    assert "mitigacionPendiente" not in f2 and f2["mitigacion"] == "Doble carga de cada alta"


def test_sin_mitigacion_escrita_no_hay_marca():
    a = armar([riesgo("f1", S=3, P=2, D=2, Pres=2, Dres=2, control="", origenes=(), mitigacion="Revisar las altas")])
    assert "mitigacionPendiente" not in filas_fmea(a["documento"])[0] and "mitigacion" not in filas_fmea(a["documento"])[0]


# ── A3: lo que el FRS mando a infraestructura ────────────────────────────────

def _con_destinos(destinos: dict, base=None) -> dict:
    doc = copy.deepcopy(base or frs_doc())
    filas = [fdoc._fila_destino({"id": u, "tipo": "M", "criticidad": "ALTO", "destino": d}) for u, d in destinos.items()]
    doc["secciones"].append({"tipo": "tabla", "titulo": fdoc.TITULO_SIN_FUNCION, "columnas": ["URS", "Tipo", "Criticidad", "Destino"], "filas": filas})
    return doc


def test_lee_los_destinos_del_frs_guardado():
    doc = _con_destinos({"URS-NF-001": "infraestructura", "URS-NF-002": "procedimiento", "URS-004": "proveedor"})
    assert rf.destinos_del_frs(doc) == {"URS-NF-001": "infraestructura", "URS-NF-002": "procedimiento", "URS-004": "proveedor"}
    assert rf.destinos_del_frs(frs_doc()) == {} and rf.destinos_del_frs(None) == {} and rf.destinos_del_frs({"secciones": 3}) == {}


def test_un_urs_con_requisito_en_el_frs_no_se_manda_a_infraestructura():
    r = rf.reunir(mundo_ra_ok().db, P, {**docs_ra_ok(), "FRS": _con_destinos({"URS-001": "infraestructura", "URS-NF-001": "infraestructura"})})
    assert r["ok"] is True and r["paquete"]["urs_al_ira"] == ["URS-NF-001"]


def test_sin_destinos_de_infraestructura_el_paquete_no_cambia():
    r = rf.reunir(mundo_ra_ok().db, P, docs_ra_ok())
    assert "urs_al_ira" not in r["paquete"]


def _paquete_con_ira():
    d = docs()
    d["FRS"] = _con_destinos({"URS-NF-001": "infraestructura"})
    p = pq(d)
    p["urs_al_ira"] = ["URS-NF-001"]
    return d, p


def test_no_va_a_ninguna_tanda_ni_a_ningun_mensaje():
    _d, p = _paquete_con_ira()
    tandas = tr.particionar(p)
    tr.verificar_particion(tandas, p)
    assert "URS-NF-001" not in [u for t in tandas for u in t["items"]] and tandas
    assert all("URS-NF-001" not in mod.mensaje_usuario(t, p) for t in tandas)


def test_no_cuenta_como_faltante_ni_se_repesca_ni_recibe_marcador():
    _d, p = _paquete_con_ira()
    tandas = tr.particionar(p)
    cob = tr.cobertura([], p)
    assert "URS-NF-001" not in [u["id"] for u in cob["urs_sin_riesgo"]] and cob["urs_al_ira"] == ["URS-NF-001"]
    assert "URS-NF-001" not in [u for t in tr.repesca([], p, tandas) for u in t["items"]]
    informadas = tr.repesca_informada([], p, tandas, [], 1)
    assert "URS-NF-001" not in [u for t in informadas for u in t["items"]]
    hechas = {t["id"] for t in informadas}
    assert "URS-NF-001" not in [u for m in tr.marcadores([], p, tandas + informadas, hechas) for u in m["campos"]["urs"]]


def _items_sin_nf1():
    return [i for i in items_base() if "URS-NF-001" not in i["campos"]["urs"]]


def test_el_documento_lo_lleva_como_exclusion_con_motivo_fijo():
    d, p = _paquete_con_ira()
    items = _items_sin_nf1()
    a = dra.armar(items, p, inventario=inv(), meta=META)
    doc = a["documento"]
    tabla = seccion(doc, "tabla", dra.TITULO_EXCLUSIONES)
    assert [f for f in tabla["filas"] if "URS-NF-001" in f[1]][0][2] == infra.MOTIVO_AL_IRA
    sin = {x["urs"]: x for x in doc["ursSinRiesgo"]}
    assert sin["URS-NF-001"]["exclusion"] == "exclusion_con_motivo"
    h, _fx = av.verificar(PERFIL, doc, paquete=p, inventario=inv(), items=items, ids=a["ids"], documentos=d)
    assert not [x for x in h if x["donde"] == "URS-NF-001" and x["codigo"] in ("urs_sin_riesgo", "exclusion_indebida")], h


def test_un_riesgo_no_puede_citarlo():
    _d, p = _paquete_con_ira()
    t = tr.particionar(p)[0]
    salida = mod.verificar({"riesgos": [{"urs": ["URS-NF-001"], "peligro": "Pérdida del registro de la muestra sin que nadie se entere",
                                         "control": "", "origenes": [], "mitigacion": "", "S": 3, "P": 2, "D": 2, "Pres": 2, "Dres": 2,
                                         "respaldo_residual": "ninguno", "fundamento": "Sin el dato se pierde la trazabilidad del alta",
                                         "gap": "", "fc": "", "origen_peligro": [{"tipo": "urs", "ref": "URS-001"}], "contradiccion": False}],
                           "exclusiones": []}, t, p)
    assert salida["items"] == [] and salida["descartados"] == {"urs_fuera_de_tanda": 1}
    assert fu_urs.por_id(p["urs"])["URS-NF-001"]          # sigue en el URS del paquete: lo que cambia es a donde va
