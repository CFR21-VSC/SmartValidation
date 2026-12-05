"""Parte 4a (libros): las fechas de firma que Firmas informa para el libro salen en hora de Argentina,
con la zona escrita. El dato guardado sigue en UTC; solo cambia la presentacion."""
import calendar
import time

from app.routers import book

# 22/09/2026 20:30 UTC = 17:30 en Argentina (UTC-3, sin horario de verano)
EPOCH_2030_UTC = calendar.timegm((2026, 9, 22, 20, 30, 0))
ZONA = "hora de Argentina, UTC\u22123"


def test_fecha_hora_argentina_con_zona_escrita():
    assert book.fecha_hora(EPOCH_2030_UTC) == f"22/09/2026 17:30 ({ZONA})"


def test_fecha_hora_argentina_sin_base_de_zonas(monkeypatch):
    class SinBase:
        def __init__(self, *a, **k):
            raise KeyError("sin tzdata")
    monkeypatch.setattr(book, "ZoneInfo", SinBase)
    assert book.fecha_hora(EPOCH_2030_UTC) == f"22/09/2026 17:30 ({ZONA})"


def test_fecha_hora_cruza_de_dia_hacia_atras():
    # 01:15 UTC del 23/09 es 22:15 del 22/09 en Argentina
    e = calendar.timegm((2026, 9, 23, 1, 15, 0))
    assert book.fecha_hora(e) == f"22/09/2026 22:15 ({ZONA})"


def test_fecha_solo_dia_tambien_es_de_argentina(monkeypatch):
    e = calendar.timegm((2026, 9, 23, 1, 15, 0))
    assert book.fecha(e) == "22/09/2026"


def test_independiente_de_la_zona_del_proceso(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    if hasattr(time, "tzset"):
        time.tzset()
    assert book.fecha_hora(EPOCH_2030_UTC).startswith("22/09/2026 17:30")


def test_sin_dato_queda_vacio():
    assert book.fecha_hora(None) == ""
    assert book.fecha(0) == ""
