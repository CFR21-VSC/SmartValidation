"""Redactor del RA, T5: tandas (un URS, una tanda), contexto por tanda y cobertura con exclusiones. Funciones puras; datos inventados."""
import copy

import pytest

from _ra_helper import paquete
from agentes import redactor_frs_tandas as frs_ta, redactor_ra_tandas as ta


def _p():
    p = paquete()
    p["frs"] = {"existe": True, "requisitos": [
        {"id": "FRS-001", "urs": ["URS-001"], "texto": "registra cada muestra", "clase": "funcional"},
        {"id": "FRS-002", "urs": ["URS-001", "URS-002"], "texto": "da de baja", "clase": "funcional"},
        {"id": "FRS-003", "urs": ["URS-003"], "texto": "bloquea la cuenta", "clase": "funcional"}]}
    p["hlra"] = {"existe": True, "nivel": "MEDIO",
                 "funciones": [{"ref": "FC-01", "funcion": "Registro de muestras", "criticidad": "CRITICO"},
                               {"ref": "FC-02", "funcion": "Reportes", "criticidad": "MEDIO"}],
                 "gaps": [{"id": "GAP-001", "titulo": "Sin copia", "severidad": "ALTO", "norma": "", "seccion": 3}]}
    p["documentos"] = [{"documento_id": "d1", "codigo": "MAN-X-001", "sigla": "MAN", "titulo": "Manual", "version": "1", "levantamiento_id": "l1",
                        "items": [{"ref": "d1:i1", "nombre": "Alta de muestra", "detalle": "x" * 5000, "modulo": "Registro de muestras",
                                   "decision": "usa", "tipo": "otro", "citas": []},
                                  {"ref": "d1:i2", "nombre": "Baja", "detalle": "y" * 5000, "modulo": "Registro de muestras",
                                   "decision": "usa", "tipo": "otro", "citas": []},
                                  {"ref": "d1:i3", "nombre": "Baja 2", "detalle": "z" * 5000, "modulo": "Registro de muestras",
                                   "decision": "usa", "tipo": "otro", "citas": []}]}]
    return p


def _fila(clase, urs, estado="propuesto", editado=False, texto="texto", marcador=False):
    campos = {"urs": urs, "marcador": marcador} if clase == "exclusion" else {"urs": urs}
    return {"id": "i", "clase": clase, "estado": estado, "editado": editado, "texto": texto, "campos": campos}


def test_sin_fuentes_ni_brechas_sueltas_las_tandas_son_las_del_frs():
    p = paquete()
    assert ta.particionar(p) == frs_ta.particionar(p) and ta.verificar_particion is frs_ta.verificar_particion


def test_cada_urs_en_una_sola_tanda():
    p = _p()
    tandas = ta.particionar(p)
    todos = [i for t in tandas for i in t["items"]]
    assert len(todos) == len(set(todos)) and set(todos) == {r["id"] for r in p["urs"]["requisitos"]}
    ta.verificar_particion(tandas, p)


def test_contexto_trae_frs_que_trazan_la_tanda():
    p = _p()
    t = ta.particionar(p)[0]
    c = ta.contexto_de_tanda(t, p)
    assert set(c) == {"items", "pasos", "interfaces", "roles", "frs", "funciones", "gaps", "relacionados"}
    assert c["frs"] == ["FRS-001", "FRS-002"]
    assert c["funciones"] == ["FC-01"] and c["gaps"] == []          # «Sin copia» no se parece a ningun requisito: va aparte
    t2 = ta.particionar(p)[1]
    assert ta.contexto_de_tanda(t2, p)["frs"] == ["FRS-003"]


def test_contexto_respeta_tope():
    p = _p()
    t = ta.particionar(p)[0]
    c = ta.contexto_de_tanda(t, p)
    assert c["items"] == ["d1:i1", "d1:i2"]       # el tercero (15000 car en total) no entra
    assert ta.CONTEXTO_MAX_CAR == 12000


def test_contexto_sin_frs_ni_hlra():
    p = _p()
    p["frs"] = {"existe": False, "requisitos": []}
    p["hlra"] = {"existe": False, "funciones": [], "gaps": [], "nivel": None}
    c = ta.contexto_de_tanda(ta.particionar(p)[0], p)
    assert c["frs"] == [] and c["funciones"] == [] and c["gaps"] == []


def test_riesgo_vivo_cubre_y_marcador_sin_editar_no_cubre():
    filas = [_fila("riesgo", ["URS-001", "URS-002"]),
             _fila("exclusion", ["URS-003"], texto=ta.TEXTO_MARCADOR, marcador=True)]
    assert ta.cubiertos(filas) == {"URS-001", "URS-002"}
    assert ta.cubiertos([_fila("exclusion", ["URS-003"], texto=ta.TEXTO_MARCADOR, marcador=True, estado="aceptado")]) == set()


def test_marcador_sin_editar_no_cubre():
    f = _fila("exclusion", ["URS-003"], estado="editado", editado=True, texto=ta.TEXTO_MARCADOR, marcador=True)
    assert ta.cubiertos([f]) == set()


def test_exclusion_editada_cubre():
    f = _fila("exclusion", ["URS-003"], estado="editado", editado=True, texto="El requisito no implica un peligro propio del sistema.", marcador=True)
    assert ta.cubiertos([f]) == {"URS-003"}
    g = _fila("exclusion", ["URS-002"], texto="El motivo viene escrito por el modelo en la propuesta.")
    assert ta.cubiertos([g]) == {"URS-002"}


def test_descartado_no_cubre():
    filas = [_fila("riesgo", ["URS-001"], estado="descartado"),
             _fila("exclusion", ["URS-002"], estado="descartado", texto="Motivo escrito y largo suficiente.")]
    assert ta.cubiertos(filas) == set()


def test_cobertura_cuenta():
    p = _p()
    filas = [_fila("riesgo", ["URS-001"]),
             _fila("exclusion", ["URS-002"], texto="Motivo escrito y largo suficiente."),
             _fila("exclusion", ["URS-003"], texto=ta.TEXTO_MARCADOR, marcador=True)]
    c = ta.cobertura(filas, p)
    assert c["urs_sin_riesgo"] == [{"id": "URS-003"}, {"id": "URS-NF-001"}, {"id": "URS-NF-002"}]
    assert (c["total_sin_riesgo"], c["exclusiones"], c["marcadores_sin_motivo"]) == (3, 1, 1)


def test_cobertura_tope_200():
    p = _p()
    base = p["urs"]["requisitos"][0]
    p["urs"]["requisitos"] = [dict(base, id=f"URS-{n:03d}") for n in range(1, 251)]
    c = ta.cobertura([], p)
    assert len(c["urs_sin_riesgo"]) == 200 and c["total_sin_riesgo"] == 250


def test_repesca_solo_lo_no_cubierto_con_ids_R():
    p = _p()
    tandas = ta.particionar(p)
    antes = copy.deepcopy(tandas)
    filas = [_fila("riesgo", ["URS-001", "URS-002"]), _fila("riesgo", ["URS-NF-001"])]
    r = ta.repesca(filas, p, tandas)
    assert [t["id"] for t in r] == ["R01", "R02"]
    assert sorted(i for t in r for i in t["items"]) == ["URS-003", "URS-NF-002"]
    assert tandas == antes
    assert ta.repesca([_fila("riesgo", [r_["id"]]) for r_ in p["urs"]["requisitos"]], p, tandas) == []


# ── nada de las fuentes queda fuera en silencio ──────────────────────────────

def _item(ref, nombre, detalle):
    return {"ref": ref, "nombre": nombre, "detalle": detalle, "modulo": "Modulo sin requisitos", "decision": "usa", "tipo": "otro", "citas": []}


def _con_items(*items, pasos=(), gaps=(), puntos=()):
    p = _p()
    p["documentos"][0]["items"] = list(items)
    p["mapa"] = {"pasos": list(pasos)}
    p["hlra"]["gaps"] = [{"id": i, "titulo": t, "severidad": "ALTO", "norma": "", "seccion": 3} for i, t in gaps]
    p["urs"]["puntos_abiertos"] = [{"texto": t} for t in puntos]
    return p


def _donde(p, ref, clave="items"):
    return [t["id"] for t in ta.particionar(p) if ref in ta.contexto_de_tanda(t, p)[clave]]


def _tanda(p, ident):
    return next(t for t in ta.particionar(p) if t["id"] == ident)


def test_un_item_sin_verbo_de_control_llega_a_la_tanda_relacionada():
    p = _con_items(_item("d1:i9", "Pantalla", "La pantalla muestra la cuenta y los intentos fallidos"))
    assert _donde(p, "d1:i9") == ["T02"] and len(ta.particionar(p)) == 4


def test_un_item_sin_relacion_va_a_una_tanda_final_de_fuentes_sin_requisito():
    p = _con_items(_item("d1:i9", "Planilla aparte", "El peso del frasco vacio se anota en un cuaderno de papel"))
    tandas = ta.particionar(p)
    extra = tandas[-1]
    assert extra["grupo"] == ta.GRUPO_SIN_REQUISITO and extra["items"] == [] and extra["id"] == "T05"
    assert _donde(p, "d1:i9") == ["T05"]
    assert ta.contexto_de_tanda(extra, p)["relacionados"] == [r["id"] for r in p["urs"]["requisitos"]]
    ta.verificar_particion(tandas, p)


def test_los_pasos_del_mapa_que_ningun_urs_cita_tambien_llegan():
    p = _con_items(pasos=[{"id": "P8", "proceso": "Bloquear la cuenta tras intentos fallidos", "quien": "", "donde": "", "dato": ""},
                          {"id": "P9", "proceso": "Pesar el frasco vacio", "quien": "Ayudante", "donde": "cuaderno", "dato": "peso"}])
    assert _donde(p, "P8", "pasos") == ["T02"] and _donde(p, "P9", "pasos") == ["T05"]


def test_lo_que_no_entra_abre_mas_tandas_y_cada_fuente_llega_una_sola_vez():
    p = _con_items(*[_item(f"d1:i{n}", "Cuaderno", f"{n} " + "zapallo " * 900) for n in (7, 8, 9)])
    assert [t["id"] for t in ta.particionar(p)][4:] == ["T05", "T06", "T07"]
    for n in (7, 8, 9):
        assert len(_donde(p, f"d1:i{n}")) == 1


def test_una_fuente_que_no_entra_en_ninguna_tanda_queda_avisada_con_su_id():
    p = _con_items(_item("d1:i9", "Regla", "El equipo bloquea la cuenta tras intentos fallidos " + "x" * 13000))
    assert _donde(p, "d1:i9") == []
    c = ta.cobertura([], p)
    assert c["fuentes_sin_tanda"] == ["d1:i9"] and c["total_fuentes_sin_tanda"] == 1
    assert ta.cobertura([], _p())["total_fuentes_sin_tanda"] == 0


def test_cobertura_lista_brechas_y_funciones_que_quedaron_sin_riesgo():
    p = _p()
    p["urs"]["puntos_abiertos"] = [{"texto": "Falta definir quien revisa el registro de cambios"}]
    c = ta.cobertura([], p)
    assert c["brechas_sin_riesgo"] == [{"id": "GAP-001", "titulo": "Sin copia"},
                                       {"id": "PA-001", "titulo": "Falta definir quien revisa el registro de cambios"}]
    assert c["funciones_sin_riesgo"] == [{"id": "FC-01", "titulo": "Registro de muestras"}, {"id": "FC-02", "titulo": "Reportes"}]
    assert (c["total_brechas_sin_riesgo"], c["total_funciones_sin_riesgo"]) == (2, 2)
    fila = _fila("riesgo", ["URS-001"])
    fila["campos"].update({"gap": "GAP-001", "fc": "FC-02"})
    fila["confirmado"] = {"campos": {"fc": "FC-01"}}                  # lo que la persona corrigio manda
    c = ta.cobertura([fila], p)
    assert [b["id"] for b in c["brechas_sin_riesgo"]] == ["PA-001"] and [f["id"] for f in c["funciones_sin_riesgo"]] == ["FC-02"]
    assert ta.cobertura([dict(fila, estado="descartado")], p)["total_brechas_sin_riesgo"] == 2


def test_cobertura_la_brecha_de_copia_excluida_al_ira_no_queda_como_pendiente():
    p = _p()
    p["hlra"]["gaps"][0]["titulo"] = "Sin copia de seguridad"
    ex = _fila("exclusion", ["URS-002"], texto="La copia de seguridad se evalua en el IRA.")
    assert ta.cobertura([ex], p)["brechas_sin_riesgo"] == []


def test_cobertura_da_el_titulo_de_las_fuentes_que_no_entraron():
    p = _con_items(_item("d1:i9", "Regla larga", "El equipo bloquea la cuenta " + "x" * 13000))
    assert ta.cobertura([], p)["titulos_sin_tanda"] == {"d1:i9": "Regla larga"}


# ── cada brecha y cada punto abierto se ofrece en una sola tanda ───────────────

def test_cada_brecha_se_ofrece_en_una_sola_tanda_la_del_requisito_mas_relacionado():
    p = _con_items(gaps=[("GAP-007", "Los intentos fallidos de una cuenta no quedan asentados")],
                   puntos=["El manual y el procedimiento difieren en el motivo de la baja de una muestra"])
    assert _donde(p, "GAP-007", "gaps") == ["T02"] and _donde(p, "PA-001", "gaps") == ["T01"]
    repesca = ta.repesca([], p, ta.particionar(p))
    assert sum("GAP-007" in ta.contexto_de_tanda(t, p)["gaps"] for t in repesca) == 1


def test_una_brecha_sin_ningun_requisito_parecido_va_a_la_tanda_final():
    p = _con_items(gaps=[("GAP-007", "El manual y el procedimiento fijan plazos distintos")])
    assert _donde(p, "GAP-007", "gaps") == ["T05"]


def test_la_brecha_y_su_punto_abierto_viajan_juntos():
    p = _con_items(gaps=[("GAP-007", "Bloqueo de cuenta sin aviso")], puntos=["Las fuentes difieren sobre el bloqueo de la cuenta sin aviso"])
    assert ta.pares_de_brechas(p) == {"PA-001": "GAP-007"}
    assert _donde(p, "GAP-007", "gaps") == _donde(p, "PA-001", "gaps") == ["T02"]


def test_una_brecha_que_toca_varios_requisitos_los_lleva_a_su_tanda():
    p = _con_items(gaps=[("GAP-007", "La baja de una muestra no informa los intentos fallidos de la cuenta")])
    donde = _donde(p, "GAP-007", "gaps")
    assert len(donde) == 1
    c = ta.contexto_de_tanda(_tanda(p, donde[0]), p)
    propios = set(_tanda(p, donde[0])["items"])
    assert c["relacionados"] and not set(c["relacionados"]) & propios
    assert {"URS-002", "URS-003"} <= propios | set(c["relacionados"])


# ── la brecha y su punto abierto: menos solape, con mas palabras en comun ──────

def _pares(gap, punto):
    return ta.pares_de_brechas(_con_items(gaps=[("GAP-001", gap)], puntos=[punto]))


def test_un_punto_abierto_largo_que_repite_la_brecha_se_empareja():
    assert _pares("Reimpresión de etiquetas dañadas sin conciliar frascos devueltos",
                  "El manual deja reimprimir etiquetas pero el procedimiento pide contar los frascos antes del envío") == {"PA-001": "GAP-001"}


@pytest.mark.parametrize("gap,punto", [
    ("Anulación de pedidos sin autorización previa", "El manual y el procedimiento difieren en el plazo de entrega de pedidos al cliente"),
    ("El manual y el procedimiento definen el envío", "El manual y el procedimiento definen el pesaje de cada frasco devuelto"),
    ("Etiquetas de frascos: 3 copias por lote impreso", "Etiquetas de frascos: 5 copias por lote impreso")])
def test_en_la_duda_no_se_emparejan(gap, punto):
    assert _pares(gap, punto) == {}
