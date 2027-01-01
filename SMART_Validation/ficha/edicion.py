"""Edicion de la ficha: aplica lo que manda una persona, resuelve conflictos y confirma el estado «vigente».

Biblioteca estandar y paquete `ficha`. No toca base ni red. El servidor decide el origen de cada dato:
el cliente manda el valor y, a lo sumo, una fuente de lista cerrada; autor y fecha los pone el servidor.
Los mensajes de ErrorFicha nunca repiten el texto recibido.
"""
import copy
import re
import unicodedata

from . import esquema
from . import propuesta as _prop
from .esquema import ErrorFicha, huella_valor, origen

_CLAVES_CUERPO = {"base_rev", "motivo", "cambios", "resoluciones", "propuesta_hash", "confirmar_estado"}
_CLAVES_CAMBIOS = {"campos", "listas"}
_CLAVES_DATO = {"valor", "fuente"}
_CLAVES_FILA = {"id", "datos", "fuente"}
_RESOLUCIONES = ("mantener", "usar_propuesta")
_RE_ID_FILA = re.compile(r"^r[0-9a-f]{8}$", re.ASCII)
_RE_CODIGO_COMPONENTE = re.compile(r"^COMP-([A-Z]{2,3})-([0-9]{2})$", re.ASCII)
_HASH_MAX = 128


def _vacio(v):
    return v is None or v == ""


def _dict_cerrado(x, permitidas, campo, que):
    if not isinstance(x, dict):
        raise ErrorFicha(campo, f"{que} invalido.")
    if set(x) - permitidas:
        raise ErrorFicha(campo, f"{que} con claves no permitidas.")
    return x


def validar_cuerpo(cuerpo) -> dict:
    """Forma del cuerpo de guardado (sin mirar el contenido de cada dato). Devuelve el cuerpo normalizado
    (todas las claves presentes). El motivo solo se revisa de tipo: su obligatoriedad la decide la ruta con
    `esquema.validar_motivo`."""
    c = _dict_cerrado(cuerpo, _CLAVES_CUERPO, "cuerpo", "Cuerpo")
    base_rev = c.get("base_rev")
    if isinstance(base_rev, bool) or not isinstance(base_rev, int) or base_rev < 0:
        raise ErrorFicha("base_rev", "La revision base debe ser un entero no negativo.")
    motivo = c.get("motivo")
    if motivo is not None and not isinstance(motivo, str):
        raise ErrorFicha("motivo", "El motivo debe ser un texto.")
    cambios = c.get("cambios")
    cambios = {} if cambios is None else _dict_cerrado(cambios, _CLAVES_CAMBIOS, "cambios", "Cambios")
    campos = cambios.get("campos", {})
    if not isinstance(campos, dict):
        raise ErrorFicha("cambios", "Cambios invalidos.")
    for clave, dato in campos.items():
        if not isinstance(clave, str):
            raise ErrorFicha("cambios", "Cambios invalidos.")
        _dict_cerrado(dato, _CLAVES_DATO, clave, "Dato")
        if "valor" not in dato:
            raise ErrorFicha(clave, "Falta el valor.")
    listas = cambios.get("listas", {})
    if not isinstance(listas, dict):
        raise ErrorFicha("cambios", "Cambios invalidos.")
    for nombre, filas in listas.items():
        campo = f"lista:{nombre}" if isinstance(nombre, str) else "cambios"
        if not isinstance(nombre, str) or not isinstance(filas, list):
            raise ErrorFicha(campo, "Lista invalida.")
        for fila in filas:
            _dict_cerrado(fila, _CLAVES_FILA, campo, "Fila")
            if not isinstance(fila.get("datos"), dict):
                raise ErrorFicha(campo, "Fila sin datos.")
    resoluciones = c.get("resoluciones")
    resoluciones = {} if resoluciones is None else resoluciones
    if not isinstance(resoluciones, dict):
        raise ErrorFicha("resoluciones", "Resoluciones invalidas.")
    for clave, valor in resoluciones.items():
        if not isinstance(clave, str) or valor not in _RESOLUCIONES:
            raise ErrorFicha("resoluciones", "Resolucion invalida.")
    ph = c.get("propuesta_hash")
    if ph is not None and (not isinstance(ph, str) or len(ph) > _HASH_MAX):
        raise ErrorFicha("propuesta_hash", "Huella de propuesta invalida.")
    confirmar = c.get("confirmar_estado")
    if confirmar is not None and confirmar != "vigente":
        raise ErrorFicha("confirmar_estado", "Solo se puede confirmar el estado vigente.")
    return {"base_rev": base_rev, "motivo": motivo,
            "cambios": {"campos": campos, "listas": listas},
            "resoluciones": resoluciones, "propuesta_hash": ph, "confirmar_estado": confirmar}


def _origen_de(fuente, usuario, ahora):
    if fuente is None:
        return origen("editado", None, usuario, ahora)
    return origen(fuente["tipo"], fuente["ref"], usuario, ahora)


def _fuente(clave, fuente):
    try:
        return esquema.validar_fuente(fuente)
    except ErrorFicha as e:
        raise ErrorFicha(clave, e.mensaje) from None


def _fuente_nueva(fuente, origen_actual):
    """True si la persona declara una fuente distinta del origen que el dato ya tiene."""
    if fuente is None:
        return False
    o = origen_actual if isinstance(origen_actual, dict) else {}
    return (o.get("tipo"), o.get("ref")) != (fuente["tipo"], fuente["ref"])


_MSG_PRUEBA = "La prueba indicada no tiene ejecución registrada en este proyecto."
_MSG_DOCUMENTO = ("El documento indicado no figura entre los del proyecto ni en «Documentos del cliente». "
                  "Primero cargalo en «Documentos del cliente».")
# Despues del codigo solo puede seguir un separador (espacio, coma, punto y coma, dos puntos, parentesis o barra):
# «URS-001» no acepta «URS-0011», «URS-001A» ni «URS-001-2».
_SEPARADORES = " ,;:(/"
_MIN_PREFIJO = 3     # un codigo mas corto solo vale por igualdad exacta (no presta referencias por prefijo)


def clave_codigo(texto):
    return unicodedata.normalize("NFKC", " ".join(texto.split())).casefold() if isinstance(texto, str) else ""


_clave_codigo = clave_codigo


class Conocidos:
    """Codigos que una fuente puede citar: documentos del proyecto, documentos del cliente de la ficha y casos de
    prueba del proyecto. La comparacion es exacta sobre el codigo, sin mayusculas y con espacios recortados."""

    def __init__(self, documentos=(), pruebas=()):
        self.documentos = {c for c in (_clave_codigo(x) for x in documentos) if c}
        self.pruebas = {c for c in (_clave_codigo(x) for x in pruebas) if c}
        self.cliente = set()

    def verificar(self, clave, fuente):
        """Lanza ErrorFicha(clave, texto fijo) si la fuente `prueba` o `documento` no cita algo conocido."""
        tipo, ref = fuente["tipo"], _clave_codigo(fuente["ref"])
        if tipo == "prueba":
            if ref not in self.pruebas:
                raise ErrorFicha(clave, _MSG_PRUEBA)
        elif tipo == "documento":
            for codigo in self.documentos | self.cliente:
                if ref == codigo or (len(codigo) >= _MIN_PREFIJO and ref.startswith(codigo) and ref[len(codigo)] in _SEPARADORES):
                    return
            raise ErrorFicha(clave, _MSG_DOCUMENTO)


def _verificar(conocidos, clave, fuente):
    if conocidos is not None and fuente is not None:
        conocidos.verificar(clave, fuente)


def _norm_datos(columnas, datos):
    return {c: (None if _vacio(datos.get(c)) else datos.get(c)) for c in columnas}


def _aplicar_campos(nueva, campos, usuario, ahora, cambiados, conocidos=None):
    catalogo = esquema.catalogo()["campos"]
    for clave, entrada in campos.items():
        spec = catalogo.get(clave)
        if spec is None:
            raise ErrorFicha(clave, "Campo desconocido.")
        if not spec["editable"]:
            raise ErrorFicha(clave, "Este dato no se edita desde la ficha.")
        valor = esquema.validar_valor(clave, entrada["valor"])
        fuente = _fuente(clave, entrada.get("fuente"))
        a, k = clave.split(".")
        actual = nueva["areas"][a][k]
        if _vacio(valor) and _vacio(actual.get("valor")):
            continue
        if valor == actual.get("valor") and not _fuente_nueva(fuente, actual.get("origen")):
            continue                                    # mismo valor y misma fuente: conserva su origen
        _verificar(conocidos, clave, fuente)
        nueva["areas"][a][k] = {"valor": valor, "origen": _origen_de(fuente, usuario, ahora)}
        cambiados.append(clave)


_LISTA_COMPONENTES = "componentes"


def _contador_componentes(nueva):
    """Ultimo numero entregado por categoria. Vive en la ficha (no en las filas) para sobrevivir al borrado; si
    faltara, se parte del codigo mas alto que haya en las filas."""
    contador = nueva.setdefault("codigos_componentes", {})
    for fila in nueva["listas"].get(_LISTA_COMPONENTES, []):
        datos = fila.get("datos") if isinstance(fila, dict) else None
        m = _RE_CODIGO_COMPONENTE.match(str(datos.get("codigo"))) if isinstance(datos, dict) else None
        for categoria, prefijo in esquema.PREFIJOS_COMPONENTE.items():
            if m and m.group(1) == prefijo:
                contador[categoria] = max(contador.get(categoria, 0), int(m.group(2)))
    return contador


def _codigo_nuevo(contador, categoria):
    numero = contador.get(categoria, 0) + 1
    if numero > esquema.MAX_NUMERO_COMPONENTE:
        raise ErrorFicha(f"lista:{_LISTA_COMPONENTES}", "Se agotaron los códigos de esa categoría de componentes.")
    contador[categoria] = numero
    return f"COMP-{esquema.PREFIJOS_COMPONENTE[categoria]}-{numero:02d}"


def _aplicar_lista(nueva, nombre, filas, usuario, ahora, cambiados, propuesta, conocidos=None):
    campo = f"lista:{nombre}"
    columnas = esquema.catalogo()["listas"].get(nombre)
    if columnas is None:
        raise ErrorFicha(campo, "Lista desconocida.")
    if len(filas) > esquema.MAX_FILAS:
        raise ErrorFicha(campo, "Demasiadas filas.")
    es_componentes = nombre == _LISTA_COMPONENTES
    contador = _contador_componentes(nueva) if es_componentes else None
    editables = [c for c, spec in columnas.items() if spec.get("editable", True)]
    actuales = {f["id"]: f for f in nueva["listas"].get(nombre, []) if isinstance(f, dict) and "id" in f}
    ids_usados = set(actuales)
    vistos = set()
    resultado, tocadas = [], False
    for fila in filas:
        datos = fila["datos"]
        sobran = set(datos) - set(editables)
        if sobran:
            if sobran & set(columnas):
                raise ErrorFicha(campo, "El código del componente lo asigna el sistema.")
            raise ErrorFicha(campo, "Columna desconocida.")
        limpios = {c: esquema.validar_columna(nombre, c, datos.get(c)) for c in editables}
        if all(v is None for v in limpios.values()):
            raise ErrorFicha(campo, "Fila vacia.")
        fuente = _fuente(campo, fila.get("fuente"))
        fid = fila.get("id")
        if fid is None:
            fid = esquema.nuevo_id_fila()
            while fid in ids_usados:
                fid = esquema.nuevo_id_fila()
            ids_usados.add(fid)
            _verificar(conocidos, campo, fuente)
            if es_componentes:
                if limpios["categoria"] is None:
                    raise ErrorFicha(campo, "Cada componente necesita una categoría.")
                limpios = {"codigo": _codigo_nuevo(contador, limpios["categoria"]), **limpios}
            resultado.append({"id": fid, "datos": limpios, "origen": _origen_de(fuente, usuario, ahora)})
            tocadas = True
            continue
        if not isinstance(fid, str) or not _RE_ID_FILA.match(fid) or fid not in actuales:
            raise ErrorFicha(campo, "Fila inexistente.")
        if fid in vistos:
            raise ErrorFicha(campo, "Fila repetida.")
        vistos.add(fid)
        previa = actuales[fid]
        datos_previos = previa.get("datos") if isinstance(previa.get("datos"), dict) else {}
        if es_componentes and limpios["categoria"] != datos_previos.get("categoria"):
            raise ErrorFicha(campo, "La categoría de un componente ya cargado no se puede cambiar: cambiaría su código.")
        if (_norm_datos(editables, datos_previos) == limpios
                and not _fuente_nueva(fuente, previa.get("origen"))):
            resultado.append(copy.deepcopy(previa))     # sin cambios: conserva su origen
        else:
            _verificar(conocidos, campo, fuente)
            if es_componentes:
                limpios = {"codigo": datos_previos.get("codigo"), **limpios}
            resultado.append({"id": fid, "datos": limpios, "origen": _origen_de(fuente, usuario, ahora)})
            tocadas = True
    quitadas = set(actuales) - vistos
    mismo_orden = [f["id"] for f in resultado] == list(actuales)
    if not tocadas and not quitadas and mismo_orden:
        return
    nueva["listas"][nombre] = resultado
    cambiados.append(campo)
    if (tocadas or quitadas) and nombre == _prop.LISTA_CON_PROPUESTA:
        # Ruling L: la lista pasa a estar «tocada»; la huella de lo propuesto hoy evita el conflicto permanente.
        nueva["descartes"][campo] = _prop.huella_lista(nombre, propuesta["listas"].get(nombre, []))


def _resolver(nueva, conflictos, resoluciones, usuario, ahora, cambiados, propuesta):
    por_clave = {c["clave"]: c for c in conflictos if isinstance(c, dict) and "clave" in c}
    for clave, decision in resoluciones.items():
        conflicto = por_clave.get(clave)
        if conflicto is None:
            raise ErrorFicha("resoluciones", "No hay un conflicto para resolver en ese dato.")
        if clave.startswith("lista:"):
            nombre = clave[len("lista:"):]
            propuestas = propuesta["listas"].get(nombre, [])
            if decision == "mantener":
                nueva["descartes"][clave] = _prop.huella_lista(nombre, propuestas)
                continue
            ids = {f.get("id") for f in nueva["listas"][nombre] if isinstance(f, dict)}
            agregadas = False
            for fila in _prop.filas_faltantes(nombre, nueva["listas"][nombre], propuestas):
                org = copy.deepcopy(fila["origen"])
                org["por"], org["en"] = usuario, ahora
                fid = fila["id"]
                while fid in ids:                       # p. ej. una fila renombrada que conserva el id
                    fid = esquema.nuevo_id_fila()
                ids.add(fid)
                nueva["listas"][nombre].append({"id": fid, "datos": copy.deepcopy(fila["datos"]), "origen": org})
                agregadas = True
            if len(nueva["listas"][nombre]) > esquema.MAX_FILAS:
                raise ErrorFicha(clave, "Demasiadas filas.")
            if agregadas:
                nueva["descartes"][clave] = _prop.huella_lista(nombre, propuestas)
                cambiados.append(clave)
            continue
        a, k = clave.split(".")
        if decision == "mantener":
            nueva["descartes"][clave] = huella_valor(conflicto["propuesto"])
        else:
            org = copy.deepcopy(conflicto["origen_propuesto"])
            org["por"], org["en"] = usuario, ahora
            nueva["areas"][a][k] = {"valor": copy.deepcopy(conflicto["propuesto"]), "origen": org}
            cambiados.append(clave)


class _Resultado(tuple):
    """(ficha_nueva, campos_cambiados) con el atributo `cambio`: True si la ficha difiere de la recibida,
    incluso cuando solo cambiaron los `descartes` (p. ej. una resolucion «mantener»)."""

    def __new__(cls, ficha, cambiados, cambio):
        r = super().__new__(cls, (ficha, cambiados))
        r.cambio = cambio
        return r


def aplicar(efectiva: dict, conflictos: list, cuerpo: dict, *, usuario: str, ahora: float,
            es_alta: bool, propuesta: dict, propuesta_hash_actual: str, conocidos=None) -> tuple:
    """Devuelve (ficha_nueva, campos_cambiados). No muta `efectiva`. Lanza ErrorFicha(campo, mensaje).

    El resultado se desempaqueta como (ficha, campos_cambiados) y trae `.cambio` (bool: la ficha cambio, aunque
    sea solo en `descartes`). Si el cuerpo trae resoluciones o toca la lista con propuesta (`roles_usuarios`),
    `propuesta_hash` es obligatorio y debe ser el vigente (ErrorFicha("propuesta_hash")).
    `propuesta` es la ficha propuesta (`armar_propuesta(...)["ficha"]`), no el resultado completo.
    `es_alta` no cambia el origen (solo gobierna, en la ruta, si el motivo es obligatorio): sin fuente declarada
    el origen es `editado` con `ref` None; el alta manda su fuente explicita. `confirmar_estado` del cuerpo
    se acepta pero lo procesa la ruta con `confirmar_estado()`.
    `conocidos` (`Conocidos`) hace verificar la fuente `prueba`/`documento` de lo que cambia en este guardado; con None
    no se verifica (uso interno y pruebas de la funcion pura). La fuente `declarado` nunca se verifica.
    """
    c = validar_cuerpo(cuerpo)
    campos, listas, resoluciones = c["cambios"]["campos"], c["cambios"]["listas"], c["resoluciones"]
    for clave in resoluciones:
        if clave in campos or (clave.startswith("lista:") and clave[len("lista:"):] in listas):
            raise ErrorFicha("resoluciones", "Un dato no puede cambiarse y resolverse a la vez.")
    toca_automatica = _prop.LISTA_CON_PROPUESTA in listas
    if (resoluciones or toca_automatica) and c["propuesta_hash"] != propuesta_hash_actual:
        raise ErrorFicha("propuesta_hash", "La propuesta cambio mientras se editaba.")
    nueva = copy.deepcopy(efectiva)
    nueva.setdefault("descartes", {})
    cambiados = []
    if conocidos is not None:
        # documentos del cliente tal como quedan tras este guardado (las filas nuevas cuentan; las quitadas, no)
        if "documentos_cliente" in listas:
            filas_cliente = [f["datos"] for f in listas["documentos_cliente"]]
        else:
            filas_cliente = [f.get("datos") for f in nueva["listas"].get("documentos_cliente", []) if isinstance(f, dict)]
        conocidos.cliente = {c for c in (_clave_codigo(d.get("codigo")) for d in filas_cliente if isinstance(d, dict)) if c}
    _aplicar_campos(nueva, campos, usuario, ahora, cambiados, conocidos)
    for nombre, filas in listas.items():
        _aplicar_lista(nueva, nombre, filas, usuario, ahora, cambiados, propuesta, conocidos)
    _resolver(nueva, conflictos, resoluciones, usuario, ahora, cambiados, propuesta)
    return _Resultado(nueva, cambiados, nueva != efectiva)


def confirmar_estado(efectiva: dict, *, usuario: str, ahora: float, vsr_sellado, estado_propuesto) -> dict:
    """Pasa el estado a «vigente» solo con el VSR sellado en Firmas y un estado propuesto."""
    if (vsr_sellado is not True or not isinstance(estado_propuesto, dict)
            or estado_propuesto.get("valor") != "vigente" or not isinstance(estado_propuesto.get("ref"), str)):
        raise ErrorFicha("confirmar_estado", "vsr_no_sellado")
    if efectiva["areas"]["mantenimiento"]["estado_validado"].get("valor") == "vigente":
        raise ErrorFicha("confirmar_estado", "ya_vigente")
    nueva = copy.deepcopy(efectiva)
    nueva["areas"]["mantenimiento"]["estado_validado"] = {
        "valor": "vigente", "origen": origen("documento", estado_propuesto["ref"], usuario, ahora)}
    return nueva
