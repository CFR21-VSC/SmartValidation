"""Autoverificacion en modo «agregar»: lo que ya traia el documento base se descuenta por contenido, no por numero de seccion."""
import copy
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

from agentes import redactor_base_autoverificar as av  # noqa: E402


class P:
    autoverificacion = None


def tabla(titulo, filas):
    return {"tipo": "tabla", "titulo": titulo, "columnas": ["ID", "Fuente", "Texto"], "filas": filas}


def base_doc(*filas):
    return {"type": "URS", "secciones": [tabla("REQUERIMIENTOS FUNCIONALES", [list(f) for f in filas])]}


def codigos(base, doc):
    hs, _f = av.verificar(P, doc, base=base, documentos={})
    return {(h["codigo"]) for h in hs}, hs


def test_una_norma_vieja_en_la_tabla_no_tapa_una_norma_nueva():
    base = base_doc(["URS-001", "MAN", "cumplir con ISO 17025 en los informes"])
    doc = copy.deepcopy(base)
    doc["secciones"][0]["filas"].append(["URS-002", "MAN", "emitir certificados segun ISO 9001 y FDA Guidance"])
    solo_nuevo, _ = codigos(None, doc)
    assert "norma_no_tabulada" in solo_nuevo
    con_base, hs = codigos(base, doc)
    assert "norma_no_tabulada" in con_base and {h["donde"] for h in hs if h["codigo"] == "norma_no_tabulada"} == {"1"}
    assert "norma_no_tabulada" not in codigos(base, base)[0]


def test_basura_y_frase_viejas_no_tapan_las_nuevas():
    base = base_doc(["URS-001", "MAN", "valor undefined; generado con IA y revisado por una persona; ISO 17025"])
    doc = copy.deepcopy(base)
    doc["secciones"][0]["filas"].append(["URS-002", "MAN", "otro valor undefined en la salida"])
    doc["secciones"][0]["filas"].append(["URS-003", "MAN", "documento redactado con asistencia de IA"])
    cods, _ = codigos(base, doc)
    assert "texto_basura" in cods and "frase_prohibida" in cods
    assert codigos(base, base)[0] & {"texto_basura", "frase_prohibida", "norma_no_tabulada"} == set()


def test_insertar_una_tabla_en_el_medio_no_imputa_lo_viejo_a_lo_nuevo():
    base = {"type": "URS", "secciones": [tabla("A", [["URS-001", "MAN", "usar ISO 17025 siempre"]]),
                                         tabla("B", [["URS-002", "MAN", "valor undefined heredado"]])]}
    doc = copy.deepcopy(base)
    doc["secciones"].insert(1, tabla("NUEVA", [["URS-003", "MAN", "una fila limpia del sistema"]]))
    cods, hs = codigos(base, doc)
    assert not (cods & {"texto_basura", "norma_no_tabulada", "frase_prohibida"}), hs


def test_una_comprobacion_que_lanza_deja_un_hallazgo_con_su_nombre_y_sin_texto():
    g = av.generico()
    doc = {"type": "URS", "secciones": [{"tipo": "texto", "titulo": "A", "contenido": "ver sección 9 «Inexistente»"},
                                        {"tipo": "caja-nota", "titulo": "SECRETO-DEL-DOCUMENTO", "filas": 5}]}
    hs = g.verificar_documento(doc)
    fallos = [h for h in hs if h["codigo"] == "autoverificacion_fallo"]
    assert fallos and all(h["donde"].startswith("verificar_") for h in fallos), hs
    assert "SECRETO" not in str(hs)
    assert "autoverificacion_fallo" in g.CODIGOS and "autoverificacion_fallo" in g.DESCRIPCIONES
    assert not [h for h in g.verificar_documento({"type": "URS", "secciones": [{"tipo": "texto", "titulo": "A", "contenido": "ok"}]})
                if h["codigo"] == "autoverificacion_fallo"]
