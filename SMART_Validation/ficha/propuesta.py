"""Propuesta automatica de la ficha, fusion con lo guardado, regla del estado e indicadores.

Biblioteca estandar y paquete `ficha`. No toca base ni red: los datos entran ya leidos.
Todo lo que arma el sistema lleva origen.por = None (dato automatico); lo que puso una
persona lleva su nombre y nunca se pisa en silencio: si lo automatico cambia, se informa un conflicto.
"""
import copy
import hashlib

from . import esquema
from .esquema import ErrorFicha, huella_valor, origen
from .extractores import _plano, criticidad_hlra, roles_urs

ESTADOS_FIRMA = ("aprobado", "en_aprobacion", "en_revision", "no_enviado")
_ALOJAMIENTO = {"on-premise": "local", "cloud": "nube_proveedor", "hybrid": "hibrido", "standalone": "otro"}
COLUMNA_NATURAL = {"roles_usuarios": "rol"}      # columna que identifica una fila de lista con propuesta
LISTA_CON_PROPUESTA = "roles_usuarios"
_CON_FUENTE = esquema.FUENTE_TIPOS                # prueba, documento, declarado
_REF_DATOS = "Datos del proyecto"

# Misma clasificacion que resultadoLegible de ui/screens/resumen.js (copia: si cambia alla, cambia aca;
# tests/test_ficha_propuesta.py fija la tabla de casos).
_PASA = {"PASS", "PASA"}
_NO_PASA = {"FAIL", "NO PASA", "NOK"}
_CON_OBS = {"OBS", "PASS_OBS", "PASA CON OBSERVACIONES"}


def _dict(x):
    return x if isinstance(x, dict) else {}


def _lista(x):
    return x if isinstance(x, list) else []


def _texto(clave, valor):
    """Valor de texto o lista validado contra el catalogo; None si no es un texto valido."""
    if not isinstance(valor, str):
        return None
    try:
        return esquema.validar_valor(clave, valor)
    except ErrorFicha:
        return None


def _primero(clave, *candidatos):
    for c in candidatos:
        v = _texto(clave, c)
        if v is not None:
            return v
    return None


def _prefijo_con_codigo(tipo, codigo):
    codigo = codigo.strip() if isinstance(codigo, str) else ""
    if not codigo or len(codigo) > 120:
        return tipo
    return codigo if _plano(codigo).startswith(_plano(tipo)) else tipo + " " + codigo


def _id_fila(lista, clave_natural):
    return "r" + hashlib.sha256((lista + "|" + _plano(clave_natural)).encode("utf-8")).hexdigest()[:8]


def _poner(ficha, clave, valor, tipo, ref):
    if valor is None:
        return
    a, k = clave.split(".")
    ficha["areas"][a][k] = {"valor": valor, "origen": origen(tipo, ref, None, None)}


def _documento_unico(documentos, tipo):
    """El unico documento de ese tipo, o None si no hay o hay varios."""
    hay = [d for d in documentos if isinstance(d, dict) and d.get("doc_type") == tipo]
    return hay[0] if len(hay) == 1 else None


def _aprobado(firmas, tipo):
    if not firmas.get("disponible"):
        return False
    return _dict(_dict(firmas.get("documentos")).get(tipo)).get("estado") == "aprobado"


def _resumen_pruebas(pruebas):
    r = {"total": 0, "ejecutadas": 0, "pasan": 0, "no_pasan": 0, "con_observaciones": 0, "finalizadas": 0}
    for p in pruebas:
        if not isinstance(p, dict):
            continue
        r["total"] += 1
        estado = p.get("status")
        e = str(estado if estado is not None else "").upper().strip()
        if not e:
            continue
        r["ejecutadas"] += 1
        if e in _PASA:
            r["pasan"] += 1
        elif e in _NO_PASA:
            r["no_pasan"] += 1
        elif e in _CON_OBS:
            r["con_observaciones"] += 1
        fin = p.get("finalized")
        if fin is True or (isinstance(fin, int) and not isinstance(fin, bool) and fin == 1):
            r["finalizadas"] += 1
    return r


def _filas_documentos(documentos, firmas, firmantes):
    docs_firma = _dict(firmas.get("documentos")) if firmas.get("disponible") else {}
    salida = []
    for d in documentos:
        if not isinstance(d, dict) or not isinstance(d.get("doc_type"), str):
            continue
        tipo = d["doc_type"]
        f = _dict(docs_firma.get(tipo))
        estado = f.get("estado") if f.get("estado") in ESTADOS_FIRMA else "sin_dato"
        sellado = f.get("sealed_at") if estado != "sin_dato" and isinstance(f.get("sealed_at"), str) else None
        salida.append({
            "codigo": d["code"] if isinstance(d.get("code"), str) and d["code"] else tipo,
            "tipo": tipo,
            "titulo": d.get("title") if isinstance(d.get("title"), str) else None,
            "version": d["version"] if isinstance(d.get("version"), int) and not isinstance(d.get("version"), bool) else None,
            "estado_firma": estado,
            "fecha_sellado": sellado,
            "firmantes": [{"nombre": x.get("display_name"), "rol": x.get("role_label") if isinstance(x.get("role_label"), str) else None,
                           "fase": x.get("phase") if isinstance(x.get("phase"), str) else None}
                          for x in _lista(firmantes)
                          if isinstance(x, dict) and x.get("doc_type") == tipo and isinstance(x.get("display_name"), str) and x["display_name"]],
        })
    return salida


def armar_propuesta(entrada: dict) -> dict:
    entrada = _dict(entrada)
    proy = _dict(entrada.get("proyecto"))
    info = _dict(entrada.get("system_info"))
    cat = _dict(entrada.get("categoria"))
    firmas = _dict(entrada.get("firmas"))
    documentos = _lista(entrada.get("documentos"))
    ficha = esquema.ficha_vacia()
    avisos = []

    _poner(ficha, "identificacion.nombre_sistema",
           _primero("identificacion.nombre_sistema", info.get("nombreSistema"), proy.get("system_name"), proy.get("name")),
           "declarado", _REF_DATOS)
    _poner(ficha, "identificacion.codigo_sistema",
           _primero("identificacion.codigo_sistema", proy.get("code"), info.get("codigoSistema")), "declarado", _REF_DATOS)
    _poner(ficha, "identificacion.cliente",
           _primero("identificacion.cliente", proy.get("cliente"), info.get("cliente")), "declarado", _REF_DATOS)
    _poner(ficha, "identificacion.funcion_gxp",
           _primero("identificacion.funcion_gxp", proy.get("system_type")), "declarado", _REF_DATOS)
    _poner(ficha, "identificacion.version_sistema",
           _primero("identificacion.version_sistema", info.get("versionSistema")), "declarado", _REF_DATOS)
    tipo_sistema = info.get("tipoSistema")
    if isinstance(tipo_sistema, str):
        _poner(ficha, "instalacion.alojamiento", _ALOJAMIENTO.get(tipo_sistema.strip().casefold()), "declarado", _REF_DATOS)
    _poner(ficha, "proveedor.razon_social", _primero("proveedor.razon_social", info.get("proveedor")), "declarado", _REF_DATOS)

    # Categoria GAMP: siempre la vigente. Sin decision registrada viene del proyecto (declarado); con decision, editado.
    vigente = _texto("identificacion.categoria_gamp", cat.get("vigente"))
    if vigente is not None:
        if cat.get("origen") is None:
            _poner(ficha, "identificacion.categoria_gamp", vigente, "declarado", "Clasificación GAMP")
        else:
            quien, cuando = cat.get("decidida_por"), cat.get("decidida_en")
            ref = "Clasificación GAMP"
            if isinstance(quien, str) and quien and isinstance(cuando, str) and cuando:
                ref = f"Decidida por {quien[:60]} el {cuando[:10]}"
            elif isinstance(quien, str) and quien:
                ref = f"Decidida por {quien[:60]}"
            _poner(ficha, "identificacion.categoria_gamp", vigente, "editado", ref)

    # Datos que viven en documentos: solo si Firmas informa ese documento como aprobado (D5).
    if not firmas.get("disponible"):
        avisos.append("sin_firmas")
    for tipo, aviso in (("HLRA", "varios_hlra"), ("URS", "varios_urs")):
        if sum(1 for d in documentos if isinstance(d, dict) and d.get("doc_type") == tipo) > 1:
            avisos.append(aviso)
    hlra = _documento_unico(documentos, "HLRA")
    if hlra is not None and _aprobado(firmas, "HLRA"):
        crit = criticidad_hlra(hlra.get("json_data"))
        if crit:
            ref = crit["ref"]
            if ref.startswith("HLRA, "):          # el documento no traia codigo: se completa con el de la base
                ref = _prefijo_con_codigo("HLRA", hlra.get("code")) + ref[len("HLRA"):]
            _poner(ficha, "identificacion.criticidad_gxp", crit["valor"], "documento", ref)
    urs = _documento_unico(documentos, "URS")
    if urs is not None and _aprobado(firmas, "URS"):
        ref = _prefijo_con_codigo("URS", urs.get("code")) + ", usuarios del sistema"
        for r in roles_urs(urs.get("json_data")):
            ficha["listas"]["roles_usuarios"].append({
                "id": _id_fila("roles_usuarios", r["rol"]),
                "datos": {"rol": r["rol"], "cantidad": None},
                "origen": origen("documento", ref, None, None)})

    # Estado: la propuesta siempre es «en validacion»; «vigente» solo se propone aparte (lo confirma una persona).
    _poner(ficha, "mantenimiento.estado_validado", "en_validacion", "documento", "Estado del ciclo")
    vsr = [d for d in documentos if isinstance(d, dict) and d.get("doc_type") == "VSR"]
    estado_propuesto = None
    if len(vsr) > 1:
        avisos.append("varios_vsr")
    elif len(vsr) == 1 and _aprobado(firmas, "VSR"):
        sellado = _dict(_dict(firmas.get("documentos")).get("VSR")).get("sealed_at")
        ref = "VSR sellado en Omega" + (f" el {sellado}" if isinstance(sellado, str) and sellado else "")
        estado_propuesto = {"valor": "vigente", "ref": ref}

    return {"ficha": ficha,
            "documentos": _filas_documentos(documentos, firmas, entrada.get("firmantes")),
            "resumen_pruebas": _resumen_pruebas(_lista(entrada.get("pruebas"))),
            "avisos": avisos,
            "estado_propuesto": estado_propuesto}


def huella_lista(nombre: str, filas) -> str:
    """Huella de una lista con propuesta: sus claves naturales (para roles, los nombres) en orden, sin ids ni tiempos."""
    col = COLUMNA_NATURAL.get(nombre)
    return huella_valor([_dict(_dict(f).get("datos")).get(col) for f in _lista(filas)])


def huella_propuesta(ficha_propuesta: dict) -> str:
    """sha256 sobre los valores y los origenes automaticos (tipo y referencia), sin tiempos ni ids."""
    f = _dict(ficha_propuesta)
    areas = {}
    for a, datos in sorted(_dict(f.get("areas")).items()):
        areas[a] = {k: [_dict(d).get("valor"), _dict(_dict(d).get("origen")).get("tipo"), _dict(_dict(d).get("origen")).get("ref")]
                    for k, d in sorted(_dict(datos).items())}
    listas = {n: [[_dict(x.get("datos")).get(COLUMNA_NATURAL.get(n)), _dict(x.get("origen")).get("ref")] for x in _lista(filas) if isinstance(x, dict)]
              for n, filas in sorted(_dict(f.get("listas")).items()) if n in COLUMNA_NATURAL}
    return huella_valor({"areas": areas, "listas": listas})


def unir_avisos(*listas) -> list:
    """Une listas de avisos sin repetir, en orden de aparicion."""
    salida = []
    for lista in listas:
        for a in lista:
            if a not in salida:
                salida.append(a)
    return salida


def _es_automatico(dato):
    org = _dict(_dict(dato).get("origen"))
    return org.get("tipo") == "pendiente" or org.get("por") is None


def _vacio(v):
    return v is None or v == ""


def _fila_automatica(fila):
    org = _dict(_dict(fila).get("origen"))
    return org.get("por") is None and org.get("tipo") != "editado"


def _nombres(filas, col):
    return {_plano(_dict(_dict(f).get("datos")).get(col)) for f in _lista(filas)
            if isinstance(_dict(_dict(f).get("datos")).get(col), str)}


def filas_faltantes(nombre: str, guardadas, propuestas) -> list:
    """Filas propuestas que la lista guardada no tiene. Una fila «falta» por su clave natural (para roles, el
    nombre sin acentos ni mayusculas), nunca por su id. Unica definicion: la usan `fusionar` y `edicion`."""
    col = COLUMNA_NATURAL.get(nombre)
    if col is None:
        return []
    presentes = _nombres(guardadas, col)
    vistos, faltan = set(), []
    for f in _lista(propuestas):
        v = _dict(_dict(f).get("datos")).get(col)
        clave = _plano(v) if isinstance(v, str) else None
        if clave is None or clave in presentes or clave in vistos:
            continue
        vistos.add(clave)
        faltan.append(f)
    return faltan


def fusionar(guardada, ficha_propuesta: dict, *, vsr_sellado) -> dict:
    """Combina la ficha guardada (o None) con la ficha propuesta (`armar_propuesta(...)["ficha"]`).
    `vsr_sellado`: True / False / None (Firmas sin dato)."""
    if guardada is None:
        return {"efectiva": copy.deepcopy(ficha_propuesta), "conflictos": [], "es_propuesta": True, "avisos": []}
    g = _dict(guardada)
    g_areas, g_listas = _dict(g.get("areas")), _dict(g.get("listas"))
    descartes = _dict(g.get("descartes"))
    efectiva = copy.deepcopy(ficha_propuesta)
    conflictos, avisos = [], []
    cat = esquema.catalogo()["campos"]

    for clave, spec in cat.items():
        a, k = clave.split(".")
        dato_g = _dict(_dict(g_areas.get(a)).get(k))
        dato_p = efectiva["areas"][a][k]
        if not spec["editable"]:
            if clave == "mantenimiento.estado_validado":
                dato_g_estado = dato_g
                if dato_g_estado.get("valor") == "vigente":
                    if vsr_sellado is False:
                        avisos.append("vsr_ya_no_sellado")
                    else:
                        efectiva["areas"][a][k] = copy.deepcopy(dato_g_estado)
                        if vsr_sellado is None:
                            avisos.append("sin_firmas")
            continue
        if not dato_g or _es_automatico(dato_g):
            continue                                   # R3: toma lo propuesto (ya esta en la copia)
        efectiva["areas"][a][k] = copy.deepcopy(dato_g)  # R4: lo de una persona se conserva
        propuesto = dato_p.get("valor")
        if (not _vacio(propuesto) and propuesto != dato_g.get("valor")
                and descartes.get(clave) != huella_valor(propuesto)):
            conflictos.append({"clave": clave, "guardado": dato_g.get("valor"), "propuesto": propuesto,
                               "origen_propuesto": copy.deepcopy(dato_p["origen"])})

    # Firmas sin dato (vsr_sellado None): una propuesta vacia no prueba nada; una con filas si.
    conocida = vsr_sellado is not None or bool(efectiva["listas"][LISTA_CON_PROPUESTA])
    for nombre in esquema.catalogo()["listas"]:
        filas_g = [f for f in _lista(g_listas.get(nombre)) if isinstance(f, dict)]
        if nombre != LISTA_CON_PROPUESTA:
            efectiva["listas"][nombre] = copy.deepcopy(filas_g)
            continue
        propuestas = efectiva["listas"][nombre]
        col = COLUMNA_NATURAL[nombre]
        tocada = ("lista:" + nombre) in descartes or any(not _fila_automatica(f) for f in filas_g)
        if not tocada and conocida:
            continue                                   # se reemplaza por la propuesta (tambien vacia)
        efectiva["listas"][nombre] = copy.deepcopy(filas_g)
        if not conocida:
            if filas_g:
                avisos.append("sin_firmas")
            continue
        en_propuesta = _nombres(propuestas, col)
        por_nombre = {_plano(_dict(f.get("datos")).get(col)): f for f in propuestas
                      if isinstance(_dict(f.get("datos")).get(col), str)}
        for fila in efectiva["listas"][nombre]:
            if not _fila_automatica(fila):
                continue
            clave = _plano(_dict(fila.get("datos")).get(col) or "")
            if clave not in en_propuesta:
                fila["origen"] = origen("pendiente")   # la fuente ya no la trae: deja de contar como comprobada
            elif _dict(fila.get("origen")).get("tipo") == "pendiente":
                fila["origen"] = copy.deepcopy(por_nombre[clave]["origen"])   # la fuente la vuelve a traer
        if filas_faltantes(nombre, filas_g, propuestas) \
                and descartes.get("lista:" + nombre) != huella_lista(nombre, propuestas):
            conflictos.append({"clave": "lista:" + nombre,
                               "guardado": [copy.deepcopy(f.get("datos")) for f in filas_g],
                               "propuesto": [copy.deepcopy(f["datos"]) for f in propuestas],
                               "origen_propuesto": copy.deepcopy(propuestas[0]["origen"])})

    efectiva["descartes"] = copy.deepcopy(descartes)
    if isinstance(g.get("codigos_componentes"), dict):
        # el contador no es un dato propuesto: si se perdiera aca, un codigo borrado se volveria a entregar
        efectiva["codigos_componentes"] = copy.deepcopy(g["codigos_componentes"])
    return {"efectiva": efectiva, "conflictos": conflictos, "es_propuesta": False, "avisos": unir_avisos(avisos)}


def _con_fuente(origen_dato):
    return _dict(origen_dato).get("tipo") in _CON_FUENTE


def indicadores(efectiva: dict) -> dict:
    """Resumen para la tira del encabezado. «Con fuente» = origen prueba, documento o declarado con valor;
    `editado` y `pendiente` nunca cuentan."""
    e = _dict(efectiva)
    areas, listas = _dict(e.get("areas")), _dict(e.get("listas"))
    total = con_fuente = 0
    for clave, spec in esquema.catalogo()["campos"].items():
        if not spec["editable"]:
            continue
        a, k = clave.split(".")
        dato = _dict(_dict(areas.get(a)).get(k))
        total += 1
        if _con_fuente(dato.get("origen")) and not _vacio(dato.get("valor")):
            con_fuente += 1
    for filas in listas.values():
        for fila in _lista(filas):
            total += 1
            if isinstance(fila, dict) and _con_fuente(fila.get("origen")) and not esquema.es_pendiente(fila):
                con_fuente += 1

    def dato(a, k):
        d = _dict(_dict(areas.get(a)).get(k))
        return {"valor": d.get("valor"), "origen": d.get("origen") or origen("pendiente")}

    return {"categoria_gamp": dato("identificacion", "categoria_gamp"),
            "criticidad_gxp": dato("identificacion", "criticidad_gxp"),
            "version_validada": dato("identificacion", "version_sistema"),
            "proxima_revision": {"valor": None, "origen": origen("pendiente")},
            "origen": {"con_fuente": con_fuente, "total": total}}
