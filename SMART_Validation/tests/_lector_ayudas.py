"""Ayudas compartidas por las pruebas del lector (entrada y reduccion). Todo el texto es inventado."""
import bisect

RELLENO = ("lorem ipsum dolor sit amet consectetur", 10)


def pag(n, *lineas):
    return {"n": n, "lineas": [{"t": t, "h": h} for t, h in lineas]}


def doc(*paginas, marcadores=()):
    return {"paginas": list(paginas), "marcadores": [dict(m) for m in marcadores]}


def relleno(k):
    return [RELLENO] * k


def marcador(titulo, pagina, nivel=0):
    return {"titulo": titulo, "pagina": pagina, "nivel": nivel}


def cuerpo_de(n_caracteres, extra=()):
    """Lineas de cuerpo sin palabras clave que suman alrededor de n_caracteres, mas las lineas `extra` (texto, h)."""
    linea = ("lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod", 10)
    k = max(1, n_caracteres // (len(linea[0]) + 1))
    return list(extra) + [linea] * k


def posiciones(entrada):
    """Todas las posiciones (pagina, linea) existentes de la entrada, en orden."""
    return [(p["n"], i) for p in entrada["paginas"] for i in range(len(p["lineas"]))]


def lineas_de_seccion(entrada, s):
    """Textos de las lineas incluidas en la seccion (desde inclusive, hasta exclusivo)."""
    d = (s["desde"]["pagina"], s["desde"]["linea"])
    h = (s["hasta"]["pagina"], s["hasta"]["linea"])
    return [entrada["paginas"][n - 1]["lineas"][i]["t"] for n, i in posiciones(entrada) if d <= (n, i) < h]


def cubre_todas_las_lineas_una_vez_y_en_orden(r, entrada):
    pos = posiciones(entrada)
    secs = r["secciones"]
    if not pos:
        return secs == []
    if not secs:
        return False
    n_paginas = len(entrada["paginas"])
    desdes = [(s["desde"]["pagina"], s["desde"]["linea"]) for s in secs]
    hastas = [(s["hasta"]["pagina"], s["hasta"]["linea"]) for s in secs]
    if desdes[0] != pos[0] or hastas[-1] != (n_paginas + 1, 0):
        return False
    if any(hastas[i] != desdes[i + 1] for i in range(len(secs) - 1)):
        return False
    if any(not d < h for d, h in zip(desdes, hastas)):
        return False
    if any(d not in set(pos) for d in desdes):
        return False
    cuenta = 0
    for d, h in zip(desdes, hastas):
        cuenta += bisect.bisect_left(pos, h) - bisect.bisect_left(pos, d)
    return cuenta == len(pos)


def mayor_pagina(entrada):
    return max(len("\n".join(l["t"] for l in p["lineas"] if l["t"])) for p in entrada["paginas"])


_FRASES = ["lorem ipsum dolor sit amet consectetur", "instalación del servidor", "pruebas de aceptación", "1", "2.3",
           "2.3 Usuarios del sistema", "Manual de ayuda", "usuarios y roles", "notas de la versión", "Índice general",
           "3 Funcionalidades principales", "ocurre algo en la nube ....... 14", "texto común de un párrafo largo de ejemplo",
           "", "Página 3", "inteligencia artificial", "respaldo y restauración", "Aviso legal", "Anexo", "a"]
_ALTURAS = [9, 10, 11, 14, 16]


def doc_aleatorio(rnd):
    """Cuerpo valido de 1 a 40 paginas con formas raras. Devuelve (cuerpo, N)."""
    n = rnd.randint(1, 40)
    vacias = set(rnd.sample(range(1, n + 1), rnd.randint(0, n // 5)))   # a lo sumo el 20 %: no dispara «escaneado»
    paginas = []
    for i in range(1, n + 1):
        if i in vacias:
            paginas.append(pag(i))
            continue
        lineas = [("lorem ipsum dolor sit amet consectetur", 10)] * rnd.randint(1, 6)
        for _ in range(rnd.randint(0, 30)):
            lineas.append((rnd.choice(_FRASES), rnd.choice(_ALTURAS)))
        if rnd.random() < 0.5:
            lineas.insert(0, ("Manual de ayuda", 14))      # encabezado repetido
        rnd.shuffle(lineas)
        paginas.append(pag(i, *lineas))
    marcadores = [marcador(rnd.choice(_FRASES), rnd.randint(1, n), rnd.randint(0, 4)) for _ in range(rnd.randint(0, 6))]
    return doc(*paginas, marcadores=marcadores), n
