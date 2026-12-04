"""
sanitize.py — Quita el carácter NUL de los textos de los cuerpos JSON, en un único lugar.

PostgreSQL rechaza el NUL (U+0000) en cualquier TEXT ("A string literal cannot contain NUL"), y eso
terminaba en un error interno (500) ante, por ejemplo, un nombre o un comentario con ese carácter.
SQLite lo acepta y lo guarda, así que además queda basura invisible. Se elimina antes de que llegue a
cualquier ruta, para todo cuerpo `application/json`; multipart, binarios y cualquier otro tipo de contenido
pasan sin tocarse.

Trabaja sobre el texto JSON: el NUL viaja como la secuencia backslash + u0000. Una barra invertida escapada
(dos barras) seguida del texto u0000 es un backslash literal y no un NUL: se conserva.
"""
import re

# Cuenta las barras invertidas que preceden: con cantidad par, la `\u0000` es un escape real.
_BS = re.escape(bytes([92]))  # una barra invertida literal, ya escapada para regex
_NUL_ESCAPE = re.compile(b"(?<!" + _BS + b")((?:" + _BS + _BS + b")*)" + _BS + b"u0000")


def quitar_nul(cuerpo: bytes) -> bytes:
    if b"u0000" not in cuerpo:
        return cuerpo
    return _NUL_ESCAPE.sub(rb"\1", cuerpo)


class QuitarNulJSON:
    """Middleware ASGI puro: reescribe el cuerpo (y Content-Length) solo si es JSON y contiene un NUL."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        # Mismo criterio que el framework para leer el cuerpo como JSON: el PRIMER content-type y cualquier subtipo
        # json (application/json, application/vnd.api+json...). Con un criterio mas angosto el NUL pasaba de largo.
        tipo = None
        for nombre, valor in scope.get("headers", []):
            if nombre == b"content-type" and tipo is None:
                tipo = valor.lower()
        if tipo is None or b"json" not in tipo.split(b";")[0]:
            await self.app(scope, receive, send)
            return

        trozos: list[bytes] = []
        while True:
            mensaje = await receive()
            if mensaje["type"] != "http.request":  # desconexión antes de terminar el cuerpo
                await self.app(scope, receive, send)
                return
            trozos.append(mensaje.get("body", b""))
            if not mensaje.get("more_body", False):
                break
        cuerpo = quitar_nul(b"".join(trozos))
        scope = dict(scope)
        scope["headers"] = [(n, str(len(cuerpo)).encode() if n == b"content-length" else v)
                            for n, v in scope["headers"]]
        entregado = False

        async def recibir():
            nonlocal entregado
            if not entregado:
                entregado = True
                return {"type": "http.request", "body": cuerpo, "more_body": False}
            return await receive()

        await self.app(scope, recibir, send)
