"""Mapi tiene versiones registradas como los demas agentes: cambiar el prompt, el esquema, los parametros o las reglas sin subir la version falla."""
from agentes import mapeador_conversacion as mc, versiones


def test_instrucciones_vigentes_de_mapi_estan_registradas():
    assert versiones.registrada("mapeador.instrucciones", mc.VERSION_INSTRUCCIONES, versiones.huella_texto(mc.texto_sistema()))


def test_verificacion_vigente_de_mapi_esta_registrada():
    assert versiones.registrada("mapeador.verificacion", mc.VERSION_VERIFICACION, mc.huella_verificacion())


def test_las_versiones_vigentes_llevan_instrucciones_y_verificacion():
    v = mc.versiones_vigentes()
    assert v["instrucciones"]["legible"].startswith("MAPI-INS-") and v["verificacion"]["legible"].startswith("MAPI-VER-")


def test_la_huella_de_verificacion_cambia_con_el_esquema_o_los_parametros(monkeypatch):
    base = mc.huella_verificacion()
    monkeypatch.setattr(mc, "PLAZO_REINTENTO_S", mc.PLAZO_REINTENTO_S + 1)
    assert mc.huella_verificacion() != base
    monkeypatch.undo()
    monkeypatch.setattr(mc, "esquema_salida", lambda: {"type": "object"})
    assert mc.huella_verificacion() != base


def test_el_mensaje_lleva_la_pregunta_anterior_y_su_cuenta_de_veces():
    from agentes import mapeador_modelo as mm
    m = mm.mapa_vacio() if hasattr(mm, "mapa_vacio") else None
    assert m is not None
    ant = {"texto": "¿Quién lo hace?", "sobre_paso": "P1", "campo": "quien", "opciones": None, "veces": 2}
    m["pregunta_abierta"] = ant
    msg = mc.mensaje_usuario(m, mm.huecos(m), "El analista.", 3)
    assert '<pregunta_anterior>' in msg and '"campo":"quien"' in msg and '"veces":2' in msg
    m["pregunta_abierta"] = None
    assert "(ninguna)" in mc.mensaje_usuario(m, mm.huecos(m), "hola", 1)


def test_la_cuenta_de_veces_sube_solo_con_el_mismo_paso_y_campo():
    ant = {"texto": "x", "sobre_paso": "P1", "campo": "quien", "veces": 1}
    mismo = {"texto": "y", "sobre_paso": "P1", "campo": "quien", "opciones": None}
    assert mc._con_veces(mismo, ant)["veces"] == 2
    assert mc._con_veces(mismo, {**ant, "veces": 2})["veces"] == 3
    assert mc._con_veces({**mismo, "campo": "donde"}, ant)["veces"] == 1
    assert mc._con_veces({**mismo, "sobre_paso": None}, ant)["veces"] == 1
    assert mc._con_veces(mismo, None)["veces"] == 1 and mc._con_veces(None, ant) is None
