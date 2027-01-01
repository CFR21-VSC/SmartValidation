"""IRA: reglas de puntaje del componente. Componentes inventados."""
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
from agentes import redactor_ira_reglas as rg  # noqa: E402


def comp(**cambios):
    c = {"codigo": "COMP-INF-01", "categoria": "infraestructura", "tipo": "servidor", "nombre": "Servidor de ejemplo",
         "guarda_datos_gxp": "no", "detiene_proceso": "no", "redundancia": "no", "deteccion_falla": "no_se_nota"}
    c.update(cambios)
    return c


def calcular(restauracion="si", **cambios):
    return rg.calcular(comp(**cambios), restauracion, rg.catalogo())


def test_severidad_5_4_3_2():
    assert rg.severidad(comp(guarda_datos_gxp="si"), "no") == (5, "datos_sin_restauracion")
    assert rg.severidad(comp(guarda_datos_gxp="si", detiene_proceso="si"), "si") == (4, "datos")
    assert rg.severidad(comp(detiene_proceso="si"), "no") == (3, "detiene_proceso")
    assert rg.severidad(comp(), "no") == (2, "resto")
    # cada motivo que devuelven las reglas tiene su frase en el catalogo, con el mismo valor
    assert {s["clave"]: s["valor"] for s in rg.catalogo()["severidad"]} == {"datos_sin_restauracion": 5, "datos": 4,
                                                                           "detiene_proceso": 3, "resto": 2}


def test_p_inicial_por_tipo_y_d_inicial_3():
    for tipo, p in (("certificado", 3), ("energia", 1), ("climatizacion", 1), ("cortafuegos", 1), ("directorio_de_usuarios", 1),
                    ("base_de_datos", 2), ("otro", 2)):
        c = calcular(tipo=tipo)
        assert (c["P"], c["D"]) == (p, 3), tipo


def test_redundancia_baja_un_paso_con_piso_1():
    assert calcular(tipo="certificado", redundancia="si")["Pres"] == 2
    assert calcular(tipo="servidor", redundancia="si")["Pres"] == 1
    assert calcular(tipo="energia", redundancia="si")["Pres"] == 1
    assert calcular(tipo="certificado", redundancia="no")["Pres"] == 3


def test_deteccion_residual_por_modo():
    for modo, d in (("aviso_automatico", 1), ("revision_periodica", 2), ("no_se_nota", 3)):
        assert rg.detecciones(comp(deteccion_falla=modo)) == (3, d)


def test_indices_y_niveles():
    c = calcular("no", guarda_datos_gxp="si", tipo="base_de_datos", redundancia="si", deteccion_falla="aviso_automatico")
    assert (c["S"], c["P"], c["D"], c["Pres"], c["Dres"], c["RI"], c["RR"]) == (5, 2, 3, 1, 1, 30, 5)
    assert (c["nivel"], c["nivel_residual"], c["motivo"]) == ("ALTO", "MEDIO", "datos_sin_restauracion")


def test_s5_nunca_bajo():
    c = calcular("no", guarda_datos_gxp="si", tipo="energia", deteccion_falla="aviso_automatico")
    assert c["RR"] == 5 and c["nivel_residual"] == "MEDIO"
    assert calcular("si", guarda_datos_gxp="si", tipo="energia", deteccion_falla="aviso_automatico")["nivel_residual"] == "BAJO"


def test_profundidad_por_nivel_inicial():
    assert calcular(tipo="energia")["profundidad"] == "basica"            # 2x1x3 = 6 BAJO
    assert calcular(tipo="servidor")["profundidad"] == "estandar"         # 2x2x3 = 12 MEDIO
    c = calcular(tipo="certificado", guarda_datos_gxp="si", redundancia="si", deteccion_falla="aviso_automatico")
    assert (c["nivel"], c["nivel_residual"], c["profundidad"]) == ("ALTO", "BAJO", "exhaustiva")   # manda el inicial
