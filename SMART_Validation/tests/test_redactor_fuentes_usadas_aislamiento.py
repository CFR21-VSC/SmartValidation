"""El registro de fuentes arranca apagado en cada prueba: una base minima sin la tabla no debe dejar eventos de «fuentes pendiente»."""
from agentes import redactor_fuentes_usadas as rfu


def test_cada_prueba_arranca_con_el_registro_apagado():
    rfu._TABLA_OK = True       # lo que deja server.py al importarse; la siguiente prueba no debe heredarlo
    assert rfu.tabla_disponible()


def test_la_siguiente_prueba_no_hereda_el_estado():
    assert not rfu.tabla_disponible()
