"""Ayudas de las pruebas del redactor de HLRA: mundo en memoria con descripcion, Gampi aceptada y levantamientos. Todo inventado."""
import json
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentes import bitacora  # noqa: E402
from test_redactor_urs_fuentes import DOC_MAN, DOC_SOP, P, Mundo, item, ficha_con_personas  # noqa: E402,F401

DESCRIPCION = ("Sistema de gestión de información de laboratorio, comercial, con configuración propia del cliente para flujos "
               "de aprobación de resultados, registro de muestras y emisión de informes. " * 2)
RESPUESTAS_GAMP4 = {"Q1": "software", "Q2": "config_avanzada", "Q3": "sin_dato"}


def respuestas_lista(resp):
    return [{"pregunta_id": k, "opcion": v, "fundamento": "TEXTO-FUNDAMENTO-SECRETO", "cita": "TEXTO-CITA-SECRETA"} for k, v in resp.items()]


class MundoHlra(Mundo):
    def __init__(self):
        super().__init__()
        self.con.execute("ALTER TABLE projects ADD COLUMN system_name TEXT")
        self.con.execute("ALTER TABLE projects ADD COLUMN cliente TEXT")
        self.con.execute("UPDATE projects SET system_name = 'Sistema Ejemplo', cliente = 'Cliente Ejemplo' WHERE id = ?", (P,))
        bitacora.crear_tabla(self.db)

    def descripcion(self, texto=DESCRIPCION):
        self.con.execute("UPDATE projects SET descripcion_sistema = ? WHERE id = ?", (texto, P))

    def gampi(self, categoria="4", decision="aceptada", resultado="propuesta", respuestas=None, final=None):
        salida = {"resultado": resultado, "categoria_propuesta": categoria, "uso": {},
                  "respuestas": respuestas_lista(respuestas or RESPUESTAS_GAMP4)}
        cid = bitacora.registrar(self.db, agente="clasificador_gamp", project_id=P, usuario="adm", entrada="x", salida=salida)
        if decision:
            bitacora.decidir(self.db, cid, decision=decision, categoria_final=final or categoria, usuario="adm", motivo="m" * 12)
        return cid


def mundo_hlra_ok(sin_decidir=0):
    m = MundoHlra()
    m.categoria()
    m.descripcion()
    m.gampi()
    m.documento(DOC_MAN, "MAN-LIMS-001")
    m.documento(DOC_SOP, "SOP-USO-LIMS-001")
    items_man = [item("aaaa000000000001", "Alta de muestras"), item("aaaa000000000002", "Control de acceso", tipo="accesos_roles")]
    decs = {"aaaa000000000001": "usa", "aaaa000000000002": "usa"}
    for i in range(sin_decidir):
        items_man.append(item(f"cccc00000000000{i}", f"Funcion sin decidir {i}", modulo="Otros"))
    m.levantamiento("1" * 32, DOC_MAN, items_man, decs)
    m.levantamiento("2" * 32, DOC_SOP, [item("bbbb000000000001", "Respaldo diario", tipo="respaldo_restauracion", modulo="Respaldo")],
                    {"bbbb000000000001": "usa"})
    m.ficha(ficha_con_personas())
    return m
