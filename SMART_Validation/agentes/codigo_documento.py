"""Codigo con el que se identifica el sistema en los documentos que arman los redactores (URS, FRS, RA, HLRA; el VP queda pendiente).

El identificador interno del proyecto (proj_..., UUID, __demo__) no se imprime nunca. El codigo sale, en orden, del codigo del sistema de
la ficha y despues de un codigo legible ya existente; sin ninguno, el documento lleva la sigla sola y el codigo de paquete queda vacio."""
import re

_RE_SANEAR = re.compile(r"[^A-Za-z0-9._\-]")
_RE_INTERNO = re.compile(r"proj_|^__|^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)
MAXIMO = 70


def sufijo(*candidatos) -> str:
    """El primer candidato utilizable, saneado y recortado; «» si ninguno (vacio o identificador interno)."""
    for c in candidatos:
        if not isinstance(c, str) or _RE_INTERNO.search(c.strip()):
            continue
        s = _RE_SANEAR.sub("-", c.strip())[:MAXIMO]
        if re.search(r"[A-Za-z0-9]", s):
            return s
    return ""


def codigo(sigla: str, suf: str) -> str:
    return f"{sigla}-{suf}" if suf else sigla


def sin_guion_colgante(meta: dict) -> None:
    """Una portada que deriva su codigo de la de otro documento (RA desde FRS) deja «RA-» cuando no hay sufijo: queda la sigla sola."""
    if isinstance(meta.get("codigo"), str):
        meta["codigo"] = meta["codigo"].rstrip("-")


def fijar_en_paquete(pkg: dict, suf: str) -> None:
    """El codigo de paquete es el mismo sufijo; sin uno, no se arrastra el que venia del documento de arriba."""
    if suf:
        pkg["code"] = suf
    else:
        pkg.pop("code", None)


def codigo_sistema_de_ficha(db, project_id: str) -> str:
    """`identificacion.codigo_sistema` de la ficha vigente; «» si no hay."""
    from ficha import almacen      # import local: ficha importa de agentes (evita ciclo al cargar)
    actual = almacen.leer_actual(db, project_id)
    datos = actual.get("datos") if actual else None
    areas = datos.get("areas") if isinstance(datos, dict) else None
    campo = ((areas or {}).get("identificacion") or {}).get("codigo_sistema")
    valor = campo.get("valor") if isinstance(campo, dict) else None
    return " ".join(valor.split())[:200] if isinstance(valor, str) else ""
