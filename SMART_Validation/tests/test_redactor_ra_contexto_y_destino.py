"""Redactor del RA: tandas de a lo sumo 15 requisitos, contexto por las citas de cada requisito y destino «procedimiento» del FRS en el
mensaje. Datos inventados (LIMS Prueba), sin proveedor."""
from _frs_helper import P, _item_doc
from _ra_helper import docs_ra_ok, mundo_ra_ok, paquete
from agentes import redactor_frs_tandas as frs_ta, redactor_ra_fuentes as rf, redactor_ra_modelo as mod, redactor_ra_tandas as tr
from test_redactor_ra_destinos_y_criterio import _con_destinos

GRUPO = "Otras funciones"


def _urs(n, fuente="", grupo=GRUPO, clase="funcional"):
    ident = f"URS-{n:03d}" if clase == "funcional" else f"URS-NF-{n:03d}"
    return {"id": ident, "clase": clase, "grupo": grupo, "texto": f"hacer la tarea numero {n}", "fuente": fuente, "tipo": "M",
            "criticidad": "ALTO", "mapa": []}


def _item(k, seccion, pagina, modulo="Ajeno", detalle="", **kw):
    return _item_doc(f"d1:i{k}", f"i{k}", f"Funcion {k}", modulo, detalle or f"Detalle {k}.", seccion, pagina, **kw)


def _paquete(requisitos, items=()):
    p = paquete()
    p["urs"]["requisitos"] = list(requisitos)
    p["documentos"] = [{"documento_id": "d1", "codigo": "MAN-X-001", "sigla": "MAN", "titulo": "Manual", "version": "1", "levantamiento_id": "l1",
                        "items": list(items)}]
    p["frs"] = {"existe": True, "requisitos": []}
    p["hlra"] = {"existe": False, "funciones": [], "gaps": [], "nivel": None}
    return p


def _sin_cubrir(p):
    return [r["id"] for r in p["urs"]["requisitos"]]


# ── B1: tope de requisitos por tanda ─────────────────────────────────────────

def test_a_lo_sumo_quince_requisitos_por_tanda():
    p = _paquete([_urs(n) for n in range(1, 41)])
    tandas = tr.particionar(p)
    assert [len(t["items"]) for t in tandas] == [15, 15, 10] and tr.TANDA_MAX_URS == frs_ta.TANDA_MAX_URS == 15
    tr.verificar_particion(tandas, p)


def test_la_repesca_tambien_tiene_el_tope():
    p = _paquete([_urs(n) for n in range(1, 41)])
    tandas = tr.particionar(p)
    for nuevas in (tr.repesca([], p, tandas), tr.repesca_informada([], p, tandas, [], 1)):
        assert [len(t["items"]) for t in nuevas] == [15, 15, 10]


# ── B2: el contexto sale de las citas ────────────────────────────────────────

def test_cada_tanda_recibe_los_items_que_citan_sus_requisitos_aunque_sean_de_otro_modulo():
    items = [_item(1, "2.1", 4), _item(2, "2.2", 5)]
    p = _paquete([_urs(1, "MAN §2.2 (pág. 5)"), _urs(2, "MAN §2.1 (pág. 4)", clase="no_funcional", grupo="Desempeño")], items)
    a, b = tr.particionar(p)[:2]
    assert tr.contexto_de_tanda(a, p)["items"][0] == "d1:i2" and "d1:i1" in tr.contexto_de_tanda(b, p)["items"]
    assert '<item ref="d1:i2"' in mod.mensaje_usuario(a, p) and '<item ref="d1:i1"' in mod.mensaje_usuario(b, p)


def test_los_items_citados_van_antes_que_los_del_modulo():
    items = [_item(1, "1.1", 1, modulo=GRUPO, detalle="x" * 11800), _item(2, "2.2", 5)]
    p = _paquete([_urs(1, "MAN §2.2 (pág. 5)")], items)
    assert tr.contexto_de_tanda(tr.particionar(p)[0], p)["items"][0] == "d1:i2"


def test_un_item_citado_que_no_entra_en_la_tanda_se_cuenta():
    items = [_item(1, "2.1", 4, detalle="x" * 7000), _item(2, "2.2", 5, detalle="y" * 7000)]
    p = _paquete([_urs(1, "MAN §2.1 (pág. 4)"), _urs(2, "MAN §2.2 (pág. 5)")], items)
    t = tr.particionar(p)[0]
    salida = mod.verificar({"riesgos": [], "exclusiones": []}, t, p)
    assert salida["descartados"]["item_citado_sin_lugar"] == 1


def test_los_frs_que_trazan_la_tanda_van_en_el_mensaje():
    p = _paquete([_urs(1), _urs(2, grupo="Otro grupo")])
    p["frs"]["requisitos"] = [{"id": "FRS-001", "urs": ["URS-001"], "texto": "registra la tarea", "clase": "funcional"},
                              {"id": "FRS-002", "urs": ["URS-002"], "texto": "registra la otra", "clase": "funcional"}]
    a, b = tr.particionar(p)
    assert tr.contexto_de_tanda(a, p)["frs"] == ["FRS-001"] and tr.contexto_de_tanda(b, p)["frs"] == ["FRS-002"]


# ── B3: destino «procedimiento» ──────────────────────────────────────────────

def test_el_requisito_con_destino_procedimiento_lleva_el_atributo():
    p = _paquete([_urs(1), _urs(2)])
    p["urs_procedimiento"] = ["URS-002"]
    m = mod.mensaje_usuario(tr.particionar(p)[0], p)
    assert '<urs id="URS-002" destino="procedimiento">' in m and '<urs id="URS-001">' in m and m.count('destino="procedimiento"') == 1


def test_reunir_toma_los_destinos_de_procedimiento_del_frs():
    docs = {**docs_ra_ok(), "FRS": _con_destinos({"URS-001": "procedimiento", "URS-NF-002": "procedimiento"})}
    r = rf.reunir(mundo_ra_ok().db, P, docs)
    assert r["paquete"]["urs_procedimiento"] == ["URS-NF-002"]          # URS-001 tiene requisito en el FRS
    assert "urs_procedimiento" not in rf.reunir(mundo_ra_ok().db, P, docs_ra_ok())["paquete"]


# ── B4: las instrucciones ────────────────────────────────────────────────────

def test_las_instrucciones_explican_el_destino_procedimiento():
    t = mod.texto_sistema()
    assert ('su <fuente_urs>); un <urs> puede traer destino="procedimiento": en la especificación funcional quedó asentado que no lo cumple una '
            'función del sistema sino una persona que sigue un procedimiento') in t
    assert ('\n- Para un <urs> con destino="procedimiento", el modo de falla es que la persona no haga la tarea, la haga tarde o la haga mal, y su '
            'efecto. No pongas como control ni como hecho una función del sistema que las fuentes no describen. Si esa tarea no decide nada con '
            'efecto GxP, registralo en exclusiones con su motivo.\n') in t
    lineas = t.split("\n")
    k = next(i for i, x in enumerate(lineas) if x.startswith("- Un paso manual fuera del sistema"))
    assert lineas[k + 1].startswith('- Para un <urs> con destino="procedimiento"')
