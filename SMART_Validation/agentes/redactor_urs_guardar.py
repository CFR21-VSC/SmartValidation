"""Redactor de URS: guardado del documento como borrador. Fachada de redactor_base_guardar con el perfil de URS (misma firma de siempre).

`meta_de` (la portada de un URS nuevo, desde HLRA/VP y la ficha) es propio del URS y queda aca."""
import re

from . import codigo_documento, redactor_base_guardar as bg, redactor_perfil_urs
from .redactor_base_guardar import (ESTADOS_QUE_ENTRAN, MAX_BLOQUEOS, MAX_IDS_AUDITORIA, RAZONES, _bloqueos_seguros,  # noqa: F401
                                    _cerrojo_de, _clave_bloqueo, _error)

_MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre")
_CLAVES_PAQUETE = ("code", "systemName", "systemVersion", "systemSubtitle", "client", "qmsLabel", "year")


def _token_valido(valor, maximo=80) -> bool:
    return isinstance(valor, str) and 0 < len(valor) <= maximo and re.fullmatch(r"[A-Za-z0-9._\- ]+", valor) is not None


def meta_de(documentos: dict, project_id: str, usuario: str, datos_proyecto, ahora) -> dict:
    """Portada de un URS nuevo, desde lo que el proyecto ya tiene (HLRA primero, despues VP) y la ficha del proyecto. Nada del
    modelo: el codigo sale de la ficha, del codigo del HLRA/VP (HLRA-X -> URS-X), del paquete o del id legible del proyecto
    (codigo_documento: el id interno no se imprime)."""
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
    del_paquete = pkg.get("code") if isinstance(pkg.get("code"), str) and re.fullmatch(r"[A-Za-z0-9._\-]{1,70}", pkg["code"]) else ""
    if del_paquete.upper().startswith("URS-"):
        del_paquete = del_paquete[4:]
    suf = codigo_documento.sufijo(datos.get("codigo_sistema"), m.group(1) if m else "", del_paquete, project_id)
    codigo_documento.fijar_en_paquete(pkg, suf)
    codigo = codigo_documento.codigo("URS", suf)
    owner = seccion.get("processOwner") if isinstance(seccion.get("processOwner"), str) else ""
    return {"codigo": codigo[:80], "version": "1.0", "fecha": f"{_MESES[ahora.month - 1]} {ahora.year}", "autor": usuario,
            "proceso_owner": owner, "package": pkg}


def guardar(db, project_id: str, trabajo_id: str, usuario: str, ip: str, *, confirmo_total, leer_documentos, leer_fuentes, leer_urs,
            calcular_pack, analizar, diferencias, escribir, auditar, datos_proyecto=None, ahora=None) -> dict:
    """Igual que siempre: leer_urs(db, pid) -> None | {"rev", "contenido"} | {"ambiguo": True}."""
    return bg.guardar(db, redactor_perfil_urs.PERFIL, project_id, trabajo_id, usuario, ip, confirmo_total=confirmo_total,
                      leer_documentos=leer_documentos, leer_fuentes=leer_fuentes, leer_documento=lambda d, p, tipo, con=False: leer_urs(d, p),
                      calcular_pack=calcular_pack, analizar=analizar, diferencias=diferencias, escribir=escribir, auditar=auditar,
                      datos_proyecto=datos_proyecto, ahora=ahora, meta_de=meta_de)


def _ahora():
    return bg._ahora()
