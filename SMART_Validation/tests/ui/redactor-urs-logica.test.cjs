// Prueba (Node puro) de la lógica de la pantalla «Redactar URS» y de la ausencia de prácticas prohibidas en su código. Sin DOM.
const path = require('path');
const assert = require('assert');
const fs = require('fs');

const RAIZ = path.resolve(__dirname, '..', '..');
const cargar = (f) => import('data:text/javascript;base64,' + Buffer.from(fs.readFileSync(path.join(RAIZ, 'ui', f), 'utf8')).toString('base64'));

(async () => {
  const L = await cargar('redactor-urs-logica.js');
  let fallos = 0;
  const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message); fallos++; } };

  caso('los pasos son los cinco, en orden', () => assert.deepStrictEqual(L.PASOS, ['requisitos', 'estimar', 'avance', 'revision', 'guardar']));
  caso('un código desconocido nunca muestra el texto crudo', () => {
    assert.strictEqual(L.mensajeDeFaltante('<img src=x onerror=1>'), L.MENSAJE_GENERICO);
    assert.strictEqual(L.mensajeDeError('<img src=x onerror=1>'), L.MENSAJE_GENERICO);
    assert.strictEqual(L.mensajeDeError('__proto__'), L.MENSAJE_GENERICO);
    assert.strictEqual(L.mensajeDeFaltante(undefined), L.MENSAJE_GENERICO);
  });
  caso('cada faltante conocido tiene su mensaje propio', () => {
    for (const c of ['mapa_inexistente', 'mapa_sin_cerrar', 'sin_levantamiento_listo', 'sin_items_usa', 'categoria_sin_decidir', 'hlra_faltante', 'vp_faltante', 'items_sin_decidir'])
      assert.notStrictEqual(L.mensajeDeFaltante(c), L.MENSAJE_GENERICO, c);
  });
  caso('cada código de error del servidor tiene mensaje, incluidos 403, 429 y 503 apagado', () => {
    for (const c of ['sin_consentimiento', 'limite', 'tope_generaciones', 'redactor_urs_no_habilitado', 'agentes_apagados', 'faltan_confirmaciones', 'total_distinto', 'urs_cambio',
      'bloqueos_de_coherencia', 'motor_no_disponible', 'ya_guardado', 'en_marcha', 'estimado_cambio', 'saldo_insuficiente', 'fuentes_cambiaron', 'sin_requisitos', 'urs_aprobado', 'firmas_sin_dato'])
      assert.notStrictEqual(L.mensajeDeError(c), L.MENSAJE_GENERICO, c);
    assert.match(L.mensajeDeErrorApi({ estado: 403, datos: { reason: 'sin_consentimiento' } }), /consentimiento/);
    assert.match(L.mensajeDeErrorApi({ estado: 429, datos: { reason: 'limite' } }), /Esper/);
    assert.match(L.mensajeDeErrorApi({ estado: 503, datos: { reason: 'redactor_urs_no_habilitado' } }), /no está habilitado/);
    assert.match(L.mensajeDeErrorApi({ estado: 429, datos: null }), /Demasiadas/);
    assert.match(L.mensajeDeErrorApi({ estado: 403, datos: null }), /permiso/);
  });
  caso('faltan_confirmaciones lleva sus tres conteos', () => {
    const m = L.mensajeDeErrorApi({ estado: 409, datos: { reason: 'faltan_confirmaciones', sin_tipo: 2, sin_criticidad: 0, sin_decidir: 3 } });
    assert.match(m, /3 sin decidir/); assert.match(m, /2 sin tipo/); assert.doesNotMatch(m, /sin criticidad/);
  });
  caso('bloqueos de coherencia lista solo ids con forma segura', () => {
    const m = L.mensajeDeErrorApi({ estado: 409, datos: { reason: 'bloqueos_de_coherencia', blockingIssues: [{ code: 'BROKEN_REF', id: 'URS-004' }, { code: '<script>x</script>' }, { valor: 'URS-009' }] } });
    assert.match(m, /BROKEN_REF URS-004/); assert.match(m, /URS-009/); assert.doesNotMatch(m, /script/);
  });
  caso('errores de texto editado por campo', () => {
    assert.match(L.mensajeDeError('largo', 'texto'), /20 y 300/);
    assert.match(L.mensajeDeError('cifra_sin_origen', 'texto'), /cifra/);
    assert.strictEqual(L.mensajeDeError('loquesea', 'texto'), 'El texto no es válido.');
  });
  caso('puedeGuardar exige tres ceros', () => {
    assert.strictEqual(L.puedeGuardar({ sin_tipo: 0, sin_criticidad: 0, sin_decidir: 0 }), true);
    assert.strictEqual(L.puedeGuardar({ sin_tipo: 1, sin_criticidad: 0, sin_decidir: 0 }), false);
    assert.strictEqual(L.puedeGuardar({ sin_tipo: 0, sin_criticidad: 0 }), false);
    assert.strictEqual(L.puedeGuardar(undefined), false);
  });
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
  caso('agruparPropuesta conserva el orden y cuenta pendientes', () => {
    const f = (id, grupo, tanda, estado, tc, cc) => ({ id, grupo, tanda, clase: 'funcional', estado, tipo_confirmado: tc || null, criticidad_confirmada: cc || null });
    const g = L.agruparPropuesta([f('a', 'B', 'T01', 'propuesto'), f('b', 'A', 'T02', 'aceptado', 'M', 'ALTO'), f('c', 'B', 'T01', 'aceptado', 'M', null), f('d', 'A', 'T02', 'descartado')]);
    assert.deepStrictEqual(g.map((x) => [x.grupo, x.filas.length, x.pendientes]), [['B', 2, 2], ['A', 2, 0]]);
    assert.deepStrictEqual(g[0].tandas, ['T01']);
    assert.deepStrictEqual(L.agruparPropuesta(null), []);
  });
  caso('contadores suma aceptados y editados y calcula el total a guardar', () => {
    const c = L.contadores({ aceptado: 3, editado: 1, propuesto: 2, descartado: 4, fuera_alcance: 2 }, { sin_tipo: 2, sin_criticidad: 1, sin_decidir: 2 });
    assert.strictEqual(c.aceptados, 4); assert.strictEqual(c.total_guardar, 6); assert.strictEqual(c.pendientes, 2); assert.strictEqual(c.sin_confirmar, 2);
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
  });
  caso('requisitos previos: todo en orden vs faltantes con su destino', () => {
    const ok = { listo: true, agentes_encendidos: true, puede_redactar: true, faltantes: [], avisos: ['vp_faltante'], consentimiento: { vigente: true }, urs: { existe: false } };
    assert.strictEqual(L.puedeRedactar(ok), true);
    assert.strictEqual(L.puedeRedactar({ ...ok, consentimiento: { vigente: false } }), false);
    assert.strictEqual(L.puedeRedactar({ ...ok, urs: { ambiguo: true } }), false);
    assert.strictEqual(L.puedeRedactar(undefined), false);
    const mal = { ...ok, listo: false, faltantes: ['mapa_sin_cerrar', 'hlra_faltante'] };
    const f = L.filasRequisitos(mal);
    assert.deepStrictEqual(f.filter((x) => !x.ok).map((x) => [x.clave, x.destino]), [['mapa', 'mapa'], ['hlra', 'documentos']]);
    assert.strictEqual(L.puedeRedactar(mal), false);
    assert.strictEqual(L.avisosDe(ok).length, 1);
  });
  caso('modo según el URS: nuevo, agregar o ambiguo', () => {
    assert.strictEqual(L.modoSegunUrs({ urs: { existe: false } }), 'nuevo');
    assert.strictEqual(L.modoSegunUrs({ urs: { existe: true } }), 'agregar');
    assert.strictEqual(L.modoSegunUrs({ urs: { existe: true, ambiguo: true } }), null);
  });
  caso('la pantalla y la lógica no usan innerHTML, almacenamiento, consola ni estilos en línea', () => {
    for (const f of ['screens/redactor-urs.js', 'redactor-urs-logica.js']) {
      const t = fs.readFileSync(path.join(RAIZ, 'ui', f), 'utf8');
      assert.doesNotMatch(t, /innerHTML|outerHTML|insertAdjacentHTML|localStorage|sessionStorage|indexedDB|console\.|\.style\b|setAttribute\(['"]style|\bstyle\s*[:=]|document\.write|\beval\b/, f);
      assert.doesNotMatch(t, /#[0-9a-fA-F]{3,8}\b/, f + ' color literal');
    }
  });
  caso('el diálogo y el armado de nodos pintan todo texto del servidor como texto, no como HTML', () => {
    for (const f of ['dialogo.js', 'dom.js']) {
      const t = fs.readFileSync(path.join(RAIZ, 'ui', f), 'utf8');
      assert.doesNotMatch(t, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\b/, f);
    }
  });
  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
