"""Genera tests/datos/frases_reservadas.sha256 desde las carpetas de casos del banco (fuera del repo).

Uso:  python tests/_generar_frases_reservadas.py <carpeta_de_casos> [<otra_carpeta> ...] [--extra archivo.txt] [--agregar]
Lee todo el texto de los .json y los .txt/.md de esas carpetas (cada valor de texto de los JSON; no las claves), saca los trigramas
normalizados con al menos dos palabras de contenido y guarda solo sus huellas SHA-256 (12 hex), una por linea y ordenadas. Con --agregar suma
a las que ya hay; sin ella reemplaza el archivo. `--extra` suma las frases de un archivo de texto (una frase por linea) para casos puntuales.
No escribe ni imprime texto de los casos."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _frases_reservadas as fr  # noqa: E402


def _cadenas(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _cadenas(v)
    elif isinstance(x, list):
        for v in x:
            yield from _cadenas(v)


def main(argv) -> int:
    agregar = "--agregar" in argv
    extras = [argv[i + 1] for i, a in enumerate(argv) if a == "--extra" and i + 1 < len(argv)]
    carpetas = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--extra")]
    if not carpetas and not extras:
        print(__doc__)
        return 2
    hs = fr.cargar() if agregar else set()
    for base in carpetas:
        for raiz, _d, archivos in os.walk(base):
            for n in archivos:
                ruta = os.path.join(raiz, n)
                if n.endswith(".json"):
                    with open(ruta, encoding="utf-8") as f:
                        for c in _cadenas(json.load(f)):
                            hs |= fr.huellas_de(c)
                elif n.endswith((".txt", ".md")):
                    with open(ruta, encoding="utf-8") as f:
                        hs |= fr.huellas_de(f.read())
    for ruta in extras:
        with open(ruta, encoding="utf-8") as f:
            for linea in f:
                hs |= fr.huellas_de(linea)
    os.makedirs(os.path.dirname(fr.RUTA_HUELLAS), exist_ok=True)
    with open(fr.RUTA_HUELLAS, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(sorted(hs)) + "\n")
    print(f"{len(hs)} huellas en {fr.RUTA_HUELLAS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
