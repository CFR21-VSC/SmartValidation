"""El almacen del redactor de URS contra PostgreSQL de verdad (carreras de creacion y reservas, filas dict).

Se saltea si no esta SV_PG_PRUEBA_URL (Postgres local DESCARTABLE; solo 127.0.0.1/localhost). Crea su propia base y la borra."""
import os
import sys
import threading
import uuid
from urllib.parse import urlparse

import pytest

URL = os.environ.get("SV_PG_PRUEBA_URL", "").strip()
pytestmark = pytest.mark.skipif(not URL, reason="SV_PG_PRUEBA_URL no definida (Postgres de prueba descartable)")
if URL and (urlparse(URL).hostname or "") not in ("127.0.0.1", "localhost"):
    pytest.exit("SV_PG_PRUEBA_URL no apunta a 127.0.0.1/localhost", returncode=2)
psycopg2 = pytest.importorskip("psycopg2") if URL else None

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agentes import redactor_base_almacen as ba, redactor_urs_almacen as al  # noqa: E402

KW = dict(clave="k" * 64, huella_fuentes="h" * 64, modo="nuevo", base_rev=None, modelo="m", versiones={}, plan=[{"id": "T01"}],
          estimado_usd=0.1, techo_usd=1.0, usuario="adm")


class Pg:
    def __init__(self, url):
        import psycopg2.extras
        self.raw = psycopg2.connect(url, sslmode="disable", connect_timeout=10)
        self.raw.autocommit = True
        self._f = psycopg2.extras.RealDictCursor

    def execute(self, sql, params=()):
        cur = self.raw.cursor(cursor_factory=self._f)
        cur.execute(sql.replace("?", "%s"), params)
        return cur

    def close(self):
        self.raw.close()


@pytest.fixture
def base(monkeypatch):
    from agentes import lector_lecturas, mapeador_almacen
    monkeypatch.setattr(lector_lecturas, "_TABLA_OK", False)      # base minima: solo el libro del redactor
    monkeypatch.setattr(mapeador_almacen, "_TABLA_OK", False)
    nombre = "sv_rur_" + uuid.uuid4().hex[:10]
    admin = psycopg2.connect(URL, sslmode="disable")
    admin.autocommit = True
    admin.cursor().execute(f"CREATE DATABASE {nombre}")
    p = urlparse(URL)
    url = p._replace(path="/" + nombre).geturl()
    c = Pg(url)
    c.execute("CREATE TABLE projects (id TEXT PRIMARY KEY, updated_at DOUBLE PRECISION)")
    c.execute("INSERT INTO projects VALUES ('P1', 1.0)")
    c.execute("CREATE TABLE agent_runs (id TEXT PRIMARY KEY, project_id TEXT, costo_usd DOUBLE PRECISION)")
    for sentencia in ba._DDL.replace(" REAL", " DOUBLE PRECISION").split(";"):
        if sentencia.strip():
            c.execute(sentencia)
    ba._TABLA_OK = True
    yield url
    c.close()
    admin.cursor().execute(f"DROP DATABASE IF EXISTS {nombre} WITH (FORCE)")
    admin.close()


def test_dos_creaciones_simultaneas_una_sola_gana(base):
    resultados, barrera = [], threading.Barrier(2)

    def intentar(clave):
        c = Pg(base)
        barrera.wait()
        try:
            al.crear(c, "P1", **{**KW, "clave": clave})
            resultados.append("ok")
        except al.ErrorRedactor as e:
            resultados.append(e.razon)
        finally:
            c.close()
    hilos = [threading.Thread(target=intentar, args=(f"k{i}",)) for i in range(2)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(resultados) == ["ok", "trabajo_en_curso"]


def test_flujo_basico_con_filas_dict(base):
    c = Pg(base)
    tid = al.crear(c, "P1", **KW)
    assert al.tomar_siguiente(c, "yo")["id"] == tid
    req = {"clase": "funcional", "grupo": "G", "texto": "Registrar cada muestra con su código único.", "origenes": [{"tipo": "manual", "ref": "a:b"}],
           "tipo_propuesto": "M", "criticidad_propuesta": "ALTO", "criticidad_hlra": None, "tema": "ninguno", "nota_ref": ""}
    assert al.agregar_propuestas(c, tid, "P1", "T01", [req], "yo")
    assert al.finalizar(c, tid, estado="listo", error_codigo=None, gastado_usd=0.0, duenio="yo")
    ids = [f["id"] for f in al.filas_de(c, tid)]
    assert al.decidir(c, "P1", tid, ids, {"decision": "aceptar", "tipo": "M", "criticidad": "ALTO"}, "adm") == 1
    assert al.pendientes_de_confirmar(c, tid) == {"sin_tipo": 0, "sin_criticidad": 0, "sin_decidir": 0}
    r = al.reservar(c, "P1", tid, clave="a", reserva_usd=0.2, tope=5.0, usuario="adm")
    assert al.cerrar_reserva(c, r, estado="lista", costo_usd=0.1) is True
    c.close()
