// Prueba de las funciones puras de js/lector-manual.js (formulario, cuerpos de los pedidos, selección de secciones, textos).
const fs = require('fs'), path = require('path');
const { extraerDeArchivo } = require('./_extraer-funcion.cjs');
const A = require('./_ayuda-pantallas.cjs');
const SRV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

const RUTA = path.join(SRV, 'js', 'lector-manual.js');
const fuenteLectorManual = fs.existsSync(RUTA) ? fs.readFileSync(RUTA, 'utf8') : '';
const NOMBRES = ['validarFormulario', 'cuerpoAlta', 'cuerpoAltaFicha', 'cuerpoReduccion', 'estadoSeleccion', 'puedeSumar', 'formatoMiles', 'rangoPaginas',
  'huellaCorta', 'etiquetaApartado', 'textoMotivo', 'mensajeLector', 'cabeceraDocumento', 'largoEnCaracteres', 'claveDeCodigo', 'listaDePaginasSinTexto', 'resumenDeMotivos', 'fechaCorta', 'sinPuntoFinal', 'textoCarga'];
let F = {};
try {
  const codigo = extraerDeArchivo(RUTA, NOMBRES);
  F = new Function(codigo + '\nreturn { ' + NOMBRES.join(', ') + ' };')();
  ok(NOMBRES.every((n) => typeof F[n] === 'function'), 'se pueden extraer las funciones de js/lector-manual.js');
} catch (e) { ok(false, 'se pueden extraer las funciones de js/lector-manual.js (' + e.message + ')'); }

if (typeof F.validarFormulario === 'function') {
  const { validarFormulario, cuerpoAlta, cuerpoAltaFicha, cuerpoReduccion, estadoSeleccion, puedeSumar, formatoMiles, rangoPaginas, huellaCorta,
    etiquetaApartado, textoMotivo, mensajeLector, cabeceraDocumento, listaDePaginasSinTexto, resumenDeMotivos } = F;
  const L = { pdf_max_bytes: 50 * 1024 * 1024, codigo: '^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$', motivo_min: 10, motivo_max: 500 };
  const vOk = { archivo: { name: 'manual.pdf', size: 1000 }, codigo: 'MAN-LIMS', titulo: 'Manual de usuario', version: '4.2', motivo: 'Alta del manual del proveedor.', autorizo: true };
  const conv = { nombre: 'manual.pdf', tamano: 1000, huella: '9f3a' + '0'.repeat(58) + 'c1', numPaginas: 12, paginas: [{ n: 1, lineas: [{ t: 'x', h: 10 }] }], marcadores: [] };
  const doc = { id: 'a'.repeat(32), codigo: 'MAN-LIMS', titulo: 'Manual de usuario', version: '4.2', paginas: 12, huella_archivo: conv.huella };
  const err = (v) => validarFormulario(v, L).errores;

  ok(validarFormulario(vOk, L).ok === true && eq(validarFormulario(vOk, L).errores, {}), 'formulario válido');
  ok(err({ ...vOk, codigo: 'AB' }).codigo && !validarFormulario({ ...vOk, codigo: 'AB' }, L).ok, 'código corto');
  ok(err({ ...vOk, codigo: 'ab cd' }).codigo && err({ ...vOk, codigo: '-abc' }).codigo, 'código con espacio o que empieza con guion');
  ok(!err({ ...vOk, codigo: '  MAN-1  ' }).codigo, 'el código se recorta antes de validar');
  ok(err({ ...vOk, autorizo: false }).autorizo && err({ ...vOk, autorizo: 'true' }).autorizo, 'sin casilla (o con algo que no es true) no avanza');
  ok(err({ ...vOk, motivo: 'x'.repeat(9) }).motivo && err({ ...vOk, motivo: '   x   ' }).motivo, 'motivo 10..500 tras recortar');
  ok(!err({ ...vOk, motivo: 'x'.repeat(10) }).motivo && !err({ ...vOk, motivo: 'x'.repeat(500) }).motivo && err({ ...vOk, motivo: 'x'.repeat(501) }).motivo, 'bordes del motivo: 10 y 500');
  ok(err({ ...vOk, titulo: '   ' }).titulo && !err({ ...vOk, titulo: 't'.repeat(200) }).titulo && err({ ...vOk, titulo: 't'.repeat(201) }).titulo, 'título 1..200');
  ok(!err({ ...vOk, version: '' }).version && !err({ ...vOk, version: 'v'.repeat(40) }).version && err({ ...vOk, version: 'v'.repeat(41) }).version, 'versión opcional, hasta 40');
  ok(err({ ...vOk, archivo: null }).archivo, 'sin archivo');
  ok(err({ ...vOk, archivo: { name: 'm.txt', size: 50 } }).archivo && err({ ...vOk, archivo: { name: 'M.PDF', size: 50 } }).archivo === undefined, 'solo .pdf (sin importar mayúsculas)');
  ok(err({ ...vOk, archivo: { name: 'm.pdf', size: 50 * 1024 * 1024 + 1 } }).archivo && !err({ ...vOk, archivo: { name: 'm.pdf', size: 50 * 1024 * 1024 } }).archivo, 'más de 50 MB');
  ok(err({ ...vOk, archivo: { name: 'a'.repeat(201) + '.pdf', size: 50 } }).archivo, 'nombre de archivo de más de 200 caracteres');
  ok(validarFormulario(vOk, null).ok === true, 'sin límites del servidor usa los valores por defecto');

  ok(eq(Object.keys(cuerpoAlta(vOk, conv)).sort(), ['autorizo', 'codigo', 'huella_archivo', 'nombre_archivo', 'paginas', 'tamano_bytes', 'titulo', 'version']), 'cuerpo de alta exacto');
  const ca = cuerpoAlta({ ...vOk, codigo: '  MAN-LIMS ', titulo: ' Manual ' }, conv);
  ok(ca.autorizo === true && ca.codigo === 'MAN-LIMS' && ca.titulo === 'Manual' && ca.paginas === 12 && ca.tamano_bytes === 1000 && ca.huella_archivo === conv.huella && ca.nombre_archivo === 'manual.pdf', 'valores del cuerpo de alta');
  ok(!JSON.stringify(ca).includes('"lineas"'), 'el alta no lleva texto del manual');

  const cf = cuerpoAltaFicha({ rev: 3, ficha: { listas: { documentos_cliente: [{ id: 'r0000000a', datos: { codigo: 'URS-CLI' }, origen: { tipo: 'editado' } }] } } }, doc, 'Alta del manual del proveedor.');
  ok(cf.base_rev === 3 && cf.motivo === 'Alta del manual del proveedor.' && cf.cambios.listas.documentos_cliente.length === 2, 'agrega una fila nueva al final');
  ok(cf.cambios.listas.documentos_cliente[1].id === null && eq(cf.cambios.listas.documentos_cliente[1].datos, { codigo: 'MAN-LIMS', titulo: 'Manual de usuario', version: '4.2' }), 'la fila nueva lleva id null y código, título y versión');
  ok(eq(cf.cambios.listas.documentos_cliente[0], { id: 'r0000000a', datos: { codigo: 'URS-CLI' } }), 'las filas actuales vuelven solo con id y datos');
  ok(!JSON.stringify(cf).includes('origen'), 'nunca manda origen');
  ok(eq(Object.keys(cf).sort(), ['base_rev', 'cambios', 'motivo']), 'cuerpo de la ficha con las tres claves');
  ok(cuerpoAltaFicha({ rev: 1, ficha: { listas: { documentos_cliente: [{ id: 'r0000000a', datos: { codigo: 'man-lims' } }] } } }, doc, 'm'.repeat(10)) === null, 'código ya en la lista (sin importar mayúsculas)');
  const vacia = cuerpoAltaFicha({ rev: 0, ficha: { listas: {} } }, doc, 'm'.repeat(10));
  ok(vacia.base_rev === 0 && vacia.cambios.listas.documentos_cliente.length === 1, 'ficha sin guardar (rev 0, sin lista)');
  ok(eq(cuerpoReduccion(conv), { paginas: conv.paginas, marcadores: conv.marcadores }), 'cuerpo de la reducción: páginas y marcadores');

  const secs = [{ id: 's001', caracteres: 4000 }, { id: 's002', caracteres: 5100 }, { id: 's003', caracteres: 3000 }];
  ok(eq(estadoSeleccion(secs, new Set(['s001', 's002']), 60000), { n: 2, total: 3, caracteres: 9100, excede: false }), 'contador');
  ok(estadoSeleccion(secs, new Set(['s001', 's002', 'zzz']), 9000).excede === true && estadoSeleccion(secs, new Set(), 9000).n === 0, 'excede el tope; los ids ajenos no cuentan');
  const grande = { id: 's004', caracteres: 59000 };
  ok(puedeSumar(grande, secs.concat([grande]), new Set(['s001']), 60000) === false, 'no se puede pasar el tope');
  ok(puedeSumar(secs[2], secs, new Set(['s001']), 60000) === true && puedeSumar({ id: 's004', caracteres: 56000 }, secs, new Set(['s001']), 60000) === true, 'se puede sumar mientras no pase (el tope exacto vale)');
  ok(puedeSumar(secs[0], secs, new Set(['s001']), 10) === true, 'una sección ya elegida siempre se puede mantener');

  ok(formatoMiles(52400) === '52.400' && formatoMiles(60000) === '60.000' && formatoMiles(999) === '999' && formatoMiles(1234567) === '1.234.567' && formatoMiles(0) === '0', 'formatoMiles');
  ok(rangoPaginas(8, 11) === 'p. 8-11' && rangoPaginas(8, 8) === 'p. 8', 'rangoPaginas');
  ok(huellaCorta('9f3a' + '0'.repeat(58) + 'c1') === '9f3a…c1' && huellaCorta(null) === '', 'huella corta');
  ok(textoMotivo('indice_o_legal') === 'índice o legal' && textoMotivo('sin_palabras') === 'sin palabras de la ficha' && textoMotivo('casi_vacia') === 'casi vacía' && textoMotivo('tope') === 'tope de tamaño', 'textos de motivo');
  ok(['que_hace|qué hace', 'como|cómo', 'donde|dónde', 'quien|quién', 'conexiones|con qué se conecta', 'pruebas|cómo se prueba', 'version|versión', 'ia|inteligencia artificial', 'gestion|auditoría, firma, respaldo y soporte']
    .every((p) => etiquetaApartado(p.split('|')[0]) === p.split('|')[1]), 'etiquetas de apartado');
  ok(etiquetaApartado('inventado') === '' && etiquetaApartado(null) === '', 'apartado desconocido: sin etiqueta');
  ok(resumenDeMotivos({ sin_palabras: 3, indice_o_legal: 2, casi_vacia: 0, tope: 0 }) === 'motivo: sin palabras de la ficha 3 · índice o legal 2'
    && resumenDeMotivos({ sin_palabras: 0, indice_o_legal: 0, casi_vacia: 0, tope: 0 }) === '' && resumenDeMotivos({ sin_palabras: 1, indice_o_legal: 1, casi_vacia: 1, tope: 1 }) === 'motivo: sin palabras de la ficha 1 · índice o legal 1 · casi vacía 1 · tope de tamaño 1', 'resumen de motivos: oculta los ceros');
  ok(listaDePaginasSinTexto([3, 7]) === 'Páginas sin texto: 3, 7.' && listaDePaginasSinTexto([]) === '' && listaDePaginasSinTexto(null) === '', 'páginas sin texto');
  const muchas = listaDePaginasSinTexto(Array.from({ length: 40 }, (_, i) => i + 1));
  ok(muchas.startsWith('Páginas sin texto: 1, 2, 3') && muchas.includes('y 20 más') && !muchas.includes('25,'), 'páginas sin texto: muestra hasta 20 y cuenta el resto');

  ok(mensajeLector(409, { reason: 'codigo_repetido', error: 'Ya hay un documento con ese código en este proyecto.' }) === 'Ya hay un documento con ese código en este proyecto.', 'mensaje del servidor');
  ok(mensajeLector(null, null) === 'No hay conexión con el servidor o venció la sesión.', 'sin respuesta');
  ok(mensajeLector(400, { error: 'Falta el título.' }) === 'Falta el título.' && mensajeLector(422, { error: 'e422' }) === 'e422' && mensajeLector(413, { error: 'e413' }) === 'e413', '400, 422 y 413 muestran el texto del servidor');
  ok(mensajeLector(429, { reason: 'ocupado', error: 'Hay otras reducciones en curso. Probá en unos segundos.' }) === 'Hay otras reducciones en curso. Probá en unos segundos.', '429 ocupado');
  ok(/demasiados pedidos|Esperá/.test(mensajeLector(429, {})), '429 sin cuerpo tiene mensaje propio');
  ok(mensajeLector(404, { reason: 'documento_no_encontrado', error: 'Documento no encontrado' }) === 'Documento no encontrado' && mensajeLector(500, { error: 'texto interno' }) === 'Error interno.' && mensajeLector(409, {}) !== '', '404, 500 y 409 sin texto');
  ok(mensajeLector(403, {}) === 'No tenés permiso para hacer esto en este proyecto.', '403 con mensaje propio');
  ok(cabeceraDocumento(doc) === 'MAN-LIMS v4.2 · 12 páginas · huella 9f3a…c1' && cabeceraDocumento({ ...doc, version: '', paginas: 1 }) === 'MAN-LIMS · 1 página · huella 9f3a…c1', 'cabecera del documento');
  ok(F.textoCarga({ autorizado_por: 'u1', autorizado_en: 1790000000 }, { u1: 'Ana Prueba' }).startsWith('cargado por Ana Prueba el ') && F.textoCarga({ autorizado_por: 'u1' }, {}) === 'cargado por u1', 'textoCarga usa el nombre para mostrar y cae al usuario');
  ok(F.claveDeCodigo(' Man-Lims ') === F.claveDeCodigo('MAN-lims'), 'clave de código sin mayúsculas ni espacios');
  ok(F.sinPuntoFinal('Falló. ') === 'Falló' && F.sinPuntoFinal('Sin punto') === 'Sin punto' && F.sinPuntoFinal('a... ') === 'a', 'sinPuntoFinal');
  ok(F.fechaCorta(0) === '' && /^\d{2}\/\d{2}\/\d{4} \d{2}:\d{2}$/.test(F.fechaCorta(1790000000)), 'fecha corta de segundos epoch');
}

// avisarFichaCambiada: único canal hacia la ficha del marco nuevo. Se ejecuta con un window y un location falsos.
{
  let avisar = null;
  try {
    const cod = extraerDeArchivo(RUTA, ['avisarFichaCambiada']);
    avisar = new Function('window', 'location', cod + '\nreturn avisarFichaCambiada;');
    avisar({}, {});
    ok(cod.length > 0, 'se puede extraer avisarFichaCambiada de js/lector-manual.js');
  } catch (e) { avisar = null; ok(false, 'se puede extraer avisarFichaCambiada (' + e.message + ')'); }
  if (avisar) {
    const llamadas = [];
    const padre = { postMessage: (m, o) => llamadas.push([m, o]) };
    const dentro = { parent: padre };
    avisar(dentro, { origin: 'http://127.0.0.1:5555' })('P1');
    ok(llamadas.length === 1 && eq(llamadas[0][0], { sv: 'ficha-cambio', projectId: 'P1' }) && llamadas[0][1] === 'http://127.0.0.1:5555', 'con marco padre: postMessage con { sv, projectId } y el origen propio');
    ok(llamadas[0][1] !== '*' && eq(Object.keys(llamadas[0][0]).sort(), ['projectId', 'sv']), 'el destino nunca es * y el mensaje no lleva datos de la ficha');
    avisar(dentro, { origin: 'http://127.0.0.1:5555' })(77);
    ok(llamadas.length === 2 && llamadas[1][0].projectId === '77', 'el id del proyecto viaja como cadena');
    const solo = { postMessage: () => llamadas.push(['solo']) };
    solo.parent = solo;
    avisar(solo, { origin: 'http://127.0.0.1:5555' })('P1');
    ok(llamadas.length === 2, 'sin marco padre (parent === window) no llama a postMessage');
    const roto = { parent: { postMessage: () => { throw new Error('x'); } } };
    let lanzo = false;
    try { avisar(roto, { origin: 'http://127.0.0.1:5555' })('P1'); } catch (_) { lanzo = true; }
    ok(!lanzo, 'si postMessage falla, el aviso no rompe el alta');
  }
}

ok(fs.existsSync(RUTA) && A.archivosLimpios(['js/lector-manual.js', 'js/agents-panel.js']).length === 0, 'archivos limpios (sin innerHTML, estilos en línea, manejadores ni colores literales)');
ok(fuenteLectorManual.length > 0 && !/console\.|localStorage|sessionStorage|indexedDB/.test(fuenteLectorManual), 'sin consola ni almacenamiento del navegador');
ok(fuenteLectorManual.length > 0 && !/\beval\s*\(|new Function|document\.write|\.href\s*=|location\.(?!origin\b)/.test(fuenteLectorManual), 'sin eval, new Function ni navegación armada');
console.log(fallos ? 'FALLARON ' + fallos : 'TODO OK');
process.exit(fallos ? 1 : 0);
