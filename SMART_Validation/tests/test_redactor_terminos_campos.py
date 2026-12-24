"""termino_sin_fuente solo mira lo que escribe el modelo: los campos que calcula el codigo o que son listas cerradas no son texto del modelo.
Cada tipo declara sus campos de texto; un campo nuevo sin clasificar rompe esta prueba. Datos inventados."""
import json
import os
import sys

import pytest

os.environ.setdefault("SV_SIN_DOTENV", "1")
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from agentes import redactor_frs_autoverificar as fa, redactor_hlra_autoverificar as ha, redactor_urs_autoverificar as ua  # noqa: E402
from agentes import redactor_ra_autoverificar as ra_av, redactor_ra_modelo as rm  # noqa: E402
import test_redactor_ra_documento as trd  # noqa: E402
from agentes import redactor_hlra_modelo as hm, redactor_perfil_urs as pu, redactor_urs_modelo as um  # noqa: E402
import test_redactor_frs_documento as tfd  # noqa: E402
import test_redactor_hlra_documento as th  # noqa: E402
import test_redactor_urs_documento as tu  # noqa: E402
import test_redactor_urs_modelo as tm  # noqa: E402

MODULOS = {"URS": ua, "FRS": fa, "HLRA": ha, "RA": ra_av}


def _urs_item(campos, texto="Registrar cada alta de muestra con su código"):
    return {"id": "i1", "clase": "funcional", "orden": 1, "estado": "aceptado", "texto": texto,
            "origenes": [{"tipo": "manual", "ref": "d1:a"}], "campos": campos}


def test_un_valor_calculado_por_el_codigo_no_es_un_termino_del_modelo():
    campos = {"criticidad_hlra": "CRITICO", "criticidad_propuesta": "ALTO", "tipo_propuesto": "M", "tema": "ninguno", "nota_ref": "", "carencia": False}
    ctx = {"paquete": tu.PAQUETE, "ids": {"i1": "URS-001"}, "items": [_urs_item(campos)]}
    assert ua.terminos(ctx) == []


def test_un_termino_ajeno_en_el_texto_sigue_siendo_hallazgo():
    ctx = {"paquete": tu.PAQUETE, "ids": {"i1": "URS-001"}, "items": [_urs_item({"criticidad_hlra": "ALTO"}, "Registrar cada alta de muestra en formato XYZW")]}
    assert ua.terminos(ctx) == [("termino_sin_fuente", "URS-001")]


@pytest.mark.parametrize("tipo", ["URS", "FRS", "HLRA", "RA"])
def test_cada_tipo_declara_sus_campos_de_texto_y_los_que_no_lo_son(tipo):
    m = MODULOS[tipo]
    assert isinstance(m.CAMPOS_TEXTO, frozenset) and isinstance(m.CAMPOS_NO_TEXTO, frozenset)
    assert not (m.CAMPOS_TEXTO & m.CAMPOS_NO_TEXTO)


def _campos_reales():
    """Las claves de `campos` que producen de verdad los tres tipos con sus fixtures."""
    urs = pu.a_item({**tm.req("registrar cada acceso al sistema", ["d1:acceso"]), "tanda": "T01"})["campos"].keys()
    frs = {k for i in tfd.items_escenario() for k in i["campos"]}
    hlra = {k for i in th.items_base(2) for k in (i.get("campos") or {})}
    ra = set(trd.riesgo("f1")["campos"]) | set(trd.exclusion("f2")["campos"])
    return {"URS": set(urs) | {"hlra_ref"}, "FRS": frs, "HLRA": hlra, "RA": ra}


@pytest.mark.parametrize("tipo", ["URS", "FRS", "HLRA", "RA"])
def test_todo_campo_que_produce_el_tipo_esta_clasificado(tipo):
    m = MODULOS[tipo]
    sin_clasificar = _campos_reales()[tipo] - m.CAMPOS_TEXTO - m.CAMPOS_NO_TEXTO
    assert not sin_clasificar, f"{tipo}: campos sin clasificar como texto o no texto: {sorted(sin_clasificar)}"


def test_toda_propiedad_del_esquema_esta_clasificada():
    """Una propiedad nueva en lo que el modelo devuelve obliga a decidir si es texto del modelo (se verifica) o no."""
    def props(esq):
        out = set()
        def rec(x):
            if isinstance(x, dict):
                if isinstance(x.get("properties"), dict):
                    out.update(x["properties"])
                for v in x.values():
                    rec(v)
            elif isinstance(x, list):
                for v in x:
                    rec(v)
        rec(esq)
        return out
    from agentes import redactor_frs_modelo as fm
    for tipo, esq in (("URS", um.esquema_salida()), ("FRS", fm.esquema_salida()), ("HLRA", hm.esquema_salida()), ("RA", rm.esquema_salida())):
        m = MODULOS[tipo]
        faltan = props(esq) - m.CAMPOS_TEXTO - m.CAMPOS_NO_TEXTO - m.CLAVES_DE_ESTRUCTURA
        assert not faltan, f"{tipo}: propiedades del esquema sin clasificar: {sorted(faltan)}"


def test_los_campos_de_texto_siguen_vigilados():
    """Un campo de texto del modelo con una sigla ajena es hallazgo (regresion de los casos reales: QR en un impacto)."""
    it = {"id": "i1", "clase": "brecha", "orden": 1, "estado": "aceptado", "texto": "Sin doble factor de acceso",
          "origenes": [{"tipo": "descripcion", "ref": "D"}], "campos": {"impacto": "Se pierde el QR del informe", "severidad": "MAYOR"}}
    ctx = {"paquete": th.paquete(), "ids": {"i1": "GAP-002"}, "items": [it]}
    base = lambda i, p: "La brecha describe el acceso sin segundo factor."  # noqa: E731
    from agentes import redactor_afirmaciones as af
    assert af.hallazgos_de_terminos(ctx, base, campos_texto=ha.CAMPOS_TEXTO) == [("termino_sin_fuente", "GAP-002")]
    it["campos"]["impacto"] = "Se pierde el acceso"
    assert af.hallazgos_de_terminos(ctx, base, campos_texto=ha.CAMPOS_TEXTO) == []
    it["texto"] = "Informe con escala VSMOW-SLAP y formato (CSV) de salida"
    assert af.hallazgos_de_terminos(ctx, base, campos_texto=ha.CAMPOS_TEXTO) == [("termino_sin_fuente", "GAP-002")]


def test_filas_de_una_corrida_con_cien_urs_calculados_dan_solo_los_hallazgos_reales():
    """Equivalente sintetico de la medicion: 100 URS con criticidad del HLRA y un solo termino ajeno."""
    items = [_urs_item({"criticidad_hlra": "CRITICO" if k % 3 else "ALTO"}, f"Registrar la operación {k} de muestras") | {"id": f"i{k}", "orden": k}
             for k in range(100)]
    items[41]["texto"] = "Exportar a PDF con firma QRX"
    ctx = {"paquete": tu.PAQUETE, "ids": {f"i{k}": f"URS-{k:03d}" for k in range(100)}, "items": items}
    assert ua.terminos(ctx) == [("termino_sin_fuente", "URS-041")]


@pytest.mark.parametrize("modulo", ["redactor_urs_modelo", "redactor_frs_modelo", "redactor_hlra_modelo"])
def test_la_huella_de_verificacion_cubre_la_autoverificacion_y_las_reglas_compartidas(modulo, monkeypatch):
    """Cambiar una regla de autoverificacion cambia la version de verificacion (antes solo la cubria el archivo del modelo)."""
    import importlib
    from agentes import redactor_afirmaciones as af
    m = importlib.import_module("agentes." + modulo)
    antes = m.huella_verificacion()
    monkeypatch.setattr(af, "texto_de_verificacion", lambda *a, **k: "otra regla")
    assert m.huella_verificacion() != antes
