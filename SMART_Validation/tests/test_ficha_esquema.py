import json, pytest
from ficha import esquema as e
from ficha.esquema import ErrorFicha

def test_ficha_vacia_tiene_todas_las_claves_en_pendiente():
    f = e.ficha_vacia()
    assert f["esquema"] == 1 and f["descartes"] == {}
    for clave, spec in e.catalogo()["campos"].items():
        area, k = clave.split(".")
        d = f["areas"][area][k]
        assert d["valor"] is None and d["origen"] == {"tipo": "pendiente", "ref": None, "por": None, "en": None}
    assert set(f["listas"]) == {"roles_usuarios", "procesos", "interfaces", "documentos_cliente", "componentes"}
    assert all(v == [] for v in f["listas"].values())

def test_lista_cerrada_rechaza_lo_que_no_esta():
    with pytest.raises(ErrorFicha) as x:
        e.validar_valor("instalacion.alojamiento", "en_la_luna")
    assert x.value.campo == "instalacion.alojamiento"
    assert e.validar_valor("instalacion.alojamiento", "nube_proveedor") == "nube_proveedor"

def test_largo_maximo_exacto():
    assert e.validar_valor("instalacion.planta", "x" * 120) == "x" * 120
    with pytest.raises(ErrorFicha): e.validar_valor("instalacion.planta", "x" * 121)

def test_texto_se_recorta_y_vacio_es_none():
    assert e.validar_valor("instalacion.planta", "  Pilar  ") == "Pilar"
    assert e.validar_valor("instalacion.planta", "   ") is None
    assert e.validar_valor("instalacion.planta", None) is None

@pytest.mark.parametrize("malo", ["a\x00b", "a\x07b", "a\x1bb", "a\x7fb", 5, True, ["x"], {"a": 1}])
def test_texto_con_control_o_tipo_ajeno_se_rechaza(malo):
    with pytest.raises(ErrorFicha): e.validar_valor("instalacion.planta", malo)

def test_el_salto_de_linea_se_acepta_solo_en_descripciones():
    assert e.validar_valor("ia.detalle", "uno\ndos") == "uno\ndos"
    with pytest.raises(ErrorFicha): e.validar_valor("instalacion.planta", "uno\ndos")

def test_fecha_real():
    assert e.validar_valor("proveedor.evaluacion_fecha", "2026-12-10") == "2026-12-10"
    for malo in ("2026-02-30", "10/12/2026", "2026-12-10T00:00", 20261210):
        with pytest.raises(ErrorFicha): e.validar_valor("proveedor.evaluacion_fecha", malo)

def test_entero_de_la_lista_de_roles_no_acepta_bool_ni_texto():
    assert e.validar_columna("roles_usuarios", "cantidad", 22) == 22
    assert e.validar_columna("roles_usuarios", "cantidad", None) is None
    for malo in (-1, 100001, True, "22", 2.5):
        with pytest.raises(ErrorFicha): e.validar_columna("roles_usuarios", "cantidad", malo)

def test_clave_desconocida_falla_cerrado():
    with pytest.raises(ErrorFicha): e.validar_valor("identificacion.inventada", "x")
    with pytest.raises(ErrorFicha): e.validar_columna("procesos", "inventada", "x")
    with pytest.raises(ErrorFicha): e.validar_columna("lista_inventada", "nombre", "x")

def test_campos_no_editables_marcados():
    cat = e.catalogo()["campos"]
    assert cat["identificacion.categoria_gamp"]["editable"] is False
    assert cat["mantenimiento.estado_validado"]["editable"] is False
    assert cat["instalacion.planta"]["editable"] is True

def test_fuente_prueba_exige_codigo_de_caso():
    assert e.validar_fuente({"tipo": "prueba", "ref": "TC-OQ-021"}) == {"tipo": "prueba", "ref": "TC-OQ-021"}
    for malo in ({"tipo": "prueba", "ref": "hola"}, {"tipo": "prueba", "ref": "TC-OQ-21"}, {"tipo": "prueba"}):
        with pytest.raises(ErrorFicha): e.validar_fuente(malo)

def test_fuente_solo_acepta_tipos_declarables():
    for t in ("editado", "pendiente", "otro"):
        with pytest.raises(ErrorFicha): e.validar_fuente({"tipo": t, "ref": "x"})
    assert e.validar_fuente(None) is None
    assert e.validar_fuente({"tipo": "documento", "ref": "Manual de instalación, p. 7"})["tipo"] == "documento"
    with pytest.raises(ErrorFicha): e.validar_fuente({"tipo": "documento", "ref": "x" * 201})

def test_motivo():
    assert e.validar_motivo(None, obligatorio=False) is None
    for malo in (None, "", "   ", "corto", "x" * 9, "x" * 501, 123):
        with pytest.raises(ErrorFicha) as x: e.validar_motivo(malo, obligatorio=True)
        assert x.value.campo == "motivo"
    assert e.validar_motivo("  Cambio de proveedor.  ", obligatorio=True) == "Cambio de proveedor."
    assert len(e.validar_motivo("x" * 500, obligatorio=True)) == 500

def test_catalogo_es_json_y_lista_las_cinco_origenes():
    cat = e.catalogo()
    json.dumps(cat)
    assert cat["origenes"] == ["prueba", "documento", "declarado", "editado", "pendiente"]
    assert cat["estados"] == list(e.ESTADOS)

def test_huella_valor_estable_y_distinta():
    assert e.huella_valor("alta") == e.huella_valor("alta") != e.huella_valor("media")
    assert len(e.huella_valor("alta")) == 64

def test_es_pendiente_y_origen_y_ids():
    assert e.es_pendiente({"valor": None, "origen": e.origen("editado")})
    assert e.es_pendiente({"valor": "", "origen": e.origen("editado")})
    assert e.es_pendiente({"valor": "x", "origen": e.origen("pendiente")})
    assert not e.es_pendiente({"valor": "x", "origen": e.origen("editado", por="u", en=1.0)})
    assert e.es_pendiente({"id": "r1", "datos": {"a": None, "b": ""}, "origen": e.origen("editado")})
    assert not e.es_pendiente({"id": "r1", "datos": {"a": 0}, "origen": e.origen("editado")})
    i = e.nuevo_id_fila()
    assert len(i) == 9 and i[0] == "r" and int(i[1:], 16) >= 0
    assert e.origen("documento", ref="x") == {"tipo": "documento", "ref": "x", "por": None, "en": None}


def test_catalogo_no_comparte_estructuras_con_el_esquema():
    cat = e.catalogo()
    cat["campos"]["instalacion.alojamiento"]["valores"].append("en_la_luna")
    cat["campos"]["instalacion.planta"]["max"] = 1
    cat["listas"]["procesos"]["gxp"]["valores"].clear()
    assert e.validar_valor("instalacion.planta", "x" * 120) == "x" * 120
    assert e.validar_valor("instalacion.alojamiento", "local") == "local"
    with pytest.raises(ErrorFicha): e.validar_valor("instalacion.alojamiento", "en_la_luna")
    assert e.validar_columna("procesos", "gxp", "si") == "si"
    assert e.catalogo()["campos"]["instalacion.alojamiento"]["valores"][-1] == "otro"


def test_codigo_de_caso_y_fecha_solo_con_digitos_ascii():
    with pytest.raises(ErrorFicha): e.validar_fuente({"tipo": "prueba", "ref": "TC-OQ-\u0660\u0662\u0661"})
    with pytest.raises(ErrorFicha): e.validar_valor("proveedor.evaluacion_fecha", "\u0662\u0660\u0662\u0666-12-10")


@pytest.mark.parametrize("malo", ["a\u202eb", "a\u200bb", "a\u200fb", "a\u2060b", "a\u2066b", "a\ufeffb", "a\u0085b", "a\u009fb"])
def test_invisibles_y_controles_c1_se_rechazan(malo):
    with pytest.raises(ErrorFicha): e.validar_valor("instalacion.planta", malo)
    with pytest.raises(ErrorFicha): e.validar_valor("ia.detalle", malo)
    with pytest.raises(ErrorFicha): e.validar_columna("procesos", "nombre", malo)
    with pytest.raises(ErrorFicha): e.validar_fuente({"tipo": "documento", "ref": malo})
    with pytest.raises(ErrorFicha): e.validar_motivo("motivo largo " + malo, obligatorio=True)


def test_es_pendiente_tolera_formas_raras():
    for raro in (None, [], "x", 5, {}, {"datos": None}, {"datos": []}, {"datos": "x"}, {"origen": "x", "valor": None}):
        assert e.es_pendiente(raro) is True


def test_validar_columna_texto_lista_y_fecha():
    assert e.validar_columna("procesos", "nombre", "  Pesada ") == "Pesada"
    assert e.validar_columna("procesos", "nombre", "  ") is None
    with pytest.raises(ErrorFicha): e.validar_columna("procesos", "nombre", "x" * 201)
    assert e.validar_columna("interfaces", "sentido", "ambos") == "ambos"
    with pytest.raises(ErrorFicha): e.validar_columna("interfaces", "sentido", "otro")
    assert e.validar_columna("documentos_cliente", "fecha", "2026-12-10") == "2026-12-10"
    with pytest.raises(ErrorFicha): e.validar_columna("documentos_cliente", "fecha", "2026-13-01")


def test_fuente_documento_con_ref_vacia():
    for malo in ({"tipo": "documento", "ref": ""}, {"tipo": "documento", "ref": "   "}, {"tipo": "documento"}):
        with pytest.raises(ErrorFicha): e.validar_fuente(malo)


# ------------------------------------------------------------------ componentes y datos tecnicos
@pytest.mark.parametrize("col", ["categoria", "tipo", "a_cargo", "guarda_datos_gxp", "detiene_proceso", "redundancia", "deteccion_falla"])
def test_cada_columna_cerrada_de_componentes_rechaza_un_valor_ajeno(col):
    spec = e.catalogo()["listas"]["componentes"][col]
    assert spec["tipo"] == "lista"
    for v in spec["valores"]:
        assert e.validar_columna("componentes", col, v) == v
    with pytest.raises(ErrorFicha):
        e.validar_columna("componentes", col, "valor_ajeno")


def test_el_codigo_de_componente_no_es_editable_y_los_largos_son_los_pedidos():
    cols = e.catalogo()["listas"]["componentes"]
    assert cols["codigo"]["editable"] is False
    assert (cols["nombre"]["max"], cols["version"]["max"], cols["ubicacion"]["max"]) == (120, 80, 200)


@pytest.mark.parametrize("clave", ["respaldo.restauracion_probada", "acceso.autenticacion", "acceso.segundo_factor",
                                   "proteccion.cifrado_transito", "proteccion.cifrado_reposo", "hora.sincronizada",
                                   "entornos.prueba_separado"])
def test_cada_campo_tecnico_cerrado_rechaza_un_valor_ajeno(clave):
    assert e.catalogo()["campos"][clave]["tipo"] == "lista"
    with pytest.raises(ErrorFicha):
        e.validar_valor(clave, "valor_ajeno")


@pytest.mark.parametrize("clave,maximo", [("acceso.contrasena_largo_minimo", 256), ("acceso.contrasena_vencimiento_dias", 3650),
                                          ("acceso.bloqueo_intentos", 100), ("acceso.sesion_cierre_minutos", 10080)])
def test_los_enteros_de_acceso_estan_acotados(clave, maximo):
    assert e.validar_valor(clave, 0) == 0 and e.validar_valor(clave, maximo) == maximo
    assert e.validar_valor(clave, None) is None
    for malo in (-1, maximo + 1, 1.5, True, "8", ""):
        with pytest.raises(ErrorFicha) as x:
            e.validar_valor(clave, malo)
        assert x.value.campo == clave


def test_textos_y_fecha_de_respaldo():
    for clave, largo in (("respaldo.frecuencia", 120), ("respaldo.retencion", 120), ("respaldo.ubicacion", 200), ("hora.fuente", 120)):
        assert e.validar_valor(clave, "x" * largo) == "x" * largo
        for malo in ("x" * (largo + 1), "a\x00b", "a\nb"):
            with pytest.raises(ErrorFicha):
                e.validar_valor(clave, malo)
    assert e.validar_valor("respaldo.restauracion_fecha", "2026-12-10") == "2026-12-10"
    with pytest.raises(ErrorFicha):
        e.validar_valor("respaldo.restauracion_fecha", "2026-02-30")
