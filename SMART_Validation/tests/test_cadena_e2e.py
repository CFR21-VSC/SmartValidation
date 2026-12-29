"""Punta a punta de TODA la cadena de agentes por las rutas reales, con el proveedor SIMULADO y un sistema inventado:
lector -> Gampi -> Mapi -> HLRA -> VP -> URS -> FRS -> RA. Se miran las invariantes entre documentos, lo que le llega a cada agente y
los comportamientos de la cadena. Los defectos conocidos sin corregir estan como `xfail(strict=True)`: cuando se corrijan, avisan.

El «manual» entra como entra desde el navegador: el texto por pagina (la extraccion del PDF la hace la pantalla).
`SV_CADENA_GRANDE=1` suma la variante de 240 URS. Con `-s` se ve la tabla de medidas de los mensajes."""
import copy
import json
import os
import re
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _cadena_invariantes as inv  # noqa: E402
from _cadena_helper import (REDACTORES, TIPOS_DOC, Cadena, ServidorCadena, medida, mundo, mundo_grande, mundo_por_defecto, ok,  # noqa: E402
                            tabla_de_medidas)
from agentes import config, gasto_proyecto, proveedor  # noqa: E402
from test_lector_rutas import auditoria, sql  # noqa: E402
from test_redactor_numeracion_documentos import verificar as verificar_numeracion  # noqa: E402

# en el proyecto sembrado (18 URS)
OMITIDO_FRS, REF_AJENO, DE_MAS = "URS-003", "URS-004", "URS-005"
SIN_RIESGO, EXCLUIDOS_JUNTOS = "URS-010", ["URS-011", "URS-012", "URS-013"]
MOVIDO = "URS-001"


@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    s = ServidorCadena(str(tmp_path_factory.mktemp("cadena")))
    yield s
    s.stop()


def _cambiar(s, consulta, params=()):
    con = sqlite3.connect(s.db_path, timeout=10)
    try:
        con.execute(consulta, params)
        con.commit()
    finally:
        con.close()


def _volcado(s, pid, tid):
    return (sql(s, "SELECT * FROM redactor_trabajos WHERE id = ?", (tid,)),
            sql(s, "SELECT * FROM redactor_items WHERE trabajo_id = ? AND project_id = ? ORDER BY id", (tid, pid)))


def _estado_ra(c):
    return next(d for d in ok(c.pedir("GET", c.r("/redactor/estado")))["documentos"] if d["tipo"] == "RA")


@pytest.fixture(scope="module")
def base(srv):
    """La cadena entera sin fallas sembradas (30 URS)."""
    srv.perillas()
    c = Cadena(srv, mundo_por_defecto()).hasta("RA")
    c.docs = c.documentos()
    c.todas = c.llamadas()
    return c


def _mover_de_grupo(s, c, urs_id):
    """Una persona pasa un requisito del URS guardado al grupo siguiente (editar el URS es legitimo)."""
    doc = json.loads(sql(s, "SELECT json_data FROM documents WHERE project_id = ? AND doc_type = 'URS'", (c.pid,))[0]["json_data"])
    filas = inv.seccion(doc, "REQUERIMIENTOS FUNCIONALES")["filas"]
    fila = filas.pop(next(i for i, f in enumerate(filas) if isinstance(f, list) and inv.texto(f[0]) == urs_id))
    segundo = [i for i, f in enumerate(filas) if isinstance(f, dict) and "subheader" in f][1]
    filas.insert(segundo + 1, fila)
    _cambiar(s, "UPDATE documents SET json_data = ? WHERE project_id = ? AND doc_type = 'URS'", (json.dumps(doc), c.pid))


@pytest.fixture(scope="module")
def sembrada(srv):
    """Cadena de 18 URS con fallas sembradas: el FRS omite un URS y devuelve cosas de mas, el RA excluye tres juntos y deja uno sin
    riesgo (que la persona descarta). Al final se quita el FRS y se vuelve a redactar, con el RA ya guardado."""
    srv.perillas(frs_omitir=[OMITIDO_FRS], frs_ref_ajeno=REF_AJENO, frs_de_mas=DE_MAS, ra_omitir=[SIN_RIESGO],
                 ra_excluir_juntos=EXCLUIDOS_JUNTOS)
    try:
        c = Cadena(srv, mundo(n_urs=18, n_grupos=2)).hasta("URS")
        _mover_de_grupo(srv, c, MOVIDO)

        c.tid_frs, c.trabajo_frs = c.redactar("FRS")
        filas = c.revisar("FRS", c.tid_frs)
        c.frs_frenado = c.guardar("FRS", c.tid_frs, len(filas))
        c.docs_frs_tras_freno = sql(srv, "SELECT COUNT(*) AS n FROM documents WHERE project_id = ? AND doc_type = 'FRS'", (c.pid,))[0]["n"]
        assert c.guardar("FRS", c.tid_frs, len(filas), igual=True).status_code == 200

        def sin_riesgo_propuesto(f):
            return f["clase"] == "exclusion" and f["campos"].get("marcador")
        tid, _ = c.redactar("RA")
        filas = c.revisar("RA", tid, descartar=sin_riesgo_propuesto)
        total = len(filas) - sum(1 for f in filas if sin_riesgo_propuesto(f))
        c.ra_frenado = c.guardar("RA", tid, total)
        r = c.guardar("RA", tid, total, igual=True)
        assert r.status_code == 200, r.text
        c.docs = c.documentos()
        c.todas = c.llamadas()

        # quitar el FRS y volver a redactarlo: cambian los numeros que el RA ya habia citado
        c.viejo_antes = _volcado(srv, c.pid, c.tid_frs)
        ok(c.pedir("DELETE", c.r("/documents/FRS")))
        srv.perillas(frs_omitir=["URS-001", "URS-002"])
        c.documento_de("FRS", igual=True)
        c.viejo_despues = _volcado(srv, c.pid, c.tid_frs)
        c.frs_nuevo = c.documento("FRS")
        c.estado_ra = _estado_ra(c)
        c.precondiciones_ra = ok(c.pedir("GET", c.rd("RA", "precondiciones")))
    finally:
        srv.perillas()
    return c


@pytest.fixture(scope="module")
def frenos(srv):
    """Proyecto chico hasta el URS, para los frenos (proyecto cerrado y tope de gasto)."""
    srv.perillas()
    return Cadena(srv, mundo(n_urs=10, n_grupos=2)).hasta("URS")


# ── el recorrido y las invariantes ───────────────────────────────────────

def test_recorrido_completo_guarda_y_descarga_los_cinco_documentos(base):
    lista = ok(base.pedir("GET", base.r("/documents")))
    assert set(TIPOS_DOC) <= {d["doc_type"] for d in lista.get("documents", lista.get("documentos", []))}, lista
    for tipo in TIPOS_DOC:
        assert base.docs[tipo]["type"] == tipo and base.docs[tipo]["secciones"], tipo
    assert base.pasos_mapa == 3
    assert not base.llamadas("ERROR")
    assert {c["agente"] for c in base.todas} >= {"lector", "depuracion", "gampi", "mapeador", *REDACTORES}
    urs = inv.urs_del_urs(base.docs["URS"])
    assert len(urs) == len(base.m["funciones"])
    # las tres salidas del FRS que no son un requisito funcional aparecen: destino, logica no documentada y calculo
    assert inv.urs_con_destino(base.docs["FRS"]) and inv.urs_con_logica_no_documentada(base.docs["FRS"])
    assert inv.seccion(base.docs["FRS"], "CÁLCULOS Y REGLAS DEL SISTEMA")


@pytest.mark.parametrize("invariante", [inv.ids, inv.referencias, inv.cobertura_frs, inv.cobertura_ra, inv.datos_comunes, inv.conteos,
                                        inv.texto_limpio], ids=lambda f: f.__name__)
def test_invariante_entre_documentos(base, invariante):
    assert invariante(base.docs) == []


@pytest.mark.parametrize("tipo", TIPOS_DOC)
def test_numeracion_de_secciones(base, tipo):
    verificar_numeracion(base.docs[tipo])


def test_las_invariantes_detectan_lo_que_dicen(base):
    """Cada invariante se prueba contra un documento roto a proposito: ninguna pasa por no mirar."""
    def roto(cambio):
        d = copy.deepcopy(base.docs)
        cambio(d)
        return d

    def saltar(d):
        inv.seccion(d["URS"], "REQUERIMIENTOS FUNCIONALES")["filas"][2][0]["text"] = "URS-099"
    assert any("faltan" in x for x in inv.ids(roto(saltar)))
    assert any("URS-099" in x or "no está en el URS" in x for x in inv.referencias(roto(saltar)))
    assert inv.cobertura_frs(roto(saltar)) and inv.cobertura_ra(roto(saltar))
    assert inv.datos_comunes(roto(lambda d: d["RA"]["package"].update(systemVersion="9")))
    assert inv.conteos(roto(lambda d: d["FRS"]["document"]["extras"].update({"Total de FRS": "1"})))
    assert inv.texto_limpio(roto(lambda d: d["VP"]["secciones"].append({"texto": "Redactado con IA: undefined"})))


# ── lo que le llega a cada agente ────────────────────────────────────────

def test_medidas_de_los_mensajes(base):
    print("\n" + tabla_de_medidas(base.todas))
    for agente in REDACTORES:
        assert base.llamadas(agente), agente


def test_frs_a_lo_sumo_quince_urs_por_tanda(base):
    ms = [medida(c) for c in base.llamadas("FRS")]
    assert max(len(m["urs"]) for m in ms) == 15, [(m["tanda"], len(m["urs"])) for m in ms]      # 20 URS en el modulo grande: se parte
    primera_pasada = [u for m in ms if m["tanda"].startswith("T") for u in m["urs"]]
    assert sorted(primera_pasada) == inv.urs_del_urs(base.docs["URS"])


def test_el_frs_busca_la_logica_en_otras_paginas_despues_de_redactar(base):
    llamadas = base.llamadas("FRS")
    busquedas = [c for c in llamadas if medida(c)["tanda"].startswith("B")]
    assert busquedas and llamadas[-len(busquedas):] == busquedas and len(busquedas) <= 2
    for c in busquedas:
        assert 'modo="logica"' in c["usuario"].split("\n", 1)[0] and medida(c)["paginas"] and not medida(c)["items"]


def _con_texto_guardado(c) -> bool:
    return sql(c.s, "SELECT COUNT(*) AS n FROM lector_levantamiento_textos WHERE project_id = ?", (c.pid,))[0]["n"] > 0


def _sin_fuente(c, m) -> list:
    """Los URS de la tanda a los que no les llego el item del manual que citan (y la pagina, si el lector la conserva)."""
    fallas = []
    for u, t in m["textos_urs"].items():
        marca = re.search(r"ficha (\w+ \w+)", t).group(1)
        if not any(marca in i for i in m["items"]):
            fallas.append(f"{m['agente']} {m['tanda']}: {u} sin su item")
        if m["agente"] == "FRS" and _con_texto_guardado(c) and not any(marca in p for p in m["paginas"]):
            fallas.append(f"{m['agente']} {m['tanda']}: {u} sin su pagina")
    return fallas


def test_cada_tanda_del_frs_trae_las_fuentes_de_sus_urs(base):
    ms = [medida(c) for c in base.llamadas("FRS") if not medida(c)["tanda"].startswith("B")]      # la segunda busqueda trae otras paginas
    assert [x for m in ms for x in _sin_fuente(base, m)] == []
    if not _con_texto_guardado(base):
        assert not any(m["paginas"] for m in ms)      # sin texto guardado del manual no hay paginas que mandar


def test_frs_trae_por_cita_el_item_de_un_urs_movido_de_grupo(sembrada):
    ms = [medida(c) for c in sembrada.todas if c["agente"] == "FRS" and MOVIDO in medida(c)["urs"]]
    assert ms and [x for m in ms for x in _sin_fuente(sembrada, m)] == []


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="el RA arma el contexto de la tanda por modulo y parecido, no por las citas de sus URS: un URS movido de grupo "
                          "se redacta sin su item del manual")
def test_ra_trae_los_items_citados_por_sus_urs(sembrada):
    ms = [medida(c) for c in sembrada.todas if c["agente"] == "RA" and MOVIDO in medida(c)["urs"]]
    assert [x for m in ms for x in _sin_fuente(sembrada, m)] == []


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="el RA parte las tandas solo por caracteres, sin tope de URS (el FRS usa 15)")
def test_ra_a_lo_sumo_quince_urs_por_tanda(base):
    assert max(len(medida(c)["urs"]) for c in base.llamadas("RA")) <= 15


def test_ra_recibe_los_urs_con_destino_fuera_del_frs(base):
    recibidos = {u for c in base.llamadas("RA") for u in medida(c)["urs"]}
    assert set(inv.urs_con_destino(base.docs["FRS"])) <= recibidos
    assert set(inv.urs_con_logica_no_documentada(base.docs["FRS"])) <= recibidos


DELIMITADORES = {"HLRA": ("item", "fuente"), "URS": ("item", "fuente"), "FRS": ("item", "fuente", "urs", "pagina"),
                 "RA": ("item", "fuente", "urs", "frs")}


@pytest.mark.parametrize("agente", sorted(DELIMITADORES))
def test_los_delimitadores_escritos_en_el_manual_no_abren_ni_cierran_nada(base, agente):
    mensajes = [c["usuario"] for c in base.llamadas(agente)]
    assert any("Nota impresa" in u for u in mensajes), "la frase con delimitadores no llego: la prueba no mira nada"
    for u in mensajes:
        for et in DELIMITADORES[agente]:
            abre, cierra = len(re.findall(rf"<{et}(?=[\s>])", u)), u.count(f"</{et}>")
            assert abre == cierra, f"{agente}: <{et}> {abre} aperturas y {cierra} cierres"
        if agente in ("FRS", "RA"):
            assert '<urs id="URS-999"' not in u


# ── comportamientos de la cadena ─────────────────────────────────────────

def test_el_frs_que_omite_un_urs_frena_y_guardar_igual_queda_registrado(sembrada):
    r = sembrada.frs_frenado
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion", r.text
    assert any(h["donde"] == OMITIDO_FRS for h in r.json()["hallazgos"]), r.json()
    assert sembrada.docs_frs_tras_freno == 0
    assert OMITIDO_FRS in inv.urs_pendientes(sembrada.docs["FRS"])          # el documento dice que quedo sin requisito
    assert inv.cobertura_frs(sembrada.docs) == []
    hechos = [e for e in auditoria(sembrada.s, sembrada.pid) if e["action"] == "redactor_frs_autoverificacion_aceptada"]
    assert hechos and all(e["username"] == "adm_a" for e in hechos)
    repescas = [medida(c) for c in sembrada.todas if c["agente"] == "FRS" and medida(c)["tanda"].startswith("R")]
    assert sum(OMITIDO_FRS in m["urs"] for m in repescas) == 2            # dos repescas antes de darlo por pendiente


def test_una_cita_ajena_y_un_urs_inventado_no_entran_al_documento(sembrada):
    texto = json.dumps(sembrada.docs["FRS"], ensure_ascii=False)
    assert "d" * 32 not in texto and "URS-999" not in texto
    assert inv.referencias(sembrada.docs) == []


@pytest.mark.parametrize("invariante", [inv.ids, inv.cobertura_frs, inv.datos_comunes, inv.texto_limpio], ids=lambda f: f.__name__)
def test_invariante_con_fallas_sembradas(sembrada, invariante):
    assert invariante(sembrada.docs) == []


def test_un_urs_sin_riesgo_nunca_se_guarda_en_silencio(sembrada):
    r = sembrada.ra_frenado
    assert r.status_code == 422 and r.json()["reason"] == "autoverificacion", r.text
    assert any(h["codigo"] == "urs_sin_riesgo" for h in r.json()["hallazgos"]), r.json()
    assert [e for e in auditoria(sembrada.s, sembrada.pid) if e["action"] == "redactor_ra_autoverificacion_aceptada"]


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="el RA guardado con «Guardar igual» no lista los URS que quedaron sin riesgo ni exclusion")
def test_ra_lista_los_urs_sin_riesgo(sembrada):
    assert inv.cobertura_ra(sembrada.docs) == []


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="el RA cuenta los «requisitos sin riesgo» por filas de la tabla de exclusiones y no por URS")
def test_ra_cuenta_los_requisitos_sin_riesgo_por_urs(sembrada):
    assert set(EXCLUIDOS_JUNTOS) <= set(inv.urs_excluidos_del_ra(sembrada.docs["RA"]))
    assert [x for x in inv.conteos(sembrada.docs) if "sin riesgo" in x] == []


def test_fallas_sembradas_no_descuadran_otros_conteos(sembrada):
    assert [x for x in inv.conteos(sembrada.docs) if "sin riesgo" not in x] == []


def test_quitar_y_volver_a_redactar_funciona_y_no_toca_el_trabajo_viejo(sembrada):
    assert sembrada.viejo_antes == sembrada.viejo_despues
    assert sembrada.guardados["FRS"]["tid"] != sembrada.tid_frs
    assert inv.frs_del_frs(sembrada.frs_nuevo) != inv.frs_del_frs(sembrada.docs["FRS"])


def test_al_rehacer_el_frs_las_citas_del_ra_cambian_de_requisito(sembrada):
    """Base del aviso que falta: el RA sigue igual y sus «FRS-nnn» ya nombran otra cosa."""
    antes, despues = inv.frs_del_frs(sembrada.docs["FRS"]), inv.frs_del_frs(sembrada.frs_nuevo)
    cambiadas = [f for r in inv.riesgos_del_ra(sembrada.docs["RA"]) for f in inv.RE_FRS.findall(r.get("control", ""))
                 if antes.get(f) != despues.get(f)]
    assert cambiadas


@pytest.mark.xfail(strict=True, raises=AssertionError,
                   reason="nada avisa que las citas RA -> FRS quedaron viejas despues de volver a redactar el FRS")
def test_aviso_de_citas_viejas_del_ra(sembrada):
    el = sembrada.estado_ra
    assert el["avisos_cruzados"] or el["desactualizado"] or any("frs" in a.lower() for a in sembrada.precondiciones_ra["avisos"]), el


def test_un_proyecto_cerrado_no_admite_redactar_ni_guardar(frenos):
    c = frenos
    antes = sql(c.s, "SELECT id, rev, json_data FROM documents WHERE project_id = ? ORDER BY id", (c.pid,))
    llamadas = len(c.llamadas())
    _cambiar(c.s, "UPDATE projects SET status = 'closed' WHERE id = ?", (c.pid,))
    try:
        for r in (c.estimar("FRS"), c.pedir("POST", c.rd("FRS", "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": 100.0}),
                  c.pedir("POST", c.rd("URS", f"trabajos/{c.guardados['URS']['tid']}/guardar"), json={"confirmo_total": 1}),
                  c.pedir("DELETE", c.r("/documents/URS"))):
            assert r.status_code == 409 and r.json().get("reason") == "proyecto_cerrado", (r.url, r.status_code, r.text)
        assert len(c.llamadas()) == llamadas
        assert sql(c.s, "SELECT id, rev, json_data FROM documents WHERE project_id = ? ORDER BY id", (c.pid,)) == antes
    finally:
        _cambiar(c.s, "UPDATE projects SET status = 'in_progress' WHERE id = ?", (c.pid,))


def test_el_tope_de_gasto_corta_antes_de_gastar(frenos):
    c = frenos
    fila = sql(c.s, "SELECT id, costo_usd FROM agent_runs WHERE project_id = ? LIMIT 1", (c.pid,))[0]
    _cambiar(c.s, "UPDATE agent_runs SET costo_usd = 900 WHERE id = ?", (fila["id"],))      # el tope del proyecto queda consumido
    try:
        llamadas, gasto = len(c.llamadas()), sql(c.s, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (c.pid,))[0]["n"]
        r = c.pedir("POST", c.rd("FRS", "trabajos"), json={"modo": "nuevo", "confirmo_maximo_usd": c.estimar("FRS").json()["maximo_usd"]})
        assert r.status_code == 409 and r.json()["reason"] == "saldo_insuficiente", r.text
        assert len(c.llamadas()) == llamadas
        assert sql(c.s, "SELECT COUNT(*) AS n FROM redactor_reservas WHERE project_id = ?", (c.pid,))[0]["n"] == gasto
        assert not sql(c.s, "SELECT 1 FROM redactor_trabajos WHERE project_id = ? AND tipo = 'FRS'", (c.pid,))
    finally:
        _cambiar(c.s, "UPDATE agent_runs SET costo_usd = ? WHERE id = ?", (fila["costo_usd"], fila["id"]))


def test_el_libro_de_gasto_suma_lo_que_costo_cada_llamada(base):
    con = sqlite3.connect(base.s.db_path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        total = gasto_proyecto.gasto_total(con, base.pid)
    finally:
        con.close()
    entrada, salida = proveedor.TOKENS_SIMULADOS
    esperado = sum(config.costo_usd(c["modelo"], entrada, salida) for c in base.todas)
    assert total["reservado_usd"] == 0
    assert total["gastado_usd"] == pytest.approx(esperado, abs=1e-5), (total, esperado, len(base.todas))


def test_el_texto_libre_no_aparece_en_la_auditoria_ni_en_la_salida_del_servidor(base, sembrada):
    salida = base.s.output()
    for c in (base, sembrada):
        registro = " ".join(str(e["detail"]) for e in auditoria(c.s, c.pid))
        palabras = {p for f in c.m["funciones"] for p in f.marca.split()}
        for donde, texto in (("auditoría", registro), ("salida del servidor", salida)):
            assert sorted(p for p in palabras if p in texto) == [], donde
            assert "Nota impresa" not in texto and "Recibimos el lote" not in texto, donde


# ── tamaño grande ────────────────────────────────────────────────────────

@pytest.mark.skipif(os.environ.get("SV_CADENA_GRANDE") != "1", reason="240 URS: solo con SV_CADENA_GRANDE=1")
def test_cadena_grande(srv):
    srv.perillas()
    c = Cadena(srv, mundo_grande()).hasta("RA")
    docs = c.documentos()
    print("\n" + tabla_de_medidas(c.llamadas()))
    assert len(inv.urs_del_urs(docs["URS"])) == 240
    for f in (inv.ids, inv.referencias, inv.cobertura_frs, inv.cobertura_ra, inv.datos_comunes, inv.conteos, inv.texto_limpio):
        assert f(docs) == [], f.__name__
    for tipo in TIPOS_DOC:
        verificar_numeracion(docs[tipo])
    ms = [medida(x) for x in c.llamadas("FRS")]
    assert max(len(m["urs"]) for m in ms) <= 15
    assert [x for m in ms for x in _sin_fuente(c, m)] == []
