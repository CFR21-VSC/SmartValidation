"""Contrato estable del mapa de proceso para los agentes que redactan documentos, y exportaciones (JSON/CSV).

Funcion pura. Version del formato en FORMATO_CONTRATO: se cambia el numero si cambia algo incompatible. Solo salen los
pasos confirmados por una persona; lo «propuesto por el agente» sin confirmar va aparte, nunca dentro de `pasos`.
"""
import csv
import io

from . import mapeador_modelo as mm

FORMATO_CONTRATO = "mapa-proceso/1"
FORMATO_PROYECTO = "mapa-proceso/2"
_TIPO_ORIGEN = {"persona": "la persona", "ficha": "ficha del sistema", "manual": "manual", "propuesto": "propuesto por el agente",
                "pendiente": "pendiente"}


def _origen(f) -> dict | None:
    o = f.get("o")
    if not o:
        return None
    return {"tipo": o["t"], "turno": o.get("turno"), "fuente": o.get("fuente"), "pagina": o.get("pagina"),
            "confirmado_por": o.get("confirmado_por")}


def _orden(mapa) -> list:
    """Pasos en orden de recorrido: desde el inicio (primero en anchura), despues los que no se alcanzan en su orden."""
    por_id = {p["id"]: p for p in mapa["pasos"]}
    sig = {}
    for d, h, _ in mm.aristas(mapa):
        sig.setdefault(d, []).append(h)
    visto, cola, orden = set(), ([mapa["inicio"]] if mapa["inicio"] in por_id else []), []
    while cola:
        x = cola.pop(0)
        if x in visto:
            continue
        visto.add(x)
        orden.append(x)
        cola += sig.get(x, [])
    return orden + [p["id"] for p in mapa["pasos"] if p["id"] not in visto]


def para_agentes(mapa, rev, funciones_conocidas=None) -> dict:
    """Estructura estable del mapa para otros agentes. `funciones_conocidas`: lista opcional de {id, nombre, pagina}
    levantadas por Reedi; sin ella (None) `funciones_sin_paso` es null."""
    orden = _orden(mapa)
    por_id = {p["id"]: p for p in mapa["pasos"]}
    conf = {i for i in orden if por_id[i]["estado"] == "confirmado"}
    siguientes = {}
    publicables = mm.aristas_publicables(mapa)
    for d, h, et in publicables:
        if d in conf and h in conf:
            siguientes.setdefault(d, []).append(h)
    pasos, sin_conf, proponer = [], [], []
    confirmadores, ultima = set(), None
    for n, pid in enumerate(orden, 1):
        p = por_id[pid]
        if pid not in conf:
            sin_conf.append(pid)
            continue
        propios = set(mm.campos_propuestos(p, mapa))
        for c in propios:
            proponer.append({"paso": pid, "campo": c})
        ok = lambda f, nombre: None if nombre in propios else f["v"]   # noqa: E731 (un propuesto sin confirmar no sale)
        d = p["decision"]
        pasos.append({
            "id": pid, "orden": n, "proceso": ok(p["proceso"], "proceso"), "quien": ok(p["quien"], "quien"),
            "donde": ok(p["donde"], "donde"), "fuera_sistema": bool(p["donde"].get("fuera")),
            "dato": ok(p["dato"], "dato"), "dato_accion": p["dato"].get("accion"),
            "origen": {c: _origen(p[c]) for c in mm.CAMPOS},
            "decision": None if not d or "decision" in propios else {
                "pregunta": d["pregunta"]["v"],
                "salidas": [{"etiqueta": s["etiqueta"], "destino": s["destino"]} for s in d["salidas"]]},
            "siguientes": siguientes.get(pid, []), "es_inicio": mapa["inicio"] == pid, "es_fin": bool(p["fin"]),
            "confirmado_por": p["confirmado_por"], "confirmado_en": p["confirmado_en"],
            "funciones": [f["id"] for f in p["funciones"] if f"funcion:{f['id']}" not in propios]})
        confirmadores.add(p["confirmado_por"])
        if p["confirmado_en"] is not None and (ultima is None or p["confirmado_en"] > ultima):
            ultima = p["confirmado_en"]
    con_funcion = {f for p in pasos for f in p["funciones"]}
    sin_funcion = [p["id"] for p in pasos if not p["funciones"]]
    sin_paso = None
    if funciones_conocidas is not None:
        sin_paso = [{"id": f["id"], "nombre": f.get("nombre"), "pagina": f.get("pagina")}
                    for f in funciones_conocidas if f["id"] not in con_funcion]
    return {
        "formato": FORMATO_CONTRATO, "rev": rev, "estado_mapa": mapa["estado"],
        "generado_de": {"confirmado_por": sorted(x for x in confirmadores if x), "ultima_confirmacion": ultima},
        "pasos": pasos,
        "conexiones": [{"desde": d, "hasta": h, "etiqueta": et} for d, h, et in publicables if d in conf and h in conf],
        "propuestos_sin_confirmar": proponer, "pasos_sin_confirmar": sin_conf,
        "huecos_pendientes": [{"tipo": x["tipo"], "paso": x["paso"], "campo": x["campo"], "bloqueante": x["bloqueante"]}
                              for x in mm.huecos(mapa)],
        "cobertura_manual": {"pasos_sin_funcion": sin_funcion, "funciones_sin_paso": sin_paso},
        # aditivo: pasos retirados (id, motivo, revision base, huella). Nunca su texto; quien no la conoce, la ignora.
        "retirados": [{"id": r["id"], "motivo": r["motivo"], "rev_base": r["rev_base"], "huella": r["huella"],
                       "reemplazado_por": list(r["reemplazado_por"])} for r in (mapa.get("retirados") or [])]}


def _celda(v) -> str:
    """Una celda de CSV nunca empieza con =, +, - o @ (se leeria como formula en una planilla)."""
    t = "" if v is None else str(v).replace("\r", " ").replace("\n", " ")
    return "'" + t if t[:1] in ("=", "+", "-", "@", "\t") else t


def csv_cinco_columnas(mapa) -> str:
    """Tabla de 5 columnas (proceso, quien, donde, dato, decision) con id, origen y estado, de TODOS los pasos del mapa."""
    sal = io.StringIO()
    w = csv.writer(sal, lineterminator="\r\n")
    w.writerow(["Paso", "Proceso", "Quién", "Dónde", "Dato", "Decisión", "Siguientes", "Origen (proceso/quién/dónde/dato)", "Estado"])
    sig = {}
    for d, h, et in mm.aristas(mapa):
        sig.setdefault(d, []).append(h if not et else f"{et}: {h}")
    for pid in _orden(mapa):
        p = mm.buscar(mapa, pid)
        dec = p["decision"]
        texto_dec = "" if not dec else dec["pregunta"]["v"] + " → " + "; ".join(
            f"{s['etiqueta']}: {s['destino'] or 'sin destino'}" for s in dec["salidas"])
        dato = (p["dato"]["v"] or "") + (f" ({p['dato']['accion']})" if p["dato"].get("accion") and p["dato"]["v"] else "")
        donde = (p["donde"]["v"] or "") + (" [fuera del sistema]" if p["donde"].get("fuera") and p["donde"]["v"] else "")
        orig = " / ".join(_TIPO_ORIGEN.get((p[c].get("o") or {}).get("t"), "vacío") for c in mm.CAMPOS)
        w.writerow([_celda(x) for x in (pid, p["proceso"]["v"], p["quien"]["v"], donde, dato, texto_dec,
                                        ", ".join(sig.get(pid, [])) + (" (fin)" if p["fin"] else ""), orig,
                                        "confirmado" if p["estado"] == "confirmado" else "borrador")])
    return sal.getvalue()


def csv_contrato(contrato) -> str:
    """El contrato en CSV plano (un paso por fila) para quien no consume JSON."""
    sal = io.StringIO()
    w = csv.writer(sal, lineterminator="\r\n")
    w.writerow(["formato", "rev", "paso", "orden", "proceso", "quien", "donde", "fuera_sistema", "dato", "dato_accion",
                "decision", "siguientes", "funciones", "confirmado_por", "confirmado_en"])
    for p in contrato["pasos"]:
        dec = p["decision"]
        texto = "" if not dec else dec["pregunta"] + " → " + "; ".join(f"{s['etiqueta']}: {s['destino']}" for s in dec["salidas"])
        w.writerow([_celda(x) for x in (contrato["formato"], contrato["rev"], p["id"], p["orden"], p["proceso"], p["quien"],
                                        p["donde"], p["fuera_sistema"], p["dato"], p["dato_accion"], texto,
                                        " ".join(p["siguientes"]), " ".join(p["funciones"]), p["confirmado_por"],
                                        p["confirmado_en"])])
    return sal.getvalue()


def para_proyecto(procesos, mapas, asignaciones, funciones, areas=None, ilegibles=()) -> dict:
    """Contrato del proyecto (`mapa-proceso/2`): el `/1` de cada proceso activo, sin cambios, mas lo que falta cubrir. Funcion pura.
    `procesos`: filas de la lista ({codigo, nombre, orden, estado, area, nombre_provisorio}); `mapas`: {codigo: {rev, mapa}}
    (la vigente); `asignaciones`: filas de mapeador_asignaciones.listar; `funciones`: las en uso en Reedi ([{id, nombre, pagina}]) o
    None si no se pudieron leer; `areas`: {codigo: {nombre}}. Un proceso fuera de alcance o archivado no entra en `procesos` (se
    lista aparte por codigo). `ilegibles`: codigos cuyo mapa guardado no se pudo leer; el llamador los saca de `procesos` y aca se
    informan en `procesos_ilegibles` (el resto del contrato se arma igual: nada se omite en silencio)."""
    from . import mapeador_procesos as mp          # import tardio: mapeador_procesos importa modulos que dependen de este
    en_uso = {f["id"]: f for f in (funciones or ())}
    activos = [p for p in procesos if p["estado"] in ("activo", "propuesto")]
    cod_activos = {p["codigo"] for p in procesos if p["estado"] == "activo"}
    vivas = {}
    for x in asignaciones:
        if x["quitada_en"] is None:
            vivas.setdefault(x["proceso"], []).append(x["funcion_id"])
    salida, sin_mapa = [], []
    for p in sorted(activos, key=lambda x: (x["orden"], int(x["codigo"][2:]))):
        m = mapas.get(p["codigo"])
        mapa, rev = (m["mapa"], m["rev"]) if m else (mm.mapa_vacio(), 0)
        estado = mp.estado_mapa(m["mapa"] if m else None, mm.huecos(mapa))
        ids = sorted(vivas.get(p["codigo"], ()))
        propias = [en_uso[i] for i in ids if i in en_uso]
        area = (areas or {}).get(p.get("area"))
        salida.append({"codigo": p["codigo"], "nombre": p["nombre"], "orden": p["orden"], "estado_mapa": estado, "rev": rev,
                       "nombre_provisorio": bool(p.get("nombre_provisorio")), "funciones": ids,
                       "area": {"codigo": p["area"], "nombre": area["nombre"]} if area else None,
                       "contrato": para_agentes(mapa, rev, propias)})
        if p["estado"] == "activo" and estado != "cerrado":
            sin_mapa.append(p["codigo"])
    con_proceso = {i for c in cod_activos for i in vivas.get(c, ())}
    return {"formato": FORMATO_PROYECTO, "procesos": salida,
            "funciones_sin_proceso": [{"id": f["id"], "nombre": f.get("nombre"), "pagina": f.get("pagina")}
                                      for f in sorted(en_uso.values(), key=lambda x: x["id"]) if f["id"] not in con_proceso] if cod_activos else [],
            "procesos_sin_mapa_confirmado": sin_mapa,
            "procesos_ilegibles": sorted(ilegibles, key=lambda c: int(c[2:])),
            "procesos_archivados": sorted((p["codigo"] for p in procesos if p["estado"] == "archivado"), key=lambda c: int(c[2:])),
            "procesos_fuera_de_alcance": sorted((p["codigo"] for p in procesos if p["estado"] == "fuera_alcance"), key=lambda c: int(c[2:]))}


def csv_proyecto(contrato) -> str:
    """El contrato del proyecto en CSV plano: un paso confirmado por fila, con el proceso al que pertenece."""
    sal = io.StringIO()
    w = csv.writer(sal, lineterminator="\r\n")
    w.writerow(["formato", "proceso_codigo", "proceso_nombre", "rev", "paso", "orden", "proceso", "quien", "donde", "fuera_sistema", "dato",
                "dato_accion", "decision", "siguientes", "funciones", "confirmado_por", "confirmado_en"])
    for pr in contrato["procesos"]:
        c = pr["contrato"]
        for p in c["pasos"]:
            dec = p["decision"]
            texto = "" if not dec else dec["pregunta"] + " → " + "; ".join(f"{s['etiqueta']}: {s['destino']}" for s in dec["salidas"])
            w.writerow([_celda(x) for x in (contrato["formato"], pr["codigo"], pr["nombre"], c["rev"], p["id"], p["orden"], p["proceso"], p["quien"],
                                            p["donde"], p["fuera_sistema"], p["dato"], p["dato_accion"], texto, " ".join(p["siguientes"]),
                                            " ".join(p["funciones"]), p["confirmado_por"], p["confirmado_en"])])
    if contrato.get("procesos_ilegibles"):
        w.writerow([_celda("# No se pudo leer el mapa de: " + ", ".join(contrato["procesos_ilegibles"]) + ". Este contrato no lo incluye.")])
    return sal.getvalue()
