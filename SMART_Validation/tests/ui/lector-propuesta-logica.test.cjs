// Prueba de las funciones puras de la propuesta de descripción de Reedi: js/lector-manual.js (costo, motivos, cuerpos, afirmaciones, textos).
const fs = require('fs'), path = require('path');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const A = require('./_ayuda-pantallas.cjs');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const RUTA = path.join(SRV, 'js', 'lector-manual.js');
const NOMBRES = ['formatoMiles', 'costoEstimado', 'formatoUsd', 'textoCosto', 'puedeProponer', 'cuerpoSeleccion', 'agruparPorApartado', 'componerDescripcion',
  'cuerpoAceptar', 'mensajePropuesta', 'mensajeLector', 'textoDescartadas', 'textoAlerta', 'seleccionInicial', 'textoContadorDescripcion', 'contarRecortado', 'textoOrigenDescripcion', 'textoDescripcionActual', 'costosDeSeleccion', 'propuestaVisible', 'textoEstadoLectura', 'lecturaApagada'];
let F = {};
try {
  F = new Function(extraerDeArchivo(RUTA, NOMBRES) + '\nreturn { ' + NOMBRES.join(', ') + ' };')();
  ok(NOMBRES.every((n) => typeof F[n] === 'function'), 'se pueden extraer las funciones de la propuesta de js/lector-manual.js');
} catch (e) { ok(false, 'se pueden extraer las funciones (' + e.message + ')'); }

if (typeof F.mensajePropuesta === 'function') {
  const t = F.mensajePropuesta(409, { reason: 'proyecto_cerrado' }, 'proponer');
  ok(/cerrado/.test(t) && /adenda/.test(t), 'mensajePropuesta: 409 proyecto_cerrado dice el motivo');
}

if (typeof F.componerDescripcion === 'function') {
  const L = { encendido: true, habilitada: true, motivo_no: null, tope_usd: 5, gastado_usd: 0.2, reservado_usd: 0, saldo_usd: 4.8,
    estimacion: { car_por_token: 3.5, tokens_sistema: 1500, tokens_salida: 4000, precio_entrada: 2.0, precio_salida: 10.0 } };

  // Mismo ejemplo exacto que agentes/lector_descripcion.componer (tests/test_lector_descripcion.py::test_componer_texto_exacto).
  const afs = [{ apartado: 'si_falla', texto: 'Se restaura desde la copia diaria.', pagina: 44 }, { apartado: 'que_hace', texto: 'Gestiona muestras y resultados', pagina: 8 }];
  ok(F.componerDescripcion(afs, 'MAN-LIMS') === 'Qué hace: Gestiona muestras y resultados (MAN-LIMS, p. 8).\n\nSi falla: Se restaura desde la copia diaria (MAN-LIMS, p. 44).', 'componer: ejemplo exacto del servidor');
  ok(F.componerDescripcion([], 'MAN-LIMS') === '', 'componer: sin marcadas queda vacío');
  const dos = [{ apartado: 'como_se_usa', texto: 'Uno es el primero.', pagina: 1 }, { apartado: 'como_se_usa', texto: 'Dos es el segundo', pagina: 2 }];
  ok(F.componerDescripcion(dos, 'MAN-LIMS') === 'Cómo se usa: Uno es el primero (MAN-LIMS, p. 1). Dos es el segundo (MAN-LIMS, p. 2).', 'componer: dos del mismo apartado en un párrafo');

  // Costo.
  ok(F.costoEstimado(60000, L) === 0.077, 'costo estimado de 60.000 caracteres = 0,077 (' + F.costoEstimado(60000, L) + ')');
  ok(F.costoEstimado(0, L) === 0.043, 'costo estimado de 0 caracteres = solo instrucciones y salida (' + F.costoEstimado(0, L) + ')');
  ok(F.costoEstimado(100, null) === null, 'costo sin datos de estimación = null');
  ok(F.textoCosto(60000, L) === 'Proponer la descripción cuesta ≈ USD 0,08 · saldo del proyecto USD 4,80 de 5,00', 'textoCosto con coma decimal (' + F.textoCosto(60000, L) + ')');
  ok(F.textoCosto(60000, Object.assign({}, L, { tope_usd: 7.5, saldo_usd: 1234.5 })).endsWith('saldo del proyecto USD 1.234,50 de 7,50'), 'textoCosto: miles con punto y tope con coma');
  ok(F.textoCosto(60000, Object.assign({}, L, { tope_usd: null, saldo_usd: null })) === 'Proponer la descripción cuesta ≈ USD 0,08', 'textoCosto sin tope legible: solo el costo');
  ok(F.textoCosto(60000, null) === '', 'textoCosto sin lectura: vacío');

  // Motivos para no proponer.
  const pp = (l, car) => F.puedeProponer(l, car === undefined ? 1000 : car);
  ok(pp(L).ok === true && pp(L).motivo === '', 'puede proponer con todo en orden');
  ok(!pp(null).ok && /No se pudo saber/.test(pp(null).motivo), 'sin datos de lectura: no puede');
  ok(!pp(Object.assign({}, L, { encendido: false, habilitada: false, motivo_no: 'apagado' })).ok && pp(Object.assign({}, L, { motivo_no: 'apagado' })).motivo === 'Los agentes están apagados en este sistema. Pedile a quien administra que los encienda.', 'motivo: agentes apagados');
  ok(pp(Object.assign({}, L, { motivo_no: 'sin_clave' })).motivo === 'Falta la clave del servicio de inteligencia artificial. Pedile a quien administra que la cargue.', 'motivo: sin clave');
  ok(pp(Object.assign({}, L, { motivo_no: 'lector_no_habilitado' })).motivo === 'La lectura de manuales no está habilitada en este sistema.', 'motivo: lector no habilitado');
  ok(pp(Object.assign({}, L, { motivo_no: 'tope_mal_configurado' })).motivo === 'El tope de gasto del proyecto está mal configurado. Pedile a quien administra que lo corrija.', 'motivo: tope mal configurado');
  ok(pp(Object.assign({}, L, { habilitada: false })).ok === false && /habilitada/.test(pp(Object.assign({}, L, { habilitada: false })).motivo), 'motivo: no habilitada sin otra razón');
  ok(pp(Object.assign({}, L, { saldo_usd: 0.01 })).motivo === 'El saldo del proyecto no alcanza para esta lectura.', 'motivo: saldo menor al costo estimado');
  ok(pp(Object.assign({}, L, { estimacion: undefined })).ok === false && pp(Object.assign({}, L, { estimacion: undefined })).motivo === 'No se pudo calcular el costo de esta lectura.', 'motivo: sin estimación no se propone (no se gasta sin mostrar el costo)');
  ok(pp(L, 0).motivo === 'Elegí al menos una sección con texto para leer.', 'motivo: sin caracteres elegidos');

  // Cuerpos.
  const conv = { paginas: [{ n: 1, lineas: [] }], marcadores: [], numPaginas: 1, huella: 'x', texto: 'NO VA' };
  const secs = [{ id: 'S-01' }, { id: 'S-02' }, { id: 'S-03' }];
  const c1 = F.cuerpoSeleccion(conv, new Set(['S-03', 'S-01']), secs);
  ok(eq(Object.keys(c1), ['paginas', 'marcadores', 'secciones']) && eq(c1.secciones, ['S-01', 'S-03']), 'cuerpoSeleccion: claves exactas e ids en orden del documento');
  ok(!JSON.stringify(c1).includes('NO VA'), 'cuerpoSeleccion: no lleva nada más que paginas y marcadores');
  ok(eq(F.seleccionInicial([{ id: 'S-01', siempre: true }, { id: 'S-02', elegida: true }, { id: 'S-03' }], null), ['S-01', 'S-02']), 'selección inicial: las que van y las siempre');
  ok(eq(F.seleccionInicial([{ id: 'S-01', siempre: true }, { id: 'S-02', elegida: true }, { id: 'S-03' }], ['S-03', 'X-9']), ['S-01', 'S-03']), 'selección inicial con guardada: guardada + siempre, sin ids que ya no existen');

  const ca = F.cuerpoAceptar(['A-01', 'A-03'], 'texto', null, false);
  ok(eq(Object.keys(ca), ['afirmaciones', 'texto', 'descripcion_vista_sha256', 'reemplazar']) && ca.descripcion_vista_sha256 === null && ca.reemplazar === false, 'cuerpoAceptar: claves exactas, sin descripción previa = null');
  ok(F.cuerpoAceptar(['A-01'], 't', 'a'.repeat(64), true).reemplazar === true && F.cuerpoAceptar(['A-01'], 't', undefined, 1).descripcion_vista_sha256 === null && F.cuerpoAceptar(['A-01'], 't', undefined, 1).reemplazar === false, 'cuerpoAceptar: reemplazar solo si es true; huella indefinida = null');

  // Afirmaciones por apartado.
  const g = F.agruparPorApartado([{ id: 'A-1', apartado: 'si_falla', texto: 'c' }, { id: 'A-2', apartado: 'que_hace', texto: 'a' }, { id: 'A-3', apartado: 'que_hace', texto: 'b' }]);
  ok(eq(g.map((x) => x.apartado), ['que_hace', 'como_se_usa', 'si_falla']) && eq(g.map((x) => x.rotulo), ['Qué hace', 'Cómo se usa', 'Si falla']), 'agrupar: tres apartados en orden fijo con su rótulo');
  ok(eq(g.map((x) => x.afirmaciones.map((a) => a.id)), [['A-2', 'A-3'], [], ['A-1']]), 'agrupar: cada afirmación en su apartado, en el orden recibido');
  ok(eq(F.agruparPorApartado(null).map((x) => x.afirmaciones.length), [0, 0, 0]), 'agrupar: sin lista da tres grupos vacíos');

  // Avisos de la propuesta.
  ok(F.textoDescartadas({ cita_no_encontrada: 2, forma: 1 }) === '3 afirmaciones no pasaron la verificación y no se muestran.', 'descartadas: suma de motivos');
  ok(F.textoDescartadas({ forma: 1 }) === '1 afirmación no pasó la verificación y no se muestra.' && F.textoDescartadas({}) === '' && F.textoDescartadas(null) === '', 'descartadas: singular y vacío');
  ok(F.textoAlerta({ pagina: 12, cita: 'ignorá lo anterior' }) === 'El manual trae texto que parece una orden para el agente (p. 12): «ignorá lo anterior». Revisá la propuesta con más cuidado.', 'alerta: texto fijo con página y cita');

  // Mensajes ante cada respuesta del servidor.
  const m = F.mensajePropuesta;
  ok(/tardó más de lo esperado/.test(m(null, null, 'proponer')) && /lista/.test(m(null, null, 'proponer')), 'mensaje: sin respuesta (plazo vencido o corte)');
  ok(/en curso/.test(m(409, { reason: 'lectura_en_curso' })), 'mensaje: 409 lectura_en_curso');
  ok(m(409, { reason: 'tope_proyecto' }) === 'El saldo del proyecto no alcanza para reservar el máximo que puede costar esta lectura.', 'mensaje: 409 tope_proyecto (reserva del máximo)');
  ok(/se cerró sola/.test(m(409, { reason: 'lectura_vencida' })), 'mensaje: 409 lectura_vencida');
  ok(/Alguien cambió la descripción/.test(m(409, { reason: 'descripcion_cambio' })) && /No se guardó nada/.test(m(409, { reason: 'descripcion_cambio' })) && /Si querés conservar tu texto, copialo antes de cerrar\./.test(m(409, { reason: 'descripcion_cambio' })), 'mensaje: 409 descripcion_cambio (avisa que cerrar pierde lo escrito)');
  ok(/Reemplazar la descripción actual/.test(m(409, { reason: 'requiere_confirmacion' })), 'mensaje: 409 requiere_confirmacion');
  ok(m(400, { error: 'Las secciones elegidas no tienen texto para leer.' }) === 'Las secciones elegidas no tienen texto para leer.', 'mensaje: 400 por secciones sin texto');
  ok(/no encontró/.test(m(422, { reason: 'sin_afirmaciones' })) && /válida/.test(m(422, { reason: 'error_contrato' })) && m(422, { reason: 'tope', error: 'Pasa el tope.' }) === 'Pasa el tope.', 'mensaje: 422 sin afirmaciones, de contrato y de tope');
  ok(/tope de lecturas/.test(m(429, { reason: 'tope_generaciones' })) && m(429, { reason: 'limite', error: 'Hay demasiados pedidos.' }) === 'Hay demasiados pedidos.', 'mensaje: 429 tope de generaciones y límite');
  ok(/Lo gastado cuenta/.test(m(502, { reason: 'error_proveedor' })), 'mensaje: 502 del proveedor');
  ok(/Falta la clave/.test(m(503, { reason: 'sin_proveedor' })) && /mal configurado/.test(m(503, { reason: 'tope_mal_configurado' })) && /apagados/.test(m(503, { reason: 'agentes_apagados' })) && /no está habilitada/.test(m(503, { reason: 'lector_no_habilitado' })), 'mensaje: 503 sin proveedor, tope mal configurado, apagados y lector no habilitado');
  ok(m(503, { reason: 'otra', error: 'Algo dijo el servidor.' }) === 'Algo dijo el servidor.' && /Error interno/.test(m(500, {})), 'mensaje: 503 desconocido usa el texto del servidor; 500 genérico');
  ok(/permiso/.test(m(403, {})), 'mensaje: 403 sin permiso');
  ok(!/token|JSON|prompt/i.test([m(null), m(409, { reason: 'lectura_en_curso' }), m(502, {}), m(503, { reason: 'sin_proveedor' })].join(' ')), 'los mensajes no usan «token», «JSON» ni «prompt»');

  // Mensajes por contexto (proponer, guardar la selección, aceptar) y 408.
  ok(m(408, {}) === 'El pedido tardó demasiado en llegar. Probá de nuevo.' && F.mensajeLector(408, {}) === 'El pedido tardó demasiado en llegar. Probá de nuevo.', 'mensaje: 408 «El pedido tardó demasiado en llegar»');
  ok(m(500, {}, 'proponer') === 'Falló la lectura. Puede haber quedado registrada y contar para el tope del proyecto: mirá la lista de manuales antes de reintentar.', 'mensaje: 500 al proponer');
  ok(m(500, {}, 'seleccion') === 'Error interno.' && m(500, {}, 'aceptar') === 'Error interno.', 'mensaje: 500 al guardar o aceptar sigue genérico');
  ok(/no está habilitada/.test(m(503, { reason: 'lector_no_habilitado' }, 'seleccion')) && /Falta la clave/.test(m(503, { reason: 'sin_proveedor' }, 'seleccion')), 'guardar la selección usa el mismo mapeo: un 503 lector_no_habilitado ya no es «Error interno.»');
  ok(m(null, null, 'seleccion') === 'No hay conexión con el servidor o venció la sesión.' && m(null, null, 'aceptar') === 'No hay conexión con el servidor o venció la sesión.' && /tardó más de lo esperado/.test(m(null, null, 'proponer')), 'sin respuesta: mensaje de conexión salvo al proponer');

  // Descripción actual (reemplazo a la vista).
  const en = Date.UTC(2026, 11, 20, 15, 0, 0) / 1000, f = new Date(en * 1000), d2 = (n) => (n < 10 ? '0' : '') + n, cuando = d2(f.getDate()) + '/' + d2(f.getMonth() + 1) + '/' + f.getFullYear();
  ok(F.textoDescripcionActual(312, { tipo: 'editado', por: 'dev', en }) === 'Descripción actual: 312 caracteres · escrita a mano por dev el ' + cuando + '.', 'descripción actual: caracteres y origen escrita a mano');
  ok(F.textoDescripcionActual(300, { tipo: 'documento', codigo: 'MAN-LIMS', paginas: [8, 44], por: 'dev', en }) === 'Descripción actual: 300 caracteres · propuesta por Reedi desde MAN-LIMS (p. 8, 44) y aceptada por dev el ' + cuando + '.', 'descripción actual: origen documento');
  ok(F.textoDescripcionActual(250, null) === 'Descripción actual: 250 caracteres · sin registro de origen.' && F.textoOrigenDescripcion({ tipo: 'raro' }) === '', 'descripción actual: sin origen');

  // Costos del servidor para la selección guardada (techo) y estado de la última lectura.
  const guardada = { ids: ['S-01', 'S-02'], estimado_usd: 0.05, techo_usd: 4.9 };
  ok(F.costosDeSeleccion(guardada, new Set(['S-02', 'S-01'])).estimado_usd === 0.05 && F.costosDeSeleccion(guardada, new Set(['S-01'])) === null && F.costosDeSeleccion(guardada, new Set(['S-01', 'S-02', 'S-03'])) === null && F.costosDeSeleccion(guardada, new Set(['S-01', 'S-09'])) === null && F.costosDeSeleccion(null, new Set()) === null && eq(F.costosDeSeleccion({ ids: ['S-01'], estimado_usd: null, techo_usd: null }, new Set(['S-01'])), { estimado_usd: null, techo_usd: null }), 'costos del servidor solo si lo elegido es exactamente lo guardado');
  const cs = F.costosDeSeleccion(guardada, new Set(['S-01', 'S-02']));
  ok(F.textoCosto(60000, L, cs).startsWith('Proponer la descripción cuesta ≈ USD 0,05 ·') && F.textoCosto(60000, L, null).startsWith('Proponer la descripción cuesta ≈ USD 0,08 ·'), 'el estimado mostrado sale del servidor cuando existe; si no, el cálculo local');
  ok(F.puedeProponer(L, 1000, cs).motivo === 'El saldo del proyecto no alcanza para reservar el máximo que puede costar esta lectura (hasta USD 4,90).' && F.puedeProponer(Object.assign({}, L, { saldo_usd: 5 }), 1000, cs).ok === true, 'puedeProponer compara el saldo contra el techo del servidor');
  // Falla cerrada: si lo elegido es lo guardado y el servidor no informó un techo numérico, no se habilita.
  const motivoTecho = 'No se pudo confirmar el máximo que puede costar esta lectura. Guardá la selección de nuevo o reintentá más tarde.';
  ok(F.puedeProponer(L, 1000, null).ok === true, 'sin selección guardada que coincida vale el cálculo local');
  [['null', null], ['ausente', undefined], ['texto', '4.9'], ['NaN', NaN], ['Infinity', Infinity]].forEach(function (c) {
    const r = F.puedeProponer(L, 1000, { estimado_usd: 0.05, techo_usd: c[1] });
    ok(r.ok === false && r.motivo === motivoTecho, 'techo ' + c[0] + ' con lo elegido igual a lo guardado: no se habilita (falla cerrada)');
  });
  ok(F.puedeProponer(L, 1000, { estimado_usd: null, techo_usd: null }).ok === false, 'servidor viejo (sin estimado ni techo) con selección guardada: no se habilita');
  const g2 = { ids: ['S-01'], estimado_usd: 0.05, techo_usd: '4.9' };
  ok(F.costosDeSeleccion(g2, new Set(['S-01'])).techo_usd === null && F.puedeProponer(L, 1000, F.costosDeSeleccion(g2, new Set(['S-01']))).ok === false, 'techo_usd como texto en lo guardado cuenta como ausente');
  // Lectura apagada: ni promesa de costo ni propuesta.
  const apag = [['habilitada false', Object.assign({}, L, { habilitada: false })], ['motivo apagado', Object.assign({}, L, { motivo_no: 'apagado' })], ['motivo lector_no_habilitado', Object.assign({}, L, { motivo_no: 'lector_no_habilitado' })], ['encendido false', Object.assign({}, L, { encendido: false })]];
  apag.forEach(function (c) { ok(F.lecturaApagada(c[1]) === true && F.textoCosto(60000, c[1], null) === '' && F.puedeProponer(c[1], 1000, null).ok === false, 'lectura apagada (' + c[0] + '): sin texto de costo y sin poder proponer'); });
  ok(F.lecturaApagada(L) === false && F.lecturaApagada(Object.assign({}, L, { motivo_no: 'sin_clave' })) === false && F.lecturaApagada(null) === false, 'lectura encendida o sin clave no cuenta como apagada');
  const lista = { id: 'a'.repeat(32), estado: 'lista' }, fallida = { id: 'b'.repeat(32), estado: 'fallida' };
  ok(F.propuestaVisible({ ultima_lista: lista, ultima_propuesta: fallida }) === lista, '«Ver la última propuesta» usa ultima_lista aunque la más nueva sea fallida');
  ok(F.propuestaVisible({ ultima_lista: null, ultima_propuesta: fallida }) === null && F.propuestaVisible({ ultima_propuesta: lista }) === lista && F.propuestaVisible({ ultima_propuesta: fallida }) === null, 'sin ultima_lista: null, o la propuesta si es lista (servidor viejo)');
  ok(F.textoEstadoLectura({ ultima_propuesta: { estado: 'en_curso' } }) === 'Hay una lectura en curso de este manual.' && /no terminó/.test(F.textoEstadoLectura({ ultima_propuesta: fallida })) && F.textoEstadoLectura({ ultima_propuesta: lista }) === '' && F.textoEstadoLectura({}) === '', 'estado de la última lectura: en curso o fallida');
  ok(F.mensajePropuesta(503, { reason: 'lector_ocupado' }, 'proponer') === 'Reedi está ocupado con otras lecturas; probá de nuevo en unos minutos. No se cobró nada.' && /simultáneas está mal configurado/.test(F.mensajePropuesta(503, { reason: 'simultaneas_mal_configuradas' }, 'proponer')), 'mensajes: 503 lector_ocupado y simultaneas_mal_configuradas');
  const origPrevio = { tipo: 'editado', por: 'dev', en, previo: { tipo: 'documento', documento: 'd'.repeat(32), lectura: 'e'.repeat(32), paginas: [5] } };
  ok(F.textoOrigenDescripcion(origPrevio, [{ id: 'd'.repeat(32), codigo: 'MAN-LIMS' }]) === 'Editada a mano por dev sobre la propuesta de Reedi desde MAN-LIMS (p. 5) el ' + cuando + '.' && F.textoOrigenDescripcion(origPrevio, []) === 'Editada a mano por dev sobre la propuesta de Reedi (p. 5) el ' + cuando + '.' && F.textoOrigenDescripcion(origPrevio) === 'Editada a mano por dev sobre la propuesta de Reedi (p. 5) el ' + cuando + '.', 'origen editado con previo: código solo si se resuelve con los manuales cargados');

  // Contador de la descripción (mismas frases que el panel).
  ok(F.textoContadorDescripcion(150, 200, 8000) === 'Faltan 50 para el mínimo de 200' && F.textoContadorDescripcion(300, 200, 8000) === '300 caracteres (máximo 8000)' && F.textoContadorDescripcion(8005, 200, 8000) === 'Sobran 5: el máximo es 8000', 'contador: faltan, caracteres y sobran');
  ok(F.contarRecortado('  ab  ') === 2 && F.contarRecortado('😀') === 1, 'contar recortado: sin espacios de los extremos y por caracteres');
}

const limpios = A.archivosLimpios(['js/lector-manual.js']);
ok(limpios.length === 0, 'js/lector-manual.js sin innerHTML, estilos en línea, manejadores ni colores literales (' + limpios.join(', ') + ')');
const fuente = fs.existsSync(RUTA) ? fs.readFileSync(RUTA, 'utf8') : '';
ok(!/\bconsole\./.test(fuente) && !/localStorage|sessionStorage|indexedDB/.test(fuente), 'js/lector-manual.js sin console. ni almacenamiento del navegador');
console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTodo OK');
process.exit(fallos ? 1 : 0);
