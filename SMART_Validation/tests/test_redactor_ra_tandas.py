"""Redactor del RA, T5: tandas (un URS, una tanda), contexto por tanda y cobertura con exclusiones. Funciones puras; datos inventados."""
import copy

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


def test_reexporta_las_del_frs():
    assert ta.particionar is frs_ta.particionar and ta.verificar_particion is frs_ta.verificar_particion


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
    assert set(c) == {"items", "pasos", "interfaces", "roles", "frs", "funciones", "gaps"}
    assert c["frs"] == ["FRS-001", "FRS-002"]
    assert c["funciones"] == ["FC-01"] and c["gaps"] == ["GAP-001"]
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


def test_una_brecha_que_ningun_urs_menciona_viaja_en_todas_las_tandas_y_en_la_repesca():
    p = _p()
    p["hlra"]["gaps"] = [{"id": "GAP-007", "titulo": "El manual y el procedimiento fijan plazos distintos", "severidad": "ALTO", "norma": "", "seccion": 3}]
    tandas = ta.particionar(p)
    for t in tandas + ta.repesca([], p, tandas):
        assert ta.contexto_de_tanda(t, p)["gaps"] == ["GAP-007"]


# ── una fuente con un control potencial no queda fuera de todas las tandas ─────

def _con_item(nombre, detalle, modulo="Modulo sin requisitos"):
    p = _p()
    p["documentos"][0]["items"] = [{"ref": "d1:i9", "nombre": nombre, "detalle": detalle, "modulo": modulo, "decision": "usa", "tipo": "otro", "citas": []}]
    return p


def _donde(p):
    return [t["id"] for t in ta.particionar(p) if "d1:i9" in ta.contexto_de_tanda(t, p)["items"]]


def test_un_item_con_control_de_un_modulo_sin_requisitos_llega_a_la_tanda_relacionada():
    p = _p()
    por_id = {r["id"]: r for r in p["urs"]["requisitos"]}
    t = next(t for t in ta.particionar(p) if "URS-003" in t["items"])
    p = _con_item("Regla del equipo", "El equipo bloquea: " + por_id["URS-003"]["texto"])
    assert _donde(p) == [t["id"]]


def test_sin_control_o_sin_relacion_no_se_suma():
    p = _p()
    assert _donde(_con_item("Pantalla", "La pantalla muestra la cuenta y los intentos fallidos")) == []
    assert _donde(_con_item("Regla del equipo", "El equipo bloquea la puerta del vestuario nocturno")) == []


def test_el_agregado_respeta_el_tope_del_contexto():
    p = _p()
    texto = next(r["texto"] for r in p["urs"]["requisitos"] if r["id"] == "URS-003")
    assert _donde(_con_item("Regla", "El equipo bloquea: " + texto + " " + "x" * 13000)) == []
