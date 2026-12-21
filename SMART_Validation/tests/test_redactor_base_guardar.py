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
        return {"ok": True, "code": "HLRA-X", "rev": (expected_rev or 0) + 1, "created": not expected_rev}

    def guardar(self, db, tid, total=2, perfil=PERFIL, paquete=PAQUETE, huella="h" * 64):
        return bg.guardar(
            db, perfil, "P1", tid, "adm", "1.1.1.1", confirmo_total=total, leer_documentos=lambda d, p: {"URS": {}},
            leer_fuentes=lambda d, p: {"ok": True, "paquete": paquete}, leer_documento=self.leer_documento,
            calcular_pack=self.pack, analizar=lambda p, d: {}, diferencias=lambda a, b: {"CRITICO": self.criticos},
            escribir=self.escribir, auditar=lambda *a: self.eventos.append(a) or True, ahora=AHORA)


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
