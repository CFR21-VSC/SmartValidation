"""Contrato del proyecto `mapa-proceso/2` (E2 / T19): funcion pura sobre procesos, mapas, asignaciones y funciones."""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agentes import mapeador_contrato as mct, mapeador_modelo as mm
from test_mapeador_tramo import linea, mk

FUN = [{"id": "F-1", "nombre": "Alta", "pagina": 3}, {"id": "F-2", "nombre": "=Informe", "pagina": 4}, {"id": "F-3", "nombre": "Baja", "pagina": 5}]


def proc(codigo, nombre, orden, estado="activo", area=None, prov=False):
    return {"codigo": codigo, "nombre": nombre, "orden": orden, "estado": estado, "area": area, "nombre_provisorio": prov}


def a(proceso, fid, quitada=None, conf="ana"):
    return {"proceso": proceso, "funcion_id": fid, "origen": "persona", "confirmado_por": conf, "confirmado_en": 1.0, "creado_en": 1.0, "quitada_en": quitada}


def mapa_cerrado(n=3):
    m = linea(n)
    m["estado"] = "cerrado"
    return m


def armar():
    procesos = [proc("PR1", "Recepcion", 1, area="AR1"), proc("PR2", "Informes", 2), proc("PR3", "Viejo", 3, estado="archivado"),
                proc("PR4", "Afuera", 4, estado="fuera_alcance"), proc("PR5", "Sin mapa", 5)]
    mapas = {"PR1": {"rev": 4, "mapa": mapa_cerrado(3)}, "PR2": {"rev": 7, "mapa": linea(2)}, "PR3": {"rev": 2, "mapa": linea(2)}}
    asigs = [a("PR1", "F-1"), a("PR2", "F-2"), a("PR2", "F-1", quitada=9.0), a("PR3", "F-3")]
    return procesos, mapas, asigs


def test_contrato_2_trae_el_1_por_proceso_sin_cambios():
    procesos, mapas, asigs = armar()
    c = mct.para_proyecto(procesos, mapas, asigs, FUN, areas={"AR1": {"nombre": "Laboratorio"}})
    assert c["formato"] == "mapa-proceso/2"
    assert [p["codigo"] for p in c["procesos"]] == ["PR1", "PR2", "PR5"]
    pr1 = c["procesos"][0]
    assert pr1["contrato"] == mct.para_agentes(mapas["PR1"]["mapa"], 4, [FUN[0]])
    assert (pr1["nombre"], pr1["orden"], pr1["estado_mapa"], pr1["rev"], pr1["nombre_provisorio"], pr1["funciones"], pr1["area"]) == (
        "Recepcion", 1, "cerrado", 4, False, ["F-1"], {"codigo": "AR1", "nombre": "Laboratorio"})
    assert c["procesos"][1]["estado_mapa"] == "listo_para_cerrar" and c["procesos"][1]["funciones"] == ["F-2"] and c["procesos"][1]["area"] is None
    assert c["procesos"][2]["estado_mapa"] == "sin_mapa" and c["procesos"][2]["rev"] == 0 and c["procesos"][2]["funciones"] == []
    assert c["procesos"][2]["contrato"]["pasos"] == []
    assert mct.FORMATO_CONTRATO == "mapa-proceso/1"                               # el 1 no cambia de nombre


def test_funciones_sin_proceso_archivados_y_fuera_de_alcance():
    procesos, mapas, asigs = armar()
    c = mct.para_proyecto(procesos, mapas, asigs, FUN)
    assert c["funciones_sin_proceso"] == [{"id": "F-3", "nombre": "Baja", "pagina": 5}]       # F-3 solo estaba en un archivado
    assert c["procesos_archivados"] == ["PR3"] and c["procesos_fuera_de_alcance"] == ["PR4"]
    assert c["procesos_sin_mapa_confirmado"] == ["PR2", "PR5"]
    assert "PR4" not in [p["codigo"] for p in c["procesos"]]


def test_proyecto_sin_procesos_da_listas_vacias():
    c = mct.para_proyecto([], {}, [], FUN)
    assert c == {"formato": "mapa-proceso/2", "procesos": [], "funciones_sin_proceso": [], "procesos_sin_mapa_confirmado": [],
                 "procesos_ilegibles": [], "procesos_archivados": [], "procesos_fuera_de_alcance": []}
    assert mct.para_proyecto([], {}, [], None)["funciones_sin_proceso"] == []


def test_contrato_1_byte_a_byte_igual():
    """Golden: el contrato `mapa-proceso/1` de un mapa de referencia no cambia (lo leen los redactores)."""
    m = mapa_cerrado(4)
    texto = json.dumps(mct.para_agentes(m, 3, FUN), sort_keys=True, ensure_ascii=False)
    assert hashlib.sha256(texto.encode("utf-8")).hexdigest() == "c936e1d441c92a1b4afc6dec302213709d2a48ee4d4cb678155fb4d158e2c80c"


def test_csv_una_fila_por_paso_con_el_proceso_y_sin_inyeccion_de_formulas():
    procesos, mapas, asigs = armar()
    mapas["PR1"]["mapa"]["pasos"][0]["proceso"]["v"] = "=cmd|' /C calc'!A0"
    procesos[0]["nombre"] = "+Recepcion"
    c = mct.para_proyecto(procesos, mapas, asigs, FUN)
    filas = mct.csv_proyecto(c).split("\r\n")
    assert filas[0].split(",")[:3] == ["formato", "proceso_codigo", "proceso_nombre"]
    cuerpo = [f for f in filas[1:] if f]
    assert [f.split(",")[1] for f in cuerpo] == ["PR1"] * 3 + ["PR2"] * 2                 # PR5 no tiene mapa: ninguna fila
    assert all(f.startswith("mapa-proceso/2,PR") for f in cuerpo)
    assert "'+Recepcion" in cuerpo[0] and "'=cmd" in cuerpo[0]
    assert not any(c_.startswith(("=", "+", "-", "@")) for f in cuerpo for c_ in f.split(","))


def test_procesos_ilegibles_se_informan_y_el_resto_se_arma():
    procesos, mapas, asigs = armar()
    c = mct.para_proyecto([x for x in procesos if x["codigo"] != "PR2"], {k: v for k, v in mapas.items() if k != "PR2"}, asigs, FUN, ilegibles=["PR2"])
    assert c["procesos_ilegibles"] == ["PR2"] and [p["codigo"] for p in c["procesos"]] == ["PR1", "PR5"]
    assert mct.csv_proyecto(c).rstrip("\r\n").split("\r\n")[-1] == "# No se pudo leer el mapa de: PR2. Este contrato no lo incluye."
