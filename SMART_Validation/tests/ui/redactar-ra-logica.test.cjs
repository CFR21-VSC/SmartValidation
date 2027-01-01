// Prueba (Node puro) de la lógica de la pantalla de revisión del RA. Sin DOM.
const path = require('path');
const assert = require('assert');
const fs = require('fs');
const os = require('os');
const { pathToFileURL } = require('url');

const UI = path.join(path.resolve(__dirname, '..', '..'), 'ui');

(async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'sv_redra_'));
  const NOMBRES = path.join('js', 'validation-suite', 'core', 'nombres-documentos.js');     // la lista que importa el módulo
  for (const d of ['ui', path.dirname(NOMBRES)]) fs.mkdirSync(path.join(tmp, d), { recursive: true });
  fs.copyFileSync(path.join(UI, '..', NOMBRES), path.join(tmp, NOMBRES));
  fs.writeFileSync(path.join(tmp, 'ui', 'redactar-logica.mjs'), fs.readFileSync(path.join(UI, 'redactar-logica.js'), 'utf8'));
  const L = await import(pathToFileURL(path.join(tmp, 'ui', 'redactar-logica.mjs')).href);
  fs.rmSync(tmp, { recursive: true, force: true });
  let fallos = 0;
  const caso = (n, fn) => { try { fn(); console.log('OK   ' + n); } catch (e) { console.log('FALLA ' + n + ': ' + e.message); fallos++; } };

  const ent = (nombre, minimo, maximo) => ({ nombre, rotulo: nombre, tipo: 'entero', opciones: [], minimo, maximo, clases: ['riesgo'], exige_campo: '' });
  const CAMPOS = [ent('S', 1, 5), ent('P', 1, 3), ent('D', 1, 3), ent('Pres', 1, 3), ent('Dres', 1, 3),
    { nombre: 'mitigacion', rotulo: 'Mitigación propuesta', tipo: 'opcion', opciones: ['aceptada', 'rechazada'], clases: ['riesgo'], exige_campo: 'mitigacion' }];
  const riesgo = (extra) => ({ id: 'r1', clase: 'riesgo', estado: 'propuesto', campos: { urs: ['URS-001'], control: 'c', mitigacion: '', S_propuesta: 3, P_propuesta: 2, D_propuesta: 2, Pres_propuesta: 1, Dres_propuesta: 2 }, confirmado: {}, ...extra });

  caso('RA: las citas viejas al FRS se avisan con sus ids y solo esos se mandan', () => {
    const pre = { avisos: ['cita_frs_desactualizada'], detalle: { cita_frs_desactualizada: { ids: ['FRS-002', 'texto libre', 'FRS-IF-001'], otros: 0 } } };
    assert.deepStrictEqual(L.citasDesactualizadas(pre), ['FRS-002', 'FRS-IF-001']);
    assert.ok(L.avisosDe(pre, 'RA')[0].endsWith('Requisitos: FRS-002, FRS-IF-001.'));
    assert.deepStrictEqual(L.citasDesactualizadas({ avisos: [], detalle: pre.detalle }), []);
    assert.ok(L.textoHallazgoAutoverificacion({ codigo: 'cita_frs_desactualizada', donde: 'FRS-002' }).includes('FRS'));
  });
  caso('RA: enteros confirmados se leen', () => {
    const c = L.controlesDeConfirmacion(CAMPOS, riesgo({ confirmado: { S: 4, P: 2, D: 1, Pres: 1, Dres: 1 } }), 'RA');
    assert.deepStrictEqual(c.map((x) => x.nombre), ['S', 'P', 'D', 'Pres', 'Dres']);
    assert.deepStrictEqual(c.map((x) => x.valor), [4, 2, 1, 1, 1]);
    assert.ok(c.every((x) => x.confirmado));
  });
  caso('RA: lo propuesto es entero y no cuenta como confirmado', () => {
    const c = L.controlesDeConfirmacion(CAMPOS, riesgo(), 'RA');
    assert.deepStrictEqual(c.map((x) => x.propuesto), [3, 2, 2, 1, 2]);
    assert.ok(c.every((x) => !x.confirmado));
    assert.strictEqual(L.valorInicialDeSelector(c[0]), '');
  });
  caso('RA: mitigación vacía no pide confirmar', () => {
    const sin = L.controlesDeConfirmacion(CAMPOS, riesgo(), 'RA').map((x) => x.nombre);
    assert.ok(!sin.includes('mitigacion'));
    const con = riesgo({ campos: { ...riesgo().campos, mitigacion: 'Revisar el registro' } });
    assert.ok(L.controlesDeConfirmacion(CAMPOS, con, 'RA').map((x) => x.nombre).includes('mitigacion'));
    assert.strictEqual(L.filaPendiente(riesgo({ estado: 'aceptado', confirmado: { S: 3, P: 2, D: 2, Pres: 1, Dres: 2 } }), CAMPOS), false);
    assert.strictEqual(L.filaPendiente(con, CAMPOS), true);
    assert.strictEqual(L.filaPendiente({ ...con, estado: 'aceptado', confirmado: { S: 3, P: 2, D: 2, Pres: 1, Dres: 2 } }, CAMPOS), true);
  });
  caso('RA: piso visible en la fila y sin opciones por debajo', () => {
    const f = riesgo({ piso: { piso: 4, tema: 'farmacovigilancia' } });
    assert.match(L.textoPiso(f), /mínimo 4/); assert.match(L.textoPiso(f), /farmacovigilancia/);
    assert.strictEqual(L.textoPiso(riesgo({ piso: { piso: 4, tema: 'trazabilidad' } })), 'Piso de severidad: mínimo 4 por pérdida de trazabilidad de un registro crítico.');
    assert.strictEqual(L.textoPiso(riesgo()), '');
    assert.strictEqual(L.textoPiso(riesgo({ piso: { piso: 4, tema: '<img>' } })).includes('<'), false);
    const S = L.controlesDeConfirmacion(CAMPOS, f, 'RA')[0];
    assert.deepStrictEqual(L.opcionesDeEntero(S), [4, 5]);
    assert.deepStrictEqual(L.opcionesDeEntero(L.controlesDeConfirmacion(CAMPOS, riesgo(), 'RA')[0]), [1, 2, 3, 4, 5]);
  });
  caso('RA: el cálculo es el que manda el servidor', () => {
    assert.strictEqual(L.calculoDeFila(riesgo()), null);
    const c = L.calculoDeFila(riesgo({ calculado: { RI: 12, nivel: 'MEDIO', RR: 6, nivel_residual: 'BAJO', Pres: 1, Dres: 2, respaldo: 'control' } }));
    assert.strictEqual(c.ri, 12); assert.strictEqual(c.nivel, 'Medio'); assert.strictEqual(c.rr, 6); assert.strictEqual(c.nivelResidual, 'Bajo');
    assert.strictEqual(L.calculoDeFila(riesgo({ calculado: { RI: null, nivel: null, RR: null, nivel_residual: null } })).ri, null);
  });
  caso('RA: la prioridad llega calculada y se muestra inicial y residual', () => {
    const c = L.calculoDeFila(riesgo({ calculado: { RI: 12, prioridad: 'alta', prioridad_residual: 'media' } }));
    assert.strictEqual(L.textoPrioridad(c), 'Prioridad inicial: Alta · residual: Media');
    assert.strictEqual(L.textoPrioridad(L.calculoDeFila(riesgo({ calculado: { RI: 12, prioridad: 'urgente' } }))), '');
  });
  caso('RA: la falta de un registro de auditoría se dice entera y se puede guardar igual', () => {
    const v = L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'sin_registro_de_auditoria', donde: '0' }] });
    assert.ok(v.salteable && v.hallazgos[0].texto.startsWith('Ningún requisito pide un registro de auditoría'));
  });
  caso('RA: el bloqueo sin riesgo se dice con su requisito y el riesgo redactado por eso lo avisa', () => {
    const v = L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'bloqueo_sin_riesgo', donde: 'URS-002' }] });
    assert.ok(v.salteable && v.hallazgos[0].texto.includes('bloqueo') && v.hallazgos[0].texto.includes('(URS-002)'));
    const a = L.avisosDeConsolidacion(riesgo({ campos: { ...riesgo().campos, consolidacion: [{ c: 'redactado_por_bloqueo' }] } }));
    assert.ok(a.length === 1 && a[0].includes('bloqueo'), a.join());
  });
  caso('RA: la pantalla dice que el inicial es sin controles y el residual con los existentes', () => {
    assert.deepStrictEqual(L.paresDeRiesgo({ ri: 12, nivel: 'Medio', rr: 6, nivelResidual: 'Bajo' }),
      [['Riesgo inicial (sin controles)', 12, 'Medio'], ['Riesgo residual (con los controles existentes)', 6, 'Bajo']]);
    assert.deepStrictEqual(L.paresDeRiesgo({ ri: null, nivel: null, rr: null, nivelResidual: null }), []);
  });
  caso('RA: confirmar manda enteros y la mitigación solo si existe', () => {
    const sel = { S: '4', P: '2', D: '2', Pres: '1', Dres: '2', mitigacion: 'aceptada' };
    const r = L.valoresAConfirmar(CAMPOS, riesgo(), sel);
    assert.deepStrictEqual(r.valores, { S: 4, P: 2, D: 2, Pres: 1, Dres: 2 });
    const m = L.valoresAConfirmar(CAMPOS, riesgo({ campos: { ...riesgo().campos, mitigacion: 'x' } }), sel);
    assert.strictEqual(m.valores.mitigacion, 'aceptada');
    assert.strictEqual(L.valoresAConfirmar(CAMPOS, riesgo({ campos: { ...riesgo().campos, mitigacion: 'x' } }), { ...sel, mitigacion: '' }).falta, 'Mitigación propuesta');
    assert.strictEqual(L.valoresAConfirmar(CAMPOS, riesgo(), { ...sel, S: '' }).falta, 'S');
    assert.strictEqual(L.valoresAConfirmar(CAMPOS, riesgo(), { ...sel, S: '9' }).falta, 'S');
    assert.strictEqual(L.valoresAConfirmar(CAMPOS, riesgo({ piso: { piso: 4, tema: 'alarmas' } }), { ...sel, S: '3' }).falta, 'S');
    assert.deepStrictEqual(L.valoresAConfirmar(CAMPOS, { clase: 'exclusion', campos: {} }, {}).valores, {});
  });
  const CODIGOS = ['urs_sin_riesgo', 'riesgo_urs_invalido', 'severidad_bajo_piso', 'severidad_contradice_hlra', 'hlra_alto_sin_riesgo_alto', 'control_sin_fuente',
    'residual_sin_control', 'residual_no_corresponde_al_control', 'residual_mayor_que_inicial', 'mitigacion_ref_inexistente', 'mitigacion_deriva_al_proveedor', 'rr_calculo', 'aplanamiento', 'id_duplicado', 'id_secuencia',
    'id_preexistente', 'id_sin_item', 'id_asignado_ausente', 'id_formato', 'fuente_ausente', 'autoverificacion_fallo', 'total_riesgos', 'total_urs', 'total_fuera_de_alcance',
    'total_exclusiones', 'ri_alto_total', 'rr_pendientes_total', 'exclusion_con_piso', 'termino_sin_fuente', 'brecha_sin_riesgo', 'esperado_calculo', 'criterio_de_aceptacion_incumplido'];
  caso('RA: cada código de la autoverificación tiene texto propio, sin repetir el código', () => {
    for (const c of CODIGOS) {
      const t = L.textoHallazgoAutoverificacion({ codigo: c, donde: 'RA-003' });
      assert.notStrictEqual(t.split(' (')[0], 'una inconsistencia', c);
      assert.notStrictEqual(t.split(' (')[0], 'una cifra o dato que no coincide con el recuento real', c);
      assert.ok(!t.includes('_'), c);
    }
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'severidad_bajo_piso', donde: 'RA-003' }), /piso/);
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'urs_sin_riesgo', donde: 'URS-007' }), /URS-007/);
  });
  caso('RA: cada código del RA dice lo suyo y no el de otro', () => {
    const t = (codigo, donde) => L.textoHallazgoAutoverificacion({ codigo, donde });
    assert.strictEqual(t('residual_no_corresponde_al_control', 'RA-003'), 'un riesgo residual que baja más de lo que permite su control o su mitigación (RA-003)');
    assert.strictEqual(t('residual_sin_control', 'RA-003'), 'un riesgo residual que baja sin un control citado ni una mitigación aceptada (RA-003)');
    assert.match(t('exclusion_con_piso', 'URS-005'), /^un requisito de un tema crítico que quedó sin riesgo \(URS-005\)$/);
    const textos = ['urs_sin_riesgo', 'exclusion_con_piso', 'riesgo_urs_invalido', 'severidad_bajo_piso', 'severidad_contradice_hlra', 'hlra_alto_sin_riesgo_alto',
      'control_sin_fuente', 'residual_no_corresponde_al_control', 'residual_sin_control', 'residual_mayor_que_inicial', 'mitigacion_ref_inexistente', 'mitigacion_deriva_al_proveedor', 'rr_calculo', 'aplanamiento'].map((c) => t(c, '0'));
    assert.strictEqual(new Set(textos).size, textos.length);
    assert.deepStrictEqual(L.descartesPorMotivo({ control_sin_fuente: 1 }).map((x) => x.texto), ['un control que su fuente no dice']);
  });
  caso('RA: «control_sin_accion» se lee en español al descartar o ajustar', () => {
    assert.deepStrictEqual(L.descartesPorMotivo({ control_sin_accion: 2 }).map((x) => x.texto), ['un control que solo enumera roles o permisos, sin decir qué hace el sistema']);
  });
  caso('RA: «exclusion_con_piso» solo ofrece guardar igual (sin corrección automática)', () => {
    const v = L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'exclusion_con_piso', donde: 'URS-005' }] });
    assert.deepStrictEqual(L.salidasDeHallazgo(v.hallazgos[0], v.salteable), ['volver', 'guardar_igual']);
  });
  caso('RA: «brecha_sin_riesgo» se lee en español y solo ofrece guardar igual', () => {
    const t = L.textoHallazgoAutoverificacion({ codigo: 'brecha_sin_riesgo', donde: 'GAP-002' });
    assert.strictEqual(t, 'una brecha del HLRA o un punto abierto del URS que ningún riesgo trata (GAP-002)');
    const v = L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'brecha_sin_riesgo', donde: 'PA-001' }] });
    assert.deepStrictEqual(L.salidasDeHallazgo(v.hallazgos[0], v.salteable), ['volver', 'guardar_igual']);
  });
  caso('RA: aviso de requisitos cuyo riesgo descartado no se pudo rehacer', () => {
    assert.strictEqual(L.avisoDeRiesgosSinRehacer({}), '');
    assert.strictEqual(L.avisoDeRiesgosSinRehacer({ riesgos_sin_rehacer: {} }), '');
    assert.strictEqual(L.avisoDeRiesgosSinRehacer({ riesgos_sin_rehacer: { cifra_sin_origen: 2, juicio_de_aptitud: 1 } }),
      'Hay requisitos con un riesgo descartado que no se pudo rehacer. Revisalos antes de guardar: 2 · cifra sin origen; 1 · afirmaba viabilidad o aptitud, o recomendaba.');
    assert.ok(!L.avisoDeRiesgosSinRehacer({ riesgos_sin_rehacer: { '<img>': 1 } }).includes('<'));
    const porCifra = L.avisoDeRiesgosSinRehacer({ riesgos_sin_rehacer: { cifra_sin_origen: 2 },
      urs_sin_rehacer_por_cifra: ['URS-002', 'URS-NF-001', '<img>'] });
    assert.ok(porCifra.includes('2 · cifra sin origen (URS-002, URS-NF-001).'));
    assert.ok(!porCifra.includes('<'));
  });
  caso('RA: hallazgo con corrección ofrece las dos salidas', () => {
    const v = L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'rr_calculo', donde: 'RA-001', correccion: { a: 'RR 6' } }] });
    assert.deepStrictEqual(L.salidasDeHallazgo(v.hallazgos[0], v.salteable), ['volver', 'guardar_igual', 'corregir']);
    assert.deepStrictEqual(L.listaDeHallazgos(v.hallazgos), [{ codigo: 'rr_calculo', donde: 'RA-001' }]);
  });
  caso('RA: hallazgo regulatorio sin corrección ofrece solo guardar igual (y volver)', () => {
    const v = L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'severidad_bajo_piso', donde: 'RA-002' }] });
    assert.deepStrictEqual(L.salidasDeHallazgo(v.hallazgos[0], v.salteable), ['volver', 'guardar_igual']);
    const cerrado = L.hallazgosDeAutoverificacion({ salteable: false, hallazgos: [{ codigo: 'severidad_bajo_piso', donde: 'RA-002' }] });
    assert.deepStrictEqual(L.salidasDeHallazgo(cerrado.hallazgos[0], cerrado.salteable), ['volver']);
  });
  caso('RA: descriptor, clases y avisos', () => {
    assert.deepStrictEqual(L.unidadDe('RA', 1), 'riesgo'); assert.deepStrictEqual(L.unidadDe('RA', 2), 'riesgos');
    assert.strictEqual(L.rotuloClase('riesgo'), 'Riesgo'); assert.strictEqual(L.rotuloClase('exclusion'), 'Requisito sin riesgo');
    const f = L.detalleDeFila('RA', riesgo({ campos: { ...riesgo().campos, fundamento: 'f', mitigacion: 'm' } }));
    assert.deepStrictEqual(f.map((x) => x.rotulo), ['URS', 'Control existente', 'Mitigación propuesta', 'Fundamento']);
    assert.deepStrictEqual(L.camposEditablesDe('RA', riesgo()).map((x) => x.clave), ['control', 'mitigacion']);
    for (const c of ['frs_faltante_gamp', 'frs_sin_requisitos', 'frs_ambiguo', 'ra_existente', 'ra_ambiguo']) assert.ok(L.textoFaltante(c, 'RA').length > 20 && !L.textoFaltante(c, 'RA').includes('_'), c);
    for (const c of ['frs_cita_urs_inexistente', 'proceso_citado_no_incluible', 'hlra_nivel_ilegible']) assert.ok(L.textoAviso(c, 'RA'), c);
    assert.match(L.mensajeDeError('falta_confirmar', 'confirmacion', 'RA'), /S, P, D/);
    for (const t of ['IA', 'revis'].map((x) => x)) for (const c of CODIGOS) assert.ok(!new RegExp('asistencia de ' + t).test(L.textoHallazgoAutoverificacion({ codigo: c, donde: '0' })));
  });
  caso('sin innerHTML en redactar.js ni en la lógica', () => {
    for (const f of ['screens/redactar.js', 'redactar-logica.js']) {
      const t = fs.readFileSync(path.join(UI, f), 'utf8');
      assert.doesNotMatch(t, /innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\b/, f);
    }
  });
  caso('RA: el control circular tiene texto propio', () => {
    const t = L.textoHallazgoAutoverificacion({ codigo: 'control_circular', donde: 'RA-001' });
    assert.ok(/la misma función cuya falla/.test(t) && t.includes('RA-001'), t);
  });
  caso('RA: lo recortado del residual propuesto se avisa', () => {
    const f = riesgo({ campos: { ...riesgo().campos, recorte: { motivo: 'control_circular', Pres: 1, Dres: 2 } } });
    const t = L.avisoDeResidual(f);
    assert.ok(/probabilidad residual 1/.test(t) && /detección residual 2/.test(t) && /la misma función/.test(t), t);
    assert.ok(/sin un control/.test(L.avisoDeResidual(riesgo({ campos: { ...riesgo().campos, recorte: { motivo: 'sin_control', Pres: 1 } } }))));
    assert.strictEqual(L.avisoDeResidual(riesgo()), '');
    assert.strictEqual(L.avisoDeResidual(riesgo({ campos: { ...riesgo().campos, recorte: { motivo: 'otro', Pres: 'x' } } })), '');
  });
  caso('RA: un residual elegido que el control no permite se avisa antes de guardar', () => {
    const t = L.avisoDeResidual(riesgo({ calculado: { indebido: { Pres: 3 } } }));
    assert.ok(/al guardar/.test(t), t);
  });

  caso('RA: la exclusión que no se sostiene tiene texto propio, como hallazgo y como descarte', () => {
    const t = L.textoHallazgoAutoverificacion({ codigo: 'exclusion_indebida', donde: 'URS-002' });
    assert.ok(/exclusión que no se sostiene/.test(t) && t.includes('URS-002'), t);
    assert.match(L.descartesPorMotivo({ exclusion_indebida: 1 })[0].texto, /exclusión que no se sostiene/);
  });
  caso('RA: la cobertura lista los requisitos sin riesgo y las fuentes que no llegaron a ninguna tanda', () => {
    const d = L.filasCobertura({ urs_sin_riesgo: [{ id: 'URS-002' }], total_sin_riesgo: 1, exclusiones: 2, marcadores_sin_motivo: 0,
      fuentes_sin_tanda: ['d1:i9', 'P4'], total_fuentes_sin_tanda: 2 });
    assert.match(d.resumen, /1 requisito\(s\) sin riesgo ni exclusión/);
    assert.match(d.resumen, /2 fuente\(s\) sin revisar/);
    const l = d.listas.find((x) => /ninguna tanda/.test(x.titulo));
    assert.deepStrictEqual(l.items, ['d1:i9', 'P4']);
    assert.doesNotMatch(L.filasCobertura({ urs_sin_riesgo: [], total_sin_riesgo: 0, fuentes_sin_tanda: [], total_fuentes_sin_tanda: 0 }).resumen, /sin revisar/);
  });

  caso('RA: «Lo que quedó sin riesgo» lista brechas, funciones críticas y fuentes con su id y título', () => {
    const d = L.filasCobertura({ urs_sin_riesgo: [], total_sin_riesgo: 0, fuentes_sin_tanda: ['d1:i9', 'P4'], total_fuentes_sin_tanda: 2,
      titulos_sin_tanda: { 'd1:i9': 'Regla larga' }, brechas_sin_riesgo: [{ id: 'GAP-001', titulo: 'Sin aviso <b>' }], total_brechas_sin_riesgo: 1,
      funciones_sin_riesgo: [{ id: 'FC-02', titulo: 'Reportes' }], total_funciones_sin_riesgo: 1 });
    assert.strictEqual(d.titulo, 'Lo que quedó sin riesgo');
    const lista = (re) => d.listas.find((x) => re.test(x.titulo)).items;
    assert.deepStrictEqual(lista(/Brechas/), ['GAP-001 · Sin aviso <b>']);
    assert.deepStrictEqual(lista(/Funciones críticas/), ['FC-02 · Reportes']);
    assert.deepStrictEqual(lista(/ninguna tanda/), ['d1:i9 · Regla larga', 'P4']);
    assert.match(d.resumen, /1 brecha\(s\) o punto\(s\) abierto\(s\)/);
    assert.match(d.resumen, /1 función\(es\) crítica\(s\)/);
  });

  caso('RA: la fila de un riesgo muestra de dónde sale el peligro', () => {
    const f = L.detalleDeFila('RA', riesgo({ origen: 'MAN-X-001 §4.2 | URS-001' }));
    assert.deepStrictEqual(f.find((x) => x.rotulo === 'Origen del peligro'), { rotulo: 'Origen del peligro', texto: 'MAN-X-001 §4.2 | URS-001' });
    assert.ok(!L.detalleDeFila('RA', riesgo()).some((x) => x.rotulo === 'Origen del peligro'));
  });

  caso('RA: los motivos de la segunda lectura se explican, con lo que las reglas habían recortado antes', () => {
    for (const motivo of ['sin_segunda_lectura', 'lectura_no_cubre', 'lectura_misma_funcion', 'lectura_eludible', 'lectura_sin_cita', 'lectura_no_impide', 'lectura_no_revela']) {
      assert.match(L.avisoDeResidual(riesgo({ campos: { ...riesgo().campos, recorte: { motivo, Pres: 1 } } })), /probabilidad residual 1/, motivo);
    }
    const t = L.avisoDeResidual(riesgo({ campos: { ...riesgo().campos, recorte: { motivo: 'lectura_eludible', Pres: 1, previo: { motivo: 'tipo_de_control', Dres: 2 } } } }));
    assert.match(t, /eludir/); assert.match(t, /detección residual 2/);
  });

  caso('RA: la consolidación se explica por fila, con la fuente y la cita', () => {
    const f = riesgo({ campos: { ...riesgo().campos, consolidacion: [{ c: 'fusionada', n: 2 }, { c: 'control_no_aprovechado', fuente: 'MAN-1 §2', cita: 'exige un motivo' },
      { c: 'contradiccion_no_confirmada' }, { c: 'severidad_dispar' }, { c: 'circular' }, { c: 'contradiccion' }, { c: 'duplicado_sin_fusionar' }, { c: '<img>' }] } });
    const t = L.avisosDeConsolidacion(f);
    assert.strictEqual(t.length, 7);
    assert.match(t[0], /2 fila/); assert.match(t[1], /MAN-1 §2/); assert.match(t[1], /«exige un motivo»/);
    assert.strictEqual(t.join(' ').includes('<img>'), false);
    assert.deepStrictEqual(L.avisosDeConsolidacion(riesgo()), []);
    assert.match(L.avisosDeConsolidacion({ clase: 'exclusion', campos: { consolidacion: [{ c: 'exclusion_indebida', m: 'ya_tiene_riesgos' }] } })[0], /ya tiene riesgos/);
    assert.match(L.avisosDeConsolidacion({ clase: 'riesgo', estado: 'descartado', campos: {}, confirmado: { _consolidacion: { c: 'duplicado_consolidacion', en: 'r1' } } })[0], /[Vv]olver a pendiente/);
    assert.match(L.avisoDeResidual(riesgo({ campos: { ...riesgo().campos, recorte: { motivo: 'consolidacion_misma_funcion', Pres: 1 } } })), /probabilidad residual 1/);
  });
  caso('RA: el bloque de consolidación lista fusiones, contradicciones y exclusiones; si no se hizo lo dice', () => {
    assert.strictEqual(L.bloqueConsolidacion(null, []), null);
    const b = L.bloqueConsolidacion({ resultado: 'consolidado', partes: 2, fusiones: [{ en: 'r1', n: 1 }], exclusiones: [{ urs: 'URS-003', m: 'funcion_central' }],
      contradicciones: [{ fila: '', a: { fuente: 'MAN-1', cita: 'permite pausar' }, b: { fuente: 'MAN-2', cita: 'nunca se pausa' } }], avisos: { severidad_dispar: 2 } },
      [{ id: 'r1', texto: 'Un peligro de prueba' }]);
    assert.strictEqual(b.titulo, 'Consolidación'); assert.match(b.resumen, /2 partes/);
    const todo = b.listas.map((l) => l.titulo + ' ' + l.items.join(' ')).join(' | ');
    for (const r of [/Un peligro de prueba/, /URS-003/, /función central/, /MAN-1: «permite pausar»/, /MAN-2: «nunca se pausa»/, /[Nn]inguna fila/]) assert.match(todo, r);
    const no = L.bloqueConsolidacion({ resultado: 'no_realizada', partes: 1, causa: 'limite', fusiones: [], exclusiones: [], contradicciones: [], avisos: {} }, []);
    assert.match(no.resumen, /no se pudo/); assert.match(no.resumen, /guardar igual/i); assert.strictEqual(no.atencion, true);
  });
  caso('RA: la coherencia se explica por fila, con códigos cerrados', () => {
    const f = riesgo({ campos: { ...riesgo().campos, fundamento_previo: 'El texto de antes', coherencia: [{ c: 'inicial_d_corregido', D: 2, Dres: 2 }, { c: 'inicial_p_descontado' },
      { c: 'requisito_quitado', urs: 'URS-002' }, { c: 'requisito_ajeno', urs: 'URS-003' }, { c: 'fundamento_reescrito' }, { c: 'fundamento_desactualizado' }, { c: '<img>' }] } });
    const t = L.avisosDeCoherencia(f);
    assert.strictEqual(t.length, 6);
    assert.match(t[0], /pasó de 2 a 3/); assert.match(t[1], /probabilidad inicial/); assert.match(t[2], /URS-002/); assert.match(t[3], /URS-003/);
    assert.match(t[4], /«El texto de antes»/); assert.match(t[5], /fundamento/i);
    assert.strictEqual(t.join(' ').includes('<img>'), false);
    assert.deepStrictEqual(L.avisosDeCoherencia(riesgo()), []);
  });
  caso('RA: el bloque de consolidación dice cuántos fundamentos se reescribieron y cuántos valores iniciales se corrigieron', () => {
    const cons = { resultado: 'consolidado', partes: 1, fusiones: [], exclusiones: [], contradicciones: [], avisos: {} };
    assert.strictEqual(L.bloqueConsolidacion(cons, []).coherencia, '');
    const b = L.bloqueConsolidacion(cons, [], { resultado: 'leida', reescritos: 3, corregidos: 1 });
    assert.match(b.coherencia, /3 fundamento/); assert.match(b.coherencia, /1 valor/); assert.strictEqual(b.atencion, false);
    const no = L.bloqueConsolidacion(cons, [], { resultado: 'no_realizada', reescritos: 0, corregidos: 0 });
    assert.match(no.coherencia, /no se pudo/); assert.match(no.coherencia, /guardar igual/i); assert.strictEqual(no.atencion, true);
    assert.match(L.bloqueConsolidacion(null, [], { resultado: 'leida', reescritos: 0, corregidos: 0 }).coherencia, /0 fundamento/);
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'coherencia_no_realizada', donde: '0' }), /coher/);
  });
  caso('RA: los hallazgos nuevos se leen en frases', () => {
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'consolidacion_no_realizada', donde: '0' }), /documento entero/);
    assert.match(L.textoHallazgoAutoverificacion({ codigo: 'contradiccion_sin_riesgo', donde: 'C1' }), /contradicción.*\(C1\)/);
    assert.strictEqual(L.descartesPorMotivo({ duplicado_consolidacion: 1 })[0].texto === 'otro motivo', false);
  });

  caso('RA: lo descartado por ser de infraestructura se lista como pendiente para el IRA', () => {
    const d = L.filasCobertura({ urs_sin_riesgo: [], total_sin_riesgo: 0, pendientes_ira: [{ urs: ['URS-003'], texto: 'La caida del servidor de prueba' }] });
    assert.match(d.resumen, /1 riesgo\(s\) pendiente\(s\) para el IRA/);
    assert.deepStrictEqual(d.listas.find((l) => /Pendiente para el IRA \(1\)/.test(l.titulo)).items, ['URS-003 · La caida del servidor de prueba']);
    assert.doesNotMatch(L.filasCobertura({ urs_sin_riesgo: [] }).resumen, /IRA/);
    assert.strictEqual(L.descartesPorMotivo({ infraestructura_al_ira: 1 })[0].texto === 'otro motivo', false);
  });

  caso('RA: lo rehecho después de la consolidación se explica en la fila y en el bloque', () => {
    const aviso = (c, extra) => L.avisosDeConsolidacion({ clase: 'riesgo', campos: { consolidacion: [{ c, ...extra }] } }).join(' ');
    assert.match(aviso('redactado_por_exclusion'), /se redactó porque la lectura del documento entero señaló la exclusión/i);
    const s = aviso('control_sumado', { fuente: 'MAN-1 §2', cita: 'exige un motivo' });
    assert.match(s, /se sumó después/); assert.match(s, /MAN-1 §2: «exige un motivo»/); assert.match(s, /editalo/);
    const fuera = L.avisosDeConsolidacion({ clase: 'exclusion', estado: 'descartado', campos: {}, confirmado: { _consolidacion: { c: 'exclusion_reemplazada' } } });
    assert.match(fuera[0], /reemplaz/); assert.match(fuera[0], /[Vv]olver a pendiente/);
    const b = L.bloqueConsolidacion({ resultado: 'consolidado', partes: 1, fusiones: [], contradicciones: [], avisos: {},
      exclusiones: [{ urs: 'URS-001', m: 'funcion_central', r: 'riesgo_redactado' }, { urs: 'URS-002', m: 'ya_tiene_riesgos', r: 'ya_tenia_riesgo' },
        { urs: 'URS-003', m: 'funcion_central', r: 'sin_riesgo_valido' }],
      controles: [{ fila: 'r1', r: 'sumado' }, { fila: 'r1', r: 'sin_efecto' }] }, [{ id: 'r1', texto: 'Un peligro de prueba' }]);
    const todo = b.listas.map((l) => l.titulo + ' ' + l.items.join(' ')).join(' | ');
    for (const r of [/URS-001: .*se redactó un riesgo/, /URS-002: .*ya tenía un riesgo/, /URS-003: .*no se pudo redactar/, /Controles leídos \(2\)/,
      /«Un peligro de prueba»: se sumó/, /«Un peligro de prueba»: no cambia la fila/]) assert.match(todo, r);
    assert.strictEqual(L.descartesPorMotivo({ exclusion_reemplazada: 1 })[0].texto === 'otro motivo', false);
  });

  caso('RA: el riesgo descartado y el aviso sobre alcance se leen en frases', () => {
    assert.notStrictEqual(L.descartesPorMotivo({ riesgo_sobre_alcance: 1 })[0].texto, 'otro motivo');
    assert.match(L.avisosDeConsolidacion({ clase: 'riesgo', estado: 'descartado', campos: {}, confirmado: { _consolidacion: { c: 'riesgo_sobre_alcance' } } })[0], /alcance o el entorno.*[Vv]olver a pendiente/);
    const t = L.avisoDeAlcance({ clase: 'riesgo', aviso_alcance: 'cuelga_solo_de_delimitacion' });
    assert.match(t, /alcance o el entorno/); assert.match(t, /de qué requisito cuelga/); assert.ok(!t.includes('<'));
    assert.strictEqual(L.avisoDeAlcance(riesgo()), '');
    assert.strictEqual(L.avisoDeAlcance({ clase: 'riesgo', aviso_alcance: '<img>' }), '');
  });

  caso('RA: la corrección de la detección inicial dice su origen', () => {
    const texto = (extra) => L.avisosDeCoherencia(riesgo({ campos: { ...riesgo().campos, coherencia: [{ c: 'inicial_d_corregido', D: 2, Dres: 2, ...extra }] } }))[0];
    assert.match(texto({}), /pasó de 2 a 3.*descontaba un control/);
    assert.match(texto({ por: 'sin_sustento' }), /pasó de 2 a 3.*no hay sustento de que la falla se note por sí sola/);
    assert.ok(!texto({ por: 'sin_sustento' }).includes('descontaba'));
    assert.match(texto({ por: 'por_revision' }), /pasó de 2 a 3.*solo se notaría si alguien revisa/);
    assert.match(texto({ por: '<img>' }), /descontaba un control/);
  });
  caso('RA: el control retirado se lee con su motivo, su texto y su fuente', () => {
    const l = L.avisosDeControlConsiderado({ control_considerado: [
      { control: 'Un control de prueba', fuente: 'FRS-001', motivo: 'misma_funcion' },
      { control: 'Otro <b>control</b>', fuente: '', motivo: 'no_alcanza' }, { control: 'x', motivo: '<img>' }, null] });
    assert.strictEqual(l.length, 2);
    assert.match(l[0], /no se cuenta: es la misma función que falla/); assert.match(l[0], /«Un control de prueba»/); assert.match(l[0], /FRS-001/);
    assert.match(l[1], /no se cuenta: no alcanza a esta falla/); assert.ok(l[1].includes('<b>'));      // texto plano: la pantalla lo pone como nodo de texto
    assert.deepStrictEqual(L.avisosDeControlConsiderado(riesgo()), []);
  });

  caso('RA: la mitigación de un riesgo cuyo residual no baja se rotula como pendiente, nunca como control', () => {
    const PEND = 'Mitigación propuesta, pendiente de implementar y verificar';
    const con = (RR) => riesgo({ campos: { ...riesgo().campos, control: '', mitigacion: 'm' }, calculado: { RI: 12, RR } });
    assert.ok(L.detalleDeFila('RA', con(12)).some((x) => x.rotulo === PEND && x.texto === 'm'));
    assert.ok(L.camposEditablesDe('RA', con(12)).some((x) => x.clave === 'mitigacion' && x.rotulo === PEND));
    assert.ok(L.detalleDeFila('RA', con(6)).some((x) => x.rotulo === 'Mitigación propuesta'));
    assert.ok(L.camposEditablesDe('RA', con(6)).some((x) => x.rotulo === 'Mitigación propuesta'));
  });
  caso('RA: el criterio de aceptación y los riesgos altos sin control se leen en frases', () => {
    const t = (codigo, donde) => L.textoHallazgoAutoverificacion({ codigo, donde });
    for (const c of ['criterio_de_aceptacion_incumplido', 'criterio_de_aceptacion_incumplido_resto', 'riesgo_alto_sin_control_ni_mitigacion', 'riesgo_alto_sin_control_ni_mitigacion_resto']) {
      const s = t(c, 'RA-003');
      assert.ok(!s.includes('_') && s.split(' (')[0] !== 'una inconsistencia' && s.split(' (')[0] !== 'una cifra o dato que no coincide con el recuento real', c);
    }
    assert.match(t('criterio_de_aceptacion_incumplido', 'RA-003'), /criterio de aceptación.*\(RA-003\)/);
    const v = L.hallazgosDeAutoverificacion({ hallazgos: [{ codigo: 'riesgo_alto_sin_control_ni_mitigacion', donde: 'RA-002' }] });
    assert.deepStrictEqual(L.salidasDeHallazgo(v.hallazgos[0], v.salteable), ['volver', 'guardar_igual']);
  });
  caso('RA: la cobertura dice cuántos requisitos van al IRA y no se mandaron al agente', () => {
    const d = L.filasCobertura({ urs_sin_riesgo: [], total_sin_riesgo: 0, urs_al_ira: ['URS-NF-001'], total_urs_al_ira: 1 });
    assert.match(d.resumen, /1 requisito\(s\) de infraestructura según el FRS/);
    assert.deepStrictEqual(d.listas.find((x) => /infraestructura/.test(x.titulo)).items, ['URS-NF-001']);
  });

  if (fallos) { console.log(fallos + ' falla(s)'); process.exit(1); }
  console.log('TODO OK');
})();
