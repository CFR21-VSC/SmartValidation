"""Reduccion determinista del lector (agentes/lector_reduccion.py). Todo el texto es inventado."""
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from agentes import lector_entrada as le  # noqa: E402
from agentes import lector_reduccion as lr  # noqa: E402
from _lector_ayudas import (cubre_todas_las_lineas_una_vez_y_en_orden, cuerpo_de, doc, doc_aleatorio, lineas_de_seccion,  # noqa: E402
                            marcador, mayor_pagina, pag, relleno)


def reducir(cuerpo, n=None):
    n = n or len(cuerpo["paginas"])
    return lr.reducir(le.validar(cuerpo, n))


def titulos(r):
    return [s["titulo"] for s in r["secciones"]]


def seccion(r, titulo):
    return next(s for s in r["secciones"] if s["titulo"] == titulo)


def test_titulos_numerados_y_letra_grande_parten_el_manual():
    r = reducir(doc(
        pag(1, ("Texto inicial del documento sin título", 10), *relleno(5), ("1 Descripción general", 16), *relleno(10)),
        pag(2, *relleno(10)),
        pag(3, ("2.1 Requisitos del sistema", 10), *relleno(10), ("Usuarios", 14), *relleno(10)),
        pag(4, *relleno(10))))
    assert r["particion"] == "titulos"
    assert titulos(r) == ["Comienzo del documento", "Descripción general", "Requisitos del sistema", "Usuarios"]
    assert [s["numero"] for s in r["secciones"]] == [None, "1", "2.1", None]
    assert [s["id"] for s in r["secciones"]] == ["s001", "s002", "s003", "s004"]
    assert r["avisos"] == [] or all(a["codigo"] != "sin_titulos" for a in r["avisos"])
    assert r["secciones"][1]["desde"] == {"pagina": 1, "linea": 6}
    assert r["secciones"][2]["desde"] == {"pagina": 3, "linea": 0}
    assert r["tope_caracteres"] == lr.TOPE_CARACTERES == 60000
    assert r["version_reduccion"] == {"legible": "L-RED-0.1", "huella": lr.huella()}


def test_lista_numerada_del_cuerpo_no_es_titulo():
    r = reducir(doc(pag(1, *relleno(3), ("1 Abrir el menú", 10), *relleno(3), ("3.2 Roles", 10), *relleno(3), ("3.3 Otra cosa", 10),
                        *relleno(3), ("3.4 Más datos", 10), *relleno(3))))
    assert r["particion"] == "titulos"
    assert "Abrir el menú" not in titulos(r) and "Roles" in titulos(r)
    assert seccion(r, "Roles")["numero"] == "3.2"
    # un nivel exige medio punto mas que el cuerpo (las alturas se redondean a 0,5)
    r2 = reducir(doc(pag(1, *relleno(3), ("1. Primero", 10.5), *relleno(3), ("2 Segundo", 11), *relleno(3), ("3 Tercero", 10.2), *relleno(3),
                        ("4 Cuarto", 10.5), *relleno(3))))
    assert r2["particion"] == "titulos" and [s["numero"] for s in r2["secciones"] if s["numero"]] == ["1", "2", "4"]
    assert "Tercero" not in titulos(r2)


def test_titulo_numerado_exige_resto_con_letra_y_pocas_palabras():
    larga = "1 " + " ".join(["palabra"] * 13)
    r = reducir(doc(pag(1, *relleno(3), ("2.1 123 numeros", 10), (larga, 10), ("2.2 Uno", 10), *relleno(1), ("2.3 Dos", 10), *relleno(1), ("2.4 Tres", 10), *relleno(3))))
    assert "123 numeros" not in titulos(r) and larga[2:] not in titulos(r)
    assert {"Uno", "Dos", "Tres"} <= set(titulos(r))


def test_lineas_terminadas_en_puntuacion_no_son_titulo():
    r = reducir(doc(pag(1, *relleno(3), ("Esto parece título.", 16), ("Otro,", 16), ("Otro más;", 16), *relleno(3))))
    assert r["particion"] == "bloques"


def test_marcadores_mandan_si_hay_tres_o_mas():
    cuerpo = doc(
        pag(1, *relleno(10)),
        pag(2, *relleno(2), ("Instalación del sistema base", 10), *relleno(8)),
        pag(3, *relleno(10)),
        pag(4, *relleno(10)),
        marcadores=[marcador("Presentación", 1, 0), marcador("Instalación del sistema", 2, 1), marcador("Anexo sin coincidencia", 4, 2),
                    marcador("Detalle profundo", 3, 3)])
    r = reducir(cuerpo)
    assert r["particion"] == "marcadores"
    # el de nivel 3 se ignora; la seccion que cruza la pagina 3 se corta ahi
    assert titulos(r) == ["Presentación", "Instalación del sistema", "Instalación del sistema (continúa)", "Anexo sin coincidencia"]
    assert [s["desde"] for s in r["secciones"]] == [{"pagina": 1, "linea": 0}, {"pagina": 2, "linea": 2}, {"pagina": 3, "linea": 0}, {"pagina": 4, "linea": 0}]


def test_marcadores_repetidos_se_unen_y_conservan_el_primer_titulo():
    cuerpo = doc(pag(1, *relleno(10)), pag(2, *relleno(10)), pag(3, *relleno(10)), pag(4, *relleno(10)),
                 marcadores=[marcador("Uno", 1), marcador("Otro nombre", 1), marcador("Dos", 3), marcador("Tres", 4)])
    r = reducir(cuerpo)
    assert r["particion"] == "marcadores" and titulos(r) == ["Uno", "Dos", "Tres"]


def test_dos_marcadores_no_alcanzan_y_se_usan_los_titulos():
    cuerpo = doc(pag(1, ("1 Primero", 16), *relleno(10)), pag(2, ("2 Segundo", 16), *relleno(10)), pag(3, ("3 Tercero", 16), *relleno(10)),
                 marcadores=[marcador("Uno", 1), marcador("Dos", 2)])
    r = reducir(cuerpo)
    assert r["particion"] == "titulos" and titulos(r) == ["Primero", "Segundo", "Tercero"]


def test_sin_titulos_bloques_de_cinco_paginas_con_aviso():
    r = reducir(doc(*[pag(i, *relleno(6)) for i in range(1, 13)]), 12)
    assert r["particion"] == "bloques" and titulos(r)[:3] == ["Páginas 1 a 2", "Páginas 3 a 7", "Páginas 8 a 12"]
    assert {"codigo": "sin_titulos", "mensaje": lr.AVISO_SIN_TITULOS} in r["avisos"]
    assert lr.AVISO_SIN_TITULOS == ("Este manual no tiene títulos reconocibles: se partió cada 5 páginas. Revisá la selección con más cuidado.")
    assert [s["siempre"] for s in r["secciones"]] == [True, False, False]


def test_bloques_con_un_ultimo_bloque_corto():
    r = reducir(doc(*[pag(i, *relleno(6)) for i in range(1, 9)]), 8)
    assert titulos(r) == ["Páginas 1 a 2", "Páginas 3 a 7", "Páginas 8 a 8"]


def test_encabezado_repetido_en_cada_pagina_no_es_titulo():
    paginas = [pag(i, ("Manual de usuario v2", 16), *relleno(6), (f"Página {i}", 16)) for i in range(1, 7)]
    r = reducir(doc(*paginas))
    assert r["particion"] == "bloques" and "Manual de usuario v2" not in titulos(r)
    # «Página N» nunca es titulo aunque no se repita el texto
    r2 = reducir(doc(pag(1, *relleno(5), ("Página 1", 16), *relleno(5)), pag(2, *relleno(5), ("page 2", 16), ("Page 3 of 9", 16)), pag(3, *relleno(5))))
    assert r2["particion"] == "bloques"


def test_dos_primeras_paginas_siempre_y_corte_en_la_pagina_3():
    paginas = [pag(1, ("Introducción al sistema", 16), *relleno(10))] + [pag(i, *relleno(10)) for i in range(2, 7)]
    paginas += [pag(7, ("Roles de usuario", 16), *relleno(10)), pag(8, ("Soporte técnico", 16), *relleno(10))]
    r = reducir(doc(*paginas))
    s1, s2, s3 = r["secciones"][:3]
    assert s1["titulo"] == "Introducción al sistema" and s1["siempre"] and s1["elegida"] and s1["motivo"] is None
    assert (s1["pagina_desde"], s1["pagina_hasta"]) == (1, 2) and s1["hasta"] == {"pagina": 3, "linea": 0}
    assert s2["titulo"] == "Introducción al sistema (continúa)" and not s2["siempre"]
    assert (s2["pagina_desde"], s2["pagina_hasta"]) == (3, 6) and s2["desde"] == {"pagina": 3, "linea": 0}
    assert s3["titulo"] == "Roles de usuario" and not s3["siempre"]


def test_las_dos_primeras_paginas_entran_aunque_puntuen_bajo_o_digan_historial():
    r = reducir(doc(pag(1, ("Presentación", 16), *relleno(10)), pag(2, ("Historial de revisiones", 16), *relleno(10)),
                    pag(3, ("Funcionalidades", 16), *relleno(10)), pag(4, ("Cierre", 16), *relleno(10))))
    h = seccion(r, "Historial de revisiones")
    assert h["siempre"] and h["elegida"] and h["motivo"] is None and h["puntaje"] == 0
    assert seccion(r, "Presentación")["elegida"]


def test_seccion_de_mas_de_15000_se_parte_por_paginas():
    paginas = [pag(1, ("Introducción", 16), *relleno(10)), pag(2, *relleno(10))]
    paginas += [pag(3, ("Funcionalidades", 16), *relleno(80))] + [pag(i, *relleno(80)) for i in range(4, 13)]
    paginas += [pag(13, ("Soporte", 16), *relleno(10))]
    entrada = le.validar(doc(*paginas), 13)
    r = lr.reducir(entrada)
    partes = [s for s in r["secciones"] if s["titulo"].startswith("Funcionalidades")]
    assert [s["titulo"] for s in partes] == [f"Funcionalidades (parte {k} de 3)" for k in (1, 2, 3)]
    assert all(s["caracteres"] <= lr.MAX_SECCION for s in partes)
    assert [(s["pagina_desde"], s["pagina_hasta"]) for s in partes] == [(3, 6), (7, 10), (11, 12)]
    assert cubre_todas_las_lineas_una_vez_y_en_orden(r, entrada)


def test_pagina_sola_mas_larga_que_el_maximo_va_sola():
    grande = [("x" * 900 + " fin", 10)] * 19                 # ~17.000 caracteres en una pagina (el limite es 20.000)
    paginas = [pag(1, *relleno(10)), pag(2, *relleno(10)), pag(3, ("Funcionalidades", 16), *grande), pag(4, *relleno(10)),
               pag(5, ("Soporte", 16), *relleno(10)), pag(6, ("Cierre", 16), *relleno(10))]
    r = reducir(doc(*paginas))
    assert seccion(r, "Funcionalidades (parte 1 de 2)")["caracteres"] > lr.MAX_SECCION
    assert [(s["pagina_desde"], s["pagina_hasta"]) for s in r["secciones"] if s["titulo"].startswith("Funcionalidades")] == [(3, 3), (4, 4)]


def _manual_con_secciones_de_servicio():
    # p. 1-2: texto previo; luego una seccion por pagina
    paginas = [pag(1, *relleno(10)), pag(2, *relleno(10)),
               pag(3, ("Índice", 16), *relleno(10)),
               pag(4, ("Aviso legal", 16), ("Todos los derechos reservados.", 10), ("Uso interno.", 10)),
               pag(5, ("Contents", 16), *relleno(10)),
               pag(6, ("Tabla rara", 16), *[("Algo ..... 12", 10)] * 20),
               pag(7, ("Notas", 16), ("Una nota corta.", 10)),
               pag(8, ("Desarrollo", 16), *relleno(10))]
    return paginas


def test_indice_y_legal_por_titulo_y_por_forma():
    r = reducir(doc(*_manual_con_secciones_de_servicio()))
    assert [(s["titulo"], s["motivo"]) for s in r["secciones"] if s["pagina_desde"] >= 3] == [
        ("Índice", "indice_o_legal"), ("Aviso legal", "indice_o_legal"), ("Contents", "indice_o_legal"),
        ("Tabla rara", "indice_o_legal"), ("Notas", "casi_vacia"), ("Desarrollo", "sin_palabras")]
    assert not any(s["elegida"] for s in r["secciones"] if s["motivo"])


def test_exclusion_por_frase_de_dos_palabras_al_comienzo():
    r = reducir(doc(pag(1, *relleno(10)), pag(2, *relleno(10)), pag(3, ("Aviso legal y privacidad", 16), *relleno(10)),
                    pag(4, ("Contenido útil", 16), *relleno(10)), pag(5, ("Glosario de términos", 16), *relleno(10))))
    assert seccion(r, "Aviso legal y privacidad")["motivo"] == "indice_o_legal"
    assert seccion(r, "Contenido útil")["motivo"] == "sin_palabras"           # «contenido» es una sola palabra: solo igualdad
    assert seccion(r, "Glosario de términos")["motivo"] == "sin_palabras"


def test_casi_vacia():
    r = reducir(doc(*_manual_con_secciones_de_servicio()))
    s = seccion(r, "Notas")
    assert s["caracteres"] < lr.CASI_VACIA and s["motivo"] == "casi_vacia" and not s["elegida"]
    assert r["resumen"]["descartadas"]["casi_vacia"] == 1


def test_titulo_pesa_el_triple():
    r = reducir(doc(pag(1, ("Preliminares", 16), *relleno(10)), pag(2, *relleno(10)),
                    pag(3, ("Instalación", 16), *relleno(10)),
                    pag(4, ("Detalles", 16), ("paso de instalacion hecho", 10), *relleno(10)),
                    pag(5, ("Cierre", 16), *relleno(10))))
    a, b = seccion(r, "Instalación"), seccion(r, "Detalles")
    assert (a["puntaje"], a["apartado_principal"], a["apartados"]) == (3, "donde", ["donde"])
    assert (b["puntaje"], b["apartado_principal"], b["apartados"]) == (1, "donde", ["donde"])
    assert b["motivo"] == "sin_palabras" and a["elegida"]            # 3 alcanza el minimo; 1 no


def test_palabra_en_titulo_y_cuerpo_suma_cuatro_y_presencia_no_cuenta_repeticiones():
    r = reducir(doc(pag(1, ("Preliminares", 16), *relleno(10)), pag(2, *relleno(10)),
                    pag(3, ("Instalación", 16), ("la instalación; instalación: instalación", 10), *relleno(10)),
                    pag(4, ("Cierre", 16), *relleno(10)), pag(5, ("Fin", 16), *relleno(10))))
    assert seccion(r, "Instalación")["puntaje"] == 4


def test_bordes_de_palabra_y_acentos():
    r = reducir(doc(pag(1, ("Preliminares", 16), *relleno(10)), pag(2, *relleno(10)),
                    pag(3, ("Detalles", 16), ("instalaciones reinstalacion xapi apix", 10), ("api. (iq) OQ-3", 10), *relleno(10)),
                    pag(4, ("Cierre", 16), *relleno(10)), pag(5, ("Fin", 16), *relleno(10))))
    s = seccion(r, "Detalles")
    assert s["puntaje"] == 3 and set(s["apartados"]) == {"conexiones", "pruebas"}      # api (1), iq y oq (1 cada una en «pruebas»)
    assert s["apartados"] == ["pruebas", "conexiones"]       # mayor puntaje primero: pruebas 2 contra conexiones 1


def test_frase_de_varias_palabras_exige_bordes():
    r = reducir(doc(pag(1, ("Preliminares", 16), *relleno(10)), pag(2, *relleno(10)),
                    pag(3, ("Detalles", 16), ("la pista de auditoria y el registro de auditoria", 10), ("xregistro de auditoriax", 10), *relleno(10)),
                    pag(4, ("Cierre", 16), *relleno(10)), pag(5, ("Fin", 16), *relleno(10))))
    assert seccion(r, "Detalles")["puntaje"] == 2


def _manual_para_el_tope(n_secciones, tam, extra_pruebas=None):
    paginas = [pag(1, *relleno(10)), pag(2, *relleno(10))]
    for k in range(n_secciones):
        paginas.append(pag(3 + k, *cuerpo_de(tam, extra=[(f"Sección {chr(65 + k)}", 16), ("introduccion proposito overview introduction purpose about", 10)])))
    if extra_pruebas:
        paginas.append(pag(3 + n_secciones, *cuerpo_de(extra_pruebas, extra=[("Aceptación", 16)])))
    return doc(*paginas)


def test_reserva_por_apartado_no_deja_afuera_las_pruebas():
    r = reducir(_manual_para_el_tope(10, 8000, extra_pruebas=5000))
    pruebas = seccion(r, "Aceptación")
    que_hace = [s for s in r["secciones"] if s["titulo"].startswith("Sección")]
    assert pruebas["puntaje"] == 3 and all(s["puntaje"] == 6 for s in que_hace)
    assert pruebas["elegida"] and pruebas["motivo"] is None and pruebas["apartado_principal"] == "pruebas"
    assert sum(s["caracteres"] for s in r["secciones"] if s["elegida"]) <= lr.TOPE_CARACTERES
    assert sum(1 for s in que_hace if s["elegida"]) == 6            # 6 x ~8.000 + 5.000 + paginas 1-2 caben en 60.000; siete no


def test_el_tope_nunca_se_supera_y_lo_que_no_entra_dice_tope():
    r = reducir(_manual_para_el_tope(10, 8000, extra_pruebas=5000))
    elegidas = sum(s["caracteres"] for s in r["secciones"] if s["elegida"])
    assert elegidas <= lr.TOPE_CARACTERES and r["resumen"]["caracteres_elegidos"] == elegidas
    no_entran = [s for s in r["secciones"] if s["puntaje"] >= lr.PUNTAJE_MIN and not s["elegida"]]
    assert no_entran and all(s["motivo"] == "tope" for s in no_entran)
    assert r["resumen"]["descartadas"]["tope"] == len(no_entran)
    assert r["resumen"]["elegidas"] == sum(1 for s in r["secciones"] if s["elegida"]) and r["resumen"]["total"] == len(r["secciones"])


def test_las_siempre_entran_primero_y_cuentan_para_el_tope():
    # C5: el tope cuenta todo lo elegido, las «siempre» incluidas
    r = reducir(_manual_para_el_tope(10, 8000))
    siempre = sum(s["caracteres"] for s in r["secciones"] if s["siempre"])
    elegidas = sum(s["caracteres"] for s in r["secciones"] if s["elegida"])
    assert siempre > 0 and elegidas <= max(lr.TOPE_CARACTERES, siempre)
    assert elegidas > siempre                                          # hubo relleno: no basta con las dos primeras paginas


def test_con_las_dos_primeras_paginas_al_maximo_el_tope_se_respeta():
    paginas = [pag(1, *cuerpo_de(19900, extra=[("Uno", 16)])), pag(2, *cuerpo_de(19900, extra=[("Dos", 16)]))]
    paginas += [pag(3 + k, *cuerpo_de(18000, extra=[(f"Parte {k}", 16), ("introduccion proposito overview", 10)])) for k in range(3)]
    r = reducir(doc(*paginas))
    siempre = sum(s["caracteres"] for s in r["secciones"] if s["siempre"])
    elegidas = sum(s["caracteres"] for s in r["secciones"] if s["elegida"])
    assert 39000 < siempre <= lr.TOPE_CARACTERES and elegidas <= lr.TOPE_CARACTERES
    assert elegidas > siempre                                  # sobra capacidad (TOPE - siempre) y se usa


def test_empate_gana_la_mas_cercana_al_principio():
    r = reducir(_manual_para_el_tope(5, 14000))
    secs = [s for s in r["secciones"] if s["titulo"].startswith("Sección")]
    assert [s["puntaje"] for s in secs] == [6] * 5
    assert [s["elegida"] for s in secs] == [True, True, True, True, False] and secs[4]["motivo"] == "tope"


def test_ninguna_con_puntaje_minimo_da_aviso():
    paginas = [pag(1, ("Alfa", 16), *relleno(10)), pag(2, *relleno(10)), pag(3, ("Beta", 16), *relleno(10)), pag(4, ("Gama", 16), *relleno(10))]
    r = reducir(doc(*paginas))
    assert {"codigo": "sin_puntaje", "mensaje": lr.AVISO_SIN_PUNTAJE} in r["avisos"]
    assert lr.AVISO_SIN_PUNTAJE == "No encontré secciones que hablen de lo que la ficha necesita. Elegí a mano."
    assert all(s["motivo"] == "sin_palabras" for s in r["secciones"] if not s["siempre"])
    assert r["resumen"]["descartadas"]["sin_palabras"] == 2


def test_con_puntaje_no_hay_aviso_de_puntaje():
    r = reducir(_manual_para_el_tope(3, 4000))
    assert all(a["codigo"] != "sin_puntaje" for a in r["avisos"])


def test_caracteres_y_posiciones():
    paginas = [pag(1, ("Preliminares", 16), *relleno(4)), pag(2, *relleno(4)),
               pag(3, ("Instalación", 16), *relleno(4), ("", 10), ("otra", 10)),
               pag(4),                                              # pagina sin lineas en el medio
               pag(5, ("Roles", 16), *relleno(4)), pag(6, *relleno(4))]
    entrada = le.validar(doc(*paginas), 6)
    r = lr.reducir(entrada)
    assert cubre_todas_las_lineas_una_vez_y_en_orden(r, entrada)
    for s in r["secciones"]:
        assert s["caracteres"] == len("\n".join(t for t in lineas_de_seccion(entrada, s) if t))
    assert [s["hasta"] for s in r["secciones"][:-1]] == [s["desde"] for s in r["secciones"][1:]]
    assert r["secciones"][-1]["hasta"] == {"pagina": 7, "linea": 0}
    s_inst = seccion(r, "Instalación")
    assert s_inst["hasta"] == {"pagina": 5, "linea": 0} and s_inst["pagina_hasta"] == 3     # hasta exclusivo; la pagina 4 no tiene lineas


def test_pagina_hasta_es_la_de_la_ultima_linea_incluida():
    entrada = le.validar(doc(pag(1, ("Presentación", 16), *relleno(6)), pag(2, *relleno(6)), pag(3, ("Roles", 16), *relleno(6)),
                             pag(4, ("Cierre", 16), *relleno(6))), 4)
    r = lr.reducir(entrada)
    primera = r["secciones"][0]
    assert primera["hasta"] == {"pagina": 3, "linea": 0} and primera["pagina_hasta"] == 2


def test_la_primera_posicion_apunta_a_una_linea_existente():
    entrada = le.validar(doc(pag(1), pag(2, ("Uno", 16), *relleno(6)), pag(3, ("Dos", 16), *relleno(6)), pag(4, ("Tres", 16), *relleno(6)),
                             pag(5, *relleno(6))), 5)
    r = lr.reducir(entrada)
    assert r["secciones"][0]["desde"] == {"pagina": 2, "linea": 0} and cubre_todas_las_lineas_una_vez_y_en_orden(r, entrada)


def test_paginas_sin_texto():
    r = reducir(doc(*[pag(i, *relleno(2)) for i in range(1, 9)], pag(9, ("a", 10)), pag(10)))
    assert r["paginas_sin_texto"] == [9, 10]
    assert reducir(doc(pag(1, *relleno(2))))["paginas_sin_texto"] == []


def test_documento_de_dos_paginas_es_todo_siempre():
    r = reducir(doc(pag(1, *relleno(10)), pag(2, *relleno(10))))
    assert all(s["siempre"] and s["elegida"] for s in r["secciones"]) and len(r["secciones"]) == 1


def test_es_determinista():
    cuerpo = _manual_para_el_tope(8, 7000, extra_pruebas=4000)
    a = lr.reducir(le.validar(cuerpo, len(cuerpo["paginas"])))
    b = lr.reducir(le.validar(cuerpo, len(cuerpo["paginas"])))
    ja = json.dumps(a, sort_keys=True, ensure_ascii=False)
    assert ja == json.dumps(b, sort_keys=True, ensure_ascii=False)
    # y no depende del orden de insercion de las claves de la entrada
    invertida = {"marcadores": cuerpo["marcadores"], "paginas": [{"lineas": [{"h": l["h"], "t": l["t"]} for l in p["lineas"]], "n": p["n"]}
                                                                 for p in cuerpo["paginas"]]}
    assert ja == json.dumps(lr.reducir(le.validar(invertida, len(cuerpo["paginas"]))), sort_keys=True, ensure_ascii=False)


def test_formas_raras_conservan_los_invariantes():
    rnd = random.Random(7)
    for _ in range(30):
        cuerpo, n = doc_aleatorio(rnd)
        entrada = le.validar(cuerpo, n)
        r = lr.reducir(entrada)
        assert cubre_todas_las_lineas_una_vez_y_en_orden(r, entrada)
        elegidas = sum(s["caracteres"] for s in r["secciones"] if s["elegida"])
        siempre = sum(s["caracteres"] for s in r["secciones"] if s["siempre"])
        assert elegidas <= max(lr.TOPE_CARACTERES, siempre)                       # C5
        assert all(s["caracteres"] <= max(lr.MAX_SECCION, mayor_pagina(entrada)) for s in r["secciones"])
        assert all((s["motivo"] is None) == s["elegida"] for s in r["secciones"])
        assert all(s["pagina_hasta"] <= 2 for s in r["secciones"] if s["siempre"])
        assert all(s["elegida"] for s in r["secciones"] if s["siempre"])
        assert [s["id"] for s in r["secciones"]] == [f"s{i:03d}" for i in range(1, len(r["secciones"]) + 1)]
        assert all(s["motivo"] in (None, *lr.MOTIVOS) for s in r["secciones"])
        assert all(s["apartado_principal"] == (s["apartados"][0] if s["apartados"] else None) for s in r["secciones"])
        assert r == lr.reducir(entrada)


def test_motivos_y_descartadas_cuadran():
    r = reducir(doc(*_manual_con_secciones_de_servicio()))
    cuenta = {m: 0 for m in lr.MOTIVOS}
    for s in r["secciones"]:
        if s["motivo"]:
            cuenta[s["motivo"]] += 1
    assert r["resumen"]["descartadas"] == cuenta and list(r["resumen"]["descartadas"]) == list(lr.MOTIVOS)


def test_no_hay_retroceso_catastrofico_ni_trabajo_cuadratico():
    # lineas de puntos y de digitos: la forma «Algo ..... 12» se evalua sin expresiones regulares con retroceso
    hostil = [("." * 1900 + "1", 10)] * 5 + [("1" * 1900, 10)] * 5
    t0 = time.monotonic()
    reducir(doc(*[pag(i, *hostil) for i in range(1, 6)]))
    # peor caso de secciones: titulo y cuerpo alternados (los titulos no se funden): se pasa a bloques
    paginas = [pag(i, *[x for j in range(250) for x in ((f"Tema número {i}-{j}", 16), ("cuerpo de la sección", 10))]) for i in range(1, 41)]
    r = reducir(doc(*paginas))
    assert r["particion"] == "bloques" and len(r["secciones"]) <= lr.MAX_SECCIONES
    assert time.monotonic() - t0 < 10


def test_mas_de_2000_secciones_caen_a_la_particion_siguiente_con_aviso():
    assert lr.MAX_SECCIONES == 2000
    paginas = [pag(i, *[x for j in range(60) for x in ((f"Tema número {i}-{j}", 16), ("cuerpo de la sección", 10))]) for i in range(1, 40)]
    r = reducir(doc(*paginas))                              # 39 x 60 = 2340 titulos
    assert r["particion"] == "bloques" and {"codigo": "sin_titulos", "mensaje": lr.AVISO_SIN_TITULOS} in r["avisos"]
    marcadores = [marcador(f"Tema {k}", 1 + k % 3) for k in range(2000)]
    ok = reducir(doc(pag(1, *relleno(5)), pag(2, *relleno(5)), pag(3, *relleno(5)), marcadores=marcadores))
    assert ok["particion"] == "marcadores"                  # 2000 en pie de igualdad con el tope: se acepta


def test_alturas_se_comparan_sin_redondear():
    # cuerpo 10; 10.3 no alcanza «cuerpo + 0,5» (con un nivel) aunque redondee a 10.5
    r = reducir(doc(pag(1, *relleno(3), ("1 Aaa", 10.3), *relleno(3), ("2 Bbb", 10.5), *relleno(3), ("3 Ccc", 10.5), *relleno(3), ("4 Ddd", 10.5), *relleno(3))))
    assert r["particion"] == "titulos" and titulos(r) == ["Comienzo del documento", "Bbb", "Ccc", "Ddd"]
    # 11.3 no llega a 1,15 x 10 = 11.5 (redondeado 11.5 llegaria)
    r = reducir(doc(pag(1, *relleno(3), ("Eee", 11.3), *relleno(3), ("Fff", 11.5), *relleno(3), ("Ggg", 11.5), *relleno(3), ("Hhh", 11.5), *relleno(3))))
    assert titulos(r) == ["Comienzo del documento", "Fff", "Ggg", "Hhh"]
    # dos niveles: 9.8 < cuerpo no es titulo (redondeado seria 10)
    r = reducir(doc(pag(1, *relleno(3), ("1.1 Iii", 9.8), *relleno(3), ("1.2 Jjj", 10), *relleno(3), ("1.3 Kkk", 10), *relleno(3), ("1.4 Lll", 10), *relleno(3))))
    assert titulos(r) == ["Comienzo del documento", "Jjj", "Kkk", "Lll"]


def test_lineas_de_indice_con_numeracion_no_son_titulo():
    r = reducir(doc(pag(1, *relleno(3), ("1.1 Tema uno ..... 3", 10), *relleno(1), ("1.2 Tema dos ..... 5", 10), *relleno(1), ("1.3 Tema tres ..... 7", 10), *relleno(3))))
    assert r["particion"] == "bloques"


def test_el_texto_del_documento_no_sale_en_ninguna_parte_de_la_salida_salvo_titulos_y_numeros():
    canario = "CANARIO-Q7-RARO"
    r = reducir(doc(pag(1, ("Presentación", 16), (canario, 10), *relleno(10)), pag(2, *relleno(10)), pag(3, ("Roles", 16), *relleno(10)),
                    pag(4, ("Cierre", 16), *relleno(10))))
    assert canario not in json.dumps(r, ensure_ascii=False)      # la salida lleva posiciones, titulos y numeros: no el cuerpo


def test_solo_la_linea_de_indice_con_guia_de_puntos_deja_de_ser_titulo():
    for indice in ("1.1 Tema ..... 3", "1.1 Tema . . . . 3", "1.1 Tema … 12", "1.1 Tema.....7"):
        r = reducir(doc(pag(1, *relleno(3), (indice, 10), *relleno(1), ("1.2 Otro ..... 4", 10), *relleno(1), ("1.3 Y otro ..... 5", 10), *relleno(3))))
        assert r["particion"] == "bloques", indice
    r = reducir(doc(pag(1, *relleno(3), ("Capítulo 1", 16), *relleno(3), ("2.3 Requisitos de la Parte 11", 10), *relleno(3), ("Anexo 11", 16), *relleno(3))))
    assert r["particion"] == "titulos" and titulos(r) == ["Comienzo del documento", "Capítulo 1", "Requisitos de la Parte 11", "Anexo 11"]


def _manual_de_titulos_por_marcador(n_titulos, con_preambulo):
    paginas, marcadores = [], []
    for p in range(1, 41):
        lineas = list(relleno(1)) if (p == 1 and con_preambulo) else []
        for j in range(n_titulos // 40):
            k = (p - 1) * (n_titulos // 40) + j
            lineas.append((f"Tema {k:04d} del manual", 10))
            marcadores.append(marcador(f"Tema {k:04d} del manual", p))
        lineas += relleno(1)
        paginas.append(pag(p, *lineas))
    return doc(*paginas, marcadores=marcadores)


def test_el_total_de_secciones_con_el_preambulo_nunca_supera_el_tope():
    # 2000 titulos y un preambulo: son 2001 secciones; esa particion no sirve y se pasa a la siguiente
    r = reducir(_manual_de_titulos_por_marcador(2000, con_preambulo=True))
    assert r["particion"] != "marcadores" and len(r["secciones"]) <= lr.MAX_SECCIONES
    # 2000 titulos sin preambulo (el primero abre en la primera linea): entran justos
    ok = reducir(_manual_de_titulos_por_marcador(2000, con_preambulo=False))
    assert ok["particion"] == "marcadores" and len(ok["secciones"]) == 2000
