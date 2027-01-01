"""IRA: lectura de las fuentes. La ficha guardada manda (componentes y respaldo.restauracion_probada); del proyecto salen el nombre del
sistema y la categoria GAMP vigente, como en los demas redactores; de los documentos guardados, solo las referencias. Sin modelo."""
import copy

from . import codigo_documento, nombres_documentos, proyecto, redactor_hlra_fuentes as fh, redactor_ira_faltantes as fal
from . import redactor_urs_fuentes as fu

_DOCUMENTOS = ("HLRA", "VP", "URS", "RA")
_LARGOS = {"nombre": 120, "version": 80, "ubicacion": 200}


def _referencia(tipo: str, doc: dict) -> list:
    d = doc.get("document") if isinstance(doc.get("document"), dict) else {}
    codigo, version = fu._texto(d.get("code"), 80), fu._texto(d.get("version"), 20)
    return [f"{codigo} v{version}" if codigo and version else codigo or tipo, nombres_documentos.es(tipo)]


def _componente(comp: dict) -> dict:
    out = {c: comp.get(c) for c in ("codigo",) + fal.COLUMNAS_NECESARIAS}
    out.update({c: fu._texto(comp.get(c), maximo) for c, maximo in _LARGOS.items()})
    return out


def reunir(db, project_id: str, documentos_motor: dict) -> dict:
    """{"ok", "faltantes", "avisos", "paquete"}. `documentos_motor` es {TIPO: contrato} (lo arma el llamador)."""
    from ficha import almacen      # import local: ficha importa de agentes (evita ciclo al cargar)
    actual = almacen.leer_actual(db, project_id)
    datos = copy.deepcopy(actual["datos"]) if actual and isinstance(actual["datos"], dict) else {}
    nombre = fh.nombre_sistema(fh._datos_proyecto(db, project_id), datos)
    gamp = fu._gamp(proyecto.categoria_vigente(db, project_id))
    # el nombre y la categoria que valen son los del proyecto: la puerta de faltantes mira esos, no lo que diga la ficha
    areas = datos["areas"] = datos.get("areas") if isinstance(datos.get("areas"), dict) else {}
    ident = areas["identificacion"] = areas.get("identificacion") if isinstance(areas.get("identificacion"), dict) else {}
    ident["nombre_sistema"], ident["categoria_gamp"] = {"valor": nombre}, {"valor": gamp}
    faltantes = fal.faltantes(datos)
    if faltantes:
        return {"ok": False, "faltantes": faltantes, "avisos": [], "paquete": None}
    docs = documentos_motor if isinstance(documentos_motor, dict) else {}
    presentes = [t for t in _DOCUMENTOS if isinstance(docs.get(t), dict)]
    codigo_sistema = fh._ficha_valor(datos, "identificacion", "codigo_sistema")
    sistema = {"nombre": fu._texto(nombre, 200), "version": fh._ficha_valor(datos, "identificacion", "version_sistema"),
               "cliente": fh._datos_proyecto(db, project_id).get("cliente", ""), "codigo_sistema": codigo_sistema,
               "codigo": codigo_documento.codigo("IRA", codigo_documento.sufijo(codigo_sistema, project_id)),
               "dueno_proceso": fh._ficha_valor(datos, "responsables", "dueno_proceso")}
    paquete = {"sistema": sistema, "gamp": gamp, "restauracion": datos["areas"]["respaldo"]["restauracion_probada"]["valor"],
               "ficha_rev": actual["rev"], "componentes": [_componente(c) for c in fal.componentes_de(datos)], "documentos": presentes,
               "referencias": [_referencia(t, docs[t]) for t in presentes if t != "VP"]}
    return {"ok": True, "faltantes": [], "avisos": [], "paquete": paquete}
