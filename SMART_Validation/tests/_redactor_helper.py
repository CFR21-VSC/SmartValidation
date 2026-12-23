"""Ayudas de las pruebas de los redactores por las rutas genericas (servidor real con proveedor simulado). Datos inventados."""
import json
import time
import uuid

from _permisos_helper import _con, _insertar
from agentes import bitacora, lector_levantamientos as lv
from test_lector_rutas import pedir, sql  # noqa: F401

DOC1, DOC2 = "{DOC}", "{DOC2}"         # marcadores de los ids de documento en el guion
DESC = ("Sistema comercial de gestión de información de laboratorio con configuración propia del cliente para flujos de aprobación "
        "de resultados, registro de muestras y emisión de informes. " * 2)
RESPUESTAS = [{"pregunta_id": "Q1", "opcion": "software", "fundamento": "f" * 20, "cita": "c" * 20},
              {"pregunta_id": "Q2", "opcion": "config_avanzada", "fundamento": "f" * 20, "cita": "c" * 20}]


def respuestas_de(cat):
    """Las respuestas del arbol que dan esa categoria con la guia vigente (el HLRA vuelve a calcularla)."""
    q1, q2 = {"3": ("software", "config_basica"), "4": ("software", "config_avanzada"), "5": ("a_medida", None)}[cat]
    r = [{"pregunta_id": "Q1", "opcion": q1, "fundamento": "f" * 20, "cita": "c" * 20}]
    if q2:
        r.append({"pregunta_id": "Q2", "opcion": q2, "fundamento": "f" * 20, "cita": "c" * 20})
    return r


def o(k, doc=DOC1):
    return {"tipo": "manual", "ref": f"{doc}:aaaa00000000000{k}"}


def salida_hlra(**cambios):
    s = {"alcance_incluido": [{"texto": "Registro de muestras y control de acceso del sistema", "origenes": [o(1), o(2)]}],
         "alcance_excluido": [{"texto": "Infraestructura del proveedor del servicio", "origenes": [o(3)]}],
         "procesos": [{"proceso": "Recepción de muestras", "funcion_sistema": "Registra cada muestra recibida con su código",
                       "criticidad": "alta", "origenes": [o(1)]}],
         "funciones": [{"funcion": "Control de acceso", "impacto": "Evita el uso no autorizado del sistema GxP", "criticidad": "critica",
                        "verif_oq": "si", "origenes": [o(2)]},
                       {"funcion": "Registro de muestras", "impacto": "Garantiza la trazabilidad de cada muestra", "criticidad": "alta",
                        "verif_oq": "no", "origenes": [o(1)]}],
         "brechas": [{"titulo": "Respaldo sin evidencia", "descripcion": "El manual no describe cómo se verifica el respaldo del sistema.",
                      "control": "Definir un procedimiento que registre cada verificación del respaldo.",
                      "impacto": "Posible pérdida de datos GxP sin que se detecte.", "severidad": "mayor", "tema": "respaldo_restauracion",
                      "contradiccion": False, "origenes": [o(3)]}],
         "estrategia": [{"tipo": t, "referencia": r, "origenes": [o(k)]} for k, t, r in (
             (1, "verificar_funcion", "Registro de muestras"), (2, "verificar_funcion", "Control de acceso"),
             (3, "cubrir_brecha", "Respaldo sin evidencia"))],
         "conclusion": [{"texto": "El sistema aplica un enfoque proporcional al riesgo: las funciones críticas se verifican "
                                  "y la brecha del respaldo se compensa con un control documentado.", "origenes": [o(1), o(3)]}],
         "contexto": [{"factor": f, "nivel": "Media", "descripcion": f"Descripción del factor {f.lower()} del caso concreto."}
                      for f in ("Proceso", "Dato GxP", "Impacto", "Proveedor", "Servicio")],
         "indice": {"S": {"valor": 4, "justificacion": "Un fallo afecta registros GxP críticos del laboratorio."},
                    "P": {"valor": 2, "justificacion": "Software comercial configurado con proveedor conocido."},
                    "D": {"valor": 2, "justificacion": "Parte de las salidas se revisa en los procedimientos."}}}
    s.update(cambios)
    return s


CONFIRMACIONES_GAMP4 = {"S": 4, "P": 2, "D": 2, "ctx_proceso": "Alta", "ctx_dato": "Alta", "ctx_impacto": "Media", "ctx_proveedor": "Media",
                        "ctx_servicio": "Baja", "juicio_ds": "Opcional"}


def sembrar_hlra(s, pid, *, descripcion=True, categoria="GAMP 4", gampi=True, consentimiento="3", levantamiento=True):
    """Proyecto listo para el HLRA: descripcion, categoria decidida con corrida aceptada de Gampi, un levantamiento listo (3 funciones
    «usa») y consentimiento vigente. Reemplaza los marcadores de documento del guion por los ids reales."""
    con = _con(s.db_path)
    con.isolation_level = None
    try:
        d1, d2 = uuid.uuid4().hex, uuid.uuid4().hex
        s.ruta_guion.write_text(json.dumps(s.guion).replace(DOC1, d1).replace(DOC2, d2), encoding="utf-8")
        if descripcion:
            con.execute("UPDATE projects SET descripcion_sistema = ? WHERE id = ?", (DESC, pid))
        if categoria:
            con.execute("UPDATE projects SET gamp_category = ?, gamp_origen = 'persona' WHERE id = ?", (categoria, pid))
        if consentimiento:
            con.execute("UPDATE projects SET ia_consent_usuario = 'adm_a', ia_consent_en = '2026-01-01T00:00:00+00:00', "
                        "ia_consent_version = ? WHERE id = ?", (consentimiento, pid))
        if gampi:
            cid = bitacora.registrar(con, agente="clasificador_gamp", project_id=pid, usuario="adm_a", entrada="x",
                                     salida={"resultado": "propuesta", "categoria_propuesta": categoria[-1], "uso": {}, "respuestas": respuestas_de(categoria[-1])})
            bitacora.decidir(con, cid, decision="aceptada", categoria_final=categoria[-1], usuario="adm_a", motivo=None)
        if levantamiento:
            con.execute(
                "INSERT INTO lector_documentos (id, project_id, codigo, codigo_clave, titulo, nombre_archivo, paginas, tamano_bytes, "
                "huella_archivo, autorizado_por, autorizado_en, autorizacion_texto, autorizacion_version, creado_en) "
                "VALUES (?, ?, 'MAN-LIMS-001', 'man-lims-001', 'Manual', 'm.pdf', 3, 10, ?, 'adm', 1.0, 'x', 'v', 1.0)", (d1, pid, "h" * 64))
            its = [{"id": f"L-{k}", "clave": f"aaaa00000000000{k}", "tipo": "funciones", "nombre": f"Función {k}", "modulo": f"Módulo {k}",
                    "pagina": k, "paginas": [k], "seccion": f"{k}.1", "detalle": f"Detalle inventado de la función {k}." + (" El proveedor del servicio aloja la infraestructura." if k == 3 else ""),
                    "citas": [{"pagina": k, "cita": f"El sistema permite la función {k}."}], "apariciones": []} for k in range(1, 4)]
            dep = {"resultado": "depurado", "items": its, "modulos": [], "declaraciones": {}}
            lev = uuid.uuid4().hex
            con.execute(
                "INSERT INTO lector_levantamientos (id, project_id, documento_id, clave, huella_texto, paginas, caracteres, modelo, "
                "versiones_json, estado, bloques_total, bloques_hechos, estimado_usd, techo_usd, gastado_usd, cancelar, progreso_json, "
                "resultado_json, depuracion_json, creado_por, creado_en, actualizado_en) VALUES (?, ?, ?, ?, ?, 3, 10, 'm', '{}', 'listo', 1, 1, "
                "0, 0, 0, 0, '[]', ?, ?, 'adm', 1.0, 1.0)", (lev, pid, d1, "k" + lev, "h" * 64, json.dumps({"items": []}), json.dumps(dep)))
            for it in its:
                lv.guardar_decision(con, pid, lev, {"clave": it["clave"], "decision": "usa", "motivo": None, "nota": None}, "adm")
    finally:
        con.close()


def sembrar_documento(s, pid, tipo, contenido, *, actualizado=None):
    con = _con(s.db_path)
    try:
        ahora = time.time() if actualizado is None else actualizado
        _insertar(con, "documents", {"id": f"{pid}_{tipo}", "project_id": pid, "doc_type": tipo, "code": f"{tipo}-001", "title": tipo,
                                     "version": 1, "rev": 1, "status": "draft", "created_by": "seed", "created_at": ahora, "updated_at": ahora,
                                     "json_data": json.dumps(contenido)})
        con.commit()
    finally:
        con.close()


def salida_verificador(n=6, **por_indice):
    """La respuesta del verificador (segunda lectura) a un lote de `n` items: todos sostenidos, salvo los indices (1 a n) que se pasan
    como `i3={"veredicto": "parcial", "motivo": "termino_de_otra_fuente", "fragmentos": ["texto literal"]}`."""
    res = []
    for k in range(1, n + 1):
        r = {"id": f"i{k:02d}", "veredicto": "sostenido", "motivo": "ninguno", "fragmentos": []}
        r.update(por_indice.get(f"i{k}", {}))
        res.append(r)
    return {"resultados": res}
