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
  fs.writeFileSync(path.join(tmp, 'redactar-logica.mjs'), fs.readFileSync(path.join(UI, 'redactar-logica.js'), 'utf8'));
  const L = await import(pathToFileURL(path.join(tmp, 'redactar-logica.mjs')).href);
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
  caso('cada faltante conocido tiene texto y uno desconocido o raro da el genérico, nunca el código', () => {
    for (const c of ['mapa_inexistente', 'mapa_sin_cerrar', 'sin_levantamiento_listo', 'sin_items_usa', 'categoria_sin_decidir', 'hlra_faltante', 'descripcion_faltante',
      'categoria_fuera_de_matriz', 'gampi_sin_corrida_aceptada', 'hlra_existente']) {
      const t = L.textoFaltante(c, 'HLRA');
      assert.ok(t && t.length > 10 && !t.includes('_'), c);
    }
    for (const c of ['codigo_inventado', '<img src=x onerror=1>', '__proto__', undefined, 7]) {
      const t = L.textoFaltante(c, 'HLRA'); assert.ok(t.length > 10 && !t.includes('codigo_inventado') && !t.includes('<')); }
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
    for (const f of ['ui/redactar-logica.js', 'ui/screens/redactar.js']) {
      const t = fs.readFileSync(path.join(RAIZ, f), 'utf8');
      assert.ok(!/asistencia de IA|revisado por una persona/i.test(t), f);
    }
  });
  caso('las pantallas nuevas no usan innerHTML, estilos en línea, almacenamiento, consola ni eval', () => {
    for (const f of ['ui/redactar-logica.js', 'ui/screens/redactar.js']) {
      const t = fs.readFileSync(path.join(RAIZ, f), 'utf8');
      for (const [n, re] of [['innerHTML', /innerHTML|outerHTML|insertAdjacentHTML/], ['style', /\bstyle\s*[=:]/], ['.style.', /\.style\b/], ['storage', /localStorage|sessionStorage/],
        ['consola', /console\./], ['eval', /\beval\s*\(|new Function/], ['alert', /\b(alert|confirm|prompt)\s*\(/]]) assert.ok(!re.test(t), f + ': ' + n);
    }
  });
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
