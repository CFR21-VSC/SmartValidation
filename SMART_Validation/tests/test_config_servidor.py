"""sv/config.py (etapa 2, paso S2): el `.env` se carga primero, `ROOT_DIR` apunta a SMART_Validation/ y los
indicadores parcheables viven solo en el dueño."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from _imagen_docker import copiar_imagen, entorno_limpio

SV_DIR = Path(__file__).resolve().parent.parent


def _correr(workdir, codigo, tmp_path, **extra):
    datos = tmp_path / "datos"
    env = entorno_limpio(DATA_DIR=str(datos), DB_PATH=str(datos / "t.db"), **extra)
    return subprocess.run([sys.executable, "-c", codigo], cwd=str(workdir), env=env,
                          capture_output=True, text=True, timeout=120)


def test_root_dir_es_smart_validation_y_el_motor_se_encuentra():
    import server
    from sv import config
    assert Path(config.ROOT_DIR).resolve() == SV_DIR.resolve()
    assert os.path.basename(config.ROOT_DIR) == "SMART_Validation"
    assert server.ROOT_DIR == config.ROOT_DIR
    carpeta = server._carpeta_motor()
    assert carpeta and os.path.isfile(os.path.join(carpeta, "app", "motor.py"))


def test_indicadores_parcheables_viven_solo_en_config():
    """Server los lee como config.X: una copia por valor en server.py haria que el parche de una prueba no llegue."""
    import server
    for nombre in ("_IS_PROD", "_AUTH_SECRET", "_BRIDGE_API_KEY"):
        assert not hasattr(server, nombre), f"server.{nombre} es una copia por valor; leerlo como config.{nombre}"
        from sv import config
        assert hasattr(config, nombre)


def test_reexportaciones_de_solo_lectura_comparten_valor():
    import server
    from sv import config
    for nombre in ("DATA_DIR", "DB_PATH", "ROOT_DIR", "MAX_SESSION_BYTES", "MAX_PHOTO_BYTES", "MAX_SESSIONS",
                   "_PUBLIC_URL", "_ALLOWED_ORIGIN", "_env_int"):
        assert getattr(server, nombre) is getattr(config, nombre), nombre


def test_el_env_se_carga_antes_de_leer_las_variables(tmp_path):
    """Un `.env` junto a server.py define AUTH_SECRET_KEY y ENV=production: sv.config los ve. Y una variable ya
    definida en el entorno manda sobre el `.env`."""
    workdir = copiar_imagen(tmp_path / "img")
    (workdir / ".env").write_text("AUTH_SECRET_KEY=" + "s" * 40 + "\nENV=production\nBRIDGE_API_KEY=desde-env\n"
                                  "PUBLIC_URL=https://desde-el-env.example\n", encoding="utf-8")
    codigo = ("import json, server\nfrom sv import config\n"
              "print(json.dumps({'secret': config._AUTH_SECRET, 'prod': config._IS_PROD, 'bridge': config._BRIDGE_API_KEY,"
              " 'url': config._PUBLIC_URL, 'origin': config._ALLOWED_ORIGIN}))")
    r = _correr(workdir, codigo, tmp_path, PUBLIC_URL="https://del-entorno.example", SV_SIN_DOTENV="")
    assert r.returncode == 0, r.stderr[-2000:]
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d["secret"] == "s" * 40
    assert d["prod"] is True
    assert d["bridge"] == "desde-env"
    assert d["origin"] == "null"                       # produccion: sin comodin
    assert d["url"] == "https://del-entorno.example"   # el entorno gana sobre el .env


def test_sin_env_el_servidor_queda_en_modo_desarrollo(tmp_path):
    workdir = copiar_imagen(tmp_path / "img")
    codigo = ("import json, server\nfrom sv import config\n"
              "print(json.dumps({'secret': config._AUTH_SECRET, 'prod': config._IS_PROD, 'origin': config._ALLOWED_ORIGIN}))")
    r = _correr(workdir, codigo, tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d == {"secret": "", "prod": False, "origin": "*"}


def test_sv_sin_dotenv_hace_que_el_servidor_no_lea_ningun_env(tmp_path):
    """Mecanismo de aislamiento de las pruebas, con un .env de mentira (nunca el real): con SV_SIN_DOTENV=1 ni sv.config
    ni server._get_api_key lo leen; sin la variable, si."""
    workdir = copiar_imagen(tmp_path / "img")
    (workdir / ".env").write_text("ANTHROPIC_API_KEY=clave-de-mentira\nBRIDGE_API_KEY=puente-de-mentira\n", encoding="utf-8")
    codigo = ("import json, os, server\n"
              "from sv import config\n"
              "print(json.dumps({'key': server._get_api_key(), 'bridge': config._BRIDGE_API_KEY}))")
    r = _correr(workdir, codigo, tmp_path, SV_SIN_DOTENV="1", ANTHROPIC_API_KEY="")
    assert r.returncode == 0, r.stderr[-2000:]
    assert json.loads(r.stdout.strip().splitlines()[-1]) == {"key": "", "bridge": ""}
    r = _correr(workdir, codigo, tmp_path, SV_SIN_DOTENV="", ANTHROPIC_API_KEY="")
    d = json.loads(r.stdout.strip().splitlines()[-1])
    assert d["key"] == "clave-de-mentira" and d["bridge"] == "puente-de-mentira"   # control positivo: sin la variable se lee


def test_el_arnes_define_sv_sin_dotenv_para_todo_servidor_de_prueba():
    assert os.environ.get("SV_SIN_DOTENV") == "1"
