"""IRA: el catalogo versionado de textos, probabilidades y evidencias. Es contenido que lee un auditor: cubre todos los tipos de la ficha,
no pide nada que exija entrar al servidor o a la base de datos y no trae leyendas sobre inteligencia artificial."""
import json
import os
import re
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
from agentes import versiones  # noqa: E402
from ficha import esquema  # noqa: E402

RUTA = os.path.join(os.path.dirname(AQUI), "agentes", "redactor_ira_catalogo.json")
NIVELES = ("basica", "estandar", "exhaustiva")
ENTREGABLE = ("Captura de pantalla", "Constancia", "Certificado", "Registro", "Foto", "Copia", "Informe")
PROHIBIDO = re.compile(r"acceder|acceso (?:al|a la) (?:servidor|base)|ingres(?:ar|o) al servidor|sql|ejecut|inspeccion|sesi[oó]n remota|"
                       r"credenciales de administrador|l[ií]nea de comandos|comando", re.IGNORECASE)
LEYENDAS = re.compile(r"(?i:inteligencia artificial|\bagentes?\b|modelo de lenguaje|anthropic|claude|openai|chatgpt|\bgpt\b|gemini|"
                      r"generad[oa]s? autom[aá]ticamente|revisad[oa]s? por una persona)|\bIA\b")


def crudo() -> str:
    with open(RUTA, encoding="utf-8") as f:
        return f.read()


def catalogo() -> dict:
    return json.loads(crudo())


def cadenas(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from cadenas(v)
    elif isinstance(x, list):
        for v in x:
            yield from cadenas(v)


def _evidencias(tipo: dict) -> list:
    return [e for n in NIVELES for e in tipo["evidencia"][n]] + [tipo["evidencia_redundancia"], tipo["evidencia_deteccion"]]


def test_cubre_todos_los_tipos():
    tipos = catalogo()["tipos"]
    assert tuple(tipos) == esquema.validar_columna.__globals__["_TIPOS_COMPONENTE"]
    for nombre, t in tipos.items():
        assert set(t) == {"rotulo", "p", "modo_de_falla", "efecto", "evidencia", "evidencia_redundancia", "evidencia_deteccion"}, nombre
        assert all(isinstance(t[k], str) and t[k].strip() for k in ("rotulo", "modo_de_falla", "efecto", "evidencia_redundancia",
                                                                   "evidencia_deteccion")), nombre
        assert set(t["evidencia"]) == set(NIVELES), nombre
        assert all(1 <= len(t["evidencia"][n]) <= 3 for n in NIVELES), nombre
        assert len(set(_evidencias(t))) == len(_evidencias(t)), nombre
    assert len({t["rotulo"] for t in tipos.values()}) == len(tipos)


def test_p_entre_1_y_3():
    tipos = catalogo()["tipos"]
    uno = {"energia", "climatizacion", "cortafuegos", "directorio_de_usuarios"}
    for nombre, t in tipos.items():
        assert t["p"] == (3 if nombre == "certificado" else 1 if nombre in uno else 2), nombre


def test_motivos_de_severidad_y_profundidades():
    c = catalogo()
    assert [(s["clave"], s["valor"]) for s in c["severidad"]] == [("resto", 2), ("detiene_proceso", 3), ("datos", 4),
                                                                 ("datos_sin_restauracion", 5)]
    assert all(s["motivo"].endswith(".") and s["nivel"] for s in c["severidad"])
    assert c["profundidades"] == {"basica": "Básica", "estandar": "Estándar", "exhaustiva": "Exhaustiva"}


def test_evidencia_no_pide_acceso_a_servidor_ni_base():
    for nombre, t in catalogo()["tipos"].items():
        for e in _evidencias(t):
            assert e.startswith(ENTREGABLE), f"{nombre}: no nombra un entregable: {e}"
            assert not PROHIBIDO.search(e), f"{nombre}: {e}"


def test_sin_leyendas_de_ia():
    for t in cadenas(catalogo()):
        assert not LEYENDAS.search(t), t


def test_version_registrada():
    assert catalogo()["version"] == "R-IRA-CAT-0.1"
    assert versiones.registrada("redactor_ira.catalogo", catalogo()["version"], versiones.huella_texto(crudo()))
