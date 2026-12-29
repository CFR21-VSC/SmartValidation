"""Redactor de FRS: las tandas funcionales reciben los items del levantamiento que citan sus URS. Proveedor simulado; datos inventados."""
import json

from _frs_helper import _fila_urs, _item_doc, paquete_frs, req
from agentes import redactor_frs_modelo as mod, redactor_frs_tandas as ta, redactor_frs_urs as fu_urs, redactor_ra_tandas as ra_ta

GRUPO = "Otras funciones"


def _urs(n, fuente):
    return {"id": f"URS-{n:03d}", "clase": "funcional", "grupo": GRUPO, "texto": f"hacer la tarea numero {n}", "fuente": fuente,
            "tipo": "M", "criticidad": "ALTO", "mapa": []}


def _item(k, seccion, pagina, modulo="Sin módulo"):
    return _item_doc(f"d1:i{k}", f"i{k}", f"Funcion {k}", modulo, f"Detalle de la funcion {k}.", seccion, pagina)


def _paquete(fuentes, items):
    p = paquete_frs()
    p["urs"]["requisitos"] = [_urs(n, f) for n, f in enumerate(fuentes, 1)]
    p["documentos"][0]["items"] = items
    return p


def _tanda(p, *ids):
    return {"id": "T01", "clase": "funcional", "grupo": GRUPO, "items": list(ids), "pasos": [], "existentes": []}


def _ctx(p, *ids):
    return ta.contexto_de_tanda(_tanda(p, *ids), p, por_citas=True)


def _refs(p, *ids):
    return _ctx(p, *ids)["items"]


def test_items_sin_modulo_citados_llegan_al_mensaje():
    p = _paquete(["MAN §2.1 (pág. 4)", "MAN §2.2 (pág. 5) | Mapa P1"], [_item(1, "2.1", 4), _item(2, "2.2", 5)])
    m = mod.mensaje_usuario(ta.particionar(p)[0], p)
    assert '<item ref="d1:i1"' in m and '<item ref="d1:i2"' in m and "Detalle de la funcion 2." in m


def test_dos_tandas_del_mismo_grupo_reciben_los_items_de_sus_urs_primero():
    p = _paquete(["MAN §2.2 (pág. 5)", "MAN §2.1 (pág. 4)"], [_item(1, "2.1", 4), _item(2, "2.2", 5)])
    tandas = ta.particionar(p, max_urs=1)
    a, b = (ta.contexto_de_tanda(t, p, por_citas=True)["items"] for t in tandas)
    assert a[0] == "d1:i2" and b[0] == "d1:i1" and a != b


def test_cita_con_solo_pagina_trae_todos_los_de_esa_pagina():
    p = _paquete(["MAN pág. 7"], [_item(1, "", 7, "A"), _item(2, "3.1", 7, "B"), _item(3, "3.2", 8, "B")])
    assert _refs(p, "URS-001") == ["d1:i1", "d1:i2"]


def test_cita_con_seccion_y_pagina_y_con_solo_seccion():
    items = [_item(1, "3.1", 7, "A"), _item(2, "3.2", 7, "A"), _item(3, "3.1", 7, "A"), _item(4, "3.1", 9, "A")]
    assert _refs(_paquete(["MAN §3.1 (pág. 7)"], items), "URS-001") == ["d1:i1", "d1:i3"]        # todos los candidatos
    assert _refs(_paquete(["MAN §3.1"], items), "URS-001") == ["d1:i1", "d1:i3", "d1:i4"]
    assert _refs(_paquete(["MAN §3.2 pág. 7"], items), "URS-001") == ["d1:i2"]


def test_citas_que_no_resuelven_o_urs_sin_fuente_no_rompen():
    items = [_item(1, "3.1", 7, "A")]
    for fuente in ("MAN §9.9 (pág. 99)", "OTRO §3.1 (pág. 7)", "MAN", "Mapa P1 | Ficha: roles", "21 CFR 11.10(e)", "", None, " | "):
        p = _paquete([fuente], items)
        c = _ctx(p, "URS-001")
        assert c["items"] == [] and c["citados_recortados"] == 0, fuente


def test_un_item_no_usado_no_entra_aunque_este_citado():
    p = _paquete(["MAN §3.1 (pág. 7)"], [{**_item(1, "3.1", 7), "decision": "no_usa"}])
    assert _refs(p, "URS-001") == []


def test_se_completa_por_modulo_con_sin_modulo_como_otras_funciones():
    p = _paquete(["MAN §2.2 (pág. 5)"], [_item(1, "2.1", 4), _item(2, "2.2", 5), _item(3, "2.3", 6, "Accesos"), _item(4, "2.4", 7, "")])
    assert _refs(p, "URS-001") == ["d1:i2", "d1:i1", "d1:i4"]


def test_el_tope_prioriza_los_citados_y_cuenta_los_citados_que_recorta(monkeypatch):
    items = [_item(k, f"2.{k}", k) for k in range(1, 6)]
    p = _paquete(["MAN §2.4 (pág. 4)", "MAN §2.5 (pág. 5)"], items)
    largo = ta.ta._largo_item(items[0])
    monkeypatch.setattr(ta, "CONTEXTO_MAX_CAR", largo * 3 + 5)
    c = _ctx(p, "URS-001", "URS-002")
    assert c["items"] == ["d1:i4", "d1:i5", "d1:i1"] and c["citados_recortados"] == 0
    monkeypatch.setattr(ta, "CONTEXTO_MAX_CAR", largo + 5)
    c = _ctx(p, "URS-001", "URS-002")
    assert c["items"] == ["d1:i4"] and c["citados_recortados"] == 1


def test_con_el_tope_cada_urs_recibe_su_primera_cita_antes_que_la_segunda_de_otro(monkeypatch):
    items = [_item(1, "", 7), _item(2, "", 7), _item(3, "", 8)]
    p = _paquete(["MAN pág. 7", "MAN pág. 8"], items)
    monkeypatch.setattr(ta, "CONTEXTO_MAX_CAR", ta.ta._largo_item(items[0]) * 2 + 5)
    assert _refs(p, "URS-001", "URS-002") == ["d1:i1", "d1:i3"]


def test_el_recorte_de_citados_queda_contado_en_la_tanda(monkeypatch):
    items = [_item(1, "2.1", 1), _item(2, "2.2", 2)]
    p = _paquete(["MAN §2.1 (pág. 1)", "MAN §2.2 (pág. 2)"], items)
    salida = json.dumps({"requisitos": [], "sin_funcion": []})
    assert mod.verificar(salida, _tanda(p, "URS-001", "URS-002"), p)["descartados"] == {}
    monkeypatch.setattr(ta, "CONTEXTO_MAX_CAR", ta.ta._largo_item(items[0]) + 5)
    assert mod.verificar(salida, _tanda(p, "URS-001", "URS-002"), p)["descartados"] == {"item_citado_sin_lugar": 1}
    assert "item_citado_sin_lugar" in mod.MOTIVOS_DESCARTE


def test_el_aviso_de_recorte_solo_no_cuenta_como_todo_descartado():
    from agentes import redactor_base_trabajo as bt
    assert bt._sin_aceptados(True, {"items": [], "descartados": {"item_citado_sin_lugar": 2}}) is False
    assert bt._sin_aceptados(True, {"items": [], "descartados": {"item_citado_sin_lugar": 2, "forma": 1}}) is True


def test_un_requisito_cita_un_item_propio_y_no_uno_ajeno():
    p = _paquete(["MAN §2.1 (pág. 4)", "MAN §2.2 (pág. 5)"], [_item(1, "2.1", 4, "A"), _item(2, "2.2", 5, "A")])
    propio = req(texto="hacer la tarea numero 1", origenes=[{"tipo": "manual", "ref": "d1:i1"}])
    ajeno = req(texto="ejecutar otra cosa distinta por completo", origenes=[{"tipo": "manual", "ref": "d1:i2"}])
    v = mod.verificar(json.dumps({"requisitos": [propio, ajeno], "sin_funcion": []}), _tanda(p, "URS-001"), p)
    assert [i["origenes"] for i in v["items"]] == [[{"tipo": "manual", "ref": "d1:i1"}]]
    assert v["descartados"] == {"ref_fuera_de_tanda": 1}


def test_la_tanda_no_funcional_no_cambia():
    p = paquete_frs()
    t = next(t for t in ta.particionar(p) if t["clase"] == "no_funcional")
    p["urs"]["requisitos"][-2]["fuente"] = "MAN §4.2 (pág. 3)"
    assert ta.contexto_de_tanda(t, p, por_citas=True)["items"] == []


def test_el_redactor_del_ra_sigue_con_el_contexto_por_modulo():
    p = _paquete(["MAN §2.1 (pág. 4)"], [_item(1, "2.1", 4, "A")])
    assert ta.contexto_de_tanda(_tanda(p, "URS-001"), p)["items"] == []


def test_el_analizador_de_citas_lee_los_formatos_de_la_columna():
    docs = [{"sigla": "SOP-USO", "items": [_item(1, "§ 4.2. Alta", 3)]}]
    for fuente in ("SOP-USO §4.2 (pág. 3)", "SOP-USO §4.2", "SOP-USO pág. 3", "Mapa P1 | SOP-USO §4.2 (pág. 3) | Surge de una carencia documentada"):
        assert fu_urs.items_de_fuente(fuente, docs) == ["d1:i1"], fuente
    assert ra_ta.es_final({"items": [], "grupo": ra_ta.GRUPO_SIN_REQUISITO})
