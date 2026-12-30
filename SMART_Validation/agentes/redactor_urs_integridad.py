"""Los temas de integridad de datos que un URS tiene que tocar si el sistema usa registros electronicos o firma electronica.

Sin modelo, sin base ni red. Se compara como en `redactor_frs_raices` (sin tildes ni mayusculas, por palabra o raiz). Las listas son amplias
a proposito: si un requisito toca el tema aunque sea en parte, el tema cuenta como presente (es preferible no senalar que senalar de mas).

La declaracion se lee de `ficha["integridad"]`: {"registros_electronicos": "si"|"no"|"no_se", "firma_electronica": idem}. La ficha no tiene
un dato que diga con certeza que un sistema no es GxP, asi que todo sistema se trata como GxP: con los registros sin declarar (o «no se») se
asume que si y el hallazgo lo dice. La firma sin declarar no dispara su tema: solo queda el aviso.
"""
from .redactor_frs_raices import _compilar, normalizar

CODIGO = "integridad_de_datos_sin_requisito"
ASUMIDO = "integridad_de_datos_sin_requisito_asumido"      # los registros electronicos no estan declarados: se asume que si
AVISO = "integridad_de_datos_sin_declarar"
TEMA_FIRMA = "firma_electronica"

# (tema = el «donde» del hallazgo, raices)
TEMAS = (
    ("pista_de_auditoria", (
        r"pistas? de auditoria", r"audit trails?", r"rastros? de auditoria", r"registros? de auditoria",
        r"auditoria de (?:los )?(?:cambios|datos)", r"registros? de (?:los |las )?(?:cambios|modificaciones)",
        r"(?:historial|historico|bitacora|trazabilidad) (?:de|sobre) (?:(?:los|las|cada) )?(?:cambios?|modificacion(?:es)?|versiones)",
        r"quien(?:es)? (?:\w+ ){0,6}cuando",
        r"(?:cambios?|modificacion(?:es)?) (?:\w+ ){0,5}(?:registrad\w*|trazab\w*|auditad\w*)",
        r"registr\w* (?:\w+ ){0,5}(?:cada|todo|toda|todos|todas) (?:(?:los|las) )?(?:cambios?|modificacion(?:es)?)")),
    ("control_de_acceso", (
        r"rol(?:es)?", r"perfil(?:es)?", r"permisos?", r"privilegios?", r"accesos?", r"acceder\w*", r"contrasenas?", r"autentic\w*",
        r"autoriz\w*", r"inicio de sesion", r"login", r"usuarios? (?:individual(?:es)?|unicos?|nominal(?:es)?|propios?)",
        r"(?:cuentas?|identificador(?:es)?) (?:de usuarios?|individual(?:es)?|unic\w*|nominal(?:es)?|personal(?:es)?)")),
    ("sesion", (
        r"sesion(?:es)?", r"inactividad", r"intentos? (?:fallidos?|erroneos?|de (?:ingreso|acceso))",
        r"bloque\w* (?:\w+ ){0,3}(?:cuentas?|usuarios?|pantalla)", r"(?:cuentas?|usuarios?) (?:\w+ ){0,3}bloquead\w*", r"time ?out")),
    (TEMA_FIRMA, (r"firmas?", r"firmar\w*", r"firmad[oa]s?", r"firmantes?", r"signatures?")),
    ("respaldo_y_recuperacion", (
        r"respald\w*", r"resguard\w*", r"back ?ups?", r"copias? de seguridad", r"restaura\w*",
        r"recuper\w* (?:\w+ ){0,3}(?:datos|informacion|registros|base)", r"recuperacion ante (?:desastres|fallas)")),
    ("fecha_y_hora", (
        r"fechas? (?:y )?horas?", r"sellos? de tiempo", r"marcas? de tiempo", r"time ?stamps?", r"reloj(?:es)?", r"zonas? horarias?",
        r"husos? horarios?", r"horas? del (?:sistema|servidor)", r"sincroniz\w* (?:\w+ ){0,3}hora", r"ntp")),
)
_PATRONES = tuple((tema, _compilar(raices)) for tema, raices in TEMAS)


def _declarado(paquete) -> tuple:
    """(registros electronicos, firma electronica): "si", "no" o None cuando la ficha no lo dice."""
    ficha = paquete.get("ficha") if isinstance(paquete, dict) else None
    d = ficha.get("integridad") if isinstance(ficha, dict) else None
    d = d if isinstance(d, dict) else {}
    return tuple(d.get(k) if d.get(k) in ("si", "no") else None for k in ("registros_electronicos", "firma_electronica"))


def temas_faltantes(textos: list, paquete) -> list:
    """[(codigo, tema)] de los temas que ningun texto toca. [] si la ficha declara que no hay registros ni firma, o si no hay paquete."""
    if not isinstance(paquete, dict):
        return []
    registros, firma = _declarado(paquete)
    if registros == "no" and firma != "si":
        return []
    planos = [normalizar(t) for t in textos]
    return [(ASUMIDO if registros is None and tema != TEMA_FIRMA else CODIGO, tema) for tema, patron in _PATRONES
            if (tema != TEMA_FIRMA or firma == "si") and not any(patron.search(p) for p in planos)]


def avisos(paquete) -> list:
    """El aviso (no frena) de que el tema de la firma quedo sin mirar porque la ficha no dice si el sistema la usa."""
    return [AVISO] if _declarado(paquete)[1] is None else []
