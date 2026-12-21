"""Revisiones de los documentos de arriba (los que un redactor lee) para avisar o frenar el guardado cuando cambian.

La lectura sale de la tabla `documents` (rev y estado reales), no del resumen que el motor de analisis arma: el motor puede omitir o
resumir. Solo numeros, estados y tipos: nunca texto del documento."""


def revisiones_de(db, pid, tipos: tuple, leer_documento) -> dict:
    """{tipo: {"rev","estado","actualizado_en"} | None | {"ambiguo": True}} con leer_documento(db, pid, tipo)."""
    return {t: leer_documento(db, pid, t) for t in tipos}


def a_guardar(revs: dict) -> dict:
    """{tipo: rev|None} para trabajos.revisiones_json (un documento ambiguo queda en None)."""
    salida = {}
    for tipo, v in revs.items():
        salida[tipo] = v["rev"] if isinstance(v, dict) and not v.get("ambiguo") and isinstance(v.get("rev"), int) else None
    return salida


def desactualizados(leidas: dict, actuales: dict) -> list:
    """Los tipos de `leidas` (lo guardado al crear el trabajo, {tipo: rev|None}) cuya revision actual difiere. Aparecer o desaparecer
    cuenta; un documento ambiguo falla cerrado (cuenta como cambiado, con rev_actual None)."""
    out = []
    for tipo, antes in leidas.items():
        v = actuales.get(tipo)
        ambiguo = isinstance(v, dict) and bool(v.get("ambiguo"))
        ahora = None if (v is None or ambiguo) else v.get("rev")
        if ambiguo or ahora != antes:
            out.append({"documento": tipo, "rev_leida": antes, "rev_actual": ahora})
    return out
