"""Base comun de redactores, cierre de F0: contrato ampliado del perfil (opciones vivas, valores multiples, largo de texto por perfil,
decision desconocida), validacion del registro, mensajes por tipo, migracion que no rompe el arranque y recuperacion con el tipo real.
Funciones y almacen en SQLite descartable; datos inventados."""
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_base_almacen as ba, redactor_base_rutas as br, redactor_perfiles as rp  # noqa: E402
from agentes.redactor_base_perfil import CampoConfirmar, Perfil  # noqa: E402
from test_redactor_base_almacen import KW, sembrar, sembrar_legado  # noqa: E402
from test_redactor_urs_almacen import con, db  # noqa: E402,F401

PAQ = {"urs": ["URS-001", "URS-002", "URS-NF-001"]}


def ids_vivos(paquete):
    return tuple(paquete["urs"])


MULTI = CampoConfirmar("origen", "URS de origen", "opcion", ids_vivos, multiple=True)
VIVO = CampoConfirmar("urs", "URS", "opcion", ids_vivos)


# ── opciones vivas y valores multiples ──────────────────────────────────────

def test_opciones_que_dependen_del_paquete():
    assert VIVO.valido("URS-002", PAQ) is True
    assert VIVO.valido("URS-009", PAQ) is False and VIVO.valido(["URS-001"], PAQ) is False and VIVO.valido(None, PAQ) is False
    assert VIVO.valido("URS-001") is False and VIVO.valido("URS-001", None) is False       # sin paquete la lista viva no vale: falla cerrada
    assert VIVO.opciones_de(PAQ) == ("URS-001", "URS-002", "URS-NF-001") and VIVO.opciones_de(None) == ()
    roto = CampoConfirmar("x", "x", "opcion", lambda p: 1 / 0)
    assert roto.valido("a", PAQ) is False and roto.opciones_de(PAQ) == ()
    sucio = CampoConfirmar("x", "x", "opcion", lambda p: ["a", 3])
    assert sucio.valido("a", PAQ) is False


def test_la_tupla_fija_sigue_igual_con_o_sin_paquete():
    fijo = CampoConfirmar("tipo", "Tipo", "opcion", ("M", "D"))
    assert fijo.valido("M") is True and fijo.valido("M", PAQ) is True and fijo.valido("X", PAQ) is False
    assert fijo.publico()["opciones"] == ["M", "D"] and fijo.publico()["multiple"] is False


def test_valor_multiple_valida_cada_elemento():
    assert MULTI.valido(["URS-001"], PAQ) and MULTI.valido(["URS-001", "URS-NF-001"], PAQ)
    for malo in ([], ["URS-009"], ["URS-001", "URS-009"], ["URS-001", "URS-001"], "URS-001", ("URS-001",), [1], [["URS-001"]], None,
                 ["URS-001"] * 3, [None]):
        assert MULTI.valido(malo, PAQ) is False, malo
    assert MULTI.valido(["URS-001"], None) is False
    fijo = CampoConfirmar("m", "m", "opcion", ("a", "b"), multiple=True)
    assert fijo.valido(["a", "b"]) is True and fijo.valido(["a", "c"]) is False and fijo.valido("a") is False
    assert MULTI.publico(PAQ)["opciones"] == ["URS-001", "URS-002", "URS-NF-001"] and MULTI.publico(PAQ)["multiple"] is True
    assert MULTI.publico(None)["opciones"] == []
    assert len(MULTI.publico(PAQ)) == len(CampoConfirmar("a", "a", "opcion", ("a",)).publico())      # mismas claves que un campo fijo


def test_el_valor_multiple_se_guarda_como_lista_y_cambia_la_huella(db):
    perfil = Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", decisiones=("aceptar", "descartar", "pendiente"),
                    campos_item=(MULTI,))
    tid = sembrar(db, tipo="FRS")
    (f1, f2) = [f["id"] for f in ba.filas_de(db, tid)]
    h0 = ba.huella_revision(db, perfil, tid, paquete=PAQ)
    assert ba.decidir(db, perfil, "P1", tid, [f1], {"decision": "aceptar", "confirmar": {"origen": ["URS-001", "URS-002"]}}, "ana",
                      paquete=PAQ) == 1
    assert [f["confirmado"] for f in ba.filas_de(db, tid) if f["id"] == f1] == [{"origen": ["URS-001", "URS-002"]}]
    assert ba.huella_revision(db, perfil, tid, paquete=PAQ) != h0
    for malo in ({"origen": ["URS-009"]}, {"origen": "URS-001"}, {"origen": []}):
        with pytest.raises(ba.ErrorRedactor) as e:
            ba.decidir(db, perfil, "P1", tid, [f2], {"decision": "aceptar", "confirmar": malo}, "ana", paquete=PAQ)
        assert e.value.razon == "confirmacion" and e.value.estado == 400
    with pytest.raises(ba.ErrorRedactor) as e:        # sin paquete, una lista viva no se puede validar: falla cerrada y no 500
        ba.decidir(db, perfil, "P1", tid, [f2], {"decision": "aceptar", "confirmar": {"origen": ["URS-001"]}}, "ana")
    assert e.value.estado == 400


def test_campo_de_documento_con_opciones_vivas(db):
    perfil = Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", campos_documento=lambda paquete=None: (VIVO,))
    tid = sembrar(db, tipo="FRS")
    assert ba.pendientes_de_confirmar(db, perfil, tid, paquete=PAQ)["sin_doc_urs"] == 1
    assert ba.pendientes_de_confirmar(db, perfil, tid)["sin_doc_urs"] == 1
    assert ba.confirmar_documento(db, perfil, "P1", tid, {"urs": "URS-002"}, "ana", paquete=PAQ) == {"urs": "URS-002"}
    assert ba.pendientes_de_confirmar(db, perfil, tid, paquete=PAQ)["sin_doc_urs"] == 0
    with pytest.raises(ba.ErrorRedactor):
        ba.confirmar_documento(db, perfil, "P1", tid, {"urs": "URS-009"}, "ana", paquete=PAQ)


def test_los_campos_publicos_resuelven_las_opciones_con_el_paquete():
    perfil = Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", campos_item=(MULTI,), campos_documento=lambda paquete=None: (VIVO,))
    p = br._campos_publicos(perfil, PAQ)
    assert p["campos_item"][0]["opciones"] == list(PAQ["urs"]) and p["campos_item"][0]["multiple"] is True
    assert p["campos_documento"][0]["opciones"] == list(PAQ["urs"])
    assert br._campos_publicos(perfil)["campos_item"][0]["opciones"] == []


# ── largo del texto por perfil ──────────────────────────────────────────────

def test_el_largo_maximo_del_texto_es_del_perfil(db):
    largo = "Registrar cada muestra recibida con su código único. " * 8          # unos 420 caracteres
    base = dict(tipo="HLRA", agente="redactor_urs", documento="HLRA", decisiones=("aceptar", "editar", "descartar", "pendiente"))
    corto, amplio = Perfil(**base), Perfil(**base, texto_max=500)
    assert corto.texto_max == 300 and 300 < len(largo.strip()) <= 500
    tid = sembrar(db)
    (f1, f2) = [f["id"] for f in ba.filas_de(db, tid)]
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(db, corto, "P1", tid, [f1], {"decision": "editar", "texto": largo}, "ana")
    assert e.value.razon == "texto" and e.value.estado == 400 and "300" in e.value.mensaje
    assert ba.decidir(db, amplio, "P1", tid, [f1], {"decision": "editar", "texto": largo}, "ana") == 1
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(db, amplio, "P1", tid, [f2], {"decision": "editar", "texto": largo * 2}, "ana")
    assert "500" in e.value.mensaje


def test_el_urs_conserva_los_300(db):
    from agentes import redactor_perfil_urs as pu
    assert pu.PERFIL.texto_max == 300


# ── decision no reconocida ──────────────────────────────────────────────────

@pytest.mark.parametrize("decision", ["revisar", "", None, 5, ["aceptar"], {"a": 1}, "ACEPTAR"])
def test_decision_no_reconocida_es_400_con_codigo_cerrado(db, decision):
    perfil = Perfil(tipo="HLRA", agente="redactor_urs", documento="HLRA", decisiones=("aceptar", "editar", "descartar", "pendiente"))
    tid = sembrar(db)
    f1 = ba.filas_de(db, tid)[0]["id"]
    with pytest.raises(ba.ErrorRedactor) as e:
        ba.decidir(db, perfil, "P1", tid, [f1], {"decision": decision}, "ana")
    assert e.value.estado == 400 and e.value.razon == "decision" and e.value.extra == {"campo": "decision"}


def test_un_perfil_con_una_decision_que_la_base_no_conoce_no_se_registra():
    for malo in (("aceptar", "revisar"), ("aceptar", 3), ("aceptar", "aceptar")):
        with pytest.raises(ValueError):
            rp._validar(Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", decisiones=malo))


# ── validacion del registro ─────────────────────────────────────────────────

def test_lo_que_frena_al_guardar_tiene_que_estar_entre_los_documentos_de_arriba():
    ok = Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", documentos_arriba=("URS", "HLRA"), frenan_al_guardar=("URS",))
    rp._validar(ok)
    for malo in (dict(documentos_arriba=("URS",), frenan_al_guardar=("HLRA",)), dict(documentos_arriba=(), frenan_al_guardar=("URS",))):
        with pytest.raises(ValueError):
            rp._validar(Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", **malo))


def test_campo_multiple_solo_para_opciones_y_texto_max_con_sentido():
    for malo in (Perfil(tipo="FRS", agente="redactor_urs", documento="FRS",
                        campos_item=(CampoConfirmar("n", "n", "entero", minimo=1, maximo=3, multiple=True),)),
                 Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", texto_max=5),
                 Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", texto_max=100000),
                 Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", texto_max=True),
                 Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", campos_item=(CampoConfirmar("o", "o", "opcion", 7),))):
        with pytest.raises(ValueError):
            rp._validar(malo)
    rp._validar(Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", campos_item=(MULTI,), texto_max=600))


def test_el_contrato_no_trae_lo_que_nadie_usa():
    import dataclasses
    nombres = [f.name for f in dataclasses.fields(Perfil)]
    assert "una_tanda" not in nombres and nombres.count("avisos_cruzados") == 1


# ── mensajes por tipo ───────────────────────────────────────────────────────

def test_el_tope_de_tandas_nombra_el_documento_pedido():
    s, cuerpo = br.respuesta_sin_cupo("redactor_urs", "HLRA")
    assert s == 429 and "HLRA" in cuerpo["error"] and "URS" not in cuerpo["error"] and cuerpo["reason"] == "tope_generaciones"
    assert "URS" in br.respuesta_sin_cupo("redactor_urs")[1]["error"]
    assert br.respuesta_sin_cupo("error", "HLRA")[0] == 503


class _Salida(br.RedactorRutas):
    def __init__(self):
        self.salida = []

    def _send_json(self, estado, cuerpo, comprimir=True):
        self.salida.append((estado, cuerpo))


class _S:
    @staticmethod
    def _db_rollback_quiet(db):
        pass


def test_error_interno_nombra_el_documento_o_ninguno(monkeypatch):
    monkeypatch.setattr(br, "_S", _S)
    h = _Salida()
    h._red_error_interno(None, ValueError("x"), "al listar", "HLRA")
    h._red_error_interno(None, ValueError("x"), "al leer el estado")
    assert h.salida[0] == (500, {"ok": False, "error": "Error interno del redactor de HLRA."})
    assert h.salida[1][0] == 500 and "URS" not in h.salida[1][1]["error"] and "HLRA" not in h.salida[1][1]["error"]


def test_el_perfil_puede_pisar_un_mensaje_sin_tocar_los_de_otros_tipos():
    perfil = Perfil(tipo="FRS", agente="redactor_urs", documento="FRS", mensajes={"total_distinto": "otro texto de {doc}"})
    assert br._msg(br.MENSAJES_GUARDAR, "total_distinto", "FRS", perfil=perfil) == "otro texto de FRS"
    assert "elementos" in br._msg(br.MENSAJES_GUARDAR, "total_distinto", "FRS")
    assert br._msg(br.MENSAJES_GUARDAR, "ya_guardado", "FRS", perfil=perfil) == "El FRS de este trabajo ya se guardó."


# ── migracion desde las tablas de la primera version ────────────────────────

def n(con_, tabla, donde="1=1"):
    return con_.execute(f"SELECT COUNT(*) AS n FROM {tabla} WHERE {donde}").fetchone()["n"]


def test_migrar_con_un_activo_viejo_y_otro_nuevo_del_mismo_proyecto_no_rompe_ni_duplica(con, db):
    sembrar_legado(con, estado_trabajo="en_curso", estado_reserva="en_curso")
    nuevo_t = ba.crear(db, "P1", tipo="URS", **{**KW, "clave": "clave-nueva"})
    ba.reservar(db, "P1", nuevo_t, clave=f"{nuevo_t}:T01:1", reserva_usd=0.1, tope=5, usuario="adm")
    r = ba.migrar_desde_urs(db)                                  # antes: violaba los indices unicos
    assert r["trabajos"] == 1 and r["items"] == 1 and r["reservas"] == 1
    viejo = ba.obtener(db, "P1", "a" * 32)
    assert viejo["estado"] == "parcial" and viejo["error_codigo"] == "reinicio" and viejo["duenio"] is None
    assert ba.obtener(db, "P1", nuevo_t)["estado"] == "en_cola"
    res = con.execute("SELECT estado, reserva_usd, costo_usd FROM redactor_reservas WHERE id = ?", ("c" * 32,)).fetchone()
    assert res["estado"] == "fallida" and res["costo_usd"] == res["reserva_usd"]
    assert n(con, "redactor_reservas", "estado = 'en_curso'") == 1                 # la nueva sigue en curso
    assert ba.migrar_desde_urs(db) == {"trabajos": 0, "items": 0, "reservas": 0}   # idempotente
    assert (n(con, "redactor_trabajos"), n(con, "redactor_items"), n(con, "redactor_reservas")) == (2, 1, 2)


def test_migrar_un_en_cola_viejo_tambien_entra_como_parcial(con, db):
    sembrar_legado(con, estado_trabajo="en_cola", estado_reserva="lista")
    ba.migrar_desde_urs(db)
    assert ba.obtener(db, "P1", "a" * 32)["estado"] == "parcial"
    assert con.execute("SELECT estado FROM redactor_reservas WHERE id = ?", ("c" * 32,)).fetchone()["estado"] == "lista"
    assert ba.recuperar_al_arrancar(db) == []


def test_migrar_conserva_lo_terminado(con, db):
    sembrar_legado(con)
    ba.migrar_desde_urs(db)
    assert ba.obtener(db, "P1", "a" * 32)["estado"] == "listo" and ba.obtener(db, "P1", "a" * 32)["error_codigo"] is None


def test_el_arranque_no_cae_si_la_migracion_falla():
    """server._db_init envuelve la migracion: una falla se registra por el nombre de la excepcion y el arranque sigue."""
    import json
    import subprocess
    import tempfile
    codigo = (
        "import json, sys\n"
        "import server\n"
        "def boom(db):\n"
        "    raise RuntimeError('CANARIO-TEXTO-LIBRE-5521')\n"
        "server._rur_almacen.migrar_desde_urs = boom\n"
        "server._db_init()\n"
        "print(json.dumps({'ok': True}))\n")
    raiz = os.path.dirname(AQUI)
    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "DATA_DIR": d, "DB_PATH": os.path.join(d, "t.db"), "DATABASE_URL": "", "FIRMAS_BASE_URL": "",
               "BRIDGE_API_KEY": "", "PORT": "1", "SV_SIN_DOTENV": "1"}
        p = subprocess.run([sys.executable, "-c", codigo], cwd=raiz, env=env, capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stdout[-1500:] + p.stderr[-1500:]
    assert json.loads(p.stdout.strip().splitlines()[-1]) == {"ok": True}
    assert "CANARIO-TEXTO-LIBRE-5521" not in p.stdout + p.stderr and "RuntimeError" in p.stdout + p.stderr


# ── recuperacion al arrancar con el tipo real ───────────────────────────────

class _Aud:
    def __init__(self):
        self.llamadas = []

    def _auditar(self, db, usuario, accion, pid, _x, detalle, ip):
        self.llamadas.append((usuario, accion, pid, detalle))
        return True


def test_la_recuperacion_audita_con_el_tipo_real_del_trabajo(db):
    urs = ba.crear(db, "P1", tipo="URS", **KW)
    hl = ba.crear(db, "P2", tipo="HLRA", **KW)
    assert ba.tomar_siguiente(db, "d")["id"] == urs
    S = _Aud()
    br.al_arrancar(db, S)
    acciones = sorted((a, p) for _u, a, p, _d in S.llamadas)
    assert acciones == [("redactor_hlra_recuperado", "P2"), ("redactor_urs_recuperado", "P1")]
    assert ba.obtener(db, "P1", urs)["estado"] == "parcial" and ba.obtener(db, "P2", hl)["estado"] == "parcial"
    assert all("Trabajo " in d and d.count("X") == 0 for _u, _a, _p, d in S.llamadas)


def test_el_servidor_arranca_la_recuperacion_de_la_base_y_no_la_del_alias():
    fuente = open(os.path.join(os.path.dirname(AQUI), "server.py"), encoding="utf-8").read()
    assert "_red_rutas.al_arrancar(" in fuente and "_rur_rutas.al_arrancar(" not in fuente
