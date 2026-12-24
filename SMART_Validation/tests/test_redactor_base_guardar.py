"""Base comun de redactores, T5: guardado generico con freno del motor, lectura real de documents y aviso de desactualizado.

Sin servidor ni motor: dependencias falsas inyectadas; almacen SQLite. Perfil de prueba tipo HLRA que lee un URS de arriba."""
import dataclasses
import os
import sys
from datetime import datetime, timezone

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_base_almacen as ba, redactor_base_guardar as bg, redactor_base_revisiones as rv  # noqa: E402
from agentes.redactor_base_perfil import CampoConfirmar, Perfil  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401
from test_redactor_base_almacen import KW, sembrar  # noqa: E402

AHORA = datetime(2026, 12, 19, tzinfo=timezone.utc)
SIN_DIF = {"CRITICO": [], "MAYOR": [], "MENOR": []}


def _armar(items, paquete, *, inventario, base, meta, confirmaciones):
    return {"documento": {"type": "HLRA", "n": len(items), "confirmaciones": confirmaciones,
                          "secciones": [{"tipo": "texto", "titulo": "PROPÓSITO", "bloques": [{"texto": "Texto fijo."}]}]},
            "ids": {f["id"]: f"HLRA-{i + 1:03d}" for i, f in enumerate(items)}}


PERFIL = Perfil(tipo="HLRA", agente="redactor_urs", documento="HLRA", decisiones=("aceptar", "editar", "descartar", "pendiente"),
                documentos_arriba=("URS",), frenan_al_guardar=("URS",), razon_cambio="documento_cambio", razon_aprobado="documento_aprobado",
                campos_item=(CampoConfirmar("S", "S", "entero", minimo=1, maximo=5, clases=("funcion",)),),
                campos_documento=lambda paquete=None: (CampoConfirmar("P", "P", "entero", minimo=1, maximo=3),),
                armar=_armar)
PAQUETE = {"sistema": {"nombre": "x"}, "documentos": []}


class Mundo:
    def __init__(self, arriba=None, propio=None, bloqueos_antes=(), bloqueos_despues=None, huella_ok=True):
        self.docs = {"URS": arriba, "HLRA": propio}
        self.escrito = []
        self.payloads = []
        self.leidas = []
        self.eventos = []
        self.bloqueos_antes, self.bloqueos_despues = list(bloqueos_antes), bloqueos_despues
        self.criticos = []
        self.llamadas_pack = 0

    def leer_documento(self, db, pid, tipo, con_contenido=False):
        self.leidas.append(tipo)
        v = self.docs.get(tipo)
        if v is not None and con_contenido and "contenido" not in v and not v.get("ambiguo"):
            v = {**v, "contenido": {"docType": tipo}}
        return v

    def pack(self, pid, docs, para):
        self.llamadas_pack += 1
        bl = self.bloqueos_antes if self.llamadas_pack == 1 or self.bloqueos_despues is None else self.bloqueos_despues
        return 200, {"idInventory": {}, "blockingIssues": list(bl)}

    def escribir(self, db, pid, tipo, payload, expected_rev=None):
        self.escrito.append((tipo, expected_rev))
        self.payloads.append(payload)
        return {"ok": True, "code": "HLRA-X", "rev": (expected_rev or 0) + 1, "created": not expected_rev}

    def guardar(self, db, tid, total=2, perfil=PERFIL, paquete=PAQUETE, huella="h" * 64, **kw):
        return bg.guardar(
            db, perfil, "P1", tid, "adm", "1.1.1.1", confirmo_total=total, leer_documentos=lambda d, p: {"URS": {}},
            leer_fuentes=lambda d, p: {"ok": True, "paquete": paquete}, leer_documento=self.leer_documento,
            calcular_pack=self.pack, analizar=lambda p, d: {}, diferencias=lambda a, b: {"CRITICO": self.criticos},
            escribir=self.escribir, auditar=lambda *a: self.eventos.append(a) or True, ahora=AHORA, **kw)


@pytest.fixture(autouse=True)
def _huella(monkeypatch):
    monkeypatch.setattr(bg.fu, "huella_paquete", lambda p: "h" * 64)


def listo(db, revisiones=None, confirmar_doc=True, decidir=True, modo="nuevo", **kw):
    tid = sembrar(db, revisiones=revisiones, modo=modo, **kw) if revisiones is not None else sembrar(db, modo=modo, **kw)
    ids = [f["id"] for f in ba.filas_de(db, tid)]
    if decidir:
        ba.decidir(db, PERFIL, "P1", tid, ids, {"decision": "aceptar", "confirmar": {"S": 3}}, "adm")
    if confirmar_doc:
        ba.confirmar_documento(db, PERFIL, "P1", tid, {"P": 2}, "adm", paquete=PAQUETE)
    return tid


def rev(n, estado="draft"):
    return {"rev": n, "estado": estado, "actualizado_en": 1.0}


def test_guarda_y_audita_con_la_accion_del_agente(db):
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid)
    assert r["ok"] is True and r["agregados"] == 2 and m.escrito == [("HLRA", 0)] and r["avisos"] == []
    assert m.eventos[0][2] == "redactor_urs_guardar" and "HLRA guardado como borrador" in m.eventos[0][4]


def test_desactualizado_bloquea(db):
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(4))
    r = m.guardar(db, tid)
    assert r["status"] == 409 and r["reason"] == "desactualizado" and r["documentos"] == ["URS"] and m.escrito == []


def test_desactualizado_se_dice_aunque_tambien_cambiaron_las_fuentes(db, monkeypatch):
    tid = listo(db, revisiones={"URS": 3})
    monkeypatch.setattr(bg.fu, "huella_paquete", lambda p: "x" * 64)       # las fuentes tambien cambiaron
    m = Mundo(arriba=rev(4))
    r = m.guardar(db, tid)
    assert r["status"] == 409 and r["reason"] == "desactualizado" and r["documentos"] == ["URS"] and m.escrito == []


def test_sin_frenos_el_orden_es_el_de_siempre(db, monkeypatch):
    tid = listo(db, revisiones={"URS": 3})
    monkeypatch.setattr(bg.fu, "huella_paquete", lambda p: "x" * 64)
    p = dataclasses.replace(PERFIL, frenan_al_guardar=())
    m = Mundo(arriba=rev(4))
    r = m.guardar(db, tid, perfil=p)
    assert r["status"] == 409 and r["reason"] == "fuentes_cambiaron" and m.escrito == []


@pytest.mark.parametrize("antes,ahora", [(None, rev(2)), (2, None), (2, {"ambiguo": True})])
def test_desactualizado_aparece_o_desaparece_el_documento_de_arriba(db, antes, ahora):
    tid = listo(db, revisiones={"URS": antes})
    m = Mundo(arriba=ahora)
    r = m.guardar(db, tid)
    assert r["reason"] == "desactualizado" and m.escrito == []


def test_el_documento_de_arriba_solo_informa_si_no_frena(db):
    tid = listo(db, revisiones={"URS": 3})
    p = dataclasses.replace(PERFIL, frenan_al_guardar=())
    r = Mundo(arriba=rev(9)).guardar(db, tid, perfil=p)
    assert r["ok"] is True


def test_la_lectura_sale_de_leer_documento(db):
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    assert m.guardar(db, tid)["ok"] is True
    assert "URS" in m.leidas and "HLRA" in m.leidas


def test_pendientes_de_documento_frenan(db):
    tid = listo(db, revisiones={"URS": 3}, confirmar_doc=False)
    r = Mundo(arriba=rev(3)).guardar(db, tid)
    assert r["reason"] == "faltan_confirmaciones" and r["sin_doc_P"] == 1


def test_bloqueos_nuevos_frenan_y_previos_avisan(db):
    previo = {"code": "X", "id": "A-1"}
    nuevo = {"code": "Y", "id": "A-2"}
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3), bloqueos_antes=[previo], bloqueos_despues=[previo, nuevo])
    r = m.guardar(db, tid)
    assert r["reason"] == "bloqueos_de_coherencia" and r["total_bloqueos"] == 1 and m.escrito == []
    m2 = Mundo(arriba=rev(3), bloqueos_antes=[previo], bloqueos_despues=[previo])
    r2 = m2.guardar(db, tid)
    assert r2["ok"] is True and r2["total_avisos_previos"] == 1


def test_gaps_no_frenan(db):
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    m.criticos = [{"bucket": "gaps", "code": "g"}]
    assert m.guardar(db, tid)["ok"] is True


def test_el_documento_ya_existente_en_modo_nuevo(db):
    tid = listo(db, revisiones={"URS": 3})
    r = Mundo(arriba=rev(3), propio=rev(1)).guardar(db, tid)
    assert r["reason"] == "documento_cambio"


def test_guardado_dos_veces_409_ya_guardado(db):
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    assert m.guardar(db, tid)["ok"] is True
    assert m.guardar(db, tid)["reason"] == "ya_guardado"


def test_aprobado_usa_la_razon_del_perfil(db):
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    m.escribir = lambda *a, **k: {"ok": False, "reason": "aprobado", "status": 409}
    assert m.guardar(db, tid)["reason"] == "documento_aprobado"


def test_revisiones_helpers():
    assert rv.a_guardar({"URS": rev(3), "VP": None, "X": {"ambiguo": True}}) == {"URS": 3, "VP": None, "X": None}
    assert rv.desactualizados({"URS": 3}, {"URS": rev(3)}) == []
    assert rv.desactualizados({"URS": 3}, {"URS": rev(4, "approved")}) == [{"documento": "URS", "rev_leida": 3, "rev_actual": 4}]


# ── autoverificacion obligatoria antes de guardar ───────────────────────────────────────────────────────────────

class _Decl:
    """Declaracion minima: un calculo que siempre encuentra algo (lo que sea que el perfil declare entra como hallazgo)."""
    prefijos, refs, afirmaciones, completitud, menciones, ignorables = (), {}, (), (), (), ()

    def __init__(self, calculo):
        self.calculos = (calculo,)


def test_si_la_autoverificacion_encuentra_algo_no_se_guarda_nada_y_se_audita_sin_texto_libre(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = dataclasses.replace(PERFIL, autoverificacion=_Decl(lambda ctx: [("total_frs", "FRS-001"), ("herencia_tipo", "FRS-002"), ("id_secuencia", "TEXTO LIBRE DEL CLIENTE")]))
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil)
    assert r["ok"] is False and r["status"] == 422 and r["reason"] == "autoverificacion"
    assert r["total_hallazgos"] == 5                                                       # los 3 de arriba y los 2 ids que el armador de mentira asigna sin escribirlos
    assert {"codigo": "total_frs", "donde": "FRS-001"} in r["hallazgos"] and {"codigo": "herencia_tipo", "donde": "FRS-002"} in r["hallazgos"]
    assert {"codigo": "id_secuencia", "donde": "0"} in r["hallazgos"]                  # un `donde` que no es id ni numero no sale
    assert m.escrito == [] and m.llamadas_pack == 1                                      # nada escrito y ni siquiera el segundo pack
    assert ba.obtener(db, "P1", tid)["guardado_en"] is None                              # el trabajo sigue sin guardar: la revision no sube
    assert len(m.eventos) == 1 and m.eventos[0][2] == "redactor_urs_autoverificacion"
    texto = m.eventos[0][4]
    assert "total_frs x1" in texto and "TEXTO LIBRE" not in texto and "FRS-001" not in texto
    assert {h["codigo"] for h in r["hallazgos"]} >= {"id_asignado_ausente"}


def test_una_falla_de_la_propia_verificacion_tampoco_guarda(db):
    def roto(ctx):
        raise RuntimeError("TEXTO LIBRE")
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=dataclasses.replace(PERFIL, autoverificacion=_Decl(roto)))
    assert r["reason"] == "autoverificacion" and r["hallazgos"] == [{"codigo": "autoverificacion_fallo", "donde": "0"}] and m.escrito == []


def test_un_documento_sin_secciones_no_se_guarda(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = dataclasses.replace(PERFIL, armar=lambda items, paquete, **kw: {"documento": {"docType": "HLRA"}, "ids": {}})
    m = Mundo(arriba=rev(3))
    assert m.guardar(db, tid, perfil=perfil)["reason"] == "autoverificacion" and m.escrito == []


# ── salidas de la autoverificacion: guardar igual y corregir (nunca un bucle sin salida) ─────────────────────────────

import re as _re  # noqa: E402
from agentes import redactor_base_autoverificar as _av  # noqa: E402


def _cierto(ctx, s):
    return (len(ctx["items"]),)


def _perfil_con(texto, *, corregible=True, calculo=None, extra=()):
    """Perfil cuyo armador escribe `texto` y que declara una afirmacion «Se aceptaron N requisitos.» (N = items)."""
    def armar(items, paquete, *, inventario, base, meta, confirmaciones):
        d = _armar(items, paquete, inventario=inventario, base=base, meta=meta, confirmaciones=confirmaciones)
        d["documento"]["secciones"][0]["bloques"].append({"texto": texto})
        d["documento"]["secciones"] += list(extra)
        d["ids"] = {}
        return d
    decl = _av.Declaracion(afirmaciones=(_av.Afirmacion("total_filas", r"Se aceptaron (\d+) requisitos\.", _cierto, corregible=corregible),),
                           calculos=(calculo,) if calculo else ())
    return dataclasses.replace(PERFIL, armar=armar, autoverificacion=decl)


def _guardar_texto(m, db, tid, perfil, **kw):
    return m.guardar(db, tid, perfil=perfil, **kw)


def test_hallazgo_con_correccion_determinista_la_ofrece_y_aplicarla_rearma_y_guarda_sin_hallazgos(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = _perfil_con("Se aceptaron 9 requisitos.")
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil)
    assert r["status"] == 422 and r["salteable"] is True
    assert r["hallazgos"] == [{"codigo": "total_filas", "donde": "1", "correccion": {"a": "2"}}]
    assert m.escrito == []
    r2 = m.guardar(db, tid, perfil=perfil, corregir=[("total_filas", "1")])
    assert r2["ok"] is True and "autoverificacion_aceptada" not in r2          # corregido: no hace falta saltear nada
    texto = m.payloads[0]["secciones"][0]["bloques"][-1]["texto"]
    assert texto == "Se aceptaron 2 requisitos." and _av.CLAVE_ACEPTADOS not in m.payloads[0]
    assert [e[2] for e in m.eventos] == ["redactor_urs_autoverificacion", "redactor_urs_autoverificacion_corregida", "redactor_urs_guardar"]
    assert "9 requisitos" not in m.eventos[1][4] and "Se aceptaron" not in m.eventos[1][4]


def test_un_valor_regulatorio_no_trae_correccion_y_pedirla_no_hace_nada(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = _perfil_con("Se aceptaron 9 requisitos.", corregible=False)
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil, corregir=[("total_filas", "1")])
    assert r["status"] == 422 and r["hallazgos"] == [{"codigo": "total_filas", "donde": "1"}] and m.escrito == []
    assert all(not e[2].endswith("_corregida") for e in m.eventos)


def test_guardar_igual_con_la_lista_exacta_guarda_deja_rastro_en_el_documento_y_audita_sin_texto_libre(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = _perfil_con("Se aceptaron 9 requisitos.", corregible=False)
    m = Mundo(arriba=rev(3))
    assert m.guardar(db, tid, perfil=perfil)["status"] == 422 and m.escrito == []
    r = m.guardar(db, tid, perfil=perfil, aceptados=[("total_filas", "1")])
    assert r["ok"] is True and r["autoverificacion_aceptada"] == [{"codigo": "total_filas", "donde": "1"}] and r["total_autoverificacion_aceptada"] == 1
    doc = m.payloads[0]
    assert doc[_av.CLAVE_ACEPTADOS] == [{"codigo": "total_filas", "donde": "1", "fecha": "2026-12-19"}]
    assert doc["secciones"][0]["bloques"][-1]["texto"] == "Se aceptaron 9 requisitos."      # lo escrito es lo armado, sin tocar
    acept = [e for e in m.eventos if e[2] == "redactor_urs_autoverificacion_aceptada"]
    assert len(acept) == 1 and acept[0][1] == "adm" and "total_filas x1" in acept[0][4] and "9 requisitos" not in acept[0][4]
    assert ba.obtener(db, "P1", tid)["guardado_en"] is not None


@pytest.mark.parametrize("aceptados", [None, [], [("otro_codigo", "1")], [("total_filas", "2")]])
def test_aceptacion_en_blanco_o_que_no_cubre_el_hallazgo_se_rechaza(db, aceptados):
    tid = listo(db, revisiones={"URS": 3})
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=_perfil_con("Se aceptaron 9 requisitos.", corregible=False), aceptados=aceptados)
    assert r["status"] == 422 and r["reason"] == "autoverificacion" and m.escrito == []
    assert ba.obtener(db, "P1", tid)["guardado_en"] is None


def test_aceptacion_parcial_con_dos_hallazgos_se_rechaza_y_dice_cuantos_son_nuevos(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = _perfil_con("Se aceptaron 9 requisitos.", corregible=False, calculo=lambda ctx: [("herencia_tipo", "FRS-002")])
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil, aceptados=[("total_filas", "1")])
    assert r["status"] == 422 and r["nuevos"] == 1 and m.escrito == []
    assert {h["codigo"] for h in r["hallazgos"]} == {"total_filas", "herencia_tipo"}
    ok = m.guardar(db, tid, perfil=perfil, aceptados=[("total_filas", "1"), ("herencia_tipo", "FRS-002")])
    assert ok["ok"] is True and ok["total_autoverificacion_aceptada"] == 2


def test_un_hallazgo_nuevo_despues_de_aceptar_se_rechaza(db):
    """La persona vio y acepto un hallazgo; antes de reenviar, otro aparece (las fuentes o la propuesta cambiaron): no se guarda."""
    tid = listo(db, revisiones={"URS": 3})
    estado = {"extra": False}
    perfil = _perfil_con("Se aceptaron 9 requisitos.", corregible=False, calculo=lambda ctx: [("herencia_tipo", "FRS-002")] if estado["extra"] else [])
    m = Mundo(arriba=rev(3))
    vistos = m.guardar(db, tid, perfil=perfil)["hallazgos"]
    estado["extra"] = True
    r = m.guardar(db, tid, perfil=perfil, aceptados=[(h["codigo"], h["donde"]) for h in vistos])
    assert r["status"] == 422 and r["nuevos"] == 1 and m.escrito == []
    assert m.guardar(db, tid, perfil=perfil, aceptados=[(h["codigo"], h["donde"]) for h in r["hallazgos"]])["ok"] is True


def test_documento_sin_secciones_no_es_salteable_ni_aceptando_todo(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = dataclasses.replace(PERFIL, armar=lambda items, paquete, **kw: {"documento": {"docType": "HLRA"}, "ids": {}})
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil)
    assert r["status"] == 422 and r["salteable"] is False
    r2 = m.guardar(db, tid, perfil=perfil, aceptados=[(h["codigo"], h["donde"]) for h in r["hallazgos"]])
    assert r2["status"] == 422 and r2["salteable"] is False and m.escrito == []


def test_la_falla_de_la_propia_verificacion_se_puede_guardar_igual(db):
    def roto(ctx):
        raise RuntimeError("TEXTO LIBRE")
    tid = listo(db, revisiones={"URS": 3})
    perfil = dataclasses.replace(PERFIL, autoverificacion=_Decl(roto))
    m = Mundo(arriba=rev(3))
    assert m.guardar(db, tid, perfil=perfil)["hallazgos"] == [{"codigo": "autoverificacion_fallo", "donde": "0"}]
    r = m.guardar(db, tid, perfil=perfil, aceptados=[("autoverificacion_fallo", "0")])
    assert r["ok"] is True and m.payloads[0][_av.CLAVE_ACEPTADOS][0]["codigo"] == "autoverificacion_fallo"


def test_todo_codigo_de_todo_perfil_tiene_salida_ningun_bucle(db):
    """Para cada codigo que el motor o un perfil puede emitir, el hallazgo se rechaza la primera vez y se guarda igual la segunda."""
    import glob
    codigos = set(_av.generico().CODIGOS) | {"id_secuencia", "id_preexistente", "id_asignado_ausente", "id_sin_item", "inventario_invalido", "fila_previa_alterada",
                                             "autoverificacion_fallo"}
    for f in glob.glob(os.path.join(os.path.dirname(AQUI), "agentes", "redactor_*_autoverificar.py")):
        codigos |= set(_re.findall(r'\("([a-z][a-z_]{3,40})", ', open(f, encoding="utf-8").read()))
        codigos |= set(_re.findall(r'Afirmacion\("([a-z][a-z_]{3,40})"', open(f, encoding="utf-8").read()))
    assert len(codigos) > 40
    for c in sorted(codigos):
        tid = listo(db, revisiones={"URS": 3})
        perfil = dataclasses.replace(PERFIL, autoverificacion=_Decl(lambda ctx, c=c: [(c, "1")]))
        m = Mundo(arriba=rev(3))
        r = m.guardar(db, tid, perfil=perfil)
        vistos = [(h["codigo"], h["donde"]) for h in r["hallazgos"]]
        assert r["status"] == 422 and r["salteable"] is True and ((c, "1") in vistos or c == "autoverificacion_fallo"), c
        assert m.guardar(db, tid, perfil=perfil, aceptados=vistos)["ok"] is True, c


def test_normalizar_hallazgos_valida_forma_tamano_y_donde():
    n = bg.normalizar_hallazgos
    assert n(None) == [] and n([]) == [] and n([{"codigo": "total_frs", "donde": "FRS-001"}, {"codigo": "x_y", "donde": "12 -> 3"}]) == [("total_frs", "FRS-001"), ("x_y", "12 -> 3")]
    for malo in ("x", {"codigo": "a", "donde": "1"}, [["a", "1"]], [{"codigo": "a"}], [{"codigo": "a", "donde": "1", "x": 1}], [{"codigo": "A b", "donde": "1"}],
                 [{"codigo": "a_b", "donde": "texto libre del documento"}], [{"codigo": "a_b", "donde": 1}], [{"codigo": "a_b", "donde": "1"}] * (_av.MAX_HALLAZGOS + 1),
                 [{"codigo": "a" * 70, "donde": "1"}]):
        assert n(malo) is None, malo
    assert n([{"codigo": "a_b", "donde": "1"}] * _av.MAX_HALLAZGOS) is not None


def test_agregar_conserva_lo_aceptado_antes_y_suma_lo_nuevo(db):
    """En modo agregar, la base ya traia un hallazgo aceptado en otra sesion: queda y se suma el de ahora, sin duplicar."""
    previo = {"codigo": "total_filas", "donde": "1", "fecha": "2026-01-01"}
    tid = listo(db, revisiones={"URS": 3}, modo="agregar", base_rev=4)
    perfil = _perfil_con("Se aceptaron 9 requisitos.", corregible=False)
    m = Mundo(arriba=rev(3), propio={"rev": 4, "estado": "draft", "contenido": {"type": "HLRA", "secciones": [], _av.CLAVE_ACEPTADOS: [previo]}})
    r = m.guardar(db, tid, perfil=perfil, aceptados=[("total_filas", "1")])
    assert r["ok"] is True
    regs = m.payloads[0][_av.CLAVE_ACEPTADOS]
    assert regs[0] == previo and len(regs) == 1            # el mismo hallazgo no se duplica; el anterior queda con su fecha


def _nuevo_bloqueo():
    return {"code": "ORPHAN_NUEVO", "severity": "BLOCKING", "ids": ["URS-099"]}


def _eventos_de_decision(m):
    return [e[2] for e in m.eventos if e[2].endswith("_autoverificacion_corregida") or e[2].endswith("_autoverificacion_aceptada")]


def test_si_el_guardado_no_ocurre_no_se_asienta_la_decision_como_hecha(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = _perfil_con("Se aceptaron 9 requisitos.")
    m = Mundo(arriba=rev(3), bloqueos_antes=[], bloqueos_despues=[_nuevo_bloqueo()])
    r = m.guardar(db, tid, perfil=perfil, corregir=[("total_filas", "1")])
    assert r["status"] == 409 and r["reason"] == "bloqueos_de_coherencia" and m.escrito == []
    assert _eventos_de_decision(m) == []
    perfil2 = _perfil_con("Se aceptaron 9 requisitos.", corregible=False)
    m2 = Mundo(arriba=rev(3), bloqueos_antes=[], bloqueos_despues=[_nuevo_bloqueo()])
    r2 = m2.guardar(db, tid, perfil=perfil2, aceptados=[("total_filas", "1")])
    assert r2["status"] == 409 and m2.escrito == [] and _eventos_de_decision(m2) == []


def test_el_asiento_de_la_decision_sale_una_sola_vez_y_despues_de_escribir(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = _perfil_con("Se aceptaron 9 requisitos.")
    m = Mundo(arriba=rev(3))
    assert m.guardar(db, tid, perfil=perfil, corregir=[("total_filas", "1")])["ok"] is True
    nombres = [e[2] for e in m.eventos]
    assert nombres.count("redactor_urs_autoverificacion_corregida") == 1
    assert nombres.index("redactor_urs_autoverificacion_corregida") < nombres.index("redactor_urs_guardar") and len(m.escrito) == 1


def test_si_la_escritura_falla_por_conflicto_no_se_asienta_la_decision(db):
    tid = listo(db, revisiones={"URS": 3})
    perfil = _perfil_con("Se aceptaron 9 requisitos.", corregible=False)
    m = Mundo(arriba=rev(3))
    m.escribir = lambda *a, **k: {"ok": False, "reason": "conflict"}
    r = m.guardar(db, tid, perfil=perfil, aceptados=[("total_filas", "1")])
    assert r["status"] == 409 and _eventos_de_decision(m) == []


# ── cita incompleta: la fuente que se suma vale solo para armar y verificar; el cliente no elige cual ────────────────
from agentes import redactor_afirmaciones as _af  # noqa: E402

_REF_PROPIO, _REF_OTRO = "aaaaaaaa:0123456789abcdef", "bbbbbbbb:fedcba9876543210"
_PAQ_CITA = {"sistema": {"nombre": "x"}, "documentos": [],
             "textos": {_REF_PROPIO: "Se registra cada funcion.", _REF_OTRO: "El supervisor aprueba cada funcion registrada."}}


def _cita_de_prueba():
    def base(it, pq):
        return " ".join(pq["textos"].get(o["ref"], "") for o in it["origenes"])
    return _af.Cita(
        unidades_de=lambda pq: [{"tipo": "manual", "ref": _REF_PROPIO, "doc": "", "rotulo": "MAN 1.1 pag 2"},
                                {"tipo": "manual", "ref": _REF_OTRO, "doc": "", "rotulo": "MAN 2.2 pag 5"}],
        base_t=base, base_a=base, campos_t=frozenset(), campos_a=frozenset(), clases=("funcion",), permitidos_de=lambda pq: (),
        tipos_de=lambda fila: ("manual",), ya_citados=lambda fila, pq: (), maximo_de=lambda fila: 3)


def _perfil_cita():
    cita = _cita_de_prueba()

    def armar(items, paquete, *, inventario, base, meta, confirmaciones):
        d = _armar(items, paquete, inventario=inventario, base=base, meta=meta, confirmaciones=confirmaciones)
        d["documento"]["fuentes"] = [[o["ref"] for o in f["origenes"]] for f in items]
        d["ids"] = {}                       # sin ids de documento: el `donde` es «clase-orden»
        return d

    def controles(ctx):
        return (_af.hallazgos_de_actores(ctx, cita.base_a, campos_texto=frozenset(), clases=("funcion",), cita=cita) + _af.hallazgos_de_cita(ctx, cita))
    return dataclasses.replace(PERFIL, armar=armar, autoverificacion=_av.Declaracion(calculos=(controles,), cita=cita))


def _listo_cita(db):
    tid = listo(db, revisiones={"URS": 3}, textos=("El supervisor aprueba cada funcion", "Funcion dos de prueba para la tabla"))
    return tid


def _hallazgo_cita(r):
    return [h for h in r["hallazgos"] if h["codigo"] == "cita_incompleta"]


def test_guardar_corregir_agrega_origen_y_audita_solo_codigos(db):
    tid = _listo_cita(db)
    perfil = _perfil_cita()
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil, paquete=_PAQ_CITA)
    assert r["status"] == 422 and _hallazgo_cita(r) == [{"codigo": "cita_incompleta", "donde": "funcion-0", "correccion": {"a": "agregar MAN 2.2 pag 5"}}]
    assert not [h for h in r["hallazgos"] if h["codigo"] == "actor_sin_fuente"] and m.escrito == []
    antes = [f["origenes"] for f in ba.filas_de(db, tid)]
    r2 = m.guardar(db, tid, perfil=perfil, paquete=_PAQ_CITA, corregir=[("cita_incompleta", "funcion-0")])
    assert r2["ok"] is True and "autoverificacion_aceptada" not in r2
    assert m.payloads[0]["fuentes"][0] == [_REF_PROPIO, _REF_OTRO] and m.payloads[0]["fuentes"][1] == [_REF_PROPIO]    # el documento sale con la cita ampliada
    assert [f["origenes"] for f in ba.filas_de(db, tid)] == antes                       # lo guardado en el trabajo no cambia
    corregida = [e for e in m.eventos if e[2] == "redactor_urs_autoverificacion_corregida"]
    assert len(corregida) == 1 and "1 fuente(s)" in corregida[0][4]
    assert "supervisor" not in " ".join(str(e) for e in m.eventos).lower() and _REF_OTRO not in " ".join(str(e) for e in m.eventos)


def test_guardar_igual_registra_el_hallazgo(db):
    tid = _listo_cita(db)
    perfil = _perfil_cita()
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=perfil, paquete=_PAQ_CITA, aceptados=[("cita_incompleta", "funcion-0")])
    assert r["ok"] is True and r["autoverificacion_aceptada"] == [{"codigo": "cita_incompleta", "donde": "funcion-0"}]
    assert m.payloads[0]["fuentes"][0] == [_REF_PROPIO] and m.payloads[0][_av.CLAVE_ACEPTADOS][0]["codigo"] == "cita_incompleta"


def test_corregir_no_acepta_origen_del_cliente(db):
    # la forma de lo que manda el cliente: solo codigo y donde; ni una fuente, ni un tipo, ni un ref de otro lado
    assert bg.normalizar_hallazgos([{"codigo": "cita_incompleta", "donde": "funcion-0", "origen": {"tipo": "manual", "ref": _REF_OTRO}}]) is None
    assert bg.normalizar_hallazgos([{"codigo": "cita_incompleta", "donde": "funcion-0", "ref": _REF_OTRO}]) is None
    assert bg.normalizar_hallazgos([{"codigo": "cita_incompleta", "donde": _REF_OTRO}]) is None              # un ref no es un `donde` valido (lleva «:»)
    assert bg.normalizar_hallazgos([{"codigo": "cita_incompleta", "donde": "funcion-0"}]) == [("cita_incompleta", "funcion-0")]
    # y pedir la correccion de otro item (o de un hallazgo que no existe) no agrega nada: el servidor solo aplica lo que el calculo propuso
    tid = _listo_cita(db)
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=_perfil_cita(), paquete=_PAQ_CITA, corregir=[("cita_incompleta", "funcion-1"), ("cita_incompleta", "XYZ-9")])
    assert r["status"] == 422 and _hallazgo_cita(r) and m.escrito == []
    assert [f["origenes"] for f in ba.filas_de(db, tid)][0] == [{"tipo": "manual", "ref": _REF_PROPIO}]


def test_una_correccion_que_no_se_pudo_aplicar_deja_el_hallazgo_a_la_vista(db, monkeypatch):
    tid = _listo_cita(db)
    monkeypatch.setattr(bg.av, "aplicar_origenes", lambda filas, pasos, paquete, perfil: [dict(f) for f in filas])      # ningun paso valida
    m = Mundo(arriba=rev(3))
    r = m.guardar(db, tid, perfil=_perfil_cita(), paquete=_PAQ_CITA, corregir=[("cita_incompleta", "funcion-0")])
    assert r["status"] == 422 and _hallazgo_cita(r) and m.escrito == []
    assert not [e for e in m.eventos if e[2].endswith("_corregida")]


def test_un_documento_aprobado_sigue_rechazado_aunque_se_corrija_la_cita(db):
    tid = _listo_cita(db)
    m = Mundo(arriba=rev(3))
    m.escribir = lambda *a, **k: {"ok": False, "reason": "aprobado", "status": 409}
    r = m.guardar(db, tid, perfil=_perfil_cita(), paquete=_PAQ_CITA, corregir=[("cita_incompleta", "funcion-0")])
    assert r["status"] == 409 and r["reason"] == "documento_aprobado"
    assert not [e for e in m.eventos if e[2].endswith("_corregida")]


# ── paso de correccion por item: ("item", fila_id, clave, valor), validado por el perfil ─────────────────────────────
import copy as _copy  # noqa: E402


def _filas_item():
    return [{"id": "i1", "clase": "funcion", "origenes": [{"tipo": "manual", "ref": "a:b"}], "campos": {"control": "viejo"},
             "confirmado": {"S": 3, "P": 2}, "estado": "aceptado", "texto": "t1"},
            {"id": "i2", "clase": "funcion", "origenes": [], "campos": {}, "confirmado": {}, "estado": "aceptado", "texto": "t2"}]


def _perfil_items(validador):
    return dataclasses.replace(PERFIL, autoverificacion=_av.Declaracion(items=validador))


def test_claves_item_cierran_la_lista():
    assert _av.CLAVES_ITEM == ("S", "P", "D", "Pres", "Dres", "urs", "control", "mitigacion")


def test_aplicar_items_no_muta_y_omite_invalidos():
    filas = _filas_item()
    antes = _copy.deepcopy(filas)
    visto = []

    def ok(fila, clave, valor, paquete):
        visto.append((fila["id"], clave))
        return clave != "D"
    pasos = [("item", "i1", "P", 1), ("item", "i1", "control", "nuevo"), ("item", "i2", "Pres", 1), ("item", "i2", "D", 1),
             ("item", "i9", "S", 4), ("item", "i1", "inventada", 1), ("origen", "i1", "manual", "x:y"), ("item", "i1", "S"), "basura", None]
    nuevas = _av.aplicar_items(filas, pasos, {"p": 1}, _perfil_items(ok))
    assert filas == antes                                           # las filas que se pasan no se tocan
    assert nuevas[0]["confirmado"] == {"S": 3, "P": 1, "campos": {"control": "nuevo"}} and nuevas[0]["campos"] == {"control": "viejo"}
    assert nuevas[1]["confirmado"] == {"Pres": 1} and nuevas[1]["campos"] == {}
    assert ("i1", "inventada") not in visto and ("i9", "S") not in visto          # ni se consulta lo que ya es invalido por forma
    assert nuevas[0]["origenes"] == antes[0]["origenes"]
    nuevas[0]["confirmado"]["S"] = 9
    assert filas[0]["confirmado"]["S"] == 3


def test_aplicar_items_corrige_lo_vigente_y_no_lo_tapa_una_edicion_previa():
    """La persona edito el control (confirmado["campos"]): la correccion que lo vacia lo vacia de verdad, y `urs` sigue en `campos`."""
    filas = [{"id": "i1", "clase": "funcion", "origenes": [], "campos": {"control": "propuesto", "mitigacion": "m", "urs": ["URS-001"]},
              "confirmado": {"campos": {"control": "editado por la persona"}}, "estado": "aceptado", "texto": "t1"}]
    antes = _copy.deepcopy(filas)
    pasos = [("item", "i1", "control", ""), ("item", "i1", "mitigacion", ""), ("item", "i1", "urs", ["URS-002"])]
    (nueva,) = _av.aplicar_items(filas, pasos, {}, _perfil_items(lambda *a: True))
    assert filas == antes
    vigentes = {**nueva["campos"], **nueva["confirmado"]["campos"]}
    assert vigentes["control"] == "" and vigentes["mitigacion"] == "" and vigentes["urs"] == ["URS-002"]
    assert nueva["campos"]["urs"] == ["URS-002"] and "urs" not in nueva["confirmado"]["campos"]


def test_aplicar_items_sin_validador_no_aplica():
    filas = _filas_item()
    pasos = [("item", "i1", "P", 1)]
    for perfil in (PERFIL, dataclasses.replace(PERFIL, autoverificacion=_av.Declaracion()), _perfil_items(lambda *a: False)):
        assert _av.aplicar_items(filas, pasos, {}, perfil) == filas
    def roto(*a):
        raise RuntimeError("TEXTO LIBRE")
    assert _av.aplicar_items(filas, pasos, {}, _perfil_items(roto)) == filas       # nunca lanza
    assert _av.aplicar_items(None, None, None, None) == []


def _perfil_calculo_item(validador):
    """Armador que escribe el valor P de la primera fila; el calculo marca `p_alto` si es mayor que 1 y propone ("item", fila, "P", 1)."""
    def armar(items, paquete, *, inventario, base, meta, confirmaciones):
        d = _armar(items, paquete, inventario=inventario, base=base, meta=meta, confirmaciones=confirmaciones)
        d["documento"]["p_de_filas"] = [(f.get("confirmado") or {}).get("S") for f in items]
        d["ids"] = {}
        return d

    def calculo(ctx):
        out = []
        for i, f in enumerate(ctx["items"]):
            if (f.get("confirmado") or {}).get("S") != 1:
                out.append(("s_alto", f["id"]))
        return out
    return dataclasses.replace(PERFIL, armar=armar, autoverificacion=_av.Declaracion(calculos=(calculo,), items=validador))


def test_guardar_con_paso_item_rearma_y_asienta_una_vez(db):
    tid = listo(db, revisiones={"URS": 3})
    ids = [f["id"] for f in ba.filas_de(db, tid)]
    perfil = _perfil_calculo_item(lambda fila, clave, valor, paquete: clave == "S" and valor == 1)
    original = _av.verificar

    def con_fixes(p, doc, **kw):
        h, fx = original(p, doc, **kw)
        return h, {**fx, **{(x["codigo"], x["donde"]): {"a": "1", "aplicar": [("item", x["donde"], "S", 1)]} for x in h}}
    m = Mundo(arriba=rev(3))
    import unittest.mock as _mock
    with _mock.patch.object(bg.av, "verificar", con_fixes):
        r = m.guardar(db, tid, perfil=perfil)
        assert r["status"] == 422 and {h["codigo"] for h in r["hallazgos"]} == {"s_alto"} and m.escrito == []
        antes = [f["confirmado"] for f in ba.filas_de(db, tid)]
        r2 = m.guardar(db, tid, perfil=perfil, corregir=[("s_alto", ids[0]), ("s_alto", ids[1])])
    assert r2["ok"] is True and "autoverificacion_aceptada" not in r2
    assert m.payloads[0]["p_de_filas"] == [1, 1]                                     # el documento sale rearmado con el valor corregido
    assert [f["confirmado"] for f in ba.filas_de(db, tid)] == antes                  # lo guardado en el trabajo no cambia
    corregida = [e for e in m.eventos if e[2].endswith("_autoverificacion_corregida")]
    assert len(corregida) == 1 and "t1" not in corregida[0][4]                       # el asiento no lleva texto libre
    assert [e[2] for e in m.eventos].count("redactor_urs_guardar") == 1
