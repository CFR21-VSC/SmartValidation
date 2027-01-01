"""IRA: estado y guardado del documento armado por codigo. Sin modelo, sin trabajo en cola y sin perfil registrado.

Funcion con las dependencias del servidor inyectadas (no importa server.py). El cliente no manda el documento: manda la huella de las
fuentes que vio, la revision del IRA que vio y sus decisiones. Dentro del cerrojo del proyecto: documento actual (aprobado = no se toca;
borrador = solo con confirmacion), faltantes de la ficha, huella, armado, autoverificacion, freno del motor y escritura por la unica via
(`_doc_write`) como borrador con la revision esperada. El proyecto cerrado y el documento firmado los frena la ruta y otra vez la escritura.

Nunca devuelve ni audita texto libre (nombres de componentes, motivos): solo codigos, ids COMP, conteos, versiones y huellas. El motivo del
«guardar igual» queda solo dentro del documento, junto al hallazgo.
"""
from types import SimpleNamespace

from . import codigo_documento, redactor_base_autoverificar as av, redactor_base_bloqueo as bq, redactor_base_guardar as gu
from . import redactor_ira_autoverificar as iav, redactor_ira_documento as di, redactor_ira_fuentes as fi, redactor_urs_fuentes as fu

TIPO = "IRA"
MOTIVO_MAX = 300
_PERFIL = SimpleNamespace(autoverificacion=iav.DECLARACION, verificacion=None)
_CATEGORIAS = ("software", "infraestructura", "seguridad")


def conteos(paquete: dict) -> dict:
    comps = paquete["componentes"]
    return {"componentes": len(comps), **{k: sum(1 for c in comps if c["categoria"] == k) for k in _CATEGORIAS}}


def elemento_estado(S, db, pid, consentimiento: bool, cierre, firmas: dict) -> dict:
    """El IRA en GET .../redactor/estado, con la forma de los demas mas `por_codigo`."""
    bloqueo = cierre or bq.del_documento(S, db, pid, TIPO)
    el = {"tipo": TIPO, "por_codigo": True, "habilitado": True, "aplica": True, "listo": False, "faltantes": [], "avisos": [],
          "detalle": {}, "trabajo": None, "documento": None, "desactualizado": [], "consentimiento": {"vigente": consentimiento},
          "bloqueo": bloqueo, "arriba": {}, "avisos_cruzados": []}
    if bloqueo is None:
        res = fi.reunir(db, pid, S._docs_for_engine(db, pid))
        el["listo"], el["faltantes"] = bool(res["ok"]), res["faltantes"]
    row, err = S._doc_resolve(db, pid, TIPO, None)
    if err:
        el["documento"] = {"rev": None, "estado": "ambiguo"}
    elif row is not None:
        f = (firmas["documentos"].get(TIPO) or {}).get("estado") if firmas.get("disponible") else None
        el["documento"] = {"rev": int(row["rev"]), "estado": row["status"],
                           "firma": f if f in ("no_enviado", "en_revision", "en_aprobacion", "aprobado") else None}
    return el


def _componentes_con_el_texto(paquete: dict) -> dict:
    """{codigo de hallazgo generico: [codigos COMP cuyo texto libre lo dispara]}, para que la persona sepa que corregir en la ficha."""
    g = av.generico()

    def codigos(celdas):
        tabla = {"tipo": "tabla", "titulo": "X", "columnas": ["A", "B"], "filas": [celdas]}
        return {h["codigo"] for h in g.verificar_documento({"secciones": [tabla]})}

    def celdas(nombre, version, ubicacion):
        return [nombre, f"Versión: {version or di.GUION} · Ubicación: {ubicacion or di.GUION} ·"]

    base = codigos(celdas("Componente", "", ""))
    out = {}
    for c in paquete["componentes"]:
        for codigo in codigos(celdas(c["nombre"], c.get("version"), c.get("ubicacion"))) - base:
            out.setdefault(codigo, []).append(c["codigo"])
    return out


def _publicos(hallazgos: list, paquete: dict) -> list:
    por_codigo = _componentes_con_el_texto(paquete)
    propios = {c["codigo"] for c in paquete["componentes"]}
    out = []
    for h in hallazgos[:av.MAX_HALLAZGOS]:
        donde = gu._seguro_donde(h["donde"])
        comps = [donde] if donde in propios else [] if h["codigo"] in iav.CODIGOS else por_codigo.get(h["codigo"], [])
        out.append({"codigo": h["codigo"], "donde": donde, "componentes": comps})
    return out


def _salteable(hallazgos: list, documento: dict, paquete: dict) -> bool:
    """Los hallazgos de cuentas propias (y una verificacion que fallo) no se guardan igual. Si la lista se recorto, las comprobaciones
    propias se vuelven a correr aparte: ninguna queda escondida detras de los hallazgos genericos."""
    if not isinstance(documento.get("secciones"), list):
        return False
    codigos = {h["codigo"] for h in hallazgos}
    if codigos & set(iav.CODIGOS_SIN_GUARDAR_IGUAL):
        return False
    if av.RECORTADOS in codigos:
        ctx = {"doc": documento, "paquete": paquete}
        return not any(fn(ctx) for fn in iav.DECLARACION.calculos + iav.DECLARACION.completitud)
    return True


def _conteo_codigos(hallazgos: list) -> str:
    cuenta = {}
    for h in hallazgos:
        cuenta[h["codigo"]] = cuenta.get(h["codigo"], 0) + 1
    return ", ".join(f"{c} x{n}" for c, n in sorted(cuenta.items()))


def guardar(db, pid: str, usuario: str, *, huella: str, rev_documento: int, confirmo_reemplazo: bool, aceptados: list, motivo: str,
            leer_documentos, leer_documento, datos_proyecto, calcular_pack, analizar, diferencias, escribir, auditar, ahora=None) -> dict:
    """ok: {"ok": True, "documento": {"code","rev","creado"}, "cambiado", "componentes": n, ...}; error: {"ok": False, "status",
    "reason", ...}. Los callables son los de redactor_base_guardar.guardar; auditar(accion, texto)."""
    with gu._cerrojo_de(pid):
        actual = leer_documento(db, pid, TIPO, True)
        if actual is not None and actual.get("ambiguo"):
            return gu._error(409, "documento_ambiguo")
        if actual is not None and actual["estado"] != "draft":
            return gu._error(409, "documento_aprobado")
        rev = 0 if actual is None else actual["rev"]
        if rev_documento != rev:
            return gu._error(409, "documento_cambio")
        if actual is not None and confirmo_reemplazo is not True:
            return gu._error(409, "falta_confirmar_reemplazo")
        documentos = leer_documentos(db, pid)
        res = fi.reunir(db, pid, documentos)
        if not res["ok"]:
            return gu._error(409, "faltan_datos", faltantes=res["faltantes"])
        paquete = res["paquete"]
        huella_actual = fu.huella_paquete(paquete)
        if huella != huella_actual:
            return gu._error(409, "fuentes_cambiaron")
        estado, pack = calcular_pack(pid, documentos, TIPO)
        if estado != 200 or not isinstance(pack, dict) or not isinstance(pack.get("idInventory"), dict):
            return gu._error(503, "motor_no_disponible")
        ahora = ahora or gu._ahora()
        meta = di.meta_de(documentos, pid, usuario, datos_proyecto(db, pid), ahora)
        codigo_documento.sin_guion_colgante(meta)
        try:
            documento = di.armar(paquete, base=None if actual is None else actual["contenido"], meta=meta)["documento"]
        except di.ErrorDocumento:
            return gu._error(422, "documento_invalido")
        hallazgos = av.verificar(_PERFIL, documento, paquete=paquete, inventario=pack["idInventory"], base=None,
                                 documentos={k: v for k, v in documentos.items() if k != TIPO})[0]
        vistos = {(h["codigo"], gu._seguro_donde(h["donde"])) for h in hallazgos}
        aceptada = []
        if hallazgos:
            salteable = _salteable(hallazgos, documento, paquete)
            if not (salteable and aceptados and vistos <= set(aceptados)):
                auditar("ira_autoverificacion", f"La autoverificacion rechazo el IRA armado ({len(hallazgos)} hallazgo(s): "
                                                f"{_conteo_codigos(hallazgos)}). No se guardo nada.")
                extra = {"nuevos": len(vistos - set(aceptados))} if aceptados else {}
                return gu._error(422, "autoverificacion", hallazgos=_publicos(hallazgos, paquete), total_hallazgos=len(hallazgos),
                                 salteable=salteable, **extra)
            if not motivo:
                return gu._error(400, "falta_motivo", campo="motivo")
            fecha = ahora.date().isoformat()
            aceptada = [{"codigo": c, "donde": d} for c, d in sorted(vistos)]
            documento = {**documento, av.CLAVE_ACEPTADOS: [{**a, "fecha": fecha, "motivo": motivo} for a in aceptada]}
        freno, avisos = gu.frenar_por_motor(pid, TIPO, documentos, documento, pack, calcular_pack, analizar, diferencias)
        if freno is not None:
            return freno
        r = escribir(db, pid, TIPO, documento, expected_rev=rev)
        if not isinstance(r, dict) or not r.get("ok"):
            return _rechazo_escritura(r if isinstance(r, dict) else {})
        cambiado = bool(r.get("changed", True))
        numeros = conteos(paquete)
        pendiente = False
        if cambiado:        # un pedido repetido que no cambio nada no asienta la misma decision dos veces
            if aceptada:
                pendiente = bool(auditar("ira_autoverificacion_aceptada", f"La persona decidio guardar el IRA igual, con {len(hallazgos)} "
                                         f"hallazgo(s) de autoverificacion ({_conteo_codigos(hallazgos)}), con motivo registrado."))
            pendiente = bool(auditar("ira_armar", (
                f"IRA guardado como borrador (rev {int(r['rev'])}, {'creado' if r.get('created') else 'actualizado'}): "
                f"{numeros['componentes']} componente(s) (software {numeros['software']}, infraestructura {numeros['infraestructura']}, "
                f"seguridad {numeros['seguridad']}). Catalogo {documento['reglas']['catalogo']}, verificacion {iav.VERSION_VERIFICACION}, "
                f"fuentes {huella_actual[:12]}, ficha rev {int(paquete['ficha_rev'])}."))) or pendiente
        salida = {"ok": True, "documento": {"code": r.get("code"), "rev": int(r["rev"]), "creado": bool(r.get("created"))},
                  "cambiado": cambiado, "componentes": numeros["componentes"]}
        if aceptada:
            salida["autoverificacion_aceptada"], salida["total_autoverificacion_aceptada"] = aceptada, len(aceptada)
        if avisos:
            salida["avisos_previos"], salida["total_avisos_previos"] = avisos, len(avisos)
        if pendiente:
            salida["auditoria_pendiente"] = True
        return salida


def _rechazo_escritura(r: dict) -> dict:
    razon, estado = r.get("reason"), r.get("status")
    if razon in ("conflict", "code_taken", "multi_disabled", "ambiguous", "not_found"):
        return gu._error(409, "documento_cambio")
    if razon == "aprobado":
        return gu._error(409, "documento_aprobado")
    if razon == "firmas_sin_dato":
        return gu._error(503, "firmas_sin_dato")
    if razon in bq.ESTADO_HTTP:
        return gu._error(bq.ESTADO_HTTP[razon], razon)
    return gu._error(estado if isinstance(estado, int) and 400 <= estado < 600 else 500, "error_escritura")

