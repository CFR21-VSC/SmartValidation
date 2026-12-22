// Prueba de las funciones puras del panel Agentes: js/agents-panel.js.
const path = require('path');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };

const AGENTES = [{ id: 'clasificador-gamp', nombre: 'Gampi', linea: 'Categoría GAMP del sistema', etapas: ['inicio', 'HLRA', 'VP'], clase: 'ap-av-gampi' }];
const NOMBRES = ['etapaDeDocumento', 'agenteDeEtapa', 'calcularPaso', 'disponible', 'contarCaracteres', 'mensajeDeError', 'corridaDesdeRespuesta', 'fraseDePisoYTecho', 'corridaPendiente', 'contarRecortado', 'numeroDeCategoria', 'hayQueConfirmar', 'fraseDeCambio', 'validarMotivo', 'cuerpoDeDecision', 'mensajeDeDecision', 'puedeAceptar', 'textoDeDecision', 'descripcionCambio', 'resumenDeCorrida', 'puedeDecidir', 'tituloDelRecorrido', 'esPendienteDeDecision', 'propio', 'enunciadoDePregunta', 'etiquetaDeOpcion', 'recorridoEnPalabras', 'tituloSinDato', 'avisoDeVersionGuia', 'puedeVerLector', 'estadoDeGampi', 'manualesVigentes', 'estadoDeLector', 'textoReedi', 'faltaDescripcion', 'textoOrigenDescripcion', 'corridasDeGampi', 'lecturaHabilitada'];
const codigo = extraerDeArchivo(path.join(SRV, 'js', 'agents-panel.js'), NOMBRES);
let etapaDeDocumento, agenteDeEtapa, calcularPaso, disponible, contarCaracteres, mensajeDeError, corridaDesdeRespuesta, fraseDePisoYTecho, corridaPendiente, contarRecortado, numeroDeCategoria, hayQueConfirmar, fraseDeCambio, validarMotivo, cuerpoDeDecision, mensajeDeDecision, puedeAceptar, textoDeDecision, descripcionCambio, resumenDeCorrida, puedeDecidir, tituloDelRecorrido, enunciadoDePregunta, etiquetaDeOpcion, recorridoEnPalabras, tituloSinDato, avisoDeVersionGuia, puedeVerLector, estadoDeGampi, estadoDeLector, textoReedi, textoOrigenDescripcion, corridasDeGampi, lecturaHabilitada;
try { ({ etapaDeDocumento, agenteDeEtapa, calcularPaso, disponible, contarCaracteres, mensajeDeError, corridaDesdeRespuesta, fraseDePisoYTecho, corridaPendiente, contarRecortado, numeroDeCategoria, hayQueConfirmar, fraseDeCambio, validarMotivo, cuerpoDeDecision, mensajeDeDecision, puedeAceptar, textoDeDecision, descripcionCambio, resumenDeCorrida, puedeDecidir, tituloDelRecorrido, enunciadoDePregunta, etiquetaDeOpcion, recorridoEnPalabras, tituloSinDato, avisoDeVersionGuia, puedeVerLector, estadoDeGampi, estadoDeLector, textoReedi, textoOrigenDescripcion, corridasDeGampi, lecturaHabilitada } = new Function('AGENTES', codigo + '\nreturn { ' + NOMBRES.join(', ') + ' };')(AGENTES)); }
catch (e) { ok(false, 'se pueden extraer las funciones de js/agents-panel.js (' + e.message + ')'); }

if (estadoDeGampi && estadoDeLector) {
  const e0 = { ok: true, permitido: true, puede: true, descripcion: { presente: true, chars: 300, minimo: 200 }, consentimiento: { dado: true, vigente: true } };
  const g = (e, v) => estadoDeGampi(e, v || {});
  ok(g(null) === 'No disponible', 'estado de Gampi: sin estado -> No disponible');
  ok(g(Object.assign({}, e0, { puede: false, motivo_no: 'apagado' })) === 'No disponible', 'estado de Gampi: agentes apagados -> No disponible');
  ok(g(Object.assign({}, e0, { descripcion: { presente: false, chars: 0, minimo: 200 } })) === 'Falta la descripción', 'estado de Gampi: Falta la descripción');
  ok(g(Object.assign({}, e0, { consentimiento: { dado: false, vigente: false } })) === 'Falta el consentimiento', 'estado de Gampi: Falta el consentimiento');
  ok(g(e0) === 'Lista para clasificar', 'estado de Gampi: Lista para clasificar');
  ok(g(e0, { corrida: { resultado: 'propuesta', categoria: '4', decision: null } }) === 'Categoría propuesta: 4', 'estado de Gampi: Categoría propuesta: 4');
  ok(g(e0, { corrida: { resultado: 'requiere_humano', categoria: null, decision: null } }) === 'Requiere revisión humana', 'estado de Gampi: Requiere revisión humana');
  ok(g(e0, { corrida: { resultado: 'propuesta', categoria: '4', decision: 'aceptada', categoriaFinal: '4' } }) === 'Aceptada: GAMP 4', 'estado de Gampi: decisión tomada');
  ok(g(e0, { corrida: { error: { texto: 'x', reintentar: true } } }) === 'No se pudo clasificar', 'estado de Gampi: error');
  ok(estadoDeLector(null) === null && estadoDeLector(undefined) === null, 'estado de Reedi: sin lista (pedido fallido) -> sin estado');
  ok(estadoDeLector([]) === 'Sin manuales', 'estado de Reedi: Sin manuales');
  ok(estadoDeLector([{ codigo: 'A' }]) === '1 manual', 'estado de Reedi: 1 manual');
  ok(estadoDeLector([{ codigo: 'A' }, { codigo: 'B' }, { codigo: 'C' }]) === '3 manuales', 'estado de Reedi: N manuales');
  ok(estadoDeLector([{ codigo: 'A', retirado: true }]) === 'Sin manuales' && estadoDeLector([{ codigo: 'A', retirado: true }, { codigo: 'B' }]) === '1 manual', 'estado de Reedi: los retirados no cuentan');
}
if (corridasDeGampi) {
  const l = [{ id: 'r1', agente: 'lector_descripcion' }, { id: 'g1', agente: 'clasificador_gamp' }, { id: 'x' }, null];
  ok(JSON.stringify(corridasDeGampi(l).map((c) => c.id)) === '["g1"]' && corridasDeGampi(null).length === 0, 'la lista de corridas de Gampi no incluye las lecturas de Reedi');
}
if (textoReedi && textoOrigenDescripcion) {
  const on = { lector: { permitido: true, lectura_habilitada: true } }, off = { lector: { permitido: true, lectura_habilitada: false } };
  const sin = Object.assign({ descripcion: { presente: false, chars: 0, minimo: 200 } }, on), con = Object.assign({ descripcion: { presente: true, chars: 300, minimo: 200 } }, on);
  const etapa1 = 'Cargá el manual del proveedor y elegí qué secciones leer.';
  ok(lecturaHabilitada(on) === true && lecturaHabilitada(off) === false && lecturaHabilitada({ lector: { permitido: true } }) === false && lecturaHabilitada(null) === false, 'lectura habilitada: solo con el campo en true (sin el campo, apagada)');
  ok(lecturaHabilitada(Object.assign({ puede: false, motivo_no: 'apagado' }, on)) === false && lecturaHabilitada(Object.assign({ puede: false, motivo_no: 'sin_clave' }, on)) === false && lecturaHabilitada(Object.assign({ puede: true, motivo_no: null }, on)) === true, 'lectura habilitada: con los agentes apagados (puede false o motivo apagado) cuenta como apagada');
  ok(textoReedi(Object.assign({ descripcion: { presente: false, chars: 0, minimo: 200 } }, off)) === etapa1 && textoReedi({ descripcion: { presente: false, chars: 0, minimo: 200 }, lector: { permitido: true } }) === etapa1, 'texto de Reedi con la lectura apagada (o servidor viejo): el de la etapa 1, sin prometer la propuesta');
  ok(textoReedi(sin) === 'Si tenés el manual del proveedor, Reedi propone la descripción del sistema con la página de cada dato. Vos la corregís y la aceptás.' && textoReedi(Object.assign({ descripcion: { chars: 199, minimo: 200 } }, on)) === textoReedi(sin) && textoReedi(null) === etapa1, 'texto de Reedi sin descripción');
  ok(textoReedi(con) === etapa1, 'texto de Reedi con descripción');
  const en = Date.UTC(2026, 11, 20, 15, 0, 0) / 1000, cuando = (() => { const f = new Date(en * 1000); const d = (n) => (n < 10 ? '0' : '') + n; return d(f.getDate()) + '/' + d(f.getMonth() + 1) + '/' + f.getFullYear(); })();
  ok(textoOrigenDescripcion({ tipo: 'documento', codigo: 'MAN-LIMS', paginas: [8, 44], por: 'adm_a', en }) === 'Propuesta por Reedi desde MAN-LIMS (p. 8, 44) y aceptada por adm_a el ' + cuando + '.', 'origen: documento');
  ok(textoOrigenDescripcion({ tipo: 'documento_editado', codigo: 'MAN-LIMS', paginas: [8], por: 'adm_a', en }) === 'Propuesta por Reedi desde MAN-LIMS (p. 8) y corregida y aceptada por adm_a el ' + cuando + '.', 'origen: documento corregido');
  ok(textoOrigenDescripcion({ tipo: 'editado', por: 'adm_a', en }) === 'Escrita a mano por adm_a el ' + cuando + '.', 'origen: escrita a mano');
  const prev = { tipo: 'editado', por: 'adm_a', en, previo: { tipo: 'documento', documento: 'd'.repeat(32), lectura: 'e'.repeat(32), paginas: [5, 7] } };
  ok(textoOrigenDescripcion(prev, [{ id: 'd'.repeat(32), codigo: 'MAN-LIMS' }]) === 'Editada a mano por adm_a sobre la propuesta de Reedi desde MAN-LIMS (p. 5, 7) el ' + cuando + '.' && textoOrigenDescripcion(prev) === 'Editada a mano por adm_a sobre la propuesta de Reedi (p. 5, 7) el ' + cuando + '.', 'origen: editada sobre la propuesta de Reedi (código solo si se resuelve)');
  ok(textoOrigenDescripcion(null) === '' && textoOrigenDescripcion(undefined) === '' && textoOrigenDescripcion({ tipo: 'raro' }) === '', 'origen: sin origen o desconocido -> vacío');
}
if (etapaDeDocumento) {
  ok(etapaDeDocumento(null) === 'inicio' && etapaDeDocumento({ type: 'hlra' }) === 'HLRA', 'etapa por documento');
  ok(agenteDeEtapa('inicio').id === 'clasificador-gamp' && agenteDeEtapa('VP') && agenteDeEtapa('HLRA'), 'Gampi en inicio, HLRA y VP');
  ok(agenteDeEtapa('URS') === null && agenteDeEtapa('VSR') === null, 'sin agente en las demás etapas');
}

// Estado del servidor (forma de GET /agentes/estado) con valores por defecto de «todo listo».
const est = (c) => Object.assign({ ok: true, permitido: true, puede: true, motivo_no: null,
  descripcion: { presente: true, chars: 300, minimo: 200, maximo: 8000 },
  consentimiento: { dado: true, vigente: true, version_actual: 'v1', texto: 't' } }, c || {});
if (calcularPaso) {
  const filas = [
    ['sin estado', null, {}, 'no_disponible'],
    ['sin permiso (permitido false)', est({ permitido: false, puede: false, motivo_no: 'sin_permiso' }), {}, 'no_disponible'],
    ['sin bloque de descripcion', { ok: true, permitido: true, puede: true }, {}, 'no_disponible'],
    ['descripcion ausente', est({ descripcion: { presente: false, chars: 0, minimo: 200, maximo: 8000 } }), {}, 'sin_descripcion'],
    ['descripcion de 199', est({ descripcion: { presente: true, chars: 199, minimo: 200, maximo: 8000 } }), {}, 'sin_descripcion'],
    ['descripcion de 200 sin consentimiento vigente', est({ descripcion: { presente: true, chars: 200 }, consentimiento: { dado: true, vigente: false } }), {}, 'sin_consentimiento'],
    ['listo para correr', est(), {}, 'listo'],
    ['listo con vista sin corrida', est(), { corrida: null }, 'listo'],
    ['con propuesta sin decision', est(), { corrida: { resultado: 'propuesta', categoria: '4', decision: null, error: null } }, 'resultado'],
    ['requiere revision humana sin decision', est(), { corrida: { resultado: 'requiere_humano', categoria: null, decision: null, error: null } }, 'resultado'],
    ['con decision', est(), { corrida: { resultado: 'propuesta', categoria: '4', decision: 'aceptada', error: null } }, 'decidida'],
    ['con error', est(), { corrida: { error: { texto: 'x', reintentar: true } } }, 'error'],
    ['corrida con error de contrato', est(), { corrida: { resultado: 'error_contrato', decision: null, error: { texto: 'x', reintentar: true } } }, 'error'],
    ['agentes apagados no cambia el paso (sin descripcion)', est({ puede: false, motivo_no: 'apagado', descripcion: { presente: false, chars: 0 } }), {}, 'sin_descripcion'],
    ['sin clave no cambia el paso (sin consentimiento)', est({ puede: false, motivo_no: 'sin_clave', consentimiento: { vigente: false } }), {}, 'sin_consentimiento'],
    ['apagado con todo cargado sigue en listo', est({ puede: false, motivo_no: 'apagado' }), {}, 'listo']
  ];
  filas.forEach(([nombre, e, v, esperado]) => { const r = calcularPaso(e, v); ok(r === esperado, 'calcularPaso: ' + nombre + ' -> ' + esperado + (r === esperado ? '' : ' (dio ' + r + ')')); });
  ok(disponible(est()) === true && disponible(est({ puede: false, motivo_no: 'apagado' })) === false && disponible(null) === false && disponible(est({ puede: undefined })) === false, 'disponible: solo con puede === true');
}
if (contarCaracteres) {
  ok(contarCaracteres('a\u{1F600}b') === 3 && contarCaracteres('') === 0 && contarCaracteres('abc') === 3, 'contarCaracteres cuenta los caracteres de mas de 16 bits como uno');
}

if (mensajeDeError) {
  const T = (nombre, st, d, texto, reint) => { const r = mensajeDeError(st, d); ok(r && r.texto === texto && r.reintentar === reint, 'mensajeDeError: ' + nombre + (r ? '' : ' (null)')); };
  T('sin respuesta', null, null, 'No hay conexión con el servidor.', true);
  { const r = mensajeDeError(409, { reason: 'proyecto_cerrado' }); ok(r && /cerrado/.test(r.texto) && /adenda/.test(r.texto) && r.reintentar === false, 'mensajeDeError: 409 proyecto_cerrado dice el motivo y no reintenta'); }
  T('401', 401, {}, 'La sesión venció. Volvé a ingresar; lo que escribiste se conserva.', false);
  T('400 sin_descripcion', 400, { reason: 'sin_descripcion', campo: 'descripcion_sistema', error: 'El proyecto no tiene descripción del sistema.' }, 'El proyecto no tiene descripción del sistema.', false);
  T('400 con campo', 400, { campo: 'descripcion_sistema', error: 'Muy corta.' }, 'Muy corta.', false);
  T('403 sin consentimiento', 403, { reason: 'sin_consentimiento', error: 'x' }, 'Falta el consentimiento de este proyecto.', false);
  T('403 sin permiso', 403, { ok: false }, 'No tenés permiso para usar agentes en este proyecto.', false);
  T('429', 429, {}, 'Se alcanzó un tope de uso. Probá más tarde o avisá al administrador.', false);
  T('502', 502, { corrida_id: 'a' }, 'El proveedor de IA no pudo completar la solicitud.', true);
  T('503', 503, { reason: 'agentes_apagados' }, 'Los agentes no están disponibles en este servidor.', false);
  T('200 error_contrato', 200, { ok: true, resultado: 'error_contrato' }, 'El modelo no devolvió un formulario válido; derivar a QA.', true);
  T('500', 500, { ok: false }, 'Error interno del agente.', true);
  T('otro', 418, {}, 'Error interno del agente.', true);
}
if (corridaDesdeRespuesta) {
  const salida = { resultado: 'propuesta', categoria_propuesta: '3', recorrido: ['a', 'b'], respuestas: [{ pregunta_id: 'Q1', opcion: 'software', fundamento: 'f', cita: 'c' }], faltantes: ['Q2'],
    avisos: [{ codigo: 'X', mensaje: 'm' }], piso_categoria: '3', techo_categoria: '3' };
  const fresca = corridaDesdeRespuesta(Object.assign({ ok: true, corrida_id: 'abc' }, salida));
  ok(fresca && fresca.id === 'abc' && fresca.resultado === 'propuesta' && fresca.categoria === '3' && fresca.piso === '3' && fresca.techo === '3' && fresca.respuestas.length === 1 && fresca.recorrido.length === 2 && fresca.faltantes[0] === 'Q2' && fresca.avisos[0].mensaje === 'm' && fresca.decision === null && fresca.error === null, 'corridaDesdeRespuesta: respuesta del POST');
  const guardada = corridaDesdeRespuesta({ ok: true, corrida: { id: 'xyz', resultado: 'requiere_humano', categoria_propuesta: null, decision: 'rechazada', salida_json: Object.assign({}, salida, { resultado: 'requiere_humano', categoria_propuesta: null, piso_categoria: '3', techo_categoria: '5' }) } });
  ok(guardada && guardada.id === 'xyz' && guardada.resultado === 'requiere_humano' && guardada.categoria === null && guardada.piso === '3' && guardada.techo === '5' && guardada.decision === 'rechazada' && guardada.respuestas.length === 1, 'corridaDesdeRespuesta: corrida guardada (GET /corridas/{id})');
  const errC = corridaDesdeRespuesta({ ok: true, corrida_id: 'e1', resultado: 'error_contrato', categoria_propuesta: null, respuestas: [], recorrido: [], faltantes: [], avisos: [] });
  ok(errC && errC.error && errC.error.reintentar === true && /derivar a QA/.test(errC.error.texto), 'corridaDesdeRespuesta: error_contrato trae su error');
  const errG = corridaDesdeRespuesta({ ok: true, corrida: { id: 'e2', resultado: 'error_contrato', categoria_propuesta: null, decision: null, salida_json: null } });
  ok(errG && errG.error && errG.respuestas.length === 0 && errG.recorrido.length === 0, 'corridaDesdeRespuesta: corrida guardada con error y sin salida');
  ok(corridaDesdeRespuesta(null) === null && corridaDesdeRespuesta({}) === null && corridaDesdeRespuesta({ ok: true, corrida: null }) === null, 'corridaDesdeRespuesta: sin datos devuelve null');
}
if (fraseDePisoYTecho) {
  ok(fraseDePisoYTecho('3', '5') === 'categoría mínima 3, máxima 5', 'frase de piso y techo distintos');
  ok(fraseDePisoYTecho('4', '4') === 'categoría 4', 'frase con piso igual al techo');
  ok(fraseDePisoYTecho(null, null) === '' && fraseDePisoYTecho('3', null) === 'categoría mínima 3', 'frase sin datos o solo piso');
}
if (contarRecortado) {
  ok(contarRecortado('a'.repeat(190) + ' '.repeat(15)) === 190 && contarRecortado('  hola \n') === 4, 'contarRecortado: no cuenta los espacios de los extremos');
  ok(contarRecortado('   \n\t ') === 0 && contarRecortado('') === 0, 'contarRecortado: solo espacios cuenta cero');
  ok(contarRecortado(' a b ') === 3 && contarRecortado(' \u{1F600} ') === 1, 'contarRecortado: respeta los espacios del medio y los caracteres de mas de 16 bits');
}
if (corridaPendiente) {
  const u = (c) => est({ ultima_corrida: Object.assign({ id: 'a', resultado: 'propuesta', categoria_propuesta: '3', decision: null }, c) });
  ok(corridaPendiente(u()) === 'a' && corridaPendiente(u({ resultado: 'requiere_humano' })) === 'a', 'corridaPendiente: propuesta o derivación sin decisión');
  ok(corridaPendiente(u({ decision: 'aceptada' })) === null && corridaPendiente(u({ resultado: 'error_contrato' })) === null && corridaPendiente(est()) === null && corridaPendiente(est({ ultima_corrida: null })) === null && corridaPendiente(null) === null, 'corridaPendiente: con decisión, con error o sin corrida no hay pendiente');
}
if (numeroDeCategoria) {
  ok(numeroDeCategoria('GAMP 3') === '3' && numeroDeCategoria('GAMP 5') === '5' && numeroDeCategoria(null) === null && numeroDeCategoria('texto raro') === null && numeroDeCategoria('') === null, 'numeroDeCategoria: «GAMP N» da N; lo demas, null');
}
if (hayQueConfirmar) {
  ok(hayQueConfirmar('GAMP 3', '4') === true && hayQueConfirmar('GAMP 3', '3') === false, 'hayQueConfirmar: pide confirmar solo si la vigente es distinta de la que quedaria');
  ok(hayQueConfirmar(null, '4') === false && hayQueConfirmar('', '4') === false && hayQueConfirmar(undefined, '4') === false, 'hayQueConfirmar: sin categoria vigente no hay nada que pisar');
  ok(hayQueConfirmar('Categoria heredada', '3') === true, 'hayQueConfirmar: un texto heredado tambien se confirma');
}
if (fraseDeCambio) {
  ok(fraseDeCambio('GAMP 3', '4') === 'Hoy: GAMP 3 → pasaría a GAMP 4', 'fraseDeCambio: «Hoy: GAMP 3 → pasaría a GAMP 4»');
  ok(fraseDeCambio('Categoria heredada', '1') === 'Hoy: Categoria heredada → pasaría a GAMP 1', 'fraseDeCambio: con texto heredado lo muestra tal cual');
}
if (validarMotivo) {
  const v = (t, o) => validarMotivo(t, o);
  ok(v('a'.repeat(9), true).ok === false && v('a'.repeat(10), true).ok === true && v('a'.repeat(500), true).ok === true && v('a'.repeat(501), true).ok === false, 'validarMotivo obligatorio: de 10 a 500');
  ok(v('  ' + 'a'.repeat(8) + '  ', true).ok === false && v('  ' + 'a'.repeat(8) + '  ', true).n === 8, 'validarMotivo: no cuenta los espacios de los extremos');
  ok(v('', false).ok === true && v('   ', false).ok === true && v('a'.repeat(501), false).ok === false && v('corto', false).ok === true, 'validarMotivo opcional: vacio vale, hasta 500');
  ok(v('  hola mundo largo  ', true).texto === 'hola mundo largo', 'validarMotivo devuelve el texto recortado');
}
if (cuerpoDeDecision) {
  const a = cuerpoDeDecision({ decision: 'aceptada', categoria: '3', motivo: '', vista: 'GAMP 3', confirmar: false });
  ok(a.decision === 'aceptada' && a.categoria_final === '3' && a.categoria_vigente_vista === 'GAMP 3' && a.confirmar_cambio === false && !('motivo' in a), 'cuerpoDeDecision: aceptar manda la vista y no manda motivo vacio');
  const m = cuerpoDeDecision({ decision: 'modificada', categoria: '4', motivo: '  cambia el alcance  ', vista: null, confirmar: true });
  ok(m.categoria_final === '4' && m.categoria_vigente_vista === null && m.confirmar_cambio === true && m.motivo === 'cambia el alcance', 'cuerpoDeDecision: modificar manda la vista nula, confirmar y el motivo recortado');
  const r = cuerpoDeDecision({ decision: 'rechazada', categoria: '3', motivo: 'no corresponde', vista: 'GAMP 3', confirmar: true });
  ok(r.decision === 'rechazada' && r.categoria_final === null && !('categoria_vigente_vista' in r) && !('confirmar_cambio' in r) && r.motivo === 'no corresponde', 'cuerpoDeDecision: rechazar no manda categoria ni vista ni confirmacion');
  const h = cuerpoDeDecision({ decision: 'aceptada', categoria: '3', motivo: '', vista: 'Categoria heredada', confirmar: false });
  ok(h.categoria_vigente_vista === 'Categoria heredada', 'cuerpoDeDecision: una vigente heredada va como texto crudo');
}
if (mensajeDeDecision) {
  { const r = mensajeDeDecision(409, { reason: 'proyecto_cerrado' }); ok(r && /cerrado/.test(r.texto) && /adenda/.test(r.texto) && r.accion === 'ninguna', 'mensajeDeDecision: 409 proyecto_cerrado dice el motivo (no "ya tenia una decision")'); }
  const c = mensajeDeDecision(409, { reason: 'categoria_cambio', vigente: 'GAMP 5' });
  ok(c.accion === 'recargar_categoria' && c.vigente === 'GAMP 5' && /cambió/.test(c.texto), 'mensajeDeDecision: 409 categoria_cambio recarga la categoria');
  const q = mensajeDeDecision(409, { reason: 'requiere_confirmacion', vigente: 'GAMP 3', nueva: 'GAMP 4' });
  ok(q.accion === 'recargar_categoria' && q.vigente === 'GAMP 3', 'mensajeDeDecision: 409 requiere_confirmacion tambien');
  const v = mensajeDeDecision(409, { ok: false, reason: 'corrida_desactualizada', error: 'texto del servidor' });
  ok(v.texto === 'Esta corrida ya no es la vigente. Volvé a clasificar.' && v.accion === 'recargar_corrida', 'mensajeDeDecision: 409 corrida_desactualizada dice que ya no es la vigente y recarga');
  const d = mensajeDeDecision(409, { ok: false, error: 'Esta corrida ya tiene una decisión registrada.' });
  ok(d.accion === 'recargar_corrida' && /ya tenía una decisión/.test(d.texto), 'mensajeDeDecision: 409 sin motivo es «ya tiene decision» y recarga la corrida');
  ok(mensajeDeDecision(400, { error: 'Una modificación exige un motivo de 10 a 500 caracteres.' }).texto === 'Una modificación exige un motivo de 10 a 500 caracteres.', 'mensajeDeDecision: 400 muestra el texto del servidor');
  ok(mensajeDeDecision(403, {}).accion === 'ninguna' && /permiso/.test(mensajeDeDecision(403, {}).texto), 'mensajeDeDecision: 403 sin permiso');
  ok(mensajeDeDecision(404, {}).accion === 'ninguna' && /no está en el servidor|no existe|encontr/.test(mensajeDeDecision(404, {}).texto), 'mensajeDeDecision: 404');
  ok(/No hubo respuesta/.test(mensajeDeDecision(null, null).texto) && mensajeDeDecision(null, null).accion === 'ninguna', 'mensajeDeDecision: sin respuesta');
  ok(mensajeDeDecision(500, {}).accion === 'ninguna' && mensajeDeDecision(500, {}).texto.length > 0, 'mensajeDeDecision: otros errores, mensaje generico');
}
if (puedeAceptar) {
  ok(puedeAceptar({ resultado: 'propuesta', categoria: '3', decision: null }) === true, 'puedeAceptar: propuesta con categoria');
  ok(puedeAceptar({ resultado: 'requiere_humano', categoria: null, decision: null }) === false && puedeAceptar({ resultado: 'requiere_humano', categoria: '4', decision: null }) === false, 'puedeAceptar: una derivacion nunca se acepta');
  ok(puedeAceptar({ resultado: 'propuesta', categoria: null, decision: null }) === false && puedeAceptar(null) === false && puedeAceptar({ resultado: 'propuesta', categoria: '3', decision: 'aceptada' }) === false, 'puedeAceptar: sin categoria, sin corrida o ya decidida no');
}
if (textoDeDecision) {
  ok(textoDeDecision({ decision: 'aceptada', categoriaFinal: '3' }) === 'Aceptada: GAMP 3' && textoDeDecision({ decision: 'modificada', categoriaFinal: '4' }) === 'Modificada: GAMP 4' && textoDeDecision({ decision: 'rechazada', categoriaFinal: null }) === 'Rechazada', 'textoDeDecision: que se decidio');
}
if (corridaDesdeRespuesta) {
  const g = corridaDesdeRespuesta({ ok: true, corrida: { id: 'x', resultado: 'propuesta', categoria_propuesta: '3', salida_json: {}, decision: 'modificada', categoria_final: '4', decision_usuario: 'ana', decision_motivo: 'por alcance', decision_en: '2026-12-08T10:00:00+00:00' } });
  ok(g.decision === 'modificada' && g.categoriaFinal === '4' && g.decisionUsuario === 'ana' && g.decisionMotivo === 'por alcance' && g.decisionEn === '2026-12-08T10:00:00+00:00', 'corridaDesdeRespuesta: trae los datos de la decision');
  const n = corridaDesdeRespuesta({ ok: true, corrida: { id: 'x', resultado: 'propuesta', categoria_propuesta: '3', salida_json: {}, decision: null } });
  ok(n.categoriaFinal === null && n.decisionUsuario === null && n.decisionMotivo === null && n.decisionEn === null, 'corridaDesdeRespuesta: sin decision, esos datos son nulos');
}
if (descripcionCambio) {
  const e = (ult, sha) => ({ descripcion: { sha256: sha }, ultima_corrida: ult });
  ok(descripcionCambio(e({ entrada_sha256: 'aaa' }, 'aaa')) === false, 'descripcionCambio: misma huella, no cambio');
  ok(descripcionCambio(e({ entrada_sha256: 'aaa' }, 'bbb')) === true, 'descripcionCambio: huella distinta, cambio');
  ok(descripcionCambio(e(null, 'bbb')) === false && descripcionCambio({ descripcion: { sha256: 'b' } }) === false, 'descripcionCambio: sin corrida no hay aviso');
  ok(descripcionCambio(e({ entrada_sha256: null }, 'bbb')) === false && descripcionCambio(e({ entrada_sha256: 'aaa' }, null)) === false, 'descripcionCambio: sin huella de un lado no hay aviso');
  ok(descripcionCambio(null) === false && descripcionCambio({}) === false, 'descripcionCambio: sin estado, falso');
}
if (resumenDeCorrida) {
  const iso = new Date(2026, 11, 8, 14, 5).toISOString();   // hora local: la prueba no depende de la zona
  ok(resumenDeCorrida({ creado_en: iso, resultado: 'propuesta', categoria_propuesta: '3', decision: 'aceptada' }) === '08/12 14:05 · Categoría 3 · aceptada', 'resumenDeCorrida: propuesta aceptada');
  ok(resumenDeCorrida({ creado_en: iso, resultado: 'propuesta', categoria_propuesta: '3', decision: null }) === '08/12 14:05 · Categoría 3 · sin decisión', 'resumenDeCorrida: propuesta sin decision');
  ok(resumenDeCorrida({ creado_en: iso, resultado: 'propuesta', categoria_propuesta: '4', decision: 'modificada', categoria_final: '5' }) === '08/12 14:05 · Categoría 4 · modificada' && resumenDeCorrida({ creado_en: iso, resultado: 'propuesta', categoria_propuesta: '4', decision: 'rechazada' }) === '08/12 14:05 · Categoría 4 · rechazada', 'resumenDeCorrida: modificada y rechazada');
  ok(resumenDeCorrida({ creado_en: iso, resultado: 'requiere_humano', categoria_propuesta: null, decision: null }) === '08/12 14:05 · requiere revisión humana · sin decisión', 'resumenDeCorrida: requiere revision humana');
  ok(resumenDeCorrida({ creado_en: iso, resultado: 'requiere_humano', categoria_propuesta: null, decision: 'modificada' }) === '08/12 14:05 · requiere revisión humana · modificada', 'resumenDeCorrida: derivacion decidida');
  ok(resumenDeCorrida({ creado_en: iso, resultado: 'error_contrato', decision: null }) === '08/12 14:05 · error' && resumenDeCorrida({ creado_en: iso, resultado: 'error_proveedor' }) === '08/12 14:05 · error', 'resumenDeCorrida: error');
  ok(resumenDeCorrida({ creado_en: 'basura', resultado: 'propuesta', categoria_propuesta: '3', decision: null }) === 'Categoría 3 · sin decisión', 'resumenDeCorrida: sin fecha valida no la muestra');
}
if (puedeDecidir) {
  const sha = 'a1';
  const C = (id, extra) => Object.assign({ id: id, resultado: 'propuesta', categoria: '3', decision: null, huella: sha }, extra || {});
  const L = (...f) => f.map(([id, res, dec]) => ({ id: id, resultado: res, decision: dec || null }));
  ok(puedeDecidir(C('r2'), sha, L(['r2', 'propuesta'], ['r1', 'propuesta'])) === true, 'puedeDecidir: la mas reciente con propuesta y la descripcion de ahora');
  ok(puedeDecidir(C('r1'), sha, L(['r2', 'propuesta'], ['r1', 'propuesta'])) === false, 'puedeDecidir: una anterior no');
  ok(puedeDecidir(C('r2', { huella: 'otra' }), sha, L(['r2', 'propuesta'])) === false, 'puedeDecidir: hecha con otra descripcion no');
  ok(puedeDecidir(C('r2', { decision: 'aceptada' }), sha, L(['r2', 'propuesta'])) === false, 'puedeDecidir: ya decidida no');
  ok(puedeDecidir(C('r2', { resultado: 'error_contrato' }), sha, L(['r2', 'error_contrato'])) === false, 'puedeDecidir: una corrida con error no');
  ok(puedeDecidir(C('r1'), sha, L(['r3', 'error_contrato'], ['r2', 'error_contrato'], ['r1', 'propuesta'])) === false, 'puedeDecidir: una corrida mas nueva, aunque haya dado error, deja de ser vigente a la anterior (igual que el servidor)');
  ok(puedeDecidir(C('r1'), sha, L(['r2', 'requiere_humano'], ['r1', 'propuesta'])) === false, 'puedeDecidir: una derivacion mas nueva es la vigente');
  ok(puedeDecidir(C('r2'), sha, L(['r2', 'propuesta', 'aceptada'], ['r1', 'propuesta'])) === true && puedeDecidir(C('r1'), sha, L(['r2', 'propuesta', 'aceptada'], ['r1', 'propuesta'])) === false, 'puedeDecidir: la ultima corrida manda aunque este decidida');
  ok(puedeDecidir(C('r2'), sha, null) === true && puedeDecidir(C('r9'), sha, L(['r2', 'propuesta'])) === true, 'puedeDecidir: sin lista, o con la corrida recien hecha que todavia no esta en ella, se decide por la huella');
  ok(puedeDecidir(C('r2', { huella: null }), sha, null) === true && puedeDecidir(C('r2'), null, null) === true, 'puedeDecidir: sin huella de un lado no se descarta');
  ok(puedeDecidir(null, sha, null) === false, 'puedeDecidir: sin corrida, falso');
}
if (tituloDelRecorrido) {
  ok(tituloDelRecorrido(0) === 'Recorrido' && tituloDelRecorrido(1) === 'Recorrido (1 pregunta)' && tituloDelRecorrido(5) === 'Recorrido (5 preguntas)', 'tituloDelRecorrido: sin preguntas no dice «0 preguntas»');
}
const TEXTOS = { version_guia: 'g-1', preguntas: {
  Q1: { enunciado: '¿Qué tipo de sistema es, según GAMP?', opciones: { software: 'Software comercial: producto con licencia que también usan otras empresas.', a_medida: 'Sistema a medida' } },
  Q1_1: { enunciado: '¿Otros sistemas dependen de esta plataforma?', opciones: {} } } };
if (enunciadoDePregunta) {
  ok(enunciadoDePregunta('Q1', TEXTOS) === '¿Qué tipo de sistema es, según GAMP?', 'enunciadoDePregunta: el de la guía');
  ok(enunciadoDePregunta('Q9', TEXTOS) === null && enunciadoDePregunta('Q1', null) === null && enunciadoDePregunta('__proto__', TEXTOS) === null && enunciadoDePregunta('constructor', TEXTOS) === null, 'enunciadoDePregunta: una pregunta que la guia no tiene (o sin textos) da null');
}
if (etiquetaDeOpcion) {
  ok(etiquetaDeOpcion('Q1', 'software', TEXTOS) === 'Software comercial', 'etiquetaDeOpcion: lo que va antes de los dos puntos');
  ok(etiquetaDeOpcion('Q1', 'a_medida', TEXTOS) === 'Sistema a medida', 'etiquetaDeOpcion: sin dos puntos, el texto entero');
  ok(etiquetaDeOpcion('Q1_1', 'si', TEXTOS) === 'Sí' && etiquetaDeOpcion('Q1_1', 'no', TEXTOS) === 'No', 'etiquetaDeOpcion: si y no en palabras');
  ok(etiquetaDeOpcion('Q1', 'opcion_vieja', TEXTOS) === 'opcion vieja' && etiquetaDeOpcion('Q7', 'config_basica', TEXTOS) === 'config basica' && etiquetaDeOpcion('Q1', 'software', null) === 'software', 'etiquetaDeOpcion: si la guia no la tiene cae al codigo, sin fallar');
  ok(etiquetaDeOpcion('Q1', 'toString', TEXTOS) === 'toString' && etiquetaDeOpcion('Q1', undefined, TEXTOS) === '', 'etiquetaDeOpcion: claves raras no fallan');
}
if (recorridoEnPalabras) {
  const r = recorridoEnPalabras([
    { pregunta_id: 'Q1', opcion: 'software', fundamento: 'F1', cita: 'C1' },
    { pregunta_id: 'Q3', opcion: 'sin_dato', fundamento: '', cita: '' },
    { pregunta_id: 'Q1_1', opcion: 'sin_dato' },
    { pregunta_id: 'Q9', opcion: 'raro', fundamento: '', cita: '' }], TEXTOS);
  ok(r.respondidas.length === 2 && r.sinDato.length === 2, 'recorridoEnPalabras: separa las que tienen dato de las de sin dato');
  ok(r.respondidas[0].enunciado === '¿Qué tipo de sistema es, según GAMP?' && r.respondidas[0].etiqueta === 'Software comercial' && r.respondidas[0].id === 'Q1' && r.respondidas[0].opcion === 'software' && r.respondidas[0].fundamento === 'F1' && r.respondidas[0].cita === 'C1', 'recorridoEnPalabras: enunciado, etiqueta, codigo, fundamento y cita');
  ok(r.respondidas[1].enunciado === null && r.respondidas[1].etiqueta === 'raro', 'recorridoEnPalabras: pregunta u opcion que la guia no tiene, caen al codigo');
  ok(r.sinDato[0].id === 'Q3' && r.sinDato[0].enunciado === null && r.sinDato[1].enunciado === '¿Otros sistemas dependen de esta plataforma?', 'recorridoEnPalabras: las de sin dato llevan su enunciado');
  ok(recorridoEnPalabras(null, null).respondidas.length === 0 && recorridoEnPalabras([], TEXTOS).sinDato.length === 0, 'recorridoEnPalabras: sin respuestas no falla');
}
if (tituloSinDato) {
  ok(tituloSinDato(1) === '1 pregunta sin dato en la descripción' && tituloSinDato(26) === '26 preguntas sin dato en la descripción', 'tituloSinDato');
}
if (corridaDesdeRespuesta) {
  ok(corridaDesdeRespuesta({ ok: true, corrida_id: 'x', resultado: 'propuesta', respuestas: [], textos: TEXTOS }).textos === TEXTOS && corridaDesdeRespuesta({ ok: true, corrida: { id: 'x', resultado: 'propuesta', salida_json: {} }, textos: TEXTOS }).textos === TEXTOS, 'corridaDesdeRespuesta: trae los textos de la guia (corrida nueva y guardada)');
  ok(corridaDesdeRespuesta({ ok: true, corrida_id: 'x', resultado: 'propuesta', respuestas: [] }).textos === null && corridaDesdeRespuesta({ ok: true, corrida_id: 'x', resultado: 'propuesta', textos: 'raro' }).textos === null, 'corridaDesdeRespuesta: sin textos, null');
}
if (avisoDeVersionGuia && corridaDesdeRespuesta) {
  const T = (v) => Object.assign({}, TEXTOS, { version_guia: v });
  const guardada = (v, tv) => corridaDesdeRespuesta({ ok: true, corrida: { id: 'x', resultado: 'propuesta', version_guia: v, salida_json: {} }, textos: T(tv) });
  ok(avisoDeVersionGuia(guardada('0.9', '0.10')) === 'Corrida hecha con otra versión de la guía (0.9); las preguntas se muestran con el texto de la versión actual (0.10).', 'avisoDeVersionGuia: corrida guardada con otra version de la guia');
  ok(avisoDeVersionGuia(guardada('0.10', '0.10')) === null, 'avisoDeVersionGuia: misma version, sin aviso');
  ok(avisoDeVersionGuia(guardada(null, '0.10')) === null && avisoDeVersionGuia(guardada('0.9', undefined)) === null, 'avisoDeVersionGuia: sin una de las dos versiones, sin aviso');
  ok(avisoDeVersionGuia(corridaDesdeRespuesta({ ok: true, corrida_id: 'x', resultado: 'propuesta', uso: { version_guia: '0.10' }, textos: T('0.10') })) === null, 'avisoDeVersionGuia: corrida nueva (uso.version_guia) con la guia de ahora, sin aviso');
  ok(/\(0\.9\).*\(0\.10\)/.test(avisoDeVersionGuia(corridaDesdeRespuesta({ ok: true, corrida_id: 'x', resultado: 'propuesta', uso: { version_guia: '0.9' }, textos: T('0.10') }))), 'avisoDeVersionGuia: corrida nueva con otra version avisa con las dos');
  ok(avisoDeVersionGuia(null) === null && avisoDeVersionGuia({}) === null, 'avisoDeVersionGuia: sin corrida no falla');
}
if (puedeVerLector) {
  ok(puedeVerLector({ permitido: true, lector: { permitido: true } }) && !puedeVerLector({ permitido: true }) && !puedeVerLector({ permitido: false, lector: { permitido: true } }), 'puedeVerLector');
  ok(!puedeVerLector(null) && !puedeVerLector({ permitido: true, lector: { permitido: false } }) && !puedeVerLector({ permitido: true, lector: { permitido: 'true' } }) && !puedeVerLector({ permitido: true, lector: null }), 'puedeVerLector: falla cerrada con estado ausente o valores que no son true');
} else ok(false, 'puedeVerLector existe en js/agents-panel.js');
// Frase del contador de la descripcion: la misma funcion en el panel (agents-panel.js) y en el alta/edicion (projects-ui.js).
for (const [archivo, etiqueta] of [['agents-panel.js', 'panel'], ['projects-ui.js', 'alta y edicion']]) {
  let tcd = null;
  try { tcd = new Function(extraerDeArchivo(path.join(SRV, 'js', archivo), ['textoContadorDescripcion']) + ' return textoContadorDescripcion;')(); }
  catch (e) { ok(false, etiqueta + ': se puede extraer textoContadorDescripcion (' + e.message + ')'); }
  if (!tcd) continue;
  const filas = [[0, 'Faltan 200 para el mínimo de 200'], [50, 'Faltan 150 para el mínimo de 200'], [199, 'Faltan 1 para el mínimo de 200'], [200, '200 caracteres (máximo 8000)'],
    [456, '456 caracteres (máximo 8000)'], [8000, '8000 caracteres (máximo 8000)'], [8001, 'Sobran 1: el máximo es 8000'], [8300, 'Sobran 300: el máximo es 8000']];
  filas.forEach(function (f) { ok(tcd(f[0], 200, 8000) === f[1], etiqueta + ': contador con ' + f[0] + ' -> «' + f[1] + '»'); });
}
console.log(fallos ? 'agents-panel-logica: FALLARON ' + fallos : 'agents-panel-logica: TODO OK');
process.exit(fallos ? 1 : 0);
