"""Contrato estable del mapa de proceso para los agentes que redactan documentos, y exportaciones (JSON/CSV).

Funcion pura. Version del formato en FORMATO_CONTRATO: se cambia el numero si cambia algo incompatible. Solo salen los
pasos confirmados por una persona; lo «propuesto por el agente» sin confirmar va aparte, nunca dentro de `pasos`.
"""
import csv
import io

from . import mapeador_modelo as mm

FORMATO_CONTRATO = "mapa-proceso/1"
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
