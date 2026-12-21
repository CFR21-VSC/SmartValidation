"""Escenarios de las pruebas de autoverificacion: los documentos que arman hoy los tres perfiles, con todo lo que la verificacion recibe del
guardado (paquete, inventario, base, items, ids, documentos guardados, confirmaciones). Datos inventados."""
import copy
import os
import sys

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_frs_documento as fdo, redactor_hlra_documento as hdo, redactor_urs_documento as udo, redactor_urs_fuentes as fu  # noqa: E402
from agentes import redactor_perfil_frs, redactor_perfil_hlra, redactor_perfil_urs  # noqa: E402
import test_redactor_frs_documento as tf  # noqa: E402
from _frs_helper import urs_doc  # noqa: E402
import test_redactor_hlra_documento as th  # noqa: E402
import test_redactor_urs_documento as tu  # noqa: E402
import test_redactor_numeracion_documentos as tn  # noqa: E402

PERFILES = {"FRS": redactor_perfil_frs.PERFIL, "HLRA": redactor_perfil_hlra.PERFIL, "URS": redactor_perfil_urs.PERFIL}


def caso_hlra(items=None, gamp="4", n_brechas=1, arbol=None, **pq):
    items = items if items is not None else th.items_base(n_brechas)
    p = th.paquete()
    p["gamp"] = gamp
    p["arbol"]["conclusion"] = f"GAMP {gamp}"
    if arbol is not None:
        p["arbol"] = arbol
    c = th.conf(**pq)
    if gamp == "5":
        c = {k: v for k, v in c.items() if not k.startswith("juicio")}
    elif gamp == "3":
        c = {k: v for k, v in c.items() if k != "juicio_ds"}
    r = hdo.armar(items, p, inventario={}, base=None, meta={"fecha": "Diciembre 2026", "autor": "usuario1", "anio": 2026}, confirmaciones=c,
                  propuesta=th.PROPUESTA)
    return {"tipo": "HLRA", "documento": r["documento"], "paquete": p, "inventario": {}, "base": None, "items": items, "ids": r["ids"],
            "documentos": {}, "confirmaciones": c}


def casos_hlra():
    sin_excluido = [i for i in th.items_base(1) if i["clase"] != "alcance_excluido"]
    return {"hlra_gamp3": caso_hlra(th.items_base(1), "3", ppq="Opcional"), "hlra_gamp4": caso_hlra(), "hlra_gamp5": caso_hlra(gamp="5"),
            "hlra_sin_brechas": caso_hlra(th.items_base(0)), "hlra_tres_brechas": caso_hlra(th.items_base(3)),
            "hlra_sin_alcance_excluido": caso_hlra(sin_excluido),
            "hlra_decidida_por_persona_abstencion": caso_hlra(arbol={"preguntas": [], "conclusion": None, "decidida_por_persona": True, "motivo_arbol": "sin_conclusion"}),
            "hlra_decidida_por_persona_otra": caso_hlra(gamp="5", arbol={"preguntas": [{"pregunta": "¿Es software?", "respuesta": "Sí"}], "conclusion": None,
                                                                        "decidida_por_persona": True, "motivo_arbol": "otra_categoria"})}


def _hlra_guardado(n=3):
    return caso_hlra(th.items_base(n))["documento"]


def caso_urs(reqs, gamp="4", base=None, inventario=None, hlra=None):
    p = copy.deepcopy(tu.PAQUETE)
    p["gamp"] = gamp
    hlra = hlra or _hlra_guardado()
    p["hlra"]["gaps"] = fu.hlra_de_documento(hlra)["gaps"]
    r = udo.armar(reqs, p, inventario=inventario or tu.inv(), base=base, meta=tu.META)
    items = [{"id": q["req_id"], "clase": q["clase"], "estado": "fuera_alcance" if q["fuera_alcance"] else "aceptado"} for q in reqs]
    return {"tipo": "URS", "documento": r["documento"], "paquete": p, "inventario": inventario or tu.inv(), "base": base, "items": items,
            "ids": r["ids"], "documentos": {"HLRA": hlra}, "confirmaciones": {}, "reqs": reqs}


def casos_urs():
    f, n, fu_ = tn.FUNC, tn.NF, tn.FUERA
    nota = [tu.rq("r1", "x registrar", nota="GAP-002"), tu.rq("r2", "otro registrar", grupo="Accesos")]
    return {"urs_gamp3": caso_urs(f + n + fu_, "3"), "urs_gamp4": caso_urs(f + n + fu_, "4"), "urs_gamp5": caso_urs(f + n + fu_, "5"),
            "urs_sin_nf": caso_urs(f), "urs_con_fuera_sin_nf": caso_urs(f + fu_), "urs_solo_nf": caso_urs(n), "urs_con_nota_gap": caso_urs(nota)}


def caso_urs_agregar():
    hl = _hlra_guardado()
    reqs0 = [tu.rq(f"b{n}", f"registrar la operación número {n} de muestras", grupo="Muestras") for n in range(1, 4)]
    reqs0 += [tu.rq(f"c{n}", f"controlar el acceso de tipo {n} al sistema", grupo="Accesos", origenes=[{"tipo": "manual", "ref": "d2:c"}]) for n in range(1, 5)]
    reqs0.append(tu.rq("f1", "exportar los reportes mensuales al formato definido", grupo="Reportes", fuera=True))
    base_doc = caso_urs(reqs0, hlra=hl)["documento"]
    reqs = [tu.rq("a1", "registrar la baja de usuarios", grupo="Usuarios"), tu.rq("a3", "exportar los reportes semanales", grupo="Reportes", fuera=True)]
    return caso_urs(reqs, base=copy.deepcopy(base_doc), inventario=tu.inv("URS-009"), hlra=hl)


def caso_frs(items=None, paquete=None):
    p = paquete or tf.PAQUETE
    r = tf.armar(items=items, paquete=paquete)
    its = items if items is not None else tf.items_escenario()
    urs = urs_doc()
    return {"tipo": "FRS", "documento": r["documento"], "paquete": p, "inventario": tf.inventario(), "base": None, "items": its,
            "ids": r["ids"], "documentos": {"URS": urs}, "confirmaciones": {}}


def casos_frs():
    sin_if = [i for i in tf.items_escenario() if i["clase"] != "interfaz"]
    solo_func = [i for i in tf.items_escenario() if i["clase"] == "funcional"]
    return {"frs_gamp4": caso_frs(), "frs_gamp5": caso_frs(paquete=tf.paquete_frs(gamp="5")), "frs_sin_interfaces": caso_frs(sin_if),
            "frs_solo_funcionales": caso_frs(solo_func), "frs_con_errores": caso_frs(tn._items_con_error())}


def todos():
    return {**casos_hlra(), **casos_urs(), **casos_frs(), "urs_agregar": caso_urs_agregar()}


def verificar(c, **cambios):
    """Corre la autoverificacion del escenario `c` (con `cambios` sobre sus entradas)."""
    from agentes import redactor_base_autoverificar as av
    kw = {k: v for k, v in c.items() if k not in ("tipo", "documento", "reqs")}
    kw.update(cambios)
    return av.autoverificar(PERFILES[c["tipo"]], kw.pop("doc", c["documento"]), **kw)


def con(c, **kw):
    """Copia profunda del escenario con un documento nuevo."""
    return {**c, "documento": copy.deepcopy(c["documento"]), **kw}
