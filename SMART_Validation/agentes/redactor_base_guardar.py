"""Redactores: guardado generico del documento como borrador, con confirmacion verificada en el servidor y freno del motor.

Funcion con las dependencias del servidor inyectadas (no importa server.py): leer documentos, fuentes y revisiones, calcular el pack
de coherencia, analizar, diferenciar, escribir y auditar. Pasos: trabajo detenido y no guardado, nada pendiente de confirmar (se
cuenta en el servidor), total que vio la persona, fuentes sin cambios, documentos de arriba sin cambios (`desactualizado`), documento
propio sin cambios, armado por codigo desde `nextId` del pack, freno del motor (bloqueos del pack o hallazgos criticos nuevos de
coherencia y cascada; motor caido = no se guarda) y escritura por la unica via (`_doc_write`) como borrador, con la revision esperada.
Un cerrojo por proyecto serializa dos pedidos a la vez. Nunca devuelve ni audita texto libre: solo ids, codigos y conteos.
"""
import re
import threading
import weakref

from . import codigo_documento, redactor_base_almacen as alm, redactor_base_autoverificar as av, redactor_base_revisiones as revs, redactor_urs_fuentes as fu
from . import redactor_fuentes_usadas as rfu

RAZONES = ("trabajo_no_encontrado", "en_marcha", "no_listo", "ya_guardado", "faltan_confirmaciones", "total_distinto", "urs_cambio",
           "documento_cambio", "urs_aprobado", "documento_aprobado", "desactualizado", "fuentes_cambiaron", "bloqueos_de_coherencia",
           "motor_no_disponible", "sin_requisitos", "documento_invalido", "autoverificacion", "firmas_sin_dato", "error_escritura")
ESTADOS_QUE_ENTRAN = ("aceptado", "editado", "fuera_alcance")
MAX_BLOQUEOS = 20
MAX_IDS_AUDITORIA = 12
_TOKEN = re.compile(r"[A-Za-z0-9_.\-]{1,60}")
_DOCUMENTOS = re.compile(r"[A-Za-z0-9_.\-]{1,40}(?:, [A-Za-z0-9_.\-]{1,40}){0,7}")
_ID_DE_DOCUMENTO = re.compile(r"[A-Z][A-Z0-9]{0,5}(?:-[A-Z0-9]{1,6}){0,2}-\d{1,4}")
_CLAVES_TOKEN = ("tipo", "type", "code", "id", "bucket", "severity", "docType", "fromDoc", "toDoc", "tcId")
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


_DONDE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]{0,40}|\d{1,3} fila \d{1,4}|\d{1,3} -> \d{1,3}(?: [A-Z]+-\d{2,4})?")


_CODIGO = re.compile(r"[a-z][a-z0-9_]{0,60}")


def normalizar_hallazgos(x):
    """Lista de {codigo, donde} que manda la pantalla (los hallazgos aceptados o a corregir) -> [(codigo, donde)], o None si la forma,
    el tamano o algun `donde` no es valido (el mismo filtro con que se manda). Nunca se acepta nada en blanco ni un «todo»."""
    if x is None:
        return []
    if not isinstance(x, list) or len(x) > av.MAX_HALLAZGOS:
        return None
    out = []
    for h in x:
        if not isinstance(h, dict) or set(h) != {"codigo", "donde"} or not isinstance(h["codigo"], str) or not isinstance(h["donde"], str) \
                or not _CODIGO.fullmatch(h["codigo"]) or not _DONDE.fullmatch(h["donde"]):
            return None
        out.append((h["codigo"], h["donde"]))
    return out


def correcciones_aplicadas(pedidas, restan) -> int:
    """Cuantas de las correcciones pedidas dejaron efectivamente de ser hallazgo (las pedidas que siguen en `restan` no se dan por aplicadas)."""
    return len(set(pedidas) - set(restan))


def _seguro_donde(d) -> str:
    """`donde` es un id, un numero de seccion o «seccion fila»: lo que no tiene esa forma se manda como «0»."""
    return d if isinstance(d, str) and _DONDE.fullmatch(d) else "0"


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



def frenar_por_motor(pid, tipo, documentos, documento, pack_antes, calcular_pack, analizar, diferencias) -> tuple:
    """Freno propio del redactor (el guardado normal no frena las actualizaciones, este si). (error | None, avisos): `avisos` son los
    bloqueos que el proyecto ya traia antes (`pack_antes`) y siguen; frena solo lo que el documento agrega. Motor caido = no se guarda."""
    previos = {_clave_bloqueo(b) for b in _bloqueos_seguros(pack_antes.get("blockingIssues"))}     # lo que el proyecto ya traia
    despues = {**documentos, tipo: documento}
    estado, pack = calcular_pack(pid, despues, tipo)
    if estado != 200 or not isinstance(pack, dict):
        return _error(503, "motor_no_disponible"), []
    # Un bloqueo que el proyecto ya tenia (mismo codigo e ids) se informa como aviso.
    todos = pack.get("blockingIssues") if isinstance(pack.get("blockingIssues"), list) else []
    nuevos = [b for b in todos if not isinstance(b, dict) or _clave_bloqueo(_bloqueos_seguros([b])[0]) not in previos]
    avisos = [b for b in _bloqueos_seguros(todos) if _clave_bloqueo(b) in previos]
    if nuevos:
        return _error(409, "bloqueos_de_coherencia", blockingIssues=_bloqueos_seguros(nuevos), total_bloqueos=len(nuevos)), avisos
    antes_a, despues_a = analizar(pid, documentos), analizar(pid, despues)
    if not isinstance(antes_a, dict) or not isinstance(despues_a, dict):
        return _error(503, "motor_no_disponible"), avisos
    # `gaps` es la trazabilidad hacia abajo (sin caso de prueba, riesgo sin mitigante): un documento recien escrito siempre la tiene
    # incompleta porque los protocolos vienen despues, asi que no frena. Si frenan la coherencia y la cascada entre documentos.
    criticos = [c for c in ((diferencias(antes_a, despues_a) or {}).get("CRITICO") or [])
                if not (isinstance(c, dict) and c.get("bucket") == "gaps")]
    if criticos:
        return _error(409, "bloqueos_de_coherencia", blockingIssues=_bloqueos_seguros(criticos), total_bloqueos=len(criticos)), avisos
    return None, avisos


def guardar(db, perfil, project_id: str, trabajo_id: str, usuario: str, ip: str, *, confirmo_total, leer_documentos, leer_fuentes,
            leer_documento, calcular_pack, analizar, diferencias, escribir, auditar, datos_proyecto=None, ahora=None, meta_de=None,
            aceptados=None, corregir=None) -> dict:
    """ok: {"ok": True, "documento": {"code","rev","creado"}, "agregados": n, "ids": [...], "fuera_de_alcance": k, "avisos": [codigos]
    y, si el proyecto ya traia bloqueos del motor, "avisos_previos": [{ids y codigos}], "total_avisos_previos": n}
    error: {"ok": False, "status": int, "reason": str, **extra} (reason de RAZONES, nunca texto libre).

    leer_documentos(db, pid) -> {TIPO: contrato} (solo para el pack); leer_fuentes(db, pid) -> fuentes del perfil;
    leer_documento(db, pid, tipo[, con_contenido]) -> None | {"rev","estado",...,["contenido"]} | {"ambiguo": True}, leido de `documents`;
    calcular_pack(pid, documentos, para) -> (estado_http, pack); analizar(pid, documentos) -> dict | None;
    diferencias(antes, despues) -> {"CRITICO": [...], ...}; escribir(db, pid, tipo, payload, expected_rev=) -> resultado de _doc_write;
    auditar(db, usuario, accion, pid, texto); datos_proyecto(db, pid) -> {"system_name", "cliente"};
    meta_de(documentos, pid, usuario, datos, ahora) -> portada de un documento nuevo; ahora: datetime (UTC).
    aceptados / corregir: [(codigo, donde)] (ver normalizar_hallazgos). `corregir` aplica las correcciones deterministas que el codigo
    propuso para esos hallazgos y vuelve a verificar. `aceptados` es la lista exacta que la persona vio y decidio guardar igual: se guarda
    solo si lo que se encuentra ahora esta contenido en ella (uno nuevo = 422 otra vez) y queda registrado en el documento y en la auditoria."""
    with _cerrojo_de(project_id):
        return _guardar(db, perfil, project_id, trabajo_id, usuario, confirmo_total, leer_documentos, leer_fuentes, leer_documento,
                        calcular_pack, analizar, diferencias, escribir, auditar, datos_proyecto, ahora, meta_de, aceptados, corregir)


def _guardar(db, perfil, pid, tid, usuario, confirmo_total, leer_documentos, leer_fuentes, leer_documento, calcular_pack, analizar,
             diferencias, escribir, auditar, datos_proyecto, ahora, meta_de, aceptados, corregir) -> dict:
    t = alm.obtener(db, pid, tid)                # dentro del cerrojo: lo que otro pedido acaba de guardar ya se ve
    if t is None:
        return _error(404, "trabajo_no_encontrado")
    if t["guardado_en"] is not None:
        return _error(409, "ya_guardado", guardado_rev=t["guardado_rev"])
    if t["estado"] in alm.ACTIVOS:
        return _error(409, "en_marcha")
    if t["estado"] != "listo":
        return _error(409, "no_listo")
    fuentes = leer_fuentes(db, pid)
    paquete = fuentes["paquete"] if fuentes.get("ok") else None
    huella_revision = alm.huella_revision(db, perfil, tid, paquete=paquete)     # lo que se lee desde aca se vuelve a comparar antes de escribir
    pendientes = alm.pendientes_de_confirmar(db, perfil, tid, paquete=paquete)  # se cuenta aca: lo que diga la pantalla no vale
    if any(pendientes.values()):
        return _error(409, "faltan_confirmaciones", **pendientes)
    filas = [f for f in alm.filas_de(db, tid) if f["estado"] in ESTADOS_QUE_ENTRAN]
    if not filas:
        return _error(409, "sin_requisitos")
    if isinstance(confirmo_total, bool) or not isinstance(confirmo_total, int) or confirmo_total != len(filas):
        return _error(409, "total_distinto", total=len(filas))
    frenan = tuple(perfil.frenan_al_guardar)
    if frenan:
        cambiados = revs.desactualizados({k: (t.get("revisiones") or {}).get(k) for k in frenan},
                                         revs.revisiones_de(db, pid, frenan, leer_documento))
        if cambiados:
            return _error(409, "desactualizado", documentos=[c["documento"] for c in cambiados])
    if paquete is None or fu.huella_paquete(paquete) != t["huella_fuentes"]:
        return _error(409, "fuentes_cambiaron")
    actual = leer_documento(db, pid, perfil.documento, True)
    if actual is not None and actual.get("ambiguo"):
        return _error(409, perfil.razon_cambio)
    if t["modo"] == "agregar":
        if actual is None or actual["rev"] != t["base_rev"]:
            return _error(409, perfil.razon_cambio)
        base, rev_esperada = actual["contenido"], t["base_rev"]
    else:
        if actual is not None:
            return _error(409, perfil.razon_cambio)
        base, rev_esperada = None, 0                         # 0 = «no existe todavia»: _doc_write no pisa a quien lo creo antes
    documentos = leer_documentos(db, pid)
    estado, pack = calcular_pack(pid, documentos, perfil.documento)
    if estado != 200 or not isinstance(pack, dict) or not isinstance(pack.get("idInventory"), dict):
        return _error(503, "motor_no_disponible")
    ahora = ahora or _ahora()
    meta = {}
    if base is None and meta_de is not None:
        meta = meta_de(documentos, pid, usuario, datos_proyecto(db, pid) if datos_proyecto else None, ahora)
        codigo_documento.sin_guion_colgante(meta)
    def armar(filas_, base_):
        extra = {"propuesta": t.get("propuesta_doc") or {}} if perfil.usa_propuesta_doc else {}
        return perfil.armar(filas_, paquete, inventario=pack["idInventory"], base=base_, meta=meta, confirmaciones=t.get("confirmaciones") or {}, **extra)
    try:
        armado = armar(filas, base)
    except Exception as e:
        if type(e).__name__ != "ErrorDocumento":
            raise
        return _error(422, "documento_invalido")
    # Autoverificacion obligatoria: el documento armado se recalcula desde si mismo y desde las fuentes; ante cualquier hallazgo no se guarda
    # salvo que la persona haya decidido guardarlo igual sabiendo exactamente cuales eran (nunca en blanco).
    def verificar(doc, items=filas):
        hallados, correcciones = av.verificar(perfil, doc, paquete=paquete, inventario=pack["idInventory"], base=base, items=items,
                                              ids=armado["ids"], documentos=documentos, confirmaciones=t.get("confirmaciones") or {},
                                              verificado=bool((t.get("versiones") or {}).get("verificador")))
        # lo que dejaron (o no pudieron hacer) las lecturas del final: el documento entero y la coherencia de cada fila
        for lectura in (perfil.consolidacion, perfil.coherencia):
            if lectura is not None:
                ya = {(h["codigo"], h["donde"]) for h in hallados}
                hallados = list(hallados) + [{"codigo": c, "donde": d} for c, d in lectura.hallazgos(t, items) if (c, d) not in ya]
        return hallados, correcciones

    def conteo(hs):
        cuenta = {}
        for h in hs:
            cuenta[h["codigo"]] = cuenta.get(h["codigo"], 0) + 1
        return ", ".join(f"{c} x{n}" for c, n in sorted(cuenta.items()))

    def clave(h):
        return h["codigo"], _seguro_donde(h["donde"])
    asientos = []        # decisiones de la persona: se asientan una sola vez, DESPUES de escribir (si no se guarda, no se dan por hechas)
    hallazgos, fixes = verificar(armado["documento"])
    if hallazgos and corregir:
        pedidas = set(corregir)

        def a_aplicar(hs, fx):
            return [fx[(h["codigo"], h["donde"])] for h in hs if clave(h) in pedidas and (h["codigo"], h["donde"]) in fx]

        def de_documento(fixes_):      # lo que se corrige sobre el documento (las fuentes y los datos de fila se aplican antes, sobre las filas)
            return [fx for fx in fixes_ if not (fx["aplicar"] and all(p[0] in ("origen", "item") for p in fx["aplicar"]))]
        aplicar = a_aplicar(hallazgos, fixes)
        if aplicar:
            antes, items_v, agregados = hallazgos, filas, 0
            pedidos = {clave(h) for h in hallazgos if clave(h) in pedidas and (h["codigo"], h["donde"]) in fixes}
            pasos_origen = [p for fx in aplicar for p in fx["aplicar"] if p[0] == "origen"]
            if pasos_origen:
                # La fuente que se suma vale solo para armar y verificar: el trabajo guardado (filas, huella de revision) no cambia.
                items_v = av.aplicar_origenes(filas, pasos_origen, paquete, perfil)
                agregados = sum(len(f.get("origenes") or []) for f in items_v) - sum(len(f.get("origenes") or []) for f in filas)
            pasos_item = [p for fx in aplicar for p in fx["aplicar"] if p[0] == "item"]
            cambiaron = False
            paquete_c = perfil.paquete_de_correccion(paquete, t) if pasos_item else paquete
            if pasos_item:
                # El dato de fila que se corrige vale solo para armar y verificar: el servidor lo calculo y lo revalida el perfil.
                con_items = av.aplicar_items(items_v, pasos_item, paquete_c, perfil)
                cambiaron = con_items != items_v
                items_v = con_items
            if agregados or cambiaron:
                try:
                    armado = armar(items_v, base)
                    hallazgos, fixes = verificar(armado["documento"], items_v)
                    # una correccion puede destapar otro hallazgo que la persona tambien pidio corregir: se aplica en la misma pasada
                    paquete_c = perfil.paquete_de_correccion(paquete, t)
                    for _vuelta in range(2):
                        destapados = {clave(h) for h in hallazgos if clave(h) in pedidas - pedidos and (h["codigo"], h["donde"]) in fixes}
                        pasos = [p for h in hallazgos if clave(h) in destapados for p in fixes[(h["codigo"], h["donde"])]["aplicar"]
                                 if p[0] == "item"]
                        con_items = av.aplicar_items(items_v, pasos, paquete_c, perfil) if pasos else items_v
                        if con_items == items_v:
                            break
                        items_v, pedidos = con_items, pedidos | destapados
                        armado = armar(items_v, base)
                        hallazgos, fixes = verificar(armado["documento"], items_v)
                except Exception as e:
                    if type(e).__name__ != "ErrorDocumento":
                        raise
                    return _error(422, "documento_invalido")
                aplicar = de_documento(a_aplicar(hallazgos, fixes))        # el resto de las correcciones, sobre el documento rearmado
            else:
                aplicar = de_documento(aplicar)
            if aplicar:
                armado = {**armado, "documento": av.aplicar_correcciones(armado["documento"], aplicar)}
                hallazgos, fixes = verificar(armado["documento"], items_v)
            restan = {clave(h) for h in hallazgos}
            quedaron = [h for h in antes if clave(h) not in restan]
            aplicadas = correcciones_aplicadas(pedidos, restan)
            if aplicadas:        # una correccion que no se pudo aplicar no se da por hecha: el hallazgo sigue a la vista y no se asienta
                asientos.append((f"{perfil.agente}_autoverificacion_corregida",
                                 f"Trabajo {tid}: se aplico la correccion propuesta a {aplicadas} hallazgo(s) de autoverificacion del {perfil.tipo}"
                                 + (f" ({conteo(quedaron)})" if quedaron else "") + (f"; se sumaron {agregados} fuente(s) citada(s)" if agregados else "") + "."))
    aceptada = []
    if hallazgos:
        sin_salida = not isinstance(armado["documento"].get("secciones"), list)     # un documento que no se puede dibujar no se guarda igual
        vistos = {clave(h) for h in hallazgos}
        if not sin_salida and aceptados and vistos <= set(aceptados):
            aceptada = [{"codigo": c, "donde": d} for c, d in sorted(vistos)]
            asientos.append((f"{perfil.agente}_autoverificacion_aceptada",
                             f"Trabajo {tid}: la persona decidio guardar el {perfil.tipo} igual, con {len(hallazgos)} hallazgo(s) de autoverificacion ({conteo(hallazgos)})."))
        else:
            auditar(db, usuario, f"{perfil.agente}_autoverificacion", pid,
                    f"Trabajo {tid}: la autoverificacion rechazo el {perfil.tipo} armado ({len(hallazgos)} hallazgo(s): {conteo(hallazgos)}). No se guardo nada.")
            publicos = []
            for h in hallazgos[:av.MAX_HALLAZGOS]:
                p = {"codigo": h["codigo"], "donde": _seguro_donde(h["donde"])}
                fx = fixes.get((h["codigo"], h["donde"]))
                if fx:
                    p["correccion"] = {"a": fx["a"]}
                publicos.append(p)
            extra = {"nuevos": len(vistos - set(aceptados))} if aceptados else {}
            return _error(422, "autoverificacion", hallazgos=publicos, total_hallazgos=len(hallazgos), salteable=not sin_salida, **extra)
    if aceptada:
        previas = [x for x in ((base or {}).get(av.CLAVE_ACEPTADOS) or []) if isinstance(x, dict)] if isinstance(base, dict) else []
        ya = {(x.get("codigo"), x.get("donde")) for x in previas}
        fecha = (ahora or _ahora()).date().isoformat()
        registro = (previas + [{"codigo": a["codigo"], "donde": a["donde"], "fecha": fecha} for a in aceptada if (a["codigo"], a["donde"]) not in ya])[:av.MAX_HALLAZGOS]
        armado = {**armado, "documento": {**armado["documento"], av.CLAVE_ACEPTADOS: registro}}
    if perfil.citas is not None:       # el documento dice contra que revision de lo que cita se redacto
        armado = {**armado, "documento": perfil.citas.con_revision(armado["documento"], t.get("revisiones") or {})}
    freno, avisos = frenar_por_motor(pid, perfil.documento, documentos, armado["documento"], pack, calcular_pack, analizar, diferencias)
    if freno is not None:
        return freno
    # Ultima mirada: si una decision cambio filas o pendientes desde el principio, lo que se armo ya no es lo que la persona vio.
    if alm.huella_revision(db, perfil, tid, paquete=paquete) != huella_revision:
        return _error(409, "total_distinto", total=len([f for f in alm.filas_de(db, tid) if f["estado"] in ESTADOS_QUE_ENTRAN]))
    r = escribir(db, pid, perfil.documento, armado["documento"], expected_rev=rev_esperada)
    if not isinstance(r, dict) or not r.get("ok"):
        razon = (r or {}).get("reason") if isinstance(r, dict) else None
        status = (r or {}).get("status") if isinstance(r, dict) else None
        if razon == "conflict":
            return _error(409, perfil.razon_cambio)
        if razon == "aprobado":
            return _error(409, perfil.razon_aprobado)
        if razon == "firmas_sin_dato":
            return _error(503, "firmas_sin_dato")
        return _error(status if isinstance(status, int) and 400 <= status < 600 else 500, "error_escritura")
    for accion_, texto_ in asientos:
        auditar(db, usuario, accion_, pid, texto_)
    registro_pendiente = False
    if rfu.tabla_disponible():
        try:
            rfu.registrar(db, pid, perfil.documento, int(r["rev"]), paquete)
        except Exception as e:      # el documento ya esta escrito: se informa y se audita en vez de callarlo
            registro_pendiente = True
            print(f"[REDACTOR] no se pudo registrar las fuentes del documento ({type(e).__name__})")
            auditar(db, usuario, f"{perfil.agente}_fuentes_pendiente", pid,
                    f"Trabajo {tid}: {perfil.tipo} guardado (rev {r['rev']}) pero no se pudo asentar el registro de fuentes usadas.")
    ids = armado["ids"]
    try:
        alm.marcar_guardado(db, tid, rev=int(r["rev"]), ids=ids)
    except Exception as e:
        print(f"[REDACTOR] el documento se escribio pero no se pudo marcar el trabajo ({type(e).__name__})")
    asignados = sorted(ids.values())
    muestra = ", ".join(asignados[:MAX_IDS_AUDITORIA]) + (f" y {len(asignados) - MAX_IDS_AUDITORIA} más" if len(asignados) > MAX_IDS_AUDITORIA else "")
    fuera = sum(1 for f in filas if f["estado"] == "fuera_alcance")
    auditar(db, usuario, f"{perfil.agente}_guardar", pid,
            f"Trabajo {tid}: {perfil.tipo} guardado como borrador (rev {r['rev']}, {'creado' if r.get('created') else 'actualizado'}), "
            f"{len(filas)} requisito(s), {fuera} fuera de alcance. Ids: {muestra}.")
    salida = {"ok": True, "documento": {"code": r.get("code"), "rev": int(r["rev"]), "creado": bool(r.get("created"))},
              "agregados": len(filas), "ids": asignados, "fuera_de_alcance": fuera,
              "avisos": _avisos_cruzados(db, perfil, pid, leer_documento)
                        + (list(perfil.avisos_de_paquete(paquete)) if perfil.avisos_de_paquete is not None else [])}
    if registro_pendiente:
        salida["registro_fuentes_pendiente"] = True
    if aceptada:
        salida["autoverificacion_aceptada"], salida["total_autoverificacion_aceptada"] = aceptada, len(aceptada)
    if avisos:
        salida["avisos_previos"], salida["total_avisos_previos"] = avisos, len(avisos)
    return salida


def _avisos_cruzados(db, perfil, pid, leer_documento) -> list:
    """Codigos cerrados que el perfil saca de mirar el documento recien guardado junto a sus vecinos (p. ej. un VP anterior al HLRA).
    Nunca frena ni rompe el guardado: ante cualquier problema, sin avisos."""
    if perfil.avisos_cruzados is None:
        return []
    try:
        meta = revs.revisiones_de(db, pid, (perfil.documento,) + tuple(perfil.documentos_vecinos), leer_documento)
        return [c for c in perfil.avisos_cruzados(meta) if isinstance(c, str)]
    except Exception:
        return []


def _ahora():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc)
