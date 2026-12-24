"""Redactor del RA: repesca informada (motivo por requisito, hasta dos rondas y reintento del requisito que perdio un riesgo propio).
Primero las funciones puras y despues un trabajo completo por HTTP con el proveedor simulado. Datos inventados; sin proveedor real."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_redactor_ra_modelo import P, T_REG, _p, riesgo, salida, ver  # noqa: E402
from test_redactor_ra_rutas import _riesgo, crear, esperar, listo, propuesta  # noqa: E402
from test_redactor_urs_rutas import _fixture  # noqa: E402
from agentes import redactor_base_modelo as bm, redactor_perfil_ra as pra, redactor_ra_modelo as mod, redactor_ra_tandas as ta  # noqa: E402


# ── funciones ───────────────────────────────────────────────────────────────

def test_la_verificacion_anota_el_motivo_por_urs_de_lo_descartado():
    v = ver([riesgo(urs=["URS-001"], fundamento="Se recomienda revisar el registro de la muestra")], tanda=T_REG)
    assert v["urs_descartados"] == {"URS-001": ["juicio_de_aptitud"]}
    v = ver([riesgo(urs=["URS-001", "dato libre"])], tanda=T_REG)      # solo ids de la tanda: nunca texto del modelo
    assert set(v["urs_descartados"]) <= set(T_REG["items"])


def test_descartes_pendientes_siguen_lo_ultimo_que_paso_con_cada_urs():
    plan = [{"id": "T01", "items": ["URS-001", "URS-002"]}, {"id": "R01", "items": ["URS-001", "URS-002"]}]
    prog = [{"tanda": "T01", "resultado": "redactado", "urs_descartados": {"URS-001": ["cifra_sin_origen"], "URS-002": ["largo"]}},
            {"tanda": "R01", "resultado": "redactado", "urs_descartados": {"URS-002": ["juicio_de_aptitud"]}}]
    assert bm.descartes_pendientes(prog[:1], plan) == {"URS-001": ["cifra_sin_origen"], "URS-002": ["largo"]}
    assert bm.descartes_pendientes(prog, plan) == {"URS-002": ["juicio_de_aptitud"]}


def _fila(urs):
    return {"clase": "riesgo", "estado": "propuesto", "texto": "x", "campos": {"urs": urs}}


PROG = [{"tanda": "T01", "resultado": "redactado", "urs_descartados": {"URS-001": ["cifra_sin_origen"]}}]


def test_repesca_informada_incluye_al_cubierto_que_perdio_un_riesgo_solo_en_la_primera_ronda():
    p = _p()
    plan = ta.particionar(p)
    filas = [_fila([u["id"]]) for u in p["urs"]["requisitos"] if u["id"] != "URS-002"]
    r1 = ta.repesca_informada(filas, p, plan, PROG, 1)
    assert sorted(u for t in r1 for u in t["items"]) == ["URS-001", "URS-002"]
    assert r1[0]["ronda"] == 1 and r1[0]["sin_marcadores"] is True
    assert r1[0]["motivos"] == {"URS-001": ["cifra_sin_origen"]} and r1[0]["cubiertos"] == ["URS-001"]
    r2 = ta.repesca_informada(filas, p, plan + r1, PROG, 2)
    assert [u for t in r2 for u in t["items"]] == ["URS-002"] and r2[0]["ronda"] == 2 and r2[0]["id"] != r1[0]["id"]


def test_el_mensaje_de_repesca_dice_el_motivo_sin_devolver_texto():
    p = _p()
    t = dict(T_REG, id="R01", ronda=1, sin_marcadores=True, motivos={"URS-001": ["cifra_sin_origen"]}, cubiertos=["URS-001"])
    m = mod.mensaje_usuario(t, p)
    assert '<repesca urs="URS-001" ya_tiene_otro_riesgo="si">' in m and "cifra_sin_origen" in m
    assert mod.EXPLICACION_DE_MOTIVO["cifra_sin_origen"] in m
    assert "<repesca" not in mod.mensaje_usuario(T_REG, p)
    assert set(mod.EXPLICACION_DE_MOTIVO) == set(mod.MOTIVOS_DESCARTE)


def test_la_tanda_informada_no_marca_y_el_cubierto_sin_riesgo_nuevo_sigue_pendiente():
    t = dict(T_REG, id="R01", ronda=1, sin_marcadores=True, motivos={"URS-001": ["cifra_sin_origen"]}, cubiertos=["URS-001"])
    v = mod.verificar(salida([]), t, P)
    assert v["items"] == [] and v["urs_descartados"] == {"URS-001": ["cifra_sin_origen"]}
    v = mod.verificar(salida([riesgo(urs=["URS-001"])]), t, P)
    assert v["urs_descartados"] == {}


def test_marcadores_finales_solo_para_lo_repescado_sin_cubrir_y_una_vez():
    p = _p()
    plan = ta.particionar(p)
    r1 = ta.repesca_informada([], p, plan, [], 1)
    hechas = {t["id"] for t in r1}
    items = ta.marcadores([_fila(["URS-001"])], p, plan + r1, hechas)
    assert sorted(i["campos"]["urs"][0] for i in items) == ["URS-002", "URS-003", "URS-NF-001", "URS-NF-002"]
    assert all(i["clase"] == "exclusion" and i["campos"]["marcador"] and i["tanda"] in hechas for i in items)
    ya = [dict(i, estado="descartado") for i in items]
    assert ta.marcadores([_fila(["URS-001"])] + ya, p, plan + r1, hechas) == []
    assert ta.marcadores([], p, plan + r1, set()) == []


def test_el_perfil_declara_dos_rondas():
    assert pra.PERFIL.rondas_repesca == 2


# ── trabajo completo ────────────────────────────────────────────────────────

BUENO_1 = "Una muestra se registra con un codigo repetido y se confunde con otra del mismo lote"
MALO_1 = "Una muestra pierde su codigo durante 77 minutos y el analista trabaja sobre otra muestra"
MALO_2 = "El sistema es apto aunque una muestra se da de baja sin motivo registrado"
BUENO_2 = "Una muestra se da de baja sin motivo y nadie avisa al sistema de planta"


def _guion(segunda_ronda):
    return [{"riesgos": [_riesgo(["URS-001"], BUENO_1, S=4), _riesgo(["URS-001"], MALO_1), _riesgo(["URS-002"], MALO_2)], "exclusiones": []},
            {"riesgos": [_riesgo(["URS-003"], "Una cuenta queda sin bloquear tras varios intentos fallidos y permite el acceso indebido")],
             "exclusiones": []},
            {"riesgos": [], "exclusiones": [{"urs": ["URS-NF-001"], "motivo": "La conservacion del registro no tiene un modo de falla funcional propio"}]},
            {"riesgos": [_riesgo(["URS-NF-002"], "Una consulta tarda demasiado y el analista trabaja con datos desactualizados")], "exclusiones": []},
            {"riesgos": [_riesgo(["URS-002"], MALO_2)], "exclusiones": []},          # ronda 1: URS-001 no se rehace y URS-002 vuelve a fallar
            segunda_ronda]


@pytest.fixture(scope="module")
def srv_bien():
    yield from _fixture(_guion({"riesgos": [_riesgo(["URS-002"], BUENO_2)], "exclusiones": []}))


@pytest.fixture(scope="module")
def srv_mal():
    yield from _fixture(_guion({"riesgos": [_riesgo(["URS-002"], MALO_2)], "exclusiones": []}))


def _correr(s):
    pid = listo(s)
    tid = crear(s, pid)
    t = esperar(s, pid, tid)
    assert t["estado"] == "listo", (t["error"], t["maximo_usd"], t["gastado_usd"])
    return t, propuesta(s, pid, tid)["filas"]


def test_dos_rondas_rescatan_el_requisito_y_avisan_del_riesgo_no_rehecho(srv_bien):
    t, filas = _correr(srv_bien)
    assert [p["tanda"] for p in t["progreso"]] == ["T01", "T02", "T03", "T04", "R01", "R02"]
    assert any(f["texto"] == BUENO_2 for f in filas) and not any(f["campos"].get("marcador") for f in filas)
    assert t["riesgos_sin_rehacer"] == {"cifra_sin_origen": 1}


def test_tras_dos_rondas_queda_un_solo_marcador(srv_mal):
    t, filas = _correr(srv_mal)
    assert [p["tanda"] for p in t["progreso"]] == ["T01", "T02", "T03", "T04", "R01", "R02"]
    assert [f["campos"]["urs"] for f in filas if f["campos"].get("marcador")] == [["URS-002"]]
    assert t["riesgos_sin_rehacer"] == {"cifra_sin_origen": 1, "juicio_de_aptitud": 1}


def test_los_riesgos_con_brecha_pasan_por_la_union_entre_tandas():
    """El perfil aparta los riesgos con brecha como vinculos: la base los une con las filas de otras tandas."""
    r = salida([riesgo(urs=["URS-001"], gap="GAP-001"), riesgo(urs=["URS-002"], peligro="Una muestra se da de baja sin motivo y nadie lo advierte")])
    v = pra.apartar_vinculos(mod.verificar(r, T_REG, P))
    assert [i["campos"]["gap"] for i in v["items"]] == [""] and [x["item"]["campos"]["gap"] for x in v["vinculos"]] == ["GAP-001"]
    assert pra.PERFIL.vincular is mod.vincular
