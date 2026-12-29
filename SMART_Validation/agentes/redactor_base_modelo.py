"""Orquestacion generica del modelo para los redactores: estimar y redactar una tanda con un perfil.

`redactar_tanda_generico` es el mismo bucle que `redactor_urs_modelo.redactar_tanda` (un reintento por forma invalida, uno por corte de
conexion, techo por intento), parametrizado por el perfil. El URS sigue usando el suyo para no cambiar la huella de verificacion
(R-URS-VER-0.4): queda una duplicacion a limpiar cuando haya una version nueva del URS por otra razon.
El modelo nunca recibe nada que el perfil no haya armado; este modulo no registra ni devuelve texto libre.
"""
import math
import time

from . import config, lector_lecturas, versiones

_EPS = 1e-9


def redondear_arriba(x: float, decimales: int = 4) -> float:
    """El maximo que la persona confirma se redondea hacia arriba (nunca por debajo de lo que puede costar); el gasto se compara sin redondear.
    Solo se descuenta el ruido de la coma flotante (1e-9): un valor un poco por encima de un escalon (n + 4e-7) sube al siguiente,
    nunca queda por debajo de lo que puede costar."""
    k = 10 ** decimales
    return math.ceil(x * k - 1e-9) / k
_REINTENTO = "Tu respuesta anterior no cumplió el formato pedido. Volvé a contestar con la estructura exacta."
_CAMPOS_USO = ("tokens_entrada", "tokens_salida", "tokens_cache_escritura", "tokens_cache_lectura")


def estimar_generico(perfil, paquete: dict, tandas: list, modelo=None, saldo_usd=None) -> dict:
    """Estimado (para mostrar) y techo (conservador, dos intentos por tanda) de redactar todo; `maximo_usd` es el techo acotado por lo
    que le queda al proyecto."""
    modelo = modelo or config.modelo_de(perfil.agente)
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    estimado = techo = 0.0
    for t in tandas:
        c = lector_lecturas.costos(perfil.agente, modelo, len(perfil.mensaje_usuario(t, paquete)))
        estimado += c["estimado_usd"]
        techo += c["techo_usd"]
    estimado, techo = round(estimado, 4), redondear_arriba(techo)
    maximo = techo if saldo_usd is None else round(min(techo, saldo_usd), 4)
    return {"tandas": len(tandas), "estimado_usd": estimado, "techo_usd": techo, "maximo_usd": maximo}


def _cero_uso() -> dict:
    return {c: 0 for c in _CAMPOS_USO}


def descartes_pendientes(progreso: list, plan: list) -> dict:
    """{requisito: [codigos]} de lo que se descarto y sigue sin rehacerse: se recorre el avance en orden y cada tanda redactada que
    vuelve a pedir un requisito reemplaza lo que habia de el. Solo ids y codigos cerrados."""
    items = {t.get("id"): t.get("items") or [] for t in plan or []}
    pendientes: dict = {}
    for p in progreso or []:
        if p.get("resultado") != "redactado":
            continue
        for u in items.get(p.get("tanda"), []):
            pendientes.pop(u, None)
        pendientes.update(p.get("urs_descartados") or {})
    return pendientes


def redactar_tanda_generico(perfil, tanda: dict, paquete: dict, proveedor, *, modelo: str, tope_usd: float, reloj=time.monotonic) -> dict:
    """Una tanda: pide, verifica con el perfil (un reintento ante forma invalida o corte de conexion) y devuelve
    {"resultado": redactado|error_contrato|error_proveedor|tope, "items", "documento", "descartados", "uso", "error": {"codigo"}|None}."""
    if modelo not in config.MODELOS:
        raise ValueError("modelo no permitido")
    agente = perfil.agente
    base = perfil.mensaje_usuario(tanda, paquete)
    sistema, esquema = perfil.texto_sistema(), perfil.esquema_salida()
    if paquete.get("calificado"):          # varios procesos: instrucciones y esquema propios (con un proceso, los de siempre)
        if perfil.texto_sistema_calificado is not None:
            sistema = sistema + "\n\n" + perfil.texto_sistema_calificado()
        if perfil.esquema_calificado is not None:
            esquema = perfil.esquema_calificado()
    uso = {"modelo": modelo, "proveedor": getattr(proveedor, "nombre", "desconocido"),
           "version_prompt": versiones.huella_texto(sistema), "version_guia": None, **_cero_uso(), "modelo_respondio": None,
           "versiones": perfil.versiones_vigentes(), "costo_usd": 0.0, "latencia_ms": 0, "intentos": 0}
    inicio = reloj()

    def cerrar(resultado, items=(), documento=None, descartados=None, error=None, vinculos=None, reglas_descartadas=None):
        uso["costo_usd"] = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                            uso["tokens_cache_lectura"])
        uso["latencia_ms"] = int((reloj() - inicio) * 1000)
        return {"resultado": resultado, "items": list(items), "documento": documento or {}, "descartados": descartados or {}, "vinculos": list(vinculos or []),
                **({"reglas_descartadas": reglas_descartadas} if reglas_descartadas else {}),
                "uso": uso, "error": {"codigo": error} if error else None}

    if lector_lecturas.techo_usd(agente, modelo, len(base)) > tope_usd + _EPS:
        return cerrar("tope", error="tope")
    usuario, contrato_reintentado, conexion_reintentada = base, False, False

    def hay_lugar(siguiente: str) -> bool:
        """Otra llamada solo si el techo la contempla (nunca mas de INTENTOS_MAX) y lo gastado mas lo que puede costar entra en el tope."""
        if uso["intentos"] >= lector_lecturas.INTENTOS_MAX:
            return False
        gastado = config.costo_usd(modelo, uso["tokens_entrada"], uso["tokens_salida"], uso["tokens_cache_escritura"],
                                   uso["tokens_cache_lectura"])
        una = lector_lecturas.techo_usd(agente, modelo, len(siguiente)) / lector_lecturas.INTENTOS_MAX
        return gastado + una <= tope_usd + _EPS

    while True:
        uso["intentos"] += 1
        try:
            resp = proveedor.pedir(sistema=sistema, usuario=usuario, esquema=esquema, modelo=modelo,
                                   max_tokens=config.MAX_TOKENS_SALIDA[agente], esfuerzo=config.ESFUERZO_POR_AGENTE[agente],
                                   espera_s=config.ESPERA_S_POR_AGENTE[agente], reintentos=0)
        except Exception as e:
            for campo in _CAMPOS_USO:
                uso[campo] += int(getattr(e, campo, 0) or 0)
            c = getattr(e, "codigo", "otro")
            c = c if isinstance(c, str) else "otro"
            if c == "conexion" and not conexion_reintentada and hay_lugar(usuario):
                conexion_reintentada = True
                continue
            return cerrar("error_proveedor", error=c)
        for campo in _CAMPOS_USO:
            uso[campo] += getattr(resp, campo)
        uso["modelo_respondio"] = resp.modelo_respondio or uso["modelo_respondio"]
        v = perfil.verificar(resp.texto, tanda, paquete)
        if v["forma_ok"]:
            return cerrar("redactado", v["items"], v.get("documento"), v["descartados"], vinculos=v.get("vinculos"),
                          reglas_descartadas=v.get("reglas_descartadas"))
        reintento = base + "\n\n" + _REINTENTO
        if contrato_reintentado or not hay_lugar(reintento):
            return cerrar("error_contrato", error="contrato")
        contrato_reintentado = True
        usuario = reintento
