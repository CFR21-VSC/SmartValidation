"""Reduccion determinista del texto de un manual (lector, etapa 1): parte el manual en secciones, puntua cada una con
palabras clave versionadas (lector_palabras.json) y propone cuales mandar al modelo. Sin modelo, sin red, sin reloj.

Entrada: la salida de lector_entrada.validar. Trabaja sobre una lista plana de lineas (los indices son los recibidos), con
sumas acumuladas: nada es cuadratico en el total de lineas y no hay expresiones regulares con retroceso. Misma entrada,
misma salida, byte a byte. La salida lleva posiciones, titulos y numeros del documento; nunca el cuerpo de las lineas.
"""
import json
import os
import re
import unicodedata
from bisect import bisect_right
from functools import lru_cache

from . import versiones

VERSION_LEGIBLE = "L-RED-0.1"
TOPE_CARACTERES, MINIMO_POR_APARTADO, MAX_SECCION = 60000, 5000, 15000
PAGINAS_SIEMPRE, BLOQUE_PAGINAS, CASI_VACIA = 2, 5, 200
PESO_TITULO, PESO_CUERPO, PUNTAJE_MIN = 3, 1, 3
MAX_SECCIONES = 2000                    # por encima, esa particion no sirve y se pasa a la siguiente
MIN_TITULOS = 3                         # titulos o marcadores necesarios para usar esa particion
APARTADOS = ("que_hace", "como", "donde", "quien", "conexiones", "pruebas", "version", "ia", "gestion")
APARTADOS_CON_RESERVA = APARTADOS[:6]
MOTIVOS = ("sin_palabras", "indice_o_legal", "casi_vacia", "tope")
AVISO_SIN_TITULOS = ("Este manual no tiene títulos reconocibles: se partió cada 5 páginas. "
                     "Revisá la selección con más cuidado.")
AVISO_SIN_PUNTAJE = "No encontré secciones que hablen de lo que la ficha necesita. Elegí a mano."

MAX_TITULO = 120
NIVEL_MARCADOR_MAX = 2                  # niveles 0-based 0..2 (los tres primeros)
CLAVE_MARCADOR = 30
MIN_LINEAS_FORMA_INDICE = 5

_DIR = os.path.dirname(os.path.abspath(__file__))
_RUTA_PALABRAS = os.path.join(_DIR, "lector_palabras.json")
_RUTA_ENTRADA = os.path.join(_DIR, "lector_entrada.py")
_RUTA_REDUCCION = os.path.join(_DIR, "lector_reduccion.py")

_RE_NUM = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(\S.*)$", re.ASCII)   # acotada: sin retroceso
_RE_PAGINA = re.compile(r"(?:pagina|página|page)\s+\d", re.ASCII | re.IGNORECASE)
_RE_TOKEN = re.compile(r"[0-9a-z]+")
_ALNUM = frozenset("0123456789abcdefghijklmnopqrstuvwxyz")
_DIGITOS = frozenset("0123456789")


def _leer(ruta: str) -> str:
    with open(ruta, encoding="utf-8") as f:
        return f.read()


@lru_cache(maxsize=1)
def huella() -> str:
    return versiones.huella_texto(_leer(_RUTA_PALABRAS) + _leer(_RUTA_ENTRADA) + _leer(_RUTA_REDUCCION))


def version() -> dict:
    return versiones.pieza(VERSION_LEGIBLE, huella())    # huella() se calcula una vez por proceso


def _plegar(s: str) -> str:
    """Minusculas y sin acentos (NFKD sin marcas combinantes, casefold)."""
    if s.isascii():
        return s.lower()
    d = unicodedata.normalize("NFKD", s)
    return "".join(c for c in d if not unicodedata.combining(c)).casefold()


class _Palabras:
    def __init__(self, datos: dict):
        self.simples: dict[str, tuple] = {}      # palabra -> indices de apartado
        self.frases: dict[str, list] = {}        # primera palabra -> [(indice de apartado, frase)]
        simples: dict[str, list] = {}
        for ai, nombre in enumerate(APARTADOS):
            for crudo in datos["apartados"][nombre]:
                p = _plegar(crudo).strip()
                if " " in p:
                    par = (ai, p)
                    lista = self.frases.setdefault(p.split(" ", 1)[0], [])
                    if par not in lista:
                        lista.append(par)
                elif ai not in simples.setdefault(p, []):
                    simples[p].append(ai)
        self.simples = {k: tuple(v) for k, v in simples.items()}
        excluir = [_plegar(f).strip() for f in datos["excluir_titulos"]]
        self.excluir_igual = frozenset(excluir)
        self.excluir_prefijo = tuple(f for f in excluir if " " in f)


@lru_cache(maxsize=1)
def _palabras() -> _Palabras:
    return _Palabras(json.loads(_leer(_RUTA_PALABRAS)))


def _separar_numero(texto: str):
    m = _RE_NUM.match(texto)
    if m:
        return m.group(1), m.group(2)
    return None, texto


def _contiene(texto: str, frase: str) -> bool:
    """La frase aparece con bordes (?<![0-9a-z])frase(?![0-9a-z]); busqueda lineal por str.find."""
    ini = 0
    n = len(texto)
    while True:
        i = texto.find(frase, ini)
        if i < 0:
            return False
        antes = texto[i - 1] if i > 0 else " "
        fin = i + len(frase)
        despues = texto[fin] if fin < n else " "
        if antes not in _ALNUM and despues not in _ALNUM:
            return True
        ini = i + 1


def _termina_en_numero(t: str) -> bool:
    """Equivale a re.search(r'(\\.{2,}|\\s)\\d{1,4}$', t) pero sin expresiones regulares (lineal)."""
    i = len(t)
    j = i
    while j > 0 and i - j < 5 and t[j - 1] in _DIGITOS:
        j -= 1
    d = i - j
    if d < 1 or d > 4 or j == 0:
        return False
    previo = t[j - 1]
    return previo.isspace() or (previo == "." and j >= 2 and t[j - 2] == ".")


def _con_guia_de_indice(t: str) -> bool:
    """Termina en numero de pagina (1 a 4 cifras) precedido por una guia de 3 o mas puntos (seguidos, separados por
    espacios o como «…»). Recorrido lineal desde el final, sin expresiones regulares."""
    j = len(t)
    while j > 0 and len(t) - j < 5 and t[j - 1] in _DIGITOS:
        j -= 1
    if not 1 <= len(t) - j <= 4:
        return False
    guia = 0
    while j > 0 and t[j - 1] in ". …":
        j -= 1
        c = t[j]
        guia += 1 if c == "." else 3 if c == "…" else 0
    return guia >= 3


class _Sec:
    __slots__ = ("g0", "g1", "titulo", "base", "numero", "fuente", "nlin", "car", "siempre", "motivo", "sc", "puntaje", "elegida", "i")

    def __init__(self, g0, g1, titulo, numero, fuente, nlin):
        self.g0, self.g1, self.titulo, self.base, self.numero, self.fuente, self.nlin = g0, g1, titulo, titulo, numero, fuente, nlin


def reducir(entrada: dict) -> dict:
    pal = _palabras()
    paginas = entrada["paginas"]
    n = len(paginas)

    # ---- lista plana de lineas: los indices de linea son los recibidos
    textos: list[str] = []
    alturas: list[float] = []
    off: list[int] = []                      # off[p-1] = primera linea de la pagina p; off[n] = total
    for p in paginas:
        off.append(len(textos))
        for l in p["lineas"]:
            textos.append(l["t"])
            alturas.append(l["h"])
    total = len(textos)
    off.append(total)

    def pagina_de(g: int) -> int:            # indice (0-based) de la pagina que contiene la linea g
        return bisect_right(off, g) - 1

    def pos(g: int) -> dict:
        if g >= total:
            return {"pagina": n + 1, "linea": 0}
        pi = pagina_de(g)
        return {"pagina": pi + 1, "linea": g - off[pi]}

    ps_len = [0] * (total + 1)
    ps_cnt = [0] * (total + 1)
    for g, t in enumerate(textos):
        ps_len[g + 1] = ps_len[g] + len(t)
        ps_cnt[g + 1] = ps_cnt[g] + (1 if t else 0)

    def caracteres(a: int, b: int) -> int:   # len("\n".join(lineas no vacias))
        return ps_len[b] - ps_len[a] + max(ps_cnt[b] - ps_cnt[a] - 1, 0)

    plegadas = [_plegar(t) if t else "" for t in textos]

    # ---- tamano del cuerpo y encabezados repetidos
    por_altura: dict[float, int] = {}
    for t, h in zip(textos, alturas):
        if t:
            hr = round(h * 2) / 2                 # el redondeo a 0,5 solo sirve para hallar el tamano del cuerpo
            por_altura[hr] = por_altura.get(hr, 0) + len(t)
    cuerpo = min(por_altura, key=lambda h: (-por_altura[h], h)) if por_altura else 10.0
    vistos: dict[str, list] = {}
    for pi in range(n):
        for g in range(off[pi], off[pi + 1]):
            t = textos[g]
            if t and len(t) <= MAX_TITULO:
                e = vistos.get(t.lower())
                if e is None:
                    vistos[t.lower()] = [pi, 1]
                elif e[0] != pi:
                    e[0] = pi
                    e[1] += 1
    repetidos = frozenset(k for k, e in vistos.items() if e[1] >= 3)

    def es_titulo(g: int) -> bool:
        t = textos[g]
        if not 3 <= len(t) <= MAX_TITULO or t[-1] in ".,;" or not any(c.isalpha() for c in t):
            return False
        k = t.lower()
        if k in repetidos or _RE_PAGINA.match(k) or _con_guia_de_indice(t):     # encabezado repetido, «Página N» o linea de indice
            return False
        h = alturas[g]
        m = _RE_NUM.match(t)
        if m:
            resto = m.group(2)
            if resto[0].isalpha() and len(resto.split()) <= 12 and h >= (cuerpo if "." in m.group(1) else cuerpo + 0.5):
                return True
        return h >= 1.15 * cuerpo

    # ---- particion: marcadores > lineas titulo > bloques
    avisos = []
    inicios = _inicios_por_marcadores(entrada["marcadores"], off, total, plegadas)
    particion = "marcadores"
    if not _cabe(inicios):
        inicios = _inicios_por_titulos(n, off, textos, alturas, es_titulo)
        particion = "titulos"
    if not _cabe(inicios):
        inicios = _inicios_por_bloques(n, off, total)
        particion = "bloques"
        avisos.append({"codigo": "sin_titulos", "mensaje": AVISO_SIN_TITULOS})

    secs: list[_Sec] = []
    if inicios and inicios[0][0] > 0:
        secs.append(_Sec(0, inicios[0][0], "Comienzo del documento", None, False, 0))
    for k, (g, titulo, numero, fuente, nlin) in enumerate(inicios):
        secs.append(_Sec(g, inicios[k + 1][0] if k + 1 < len(inicios) else total, titulo, numero, fuente, nlin))

    # ---- corte forzado en la pagina 3
    corte = off[PAGINAS_SIEMPRE] if n > PAGINAS_SIEMPRE else total
    cortadas: list[_Sec] = []
    for s in secs:
        if s.g0 < corte < s.g1:
            segunda = _Sec(corte, s.g1, s.titulo + " (continúa)", s.numero, s.fuente, 0)
            segunda.base = s.base
            s.g1 = corte
            cortadas += [s, segunda]
        else:
            cortadas.append(s)

    # ---- secciones largas: se parten en limites de pagina
    finales: list[_Sec] = []
    for s in cortadas:
        if caracteres(s.g0, s.g1) <= MAX_SECCION:
            finales.append(s)
            continue
        partes = []
        ini = fin = None
        for pi in range(pagina_de(s.g0), pagina_de(s.g1 - 1) + 1):
            a, b = max(s.g0, off[pi]), min(s.g1, off[pi + 1])
            if a >= b:
                continue
            if ini is None:
                ini, fin = a, b
            elif caracteres(ini, b) <= MAX_SECCION:
                fin = b
            else:
                partes.append((ini, fin))
                ini, fin = a, b
        partes.append((ini, fin))
        for k, (a, b) in enumerate(partes, start=1):
            titulo = s.titulo if len(partes) == 1 else f"{s.titulo} (parte {k} de {len(partes)})"
            parte = _Sec(a, b, titulo, s.numero, s.fuente, s.nlin if k == 1 else 0)
            parte.base = s.base
            finales.append(parte)

    # ---- caracteres, exclusiones y puntaje
    for i, s in enumerate(finales):
        s.i = i
        s.car = caracteres(s.g0, s.g1)
        s.siempre = s.g1 <= corte
        s.motivo = None
        if not s.siempre:
            tit = _plegar(s.base).strip()
            if (tit in pal.excluir_igual or any(tit.startswith(f) for f in pal.excluir_prefijo)
                    or _forma_de_indice(textos, s.g0, s.g1)):
                s.motivo = "indice_o_legal"                 # antes que casi_vacia: un aviso legal corto sigue siendo legal
            elif s.car < CASI_VACIA:
                s.motivo = "casi_vacia"
        titulo_f = _plegar(s.base) if s.fuente else ""
        cuerpo_f = "\n".join(plegadas[s.g0 + s.nlin:s.g1])
        s.sc = _puntuar(titulo_f, cuerpo_f, pal)
        s.puntaje = sum(s.sc)

    _seleccionar(finales)
    if finales and any(not s.siempre for s in finales) and all(s.puntaje < PUNTAJE_MIN for s in finales if not s.siempre):
        avisos.append({"codigo": "sin_puntaje", "mensaje": AVISO_SIN_PUNTAJE})

    salida = []
    descartadas = {m: 0 for m in MOTIVOS}
    for i, s in enumerate(finales):
        hasta = pos(s.g1)
        if s.motivo:
            descartadas[s.motivo] += 1
        orden = sorted((a for a in range(len(APARTADOS)) if s.sc[a] > 0), key=lambda a: (-s.sc[a], a))
        nombres = [APARTADOS[a] for a in orden]
        salida.append({
            "id": f"s{i + 1:03d}", "numero": s.numero, "titulo": s.titulo,
            "pagina_desde": pagina_de(s.g0) + 1, "pagina_hasta": pagina_de(s.g1 - 1) + 1,
            "desde": pos(s.g0), "hasta": hasta, "caracteres": s.car, "puntaje": s.puntaje,
            "apartados": nombres, "apartado_principal": nombres[0] if nombres else None,
            "elegida": s.elegida, "siempre": s.siempre, "motivo": s.motivo})
    return {
        "version_reduccion": version(),
        "tope_caracteres": TOPE_CARACTERES,
        "particion": particion,
        "avisos": avisos,
        "paginas_sin_texto": [p["n"] for p in paginas if not p["con_texto"]],
        "secciones": salida,
        "resumen": {"total": len(finales), "elegidas": sum(1 for s in finales if s.elegida),
                    "caracteres_elegidos": sum(s.car for s in finales if s.elegida), "descartadas": descartadas},
    }


def _cabe(inicios) -> bool:
    """Una particion sirve si tiene al menos MIN_TITULOS comienzos y, contando el preambulo («Comienzo del documento»,
    que se agrega si el primer titulo no abre el texto), no supera MAX_SECCIONES."""
    preambulo = 1 if inicios and inicios[0][0] > 0 else 0
    return MIN_TITULOS <= len(inicios) and len(inicios) + preambulo <= MAX_SECCIONES


def _inicios_por_marcadores(marcadores, off, total, plegadas):
    """[(g, titulo, numero, fuente, nlin)] ordenados por g; comienzos repetidos se unen (queda el primer titulo)."""
    por_g: dict[int, tuple] = {}
    for m in marcadores:
        if m["nivel"] > NIVEL_MARCADOR_MAX or not m["titulo"]:
            continue
        pi = m["pagina"] - 1
        a, b = off[pi], off[pi + 1]
        clave = _plegar(m["titulo"])[:CLAVE_MARCADOR]
        g, nlin = a, 0
        for k in range(a, b):
            if plegadas[k] and plegadas[k].startswith(clave):
                g, nlin = k, 1
                break
        if g >= total or g in por_g:
            continue
        numero, titulo = _separar_numero(m["titulo"])
        por_g[g] = (g, titulo, numero, True, nlin)
    return [por_g[g] for g in sorted(por_g)]


def _inicios_por_titulos(n, off, textos, alturas, es_titulo):
    inicios: list[list] = []
    ultimo = -2
    for pi in range(n):
        for g in range(off[pi], off[pi + 1]):
            if not es_titulo(g):
                continue
            if ultimo == g - 1 and g > off[pi] and alturas[g] == alturas[g - 1]:       # misma pagina, mismo tamano: un solo titulo
                s = inicios[-1]
                if len(s[1]) < MAX_TITULO:
                    s[1] = (s[1] + " " + textos[g])[:MAX_TITULO]
                s[4] += 1
            else:
                numero, titulo = _separar_numero(textos[g])
                inicios.append([g, titulo[:MAX_TITULO], numero, True, 1])
                if len(inicios) > MAX_SECCIONES:             # demasiados: esta particion no sirve; se corta el trabajo
                    return [tuple(s) for s in inicios]
            ultimo = g
    return [tuple(s) for s in inicios]


def _inicios_por_bloques(n, off, total):
    bloques = [(1, min(PAGINAS_SIEMPRE, n))]
    p = PAGINAS_SIEMPRE + 1
    while p <= n:
        b = min(p + BLOQUE_PAGINAS - 1, n)
        bloques.append((p, b))
        p = b + 1
    inicios = []
    vistos = set()
    for a, b in bloques:
        g = off[a - 1]
        if g >= total or g in vistos:
            continue
        vistos.add(g)
        inicios.append((g, f"Páginas {a} a {b}", None, False, 0))
    return inicios


def _forma_de_indice(textos, a, b) -> bool:
    """Cinco o mas lineas no vacias y al menos la mitad termina en «..... 12» o « 12»."""
    no_vacias = con_numero = 0
    for g in range(a, b):
        t = textos[g]
        if t:
            no_vacias += 1
            if _termina_en_numero(t):
                con_numero += 1
    return no_vacias >= MIN_LINEAS_FORMA_INDICE and con_numero * 2 >= no_vacias


def _puntuar(titulo_f: str, cuerpo_f: str, pal: _Palabras) -> list:
    sc = [0] * len(APARTADOS)
    for texto, peso in ((titulo_f, PESO_TITULO), (cuerpo_f, PESO_CUERPO)):
        if not texto:
            continue
        for tk in set(_RE_TOKEN.findall(texto)):       # presencia, no cantidad; el orden del conjunto no cambia la suma
            for ai in pal.simples.get(tk, ()):
                sc[ai] += peso
            for ai, frase in pal.frases.get(tk, ()):
                if _contiene(texto, frase):
                    sc[ai] += peso
    return sc


def _seleccionar(secs: list) -> None:
    """El tope cuenta todo lo elegido y las «siempre» entran primero: nunca se supera max(TOPE, suma de las «siempre»)."""
    usado = 0
    for s in secs:
        s.elegida = s.siempre
        if s.siempre:
            usado += s.car
    candidatas = [s for s in secs if not s.siempre and s.motivo is None and s.puntaje >= PUNTAJE_MIN]
    for ai in range(len(APARTADOS_CON_RESERVA)):
        reservado = 0
        for s in sorted((c for c in candidatas if c.sc[ai] > 0), key=lambda c: (-c.sc[ai], c.i)):
            if reservado >= MINIMO_POR_APARTADO:
                break
            if not s.elegida and usado + s.car <= TOPE_CARACTERES:
                s.elegida = True
                usado += s.car
                reservado += s.car
    for s in sorted(candidatas, key=lambda c: (-c.puntaje, c.i)):
        if not s.elegida and usado + s.car <= TOPE_CARACTERES:
            s.elegida = True
            usado += s.car
    for s in secs:
        if s.elegida:
            s.motivo = None
        elif s.motivo is None:
            s.motivo = "tope" if s.puntaje >= PUNTAJE_MIN else "sin_palabras"
