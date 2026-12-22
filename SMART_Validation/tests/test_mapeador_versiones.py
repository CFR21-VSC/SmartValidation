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
