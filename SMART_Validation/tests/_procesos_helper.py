"""Ayudas de las pruebas de los redactores con varios procesos: suman procesos con su mapa a un mundo de las pruebas de redactores.
Todo inventado."""
import json
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import mapeador_asignaciones as asig, mapeador_modelo as mm, mapeador_procesos as mp  # noqa: E402


def preparar(m):
    """Crea las tablas de procesos (migra el mapa de PR1 si el mundo ya lo tiene) y las de asignaciones."""
    mp.crear_tabla(m.db)
    asig.crear_tabla(m.db)
    mp.asegurar_primero(m.db, "P1", "adm")


def _mapa(estado, pasos):
    mapa = mm.mapa_vacio()
    mapa["estado"] = estado
    o = mm.origen("persona", confirmado=True)
    for pid, proceso, funciones, fuera in pasos:
        p = mm.paso_nuevo(pid, proceso, o)
        p["estado"] = "confirmado"
        p["confirmado_por"], p["confirmado_en"] = "adm", 2.0
        p["quien"] = {"v": "Analista", "o": o}
        p["donde"] = {"v": "LIMS Aurora", "o": o, "fuera": fuera}
        p["funciones"] = [{"id": f, "o": o} for f in funciones]
        mapa["pasos"].append(p)
        mapa["sig_id"] += 1
    mapa["inicio"] = mapa["pasos"][0]["id"] if mapa["pasos"] else None
    return mapa


def agregar_proceso(m, codigo, nombre, pasos=(), *, estado="activo", mapa_estado="cerrado", con_mapa=True, area=None, funciones=(), pid="P1"):
    """Suma el proceso `codigo` (PR2, PR3...) con su fila, su mapa (revision nueva del proyecto) y las funciones asignadas."""
    n = int(codigo[2:])
    m.con.execute("INSERT INTO mapeador_procesos (id, project_id, codigo, nombre, nombre_norm, nombre_provisorio, orden, area, estado, origen, "
                  "creado_por, creado_en) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, 'persona', 'adm', 1.0)",
                  (f"{pid}:{codigo}", pid, codigo, nombre, nombre.lower(), n, area, estado))
    if con_mapa:
        rev = (m.con.execute("SELECT COALESCE(MAX(rev), 0) AS r FROM mapeador_revisiones WHERE project_id = ?", (pid,)).fetchone()[0]) + 1
        m.con.execute("INSERT INTO mapeador_revisiones (id, project_id, rev, mapa_json, tipo, turno, autor, creado_en, proceso) "
                      "VALUES (?, ?, ?, ?, 'edicion', 0, 'adm', 2.0, ?)",
                      (f"{pid}-{codigo}-{rev}", pid, rev, json.dumps(_mapa(mapa_estado, pasos)), codigo))
    for f in funciones:
        assert asig.asignar(m.db, pid, codigo, f, origen="persona", usuario="adm")


def area(m, codigo, nombre, pid="P1"):
    m.con.execute("INSERT INTO mapeador_areas (id, project_id, codigo, nombre, nombre_norm, orden, estado, creado_por, creado_en) "
                  "VALUES (?, ?, ?, ?, ?, ?, 'activa', 'adm', 1.0)", (f"{pid}:{codigo}", pid, codigo, nombre, nombre.lower(), int(codigo[2:])))
