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


# ── Segunda lectura: hallazgos de verificacion ───────────────────────────────────────────────────────

def item(id_, estado="aceptado", **verif):
    return {"id": id_, "estado": estado, "confirmado": {"_verif": {"v": "sostenido", "m": "ninguno", "f": [], "th": "0" * 16, **verif}} if verif else {}}


def test_hallazgos_verif_solo_si_hay_verificacion_sin_decision_y_el_item_entra():
    items = [item("a" * 32, v="parcial"), item("b" * 32, v="no_sostenido"), item("c" * 32, v="sin_verificar", c="tope"),
             item("d" * 32, v="sostenido"), item("e" * 32, v="parcial", d={"salida": "guardar_igual", "por": "ana", "en": 1.0}),
             item("f" * 32, estado="propuesto", v="parcial"), item("1" * 32, estado="descartado", v="parcial"), item("2" * 32),
             item("3" * 32, estado="fuera_alcance", v="parcial"), item("4" * 32, estado="editado", v="parcial")]
    assert av.hallazgos_de_verificacion(items) == [
        {"codigo": "verif_parcial", "donde": "a" * 32}, {"codigo": "verif_no_sostenido", "donde": "b" * 32},
        {"codigo": "verif_sin_verificar", "donde": "c" * 32}, {"codigo": "verif_parcial", "donde": "3" * 32},
        {"codigo": "verif_parcial", "donde": "4" * 32}]
    assert av.hallazgos_de_verificacion([item("x" * 32)]) == [] and av.hallazgos_de_verificacion([]) == []
    assert av.hallazgos_de_verificacion([{"id": "z" * 32, "estado": "aceptado", "confirmado": {"_verif": "roto"}}]) == []


def test_donde_de_un_hallazgo_de_verificacion_es_un_id_y_cabe_en_la_forma_permitida():
    from agentes import redactor_base_guardar as bg
    (h,) = av.hallazgos_de_verificacion([item("a" * 32, v="parcial")])
    assert bg.normalizar_hallazgos([h]) == [(h["codigo"], h["donde"])]


def test_verificar_suma_los_hallazgos_solo_si_el_perfil_declara_verificacion():
    class ConVerif:
        autoverificacion = None
        verificacion = object()
    doc = base_doc(["URS-001", "MAN", "texto"])
    con_v, _ = av.verificar(ConVerif, doc, items=[item("a" * 32, v="parcial")], documentos={})
    assert {"codigo": "verif_parcial", "donde": "a" * 32} in con_v
    sin_v, _ = av.verificar(P, doc, items=[item("a" * 32, v="parcial")], documentos={})
    assert all(not h["codigo"].startswith("verif_") for h in sin_v)                  # URS y FRS no declaran verificacion: nada cambia


# ── M4: el tope de hallazgos no recorta en silencio los de la segunda lectura ─────────────────────────────────────

class ConVerifClases:
    autoverificacion = None

    class verificacion:      # noqa: N801
        clases = ("funcion",)


def _muchos(n, prefijo="a"):
    return [item(f"{prefijo}{k:031d}", v="parcial") for k in range(n)]


def test_m4_mas_hallazgos_de_verificacion_que_el_tope_no_se_recortan_en_silencio():
    doc = base_doc(["URS-001", "MAN", "texto"])
    hs, _f = av.verificar(ConVerifClases, doc, items=_muchos(av.MAX_HALLAZGOS + 10), documentos={})
    codigos_ = [h["codigo"] for h in hs]
    assert len(hs) <= av.MAX_HALLAZGOS and "hallazgos_recortados" in codigos_            # el recorte es un hallazgo que hay que reconocer
    assert hs[-1] == {"codigo": "hallazgos_recortados", "donde": "0"}


def test_m4_los_de_verificacion_van_antes_que_los_recortados_de_otros_tipos(monkeypatch):
    llenos = [{"codigo": "texto_basura", "donde": str(k + 1)} for k in range(av.MAX_HALLAZGOS)]
    monkeypatch.setattr(av, "_autoverificar", lambda *a, **k: (list(llenos), {}))
    hs, _f = av.verificar(ConVerifClases, base_doc(["URS-001", "MAN", "texto"]), items=_muchos(3), documentos={})
    verifs = [h for h in hs if h["codigo"].startswith("verif_")]
    assert len(verifs) == 3 and len(hs) <= av.MAX_HALLAZGOS and hs[-1]["codigo"] == "hallazgos_recortados"
    # sin recorte no aparece nada nuevo
    monkeypatch.setattr(av, "_autoverificar", lambda *a, **k: ([{"codigo": "texto_basura", "donde": "1"}], {}))
    hs, _f = av.verificar(ConVerifClases, base_doc(["URS-001", "MAN", "texto"]), items=_muchos(3), documentos={})
    assert len(hs) == 4 and all(h["codigo"] != "hallazgos_recortados" for h in hs)


def test_ids_de_componente_por_categoria_se_leen_en_la_base_y_en_el_motor():
    ids = ["COMP-SW-01", "COMP-INF-02", "COMP-SEC-100", "COMP-003"]
    assert av._RE_ID.findall(" y ".join(ids)) == ids
    g = av.generico()
    assert g.RE_ID.findall(" y ".join(ids)) == ids
    assert [g.familia_de(i) for i in ids] == ["COMP-SW", "COMP-INF", "COMP-SEC", "COMP"]
    doc = base_doc(*[[i, "MAN", "texto"] for i in ids + ["COMP-SW-01"]])
    assert g.verificar_ids(doc) == [{"codigo": "id_duplicado", "donde": "COMP-SW-01"}]
