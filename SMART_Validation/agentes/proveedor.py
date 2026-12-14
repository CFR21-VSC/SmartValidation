"""Conexión intercambiable con el modelo: Anthropic (SDK oficial, importado recién al llamar) o simulada.

Nunca se imprime ni se guarda la clave ni el texto del usuario.
"""
import json
import os
import re
from dataclasses import dataclass

MENSAJES = {
    "sin_clave": "No hay clave del proveedor de IA configurada.",
    "autenticacion": "El proveedor de IA rechazó la credencial.",
    "limite": "El proveedor de IA alcanzó su límite de uso; reintentar más tarde.",
    "conexion": "No se pudo conectar con el proveedor de IA.",
    "rechazo": "El modelo se negó a contestar.",
    "cortada": "La respuesta del modelo quedó cortada por su largo.",
    "sdk_ausente": "Falta instalar el SDK del proveedor de IA.",
    "otro": "Falló la consulta al proveedor de IA.",
}


_RE_MODELO = re.compile(r"[A-Za-z0-9._:-]{1,100}")


def _modelo_valido(valor):
    """El identificador que devuelve el proveedor se guarda y audita solo si tiene forma de identificador."""
    return valor if isinstance(valor, str) and _RE_MODELO.fullmatch(valor) else None


class ErrorProveedor(Exception):
    """codigo: sin_clave | autenticacion | limite | conexion | rechazo | cortada | sdk_ausente | otro"""

    def __init__(self, codigo: str, mensaje: str | None = None, *, tokens_entrada: int = 0, tokens_salida: int = 0,
                 tokens_cache_escritura: int = 0, tokens_cache_lectura: int = 0):
        self.codigo = codigo if codigo in MENSAJES else "otro"
        self.mensaje = mensaje or MENSAJES[self.codigo]
        self.tokens_entrada = tokens_entrada   # lo ya gastado cuando la respuesta llegó cortada o rechazada
        self.tokens_salida = tokens_salida
        self.tokens_cache_escritura = tokens_cache_escritura
        self.tokens_cache_lectura = tokens_cache_lectura
        super().__init__(self.mensaje)


@dataclass
class Respuesta:
    texto: str
    tokens_entrada: int            # solo usage.input_tokens (el caché va aparte)
    tokens_salida: int
    stop_reason: str
    tokens_cache_escritura: int = 0   # usage.cache_creation_input_tokens
    tokens_cache_lectura: int = 0     # usage.cache_read_input_tokens
    modelo_respondio: str | None = None   # resp.model si es str


class ProveedorAnthropic:
    nombre = "anthropic"

    def __init__(self, api_key):
        if not isinstance(api_key, str) or not api_key.strip():
            raise ErrorProveedor("sin_clave")
        self._api_key = api_key.strip()
        self._cliente = None

    def __repr__(self):  # evita que la clave salga en un log por accidente
        return "ProveedorAnthropic()"

    def pedir(self, *, sistema: str, usuario: str, esquema: dict, modelo: str, max_tokens: int,
              esfuerzo: str, espera_s: int = 120, reintentos: int = 2) -> Respuesta:
        try:
            import anthropic
        except ImportError:
            raise ErrorProveedor("sdk_ausente") from None
        try:
            if self._cliente is None:
                self._cliente = anthropic.Anthropic(api_key=self._api_key, timeout=120, max_retries=2)
            # Sin temperature, top_p, top_k, thinking.budget_tokens ni tool_choice forzado: dan 400 en estos modelos.
            resp = self._cliente.with_options(timeout=espera_s, max_retries=reintentos).messages.create(
                model=modelo,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": sistema, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": usuario}],
                output_config={"effort": esfuerzo, "format": {"type": "json_schema", "schema": esquema}},
            )
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError):
            raise ErrorProveedor("autenticacion") from None
        except anthropic.RateLimitError:
            raise ErrorProveedor("limite") from None
        except anthropic.APIConnectionError:  # incluye el vencimiento de tiempo
            raise ErrorProveedor("conexion") from None
        except Exception:  # APIError y cualquier otra: sin detalles hacia afuera
            raise ErrorProveedor("otro") from None

        u = resp.usage
        entrada = u.input_tokens or 0
        cache_esc = getattr(u, "cache_creation_input_tokens", 0) or 0
        cache_lec = getattr(u, "cache_read_input_tokens", 0) or 0
        salida = u.output_tokens or 0
        if resp.stop_reason not in ("end_turn", "stop_sequence"):   # nunca se valida un texto incompleto
            codigo = {"refusal": "rechazo", "max_tokens": "cortada"}.get(resp.stop_reason, "otro")
            raise ErrorProveedor(codigo, tokens_entrada=entrada, tokens_salida=salida,
                                 tokens_cache_escritura=cache_esc, tokens_cache_lectura=cache_lec)
        texto = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
        modelo_resp = getattr(resp, "model", None)
        return Respuesta(texto, entrada, salida, resp.stop_reason, cache_esc, cache_lec,
                         _modelo_valido(modelo_resp))


TOKENS_SIMULADOS = (1000, 300)  # (entrada, salida) por llamada simulada


class ProveedorSimulado:
    nombre = "simulado"

    def __init__(self, guion: list):
        self._guion = list(guion)
        self.llamadas = 0
        self.usuarios: list = []
        self.sistemas: list = []
        self.esperas: list = []
        self.reintentos: list = []

    def pedir(self, *, sistema: str, usuario: str, esquema: dict, modelo: str, max_tokens: int,
              esfuerzo: str, espera_s: int = 120, reintentos: int = 2) -> Respuesta:
        self.llamadas += 1
        self.usuarios.append(usuario)
        self.sistemas.append(sistema)
        self.esperas.append(espera_s)
        self.reintentos.append(reintentos)
        if not self._guion:
            raise ErrorProveedor("otro", "El guion simulado se agotó.")
        paso = self._guion.pop(0)
        if isinstance(paso, dict) and "_error" in paso:
            raise ErrorProveedor(paso["_error"], tokens_entrada=int(paso.get("tokens_entrada") or 0),
                                 tokens_salida=int(paso.get("tokens_salida") or 0),
                                 tokens_cache_escritura=int(paso.get("tokens_cache_escritura") or 0),
                                 tokens_cache_lectura=int(paso.get("tokens_cache_lectura") or 0))
        uso = {}
        if isinstance(paso, dict) and "_respuesta" in paso:
            uso = paso.get("_uso") or {}
            paso = paso["_respuesta"]
        texto = paso if isinstance(paso, str) else json.dumps(paso, ensure_ascii=False)
        modelo_resp = uso.get("modelo")
        return Respuesta(texto, TOKENS_SIMULADOS[0], TOKENS_SIMULADOS[1], "end_turn",
                         int(uso.get("cache_escritura") or 0), int(uso.get("cache_lectura") or 0),
                         _modelo_valido(modelo_resp) or modelo)


def crear_proveedor(api_key: str, es_produccion: bool):
    """En producción siempre Anthropic. Fuera de producción, AGENTES_GUION (ruta a un JSON con una lista) activa el simulado."""
    if not es_produccion:
        ruta = os.environ.get("AGENTES_GUION", "").strip()
        if ruta:
            try:
                with open(ruta, encoding="utf-8") as f:
                    guion = json.load(f)
                if not isinstance(guion, list):
                    raise ValueError
            except (OSError, ValueError):
                raise ErrorProveedor("otro", "El guion simulado no se pudo leer.") from None
            return ProveedorSimulado(guion)
    return ProveedorAnthropic(api_key)


def disponible(api_key: str, es_produccion: bool) -> bool:
    """True si hay clave, o si no es producción y AGENTES_GUION apunta a un archivo. No lee el guion ni crea el proveedor."""
    if isinstance(api_key, str) and api_key.strip():
        return True
    if es_produccion:
        return False
    ruta = os.environ.get("AGENTES_GUION", "").strip()
    return bool(ruta) and os.path.isfile(ruta)
