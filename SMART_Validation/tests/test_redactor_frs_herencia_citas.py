"""FRS: un requisito hereda, al leerse, las fuentes primarias del URS que traza (derivado, sin cambiar lo guardado). Datos inventados."""
import copy
import logging
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_frs_documento as dfr, redactor_frs_modelo as mod, redactor_perfil_frs as pf  # noqa: E402
from agentes import redactor_urs_documento as udoc  # noqa: E402
from _frs_helper import paquete_frs  # noqa: E402

PAQUETE = paquete_frs()
MAPA_P1, MAN_I1 = {"tipo": "mapa", "ref": "P1"}, {"tipo": "manual", "ref": "d1:i1"}


def item(urs=("URS-001",), origenes=(), **kw):
    base = {"id": "i9", "tanda": "T01", "orden": 1, "clase": "funcional", "grupo": "Registro de muestras", "texto": "registro de cada muestra con su código único",
            "origenes": [dict(o) for o in origenes], "campos": {"urs_origen": list(urs), "protocolo": "", "rotulo": "", "notificacion": ""},
            "estado": "aceptado"}
    return {**base, **kw}


def con_fuente(fuente, urs="URS-001"):
    p = copy.deepcopy(PAQUETE)
    next(r for r in p["urs"]["requisitos"] if r["id"] == urs)["fuente"] = fuente
    return p


def test_hereda_pasos_del_mapa_y_el_manual_del_urs_sin_duplicar():
    h = mod.origenes_heredados(item(), PAQUETE)
    assert {(o["tipo"], o["ref"]) for o in h["refs"]} == {("manual", "d1:i1"), ("mapa", "P1")} and h["piezas"] == []
    h = mod.origenes_heredados(item(origenes=[MAPA_P1, MAN_I1]), PAQUETE)       # lo que el requisito ya cita no se repite
    assert h == {"refs": [], "piezas": [], "documentos": []}


def test_hereda_ficha_roles_e_interfaces_como_ref():
    h = mod.origenes_heredados(item(), con_fuente("Ficha: roles | Ficha: interfaces"))
    assert h["refs"] == [{"tipo": "ficha", "ref": "roles_usuarios"}, {"tipo": "ficha", "ref": "interfaces.1"}] and h["piezas"] == []


def test_hereda_ficha_instalacion_si_la_ficha_la_tiene_y_la_inexistente_queda_como_texto():
    p = con_fuente("Ficha: instalación | Ficha: IA | Ficha: inventada")
    h = mod.origenes_heredados(item(), p)
    assert h["refs"] == [] and h["piezas"] == ["Ficha: instalación", "Ficha: IA", "Ficha: inventada"]        # la ficha del paquete no las trae
    p["ficha"]["instalacion"] = {"entorno": "servidor del laboratorio"}
    h = mod.origenes_heredados(item(), p)
    assert h["refs"] == [{"tipo": "ficha", "ref": "instalacion"}] and h["piezas"] == ["Ficha: IA", "Ficha: inventada"]
    p2 = con_fuente("Ficha: interfaces")
    p2["ficha"].pop("interfaces")
    assert mod.origenes_heredados(item(), p2) == {"refs": [], "piezas": ["Ficha: interfaces"], "documentos": []}


def test_la_herencia_de_ficha_no_repite_lo_que_el_requisito_ya_cita():
    h = mod.origenes_heredados(item(origenes=[{"tipo": "ficha", "ref": "interfaces.1"}]), con_fuente("Ficha: interfaces | Ficha: roles"))
    assert h["refs"] == [{"tipo": "ficha", "ref": "roles_usuarios"}]


def test_pieza_manual_con_un_solo_candidato_se_resuelve_a_ref():
    h = mod.origenes_heredados(item(urs=("URS-002",)), PAQUETE)
    assert h["refs"] == [{"tipo": "manual", "ref": "d1:i2"}] and h["piezas"] == []


def test_pieza_manual_ambigua_queda_como_pieza_en_la_columna():
    p = copy.deepcopy(PAQUETE)
    gemelo = copy.deepcopy(p["documentos"][0]["items"][0])
    gemelo.update(ref="d1:i9", clave="i9", nombre="Alta de lote")
    p["documentos"][0]["items"].append(gemelo)           # misma seccion y pagina que d1:i1
    h = mod.origenes_heredados(item(), p)
    assert h["refs"] == [{"tipo": "mapa", "ref": "P1"}] and h["piezas"] == ["MAN-X-001 v1 §4.2 pág. 3"] and h["documentos"] == ["d1"]
    fila = pf.fila_publica(item(id="x"), p)
    assert "MAN-X-001 v1 §4.2 pág. 3" in fila["fuente"].split(" | ")        # nada se pierde en silencio


def test_pieza_manual_sin_candidato_conserva_el_texto_con_el_codigo_del_documento():
    h = mod.origenes_heredados(item(urs=("URS-NF-001",)), PAQUETE)
    assert h["refs"] == [] and h["piezas"] == ["MAN-X-001 v1 §7.1 pág. 9"]
    p = copy.deepcopy(PAQUETE)
    p["documentos"].append({**copy.deepcopy(p["documentos"][0]), "documento_id": "d2", "codigo": "MAN-Y-002", "items": []})
    assert mod.origenes_heredados(item(urs=("URS-NF-001",)), p)["piezas"] == ["MAN §7.1 (pág. 9)"]      # sigla repetida: queda el texto del URS


def test_fila_publica_fuente_incluye_las_citas_del_urs_y_la_carencia():
    p = con_fuente("MAN §4.2 (pág. 3) | Mapa P1 | " + udoc.FRASE_CARENCIA)
    fila = pf.fila_publica(item(origenes=[{"tipo": "ficha", "ref": "interfaces.1"}]), p)
    assert fila["fuente"].split(" | ") == ["Ficha: interfaces", "MAN-X-001 v1 §4.2 pág. 3", "Mapa de procesos", udoc.FRASE_CARENCIA]
    assert fila["origenes_heredados"] == [{"tipo": "manual", "ref": "d1:i1"}, {"tipo": "mapa", "ref": "P1"}]
    assert fila["origenes"] == [{"tipo": "ficha", "ref": "interfaces.1"}]        # lo guardado no cambia


def test_sin_paquete_o_sin_urs_la_fila_no_hereda_nada():
    assert pf.fila_publica(item(), None)["origenes_heredados"] == []
    assert pf.fila_publica(item(urs=("URS-999",)), PAQUETE)["origenes_heredados"] == []


def test_documentos_citados_incluye_el_manual_del_urs():
    assert [d["documento_id"] for d in dfr._documentos_citados([item()], PAQUETE)] == ["d1"]
    assert dfr._documentos_citados([item(urs=("URS-NF-001",))], PAQUETE)[0]["documento_id"] == "d1"      # pieza no resuelta, sigla unica
    assert dfr._documentos_citados([item(urs=("URS-NF-002",), campos={"urs_origen": []})], PAQUETE) == []


def test_trabajo_viejo_hereda_igual():
    viejo = {k: v for k, v in item().items() if k in ("id", "tanda", "orden", "clase", "grupo", "texto", "origenes", "campos", "estado")}
    fila = pf.fila_publica(viejo, PAQUETE)
    assert fila["origenes_heredados"] and "MAN-X-001 v1 §4.2 pág. 3" in fila["fuente"]


def test_no_copia_texto_en_logs_y_un_fallo_deja_la_pieza_textual(capsys, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    p = con_fuente("MAN §4.2 (pág. 3) | Mapa P1")
    mod.origenes_heredados(item(), p)
    pf.fila_publica(item(), p)

    def falla(*a, **k):
        raise KeyError("texto libre")
    monkeypatch.setattr(mod, "_resolver_pieza", falla)
    h = mod.origenes_heredados(item(), p)           # no lanza: el resolver falla y la pieza queda como texto
    assert h["refs"] == [] and h["piezas"] == ["MAN §4.2 (pág. 3)", "Mapa P1"]
    cap = capsys.readouterr()
    assert cap.out == "" and cap.err == "" and caplog.records == []


def test_el_documento_arma_las_referencias_con_el_manual_que_cita_el_urs():
    items = [item(id="a", origenes=[]), item(id="b", origenes=[])]
    for k, i in enumerate(items):
        i["orden"] = k
    d = dfr._documentos_citados(items, PAQUETE)
    assert [x["codigo"] for x in d] == ["MAN-X-001"]
