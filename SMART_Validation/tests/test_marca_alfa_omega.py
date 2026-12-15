"""
Nombres de las dos aplicaciones: Alfa (validacion de sistemas) y Omega (revision y firmas).

Recorre los textos visibles de las dos (pantallas, mensajes, correos, textos de PDF nuevos, titulos de ventana) y falla si reaparece
un nombre viejo fuera de una lista corta de excepciones justificadas. Los comentarios de codigo no se miran. Tambien exige que cada
pantalla enlace su icono de pestana y que el archivo del icono exista en el lugar que sirve cada servidor.
Sin servidor ni red.
"""
import ast
import os
import re

import pytest

SV = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OMEGA = os.path.join(SV, "suite-revision-firmas")

VIEJOS = re.compile(
    r"SMART Validation|Validation Suite|Suite de Firmas|Suite de Revisi[oó]n|Revisi[oó]n y Firmas|Suite Firmas|"
    r"Gestor de Evidencias|GESTOR DE EVIDENCIAS|SMART VALIDATION|Gesti[oó]n de Evidencias GxP|GxP Document Suite|SuiteRevisionFirmas")

# (archivo relativo a SMART_Validation, texto exacto que se tolera, motivo)
EXCEPCIONES = [
    ("js/validation-suite/core/book-builder.js", "Validation Suite",
     "valor neutro de los metadatos (author/creator/producer) del PDF en marca blanca: no nombra productos"),
    ("suite-revision-firmas/static/js/validation-suite/core/book-builder.js", "Validation Suite",
     "copia del anterior (metadatos neutros en marca blanca)"),
    ("js/pdf-exportacion.js", "Validation Suite", "valor neutro del creator del PDF en marca blanca"),
    ("js/logica-modular.js", "Validation Suite",
     "se refiere al modulo interno window.ValidationSuite (el motor de documentos), no al producto"),
    ("suite-revision-firmas/app/email_resend.py", "SuiteRevisionFirmas",
     "User-Agent del cliente HTTP de correo: no es texto visible y no se cambia"),
    ("js/logica-modular.js", "Gestor de Evidencias",
     "texto del control de cambios de un documento GxP (AEX): contenido del documento, no se toca"),
]


def _quitar_comentarios_js(t):
    t = re.sub(r"<!--.*?-->", " ", t, flags=re.S)
    t = re.sub(r"/\*.*?\*/", " ", t, flags=re.S)
    return re.sub(r"(?m)(^|[\s;,{}()\[\]])//[^\n]*", r"\1", t)


def _textos_python(src):
    arbol = ast.parse(src)
    docstrings = set()
    for n in ast.walk(arbol):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body:
            p = n.body[0]
            if isinstance(p, ast.Expr) and isinstance(p.value, ast.Constant) and isinstance(p.value.value, str):
                docstrings.add(id(p.value))
    return [n.value for n in ast.walk(arbol)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def _archivos():
    out = []
    for raiz, subs, nombres in os.walk(SV):
        rel = os.path.relpath(raiz, SV).replace("\\", "/")
        if any(rel == d or rel.startswith(d + "/") for d in (
                "tests", "docs", "claude-desktop-skills", "node_modules", "lib", "fonts", "data", "agentes",
                "suite-revision-firmas/tests", "suite-revision-firmas/static/lib", "js/excel-validator")):
            continue
        for n in nombres:
            ext = os.path.splitext(n)[1].lower()
            if ext in (".html", ".js", ".py", ".bat", ".svg", ".css"):
                out.append((rel + "/" + n).lstrip("./"))
    return sorted(out)


def _textos(rel):
    ruta = os.path.join(SV, rel)
    with open(ruta, encoding="utf-8", errors="replace") as f:
        src = f.read()
    ext = os.path.splitext(rel)[1].lower()
    if ext == ".py":
        try:
            return _textos_python(src)
        except SyntaxError:
            return [src]
    if ext == ".bat":
        # las rutas (cd, set) llevan el nombre de la carpeta; solo importa lo que se muestra (title, echo)
        return [l for l in src.splitlines() if re.match(r"\s*(title|echo)\b", l, re.I)]
    return [_quitar_comentarios_js(src)]


def test_no_reaparecen_nombres_viejos():
    hallados = []
    for rel in _archivos():
        for texto in _textos(rel):
            for m in VIEJOS.finditer(texto):
                if any(rel == a and m.group(0) == t for a, t, _ in EXCEPCIONES):
                    continue
                ini = max(0, m.start() - 40)
                hallados.append("%s: ...%s..." % (rel, texto[ini:m.end() + 40].replace("\n", " ")))
    assert not hallados, "nombres viejos en textos visibles:\n" + "\n".join(hallados[:40])


def test_las_excepciones_siguen_vigentes():
    """Una excepcion que ya no se usa se saca de la lista (la lista tiene que seguir siendo corta y real)."""
    for rel, texto, motivo in EXCEPCIONES:
        assert motivo
        usada = any(texto in t for t in _textos(rel))
        assert usada, "la excepcion %s / %r ya no se usa: quitarla de EXCEPCIONES" % (rel, texto)


PANTALLAS_ALFA = ["index.html", "login.html", "app.html", "session-ended.html", "sin-acceso.html", "validator-book.html",
                  "captura/index.html"]
PANTALLAS_OMEGA = ["approval.html", "dashboard.html", "invite.html", "login.html", "pin-setup.html", "process-mining.html",
                   "review.html", "users.html"]


@pytest.mark.parametrize("rel", PANTALLAS_ALFA)
def test_pantallas_de_alfa_enlazan_su_icono(rel):
    with open(os.path.join(SV, rel), encoding="utf-8") as f:
        t = f.read()
    assert 'rel="icon" type="image/svg+xml" href="/img/alfa-icono.svg"' in t
    # un solo archivo, servido por el prefijo /img/ del servidor (publico: el login lo pide sin sesion)
    assert os.path.isfile(os.path.join(SV, "img", "alfa-icono.svg"))


@pytest.mark.parametrize("rel", PANTALLAS_OMEGA)
def test_pantallas_de_omega_enlazan_su_icono(rel):
    with open(os.path.join(OMEGA, "static", rel), encoding="utf-8") as f:
        t = f.read()
    assert 'rel="icon" type="image/svg+xml" href="img/omega-icono.svg"' in t
    assert os.path.isfile(os.path.join(OMEGA, "static", "img", "omega-icono.svg"))


@pytest.mark.parametrize("ruta,letra", [("img/alfa-icono.svg", "Alfa"), ("suite-revision-firmas/static/img/omega-icono.svg", "Omega")])
def test_iconos_sin_texto_ni_scripts(ruta, letra):
    with open(os.path.join(SV, ruta), encoding="utf-8") as f:
        t = f.read()
    assert "<script" not in t and "<text" not in t and "<style" not in t and "http" not in t.replace("http://www.w3.org/2000/svg", "")
    assert "<title>%s</title>" % letra in t
    assert 'fill="#0b2341"' in t and 'stroke="#c8921a"' in t     # escudo relleno con borde dorado (se lee a 16 px)


def test_el_servidor_de_alfa_sirve_img_y_omega_su_carpeta():
    with open(os.path.join(SV, "server.py"), encoding="utf-8") as f:
        src = f.read()
    assert '"/img/"' in src and '".svg":  "image/svg+xml"' in src
