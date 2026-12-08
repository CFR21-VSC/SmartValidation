"""
Espera de "servidor de prueba listo" para los arneses de Python.

Por que existe: en Windows, server.py abre su puerto con SO_REUSEADDR y NO falla si otro proceso ya escucha en ese
puerto (queda vivo, con su propia base, pero las conexiones van al otro). Si el puerto elegido lo ganó el servidor de
otra corrida en paralelo, `/health` responde 200 desde ESE servidor, el arnés siembra en una base que el suyo todavía
no creó ("no such table: users") o le pega a un servidor con otra configuración (401 en vez de 403).

Listo = (1) el proceso sigue vivo, (2) /health responde 200, (3) la tabla `users` existe en la base propia y
(4) en ese puerto escucha UN solo proceso. Si hay otro oyente, lanza `PuertoOcupado` y el llamador reintenta con otro
puerto. Si algo no se cumple a tiempo, el error trae el final del log del servidor.
"""
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import requests


class PuertoOcupado(RuntimeError):
    """Otro proceso escucha en el mismo puerto: hay que reintentar con otro."""


def oyentes(puerto):
    """PIDs que escuchan en `puerto` (netstat). None si no se puede saber (fuera de Windows)."""
    if sys.platform != "win32":
        return None
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    pids = set()
    for linea in out.splitlines():
        m = re.match(r"\s*TCP\s+\S+:(\d+)\s+\S+:0\s+\S+\s+(\d+)\s*$", linea)
        if m and int(m.group(1)) == puerto:
            pids.add(int(m.group(2)))
    return pids


def _descendientes(pid):
    """PIDs hijos (a cualquier nivel) de `pid`. En Windows el python del venv puede lanzar al verdadero como hijo."""
    if sys.platform != "win32":
        return set()
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_char * 260)]

    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k.CreateToolhelp32Snapshot(0x2, 0)       # TH32CS_SNAPPROCESS
    pares = []
    try:
        e = PROCESSENTRY32()
        e.dwSize = ctypes.sizeof(PROCESSENTRY32)
        ok = k.Process32First(snap, ctypes.byref(e))
        while ok:
            pares.append((e.th32ProcessID, e.th32ParentProcessID))
            ok = k.Process32Next(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    hijos, nuevos = set(), {pid}
    while nuevos:
        nuevos = {h for h, p in pares if p in nuevos and h not in hijos and h != pid}
        hijos |= nuevos
    return hijos


def _tabla_users_existe(db_path):
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1)
        try:
            con.execute("SELECT 1 FROM users LIMIT 1")
            return True
        finally:
            con.close()
    except sqlite3.Error:
        return False


def _termino(proc, puerto, log_path, antes_de):
    """El servidor murio antes de estar listo. Si fue porque otro proceso le gano el puerto (el sistema operativo
    rechazo su bind), es el mismo caso que "dos oyentes": se reintenta con otro puerto. Vale en las dos esperas: el
    servidor ajeno puede ganar la carrera entre elegir el puerto y abrirlo en cualquier momento."""
    cola = _cola(log_path)
    if "No se pudo abrir el puerto" in cola:
        raise PuertoOcupado(f"el puerto {puerto} ya estaba tomado por otro proceso")
    raise RuntimeError(f"server.py terminó antes de {antes_de} (código {proc.returncode}):\n" + cola)


def esperar_listo(proc, base, puerto, db_path, log_path, timeout=45):
    """Bloquea hasta que el servidor de prueba esta listo para sembrar. Ver el encabezado del archivo."""
    fin = time.time() + timeout
    ultimo = "sin respuesta"
    while time.time() < fin:
        if proc.poll() is not None:
            _termino(proc, puerto, log_path, "estar listo")
        try:
            if requests.get(f"{base}/health", timeout=1).status_code == 200:
                if db_path is None or _tabla_users_existe(db_path):
                    break
                ultimo = "/health responde pero la tabla users todavía no existe en la base propia"
            else:
                ultimo = "/health no devolvió 200"
        except requests.RequestException as e:
            ultimo = f"/health: {type(e).__name__}"
        time.sleep(0.2)
    else:
        raise RuntimeError(f"server.py no estuvo listo en {timeout}s ({ultimo}):\n" + _cola(log_path))
    # El servidor propio abre el puerto DESPUES de armar la base; si un ajeno ya contestaba /health, hay que esperar a que
    # el propio aparezca entre los oyentes para saber si comparte el puerto con otro.
    while time.time() < fin:
        if proc.poll() is not None:
            _termino(proc, puerto, log_path, "abrir el puerto")
        estado = estado_puerto(proc.pid, puerto)
        if estado == "propio" or estado == "sin_netstat":
            return                      # sin netstat (no es Windows): alli un puerto ocupado hace fallar al servidor
        if estado == "compartido" or estado == "ajeno":
            raise PuertoOcupado(f"el puerto {puerto} lo atiende otro proceso ({estado}): "
                                "las conexiones pueden ir a un servidor ajeno")
        time.sleep(0.2)
    raise RuntimeError(f"server.py no abrió el puerto {puerto} en {timeout}s:\n" + _cola(log_path))


def estado_puerto(pid, puerto):
    """Quien escucha en `puerto` respecto del proceso `pid` (y sus hijos):
    'nadie' (todavia no abrio), 'propio' (solo el), 'compartido' (el y otro), 'ajeno' (solo otro), 'sin_netstat'."""
    pids = oyentes(puerto)
    if pids is None:
        return "sin_netstat"
    propios = {pid} | _descendientes(pid)
    if not pids:
        return "nadie"
    if pids <= propios:
        return "propio"
    return "compartido" if pids & propios else "ajeno"


def _cola(log_path, n=1500):
    try:
        return Path(log_path).read_text(encoding="utf-8", errors="replace")[-n:]
    except OSError:
        return "(sin log)"


if __name__ == "__main__":
    # Uso (desde los arneses de Node): python _arranque.py <pid> <puerto>  ->  imprime nadie|propio|compartido|ajeno
    print(estado_puerto(int(sys.argv[1]), int(sys.argv[2])))
