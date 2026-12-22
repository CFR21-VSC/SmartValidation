"""Interruptor y topes de procesos de Mapi (sin servidor)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agentes import config


def test_procesos_apagado_en_produccion_por_defecto(monkeypatch):
    monkeypatch.delenv("MAPEADOR_PROCESOS_HABILITADO", raising=False)
    assert config.mapeador_procesos_habilitado(True) is False
    assert config.mapeador_procesos_habilitado(False) is True
    for v in ("1", "true", "SI", " on "):
        monkeypatch.setenv("MAPEADOR_PROCESOS_HABILITADO", v)
        assert config.mapeador_procesos_habilitado(True) is True
    for v in ("0", "no", "talvez", "2"):
        monkeypatch.setenv("MAPEADOR_PROCESOS_HABILITADO", v)
        assert config.mapeador_procesos_habilitado(False) is False


def test_procesos_max_invalido_vuelve_a_60(monkeypatch):
    monkeypatch.delenv("MAPEADOR_PROCESOS_MAX", raising=False)
    assert config.mapeador_procesos_max() == 60
    for v in ("abc", "", "0", "-3", "201", "1e2", "60.5", " "):
        monkeypatch.setenv("MAPEADOR_PROCESOS_MAX", v)
        assert config.mapeador_procesos_max() == 60, v
    for v, esperado in (("1", 1), ("200", 200), (" 15 ", 15)):
        monkeypatch.setenv("MAPEADOR_PROCESOS_MAX", v)
        assert config.mapeador_procesos_max() == esperado
    assert config.AREAS_MAX == 20


def test_edicion_avanzada_apagada_en_produccion_por_defecto(monkeypatch):
    monkeypatch.delenv("MAPEADOR_EDICION_AVANZADA_HABILITADA", raising=False)
    assert config.mapeador_edicion_avanzada_habilitada(True) is False
    assert config.mapeador_edicion_avanzada_habilitada(False) is True
    monkeypatch.setenv("MAPEADOR_EDICION_AVANZADA_HABILITADA", "1")
    assert config.mapeador_edicion_avanzada_habilitada(True) is True
    for v in ("0", "no", "talvez"):
        monkeypatch.setenv("MAPEADOR_EDICION_AVANZADA_HABILITADA", v)
        assert config.mapeador_edicion_avanzada_habilitada(False) is False
