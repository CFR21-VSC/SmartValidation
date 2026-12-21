"""Huella de contenido de un paso del mapa: identifica QUE decia un paso sin guardar su texto.

La usan los pasos retirados (mapeador_modelo.retirar): quedan registrados por id, motivo, revision base y esta huella, y
nunca con el texto. No incluye estado, confirmacion ni origenes: reconfirmar un paso no cambia su huella."""
import hashlib
import json

from . import mapeador_modelo as mm


def huella_paso(paso: dict) -> str:
    d = paso.get("decision")
    decision = None
    if d:
        decision = {"pregunta": mm.norm((d.get("pregunta") or {}).get("v")),
                    "salidas": sorted([mm.norm(s.get("etiqueta")), s.get("destino")] for s in d.get("salidas", []))}
    base = {"proceso": mm.norm((paso.get("proceso") or {}).get("v")), "quien": mm.norm((paso.get("quien") or {}).get("v")),
            "donde": [mm.norm((paso.get("donde") or {}).get("v")), bool((paso.get("donde") or {}).get("fuera"))],
            "dato": [mm.norm((paso.get("dato") or {}).get("v")), (paso.get("dato") or {}).get("accion")],
            "decision": decision, "funciones": sorted(str(f.get("id")) for f in paso.get("funciones", []))}
    return hashlib.sha256(json.dumps(base, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
