"""Redactor del RA: contrato con el modelo, mensaje y verificacion de lo que devuelve (una llamada por tanda).

El modelo propone riesgos funcionales (modo de falla y efecto, S/P/D con fundamento, control existente solo si una fuente lo describe,
mitigacion propuesta aparte) y exclusiones de URS sin riesgo con su motivo. Este modulo los verifica contra el URS guardado y las fuentes
y descarta lo que no pasa, contando por motivo. Calcular niveles, residuales y armar el documento es del codigo, no del modelo. Los datos
de las fuentes van al modelo saneados y delimitados como dato, nunca como instruccion. Ningun mensaje, motivo ni error copia texto de las
fuentes ni del modelo. Reutiliza (sin editarlas) las funciones de verificacion del URS y del FRS.
"""
import copy
import json
import math
import os
import re
from types import SimpleNamespace

from . import lector_descripcion as ld, lector_lecturas, redactor_base_modelo as bm, redactor_frs_modelo as fm, redactor_frs_tandas as frs_ta, redactor_frs_urs as fu_urs, versiones
from . import config, redactor_ra_coherencia as coh, redactor_ra_consolidar as cons, redactor_afirmaciones as af, redactor_ra_control as ctl, redactor_ra_infra as infra, redactor_ra_residual as res, redactor_ra_tandas as tr, redactor_ra_textos as tx, redactor_urs_modelo as um

AGENTE, TIPO = "redactor_ra", "RA"
VERSION_INSTRUCCIONES, VERSION_VERIFICACION = "R-RA-INS-0.2", "R-RA-VER-0.9"
CLASES = ("riesgo", "exclusion")
TIPOS_ORIGEN, TIPOS_CITA = ctl.TIPOS_ORIGEN, ctl.TIPOS_CITA
URS_MAX, ORIGENES_MAX = 3, 3
CITAS_MAX, CITAS_FILA_MAX = ctl.CITAS_MAX, ctl.CITAS_FILA_MAX
LARGO_PELIGRO, LARGO_CONTROL, LARGO_MITIGACION, LARGO_MOTIVO, LARGO_FUNDAMENTO = (30, 300), (0, 300), (0, 300), (20, 300), (20, 300)
RESPALDOS = ("control", "mitigacion", "ninguno")
MOTIVOS_DESCARTE = ("forma", "largo", "urs_inexistente", "urs_fuera_de_alcance", "urs_fuera_de_tanda", "demasiados_urs", "ref_inexistente",
                    "ref_fuera_de_tanda", "escala_fuera_de_rango", "residual_mayor", "gap_inexistente", "fc_inexistente", "contiene_id",
                    "norma_citada", "cifra_sin_origen", "juicio_de_aptitud", "duplicado",
                    "exclusion_indebida", "peligro_sin_cita", "infraestructura_al_ira", "riesgo_sobre_alcance",
                    # ajustes visibles: el riesgo se conserva pero se tira algo del modelo (se cuentan para que no pasen en silencio)
                    "control_sin_origen_descartado", "origenes_sin_control_descartados",
                    # solo al editar el control: la fuente que cita no lo dice
                    "control_sin_fuente", "termino_sin_fuente",
                    # al editar el control, o como ajuste visible de lo que propuso el modelo: una lista de roles no es un control
                    "control_sin_accion",
                    # aviso, no un descarte: items que citan los requisitos de la tanda y no entraron bajo el tope
                    "item_citado_sin_lugar",
                    # aviso: una regla del FRS cuyo URS ningun requisito funcional ni de interfaz traza
                    "regla_sin_frs_donde_colgar")
CAMPOS_EDITABLES = ("control", "mitigacion")

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prompts")
_RUTA_PROMPT, _RUTA_PROMPT_Q = os.path.join(_DIR, "redactor_ra.sistema.txt"), os.path.join(_DIR, "redactor_ra.calificado.txt")
_DELIMITADOR = re.compile(r"<\s*/?\s*(frs|regla|gap|urs_relacionado|solo_fuentes|riesgo|exclusion|control|mitigacion|repesca)\b", re.IGNORECASE)
_CLAVES_RIESGO = frozenset(("urs", "peligro", "control", "origenes", "mitigacion", "S", "P", "D", "Pres", "Dres", "respaldo_residual",
                            "fundamento", "gap", "fc", "origen_peligro", "contradiccion"))
_CLAVES_EXCLUSION = frozenset(("urs", "motivo"))
_CLAVES_ORIGEN = frozenset(("tipo", "ref"))
_FUSIONADO = {"clase": "_fusionado"}      # marca que deja `vincular` para que `repetidos` cuente lo unido a la fila de otra tanda
_CLAVES_CAMPOS_RIESGO = frozenset(("urs", "control", "mitigacion", "S_propuesta", "P_propuesta", "D_propuesta", "Pres_propuesta", "Dres_propuesta",
                                   "respaldo_residual", "fundamento", "gap", "fc"))
_CLAVES_OPCIONALES = frozenset(("recorte", "origen_peligro", "contradiccion", "consolidacion", "redactado", "coherencia", "fundamento_previo", "lectura", "control_considerado"))        # un RA guardado antes no las trae
_CLAVES_CAMPOS_EXCLUSION = frozenset(("urs", "marcador"))
_RE_ID_HLRA = re.compile(r"\b(?:FC|GAP)-\d{1,4}\b|\bPA-\d{3}\b", re.IGNORECASE)   # ids de funciones, brechas y puntos abiertos en un texto
# Explicacion generica (nunca el texto descartado) de por que se descarto lo anterior: viaja en el mensaje de una repesca.
EXPLICACION_DE_MOTIVO = {
    "forma": "la respuesta no tenía la forma pedida (todas las claves, sin saltos de línea)",
    "largo": "un texto quedó fuera del largo permitido",
    "urs_inexistente": "citaba un requisito que no existe",
    "urs_fuera_de_alcance": "citaba un requisito fuera de alcance",
    "urs_fuera_de_tanda": "citaba un requisito que no está en el mensaje",
    "demasiados_urs": "citaba más de 3 requisitos",
    "ref_inexistente": "citaba un origen que no existe",
    "ref_fuera_de_tanda": "citaba un origen que no está en el mensaje",
    "escala_fuera_de_rango": "S, P, D, Pres o Dres estaban fuera de su rango",
    "residual_mayor": "Pres o Dres superaban a P o D",
    "gap_inexistente": "el gap no es un id de un gap del mensaje",
    "fc_inexistente": "el fc no es un ref de una función del mensaje",
    "contiene_id": "un texto escribía identificadores",
    "norma_citada": "un texto citaba una norma o un documento regulatorio",
    "cifra_sin_origen": "un texto traía un número o una cantidad que los datos no dan (en el control solo valen los de las fuentes citadas)",
    "juicio_de_aptitud": "un texto opinaba sobre el sistema o su cumplimiento, o hacía una recomendación",
    "duplicado": "repetía un riesgo ya propuesto",
    "exclusion_indebida": "la exclusión no se sostiene: el requisito necesita al menos un riesgo (no es de copia de seguridad ni de infraestructura, o es de roles y permisos)",
    "infraestructura_al_ira": "la falla era solo de infraestructura y eso se evalúa en el IRA: proponé la falla de la función del sistema, si la hay",
    "riesgo_sobre_alcance": "el riesgo colgaba solo de un requisito que delimita el alcance o el entorno y nada más lo sostenía",
    "control_sin_origen_descartado": "el control no citaba ninguna fuente",
    "origenes_sin_control_descartados": "citaba orígenes sin describir un control",
    "control_sin_fuente": "la fuente citada no dice lo que afirmaba el control",
    "termino_sin_fuente": "el control traía un término que la fuente citada no trae",
    "control_sin_accion": "el control solo enumeraba roles o permisos, sin decir qué impide, exige, registra o detecta el sistema",
    "peligro_sin_cita": "el peligro no citaba en origen_peligro ninguna fuente del mensaje",
    "item_citado_sin_lugar": "un ítem citado por un requisito de la tanda no entró en el pedido por el tope de tamaño",
    "regla_sin_frs_donde_colgar": "una regla de un requisito de la tanda no tiene un requisito funcional bajo el cual mostrarla",
}
# La repesca dirigida no viene de un descarte: la pide la lectura del documento entero.
TEXTO_DIRIGIDA = ("La lectura del documento entero señaló que este requisito es una función del sistema con fallas propias: necesita un riesgo "
                  "propio y no admite exclusión.")
TEXTO_BLOQUEO = ("El requisito es crítico y manda que el sistema impida o limite algo, y ningún riesgo trata el caso en que esa restricción no "
                 "actúa: proponé el riesgo de que el sistema deje pasar lo que el requisito manda impedir, y su efecto.")
_ESCALAS = {"S": (1, 5), "P": (1, 3), "D": (1, 3), "Pres": (1, 3), "Dres": (1, 3)}


def texto_sistema() -> str:
    with open(_RUTA_PROMPT, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def texto_sistema_calificado() -> str:
    """Lo que se suma a las instrucciones cuando el proyecto tiene varios procesos."""
    with open(_RUTA_PROMPT_Q, encoding="utf-8") as f:
        return f.read().rstrip("\n")


def huella_instrucciones() -> str:
    return versiones.huella_texto(texto_sistema() + res.texto_sistema() + cons.texto_sistema() + coh.texto_sistema())


_ARCHIVOS_DEL_RA = ("redactor_ra_tandas.py", "redactor_ra_calculo.py", "redactor_ra_control.py", "redactor_ra_pisos.py", "redactor_ra_pisos.json", "redactor_ra_prioridad.py", "redactor_ra_prioridad.json", "redactor_ra_infra.py", "redactor_ra_infra.json", "redactor_ra_cobertura.py", "redactor_ra_cobertura.json", "redactor_ra_rehacer.py", "redactor_ra_textos.py",
                    "redactor_ra_documento.py", "redactor_ra_autoverificar.py", "redactor_ra_residual.py", "redactor_ra_consolidar.py", "redactor_ra_coherencia.py", "redactor_ra_fuentes.py", "redactor_ra_citas.py", "redactor_perfil_ra.py", "redactor_afirmaciones.py")


def _codigo_del_ra() -> str:
    aqui = os.path.dirname(os.path.abspath(__file__))
    partes = []
    for nombre in _ARCHIVOS_DEL_RA:
        with open(os.path.join(aqui, nombre), encoding="utf-8") as f:
            partes.append(f.read())
    return "\n".join(partes)


def huella_verificacion() -> str:
    """Cubre el esquema, los parametros, el apartado calificado y todo el codigo que decide lo que se redacta o se verifica: este archivo,
    tandas, calculo, control respaldado, pisos (codigo y tabla), documento, autoverificacion, fuentes, el perfil (rangos de S/P/D/Pres/Dres y
    exigencia de mitigacion) y las reglas compartidas de afirmaciones."""
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        parametros = json.dumps([LARGO_PELIGRO, LARGO_CONTROL, LARGO_MITIGACION, LARGO_MOTIVO, LARGO_FUNDAMENTO, URS_MAX, ORIGENES_MAX,
                                 um.SIMILITUD_DUPLICADO])
        return versiones.huella_texto(json.dumps(esquema_salida(), sort_keys=True) + parametros + texto_sistema_calificado() + f.read() + _codigo_del_ra())


def versiones_vigentes() -> dict:
    return {"instrucciones": versiones.pieza(VERSION_INSTRUCCIONES, huella_instrucciones()),
            "verificacion": versiones.pieza(VERSION_VERIFICACION, huella_verificacion())}


def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}


def esquema_salida() -> dict:
    """Sin uniones (ningun tipo anulable ni anyOf) y con cada objeto repetido definido una sola vez en `$defs` y referenciado (el proveedor
    real rechazo por «gramatica demasiado grande» un esquema con el objeto de origen repetido en linea). Todas las claves son obligatorias;
    las que no corresponden van como cadena vacia."""
    cad, ent = {"type": "string"}, {"type": "integer"}
    origen = _obj({"tipo": {"type": "string", "enum": list(TIPOS_ORIGEN)}, "ref": cad})
    cita = _obj({"tipo": {"type": "string", "enum": list(TIPOS_CITA)}, "ref": cad})
    riesgo = _obj({"urs": {"type": "array", "items": cad}, "peligro": cad, "control": cad,
                   "origenes": {"type": "array", "items": {"$ref": "#/$defs/origen"}}, "mitigacion": cad,
                   "S": ent, "P": ent, "D": ent, "Pres": ent, "Dres": ent,
                   "respaldo_residual": {"type": "string", "enum": list(RESPALDOS)}, "fundamento": cad, "gap": cad, "fc": cad,
                   "origen_peligro": {"type": "array", "items": {"$ref": "#/$defs/cita"}}, "contradiccion": {"type": "boolean"}})
    exclusion = _obj({"urs": {"type": "array", "items": cad}, "motivo": cad})
    return {"type": "object", "properties": {"riesgos": {"type": "array", "items": {"$ref": "#/$defs/riesgo"}},
                                             "exclusiones": {"type": "array", "items": {"$ref": "#/$defs/exclusion"}}},
            "required": ["exclusiones", "riesgos"], "additionalProperties": False,
            "$defs": {"origen": origen, "cita": cita, "riesgo": riesgo, "exclusion": exclusion}}


# ── Mensaje ──────────────────────────────────────────────────────────────

def _san(t) -> str:
    """Una linea sin caracteres de formato ni de control y con los delimitadores del mensaje (los del FRS y los propios) neutralizados."""
    plano = fm._san(t)
    return _DELIMITADOR.sub(lambda m: "‹" + m.group(0)[1:], plano)


def _attr(t) -> str:
    return re.sub(r'["<>&]', "", _san(t))


_SOLO_FUENTES = ("Esta tanda trae fuentes, pasos o brechas que no entraron en la de ningún requisito: proponé solo los riesgos que salgan de ellos, "
                 "cada uno asociado al requisito relacionado más cercano. No registres exclusiones ni propongas riesgos que salgan solo de un requisito.")


def mensaje_usuario(tanda: dict, paquete: dict) -> str:
    """El mensaje de una tanda. No lleva S/P/D ni niveles de nadie (ni del HLRA ni de documentos previos)."""
    ctx = tr.contexto_de_tanda(tanda, paquete)
    s = paquete["sistema"]
    partes = [f'<tanda id="{_attr(tanda["id"])}" clase="{_attr(tanda["clase"])}" grupo="{_attr(tanda["grupo"])}">',
              "<sistema>\n" + "\n".join(f"{k}: {_san(s.get(k))}" for k in ("nombre", "version", "cliente", "proveedor") if s.get(k)) + "\n</sistema>",
              f"<gamp>{_san(paquete['gamp'])}</gamp>"]
    a_procedimiento = set(paquete.get("urs_procedimiento") or [])
    a_confirmar = set((paquete.get("frs") or {}).get("logica_a_confirmar") or [])
    for r in tr.urs_de_tanda(tanda, paquete):
        destino = ' destino="procedimiento"' if r["id"] in a_procedimiento else ""
        logica = ' logica="a_confirmar"' if r["id"] in a_confirmar else ""
        partes.append(f'<urs id="{_attr(r["id"])}"{destino}{logica}>{_san(r["texto"])}</urs>')
        if r.get("fuente"):
            partes.append(f'<fuente_urs id="{_attr(r["id"])}">{_san(r["fuente"])}</fuente_urs>')
    frs = {r["id"]: r for r in (paquete.get("frs") or {}).get("requisitos") or []}
    reglas, _sin_lugar = tr.reglas_por_frs(paquete, set(tanda.get("items") or []))
    for fid in ctx["frs"]:
        r = frs[fid]
        dentro = "".join(f'\n<regla nombre="{_attr(x["rotulo"])}">{_san(x["texto"])}; entradas: {_san(x["entradas"])}; '
                         f'resultado: {_san(x["resultado"])}</regla>' for x in reglas.get(fid) or [])
        partes.append(f'<frs id="{_attr(fid)}" urs="{_attr(" ".join(r.get("urs") or []))}">{_san(r.get("texto"))}{dentro}</frs>')
    por_ref = {i["ref"]: (d, i) for d in paquete.get("documentos") or [] for i in d["items"]}
    for d in paquete.get("documentos") or []:
        refs = [r for r in ctx["items"] if r in por_ref and por_ref[r][0] is d]
        if not refs:
            continue
        partes.append(f'<fuente codigo="{_attr(d["codigo"])}" sigla="{_attr(d["sigla"])}">')
        for r in refs:
            i = por_ref[r][1]
            cuerpo = [_san(i["nombre"]), _san(i["detalle"])]
            cuerpo += [f'<cita pagina="{um._pag(c.get("pagina"))}">{_san(c["cita"])}</cita>' for c in i["citas"]]
            partes.append(f'<item ref="{_attr(r)}" tipo="{_attr(i["tipo"])}" seccion="{_attr(i["seccion"])}" '
                          f'pagina="{um._pag(i.get("pagina"))}">\n' + "\n".join(cuerpo) + "\n</item>")
        partes.append("</fuente>")
    pasos = {p["id"]: p for p in (paquete.get("mapa") or {}).get("pasos") or []}
    for pid in ctx["pasos"]:
        p = pasos[pid]
        con_proceso = f' proceso="{_attr(p["proceso_codigo"])}"' if paquete.get("calificado") and p.get("proceso_codigo") else ""
        partes.append(f'<paso id="{_attr(pid)}"{con_proceso}>' + "; ".join(f"{k}: {_san(p[k])}" for k in ("proceso", "quien", "donde", "dato") if p.get(k))
                      + "</paso>")
    ficha = paquete.get("ficha") or {}
    for i in ficha.get("interfaces") or []:
        if i["ref"] in ctx["interfaces"]:
            partes.append(f'<interfaz ref="{_attr(i["ref"])}">' + "; ".join(f"{k}: {_san(i[k])}" for k in ("nombre", "sentido", "datos", "situacion")
                                                                            if i.get(k)) + "</interfaz>")
    if ctx["roles"]:
        partes.append("<roles>" + "; ".join(_san(r.get("rol")) + (f" ({r['cantidad']})" if isinstance(r.get("cantidad"), int) else "")
                                            for r in ficha["roles_usuarios"] if r.get("rol")) + "</roles>")
    hlra = paquete.get("hlra") or {}
    funciones = {f["ref"]: f for f in hlra.get("funciones") or []}
    for ref in ctx["funciones"]:
        partes.append(f'<funcion ref="{_attr(ref)}">{_san(funciones[ref].get("funcion"))}</funcion>')
    titulos = {g["id"]: g for g in tr.brechas(paquete)}
    for gid in ctx["gaps"]:
        partes.append(f'<gap id="{_attr(gid)}">{_san(titulos[gid].get("titulo"))}</gap>')
    por_id = fu_urs.por_id(paquete["urs"])
    for u in ctx["relacionados"]:          # requisitos de otras tandas: un riesgo de esta los puede citar
        partes.append(f'<urs_relacionado id="{_attr(u)}">{_san(por_id[u]["texto"])}</urs_relacionado>')
    if tr.es_final(tanda):
        partes.append(f"<solo_fuentes>{_SOLO_FUENTES}</solo_fuentes>")
    partes += _bloques_de_repesca(tanda)
    partes.append("</tanda>")
    return "\n".join(partes)


def _bloques_de_repesca(tanda: dict) -> list:
    """Por que se vuelve a pedir cada requisito: codigo cerrado y explicacion fija. Solo las tandas de repesca informada."""
    motivos, cubiertos = tanda.get("motivos") or {}, tanda.get("cubiertos") or []
    out = []
    for u in tanda.get("items") or [] if "ronda" in tanda else []:
        cods = [c for c in motivos.get(u) or [] if c in EXPLICACION_DE_MOTIVO]
        texto = (" ".join(f"Se descartó ({c}): {EXPLICACION_DE_MOTIVO[c]}." for c in cods)
                 or "El pedido anterior no dejó ni riesgo ni exclusión para este requisito.")
        cifras = (tanda.get("cifras") or {}).get(u)
        if cifras and "cifra_sin_origen" in cods:
            texto += " No repitas: " + ", ".join(f'«{_attr(c["cifra"])}» en {_attr(c["campo"])}' for c in cifras) + "."
        if tanda.get("dirigida"):
            texto = TEXTO_BLOQUEO if "bloqueo_sin_riesgo" in (motivos.get(u) or []) else TEXTO_DIRIGIDA
        partes_si = "si" if u in cubiertos else "no"
        out.append(f'<repesca urs="{_attr(u)}" ya_tiene_otro_riesgo="{partes_si}">{texto}</repesca>')
    return out


def estimar(paquete: dict, tandas: list, modelo=None, saldo_usd=None) -> dict:
    base = bm.estimar_generico(SimpleNamespace(agente=AGENTE, mensaje_usuario=mensaje_usuario), paquete, tandas, modelo)
    # la segunda lectura de los residuales: cuantas filas van a bajar no se sabe de antemano; se estima y se reserva lugar en el maximo
    c = lector_lecturas.costos(res.AGENTE, modelo or config.modelo_de(AGENTE), config.RA_RESIDUAL_CARACTERES)
    lotes = math.ceil(len(tandas) * config.RA_RESIDUAL_FILAS_POR_TANDA / config.RA_RESIDUAL_LOTE)
    # y la consolidacion del final (una llamada)
    f = lector_lecturas.costos(cons.AGENTE, modelo or config.modelo_de(AGENTE), config.RA_CONSOLIDAR_CARACTERES)
    # y la lectura de coherencia, fila por fila en lotes, antes de dejar el trabajo listo
    h = lector_lecturas.costos(coh.AGENTE, modelo or config.modelo_de(AGENTE), config.RA_COHERENCIA_CARACTERES)
    partes = math.ceil(len(tandas) * config.RA_COHERENCIA_FILAS_POR_TANDA / config.RA_COHERENCIA_LOTE)
    estimado = round(base["estimado_usd"] + lotes * c["estimado_usd"] + f["estimado_usd"] + partes * h["estimado_usd"], 4)
    rehacer = base["techo_usd"] / max(1, len(tandas)) * config.RA_REHACER_TANDAS + c["techo_usd"] * config.RA_REHACER_LOTES
    techo = bm.redondear_arriba(base["techo_usd"] + lotes * c["techo_usd"] + f["techo_usd"] + rehacer + partes * h["techo_usd"])
    return {**base, "estimado_usd": estimado, "techo_usd": techo, "maximo_usd": techo if saldo_usd is None else round(min(techo, saldo_usd), 4)}


# ── Verificacion ─────────────────────────────────────────────────────────

def _plano(t) -> str:
    return " ".join(str(t).split())


def _es_entero(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _forma_origenes(o, maximo=ORIGENES_MAX, tipos=TIPOS_ORIGEN) -> bool:
    return (isinstance(o, list) and len(o) <= maximo
            and all(isinstance(x, dict) and set(x) == _CLAVES_ORIGEN and isinstance(x["tipo"], str) and x["tipo"] in tipos
                    and isinstance(x["ref"], str) and 0 < len(x["ref"]) <= 80 for x in o))


def _forma_urs(u) -> bool:
    return (isinstance(u, list) and len(u) >= 1 and len(u) <= 50 and all(isinstance(x, str) and 0 < len(x) <= 20 for x in u)
            and len(set(u)) == len(u))


def _forma_riesgo(r) -> bool:
    return (isinstance(r, dict) and set(r) == _CLAVES_RIESGO and _forma_urs(r["urs"]) and _forma_origenes(r["origenes"])
            and _forma_origenes(r["origen_peligro"], CITAS_MAX, TIPOS_CITA)
            and all(isinstance(r[k], str) and not ld._tiene_control(r[k]) for k in ("peligro", "control", "mitigacion", "fundamento", "gap", "fc"))
            and all(_es_entero(r[k]) for k in _ESCALAS) and isinstance(r["respaldo_residual"], str) and r["respaldo_residual"] in RESPALDOS
            and isinstance(r["contradiccion"], bool))


def _forma_exclusion(e) -> bool:
    return (isinstance(e, dict) and set(e) == _CLAVES_EXCLUSION and _forma_urs(e["urs"]) and isinstance(e["motivo"], str)
            and not ld._tiene_control(e["motivo"]))


def _dentro(t, rango) -> bool:
    return rango[0] <= len(_plano(t)) <= rango[1]


def _motivo_urs(ids: list, tanda: dict, paquete: dict):
    if len(ids) > URS_MAX:
        return "demasiados_urs"
    return fm._motivo_urs(ids, tanda, paquete)


def _motivo_ref(o: dict, ctx: dict, paquete: dict):
    if o["tipo"] != "frs":
        return fm._motivo_ref(o, ctx, paquete)
    if o["ref"] in ctx["frs"]:
        return None
    return "ref_fuera_de_tanda" if any(r["id"] == o["ref"] for r in (paquete.get("frs") or {}).get("requisitos") or []) else "ref_inexistente"


def _motivo_cita(o: dict, tanda: dict, ctx: dict, paquete: dict):
    """La cita del peligro tiene que estar en el mensaje de la tanda."""
    if o["tipo"] == "urs":
        if o["ref"] in (tanda.get("items") or []) or o["ref"] in ctx["relacionados"]:
            return None
        return "ref_fuera_de_tanda" if o["ref"] in fu_urs.por_id(paquete["urs"]) else "ref_inexistente"
    if o["tipo"] == "gap":
        if o["ref"] in ctx["gaps"]:
            return None
        return "ref_fuera_de_tanda" if any(g["id"] == o["ref"] for g in tr.brechas(paquete)) else "ref_inexistente"
    return _motivo_ref(o, ctx, paquete)


_texto_del_origen, _base, _fuente_norma = ctl.texto_del_origen, ctl.base, ctl.fuente_norma


def respaldo_del_mensaje(tanda, paquete: dict) -> str:
    """Los datos que el mensaje de la tanda mostro: respaldan las cifras de peligro, fundamento, mitigacion y motivo (nunca del control).
    La cantidad de usuarios de cada rol va con sus unidades posibles para respaldar un conteo."""
    if not isinstance(tanda, dict) or not (tanda.get("items") or tr.es_final(tanda)):
        return ""
    roles = []
    for r in (paquete.get("ficha") or {}).get("roles_usuarios") or []:
        rol, n = r.get("rol"), r.get("cantidad")
        if isinstance(rol, str) and isinstance(n, int) and not isinstance(n, bool):
            roles.append(f"{n} usuarios; {n} personas; {n} {rol}; {n} {rol}s; {n} {rol}es")
    visto = tx.contenido_del_mensaje(mensaje_usuario(tanda, paquete))
    if tr.contexto_de_tanda(tanda, paquete)["roles"]:
        visto += " " + "; ".join(roles)
    return visto


def _cifras_respaldadas(texto: str, base: str) -> bool:
    """La cuenta de siempre; si no alcanza, se vuelve a mirar sin las expresiones que no son cifras."""
    return fm._cifras_ok(texto, base) or tx.cifras_respaldadas(texto, base)


def _motivo_textos(textos: list, urs_ids: list, origenes: list, paquete: dict, control: str = "", mostrado: str = ""):
    """contiene_id, norma_citada, juicio_de_aptitud y cifra_sin_origen de los textos libres de un item. `control` se mira solo contra lo
    que citan los origenes; `textos` tambien contra lo que mostro el mensaje de la tanda."""
    textos = [_plano(t) for t in textos if t and t.strip()]
    control = _plano(control)
    todos = textos + ([control] if control else [])
    fuente = _fuente_norma(urs_ids, origenes, paquete)
    for t in todos:
        if um._RE_ID.search(t) or um._RE_GAP.search(t) or fm._RE_ID_PROPIO.search(t) or _RE_ID_HLRA.search(t):
            return "contiene_id"
        if um.norma_sin_fuente(t, fuente):
            return "norma_citada"
    nombre = str((paquete.get("sistema") or {}).get("nombre") or "")
    if any(tx.juicio_sobre_el_sistema(t, nombre) for t in todos):
        return "juicio_de_aptitud"
    base = _base(urs_ids, origenes, paquete) + " " + ctl.texto_de_reglas(origenes, paquete)       # las reglas del FRS citado dan cifras
    if control and not fm._cifras_ok(control, base):
        return "cifra_sin_origen"
    return "cifra_sin_origen" if any(not _cifras_respaldadas(t, base + " " + mostrado) for t in textos) else None


def _cifras_causa(x: dict, clase: str, paquete: dict, mostrado: str) -> list:
    """[{"campo", "cifra"}] de lo que descarto un item por `cifra_sin_origen`: solo el campo y la cifra normalizada, nunca el texto."""
    origenes = x["origenes"] if clase == "riesgo" else []
    base = _base(x["urs"], origenes, paquete) + " " + ctl.texto_de_reglas(origenes, paquete)
    del_origen = um.figuras_de(base)
    salida = []
    for campo in ("peligro", "control", "mitigacion", "fundamento") if clase == "riesgo" else ("motivo",):
        t = _plano(x[campo])
        if campo == "control":       # el control se mira estricto, como en `_motivo_textos`
            figuras = [(n, u) for n, u in um.figuras_de(t) if not any(n == n2 and (u is None or u == u2) for n2, u2 in del_origen)]
        else:
            figuras = [] if _cifras_respaldadas(t, base + " " + mostrado) else tx.sin_respaldo(t, base + " " + mostrado)
        salida += [{"campo": campo, "cifra": c} for c in sorted({tx.nombre_de_cifra(f) for f in figuras})]
    return salida


def _motivo_riesgo(r, tanda: dict, paquete: dict, ctx: dict, mostrado: str = ""):
    if not _forma_riesgo(r):
        return "forma"
    if not (_dentro(r["peligro"], LARGO_PELIGRO) and _dentro(r["control"], LARGO_CONTROL) and _dentro(r["mitigacion"], LARGO_MITIGACION)
            and _dentro(r["fundamento"], LARGO_FUNDAMENTO)):
        return "largo"
    motivo = _motivo_urs(r["urs"], {**tanda, "items": list(tanda.get("items") or []) + ctx["relacionados"]}, paquete)
    if motivo:
        return motivo
    motivo = next((m for m in (_motivo_ref(o, ctx, paquete) for o in r["origenes"]) if m), None)
    if motivo:
        return motivo
    if not r["origen_peligro"]:
        return "peligro_sin_cita"
    motivo = next((m for m in (_motivo_cita(o, tanda, ctx, paquete) for o in r["origen_peligro"]) if m), None)
    if motivo:
        return motivo
    if any(not _ESCALAS[k][0] <= r[k] <= _ESCALAS[k][1] for k in _ESCALAS):
        return "escala_fuera_de_rango"
    if r["Pres"] > r["P"] or r["Dres"] > r["D"]:
        return "residual_mayor"
    if r["gap"] and r["gap"] not in {g["id"] for g in tr.brechas(paquete)}:
        return "gap_inexistente"
    if r["fc"] and r["fc"] not in {f.get("ref") for f in (paquete.get("hlra") or {}).get("funciones") or []}:
        return "fc_inexistente"
    return _motivo_textos([r["peligro"], r["mitigacion"], r["fundamento"]], r["urs"], r["origenes"], paquete, r["control"], mostrado)


def _motivo_exclusion(e, tanda: dict, paquete: dict, mostrado: str = ""):
    if not _forma_exclusion(e):
        return "forma"
    if not _dentro(e["motivo"], LARGO_MOTIVO):
        return "largo"
    motivo = _motivo_urs(e["urs"], tanda, paquete) or _motivo_textos([e["motivo"]], e["urs"], [], paquete, mostrado=mostrado)
    if motivo:
        return motivo
    por_id = fu_urs.por_id(paquete["urs"])
    return "exclusion_indebida" if any(ctl.exclusion_indebida(e["motivo"], por_id[u]["texto"], por_id[u].get("grupo")) for u in e["urs"]) else None


def _sin_repetir(citas: list) -> list:
    return [dict(c) for k, c in enumerate(citas) if c not in citas[:k]]


def _item_riesgo(r: dict, tanda: dict, tenia_control: bool = False, paquete: dict = None) -> dict:
    """El control sin origen no descarta el riesgo: pasa a mitigacion propuesta (si estaba vacia) y el respaldo del residual es la mitigacion.
    La propuesta sale con el residual que el control permite (lo mismo que despues se verifica); lo recortado queda en `campos["recorte"]`
    para que la persona lo vea. `tenia_control`: el modelo habia propuesto un control, aunque ya se le haya quitado."""
    control, mitigacion, respaldo, origenes = _plano(r["control"]), _plano(r["mitigacion"]), r["respaldo_residual"], [dict(o) for o in r["origenes"]]
    tenia_control = tenia_control or bool(control)
    if control and not origenes:
        mitigacion, control, respaldo = mitigacion or control, "", "mitigacion"
    if respaldo == "control" and not (control and origenes):
        respaldo = "mitigacion" if mitigacion else "ninguno"
    if respaldo == "mitigacion" and not mitigacion:
        respaldo = "ninguno"
    valores = {k: r[k] for k in ("P", "D", "Pres", "Dres")}
    indebido, motivo = {}, ""
    if control or tenia_control or not mitigacion:       # una baja que solo depende de la mitigacion la decide la persona al aceptarla
        requisitos = ctl.textos_de_urs(r["urs"], paquete) if paquete is not None else []
        indebido, motivo = ctl.recorte(_plano(r["peligro"]), control, valores, bool(control), False, requisitos)
    grupo = tanda["grupo"]
    if paquete is not None and not set(r["urs"]) & set(tanda.get("items") or []):      # el modulo es el del requisito que cita
        grupo = frs_ta._grupo(fu_urs.por_id(paquete["urs"])[r["urs"][0]])
    item = {"tanda": tanda["id"], "clase": "riesgo", "grupo": grupo, "texto": _plano(r["peligro"]), "origenes": origenes if control else [],
            "campos": {"urs": list(r["urs"]), "control": control, "mitigacion": mitigacion, "S_propuesta": r["S"], "P_propuesta": r["P"],
                       "D_propuesta": r["D"], "Pres_propuesta": indebido.get("Pres", r["Pres"]), "Dres_propuesta": indebido.get("Dres", r["Dres"]),
                       "respaldo_residual": respaldo, "fundamento": _plano(r["fundamento"]), "gap": r["gap"], "fc": r["fc"],
                       "origen_peligro": _sin_repetir(r["origen_peligro"]), "contradiccion": r["contradiccion"]}}
    if indebido:
        item["campos"]["recorte"] = {"motivo": motivo, **{k: r[k] for k in indebido}}
    return item


def _sin_respaldo(r: dict, paquete: dict) -> dict:
    """Un control cuyo origen existe pero no lo describe (dice que el sistema impide algo o trae una sigla o un dato que la fuente no tiene) se trata
    como un control sin origen: no baja el residual y pasa a mitigacion propuesta."""
    if not _plano(r["control"]) or not r["origenes"]:
        return r
    visto = {"origenes": r["origenes"], "campos": {"urs": r["urs"], "control": r["control"]}}
    motivo = ctl.motivo_control(visto, paquete)
    if motivo == "control_sin_accion":          # una lista de roles tampoco es una mitigacion: se quita entera
        return {**r, "control": "", "origenes": [], "respaldo_residual": "mitigacion" if _plano(r["mitigacion"]) else "ninguno"}
    return r if motivo is None else {**r, "origenes": []}


def _ajustes(r: dict) -> list:
    """Motivos de ajuste de un riesgo ya valido: lo que `_item_riesgo` tira del modelo sin descartar el riesgo."""
    control, mitigacion, origenes = _plano(r["control"]), _plano(r["mitigacion"]), r["origenes"]
    salida = []
    if control and not origenes and mitigacion:
        salida.append("control_sin_origen_descartado")        # el control sin fuente no pasa a la mitigacion porque ya habia una escrita
    if not control and origenes:
        salida.append("origenes_sin_control_descartados")     # origenes que no respaldan ningun control
    return salida


def _marcador(tanda_id, grupo, urs_id: str) -> dict:
    return {"tanda": tanda_id, "clase": "exclusion", "grupo": grupo, "texto": tr.TEXTO_MARCADOR, "origenes": [],
            "campos": {"urs": [urs_id], "marcador": True}}


def _fusionar(destino: dict, urs: list, gap: str = "") -> bool:
    """Suma a `destino` los URS de un duplicado si entran todos (hasta URS_MAX); si no entran no toca nada y devuelve False. La brecha del
    duplicado no se pierde si el que queda no tenia."""
    actuales = destino["campos"]["urs"]
    nuevos = [u for u in urs if u not in actuales]
    if len(actuales) + len(nuevos) > URS_MAX:
        return False
    actuales.extend(nuevos)
    if gap and not destino["campos"].get("gap"):
        destino["campos"]["gap"] = gap
    return True


def _item_exclusion(e: dict, tanda: dict) -> dict:
    return {"tanda": tanda["id"], "clase": "exclusion", "grupo": tanda["grupo"], "texto": _plano(e["motivo"]), "origenes": [],
            "campos": {"urs": list(e["urs"]), "marcador": False}}


def origenes_heredados(item: dict, paquete: dict) -> dict:
    """Las fuentes primarias que respaldan un riesgo a traves de los URS que cita (`campos["urs"]`), derivadas al leer: {"refs", "piezas",
    "documentos"} como las del FRS. Un fallo deja la salida vacia, nunca tira."""
    try:
        urs = (item.get("campos") or {}).get("urs") or []
        return fm.origenes_heredados({"origenes": item.get("origenes") or [], "campos": {"urs_origen": [u for u in urs if isinstance(u, str)]}}, paquete)
    except Exception:      # noqa: BLE001
        return {"refs": [], "piezas": [], "documentos": []}


def _huella_de_lo_redactado(r: dict) -> str:
    """La huella de la fila tal como la escribio el modelo, antes de que el servidor le cambie algo."""
    control = _plano(r["control"])
    campos = {**{k + "_propuesta": r[k] for k in _ESCALAS}, "control": control, "origen_peligro": _sin_repetir(r["origen_peligro"])}
    return ctl.huella_redaccion(campos, r["origenes"] if control else [])


def verificar(texto, tanda: dict, paquete: dict) -> dict:
    """{"forma_ok", "items", "documento": {}, "descartados": {motivo: n}, "urs_descartados": {URS de la tanda: [motivos]}}. Un item
    descartado cuenta un solo motivo (el primero que falla).
    `forma_ok` es False solo si la salida entera no se puede leer (dispara el reintento). En una tanda de repesca («R..»), cada URS de la
    tanda sin riesgo ni exclusion recibe un marcador que la persona debe escribir o descartar (en la repesca informada, `sin_marcadores`,
    los pone el trabajador al terminar la ultima ronda)."""
    vacio = {"forma_ok": False, "items": [], "documento": {}, "descartados": {}}
    try:
        crudo = json.loads(texto) if isinstance(texto, (str, bytes)) else texto
    except (ValueError, RecursionError):
        return vacio
    if (not isinstance(crudo, dict) or set(crudo) != {"riesgos", "exclusiones"} or not isinstance(crudo["riesgos"], list)
            or not isinstance(crudo["exclusiones"], list)):
        return vacio
    descartados: dict = {}
    urs_descartados: dict = {}
    urs_cifras: dict = {}
    en_tanda = set(tanda.get("items") or [])
    ctx = tr.contexto_de_tanda(tanda, paquete)
    mostrado = respaldo_del_mensaje(tanda, paquete)
    items, riesgos, al_ira, delimitados = [], [], [], []
    sin_lugar = len(tr.citados_sin_lugar(tanda, paquete, ctx["items"]))
    if sin_lugar:       # que no pase en silencio
        descartados["item_citado_sin_lugar"] = sin_lugar
    sin_frs = tr.reglas_por_frs(paquete, en_tanda)[1]
    if sin_frs:
        descartados["regla_sin_frs_donde_colgar"] = sin_frs
    pares = tr.pares_de_brechas(paquete)
    for clase, lista, motivo_de, armar in (("riesgo", crudo["riesgos"], lambda x: _motivo_riesgo(x, tanda, paquete, ctx, mostrado), _item_riesgo),
                                           ("exclusion", crudo["exclusiones"], lambda x: _motivo_exclusion(x, tanda, paquete, mostrado), _item_exclusion)):
        con_riesgo_propuesto = {u for r in riesgos for u in r["campos"]["urs"]}
        for x in lista:
            motivo = motivo_de(x)
            if motivo is not None:
                descartados[motivo] = descartados.get(motivo, 0) + 1
                citados = x.get("urs") if isinstance(x, dict) and (clase == "riesgo" or motivo == "exclusion_indebida") else None
                if motivo == "cifra_sin_origen" and isinstance(citados, list):
                    causa = _cifras_causa(x, clase, paquete, mostrado)
                    for u in [u for u in citados if isinstance(u, str) and u in en_tanda]:
                        urs_cifras[u] = urs_cifras.get(u, []) + [c for c in causa if c not in urs_cifras.get(u, [])]
                for u in citados if isinstance(citados, list) else []:
                    if (isinstance(u, str) and u in en_tanda and motivo not in urs_descartados.get(u, [])
                            and not (motivo == "exclusion_indebida" and u in con_riesgo_propuesto)):
                        urs_descartados.setdefault(u, []).append(motivo)         # solo ids de la tanda y codigos
                continue
            sin_accion = con_control = False
            original = x
            if clase == "riesgo" and not x["contradiccion"] and infra.solo_infraestructura(x["peligro"], paquete):
                descartados["infraestructura_al_ira"] = descartados.get("infraestructura_al_ira", 0) + 1
                al_ira.append({"urs": list(x["urs"]), "texto": _plano(x["peligro"])})
                continue
            if clase == "riesgo" and infra.sin_funcion(x, paquete):
                descartados["riesgo_sobre_alcance"] = descartados.get("riesgo_sobre_alcance", 0) + 1
                delimitados += x["urs"]          # no va al IRA: habla de otra funcion, no de infraestructura
                continue
            if clase == "riesgo":
                con_control = bool(_plano(x["control"]))
                x = _sin_respaldo(x, paquete)
                sin_accion = con_control and not _plano(x["control"])
            if clase == "exclusion" and con_riesgo_propuesto & set(x["urs"]):       # ya tiene riesgo: no se excluye ni se vuelve a pedir
                descartados["exclusion_indebida"] = descartados.get("exclusion_indebida", 0) + 1
                continue
            item = armar(x, tanda, con_control, paquete) if clase == "riesgo" else armar(x, tanda)
            if clase == "riesgo":
                item["campos"]["redactado"] = _huella_de_lo_redactado(original)
                if _unir(riesgos, item, pares) is not None:
                    descartados["duplicado"] = descartados.get("duplicado", 0) + 1       # sus URS pasan al riesgo que se queda
                    continue
                for aj in _ajustes(x) + (["control_sin_accion"] if sin_accion else []):
                    descartados[aj] = descartados.get(aj, 0) + 1
                riesgos.append(item)
            items.append(item)          # una exclusion nunca se descarta por repetida: dos requisitos distintos pueden tener el mismo motivo
    con_riesgo = {u for r in riesgos for u in r["campos"]["urs"]}
    for u in tanda.get("cubiertos") or []:          # se volvio a pedir el riesgo perdido y no llego: sigue pendiente
        if u not in con_riesgo and u not in urs_descartados:
            urs_descartados[u] = list((tanda.get("motivos") or {}).get(u) or [])
            if (tanda.get("cifras") or {}).get(u):
                urs_cifras[u] = list(tanda["cifras"][u])
    _huerfanos_de_infra(al_ira, tanda, paquete, con_riesgo, items, urs_descartados)
    _excluir_delimitados(delimitados, tanda, con_riesgo, items, urs_descartados)       # solo si la infraestructura no lo excluyo ya
    if str(tanda.get("id", "")).startswith("R") and not tanda.get("sin_marcadores"):
        cubiertos = tr.cubiertos([{"clase": i["clase"], "estado": "propuesto", "texto": i["texto"], "campos": i["campos"]} for i in items])
        items += [_marcador(tanda["id"], tanda["grupo"], u) for u in tanda.get("items") or [] if u not in cubiertos]
    return {"forma_ok": True, "items": items, "documento": {}, "descartados": descartados, "urs_descartados": urs_descartados, "urs_cifras": urs_cifras,
            "al_ira": al_ira}


def _excluir_delimitados(urs: list, tanda: dict, con_riesgo: set, items: list, urs_descartados: dict) -> None:
    """Un requisito de la tanda que se quedo sin nada porque su riesgo colgaba solo de un limite o del entorno: exclusion con motivo fijo."""
    excluidos = {u for i in items if i["clase"] == "exclusion" for u in i["campos"]["urs"]}
    for u in tanda.get("items") or []:
        if u in urs and u not in con_riesgo and u not in excluidos and u not in (tanda.get("cubiertos") or []):
            urs_descartados.pop(u, None)
            items.append(_item_exclusion({"urs": [u], "motivo": infra.MOTIVO_SOLO_DELIMITA}, tanda))


def _huerfanos_de_infra(al_ira: list, tanda: dict, paquete: dict, con_riesgo: set, items: list, urs_descartados: dict) -> None:
    """Un requisito de la tanda que se quedo sin nada porque su riesgo era de infraestructura: si el requisito tambien lo es, se excluye al
    IRA; si es funcional, esa exclusion no se sostiene y queda pendiente (se vuelve a pedir)."""
    excluidos = {u for i in items if i["clase"] == "exclusion" for u in i["campos"]["urs"]}
    citados = {u for a in al_ira for u in a["urs"]}
    por_id = fu_urs.por_id(paquete["urs"])
    for u in tanda.get("items") or []:
        if u not in citados or u in con_riesgo or u in excluidos or u in (tanda.get("cubiertos") or []):
            continue
        if ctl.exclusion_indebida(infra.MOTIVO_AL_IRA, por_id[u]["texto"], por_id[u].get("grupo")):
            motivos = urs_descartados.setdefault(u, [])
            if "infraestructura_al_ira" not in motivos:
                motivos.append("infraestructura_al_ira")
        else:
            urs_descartados.pop(u, None)
            items.append(_item_exclusion({"urs": [u], "motivo": infra.MOTIVO_AL_IRA}, tanda))


def _urs_del_item(item: dict) -> list:
    u = (item.get("campos") or {}).get("urs")
    return [x for x in u if isinstance(x, str)] if isinstance(u, list) else []


def verificar_texto_editado(texto, item: dict, tanda: dict, paquete: dict):
    """El motivo de descarte o None si el texto que edito la persona vale (peligro de un riesgo o motivo de una exclusion)."""
    if not isinstance(texto, str) or ld._tiene_control(texto):
        return "forma"
    if not _dentro(texto, LARGO_PELIGRO if item.get("clase") == "riesgo" else LARGO_MOTIVO):
        return "largo"
    return _motivo_textos([texto], _urs_del_item(item), item.get("origenes") or [], paquete, mostrado=respaldo_del_mensaje(tanda, paquete))


def verificar_campos_editados(campos, item: dict, tanda: dict, paquete: dict):
    """Motivo cerrado o None: lo que la persona corrige en el control o la mitigacion de un riesgo pasa por las mismas verificaciones."""
    if not isinstance(campos, dict) or not campos or not set(campos) <= set(CAMPOS_EDITABLES) or item.get("clase") != "riesgo":
        return "forma"
    if any(not isinstance(v, str) or ld._tiene_control(v) for v in campos.values()):
        return "forma"
    if any(not _dentro(v, LARGO_CONTROL if k == "control" else LARGO_MITIGACION) for k, v in campos.items()):
        return "largo"
    previo = item.get("confirmado") if isinstance(item.get("confirmado"), dict) else {}
    origenes = ctl.origenes_de({**item, "confirmado": {**previo, "campos": {**(previo.get("campos") or {}), **campos}}})
    if _plano(campos.get("control", "")) and not origenes:
        return "ref_inexistente"       # un control existente solo vale con la fuente que lo describe
    motivo = _motivo_textos([campos.get("mitigacion", "")], _urs_del_item(item), origenes, paquete, campos.get("control", ""),
                            respaldo_del_mensaje(tanda, paquete))
    if motivo or not _plano(campos.get("control", "")):
        return motivo
    conf = item.get("confirmado") if isinstance(item.get("confirmado"), dict) else {}
    editados = conf.get("campos") if isinstance(conf.get("campos"), dict) else {}
    return ctl.motivo_control({**item, "confirmado": {**conf, "campos": {**editados, **campos}}}, paquete)      # la fuente tiene que decirlo


_VALORES = ("S_propuesta", "P_propuesta", "D_propuesta", "Pres_propuesta", "Dres_propuesta")


def _brecha(item: dict, pares: dict):
    """El id de la brecha o punto abierto que el riesgo trata (la brecha y su punto son la misma), o None."""
    g = item["campos"].get("gap")
    return (pares.get(g, g) or None) if g else None


def _sumar_citas(destino: dict, item: dict) -> None:
    """Las citas de los dos: el control del que lo tiene, sus fuentes (hasta ORIGENES_MAX), las citas del peligro (hasta CITAS_FILA_MAX) y la
    marca de contradiccion."""
    if not destino["campos"].get("control") and item["campos"].get("control"):
        destino["campos"]["control"] = item["campos"]["control"]
        destino["campos"]["respaldo_residual"] = item["campos"].get("respaldo_residual", "ninguno")
    origenes = list(destino.get("origenes") or [])
    origenes += [o for o in item.get("origenes") or [] if o not in origenes]
    destino["origenes"] = origenes[:ORIGENES_MAX]
    citas = _sin_repetir(list(destino["campos"].get("origen_peligro") or []) + list(item["campos"].get("origen_peligro") or []))
    if citas:
        destino["campos"]["origen_peligro"] = citas[:CITAS_FILA_MAX]
    if item["campos"].get("contradiccion"):
        destino["campos"]["contradiccion"] = True


def _sumar_valores(destino: dict, item: dict) -> None:
    """La S, P, D y el residual mas altos de los dos (unir no baja nada)."""
    destino["campos"].update({k: max(destino["campos"][k], item["campos"][k]) for k in _VALORES})


def _unir_por_brecha(destino: dict, item: dict) -> list:
    """Una brecha, un riesgo: se fusiona siempre. Los URS se suman hasta URS_MAX; devuelve los que no entraron."""
    actuales = destino["campos"]["urs"]
    nuevos = [u for u in item["campos"]["urs"] if u not in actuales]
    actuales.extend(nuevos[:max(0, URS_MAX - len(actuales))])
    _sumar_valores(destino, item)
    _sumar_citas(destino, item)
    return nuevos[len([u for u in nuevos if u in actuales]):]


def _unir(riesgos: list, item: dict, pares: dict):
    """Fusiona `item` en el primer riesgo de `riesgos` sobre su misma brecha; sin brecha en alguno de los dos, en el primero de texto parecido
    que tenga lugar para sus URS (dos brechas distintas nunca). Devuelve los URS que no entraron, o None si no se fusiono."""
    brecha = _brecha(item, pares)
    if brecha:
        for r in riesgos:
            if _brecha(r, pares) == brecha:
                return _unir_por_brecha(r, item)
    for r in riesgos:
        if (not (brecha and _brecha(r, pares)) and um._parecido(item["texto"], r["texto"])
                and _fusionar(r, item["campos"]["urs"], item["campos"]["gap"])):
            _sumar_valores(r, item)
            _sumar_citas(r, item)
            return []
    return None


def vincular(vinculos: list, previas=()) -> tuple:
    """(items a conservar, [(id de fila, campos nuevos, origenes nuevos)], 0). Un riesgo sobre la brecha que ya trata una fila de otra tanda le
    suma sus URS (hasta URS_MAX), sus citas, las fuentes de su control y los valores mas altos. Cada fusionado deja una marca que `repetidos`
    cuenta como duplicado."""
    conservar, cambios = [], {}
    filas = [f for f in previas or [] if f.get("clase") == "riesgo" and f.get("estado") != "descartado"]
    for v in vinculos or []:
        item, pares = v["item"], v.get("pares") or {}
        for f in filas:
            campos, origenes = cambios.get(f["id"]) or (f["campos"], f.get("origenes") or [])
            destino = {**f, "campos": copy.deepcopy(campos), "origenes": copy.deepcopy(origenes)}
            if _brecha(item, pares) is None or _brecha(destino, pares) != _brecha(item, pares):
                continue
            _unir_por_brecha(destino, item)
            if destino["campos"] != f["campos"] or destino["origenes"] != (f.get("origenes") or []):
                cambios[f["id"]] = (destino["campos"], destino["origenes"])
            conservar.append(dict(_FUSIONADO))
            break
        else:
            conservar.append(item)
    return conservar, [(i, c, o) for i, (c, o) in cambios.items()], 0


def repetidos(items: list, previos, existentes, previas=(), pares=None) -> tuple:
    """Pasada global al unir tandas. Solo se comparan riesgos (las exclusiones nunca se descartan por repetidas: dos requisitos distintos
    pueden tener el mismo motivo; los marcadores tampoco). Un riesgo casi igual a otro de esta lista le suma sus URS (hasta URS_MAX) y se
    descarta; si sus URS no entran no se descarta. Contra un riesgo de otra tanda (`previas`: las filas ya guardadas, que aca no se pueden
    tocar) solo se descarta si sus URS ya los cubre ese riesgo; si cita otros, se conserva para que ningun URS quede sin riesgo. Contra los
    textos sueltos de `previos` (sin filas) se descarta. En una tanda de repesca, el URS que se quede sin riesgo ni exclusion recibe su
    marcador. Devuelve (aceptados, {"duplicado": n} o {})."""
    filas_previas = [f for f in previas or [] if isinstance(f, dict) and f.get("clase") == "riesgo" and f.get("estado") != "descartado"
                     and isinstance(f.get("texto"), str)]
    de_filas = {_plano(f["texto"]) for f in filas_previas}
    sueltos = [_plano(p) for p in previos or [] if isinstance(p, str) and _plano(p) not in de_filas]
    previos_con_urs = [(_plano(f["texto"]), set(_urs_del_item(f)), (f.get("campos") or {}).get("gap")) for f in filas_previas]
    aceptados, perdidos, n = [], [], 0
    for it in items:
        if it["clase"] == _FUSIONADO["clase"]:       # ya sumado a la fila de otra tanda por `vincular`
            n += 1
            continue
        if it["clase"] != "riesgo":
            aceptados.append(it)
            continue
        urs = set(_urs_del_item(it))
        gap = it["campos"].get("gap")
        if (any(um._parecido(it["texto"], t) for t in sueltos)
                or any(um._parecido(it["texto"], t) and urs <= u and not (gap and g and gap != g) for t, u, g in previos_con_urs)):
            n += 1
            perdidos.append(it)
            continue
        fuera = _unir([a for a in aceptados if a["clase"] == "riesgo"], it, pares or {})
        if fuera is not None:
            n += 1
            if fuera:       # la brecha ya tiene tres URS: lo que no entro se vuelve a pedir o queda con marcador
                perdidos.append({**it, "campos": {**it["campos"], "urs": fuera}})
            continue
        aceptados.append(it)
    filas = [{"clase": i["clase"], "estado": "propuesto", "texto": i["texto"], "campos": i["campos"]} for i in aceptados]
    cubiertos = tr.cubiertos(filas + [f for f in previas or [] if isinstance(f, dict)])
    for it in perdidos:
        if str(it.get("tanda", "")).startswith("R"):
            for u in it["campos"]["urs"]:
                if u not in cubiertos:
                    aceptados.append(_marcador(it["tanda"], it["grupo"], u))
                    cubiertos.add(u)
    return aceptados, ({"duplicado": n} if n else {})


def campos_ok(c) -> bool:
    """Forma exacta de `campos` de un item (la usa el perfil): de un riesgo o de una exclusion (con su marcador)."""
    if not isinstance(c, dict) or not _forma_urs(c.get("urs")) or len(c["urs"]) > URS_MAX or not all(fu_urs.RE_ID_URS.fullmatch(x) for x in c["urs"]):
        return False
    avisos = c.get("consolidacion", [])      # lo que anoto la consolidacion: codigos cerrados y, a lo sumo, la fuente y su cita
    if not isinstance(avisos, list) or not all(isinstance(a, dict) and a.get("c") in cons.AVISOS and set(a) <= {"c", "n", "m", "fuente", "cita", "origen", "leido"}
                                               for a in avisos):
        return False
    coherencia = c.get("coherencia", [])
    if (not isinstance(coherencia, list) or not all(isinstance(a, dict) and a.get("c") in ctl.AVISOS_COHERENCIA and set(a) <= {"c", "D", "Dres", "urs", "por"}
                                                    and a.get("por", "sin_sustento") in ("sin_sustento", "por_revision")
                                                    for a in coherencia)
            or not all(isinstance(c.get(k, ""), str) for k in ("redactado", "fundamento_previo"))):
        return False
    if not isinstance(c.get("lectura", {}), dict) or not all(isinstance(v, (str, bool)) for v in c.get("lectura", {}).values()):
        return False
    considerado = c.get("control_considerado", [])      # los controles que se miraron y no se cuentan
    if not isinstance(considerado, list) or not all(isinstance(e, dict) and set(e) == {"control", "origenes", "motivo"}
                                                    and isinstance(e["control"], str) and e["motivo"] in ("misma_funcion", "no_alcanza")
                                                    and _forma_origenes(e["origenes"], CITAS_FILA_MAX) for e in considerado):
        return False
    if set(c) - {"consolidacion"} == _CLAVES_CAMPOS_EXCLUSION:
        return isinstance(c["marcador"], bool)
    return (set(c) - _CLAVES_OPCIONALES == _CLAVES_CAMPOS_RIESGO and _forma_origenes(c.get("origen_peligro", []), CITAS_FILA_MAX, TIPOS_CITA)
            and isinstance(c.get("contradiccion", False), bool) and isinstance(c.get("recorte", {}), dict) and all(isinstance(c[k], str) for k in ("control", "mitigacion", "fundamento", "gap", "fc"))
            and all(_es_entero(c[k + "_propuesta"]) for k in _ESCALAS) and c["respaldo_residual"] in RESPALDOS)
