"""Impacto de quitar pasos del mapa: cuantos items de documentos GUARDADOS citan esos pasos en su columna «Fuente».

Es informacion previa a la decision: nunca bloquea ni calla. Lee solo documentos del mismo proyecto, con SQL parametrizado, y de
lo leido solo devuelve ids de item validados (nunca texto del documento)."""
import json
import re

from . import mapeador_refs as refs, redactor_frs_urs as urs_mod, redactor_fuentes_procesos as rfp

TIPOS_QUE_CITAN = ("URS",)         # lista cerrada; E4/E5 suman los demas
_RE_CITA = refs.RE_CITA_MAPA
_RE_ITEM = re.compile(r"^URS(?:-NF)?-\d{3,4}$", re.ASCII)


def citas_de_pasos(db, project_id, proceso, ids_pasos, firmado=None) -> dict:
    """{"por_paso": {paso: [items]}, "items": n, "documentos": [{"tipo","firmado"}], "sin_lectura": [tipos]}. Una cita sin proceso es
    del PR1 (criterio permanente del diseño). `firmado`: callable opcional tipo -> True/False/None (None = no se pudo saber)."""
    pasos = list(dict.fromkeys(ids_pasos))
    por_paso = {p: [] for p in pasos}
    items, documentos, sin_lectura = set(), [], []
    implicito = rfp.proceso_unico(db, project_id) or "PR1"        # la cita sin prefijo es del unico proceso activo (PR1 si no hay lista)
    for tipo in TIPOS_QUE_CITAN:
        fila = db.execute("SELECT json_data FROM documents WHERE project_id = ? AND UPPER(doc_type) = ?", (project_id, tipo)).fetchone()
        if fila is None:
            continue
        try:
            doc = json.loads(fila["json_data"])
            if not isinstance(doc, dict) or not isinstance(doc.get("secciones"), list):
                raise ValueError("documento ilegible")
            leido = urs_mod.urs_de_documento(doc)
        except Exception:
            sin_lectura.append(tipo)
            continue
        cita_alguno = False
        for r in leido["requisitos"]:
            if not _RE_ITEM.fullmatch(r["id"]):
                continue
            citados = {pid for pr, pid in _RE_CITA.findall(r["fuente"]) if (pr or implicito) == proceso}
            for p in pasos:
                if p in citados and r["id"] not in por_paso[p]:
                    por_paso[p].append(r["id"])
                    items.add(r["id"])
                    cita_alguno = True
        if cita_alguno:
            documentos.append({"tipo": tipo, "firmado": firmado(tipo) if callable(firmado) else None})
    return {"por_paso": por_paso, "items": len(items), "documentos": documentos, "sin_lectura": sin_lectura}
