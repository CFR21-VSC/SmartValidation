"""Modelo de la ficha del sistema: catalogo de campos, listas cerradas y validacion.

Unica fuente de las claves de la ficha. Biblioteca estandar solamente. Los mensajes de
ErrorFicha nunca repiten el texto recibido.
"""
import copy
import datetime
import hashlib
import json
import re
import secrets


class ErrorFicha(Exception):
    """Entrada invalida. El mensaje nunca repite el texto recibido."""

    def __init__(self, campo: str, mensaje: str):
        super().__init__(mensaje)
        self.campo = campo
        self.mensaje = mensaje


ORIGEN_TIPOS = ("prueba", "documento", "declarado", "editado", "pendiente")
FUENTE_TIPOS = ("prueba", "documento", "declarado")
ESTADOS = ("sin_validar", "en_validacion", "vigente", "vigente_con_observaciones", "vencido", "suspendido")
ESTADOS_ALCANZABLES_ETAPA1 = ("en_validacion", "vigente")
MAX_BYTES_FICHA = 64 * 1024
MOTIVO_MIN, MOTIVO_MAX = 10, 500
MAX_FILAS = 60
FUENTE_REF_MAX = 200

_ALOJAMIENTO = ("local", "nube_proveedor", "nube_cliente", "hibrido", "otro")
_EVALUACION = ("sin_evaluar", "aprobada", "aprobada_con_condiciones", "no_aprobada")
_SI_NO = ("si", "no", "no_se")
_NIVEL = ("alta", "media", "baja")


def _t(maximo, multilinea=False, editable=True):
    return {"tipo": "texto", "max": maximo, "multilinea": multilinea, "editable": editable}


def _l(valores, editable=True):
    return {"tipo": "lista", "valores": list(valores), "editable": editable}


def _f():
    return {"tipo": "fecha", "editable": True}


def _n(maximo):
    return {"tipo": "entero", "min": 0, "max": maximo, "editable": True}


# Componentes del sistema: el prefijo del codigo sale de la categoria. Los otros documentos citan el codigo.
PREFIJOS_COMPONENTE = {"software": "SW", "infraestructura": "INF", "seguridad": "SEC"}
MAX_NUMERO_COMPONENTE = 99      # dos digitos
_TIPOS_COMPONENTE = ("aplicacion", "base_de_datos", "servidor", "sistema_operativo", "almacenamiento", "respaldo", "red",
                     "estacion_de_trabajo", "equipo_conectado", "energia", "climatizacion", "certificado", "cortafuegos",
                     "directorio_de_usuarios", "antivirus", "otro")
_A_CARGO = ("cliente", "proveedor", "tercero")
_DETECCION = ("aviso_automatico", "revision_periodica", "no_se_nota", "no_se")
_AUTENTICACION = ("propia", "directorio", "inicio_unico", "otro")


_CAMPOS = {
    "identificacion.nombre_sistema": _t(200),
    "identificacion.codigo_sistema": _t(80),
    "identificacion.cliente": _t(200),
    "identificacion.funcion_gxp": _t(300),
    "identificacion.version_sistema": _t(80),
    "identificacion.categoria_gamp": _t(50, editable=False),
    "identificacion.criticidad_gxp": _l(_NIVEL),
    "identificacion.registros_electronicos": _l(_SI_NO),
    "identificacion.firma_electronica": _l(_SI_NO),
    "instalacion.planta": _t(120),
    "instalacion.area": _t(120),
    "instalacion.alojamiento": _l(_ALOJAMIENTO),
    "instalacion.alojamiento_detalle": _t(300, multilinea=True),
    "proveedor.razon_social": _t(200),
    "proveedor.evaluacion": _l(_EVALUACION),
    "proveedor.evaluacion_fecha": _f(),
    "proveedor.soporte": _t(300, multilinea=True),
    "responsables.dueno_proceso": _t(200),
    "responsables.dueno_sistema": _t(200),
    "ia.incluye_ia": _l(_SI_NO),
    "ia.decide_gxp": _l(_SI_NO),
    "ia.cambia_con_uso": _l(_SI_NO),
    "ia.desactivable": _l(_SI_NO),
    "ia.detalle": _t(500, multilinea=True),
    "mantenimiento.estado_validado": _l(ESTADOS, editable=False),
    "respaldo.frecuencia": _t(120),
    "respaldo.retencion": _t(120),
    "respaldo.ubicacion": _t(200),
    "respaldo.restauracion_probada": _l(_SI_NO),
    "respaldo.restauracion_fecha": _f(),
    "acceso.autenticacion": _l(_AUTENTICACION),
    "acceso.segundo_factor": _l(_SI_NO),
    "acceso.contrasena_largo_minimo": _n(256),
    "acceso.contrasena_vencimiento_dias": _n(3650),
    "acceso.bloqueo_intentos": _n(100),
    "acceso.sesion_cierre_minutos": _n(10080),
    "proteccion.cifrado_transito": _l(_SI_NO),
    "proteccion.cifrado_reposo": _l(_SI_NO),
    "hora.sincronizada": _l(_SI_NO),
    "hora.fuente": _t(120),
    "entornos.prueba_separado": _l(_SI_NO),
}

_ENTERO_MAX = 100000

_LISTAS = {
    "roles_usuarios": {
        "rol": _t(120),
        "cantidad": {"tipo": "entero", "min": 0, "max": _ENTERO_MAX},
    },
    "procesos": {
        "nombre": _t(200),
        "gxp": _l(("si", "no")),
        "criticidad": _l(_NIVEL),
        "decision": _t(300),
        "justificacion": _t(300),
    },
    "interfaces": {
        "nombre": _t(200),
        "sentido": _l(("entrada", "salida", "ambos")),
        "datos": _t(300),
        "situacion": _l(("validada", "sin_validar", "sin_definir")),
    },
    "documentos_cliente": {
        "codigo": _t(80),
        "titulo": _t(200),
        "version": _t(40),
        "elaboro": _t(120),
        "aprobo": _t(120),
        "fecha": _f(),
        "ubicacion": _t(200),
    },
    "componentes": {
        "codigo": _t(12, editable=False),      # lo asigna el servidor (ver edicion.py)
        "categoria": _l(PREFIJOS_COMPONENTE),
        "tipo": _l(_TIPOS_COMPONENTE),
        "nombre": _t(120),
        "version": _t(80),
        "ubicacion": _t(200),
        "a_cargo": _l(_A_CARGO),
        "guarda_datos_gxp": _l(_SI_NO),
        "detiene_proceso": _l(_SI_NO),
        "redundancia": _l(_SI_NO),
        "deteccion_falla": _l(_DETECCION),
    },
}

_AREAS = []
for _clave in _CAMPOS:
    _a = _clave.split(".")[0]
    if _a not in _AREAS:
        _AREAS.append(_a)

# Controles C0 y C1, invisibles y de direccion (la ficha se imprime en PDF).
_PROHIBIDOS = "\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff"
_RE_CONTROL = re.compile("[\x00-\x1f" + _PROHIBIDOS + "]")
_RE_CONTROL_SIN_SALTO = re.compile("[\x00-\x09\x0b-\x1f" + _PROHIBIDOS + "]")
_RE_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$", re.ASCII)
_RE_CASO = re.compile(r"^TC-[A-Z]{2,4}-\d{3}$", re.ASCII)


def catalogo() -> dict:
    return {
        "esquema": 1,
        "areas": list(_AREAS),
        "campos": copy.deepcopy(_CAMPOS),
        "listas": copy.deepcopy(_LISTAS),
        "origenes": list(ORIGEN_TIPOS),
        "fuentes": list(FUENTE_TIPOS),
        "estados": list(ESTADOS),
        "estados_alcanzables_etapa1": list(ESTADOS_ALCANZABLES_ETAPA1),
        "max_filas": MAX_FILAS,
        "motivo": {"min": MOTIVO_MIN, "max": MOTIVO_MAX},
    }


def origen(tipo, ref=None, por=None, en=None) -> dict:
    return {"tipo": tipo, "ref": ref, "por": por, "en": en}


def ficha_vacia() -> dict:
    areas = {a: {} for a in _AREAS}
    for clave in _CAMPOS:
        a, k = clave.split(".")
        areas[a][k] = {"valor": None, "origen": origen("pendiente")}
    return {"esquema": 1, "areas": areas, "listas": {n: [] for n in _LISTAS}, "descartes": {},
            "codigos_componentes": {c: 0 for c in PREFIJOS_COMPONENTE}}      # ultimo numero entregado por categoria


def es_pendiente(dato_o_fila: dict) -> bool:
    if not isinstance(dato_o_fila, dict):
        return True
    org = dato_o_fila.get("origen")
    if isinstance(org, dict) and org.get("tipo") == "pendiente":
        return True
    if "datos" in dato_o_fila:
        datos = dato_o_fila.get("datos")
        if not isinstance(datos, dict):
            return True
        return all(v is None or v == "" for v in datos.values())
    v = dato_o_fila.get("valor")
    return v is None or v == ""


def _validar(campo, spec, valor):
    tipo = spec["tipo"]
    if tipo == "entero":
        if valor is None:
            return None
        if isinstance(valor, bool) or not isinstance(valor, int):
            raise ErrorFicha(campo, "Debe ser un numero entero.")
        if valor < spec["min"] or valor > spec["max"]:
            raise ErrorFicha(campo, "Numero fuera de rango.")
        return valor
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ErrorFicha(campo, "Debe ser un texto.")
    valor = valor.strip()
    if tipo == "texto":
        patron = _RE_CONTROL_SIN_SALTO if spec.get("multilinea") else _RE_CONTROL
        if patron.search(valor):
            raise ErrorFicha(campo, "Contiene caracteres no permitidos.")
        if not valor:
            return None
        if len(valor) > spec["max"]:
            raise ErrorFicha(campo, "Texto demasiado largo.")
        return valor
    if not valor:
        return None
    if tipo == "lista":
        if valor not in spec["valores"]:
            raise ErrorFicha(campo, "Valor fuera de la lista.")
        return valor
    if tipo == "fecha":
        if not _RE_FECHA.match(valor):
            raise ErrorFicha(campo, "Fecha invalida.")
        try:
            datetime.date.fromisoformat(valor)
        except ValueError:
            raise ErrorFicha(campo, "Fecha invalida.") from None
        return valor
    raise ErrorFicha(campo, "Campo desconocido.")


def validar_valor(clave: str, valor):
    spec = _CAMPOS.get(clave) if isinstance(clave, str) else None
    if spec is None:
        raise ErrorFicha("campo", "Campo desconocido.")
    return _validar(clave, spec, valor)


def validar_columna(lista: str, col: str, valor):
    cols = _LISTAS.get(lista) if isinstance(lista, str) else None
    spec = cols.get(col) if cols is not None and isinstance(col, str) else None
    if spec is None:
        raise ErrorFicha("campo", "Columna desconocida.")
    return _validar(f"{lista}.{col}", spec, valor)


def es_caso(ref) -> bool:
    """True si `ref` tiene la forma de un codigo de caso de prueba (la unica definicion de esa regla)."""
    return isinstance(ref, str) and _RE_CASO.match(ref) is not None


def validar_fuente(fuente):
    if fuente is None:
        return None
    if not isinstance(fuente, dict) or set(fuente) - {"tipo", "ref"}:
        raise ErrorFicha("fuente", "Fuente invalida.")
    tipo = fuente.get("tipo")
    if tipo not in FUENTE_TIPOS:
        raise ErrorFicha("fuente", "Tipo de fuente invalido.")
    ref = fuente.get("ref")
    if not isinstance(ref, str):
        raise ErrorFicha("fuente", "La fuente necesita una referencia.")
    ref = ref.strip()
    if not ref or _RE_CONTROL.search(ref):
        raise ErrorFicha("fuente", "Referencia invalida.")
    if len(ref) > FUENTE_REF_MAX:
        raise ErrorFicha("fuente", "Referencia demasiado larga.")
    if tipo == "prueba" and not es_caso(ref):
        raise ErrorFicha("fuente", "Codigo de caso invalido.")
    return {"tipo": tipo, "ref": ref}


def validar_motivo(motivo, obligatorio: bool):
    if motivo is None and not obligatorio:
        return None
    if not isinstance(motivo, str):
        raise ErrorFicha("motivo", "El motivo es obligatorio.")
    motivo = motivo.strip()
    if not motivo and not obligatorio:
        return None
    if _RE_CONTROL_SIN_SALTO.search(motivo):
        raise ErrorFicha("motivo", "El motivo contiene caracteres no permitidos.")
    if len(motivo) < MOTIVO_MIN:
        raise ErrorFicha("motivo", "El motivo es demasiado corto.")
    if len(motivo) > MOTIVO_MAX:
        raise ErrorFicha("motivo", "El motivo es demasiado largo.")
    return motivo


def huella_valor(valor) -> str:
    return hashlib.sha256(json.dumps(valor, sort_keys=True).encode("utf-8")).hexdigest()


def nuevo_id_fila() -> str:
    return "r" + secrets.token_hex(4)
