"""
conftest.py — Fixtures de test para la Suite de Revisión y Firmas.

Las variables de entorno se fijan ANTES de importar `app` (config.py las lee
al importarse), apuntando a un SQLite temporal exclusivo de la corrida de
tests — nunca toca ./data/revision_firmas.db.
"""
import os
import tempfile

_TMP_DB = tempfile.NamedTemporaryFile(prefix="rf_test_", suffix=".db", delete=False)
_TMP_DB.close()

os.environ["RF_DB_PATH"] = _TMP_DB.name
os.environ["RF_AUTH_SECRET_KEY"] = "test-secret-key"
# 600k iteraciones (el default de producción) hace que una corrida completa tarde minutos —
# los tests no están probando la fuerza del hashing, así que se baja drásticamente acá.
os.environ["RF_PBKDF2_ITERS"] = "1000"
os.environ["RF_SUPERADMIN_USERNAME"] = "fbongiovanni"
os.environ["RF_SUPERADMIN_PASSWORD"] = "test-superadmin-pw-123"
os.environ["RF_SUPERADMIN_EMAIL"] = "fbongiovanni@test.local"
os.environ.setdefault("RESEND_API_KEY", "")  # sin key → email es no-op en tests
os.environ["BRIDGE_API_KEY"] = "test-bridge-key"
os.environ.pop("DATABASE_URL", None)  # forzar modo SQLite en tests

import pytest
from fastapi.testclient import TestClient

from app.db import get_db, init_db, reset_db_for_tests
from app.main import app, bootstrap_superadmin

init_db()


@pytest.fixture(autouse=True)
def clean_db():
    """Cada test arranca con la DB vacía + superadmin recién sembrado."""
    reset_db_for_tests()
    bootstrap_superadmin()
    yield


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def superadmin_creds():
    return {"username": os.environ["RF_SUPERADMIN_USERNAME"], "password": os.environ["RF_SUPERADMIN_PASSWORD"]}


@pytest.fixture
def drp_client(client, superadmin_creds):
    """TestClient ya logueado como DRP (superadmin)."""
    r = client.post("/auth/login", json=superadmin_creds)
    assert r.status_code == 200, r.text
    return client


# PDF mínimo pero estructuralmente válido (una página en blanco, generado con pypdf) --
# necesario desde que sign_approval exige un PDF real (F-02, ver signatures.py). El mismo
# usado en la simulación adversarial de docs-privados/.
VALID_PDF_B64 = (
    "JVBERi0xLjMKJeLjz9MKMSAwIG9iago8PAovUHJvZHVjZXIgKHB5cGRmKQo+PgplbmRvYmoKMiAwIG9iago8"
    "PAovVHlwZSAvUGFnZXMKL0NvdW50IDEKL0tpZHMgWyA0IDAgUiBdCj4+CmVuZG9iagozIDAgb2JqCjw8Ci9U"
    "eXBlIC9DYXRhbG9nCi9QYWdlcyAyIDAgUgo+PgplbmRvYmoKNCAwIG9iago8PAovVHlwZSAvUGFnZQovUmVz"
    "b3VyY2VzIDw8Cj4+Ci9NZWRpYUJveCBbIDAuMCAwLjAgNzIgNzIgXQovUGFyZW50IDIgMCBSCj4+CmVuZG9i"
    "agp4cmVmCjAgNQowMDAwMDAwMDAwIDY1NTM1IGYgCjAwMDAwMDAwMTUgMDAwMDAgbiAKMDAwMDAwMDA1NCAw"
    "MDAwMCBuIAowMDAwMDAwMTEzIDAwMDAwIG4gCjAwMDAwMDAxNjIgMDAwMDAgbiAKdHJhaWxlcgo8PAovU2l6"
    "ZSA1Ci9Sb290IDMgMCBSCi9JbmZvIDEgMCBSCj4+CnN0YXJ0eHJlZgoyNTQKJSVFT0YK"
)


def accept_signature_consent(client) -> None:
    """Helper compartido (Ronda 19): cualquier fixture de firma tiene que aceptar la
    declaración de conformidad antes de poder firmar -- sign_review/sign_approval rechazan
    con 409 si falta (ver signatures.py::_require_signature_consent). `client` ya tiene que
    estar logueado como la persona que va a firmar."""
    from app.signature_consent import CURRENT_CONSENT_VERSION
    r = client.post("/auth/signature-consent", json={"version": CURRENT_CONSENT_VERSION})
    assert r.status_code == 200, r.text


def make_work_drp(admin_client, pin: str = "9999", username: str = "drp-trabajo", accept_consent: bool = True):
    """Cuenta de trabajo DRP (rol 'drp', NO superadmin) con PIN y consentimiento de firma.
    Desde la regla "el superadministrador no firma" es quien cierra revisiones, abre rondas
    y firma la aprobación final en los tests. `admin_client` es el superadmin ya logueado.
    Devuelve un TestClient logueado con el atributo `.uid`. Los grants se piden aparte
    (grant_self) porque firmar exige asignación al documento puntual."""
    created = admin_client.post(
        "/users",
        json={"username": username, "email": f"{username}@example.com", "display_name": username, "role": "drp"},
    )
    assert created.status_code == 200, created.text
    token = created.json()["invite_link"].split("token=")[-1]
    cli = TestClient(app)
    acc = cli.post("/invite/accept", json={"token": token, "password": "password123", "pin": pin})
    assert acc.status_code == 200, acc.text
    if accept_consent:
        accept_signature_consent(cli)
    cli.uid = created.json()["user_id"]
    # Task 7: en un proyecto privado (los que llegan por el puente) un DRP no se autoasigna;
    # la asignación la hace el superadministrador (o el dueño). Se guarda quién la hace.
    cli._admin = admin_client
    return cli


def grant_self(work_client, project_id: str, doc_type: str) -> None:
    """Le da a la cuenta de trabajo la asignación (grant) al documento -- firmar la exige. La
    otorga el admin que creó la cuenta (en un proyecto privado, un DRP no se autoasigna)."""
    asigna = getattr(work_client, "_admin", work_client)
    r = asigna.post(f"/users/{work_client.uid}/grants", json={"project_id": project_id, "doc_type": doc_type})
    assert r.status_code == 200, r.text


def work_drp_for(admin_client, project_id: str, doc_type: str, pin: str = "9999"):
    """Cuenta de trabajo DRP única por cliente admin (se crea la primera vez y se reutiliza)
    ya asignada (grant) al documento pedido. Para helpers que sellan más de un documento."""
    work = getattr(admin_client, "_work_drp", None)
    if work is None:
        work = make_work_drp(admin_client, pin=pin)
        admin_client._work_drp = work
    admin_client.post(f"/users/{work.uid}/grants", json={"project_id": project_id, "doc_type": doc_type})
    return work
