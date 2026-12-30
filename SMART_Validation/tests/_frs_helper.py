"""Ayudas de las pruebas del redactor de FRS: el escenario sintetico de referencia (URS guardado, ficha, levantamiento, mapa, inventario y
salida guionada del modelo). Todo inventado; no usa ningun fixture de paquetes reales."""
import copy
import json
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import redactor_frs_urs as fu_urs  # noqa: E402


def _fila_urs(ident, fuente, texto, tipo, crit):
    color = {"CRÍTICO": "#C0392B", "ALTO": "#E67E22", "MEDIO": "#717D8A"}[crit]
    return [{"text": ident, "bold": True, "color": "#1F3C56"}, {"text": fuente, "italics": True, "fontSize": 8}, texto,
            {"text": tipo, "bold": True, "alignment": "center", "color": "#1F3C56"},
            {"text": crit, "bold": True, "alignment": "center", "color": color}]


_COLS = ["URS-ID", "Fuente", "El sistema DEBERÁ...", "Tipo", "Criticidad"]


def urs_doc(extra_funcionales=(), extra_fuera=()):
    """El URS guardado del escenario: tres funcionales en dos grupos, dos no funcionales y uno fuera de alcance."""
    funcionales = [
        {"subheader": "7.1 Registro de muestras"},
        _fila_urs("URS-001", "MAN §4.2 (pág. 3) | Mapa P1", "registrar cada muestra con su código único", "M", "CRÍTICO"),
        _fila_urs("URS-002", "MAN §4.5 (pág. 6)", "dar de baja una muestra con su motivo y avisar al sistema de planta", "M", "ALTO"),
        {"subheader": "7.2 Accesos"},
        _fila_urs("URS-003", "MAN §3.1 (pág. 2)", "bloquear la cuenta tras 5 intentos fallidos", "D", "MEDIO")] + list(extra_funcionales)
    return {
        "schemaVersion": "1.0", "type": "URS", "package": {"code": "P1", "systemName": "Sistema Ejemplo", "client": "Cliente Ejemplo"},
        "document": {"code": "URS-P1", "version": "1.0", "gampCategory": "GAMP 4", "processOwner": "", "status": "Borrador",
                     "extras": {"Total de requerimientos": "5 requerimientos (3 Funcionales + 2 No Funcionales)"}},
        "secciones": [
            {"tipo": "texto", "titulo": "PROPÓSITO", "bloques": [{"texto": "Texto."}]},
            {"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "compact": True, "columnas": _COLS, "widths": [50, 80, 220, 30, 75],
             "filas": funcionales},
            {"tipo": "tabla", "titulo": "REQUERIMIENTOS NO FUNCIONALES", "compact": True, "columnas": _COLS, "widths": [55, 80, 215, 30, 75],
             "filas": [{"subheader": "8.1 Auditoría"},
                       _fila_urs("URS-NF-001", "MAN §7.1 (pág. 9)", "conservar el registro de auditoría durante 5 años", "M", "CRÍTICO"),
                       {"subheader": "8.2 Desempeño"},
                       _fila_urs("URS-NF-002", "MAN §8.1 (pág. 11)", "responder cada consulta en menos de 2 segundos", "M", "ALTO")]},
            {"tipo": "tabla", "titulo": "REQUISITOS FUERA DEL ALCANCE DE ESTA VERSIÓN", "alcanceRequisitos": "fuera-del-alcance",
             "compact": True, "columnas": _COLS, "widths": [50, 80, 220, 30, 75],
             "filas": [_fila_urs("URS-004", "MAN §9.9 (pág. 20)", "exportar los reportes mensuales al formato definido", "D", "MEDIO")]
             + list(extra_fuera)}]}


def urs_guardado():
    return fu_urs.urs_de_documento(urs_doc())


# ── mundo con base (fuentes) ─────────────────────────────────────────────────

from _hlra_helper import DOC_MAN, MundoHlra, P, ficha_con_personas, item  # noqa: E402

CLAVES = ("aaaa000000000001", "aaaa000000000002", "aaaa000000000003")


def ficha_frs():
    f = ficha_con_personas()
    f["listas"]["interfaces"] = [{"id": "r2", "datos": {"nombre": "Sistema de planta", "sentido": "entrante", "datos": "resultados",
                                                         "situacion": "activa"}}]
    return f


def docs_ok():
    return {"URS": urs_doc()}


def mundo_frs_ok():
    """Proyecto GAMP 4 con levantamiento listo (tres items «usa»), mapa cerrado (P1, P2), ficha con una interfaz y el URS del escenario
    (el URS va aparte, en `docs_ok()`: lo pasa el llamador como documento del motor)."""
    m = MundoHlra()
    m.categoria()
    m.descripcion()
    m.documento(DOC_MAN, "MAN-X-001")
    items = [item(CLAVES[0], "Alta de muestra", modulo="Registro de muestras", detalle="Se registra cada muestra con un código único."),
             item(CLAVES[1], "Baja de muestra", modulo="Registro de muestras", seccion="4.5", pagina=6,
                  detalle="La baja exige un motivo y se avisa al sistema de planta."),
             item(CLAVES[2], "Bloqueo de cuenta", modulo="Accesos", seccion="3.1", pagina=2,
                  detalle="Bloquea la cuenta tras 5 intentos fallidos.")]
    m.levantamiento("1" * 32, DOC_MAN, items, {c: "usa" for c in CLAVES})
    m.mapa(pasos=[("P1", "Recibir la muestra", ["F:" + CLAVES[0]], False), ("P2", "Archivar el informe", [], True)])
    m.ficha(ficha_frs())
    return m


# ── paquete del escenario (lo que arma `redactor_frs_fuentes.reunir`, sin base) ─────────────────────

def _item_doc(ref, clave, nombre, modulo, detalle, seccion, pagina, tipo="funciones"):
    return {"ref": ref, "clave": clave, "tipo": tipo, "modulo": modulo, "nombre": nombre, "detalle": detalle,
            "citas": [{"pagina": pagina, "cita": f"Cita de {nombre} en el manual."}], "seccion": seccion, "pagina": pagina,
            "decision": "usa", "motivo": None}


def paquete_frs(urs_extra=(), sin_dato=(), gamp="4"):
    d = urs_doc(extra_funcionales=urs_extra)
    for fila in d["secciones"][1]["filas"]:
        if isinstance(fila, list) and fila[0]["text"] in sin_dato:
            fila[4] = {"text": "???"}
    return {
        "sistema": {"nombre": "Sistema Ejemplo", "cliente": "Cliente Ejemplo", "version": "2.0", "proveedor": "Proveedor Ejemplo",
                    "codigo": "FRS-P1"},
        "gamp": gamp, "urs": fu_urs.urs_de_documento(d),
        "documentos": [{"documento_id": "d1", "codigo": "MAN-X-001", "sigla": "MAN", "titulo": "Manual de uso", "version": "1",
                        "levantamiento_id": "l1", "items": [
                            _item_doc("d1:i1", "i1", "Alta de muestra", "Registro de muestras",
                                      "Se registra cada muestra con un código único.", "4.2", 3),
                            _item_doc("d1:i2", "i2", "Baja de muestra", "Registro de muestras",
                                      "La baja exige un motivo y se avisa al sistema de planta.", "4.5", 6),
                            _item_doc("d1:i3", "i3", "Bloqueo de cuenta", "Accesos", "Bloquea la cuenta tras 5 intentos fallidos.", "3.1", 2)]}],
        "mapa": {"pasos": [{"id": "P1", "proceso": "Recibir la muestra", "quien": "Analista", "donde": "Sistema Ejemplo", "dato": "muestra",
                            "dato_accion": "crea", "decision": None, "fuera_sistema": False},
                           {"id": "P2", "proceso": "Archivar el informe", "quien": "Analista", "donde": "Archivo", "dato": "informe",
                            "dato_accion": "lee", "decision": None, "fuera_sistema": True}]},
        "ficha": {"interfaces": [{"ref": "interfaces.1", "nombre": "Sistema de planta", "sentido": "entrante", "datos": "resultados",
                                  "situacion": "activa"}], "roles_usuarios": [{"rol": "Analista", "cantidad": 4}]},
        "hlra": {"existe": True, "funciones": [{"ref": "H1", "funcion": "Registro de muestras", "criticidad": "CRITICO"},
                               {"ref": "H2", "funcion": "Reportes", "criticidad": "MEDIO"}]},
        "sin_decidir": 0}


def inventario(nf=1, if_=1):
    return {"FRS": {"nextId": f"FRS-{nf:03d}", "existing": []}, "FRS-IF": {"nextId": f"FRS-IF-{if_:03d}", "existing": []}}


# ── salida guionada del modelo ───────────────────────────────────────────────

def req(clase="funcional", texto="registro de cada muestra con su código único", urs=("URS-001",), origenes=(), protocolo="", rotulo="",
        notificacion="", entradas="", resultado=""):
    return {"clase": clase, "texto": texto, "urs_origen": list(urs), "origenes": [dict(o) for o in origenes], "protocolo": protocolo,
            "rotulo": rotulo, "notificacion": notificacion, "entradas": entradas, "resultado": resultado}


def salidas_por_tanda():
    ficha = {"tipo": "ficha", "ref": "interfaces.1"}
    return {
        "T01": [req(), req(texto="baja de una muestra con su motivo y aviso al sistema de planta", urs=("URS-001", "URS-002"),
                           origenes=[{"tipo": "manual", "ref": "d1:i2"}]),
                req("interfaz", "envío del aviso de baja de cada muestra desde el sistema hacia el Sistema de planta", ("URS-002",), [ficha])],
        "T02": [req(texto="bloqueo de la cuenta tras 5 intentos fallidos", urs=("URS-003",), origenes=[{"tipo": "manual", "ref": "d1:i3"}])],
        "T03": [req(texto="conservación del registro de auditoría durante 5 años", urs=("URS-NF-001",))],
        "T04": [req(texto="respuesta de cada consulta en menos de 2 segundos", urs=("URS-NF-002",)),
                req("desempeno", "menor a 2 segundos por consulta", ("URS-NF-002",), rotulo="Tiempo de respuesta")]}


def salida_frs(tanda="T01", **cambios):
    """La salida del modelo (dict) para una tanda del escenario; `cambios` pisa claves (p. ej. requisitos=[...])."""
    s = {"requisitos": salidas_por_tanda()[tanda], "sin_funcion": [], "logica_no_documentada": []}
    s.update(cambios)
    return s


# ── siembra para el servidor real (rutas): proyecto listo para el redactor de FRS ───────────────────

def guion_frs():
    """El guion del proveedor simulado: una salida por tanda del escenario, con los ids de documento como marcador `{DOC}`."""
    marca = {"d1:i2": "{DOC}:aaaa000000000002", "d1:i3": "{DOC}:aaaa000000000003", "d1:i1": "{DOC}:aaaa000000000001"}
    salidas = []
    for k in ("T01", "T02", "T03", "T04"):
        reqs = copy.deepcopy(salidas_por_tanda()[k])
        for r in reqs:
            for o in r["origenes"]:
                o["ref"] = marca.get(o["ref"], o["ref"])
        salidas.append({"requisitos": reqs, "sin_funcion": [], "logica_no_documentada": []})
    return salidas


def sembrar_frs(s, pid, *, urs=True, ficha=True, categoria=True, **kw):
    """Proyecto con categoria, consentimiento, levantamiento con tres funciones «usa», mapa cerrado y HLRA (como el del URS), mas el URS
    guardado del escenario y la ficha con una interfaz. `urs=False` deja el proyecto sin URS."""
    from ficha import almacen as ficha_almacen
    from _permisos_helper import _con
    from _redactor_helper import sembrar_documento
    from test_redactor_urs_rutas import sembrar
    sembrar(s, pid, urs=False, categoria=categoria, items=0, declara_integridad=False, **kw)      # la ficha la pone este escenario
    _sembrar_levantamiento(s, pid)
    if urs:
        sembrar_documento(s, pid, "URS", urs_doc())
    if ficha:
        con = _con(s.db_path)
        con.isolation_level = None
        try:
            assert ficha_almacen.guardar(con, pid, 0, ficha_frs(), motivo=None, autor="adm", campos_cambiados=[]) == 1
        finally:
            con.close()


def _sembrar_levantamiento(s, pid):
    """Levantamiento listo con las tres funciones «usa» del escenario (seccion y pagina como las que cita el URS) y el guion con su id."""
    import uuid
    from _permisos_helper import _con
    from agentes import lector_levantamientos as lv
    con = _con(s.db_path)
    con.isolation_level = None
    try:
        doc_id = uuid.uuid4().hex
        s.ruta_guion.write_text(json.dumps(s.guion).replace("{DOC}", doc_id), encoding="utf-8")
        con.execute(
            "INSERT INTO lector_documentos (id, project_id, codigo, codigo_clave, titulo, nombre_archivo, paginas, tamano_bytes, "
            "huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, autorizacion_version, creado_en) "
            "VALUES (?, ?, 'MAN-LIMS-001', 'man-lims-001', 'Manual', 'm.pdf', 12, 10, ?, 'adm', 1.0, 'x', 'v', 1.0)", (doc_id, pid, "h" * 64))
        datos = ((1, "Alta de muestra", "Registro de muestras", "4.2", 3, "Se registra cada muestra con un código único."),
                 (2, "Baja de muestra", "Registro de muestras", "4.5", 6, "La baja exige un motivo y se avisa al sistema de planta."),
                 (3, "Bloqueo de cuenta", "Accesos", "3.1", 2, "Bloquea la cuenta tras 5 intentos fallidos."))
        its = [{"id": f"L-{k}", "clave": f"aaaa00000000000{k}", "tipo": "funciones", "nombre": nombre, "modulo": modulo, "pagina": pag,
                "paginas": [pag], "seccion": sec, "detalle": detalle, "citas": [{"pagina": pag, "cita": f"El sistema permite: {nombre}."}],
                "apariciones": []} for k, nombre, modulo, sec, pag, detalle in datos]
        dep = {"resultado": "depurado", "items": its, "modulos": [], "declaraciones": {}}
        lev = uuid.uuid4().hex
        con.execute(
            "INSERT INTO lector_levantamientos (id, project_id, documento_id, clave, huella_texto, paginas, caracteres, modelo, "
            "versiones_json, estado, bloques_total, bloques_hechos, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, "
            "resultado_json, depuracion_json, creado_por, creado_en, actualizado_en) VALUES (?, ?, ?, ?, ?, 12, 10, 'm', '{}', 'listo', 1, 1, "
            "0, 0, 0, 0, '[]', ?, ?, 'adm', 1.0, 1.0)", (lev, pid, doc_id, "k" + lev, "h" * 64, json.dumps({"items": []}), json.dumps(dep)))
        for it in its:
            lv.guardar_decision(con, pid, lev, {"clave": it["clave"], "decision": "usa", "motivo": None, "nota": None}, "adm")
    finally:
        con.close()
