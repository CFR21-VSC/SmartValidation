"""Redactor de URS: guardado del documento como borrador, con confirmacion verificada en el servidor y freno del motor.

Funcion con las dependencias del servidor inyectadas (no importa server.py): leer documentos y fuentes, calcular el pack de
coherencia, analizar, diferenciar, escribir y auditar. Pasos: trabajo detenido y no guardado, nada pendiente de confirmar (se
cuenta en el servidor), total que vio la persona, fuentes y URS sin cambios, armado por codigo desde `nextId` del pack, freno del
motor (bloqueos del pack o hallazgos criticos nuevos de coherencia y cascada; motor caido = no se guarda) y escritura por la unica via
(`_doc_write`) como borrador, con la revision esperada. Un cerrojo por proyecto serializa dos pedidos a la vez.
Nunca devuelve ni audita texto libre (requisitos, citas, mensajes del motor): solo ids, codigos y conteos.
"""
import re
import threading
import weakref

from . import redactor_urs_almacen as alm, redactor_urs_documento as doc, redactor_urs_fuentes as fu

RAZONES = ("trabajo_no_encontrado", "en_marcha", "no_listo", "ya_guardado", "faltan_confirmaciones", "total_distinto", "urs_cambio",
           "urs_aprobado", "fuentes_cambiaron", "bloqueos_de_coherencia", "motor_no_disponible", "sin_requisitos",
           "documento_invalido", "firmas_sin_dato", "error_escritura")
ESTADOS_QUE_ENTRAN = ("aceptado", "editado", "fuera_alcance")
MAX_BLOQUEOS = 20
MAX_IDS_AUDITORIA = 12
_TOKEN = re.compile(r"[A-Za-z0-9_.\-]{1,60}")
_DOCUMENTOS = re.compile(r"[A-Za-z0-9_.\-]{1,40}(?:, [A-Za-z0-9_.\-]{1,40}){0,7}")
_ID_DE_DOCUMENTO = re.compile(r"[A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]{1,6}){0,2}-\d{1,4}")
_CLAVES_TOKEN = ("tipo", "type", "code", "id", "bucket", "severity", "docType", "fromDoc", "toDoc", "tcId")
_MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre")
_CLAVES_PAQUETE = ("code", "systemName", "systemVersion", "systemSubtitle", "client", "qmsLabel", "year")
_CERROJOS = weakref.WeakValueDictionary()
_CERROJOS_LOCK = threading.Lock()


def _cerrojo_de(project_id: str):
    """El cerrojo del proyecto: lo toman el guardado y las decisiones de la revision (una decision no se cuela entre la
    lectura del guardado y su escritura)."""
    with _CERROJOS_LOCK:
        c = _CERROJOS.get(project_id)
        if c is None:
            c = _CERROJOS[project_id] = threading.Lock()
        return c


def _clave_bloqueo(seguro: dict) -> tuple:
    return tuple(sorted(seguro.items()))


def _error(status: int, reason: str, **extra) -> dict:
    return {"ok": False, "status": status, "reason": reason, **extra}


def _bloqueos_seguros(items) -> list:
    """De cada hallazgo del motor deja solo campos cerrados (ids y codigos). El texto del hallazgo puede citar documentos del
    cliente: no sale."""
    out = []
    for it in (items if isinstance(items, list) else [])[:MAX_BLOQUEOS]:
        if not isinstance(it, dict):
            continue
        s = {k: it[k] for k in _CLAVES_TOKEN if isinstance(it.get(k), str) and _TOKEN.fullmatch(it[k])}
        if isinstance(it.get("documento"), str) and _DOCUMENTOS.fullmatch(it["documento"]):
            s["documento"] = it["documento"]
        if isinstance(it.get("valor"), str) and _ID_DE_DOCUMENTO.fullmatch(it["valor"]):
            s["valor"] = it["valor"]
        out.append(s)
    return out


def _requisitos(filas: list) -> list:
    """Filas decididas por la persona -> entrada de `armar`. El texto es el editado si lo hay."""
    return [{"req_id": f["id"], "clase": f["clase"], "grupo": f["grupo"], "texto": f["texto"], "origenes": f["origenes"],
             "tipo": f["tipo_confirmado"], "criticidad": f["criticidad_confirmada"], "tema": f["tema"], "nota_ref": f["nota_ref"],
             "fuera_alcance": f["estado"] == "fuera_alcance"} for f in filas]


def _token_valido(valor, maximo=80) -> bool:
    return isinstance(valor, str) and 0 < len(valor) <= maximo and re.fullmatch(r"[A-Za-z0-9._\- ]+", valor) is not None


def meta_de(documentos: dict, project_id: str, usuario: str, datos_proyecto, ahora) -> dict:
    """Portada de un URS nuevo, desde lo que el proyecto ya tiene (HLRA primero, despues VP) y la ficha del proyecto. Nada del
    modelo: el codigo sale del codigo del HLRA/VP (HLRA-X -> URS-X) o del paquete."""
    origen = next((d for d in (documentos.get("HLRA"), documentos.get("VP")) if isinstance(d, dict)), {})
    paquete = origen.get("package") if isinstance(origen.get("package"), dict) else {}
    seccion = origen.get("document") if isinstance(origen.get("document"), dict) else {}
    pkg = {k: paquete[k] for k in _CLAVES_PAQUETE if isinstance(paquete.get(k), (str, int)) and not isinstance(paquete.get(k), bool)}
    datos = datos_proyecto or {}
    if not pkg.get("systemName") and _token_valido(datos.get("system_name"), 200):
        pkg["systemName"] = datos["system_name"]
    if not pkg.get("client") and _token_valido(datos.get("cliente"), 200):
        pkg["client"] = datos["cliente"]
    codigo_origen = seccion.get("code") if isinstance(seccion.get("code"), str) else ""
    m = re.fullmatch(r"(?:HLRA|VP)-([A-Za-z0-9._\-]{1,70})", codigo_origen.strip())
    if m:
        codigo = f"URS-{m.group(1)}"
    elif isinstance(pkg.get("code"), str) and re.fullmatch(r"[A-Za-z0-9._\-]{1,70}", pkg["code"]):
        codigo = pkg["code"] if pkg["code"].upper().startswith("URS-") else f"URS-{pkg['code']}"
    else:
        codigo = "URS-" + re.sub(r"[^A-Za-z0-9._\-]", "-", project_id)[:70]
    owner = seccion.get("processOwner") if isinstance(seccion.get("processOwner"), str) else ""
    return {"codigo": codigo[:80], "version": "1.0", "fecha": f"{_MESES[ahora.month - 1]} {ahora.year}", "autor": usuario,
            "proceso_owner": owner, "package": pkg}


def guardar(db, project_id: str, trabajo_id: str, usuario: str, ip: str, *, confirmo_total, leer_documentos, leer_fuentes, leer_urs,
            calcular_pack, analizar, diferencias, escribir, auditar, datos_proyecto=None, ahora=None) -> dict:
    """ok: {"ok": True, "documento": {"code","rev","creado"}, "agregados": n, "ids": [...], "fuera_de_alcance": k,
    y, si el proyecto ya traia bloqueos del motor, "avisos_previos": [{ids y codigos}], "total_avisos_previos": n}
    error: {"ok": False, "status": int, "reason": str, **extra} (reason de RAZONES, nunca texto libre).

    leer_documentos(db, pid) -> {TIPO: contrato}; leer_fuentes(db, pid) -> reunir(); leer_urs(db, pid) -> None | {"rev", "contenido"} |
    {"ambiguo": True}; calcular_pack(pid, documentos, para) -> (estado_http, pack); analizar(pid, documentos) -> dict | None;
    diferencias(antes, despues) -> {"CRITICO": [...], ...}; escribir(db, pid, tipo, payload, expected_rev=) -> resultado de _doc_write;
    auditar(db, usuario, accion, pid, texto); datos_proyecto(db, pid) -> {"system_name", "cliente"}; ahora: datetime (UTC)."""
    with _cerrojo_de(project_id):
        return _guardar(db, project_id, trabajo_id, usuario, ip, confirmo_total, leer_documentos, leer_fuentes, leer_urs, calcular_pack,
                        analizar, diferencias, escribir, auditar, datos_proyecto, ahora)


def _guardar(db, pid, tid, usuario, ip, confirmo_total, leer_documentos, leer_fuentes, leer_urs, calcular_pack, analizar, diferencias,
             escribir, auditar, datos_proyecto, ahora) -> dict:
    t = alm.obtener(db, pid, tid)                # dentro del cerrojo: lo que otro pedido acaba de guardar ya se ve
    if t is None:
        return _error(404, "trabajo_no_encontrado")
    if t["guardado_en"] is not None:
        return _error(409, "ya_guardado", guardado_rev=t["guardado_rev"])
    if t["estado"] in alm.ACTIVOS:
        return _error(409, "en_marcha")
    if t["estado"] != "listo":
        return _error(409, "no_listo")
    huella_revision = alm.huella_revision(db, tid)            # lo que se lee desde aca se vuelve a comparar antes de escribir
    pendientes = alm.pendientes_de_confirmar(db, tid)         # se cuenta aca: lo que diga la pantalla no vale
    if any(pendientes.values()):
        return _error(409, "faltan_confirmaciones", **pendientes)
    filas = [f for f in alm.filas_de(db, tid) if f["estado"] in ESTADOS_QUE_ENTRAN]
    if not filas:
        return _error(409, "sin_requisitos")
    if isinstance(confirmo_total, bool) or not isinstance(confirmo_total, int) or confirmo_total != len(filas):
        return _error(409, "total_distinto", total=len(filas))
    fuentes = leer_fuentes(db, pid)
    if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != t["huella_fuentes"]:
        return _error(409, "fuentes_cambiaron")
    actual = leer_urs(db, pid)
    if actual is not None and actual.get("ambiguo"):
        return _error(409, "urs_cambio")
    if t["modo"] == "agregar":
        if actual is None or actual["rev"] != t["base_rev"]:
            return _error(409, "urs_cambio")
        base, rev_esperada = actual["contenido"], t["base_rev"]
    else:
        if actual is not None:
            return _error(409, "urs_cambio")
        base, rev_esperada = None, 0                         # 0 = «no existe todavia»: _doc_write no pisa a quien lo creo antes
    documentos = leer_documentos(db, pid)
    estado, pack = calcular_pack(pid, documentos, "URS")
    if estado != 200 or not isinstance(pack, dict) or not isinstance(pack.get("idInventory"), dict):
        return _error(503, "motor_no_disponible")
    previos = {_clave_bloqueo(b) for b in _bloqueos_seguros(pack.get("blockingIssues"))}     # lo que el proyecto ya traia
    ahora = ahora or _ahora()
    meta = {} if base is not None else meta_de(documentos, pid, usuario, datos_proyecto(db, pid) if datos_proyecto else None, ahora)
    try:
        armado = doc.armar(_requisitos(filas), fuentes["paquete"], inventario=pack["idInventory"], base=base, meta=meta)
    except doc.ErrorDocumento:
        return _error(422, "documento_invalido")
    # Freno propio del redactor: el guardado normal no frena las actualizaciones, este si.
    despues = {**documentos, "URS": armado["documento"]}
    estado2, pack2 = calcular_pack(pid, despues, "URS")
    if estado2 != 200 or not isinstance(pack2, dict):
        return _error(503, "motor_no_disponible")
    # Frena solo lo que el armado agrega: un bloqueo que el proyecto ya tenia (mismo codigo e ids) se informa como aviso.
    bloqueos_todos = pack2.get("blockingIssues") if isinstance(pack2.get("blockingIssues"), list) else []
    nuevos = [b for b in bloqueos_todos if not isinstance(b, dict) or _clave_bloqueo(_bloqueos_seguros([b])[0]) not in previos]
    avisos = [b for b in _bloqueos_seguros(bloqueos_todos) if _clave_bloqueo(b) in previos]
    if nuevos:
        return _error(409, "bloqueos_de_coherencia", blockingIssues=_bloqueos_seguros(nuevos), total_bloqueos=len(nuevos))
    antes_a, despues_a = analizar(pid, documentos), analizar(pid, despues)
    if not isinstance(antes_a, dict) or not isinstance(despues_a, dict):
        return _error(503, "motor_no_disponible")
    # `gaps` es la trazabilidad hacia abajo (URS sin caso de prueba, riesgo sin mitigante): un URS recien escrito siempre la tiene
    # incompleta porque los protocolos vienen despues, asi que no frena. Si frenan la coherencia y la cascada entre documentos.
    criticos = [c for c in ((diferencias(antes_a, despues_a) or {}).get("CRITICO") or [])
                if not (isinstance(c, dict) and c.get("bucket") == "gaps")]
    if criticos:
        return _error(409, "bloqueos_de_coherencia", blockingIssues=_bloqueos_seguros(criticos), total_bloqueos=len(criticos))
    # Ultima mirada: si una decision cambio filas o pendientes desde el principio, lo que se armo ya no es lo que la persona vio.
    if alm.huella_revision(db, tid) != huella_revision:
        return _error(409, "total_distinto", total=len([f for f in alm.filas_de(db, tid) if f["estado"] in ESTADOS_QUE_ENTRAN]))
    r = escribir(db, pid, "URS", armado["documento"], expected_rev=rev_esperada)
    if not isinstance(r, dict) or not r.get("ok"):
        razon = (r or {}).get("reason") if isinstance(r, dict) else None
        status = (r or {}).get("status") if isinstance(r, dict) else None
        if razon == "conflict":
            return _error(409, "urs_cambio")
        if razon == "aprobado":
            return _error(409, "urs_aprobado")
        if razon == "firmas_sin_dato":
            return _error(503, "firmas_sin_dato")
        return _error(status if isinstance(status, int) and 400 <= status < 600 else 500, "error_escritura")
    ids = armado["ids"]
    try:
        alm.marcar_guardado(db, tid, rev=int(r["rev"]), ids=ids)
    except Exception as e:
        print(f"[REDACTOR-URS] el URS se escribio pero no se pudo marcar el trabajo ({type(e).__name__})")
    asignados = sorted(ids.values())
    muestra = ", ".join(asignados[:MAX_IDS_AUDITORIA]) + (f" y {len(asignados) - MAX_IDS_AUDITORIA} más" if len(asignados) > MAX_IDS_AUDITORIA else "")
    fuera = sum(1 for f in filas if f["estado"] == "fuera_alcance")
    auditar(db, usuario, "redactor_urs_guardar", pid,
            f"Trabajo {tid}: URS guardado como borrador (rev {r['rev']}, {'creado' if r.get('created') else 'actualizado'}), "
            f"{len(filas)} requisito(s), {fuera} fuera de alcance. Ids: {muestra}.")
    salida = {"ok": True, "documento": {"code": r.get("code"), "rev": int(r["rev"]), "creado": bool(r.get("created"))},
              "agregados": len(filas), "ids": asignados, "fuera_de_alcance": fuera}
    if avisos:
        salida["avisos_previos"], salida["total_avisos_previos"] = avisos, len(avisos)
    return salida


def _ahora():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)
