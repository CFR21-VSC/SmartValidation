"""Los JSON que escribe Python para las pruebas de Node llevan un sello (ruta del arbol y huella del armador): Node se niega a leer uno
viejo o escrito por otro worktree."""
import json
import os
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)

import _sello_generado as sg  # noqa: E402

LEER = "const S=require(process.argv[1]);const d=S.leerGenerado(process.argv[2]);console.log(JSON.stringify(Object.keys(d)));"


def node(ruta):
    return subprocess.run(["node", "-e", LEER, os.path.join(AQUI, "ui", "_sello.cjs"), ruta], capture_output=True, text=True)


def test_node_lee_el_json_sellado_y_rechaza_el_viejo_o_ajeno():
    with tempfile.TemporaryDirectory() as d:
        ruta = os.path.join(d, "x.json")
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump({"caso": 1}, f)
        assert node(ruta).returncode != 0                                   # sin sello
        sg.escribir(ruta)
        r = node(ruta)
        assert r.returncode == 0 and "caso" in r.stdout, r.stderr
        s = json.load(open(ruta + ".sello", encoding="utf-8"))
        for campo in ("arbol", "huella"):
            malo = dict(s, **{campo: "otro"})
            json.dump(malo, open(ruta + ".sello", "w", encoding="utf-8"))
            assert node(ruta).returncode != 0, campo
        json.dump(s, open(ruta + ".sello", "w", encoding="utf-8"))
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump({"caso": 2}, f)                                       # el JSON cambio despues del sello
        assert node(ruta).returncode != 0
