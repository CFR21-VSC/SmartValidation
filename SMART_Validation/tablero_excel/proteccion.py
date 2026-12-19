"""Proteccion del libro: contrasena al azar que no se guarda, proteccion de cada hoja y de la estructura del libro.

La clave se genera en cada emision con `secrets`, se usa una sola vez para calcular el hash de proteccion (SHA-512
con sal y 100.000 vueltas, el esquema moderno de Excel) y se descarta: no se devuelve, no se registra, no se escribe
en ningun archivo. Nadie la conoce.

IMPORTANTE (honestidad): la proteccion de hojas de Excel evita la edicion accidental o casual. NO es cifrado ni firma:
un programa puede abrir el archivo y quitar la proteccion. Por eso la emision registra la huella SHA-256 del archivo
en la auditoria (emision.py), que es lo que permite comprobar despues que el archivo no fue alterado.
"""
import base64
import hashlib
import secrets
import struct

from openpyxl.workbook.protection import WorkbookProtection
from openpyxl.worksheet.protection import SheetProtection

VUELTAS = 100_000


def generar_clave():
    """Contrasena al azar de 192 bits. Se usa y se descarta."""
    return secrets.token_urlsafe(24)


def calcular_hash(clave, sal, vueltas=VUELTAS):
    """Hash SHA-512 de proteccion de Excel (ECMA-376, Parte 4, 14.7.1): H0 = SHA512(sal + clave UTF-16LE),
    Hn = SHA512(Hn-1 + n en 4 bytes little-endian)."""
    h = hashlib.sha512(sal + clave.encode("utf-16-le")).digest()
    for i in range(vueltas):
        h = hashlib.sha512(h + struct.pack("<I", i)).digest()
    return base64.b64encode(h).decode("ascii")


def proteger(wb, clave):
    """Protege todas las hojas y la estructura del libro con `clave`. Permite seleccionar celdas y usar el filtro
    automatico. No permite editar, insertar, borrar, ordenar, ocultar filas o columnas ni cambiar su ancho (en Excel,
    el ancho y el ocultar comparten el mismo permiso; se bloquean los dos)."""
    sal = secrets.token_bytes(16)
    hash_b64 = calcular_hash(clave, sal)
    sal_b64 = base64.b64encode(sal).decode("ascii")
    for ws in wb.worksheets:
        ws.protection = SheetProtection(
            sheet=True, objects=True, scenarios=True,
            formatCells=True, formatColumns=True, formatRows=True,
            insertColumns=True, insertRows=True, insertHyperlinks=True,
            deleteColumns=True, deleteRows=True,
            selectLockedCells=False, selectUnlockedCells=False,
            sort=True, autoFilter=False, pivotTables=True,
            algorithmName="SHA-512", hashValue=hash_b64, saltValue=sal_b64, spinCount=VUELTAS)
    wb.security = WorkbookProtection(
        lockStructure=True, lockWindows=False,
        workbookAlgorithmName="SHA-512", workbookHashValue=hash_b64, workbookSaltValue=sal_b64, workbookSpinCount=VUELTAS)
