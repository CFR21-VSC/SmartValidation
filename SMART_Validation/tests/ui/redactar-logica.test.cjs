// Prueba (Node puro) de la lógica de la pantalla «Redactar documentos» y de que su código no use prácticas prohibidas. Sin DOM.
const path = require('path');
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const { pathToFileURL } = require('url');

const RAIZ = path.resolve(__dirname, '..', '..');
const UI = path.join(RAIZ, 'ui');

(async () => {
  // Los módulos son ES con extensión .js: se copian como .mjs a una carpeta temporal para importarlos desde Node.
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_redl_'));
  const NOMBRES = path.join('js', 'validation-suite', 'core', 'nombres-documentos.js');     // la lista que importa el módulo
  for (const d of ['ui', path.dirname(NOMBRES)]) fs.mkdirSync(path.join(tmp, d), { recursive: true });
  fs.copyFileSync(path.join(UI, '..', NOMBRES), path.join(tmp, NOMBRES));
  fs.writeFileSync(path.join(tmp, 'ui', 'redactar-logica.mjs'), fs.readFileSync(path.join(UI, 'redactar-logica.js'), 'utf8'));
  const L = await import(pathToFileURL(path.join(tmp, 'ui', 'redactar-logica.mjs')).href);
  fs.rmSync(tmp, { recursive: true, force: true });
  let fallos = 0;
  const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message); fallos++; } };

  const doc = (tipo, extra) => ({ tipo, habilitado: true, aplica: { valor: 'si', motivo: 'siempre' }, trabajo: null, ...extra });
  caso('aplica «no»: no se ofrece y dice por qué', () => {
    const e = L.estadoDeDocumento(doc('FRS', { aplica: { valor: 'no', motivo: 'categoria' } }));
    assert.strictEqual(e.ofrece, false); assert.strictEqual(e.aplica, false); assert.match(e.motivo, /No aplica para esta categoría/);
  });
  caso('aplica «opcional»: la etiqueta lo dice y se ofrece', () => {
    const e = L.estadoDeDocumento(doc('DS', { aplica: { valor: 'opcional', motivo: 'categoria' } }));
    assert.match(e.etiqueta, /opcional/); assert.strictEqual(e.ofrece, true);
  });
  caso('categoría sin decidir: no se ofrece', () => {
    const e = L.estadoDeDocumento(doc('FRS', { aplica: { valor: 'desconocido', motivo: 'categoria_sin_decidir' } }));
    assert.strictEqual(e.ofrece, false); assert.match(e.motivo, /categoría GAMP/);
  });
  caso('estados: sin empezar, en curso, parcial y guardado', () => {
    const et = (trabajo) => L.estadoDeDocumento(doc('URS', { trabajo })).etiqueta;
    assert.strictEqual(et(null), 'Sin empezar');
    assert.strictEqual(et({ estado: 'en_curso', guardado: false }), 'En curso');
    assert.strictEqual(et({ estado: 'listo', guardado: false }), 'En curso');
    assert.strictEqual(et({ estado: 'parcial', guardado: false }), 'Parcial');
    assert.strictEqual(et({ estado: 'listo', guardado: true }), 'Guardado');
  });
  caso('un trabajo guardado cuyo documento se quitó no dice «Guardado»', () => {
    const t = { estado: 'listo', guardado: true };
    const quitado = L.estadoDeDocumento(doc('FRS', { trabajo: t, documento: null }));
    assert.strictEqual(quitado.etiqueta, 'Sin empezar'); assert.strictEqual(quitado.ofrece, true);
    assert.strictEqual(L.estadoDeDocumento(doc('FRS', { trabajo: t, documento: { rev: 1, estado: 'draft' } })).etiqueta, 'Guardado');
  });
  caso('cada faltante conocido tiene texto y uno desconocido o raro da el genérico, nunca el código', () => {
    for (const c of ['mapa_inexistente', 'mapa_sin_cerrar', 'sin_levantamiento_listo', 'sin_items_usa', 'categoria_sin_decidir', 'hlra_faltante', 'descripcion_faltante',
      'categoria_fuera_de_matriz', 'gampi_sin_corrida_aceptada', 'gampi_sin_decidir', 'gampi_categoria_cambio', 'hlra_existente']) {
      const t = L.textoFaltante(c, 'HLRA');
      assert.ok(t && t.length > 10 && !t.includes('_'), c);
    }
    for (const c of ['codigo_inventado', '<img src=x onerror=1>', '__proto__', undefined, 7]) {
      const t = L.textoFaltante(c, 'HLRA'); assert.ok(t.length > 10 && !t.includes('codigo_inventado') && !t.includes('<')); }
  });
  caso('la autoverificación del servidor dice que hubo una inconsistencia y lista códigos legibles, nunca el código ni texto libre', () => {
    const m = L.mensajeDeErrorApi({ estado: 422, datos: { reason: 'autoverificacion', hallazgos: [{ codigo: 'id_secuencia', donde: 'FRS-004' }, { codigo: 'subtitulo_otra_seccion', donde: '7.2' },
      { codigo: 'total_frs', donde: '0' }, { codigo: '<img src=x>', donde: 'x y <b>' }, { codigo: 'codigo_raro', donde: 'hola mundo' }] } }, 'FRS');
    assert.ok(/encontró una inconsistencia/.test(m) && /no lo guardó/.test(m), m);
    assert.ok(/identificadores que saltan un número \(FRS-004\)/.test(m) && /subtítulo «N.M» bajo otra sección \(sección 7.2\)/.test(m) && /cifra o dato que no coincide/.test(m), m);
    assert.ok(!/id_secuencia|total_frs|codigo_raro|<img|hola mundo/.test(m), m);
    assert.ok(/inconsistencia en el FRS armado/.test(L.mensajeDeError('autoverificacion', null, 'FRS')));
  });
  caso('el aviso de conclusión desactualizada dice que al volver a la calculada queda propuesta y hay que confirmarla de nuevo', () => {
    assert.match(L.AVISO_CONCLUSION_DESACTUALIZADA, /queda propuesta y hay que confirmarla de nuevo/);
    assert.match(L.AVISO_CONCLUSION_DESACTUALIZADA, /volvé a la conclusión calculada/);
  });
  caso('las conclusiones editadas que quedaron mal ofrecen volver a la calculada, con su rótulo y su frase; el resto sigue como antes', () => {
    const d = { salteable: true, hallazgos: ['conclusion_desactualizada', 'conclusion_cita_inexistente', 'conclusion_conteo', 'conclusion_con_juicio']
      .map((c) => ({ codigo: c, donde: 'CONCLUSION', correccion: { a: 'conclusion calculada' } })).concat([{ codigo: 'conclusion_conteo', donde: 'CONCLUSION' }]) };
    const h = L.hallazgosDeAutoverificacion(d).hallazgos;
    assert.deepStrictEqual(h.slice(0, 3).map((x) => L.rotuloCorreccion(x)), Array(3).fill('Volver a la conclusión calculada'));
    assert.strictEqual(L.rotuloCorreccion(h[3]), 'Aplicar corrección');
    assert.match(L.textoCorreccion(h[0]), /conclusión que arma el sistema con los ítems que quedan/);
    assert.match(L.textoCorreccion(h[3]), /Corrección propuesta: conclusion calculada\./);
    assert.strictEqual(L.textoCorreccion(h[4]), '');
    assert.ok(h.slice(0, 3).every((x) => /conclusión/.test(x.texto) && !/CONCLUSION/.test(x.texto.replace(/\(CONCLUSION\)/, ''))));
    assert.deepStrictEqual(L.salidasDeHallazgo(h[0], true), ['volver', 'guardar_igual', 'corregir']);
  });
  caso('hallazgos de la autoverificación: se limpian, cada uno tiene salida y el pedido de «Guardar igual» lleva la lista exacta', () => {
    const d = { reason: 'autoverificacion', salteable: true, hallazgos: [{ codigo: 'total_frs', donde: '3', correccion: { a: '12' } },
      { codigo: 'id_secuencia', donde: 'FRS-004' }, { codigo: '<img>', donde: 'x' }, { codigo: 'iro_nivel', donde: 'texto libre', correccion: { a: '<script>' } }, null] };
    const r = L.hallazgosDeAutoverificacion(d);
    assert.deepStrictEqual(r.hallazgos.map((h) => [h.codigo, h.donde, h.correccion]), [['total_frs', '3', '12'], ['id_secuencia', 'FRS-004', null], ['iro_nivel', '0', null]]);
    assert.strictEqual(r.salteable, true);
    assert.ok(r.hallazgos.every((h) => L.salidasDeHallazgo(h, r.salteable).includes('guardar_igual') && L.salidasDeHallazgo(h, r.salteable).includes('volver')));
    assert.deepStrictEqual(L.salidasDeHallazgo(r.hallazgos[0], true), ['volver', 'guardar_igual', 'corregir']);
    assert.deepStrictEqual(L.salidasDeHallazgo(r.hallazgos[1], true), ['volver', 'guardar_igual']);
    assert.deepStrictEqual(L.salidasDeHallazgo(r.hallazgos[1], false), ['volver']);        // el documento que no se dibuja solo se puede volver a revisar
    assert.strictEqual(L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'a_b', donde: '1' }], salteable: false }).salteable, false);
    assert.strictEqual(L.hallazgosDeAutoverificacion({ hallazgos: [], nuevos: 2 }).nuevos, 2);
    assert.match(L.textoCorreccion(r.hallazgos[0]), /Corrección propuesta: 12\./);
    assert.strictEqual(L.textoCorreccion(r.hallazgos[1]), '');
    // lo que se manda: nunca textos, nunca una lista vacía como «aceptar todo»
    assert.deepStrictEqual(L.cuerpoDeGuardar(5, { aceptados: r.hallazgos }), { confirmo_total: 5, autoverificacion_aceptada: [{ codigo: 'total_frs', donde: '3' },
      { codigo: 'id_secuencia', donde: 'FRS-004' }, { codigo: 'iro_nivel', donde: '0' }] });
    assert.deepStrictEqual(L.cuerpoDeGuardar(5, { corregir: [r.hallazgos[0]] }), { confirmo_total: 5, corregir: [{ codigo: 'total_frs', donde: '3' }] });
    assert.deepStrictEqual(L.cuerpoDeGuardar(5, { aceptados: [] }), { confirmo_total: 5 });
    assert.deepStrictEqual(L.cuerpoDeGuardar(5), { confirmo_total: 5 });
    assert.ok(L.cuerpoDeGuardar(1, { aceptados: Array.from({ length: 500 }, () => ({ codigo: 'a_b', donde: '1' })) }).autoverificacion_aceptada.length <= 200);
    assert.match(L.mensajeDeError(null, 'autoverificacion_aceptada', 'FRS'), /no es válida/);
    assert.ok(L.TEXTO_SIN_SALIDA.length > 30);
  });
  caso('los tres faltantes de Gampi dicen cosas distintas y ninguno manda a aceptar lo imposible', () => {
    const t = ['gampi_sin_corrida_aceptada', 'gampi_sin_decidir', 'gampi_categoria_cambio'].map((c) => L.textoFaltante(c, 'HLRA'));
    assert.strictEqual(new Set(t).size, 3);
    assert.ok(/Corré Gampi/.test(t[0]) && /sin decidir/.test(t[1]) && /se cambió/.test(t[2]));
    assert.ok(t.every((x) => /Modificar|Aceptar/.test(x)));
  });
  caso('un faltante que ninguna fila conoce suma una fila propia', () => {
    const f = L.filasRequisitos({ faltantes: ['codigo_nuevo'], consentimiento: { vigente: true }, documento: {} }, 'HLRA');
    assert.ok(f.some((x) => !x.ok && x.detalle && !x.detalle.includes('codigo_nuevo')));
  });
  caso('hlra_existente es un faltante del HLRA y destraba al desaparecer', () => {
    const mal = L.filasRequisitos({ faltantes: ['hlra_existente'], consentimiento: { vigente: true }, documento: { existe: true } }, 'HLRA');
    assert.strictEqual(mal.find((x) => x.clave === 'sin_hlra').ok, false);
    const pre = { listo: true, agentes_encendidos: true, puede_redactar: true, faltantes: [], consentimiento: { vigente: true }, documento: {}, modos: ['nuevo'] };
    assert.strictEqual(L.puedeRedactar(pre, 'HLRA'), true);
    assert.strictEqual(L.puedeRedactar({ ...pre, faltantes: ['hlra_existente'], listo: false }, 'HLRA'), false);
  });
  caso('modo: agregar solo si el perfil lo permite', () => {
    assert.strictEqual(L.modoSegun({ documento: { existe: true }, modos: ['nuevo', 'agregar'] }), 'agregar');
    assert.strictEqual(L.modoSegun({ documento: { existe: true }, modos: ['nuevo'] }), null);
    assert.strictEqual(L.modoSegun({ documento: { existe: false }, modos: ['nuevo'] }), 'nuevo');
    assert.strictEqual(L.modoSegun({ documento: { ambiguo: true, existe: true }, modos: ['nuevo', 'agregar'] }), null);
  });
  const CAMPOS = [{ nombre: 'criticidad', rotulo: 'Criticidad', tipo: 'opcion', opciones: ['CRITICO', 'ALTO', 'MEDIO'], clases: ['funcion'] },
    { nombre: 'criticidad_proceso', rotulo: 'Criticidad del proceso', tipo: 'opcion', opciones: ['Alta', 'Media', 'Baja'], clases: ['proceso'] },
    { nombre: 'severidad', rotulo: 'Severidad de la brecha', tipo: 'opcion', opciones: ['menor', 'mayor', 'critico', 'info'], clases: ['brecha'] }];
  caso('controlesDeConfirmacion respeta las clases', () => {
    const nombres = (clase, campos) => L.controlesDeConfirmacion(CAMPOS, { clase, campos, confirmado: {} }, 'HLRA').map((c) => c.nombre);
    assert.deepStrictEqual(nombres('funcion', { criticidad_propuesta: 'ALTO' }), ['criticidad']);
    assert.deepStrictEqual(nombres('proceso', { criticidad_propuesta: 'alta' }), ['criticidad_proceso']);
    assert.deepStrictEqual(nombres('brecha', { severidad: 'mayor' }), ['severidad']);
    assert.deepStrictEqual(nombres('estrategia', {}), []);
  });
  caso('lo propuesto en minúscula se lleva a la opción y lo confirmado manda', () => {
    const c = L.controlesDeConfirmacion(CAMPOS, { clase: 'proceso', campos: { criticidad_propuesta: 'alta' }, confirmado: {} }, 'HLRA')[0];
    assert.strictEqual(c.valor, 'Alta'); assert.strictEqual(c.confirmado, false);
    const d = L.controlesDeConfirmacion(CAMPOS, { clase: 'proceso', campos: { criticidad_propuesta: 'alta' }, confirmado: { criticidad_proceso: 'Baja' } }, 'HLRA')[0];
    assert.strictEqual(d.valor, 'Baja'); assert.strictEqual(d.confirmado, true);
  });
  caso('el URS plano sigue funcionando (tipo y criticidad)', () => {
    const campos = [{ nombre: 'tipo', rotulo: 'Tipo', tipo: 'opcion', opciones: ['M', 'D'], clases: [] }, { nombre: 'criticidad', rotulo: 'Criticidad', tipo: 'opcion', opciones: ['CRITICO', 'ALTO', 'MEDIO'], clases: [] }];
    const r = L.controlesDeConfirmacion(campos, { clase: 'funcional', tipo_propuesto: 'M', criticidad_propuesta: 'ALTO', tipo_confirmado: null, criticidad_confirmada: 'MEDIO' }, 'URS');
    assert.deepStrictEqual(r.map((x) => [x.nombre, x.valor, x.confirmado]), [['tipo', 'M', false], ['criticidad', 'MEDIO', true]]);
  });
  caso('pendientes: se explican por campo y el guardado exige todo en cero', () => {
    const p = { sin_decidir: 2, sin_criticidad: 0, sin_criticidad_proceso: 1, sin_severidad: 3, sin_doc_S: 1, sin_doc_juicio_ppq: 1 };
    const t = L.textosPendientes(p, CAMPOS, [{ nombre: 'S', rotulo: 'Severidad (S)' }, { nombre: 'juicio_ppq', rotulo: 'Protocolo, informe y reporte de PQ' }]);
    assert.ok(t.includes('2 sin decidir') && t.includes('1 sin criticidad de proceso confirmada') && t.includes('3 sin severidad de brecha confirmada') && t.includes('falta confirmar «Severidad (S)»'), t.join('|'));
    assert.strictEqual(L.puedeGuardar(p), false);
    assert.strictEqual(L.puedeGuardar({ sin_decidir: 0, sin_doc_S: 0 }), true);
    assert.strictEqual(L.puedeGuardar({}), false);
    assert.strictEqual(L.puedeGuardar(null), false);
  });
  caso('confirmaciones del documento: sugerencia, rango y nada confirmado por defecto', () => {
    const campos = [{ nombre: 'S', rotulo: 'Severidad (S)', tipo: 'entero', minimo: 1, maximo: 5, opciones: [] }, { nombre: 'P', rotulo: 'P', tipo: 'entero', minimo: 1, maximo: 3, opciones: [] },
      { nombre: 'ctx_proceso', rotulo: 'Factor', tipo: 'opcion', opciones: ['Baja', 'Media', 'Alta'] }, { nombre: 'juicio_ppq', rotulo: 'PQ', tipo: 'opcion', opciones: ['No aplica', 'Opcional'] }];
    const prop = { S: { valor: 4, justificacion: 'Afecta datos.' }, P: { valor: 2, justificacion: 'x' }, P_sugerida: 3, contexto: { Proceso: { nivel: 'Alta', descripcion: 'd' } } };
    const c = L.controlesDeDocumento(campos, prop, { P: 1 }, 'HLRA');
    assert.deepStrictEqual(c.map((x) => [x.nombre, x.valor, x.confirmado]), [['S', 4, false], ['P', 1, true], ['ctx_proceso', 'Alta', false], ['juicio_ppq', null, false]]);
    assert.match(c[1].extra, /P = 3/);
    assert.deepStrictEqual(L.opcionesDeEntero(campos[0]), [1, 2, 3, 4, 5]);
  });
  caso('avisos del documento: VP desactualizado y desactualizado', () => {
    assert.strictEqual(L.avisoDeDocumento('vp_desactualizado', 'HLRA'), 'Revisá si el VP sigue vigente: es anterior a este HLRA.');
    assert.match(L.avisoDeDocumento('desactualizado', 'URS'), /cambió/);
    assert.strictEqual(L.avisoDeDocumento('otro', 'URS'), null);
    assert.strictEqual(L.avisosDeEstado({ tipo: 'HLRA', avisos_cruzados: ['vp_desactualizado'], desactualizado: [] }).length, 1);
  });
  caso('errores por tipo: HLRA y URS dicen el documento que corresponde y un código raro da el genérico', () => {
    const e = (reason, tipo, extra) => L.mensajeDeErrorApi({ estado: 409, datos: { reason, ...(extra || {}) } }, tipo);
    assert.match(e('documento_cambio', 'HLRA'), /El HLRA cambió/);
    assert.match(e('documento_aprobado', 'HLRA'), /HLRA está aprobado/);
    assert.match(e('hlra_existente', 'HLRA'), /ya tiene un HLRA/);
    assert.match(e('faltan_confirmaciones', 'HLRA', { sin_decidir: 1, sin_severidad: 2 }), /1 sin decidir, 2 sin severidad de brecha/);
    assert.match(e('faltan_confirmaciones', 'URS', { sin_tipo: 2 }), /tipo y la criticidad de algunos requisitos.*2 sin tipo/);
    assert.match(e('faltan_precondiciones', 'HLRA', { faltantes: ['hlra_existente'] }), /ya tiene un HLRA/);
    assert.strictEqual(e('<b>x</b>', 'HLRA'), L.MENSAJE_GENERICO);
    assert.match(L.mensajeDeErrorApi({ estado: 400, datos: { reason: 'campo', campo: 'campo' } }, 'HLRA'), /confirmación no es válida/);
    assert.match(L.mensajeDeErrorApi({ estado: 400, datos: { reason: 'documento_no_aplica', campo: 'texto' } }, 'HLRA'), /no aplica/);
  });
  // ── lo que antes vivía en redactor-urs-logica.js ──
  caso('los pasos son los cinco, en orden', () => assert.deepStrictEqual(L.PASOS, ['requisitos', 'estimar', 'avance', 'revision', 'guardar']));
  caso('no se consulta con el trabajo terminado', () => {
    for (const e of ['listo', 'parcial', 'tope', 'error', 'cancelado']) assert.strictEqual(L.intervaloDeConsulta({ estado: e }), null, e);
    assert.strictEqual(L.intervaloDeConsulta({ estado: 'en_curso' }), 3000);
    assert.strictEqual(L.intervaloDeConsulta({ estado: 'en_cola' }), 3000);
    assert.strictEqual(L.intervaloDeConsulta(null), null);
  });
  caso('estadoVisible: rótulo, tono y acciones; estado desconocido no habilita nada', () => {
    const v = L.estadoVisible({ estado: 'parcial', guardado: false });
    assert.strictEqual(v.rotulo, 'A medias'); assert.strictEqual(v.puede.continuar, true); assert.strictEqual(v.puede.guardar, false);
    assert.strictEqual(L.estadoVisible({ estado: 'listo', guardado: false }).puede.guardar, true);
    assert.strictEqual(L.estadoVisible({ estado: 'listo', guardado: true }).puede.guardar, false);
    assert.strictEqual(L.estadoVisible({ estado: 'en_curso', puede: { cancelar: true } }).puede.cancelar, true);
    assert.deepStrictEqual(L.estadoVisible({ estado: '<x>' }).puede, { cancelar: false, continuar: false, revisar: false, guardar: false });
  });
  caso('bloqueos de coherencia lista solo ids con forma segura', () => {
    const m = L.mensajeDeErrorApi({ estado: 409, datos: { reason: 'bloqueos_de_coherencia', blockingIssues: [{ code: 'BROKEN_REF', id: 'URS-004' }, { code: '<script>x</script>' }, { valor: 'URS-009' }] } }, 'URS');
    assert.match(m, /BROKEN_REF URS-004/); assert.match(m, /URS-009/); assert.doesNotMatch(m, /script/);
  });
  caso('etiquetaOrigen cubre los tres tipos y rechaza lo demás', () => {
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'manual', sigla: 'MAN', pagina: 37 }), 'Manual (MAN) pág. 37');
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'mapa', ref: 'P7' }), 'Mapa del proceso, paso P7');
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'ficha', ref: 'roles_usuarios.0' }), 'Ficha: roles');
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'otro' }), 'Origen desconocido');
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'mapa', ref: '<b>' }), 'Mapa del proceso');
    assert.strictEqual(L.etiquetaOrigen(null), 'Origen desconocido');
  });
  caso('textoFuente prefiere la del servidor y cae a las etiquetas', () => {
    assert.strictEqual(L.textoFuente({ fuente: 'MAN §4.2 (pág. 37)', origenes: [] }), 'MAN §4.2 (pág. 37)');
    const larga = ['Ficha: roles', 'MAN-X-001 v1 §4.2 pág. 37', 'Mapa de procesos', 'MAN-X-001 v1 §7.1 pág. 9', 'Surge de una carencia documentada'].join(' | ');
    assert.strictEqual(L.textoFuente({ fuente: larga, origenes_heredados: [{ tipo: 'mapa', ref: 'P1' }], origenes: [] }), larga);   // la fuente heredada es más larga: se muestra entera
    assert.strictEqual(L.textoFuente({ origenes: [{ tipo: 'mapa', ref: 'P1' }, { tipo: 'mapa', ref: 'P1' }] }), 'Mapa del proceso, paso P1');
    assert.strictEqual(L.textoFuente({ origenes: [] }), 'Sin fuente');
  });
  caso('formatoUsd', () => { assert.strictEqual(L.formatoUsd(1.5), 'USD 1,50'); assert.strictEqual(L.formatoUsd(0.0042), 'USD 0,0042'); assert.strictEqual(L.formatoUsd(null), '—'); });
  caso('descartesPorMotivo ordena y nombra el motivo desconocido sin mostrarlo crudo', () => {
    const d = L.descartesPorMotivo({ duplicado: 1, cifra_sin_origen: 3, '<b>x</b>': 2, largo: 0 });
    assert.deepStrictEqual(d.map((x) => x.n), [3, 2, 1]); assert.strictEqual(d[1].texto, 'otro motivo');
    assert.strictEqual(L.descartesPorMotivo({ documento_no_aplica: 1 })[0].texto, 'nombraba un documento que no aplica');
  });
  caso('el diálogo y el armado de nodos pintan todo texto del servidor como texto, no como HTML', () => {
    for (const f of ['dialogo.js', 'dom.js']) {
      const t = fs.readFileSync(path.join(UI, f), 'utf8');
      assert.doesNotMatch(t, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\b/, f);
    }
  });
  caso('la capa vieja del URS (pantalla y lógica propias) ya no existe', () => {
    for (const f of ['screens/redactor-urs.js', 'redactor-urs-logica.js']) assert.ok(!fs.existsSync(path.join(UI, f)), f);
  });
  // ── M1, M2, M3 ──
  caso('un texto con id o norma explica por qué (HLRA) y el largo sale del rango del servidor, no de números propios', () => {
    assert.match(L.mensajeDeError('id_o_norma', 'texto', 'HLRA'), /identificadores ni citar normas/);
    const largos = { funcion: [5, 120], conclusion: [60, 600], brecha: [20, 300] };
    assert.deepStrictEqual(L.largoDe(largos, 'funcion'), { min: 5, max: 120 });
    assert.strictEqual(L.largoDe(largos, 'proceso'), null); assert.strictEqual(L.largoDe(null, 'funcion'), null);
    assert.strictEqual(L.largoDe({ x: [9, 3] }, 'x'), null); assert.strictEqual(L.largoDe({ x: ['5', 9] }, 'x'), null);
    assert.strictEqual(L.largoDe({ __proto__: { x: [1, 2] } }, 'x'), null);
    assert.strictEqual(L.mensajeLargo({ min: 5, max: 120 }), 'El texto tiene que tener entre 5 y 120 caracteres.');
    assert.doesNotMatch(L.mensajeLargo(null), /\d/);
    assert.doesNotMatch(L.mensajeDeError('largo', 'texto', 'HLRA') + L.mensajeDeError('largo', 'texto', 'URS'), /\d/);
    assert.strictEqual(L.TEXTO_MIN, undefined);
  });
  caso('«Confirmar todos» no existe donde la clase pide un dato por elemento y el selector arranca sin elegir', () => {
    const hlra = [{ nombre: 'criticidad', rotulo: 'Criticidad', tipo: 'opcion', opciones: ['CRITICO', 'ALTO', 'MEDIO'], clases: ['funcion'] },
      { nombre: 'criticidad_proceso', rotulo: 'Criticidad del proceso', tipo: 'opcion', opciones: ['Alta', 'Media', 'Baja'], clases: ['proceso'] },
      { nombre: 'severidad', rotulo: 'Severidad', tipo: 'opcion', opciones: ['menor', 'mayor', 'critico', 'info'], clases: ['brecha'] }];
    for (const c of ['funcion', 'proceso', 'brecha']) assert.strictEqual(L.grupoSeConfirmaJunto(hlra, c), false, c);
    for (const c of ['alcance_incluido', 'alcance_excluido', 'estrategia', 'conclusion']) assert.strictEqual(L.grupoSeConfirmaJunto(hlra, c), true, c);
    const urs = [{ nombre: 'tipo', rotulo: 'Tipo', tipo: 'opcion', opciones: ['M', 'D'], clases: [] }];
    assert.strictEqual(L.grupoSeConfirmaJunto(urs, 'funcional'), false);       // el URS preselecciona lo del modelo: misma regla
    assert.strictEqual(L.grupoSeConfirmaJunto([], 'funcional'), true); assert.strictEqual(L.grupoSeConfirmaJunto(null, 'x'), true);
    const sug = L.controlesDeConfirmacion(hlra, { clase: 'brecha', campos: { severidad: 'mayor' }, confirmado: {} }, 'HLRA')[0];
    assert.strictEqual(sug.propuesto, 'mayor'); assert.strictEqual(L.valorInicialDeSelector(sug), '');
    const conf = L.controlesDeConfirmacion(hlra, { clase: 'brecha', campos: { severidad: 'mayor' }, confirmado: { severidad: 'menor' } }, 'HLRA')[0];
    assert.strictEqual(L.valorInicialDeSelector(conf), 'menor'); assert.strictEqual(L.valorInicialDeSelector(null), '');
  });
  caso('ningún texto dice «redactado con asistencia de IA» ni «revisado por una persona»', () => {
    for (const f of ['ui/redactar-logica.js', 'ui/screens/redactar.js', 'ui/screens/redactar-codigo.js']) {
      const t = fs.readFileSync(path.join(RAIZ, f), 'utf8');
      assert.ok(!/asistencia de IA|revisado por una persona/i.test(t), f);
    }
  });
  caso('la pantalla del armado por código no nombra agentes, modelos ni proveedor de IA y solo escribe en la ruta de armado', () => {
    const t = fs.readFileSync(path.join(UI, 'screens', 'redactar-codigo.js'), 'utf8');
    assert.ok(!/\b(agentes?|modelos?|IA|Requi|Riski|Gampi|Reedi|Claude|Anthropic|consentimiento|USD|costo)\b/.test(t.replace(/\/\/.*$/gm, '')), 'nombra algo de los redactores con modelo');
    assert.ok(!/documento:\s*\{[^}]*secciones|json_data/.test(t));
  });
  caso('las pantallas nuevas no usan innerHTML, estilos en línea, almacenamiento, consola ni eval', () => {
    for (const f of ['ui/redactar-logica.js', 'ui/screens/redactar.js', 'ui/screens/redactar-codigo.js']) {
      const t = fs.readFileSync(path.join(RAIZ, f), 'utf8');
      for (const [n, re] of [['innerHTML', /innerHTML|outerHTML|insertAdjacentHTML/], ['style', /\bstyle\s*[=:]/], ['.style.', /\.style\b/], ['storage', /localStorage|sessionStorage/],
        ['consola', /console\./], ['eval', /\beval\s*\(|new Function/], ['alert', /\b(alert|confirm|prompt)\s*\(/]]) assert.ok(!re.test(t), f + ': ' + n);
    }
  });
  // ── FRS ──
  caso('FRS: un funcional muestra entradas y resultado solo si los tiene, y la segunda búsqueda se nombra', () => {
    const rotulos = (campos) => L.detalleDeFila('FRS', { clase: 'funcional', campos }).map((d) => d.rotulo);
    assert.deepStrictEqual(rotulos({ urs_origen: ['URS-001'], entradas: 'código de la muestra', resultado: '' }), ['Entradas', 'URS de origen']);
    assert.deepStrictEqual(rotulos({ urs_origen: ['URS-001'] }), ['URS de origen']);
    assert.strictEqual(L.resumenTanda({ tanda: 'B01', resultado: 'redactado', requisitos: 1 }), 'Segunda búsqueda de lógica: redactada (1 requisito)');
    assert.match(L.avisosDeConsolidacion({ estado: 'descartado', confirmado: { _consolidacion: { c: 'logica_ya_en_regla' } } })[0], /ya cita este requerimiento/);
    for (const d of L.descartesPorMotivo({ detalle_sin_fuente: 1, fuera_de_modo_logica: 1, logica_ya_en_regla: 1 })) assert.notStrictEqual(d.texto, 'otro motivo');
  });
  caso('FRS: la fila a confirmar dice que la regla propuesta se descartó, con el código', () => {
    const fila = { clase: 'logica_no_documentada', estado: 'propuesto', campos: { urs_origen: ['URS-002'], descartada: 'cifra_sin_origen' } };
    assert.match(L.avisosDeConsolidacion(fila)[0], /la verificación la descartó \(cifra_sin_origen: cifra sin origen\)/);
    assert.strictEqual(L.avisosDeConsolidacion({ ...fila, campos: { urs_origen: ['URS-002'] } }).length, 0);
    assert.strictEqual(L.avisosDeConsolidacion({ ...fila, campos: { descartada: 'texto libre' } }).length, 0);
  });
  caso('FRS: GAMP 3 no se ofrece («No aplica») y con GAMP 4 o 5 y un trabajo guardado dice «Guardado»', () => {
    const e = L.estadoDeDocumento({ tipo: 'FRS', aplica: { valor: 'no', motivo: 'categoria' } });
    assert.strictEqual(e.ofrece, false); assert.strictEqual(e.etiqueta, 'No aplica');
    assert.strictEqual(L.estadoDeDocumento({ tipo: 'FRS', aplica: { valor: 'si' }, trabajo: { estado: 'listo', guardado: true } }).etiqueta, 'Guardado');
  });
  caso('FRS: el descriptor es solo datos (unidad, clases, editables, previos, avisos)', () => {
    const d = L.descriptorDe('FRS');
    assert.strictEqual(d.unidad[1], 'requisitos'); assert.strictEqual(L.unidadDe('FRS', 1), 'requisito');
    assert.deepStrictEqual(Object.keys(d.detalle), ['funcional', 'interfaz', 'desempeno', 'error', 'sin_funcion', 'regla', 'logica_no_documentada']);
    assert.deepStrictEqual(Object.keys(d.editables), ['interfaz', 'desempeno', 'error', 'regla']);
    for (const c of ['interfaz', 'desempeno', 'error']) assert.ok(L.rotuloClase(c) !== 'Elementos', c);
    assert.strictEqual(L.rotuloClase('interfaz'), 'Interfaz'); assert.strictEqual(L.rotuloClase('desempeno'), 'Desempeño'); assert.strictEqual(L.rotuloClase('error'), 'Manejo de errores');
    assert.deepStrictEqual(L.controlesDeConfirmacion([], { clase: 'funcional' }, 'FRS'), []);          // sin datos que confirmar por elemento
    assert.strictEqual(L.grupoSeConfirmaJunto([], 'funcional'), true);
  });
  caso('FRS: cada faltante y aviso nuevo tiene texto y nunca el código crudo', () => {
    for (const c of ['urs_faltante', 'urs_ambiguo', 'urs_sin_requisitos', 'urs_sin_dato', 'frs_no_aplica_gamp', 'gamp_distinto_del_urs', 'hlra_no_aplica', 'frs_existente']) {
      const t = L.textoFaltante(c, 'FRS'); assert.ok(t.length > 15 && !t.includes('_'), c);
    }
    assert.match(L.textoFaltante('frs_no_aplica_gamp', 'FRS'), /no aplica para GAMP 3/);
    for (const c of ['hlra_faltante', 'levantamiento_faltante', 'mapa_faltante', 'urs_repetidos', 'ficha_vacia']) { const t = L.textoAviso(c, 'FRS'); assert.ok(t && !t.includes('_'), c); }
    assert.ok(L.mensajeDeError('frs_existente', null, 'FRS').length > 15 && L.mensajeDeError('frs_ambiguo', null, 'FRS').length > 15);
  });
  caso('FRS: «urs_sin_dato» nombra los ids que manda el servidor y descarta lo que no es un id de URS', () => {
    const detalle = { urs_sin_dato: { ids: ['URS-003', 'URS-NF-002', '<b>x</b>', 'cualquier texto'], otros: 2 } };
    const t = L.textoFaltante('urs_sin_dato', 'FRS', detalle);
    assert.match(t, /URS-003, URS-NF-002 y 2 más/); assert.doesNotMatch(t, /<|cualquier/);
    assert.deepStrictEqual(L.idsDeDetalle(detalle, 'urs_sin_dato').ids, ['URS-003', 'URS-NF-002']);
    assert.deepStrictEqual(L.idsDeDetalle(null, 'urs_sin_dato'), { ids: [], otros: 0 });
    assert.deepStrictEqual(L.idsDeDetalle({ __proto__: { urs_sin_dato: { ids: ['URS-001'] } } }, 'urs_sin_dato').ids, []);
    const f = L.filasRequisitos({ faltantes: ['urs_sin_dato'], detalle, consentimiento: { vigente: true }, documento: {} }, 'FRS');
    assert.match(f.find((x) => x.clave === 'urs').detalle, /URS-003/);
  });
  caso('FRS: las filas de requisitos previos marcan solo la del faltante', () => {
    const f = L.filasRequisitos({ faltantes: ['urs_faltante'], consentimiento: { vigente: true }, documento: {} }, 'FRS');
    assert.strictEqual(f.find((x) => x.clave === 'urs').ok, false); assert.strictEqual(f.find((x) => x.clave === 'urs').rotulo, 'URS guardado del proyecto');
    assert.strictEqual(f.find((x) => x.clave === 'gamp').ok, true); assert.strictEqual(f.find((x) => x.clave === 'sin_frs').ok, true);
    const g = L.filasRequisitos({ faltantes: ['frs_no_aplica_gamp'], consentimiento: { vigente: true }, documento: {} }, 'FRS');
    assert.strictEqual(g.find((x) => x.clave === 'gamp').ok, false); assert.strictEqual(g.find((x) => x.clave === 'urs').ok, true);
    assert.strictEqual(L.filasRequisitos({ faltantes: ['frs_existente'], consentimiento: { vigente: true }, documento: {} }, 'FRS').find((x) => x.clave === 'sin_frs').ok, false);
  });
  caso('FRS: el detalle de una fila une los URS de origen, muestra lo heredado y dice «A definir» si falta el protocolo', () => {
    const fila = { clase: 'interfaz', campos: { urs_origen: ['URS-001', 'URS-002'], protocolo: '', tipo_heredado: 'M', criticidad_heredada: 'CRITICO' } };
    const d = L.detalleDeFila('FRS', fila);
    assert.deepStrictEqual(d.map((x) => x.rotulo + ': ' + x.texto), ['URS de origen: URS-001, URS-002', 'Protocolo: A definir', 'Tipo heredado: M', 'Criticidad heredada: CRITICO']);
    assert.strictEqual(L.detalleDeFila('FRS', { ...fila, campos: { ...fila.campos, protocolo: 'REST' } })[1].texto, 'REST');
    assert.deepStrictEqual(L.detalleDeFila('FRS', { clase: 'error', campos: { urs_origen: ['URS-003'], rotulo: 'Sesión vencida', notificacion: 'Al usuario' } }).map((x) => x.rotulo),
      ['Tipo de error', 'Notificación', 'URS de origen']);
    assert.deepStrictEqual(L.detalleDeFila('HLRA', { clase: 'funcion', campos: { impacto: '' } }), []);        // los otros documentos siguen igual
  });
  caso('FRS: lo que se puede corregir sale del descriptor y solo viaja lo que cambió', () => {
    const fila = { clase: 'interfaz', campos: { protocolo: 'REST' } };
    assert.deepStrictEqual(L.camposEditablesDe('FRS', fila), [{ clave: 'protocolo', rotulo: 'Protocolo', valor: 'REST' }]);
    assert.deepStrictEqual(L.camposEditablesDe('FRS', { clase: 'funcional', campos: {} }), []);
    assert.deepStrictEqual(L.camposEditablesDe('URS', fila), []);
    assert.deepStrictEqual(L.camposCambiados('FRS', fila, { protocolo: '  REST ' }), {});
    assert.deepStrictEqual(L.camposCambiados('FRS', fila, { protocolo: 'SOAP   v2', otro: 'x' }), { protocolo: 'SOAP v2' });
    assert.deepStrictEqual(L.camposCambiados('FRS', fila, { protocolo: '' }), { protocolo: '' });
    assert.deepStrictEqual(L.camposCambiados('FRS', { clase: 'error', campos: { rotulo: 'A', notificacion: 'B' } }, { notificacion: 'C' }), { notificacion: 'C' });
  });
  caso('FRS: la cobertura muestra los URS (y los no funcionales) sin FRS y las interfaces sin requisito', () => {
    const c = { urs_sin_frs: [{ id: 'URS-003', tipo: 'D', criticidad: 'MEDIO' }, { id: 'URS-NF-001', tipo: 'M', criticidad: 'CRITICO' }, { id: '<x>', tipo: 'M' }],
      total_urs: 5, urs_obligatorios_sin_frs: 1, urs_nf_sin_frs: 1, interfaces_sin_frs: [{ ref: 'interfaces.1', nombre: 'Sistema de planta' }], frs_sin_origen_documental: 2 };
    const d = L.filasCobertura(c);
    assert.match(d.resumen, /2 de 5 requisito\(s\) del URS sin FRS \(1 obligatorio\(s\)\)/);
    assert.deepStrictEqual(d.listas.map((l) => l.titulo), ['URS sin FRS (1)', 'URS no funcionales sin FRS (1)', 'Interfaces de la ficha sin requisito (1)']);
    assert.deepStrictEqual(d.listas[0].items, ['URS-003 · deseable · criticidad media']); assert.deepStrictEqual(d.listas[1].items, ['URS-NF-001 · obligatorio · criticidad crítica']);
    assert.deepStrictEqual(d.listas[2].items, ['Sistema de planta']); assert.match(d.notas[0], /2/);
    assert.match(L.filasCobertura({ ...c, urs_sin_frs: [], interfaces_sin_frs: [] }).resumen, /0 de 5/);
  });
  caso('FRS: una contradiccion que el URS no declaro es un aviso y tiene su rotulo', () => {
    assert.strictEqual(L.rotuloClase('contradiccion_no_declarada'), 'Contradicción no declarada en el URS');
    const d = L.filasCobertura({ urs_sin_frs: [], total_sin_frs: 0, total_urs: 3, contradicciones_no_declaradas: 2, interfaces_sin_frs: [] });
    assert.ok(d.notas.some((n) => /2 contradicción/.test(n)));
    assert.ok(!L.filasCobertura({ urs_sin_frs: [], total_sin_frs: 0, total_urs: 3, contradicciones_no_declaradas: 0, interfaces_sin_frs: [] }).notas.some((n) => /contradicci/.test(n)));
  });
  caso('FRS: un URS cuyo tema es un punto abierto se muestra aparte y no como URS sin FRS', () => {
    const c = { urs_sin_frs: [], total_sin_frs: 0, total_urs: 5, urs_en_punto_abierto: [{ id: 'URS-004', tipo: 'M', criticidad: 'ALTO' }, { id: '<x>' }], total_en_punto_abierto: 2,
      interfaces_sin_frs: [] };
    const d = L.filasCobertura(c);
    assert.match(d.resumen, /0 de 5 requisito\(s\) del URS sin FRS/);
    const aparte = d.listas.find((l) => /punto abierto/.test(l.titulo));
    assert.ok(aparte); assert.deepStrictEqual(aparte.items, ['URS-004 · obligatorio · criticidad alta']); assert.match(aparte.titulo, /Tratados como punto abierto \(1\)/);
    assert.ok(!L.filasCobertura({ ...c, urs_en_punto_abierto: [], total_en_punto_abierto: 0 }).listas.some((l) => /punto abierto/.test(l.titulo)));
  });
  caso('FRS: los errores de datos corregidos y de texto tienen mensaje propio y los descartes nuevos nombre', () => {
    assert.match(L.mensajeDeError('protocolo_sin_origen', 'campos', 'FRS'), /protocolo no figura/);
    assert.match(L.mensajeDeError('campos_de_clase', 'campos', 'FRS'), /no se puede corregir/);
    assert.match(L.mensajeDeError('algo_raro', 'campos', 'FRS'), /no tiene la forma pedida/);
    assert.match(L.mensajeDeError('valor_tecnico_sin_origen', 'texto', 'FRS'), /sigla/);
    assert.match(L.mensajeDeError('desempeno_sin_cifra', 'texto', 'FRS'), /cifra/);
    const d = L.descartesPorMotivo({ valor_tecnico_sin_origen: 2, protocolo_sin_origen: 1, urs_fuera_de_tanda: 1, otra_cosa: 1 });
    assert.deepStrictEqual(d.map((x) => x.texto).sort(), ['URS de otra tanda', 'otro motivo', 'protocolo sin origen', 'valor técnico o sigla sin origen']);
    const e = L.mensajeDeErrorApi({ estado: 409, datos: { reason: 'faltan_precondiciones', faltantes: ['urs_sin_dato'], detalle: { urs_sin_dato: { ids: ['URS-007'], otros: 0 } } } }, 'FRS');
    assert.match(e, /URS-007/);
  });
  caso('textoHallazgoAutoverificacion: los codigos nuevos de 2.x y de procesos tienen frase propia y sin texto del servidor', () => {
    for (const c of ['termino_sin_fuente', 'control_sin_fuente', 'conclusion_con_juicio', 'estrategia_con_juicio', 'ref_mapa_ambigua', 'ref_mapa_inexistente',
      'origen_en_punto_abierto', 'carencia_sin_marcar', 'punto_sin_tema_comun', 'mencion_sin_cita', 'proceso_no_incluido_citado', 'transversal_sin_paso_de_proceso', 'paso_de_otro_proceso', 'proceso_sin_requisitos', 'proceso_no_reflejado', 'rotulo_de_fuente_distinto', 'actor_sin_fuente', 'cita_incompleta', 'tarea_de_persona_como_funcion']) {
      const t = L.textoHallazgoAutoverificacion({ codigo: c, donde: 'URS-007' });
      assert.notStrictEqual(t.split(' (')[0], 'una inconsistencia', c);
      assert.ok(t.endsWith('(URS-007)'));
    }
    assert.deepStrictEqual(L.salidasDeHallazgo({ codigo: 'rotulo_de_fuente_distinto', donde: 'GAP-001' }, true), ['volver', 'guardar_igual']);
    assert.deepStrictEqual(L.salidasDeHallazgo({ codigo: 'actor_sin_fuente', donde: 'URS-007' }, true), ['volver', 'guardar_igual']);
    assert.strictEqual(L.textoHallazgoAutoverificacion({ codigo: 'actor_sin_fuente', donde: 'URS-007' }), 'un actor (rol o área) que la fuente que cita no nombra (URS-007)');
    assert.strictEqual(L.textoHallazgoAutoverificacion({ codigo: 'actor_sin_fuente', donde: 'alcance_incluido-3' }), 'un actor (rol o área) que la fuente que cita no nombra (alcance incluido, ítem 3)');
    assert.strictEqual(L.textoHallazgoAutoverificacion({ codigo: 'actor_sin_fuente', donde: 'cosa_rara-3' }), 'un actor (rol o área) que la fuente que cita no nombra (cosa_rara-3)');
    // cita_incompleta: con corrección calculada por el servidor ofrece corregir; sin ella (candidato ambiguo o no entra en el tope), solo volver y guardar igual
    assert.deepStrictEqual(L.salidasDeHallazgo({ codigo: 'cita_incompleta', donde: 'URS-007', correccion: 'agregar MAN 4.2 pag 37' }, true), ['volver', 'guardar_igual', 'corregir']);
    assert.deepStrictEqual(L.salidasDeHallazgo({ codigo: 'cita_incompleta', donde: 'URS-007' }, true), ['volver', 'guardar_igual']);
    // tarea_de_persona_como_funcion: nunca trae correccion (reescribir un requisito es contenido): solo volver a editar o guardar igual
    assert.deepStrictEqual(L.salidasDeHallazgo({ codigo: 'tarea_de_persona_como_funcion', donde: 'URS-007' }, true), ['volver', 'guardar_igual']);
    assert.strictEqual(L.textoHallazgoAutoverificacion({ codigo: 'tarea_de_persona_como_funcion', donde: 'URS-007' }), 'una tarea de una persona o una regla de un procedimiento redactada como función del sistema (URS-007)');
    assert.strictEqual(L.textoCorreccion({ codigo: 'cita_incompleta', correccion: 'agregar MAN 4.2 pag 37' }), 'Corrección propuesta: agregar MAN 4.2 pag 37.');
    assert.strictEqual(L.textoHallazgoAutoverificacion({ codigo: 'cita_incompleta', donde: 'URS-007' }), 'un texto cuyo dato (rol, sigla o cifra) está en otra fuente del proyecto y no en la que cita (URS-007)');
    assert.strictEqual(L.CLASES.punto_abierto, 'Punto abierto');
    assert.deepStrictEqual(L.descartesPorMotivo({ punto_sin_dos_fuentes: 1 }).map((x) => x.texto), ['punto abierto con menos de dos fuentes distintas']);
    assert.deepStrictEqual(L.descartesPorMotivo({ juicio_de_aptitud: 1 }).map((x) => x.texto), ['afirmaba viabilidad o aptitud, o recomendaba']);
  });
  caso('una tanda con todo descartado se muestra como tal y no como redactada', () => {
    assert.strictEqual(L.resumenTanda({ tanda: 'T09', resultado: 'redactado', requisitos: 0, sin_aceptados: true, descartados: { tema: 2, cifra_sin_origen: 1 } }), 'T09: sin elementos aceptados (3 descartados)');
    assert.strictEqual(L.resumenTanda({ tanda: 'T09', resultado: 'redactado', requisitos: 0, sin_aceptados: false, descartados: {} }), 'T09: redactada (0 requisitos)');
  });
  // ── segunda lectura ─────────────────────────────────────────────────────────────────────────────────────────
  caso('partesResaltadas: un fragmento, varios, pisados, fuera de rango, invertidos y tipos raros', () => {
    const t = 'Registra cada muestra con su código único';
    assert.deepStrictEqual(L.partesResaltadas(t, [[9, 15]]), [{ texto: 'Registra ', resaltado: false }, { texto: 'cada m', resaltado: true }, { texto: 'uestra con su código único', resaltado: false }]);
    assert.deepStrictEqual(L.partesResaltadas(t, [[0, 8], [30, 41]]).map((x) => x.resaltado), [true, false, true]);
    assert.deepStrictEqual(L.partesResaltadas(t, [[2, 6], [4, 10]]).filter((x) => x.resaltado).map((x) => x.texto), [t.slice(2, 10)]);
    assert.deepStrictEqual(L.partesResaltadas(t, [[2, 4], [4, 6]]).filter((x) => x.resaltado).map((x) => x.texto), [t.slice(2, 6)]);
    for (const malo of [[[5, 500]], [[-1, 4]], [[6, 6]], [[8, 3]], [['a', 'b']], [[1.5, 3]], [[1]], null, undefined, 'x', [null]]) {
      assert.deepStrictEqual(L.partesResaltadas(t, malo), [{ texto: t, resaltado: false }]);
    }
    assert.deepStrictEqual(L.partesResaltadas('', [[0, 1]]), [{ texto: '', resaltado: false }]);
    assert.strictEqual(L.partesResaltadas(t, [[0, 3], [10, 20]]).map((x) => x.texto).join(''), t);
  });
  caso('estadoVerif: sostenido, parcial abierto, decidido, pendiente, fuera y sin segunda lectura', () => {
    assert.strictEqual(L.estadoVerif({}).hay, false);
    assert.strictEqual(L.estadoVerif({ verif: { v: 'sostenido', m: 'ninguno' } }).rotulo, 'Segunda lectura: sí');
    const p = L.estadoVerif({ verif: { v: 'parcial', m: 'termino_de_otra_fuente', abierto: true, d: null } });
    assert.strictEqual(p.abierto, true); assert.match(p.motivo, /otra fuente/);
    const d = L.estadoVerif({ verif: { v: 'parcial', m: 'valor_distinto', abierto: false, d: { salida: 'guardar_igual', por: 'ana' } } });
    assert.strictEqual(d.abierto, false); assert.strictEqual(d.decision, 'Se dejó igual, por ana.');
    const s = L.estadoVerif({ verif: { v: 'sin_verificar', c: 'tope' } });
    assert.strictEqual(s.sinVerificar, true); assert.match(s.motivo, /costo máximo/);
    assert.strictEqual(L.estadoVerif({ verif: { v: 'no_sostenido', m: 'contradice_la_fuente', fuera: true } }).fuera, true);
    assert.strictEqual(L.textoDecision({ salida: 'inventada', por: 'x' }), '');
  });
  caso('textoMotivo y textoCausa: frases en español sin jerga interna ni la palabra IA', () => {
    for (const m of ['termino_de_otra_fuente', 'juicio_o_generalizacion', 'ausencia_o_exclusividad', 'valor_distinto', 'contradice_la_fuente', 'otro', undefined]) {
      const t = L.textoMotivo(m);
      assert.ok(t.length > 20 && !/\bIA\b|modelo|verificador|Claude|sonnet/i.test(t), String(m));
    }
    for (const c of ['tope', 'error_proveedor', 'respuesta_invalida', 'no_juzgable', 'apagado', 'sin_consentimiento', 'fuentes_cambiaron', 'sin_reserva', 'lote_invalido', 'x']) {
      assert.ok(!/\bIA\b|modelo|verificador|proveedor/i.test(L.textoCausa(c)), c);
    }
  });
  caso('salidasDeParcial: un parcial siempre tiene salida; confirmar solo si el servidor trae candidatas; sin decision previa', () => {
    const base = { verif: { v: 'parcial', m: 'valor_distinto', abierto: true, d: null, candidatas: [] } };
    assert.deepStrictEqual(L.salidasDeParcial(base).map((x) => x.salida), ['corregir', 'quitar', 'guardar_igual']);
    const con = { verif: { ...base.verif, candidatas: [{ tipo: 'manual', ref: 'd:i1', rotulo: 'MAN-1: Registro' }] } };
    assert.deepStrictEqual(L.salidasDeParcial(con).map((x) => x.salida), ['confirmar_fuente', 'corregir', 'quitar', 'guardar_igual']);
    assert.strictEqual(L.salidasDeParcial(con)[0].candidatas.length, 1);
    assert.deepStrictEqual(L.salidasDeParcial({ verif: { v: 'sin_verificar', c: 'tope', abierto: false, d: null } }).map((x) => x.salida), ['quitar', 'guardar_igual']);
    // con la pregunta de la brecha abierta, corregir (editar) llevaria a un 409: no se ofrece; ya respondida, si
    assert.deepStrictEqual(L.salidasDeParcial({ ...base, pregunta: { resp: null, abierta: true } }).map((x) => x.salida), ['quitar', 'guardar_igual']);
    assert.deepStrictEqual(L.salidasDeParcial({ ...base, pregunta: { resp: 'no', abierta: false } }).map((x) => x.salida), ['corregir', 'quitar', 'guardar_igual']);
    assert.deepStrictEqual(L.salidasDeParcial({ verif: { ...base.verif, abierto: false, d: { salida: 'quitar' } } }), []);
    assert.deepStrictEqual(L.salidasDeParcial({ verif: { v: 'sostenido' } }), []);
    assert.deepStrictEqual(L.salidasDeParcial({}), []);
  });
  caso('pasadaSoloVerifica: solo lo que informa el servidor (solo_verifica), sin estado local', () => {
    assert.strictEqual(L.pasadaSoloVerifica({ solo_verifica: true, tandas_total: 1, tandas_hechas: 1 }), true);
    assert.strictEqual(L.pasadaSoloVerifica({ solo_verifica: false, tandas_total: 1, tandas_hechas: 1 }), false);
    assert.strictEqual(L.pasadaSoloVerifica({ tandas_total: 1, tandas_hechas: 1 }), false);
    assert.strictEqual(L.pasadaSoloVerifica({ solo_verifica: 'true' }), false);
    assert.strictEqual(L.pasadaSoloVerifica(null), false);
  });
  caso('preguntaDeBrecha: abierta, respondida y sin pregunta', () => {
    assert.strictEqual(L.preguntaDeBrecha({ clase: 'funcion' }), null);
    const q = L.preguntaDeBrecha({ campos: { titulo: 'Respaldo sin evidencia' }, pregunta: { resp: null, abierta: true } });
    assert.strictEqual(q.abierta, true); assert.strictEqual(q.texto, '¿El sistema tiene resuelto «Respaldo sin evidencia»?'); assert.deepStrictEqual(q.opciones.map((o) => o.valor), ['si', 'no', 'no_se']);
    assert.strictEqual(L.preguntaDeBrecha({ texto: 'X', pregunta: { resp: 'no_se' } }).abierta, false);
    assert.match(L.preguntaDeBrecha({ texto: 'X', pregunta: { resp: 'no_se' } }).nota, /queda fuera/);
    assert.strictEqual(L.preguntaDeBrecha({ texto: 'X', pregunta: { resp: 'raro' } }).abierta, true);
    assert.strictEqual(L.filaConHallazgoAbierto({ verif: { v: 'parcial', abierto: true } }), true);
    assert.strictEqual(L.filaConHallazgoAbierto({ pregunta: { resp: null }, texto: 'x' }), true);
    assert.strictEqual(L.filaConHallazgoAbierto({ pregunta: { resp: 'no' }, texto: 'x' }), false);
    assert.strictEqual(L.filaEnPanelAparte({ estado: 'descartado', verif: { fuera: true } }), true);
    assert.strictEqual(L.filaEnPanelAparte({ estado: 'descartado', pregunta: { resp: 'no_se' } }), true);
    assert.strictEqual(L.filaEnPanelAparte({ estado: 'descartado', pregunta: { resp: 'si' } }), false);
    assert.strictEqual(L.filaEnPanelAparte({ estado: 'propuesto', verif: { fuera: true } }), false);
  });
  caso('resumenVerificacion y los hallazgos verif_* de la autoverificacion', () => {
    assert.strictEqual(L.resumenVerificacion(null), null); assert.strictEqual(L.resumenVerificacion({ activa: false }), null);
    const r = L.resumenVerificacion({ activa: true, sin_verificar: 3, por_verificar: 3, puede_verificar: true, habilitada: true, parcial: -1, ultima: { causas: { error_proveedor: 3, rara: 2 } } });
    assert.strictEqual(r.sinVerificar, 3); assert.strictEqual(r.parcial, 0); assert.strictEqual(r.puedeVerificar, true); assert.deepStrictEqual(r.causas, [{ texto: 'El servicio no respondió.', n: 3 }]);
    for (const c of ['verif_parcial', 'verif_no_sostenido', 'verif_sin_verificar']) {
      const t = L.textoHallazgoAutoverificacion({ codigo: c, donde: 'a'.repeat(32) });
      assert.notStrictEqual(t, 'una inconsistencia'); assert.ok(!t.includes('aaaa') && !/\bIA\b/.test(t));
    }
    assert.match(L.mensajeDeError('verif_pendiente', null, 'HLRA'), /segunda lectura/);
    assert.match(L.mensajeDeError('ya_decidido', null, 'HLRA'), /ya se decidió/);
  });
  caso('VP: descriptor, faltantes con texto, cobertura y hallazgos propios', () => {
    assert.strictEqual(L.ROTULO_DOC.VP, 'VP');
    assert.deepStrictEqual(L.descriptorDe('VP').editables, { responsable: [['nombre', 'Nombre']], cronograma: [['fecha', 'Fecha']] });
    for (const c of ['documentos_distintos_del_hlra', 'iro_distinto', 'alcance_pq_distinto', 'hlra_ppq_no_obligatorio', 'cita_inexistente', 'texto_con_juicio']) {
      assert.notStrictEqual(L.textoHallazgoAutoverificacion({ codigo: c, donde: 'PQ' }), 'una inconsistencia (PQ)');
    }
    const c = L.filasCobertura({ documentos_vp: ['HLRA', 'VP'], no_aplican: ['DS'], sin_nombre: 5, sin_fecha: 2 });
    assert.match(c.resumen, /2 documento\(s\).*Sin nombre: 5.*Sin fecha: 2/);
  });
  caso('plazo del guardado: 60 s de base más 1,5 s por elemento, con tope de 240 s', () => {
    assert.strictEqual(L.plazoDeGuardadoMs(0), 60000);
    assert.strictEqual(L.plazoDeGuardadoMs(1), 61500);
    assert.strictEqual(L.plazoDeGuardadoMs(100), 210000);
    assert.strictEqual(L.plazoDeGuardadoMs(120), 240000);
    assert.strictEqual(L.plazoDeGuardadoMs(240), 240000);
    for (const malo of [undefined, null, -3, 2.5, '40']) assert.strictEqual(L.plazoDeGuardadoMs(malo), 60000);
  });
  caso('solo queda la duda si la aplicación no contestó', () => {
    assert.strictEqual(L.guardadoIncierto(0, null), true);
    for (const e of [408, 500, 502, 503, 504, 524]) assert.strictEqual(L.guardadoIncierto(e, {}), true);
    assert.strictEqual(L.guardadoIncierto(503, { ok: false, reason: 'motor_no_disponible' }), false);
    assert.strictEqual(L.guardadoIncierto(500, { ok: false, error: 'x' }), false);
    assert.strictEqual(L.guardadoIncierto(422, { reason: 'autoverificacion' }), false);
    assert.strictEqual(L.guardadoIncierto(409, {}), false);
    assert.strictEqual(L.guardadoIncierto(429, {}), false);
  });
  caso('tras el corte: guardado, seguir preguntando, no guardado o sin confirmar', () => {
    const d = (guardado, transcurridoMs) => L.decidirTrasCorte({ guardado, transcurridoMs, plazoMs: 60000 });
    assert.strictEqual(d(true, 1), 'guardado');
    assert.strictEqual(d(true, 999999), 'guardado');
    assert.strictEqual(d(false, 60000), 'seguir');                 // el plazo venció y el servidor puede estar terminando
    assert.strictEqual(d(null, 119999), 'seguir');
    assert.strictEqual(d(false, 120000), 'no_guardado');
    assert.strictEqual(d(null, 120000), 'sin_confirmar');
  });
  caso('el reloj de la espera es mm:ss', () => {
    assert.strictEqual(L.formatoReloj(0), '00:00');
    assert.strictEqual(L.formatoReloj(999), '00:00');
    assert.strictEqual(L.formatoReloj(75400), '01:15');
    assert.strictEqual(L.formatoReloj(240000), '04:00');
    assert.strictEqual(L.formatoReloj(-5), '00:00');
  });
  // ── FRS por funciones: URS sin función del sistema ──
  const CAMPO_DESTINO = [{ nombre: 'destino', rotulo: 'Destino', tipo: 'opcion', opciones: ['procedimiento', 'infraestructura', 'proveedor'], clases: ['sin_funcion'] }];
  const FILA_DESTINO = { clase: 'sin_funcion', estado: 'propuesto', confirmado: {}, campos: { urs_origen: ['URS-002'], destino: 'proveedor', tipo_heredado: 'M', criticidad_heredada: 'ALTO' } };
  caso('FRS: la fila sin función sugiere el destino, el selector arranca sin elegir y confirmar exige el gesto', () => {
    assert.strictEqual(L.rotuloClase('sin_funcion'), 'Requerimiento sin función del sistema');
    const [c] = L.controlesDeConfirmacion(CAMPO_DESTINO, FILA_DESTINO, 'FRS');
    assert.strictEqual(c.propuesto, 'proveedor'); assert.strictEqual(c.confirmado, false);
    assert.strictEqual(L.valorInicialDeSelector(c), '');
    assert.strictEqual(L.rotuloOpcion('destino', c.propuesto), 'Proveedor (acuerdo de servicio o documentación)');
    assert.strictEqual(L.rotuloOpcion('destino', 'procedimiento'), 'Procedimiento operativo');
    assert.strictEqual(L.rotuloOpcion('destino', 'infraestructura'), 'Infraestructura (se evalúa en el IRA)');
    assert.deepStrictEqual(L.valoresAConfirmar(CAMPO_DESTINO, { ...FILA_DESTINO, tipo: 'FRS' }, {}), { falta: 'Destino' });
    assert.deepStrictEqual(L.valoresAConfirmar(CAMPO_DESTINO, { ...FILA_DESTINO, tipo: 'FRS' }, { destino: 'infraestructura' }), { valores: { destino: 'infraestructura' } });
    assert.deepStrictEqual(L.controlesDeConfirmacion(CAMPO_DESTINO, { clase: 'funcional' }, 'FRS'), []);
    assert.strictEqual(L.grupoSeConfirmaJunto(CAMPO_DESTINO, 'sin_funcion'), false);
    assert.strictEqual(L.grupoSeConfirmaJunto(CAMPO_DESTINO, 'funcional'), true);
    assert.deepStrictEqual(L.detalleDeFila('FRS', FILA_DESTINO).map((x) => x.texto), ['URS-002', 'M', 'ALTO']);
  });
  caso('FRS: lo que falta confirmar del destino se dice bien y el texto de la fila no se edita', () => {
    assert.deepStrictEqual(L.textosPendientes({ sin_destino: 2 }, CAMPO_DESTINO, []), ['2 sin destino confirmado']);
    assert.deepStrictEqual(L.sinConfirmarPorCampo({ sin_destino: 2 }, CAMPO_DESTINO), [{ nombre: 'destino', rotulo: 'Destino', n: 2 }]);
    assert.strictEqual(L.sePuedeEditar(FILA_DESTINO), false);
    assert.strictEqual(L.sePuedeEditar({ clase: 'funcional' }), true);
    assert.match(L.mensajeDeError(null, 'confirmacion', 'FRS'), /destino/);
  });
  caso('FRS: la cobertura cuenta los URS con destino y lista los requisitos sin detalle de una fuente', () => {
    const c = { urs_sin_frs: [], total_sin_frs: 0, total_urs: 5, interfaces_sin_frs: [], urs_con_destino: [{ id: 'URS-002', tipo: 'M', criticidad: 'ALTO', destino: 'proveedor' }, { id: '<x>', destino: 'proveedor' }],
      total_con_destino: 1, requisitos_sin_fuente: [['URS-001', 'URS-003'], ['<img>']], total_requisitos_sin_fuente: 1 };
    const d = L.filasCobertura(c);
    assert.match(d.resumen, /0 de 5 requisito\(s\) del URS sin FRS.* 1 con destino fuera del FRS\./);
    const dest = d.listas.find((l) => /destino fuera/.test(l.titulo));
    assert.deepStrictEqual(dest.items, ['URS-002 · obligatorio · criticidad alta · Proveedor (acuerdo de servicio o documentación)']);
    const sf = d.listas.find((l) => /sin detalle de una fuente \(repiten el URS\) \(1\)/.test(l.titulo));
    assert.deepStrictEqual(sf.items, ['URS-001, URS-003']);
    const sin = L.filasCobertura({ urs_sin_frs: [], total_sin_frs: 0, total_urs: 5, interfaces_sin_frs: [] });
    assert.ok(!/destino/.test(sin.resumen) && sin.listas.length === 3);
  });
  caso('FRS: los hallazgos nuevos de la autoverificación y el descarte tienen texto', () => {
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'destino_y_frs_a_la_vez', donde: 'URS-002' }), /destino fuera del FRS y además tiene un requisito \(URS-002\)/);
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'critico_sin_funcion', donde: 'URS-002' }), /criticidad crítica.*\(URS-002\)/);
    assert.ok(!/otro motivo/.test(L.descartesPorMotivo({ destino_con_funcion: 1 })[0].texto));
  });
  // ── FRS con la lógica del sistema: cálculos, reglas y lógica no documentada ──
  const REGLA = { clase: 'regla', estado: 'propuesto', confirmado: {}, campos: { urs_origen: ['URS-001'], rotulo: 'Código de muestra', entradas: 'prefijo del sector', resultado: 'código único', tipo_heredado: 'M', criticidad_heredada: 'CRITICO' } };
  const LOGICA = { clase: 'logica_no_documentada', estado: 'propuesto', confirmado: {}, campos: { urs_origen: ['URS-002'], tipo_heredado: 'M', criticidad_heredada: 'ALTO' } };
  caso('FRS: la regla muestra y deja corregir sus campos; la lógica no documentada no se edita', () => {
    assert.strictEqual(L.rotuloClase('regla'), 'Cálculo o regla');
    assert.strictEqual(L.rotuloClase('logica_no_documentada'), 'Lógica a confirmar');
    assert.deepStrictEqual(L.detalleDeFila('FRS', REGLA).map((x) => x.rotulo), ['Nombre', 'Entradas', 'Resultado', 'URS de origen']);
    assert.deepStrictEqual(L.camposEditablesDe('FRS', REGLA).map((x) => x.clave), ['rotulo', 'entradas', 'resultado']);
    assert.deepStrictEqual(L.camposEditablesDe('FRS', LOGICA), []);
    assert.strictEqual(L.sePuedeEditar(REGLA), true);
    assert.strictEqual(L.sePuedeEditar(LOGICA), false);
    assert.deepStrictEqual(L.detalleDeFila('FRS', LOGICA).map((x) => x.texto), ['URS-002', 'M', 'ALTO']);
  });
  caso('FRS: el origen de página se ve como la sigla y el número, y los avisos nuevos no cuentan como descartes', () => {
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'pagina', ref: 'MAN:p37' }), 'Manual (MAN) pág. 37');
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'pagina', ref: 'SOP-QA~2:p3' }), 'Manual (SOP-QA) pág. 3');
    assert.strictEqual(L.etiquetaOrigen({ tipo: 'pagina', ref: '<img>' }), 'Manual');
    assert.match(L.resumenTanda({ tanda: 'T01', resultado: 'redactado', sin_aceptados: true, descartados: { largo: 1, pagina_recortada: 2, pagina_citada_sin_lugar: 3 } }), /\(1 descartado\)/);
    for (const m of ['pagina_citada_sin_lugar', 'pagina_recortada', 'regla_sin_fuente', 'logica_con_regla']) assert.ok(!/otro motivo/.test(L.descartesPorMotivo({ [m]: 1 })[0].texto), m);
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'critico_con_logica_no_documentada', donde: 'URS-001' }), /no se encontró en las páginas consultadas.*\(URS-001\)/);
  });
  caso('FRS: el aviso de manual sin texto aparece con su conteo y desaparece cuando el servidor no lo manda', () => {
    const t = L.avisosDe({ avisos: ['manual_sin_texto'], detalle: { manual_sin_texto: { n: 1 } } }, 'FRS');
    assert.deepStrictEqual(t, ['El manual se leyó antes de que el texto quedara guardado: para que el FRS pueda citar las páginas, volvé a leerlo.']);
    assert.match(L.avisosDe({ avisos: ['manual_sin_texto'], detalle: { manual_sin_texto: { n: 3 } } }, 'FRS')[0], /volvé a leerlo \(3 manuales\)\.$/);
    assert.doesNotMatch(L.avisosDe({ avisos: ['manual_sin_texto'], detalle: { manual_sin_texto: { n: '<b>' } } }, 'FRS')[0], /</);
    assert.deepStrictEqual(L.avisosDe({ avisos: [], detalle: {} }, 'FRS'), []);
  });
  caso('FRS: la cobertura cuenta cálculos y lógica no documentada', () => {
    const d = L.filasCobertura({ urs_sin_frs: [], total_sin_frs: 0, total_urs: 5, total_reglas: 2, total_logica_no_documentada: 1, urs_logica_no_documentada: [{ id: 'URS-002', tipo: 'M', criticidad: 'ALTO' }, { id: '<x>' }] });
    assert.match(d.resumen, /Cálculos y reglas: 2\. URS con lógica a confirmar: 1\./);
    assert.deepStrictEqual(d.listas.find((l) => /lógica a confirmar/.test(l.titulo)).items, ['URS-002 · obligatorio · criticidad alta']);
    assert.ok(!/Cálculos/.test(L.filasCobertura({ urs_sin_frs: [], total_sin_frs: 0, total_urs: 5 }).resumen));
  });
  caso('FRS: los cálculos y reglas llevan la leyenda en la revisión y el resto no', () => {
    assert.strictEqual(L.leyendaDeGrupo('regla'), 'Cada cálculo o regla se verifica contra la página citada antes de usarlo en una prueba, en especial exponentes, subíndices, símbolos y unidades, que pueden perderse al extraer el texto del manual.');
    assert.strictEqual(L.leyendaDeGrupo('funcional'), '');
    assert.match(L.descartesPorMotivo({ regla_repetida_unida: 2 })[0].texto, /regla repetida/);
  });
  caso('FRS: los controles de lógica, acceso y cálculo se explican, dicen qué hace la corrección y siempre dejan guardar igual', () => {
    const d = { salteable: true, hallazgos: [{ codigo: 'logica_posible_en_otra_regla', donde: 'URS-002.regla-3' },
      { codigo: 'acceso_a_procedimiento', donde: 'URS-003', correccion: { a: 'quitar el destino' } },
      { codigo: 'calculo_sin_regla', donde: 'URS-NF-001', correccion: { a: 'sumar a logica a confirmar' } },
      { codigo: 'logica_posible_en_otra_regla', donde: 'URS-004.regla-1' }] };
    const v = L.hallazgosDeAutoverificacion(d);
    assert.match(v.hallazgos[0].texto, /regla del FRS que cita otro URS \(URS-002, regla de la fila 3 de cálculos y reglas\)$/);
    assert.match(v.hallazgos[1].texto, /control de acceso.*\(URS-003\)$/);
    assert.match(v.hallazgos[2].texto, /no tiene regla.*\(URS-NF-001\)$/);
    assert.match(v.hallazgos[0].texto, /posibilidad para que la revises, no una afirmación/);
    assert.strictEqual(L.textoCorreccion(v.hallazgos[0]), '');
    assert.deepStrictEqual(L.salidasDeHallazgo(v.hallazgos[0], true), ['volver', 'guardar_igual']);
    assert.match(L.textoCorreccion(v.hallazgos[1]), /vuelve a necesitar un requisito funcional/);
    assert.match(L.textoCorreccion(v.hallazgos[2]), /Se agrega el URS a la lista de lógica a confirmar/);
    for (const h of v.hallazgos) assert.ok(L.salidasDeHallazgo(h, v.salteable).includes('guardar_igual'));
    assert.deepStrictEqual(L.salidasDeHallazgo(v.hallazgos[3], true), ['volver', 'guardar_igual']);
    assert.strictEqual(L.rotuloCorreccion(v.hallazgos[1]), 'Aplicar corrección');
  });
  caso('integridad de datos: el hallazgo nombra el tema y el aviso sin dato se muestra', () => {
    const t = L.textoHallazgoAutoverificacion({ codigo: 'integridad_de_datos_sin_requisito', donde: 'pista_de_auditoria' });
    assert.strictEqual(t, 'ningún requisito del URS trata la pista de auditoría');
    assert.match(L.avisoDeDocumento('integridad_de_datos_sin_declarar', 'URS'), /quedó sin hacer/);
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'integridad_de_datos_sin_requisito_asumido', donde: 'sesion' }),
      /sesión.*no declarado en la ficha: se asume que sí/);
  });
  // ── IRA armado por código ──
  const ira = (extra) => ({ tipo: 'IRA', por_codigo: true, habilitado: true, aplica: true, listo: true, faltantes: [], trabajo: null, documento: null, bloqueo: null, ...extra });
  caso('IRA: el elemento por código del estado se ofrece según el documento, sin categoría ni trabajo', () => {
    const e = (extra) => L.estadoDeDocumento(ira(extra));
    assert.deepStrictEqual([e({}).etiqueta, e({}).ofrece, e({}).aplica], ['Listo para armar', true, true]);
    assert.deepStrictEqual([e({ listo: false }).etiqueta, e({ listo: false }).ofrece], ['Faltan datos', true]);
    assert.strictEqual(e({ documento: { rev: 2, estado: 'draft' } }).etiqueta, 'Armado');
    assert.strictEqual(e({ documento: { rev: null, estado: 'ambiguo' } }).etiqueta, 'Revisar');
    const c = e({ bloqueo: 'proyecto_cerrado' });
    assert.deepStrictEqual([c.ofrece, c.etiqueta], [false, 'Proyecto cerrado']);
    assert.strictEqual(e({ bloqueo: 'documento_firmado' }).ofrece, false);
    assert.strictEqual(e({ aplica: { valor: 'desconocido' } }).ofrece, true);       // por_codigo no depende de `aplica`
    assert.deepStrictEqual(L.avisosDeEstado(ira({})), []);
  });
  caso('IRA: cada faltante sale como frase en español, sin el código crudo del campo', () => {
    const campos = ['componentes', 'codigo', 'nombre_sistema', 'categoria_gamp', 'restauracion_probada', 'categoria', 'tipo', 'nombre', 'a_cargo',
      'guarda_datos_gxp', 'detiene_proceso', 'redundancia', 'deteccion_falla'];
    for (const campo of campos) for (const motivo of ['sin_responder', 'no_se']) {
      const t = L.textoFaltanteIra({ id: 'COMP-SW-01', campo, motivo });
      assert.ok(t.startsWith('COMP-SW-01: ') && t.length > 25 && !/_|undefined/.test(t), campo + ' ' + t);
    }
    assert.match(L.textoFaltanteIra({ id: 'COMP-INF-02', campo: 'redundancia', motivo: 'no_se' }), /«No sé»/);
    assert.match(L.textoFaltanteIra({ id: 'inventario', campo: 'componentes', motivo: 'sin_responder' }), /^Inventario de componentes: .*componente/);
    assert.match(L.textoFaltanteIra({ id: 'sistema', campo: 'restauracion_probada', motivo: 'sin_responder' }), /^Sistema: .*restaur/);
    for (const x of [{ id: '<img>', campo: 'campo_nuevo', motivo: 'otro' }, { id: 'sistema', campo: '__proto__' }, null, 7, {}]) {
      const t = L.textoFaltanteIra(x);
      assert.ok(t.length > 20 && !/campo_nuevo|<img|__proto__|_|undefined/.test(t), String(t));
    }
    assert.deepStrictEqual(L.faltantesIra(null), []);
    assert.strictEqual(L.faltantesIra([{ id: 'x' }, { id: 'y' }]).length, 1);      // el genérico no se repite
  });
  caso('IRA: conteos por categoría y vista según la respuesta del armado', () => {
    assert.deepStrictEqual(L.conteosIra({ componentes: 3, software: 1, infraestructura: 2, seguridad: 0 }),
      [['Componentes', 3], ['Software', 1], ['Infraestructura', 2], ['Seguridad', 0]]);
    assert.deepStrictEqual(L.conteosIra(null), []);
    const r = (extra) => ({ ok: true, listo: true, faltantes: [], documento: null, bloqueo: null, puede_armar: true, huella: 'h'.repeat(64), ...extra });
    assert.strictEqual(L.vistaArmado(r()), 'listo');
    assert.strictEqual(L.vistaArmado(r({ listo: false })), 'faltan');
    assert.strictEqual(L.vistaArmado(r({ bloqueo: 'proyecto_cerrado', listo: false })), 'bloqueado');
    assert.strictEqual(L.vistaArmado(r({ documento: { rev: 1, estado: 'approved' } })), 'aprobado');
    assert.strictEqual(L.vistaArmado(r({ documento: { rev: null, estado: 'ambiguo' } })), 'ambiguo');
    assert.strictEqual(L.vistaArmado(r({ puede_armar: false })), 'sin_permiso');
    assert.strictEqual(L.vistaArmado(r({ huella: null })), 'faltan');
    assert.strictEqual(L.vistaArmado(null), 'faltan');
  });
  caso('IRA: el pedido de armado lleva solo las claves admitidas y nunca el documento', () => {
    const r = { huella: 'abc', documento: null };
    assert.deepStrictEqual(L.cuerpoDeArmar(r), { huella: 'abc', rev_documento: 0 });
    const d = { huella: 'abc', documento: { rev: 4, estado: 'draft' }, otro: 1 };
    assert.deepStrictEqual(L.cuerpoDeArmar(d, { confirmo: true }), { huella: 'abc', rev_documento: 4, confirmo_reemplazo: true });
    assert.deepStrictEqual(L.cuerpoDeArmar(d, { confirmo: true, aceptados: [{ codigo: 'texto_basura', donde: '3', texto: 'x', componentes: [] }], motivo: '  es el nombre  ' }),
      { huella: 'abc', rev_documento: 4, confirmo_reemplazo: true, autoverificacion_aceptada: [{ codigo: 'texto_basura', donde: '3' }], motivo: 'es el nombre' });
    assert.deepStrictEqual(Object.keys(L.cuerpoDeArmar(r, { motivo: 'sin lista' })), ['huella', 'rev_documento']);
    assert.strictEqual(L.MOTIVO_IRA_MAX, 300);
  });
  caso('IRA: los hallazgos se leen con los componentes y «guardar igual» solo si el servidor lo dice', () => {
    const v = L.hallazgosIra({ salteable: true, nuevos: 2, hallazgos: [{ codigo: 'texto_basura', donde: '3', componentes: ['COMP-SW-01', '<b>', 'COMP-SEC-02'] },
      { codigo: 'ira_puntaje_distinto', donde: 'COMP-INF-01', componentes: ['COMP-INF-01'] }, { codigo: 'codigo_raro', donde: 'x y', componentes: null }] });
    assert.strictEqual(v.salteable, true); assert.strictEqual(v.nuevos, 2); assert.strictEqual(v.items.length, 3);
    assert.match(v.items[0].texto, /texto roto.*Componentes: COMP-SW-01, COMP-SEC-02$/);
    assert.match(v.items[1].texto, /puntaje.*COMP-INF-01$/);
    assert.ok(!/codigo_raro|<b>|x y/.test(v.items.map((i) => i.texto).join(' ')));
    assert.strictEqual(L.hallazgosIra({ hallazgos: [] }).salteable, false);
    assert.strictEqual(L.hallazgosIra({ salteable: 'si' }).salteable, false);
    assert.strictEqual(L.hallazgosIra(null).salteable, false);
    for (const c of ['ira_componente_omitido', 'ira_componente_sobra', 'ira_categoria_distinta', 'ira_puntaje_distinto', 'ira_motivo_distinto', 'ira_texto_distinto',
      'ira_alcance_omitido', 'ira_alcance_sobra', 'ira_riesgo_alcance_distinto', 'ira_profundidad_distinta', 'ira_evidencia_distinta', 'ira_criterio_distinto',
      'ira_resumen_distinto', 'ira_conclusion_distinta', 'ira_seccion_faltante', 'ira_escala_distinta']) {
      assert.notStrictEqual(L.textoHallazgoAutoverificacion({ codigo: c, donde: '0' }), 'una inconsistencia', c);
    }
  });
  caso('IRA: cada error del armado tiene frase fija y dice si hay que recargar o no hay reintento', () => {
    const e = (reason, estado, datos) => L.errorDeArmado({ estado: estado || 409, datos: { reason, error: 'TEXTO-DEL-SERVIDOR', ...datos } });
    for (const r of ['proyecto_cerrado', 'documento_firmado', 'documento_aprobado', 'documento_ambiguo']) {
      assert.deepStrictEqual([e(r).terminal, e(r).recargar], [true, true], r);
      assert.ok(e(r).texto.length > 20 && !e(r).texto.includes(r), r);
    }
    for (const r of ['documento_cambio', 'fuentes_cambiaron', 'falta_confirmar_reemplazo', 'faltan_datos']) assert.deepStrictEqual([e(r).terminal, e(r).recargar], [false, true], r);
    for (const r of ['motor_no_disponible', 'firmas_sin_dato', 'documento_invalido', 'error_escritura', 'falta_motivo', 'bloqueos_de_coherencia', 'redactor_no_habilitado', 'estado_sin_dato']) {
      assert.ok(e(r).texto.length > 20 && !e(r).texto.includes('_') && !e(r).terminal, r);
    }
    assert.match(e('bloqueos_de_coherencia', 409, { blockingIssues: [{ code: 'x_dup', id: 'COMP-SW-01' }] }).texto, /x_dup COMP-SW-01/);
    assert.match(L.errorDeArmado({ estado: 429, datos: {} }).texto, /Demasiadas solicitudes/);
    assert.ok(!e('razon_rara').texto.includes('razon_rara'));
    const corte = L.errorDeArmado({ estado: 0, datos: undefined, message: 'El servidor tardó demasiado en responder' });
    assert.strictEqual(corte.recargar, true); assert.match(corte.texto, /confirmar/);
  });
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
