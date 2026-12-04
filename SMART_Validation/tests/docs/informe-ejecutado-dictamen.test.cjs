// Dictamen del informe de pruebas ejecutadas (js/pdf-exportacion.js): la regla de los cuatro resultados, el vinculo con las NCR
// y los ayudantes puros. Node puro: vm con el tema y el informe reales; sin navegador, sin servidor, sin puertos.
const fs = require('fs'), path = require('path'), vm = require('vm');
const SV = path.resolve(__dirname, '..', '..');

const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, Date, Array, Object, RegExp, Intl, setTimeout, clearTimeout, TextEncoder, atob, btoa };
sb.window = sb; sb.document = { createElement: () => ({}) };
vm.createContext(sb);
for (const rel of ['js/validation-suite/core/tema-documentos.js', 'js/pdf-exportacion.js']) vm.runInContext(fs.readFileSync(path.join(SV, rel), 'utf8'), sb, { filename: rel });
const f = (nombre) => vm.runInContext(nombre, sb);
const dictamen = f('_pdfCalcularDictamen'), vincular = f('_pdfVincularNcr'), rangos = f('_pdfRangosPasos'), norm = f('_pdfResultadoNorm');

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const caso = (id, resultado, extra) => Object.assign({ id, resultado, observaciones: 0, ncrs: [] }, extra || {});
const ncrCerrada = (id, justificada) => ({ id, cerrada: true, justificada: !!justificada });

// ---- los cuatro resultados ----
ok(dictamen([caso('A', 'PASA'), caso('B', 'PASA')]).clave === 'CUMPLE', 'todos pasan, sin observaciones: Cumple');
ok(dictamen([caso('A', 'PASA'), caso('B', 'PASA CON OBSERVACIONES')]).clave === 'CUMPLE_OBSERVACIONES', 'un caso pasa con observaciones: Cumple con observaciones');
ok(dictamen([caso('A', 'PASA', { observaciones: 2 })]).clave === 'CUMPLE_OBSERVACIONES', 'un caso pasa pero sus pasos tienen observaciones: Cumple con observaciones');
ok(dictamen([caso('A', 'PASA'), caso('B', 'NO PASA')]).clave === 'NO_CUMPLE', 'un caso no pasa y no tiene NCR: No cumple');
ok(dictamen([caso('A', 'PASA'), caso('B', 'NO PASA', { ncrs: [ncrCerrada('NC-001', true)] })]).clave === 'CUMPLE_LIMITACIONES', 'el no pasa tiene una NCR cerrada que acepta la limitacion: Cumple con limitaciones aceptadas');
ok(dictamen([caso('B', 'NO PASA', { ncrs: [ncrCerrada('NC-001', true)] }), caso('C', 'PASA CON OBSERVACIONES')]).clave === 'CUMPLE_LIMITACIONES', 'limitaciones aceptadas gana sobre observaciones');
ok(dictamen([caso('B', 'NO PASA', { ncrs: [ncrCerrada('NC-001', true)] }), caso('C', 'NO PASA')]).clave === 'NO_CUMPLE', 'un no pasa justificado y otro sin justificar: No cumple');
const d1 = dictamen([caso('B', 'NO PASA', { ncrs: [ncrCerrada('NC-001', true)] }), caso('C', 'NO PASA')]);
ok(d1.noPasaJustificados.join() === 'B' && d1.noPasaSinJustificar.join() === 'C', 'separa los no pasa justificados de los que no');

// ---- casos borde de la justificacion ----
ok(dictamen([caso('B', 'NO PASA', { ncrs: [{ id: 'NC-001', cerrada: false, justificada: true }] })]).clave === 'NO_CUMPLE', 'NCR abierta: no justifica aunque declare la limitacion');
ok(dictamen([caso('B', 'NO PASA', { ncrs: [ncrCerrada('NC-001', false)] })]).clave === 'NO_CUMPLE', 'NCR cerrada sin limitacion aceptada: no justifica (cerrar no alcanza)');
ok(dictamen([caso('B', 'NO PASA', { ncrs: [ncrCerrada('NC-001', true), { id: 'NC-002', cerrada: false, justificada: false }] })]).clave === 'NO_CUMPLE', 'una NCR justifica pero otra del mismo caso sigue abierta: No cumple');
ok(dictamen([caso('B', 'NO PASA', { ncrs: [ncrCerrada('NC-001', false), ncrCerrada('NC-002', true)] })]).clave === 'CUMPLE_LIMITACIONES', 'dos NCR cerradas y una acepta la limitacion: justificado');
// ---- otros casos borde ----
ok(dictamen([]).clave === null && dictamen([]).aplicables === 0, 'sin casos: no hay dictamen');
ok(dictamen(null).clave === null, 'sin lista de casos (null): no hay dictamen, no falla');
const soloNa = dictamen([caso('A', 'NO APLICA'), caso('B', 'NO APLICA')]);
ok(soloNa.clave === null && soloNa.noAplica === 2, 'todos "no aplica": no hay dictamen');
ok(dictamen([caso('A', 'NO APLICA'), caso('B', 'PASA')]).clave === 'CUMPLE', 'un "no aplica" no cuenta en contra');
const sinRes = dictamen([caso('A', 'PASA'), caso('B', '')]);
ok(sinRes.clave === 'NO_CUMPLE' && sinRes.sinResultado.join() === 'B', 'un caso sin resultado no se da por bueno: No cumple');
ok(dictamen([caso('A', 'cualquier cosa')]).clave === 'NO_CUMPLE', 'un resultado desconocido no se da por bueno');
ok(dictamen([caso('A', 'pasa'), caso('B', ' Ok ')]).clave === 'CUMPLE', 'mayusculas y espacios no cambian el resultado; "OK" es PASA');
ok(dictamen([caso('A', 'PASA', { ncrs: [{ id: 'NC-9', cerrada: false, justificada: false }] })]).desviosAbiertos === 1, 'cuenta los desvios abiertos aunque el caso pase');
ok(dictamen([caso('A', 'PASA'), caso('B', 'NO PASA')]).etiqueta === 'No cumple', 'la etiqueta es la del owner: "No cumple"');
const cuentas = dictamen([caso('A', 'PASA'), caso('B', 'PASA CON OBSERVACIONES'), caso('C', 'NO PASA'), caso('D', 'NO APLICA')]);
ok(cuentas.aplicables === 3 && cuentas.pasan === 2 && cuentas.conObservaciones === 1 && cuentas.noPasan === 1 && cuentas.noAplica === 1, 'conteos: aplicables, pasan, con observaciones, no pasan, no aplica');

// ---- normalizacion del resultado ----
ok(norm('PASA') === 'PASA' && norm('NOK') === 'NO PASA' && norm('N/A') === 'NO APLICA' && norm('obs') === 'PASA CON OBSERVACIONES' && norm(undefined) === '', 'normaliza los resultados conocidos y deja vacio el desconocido');

// ---- vinculo con las NCR ----
const ncrDoc = (hallazgos, capas) => ({ type: 'NCR', code: 'NCR-1', data: { secciones: [
  { tipo: 'ncr-registro-hallazgos', hallazgos }, { tipo: 'ncr-plan-capa', capas: capas || [] }] } });
const hz = (id, tcRef, extra) => Object.assign({ id, tipo: 'NC', criticidad: 'Mayor', tcRef, descripcion: 'Hallazgo ' + id }, extra || {});
let v = vincular([], ['TC-OQ-004']);
ok(v.hayNcr === false && Object.keys(v.porCaso).length === 0, 'sin documento NCR: hayNcr es falso (los desvios no se pueden determinar)');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004')], [{ ncId: 'NC-001', estadoCapa: 'CERRADA' }])], ['TC-OQ-004', 'TC-OQ-005']);
ok(v.hayNcr && v.porCaso['TC-OQ-004'].length === 1 && v.porCaso['TC-OQ-004'][0].cerrada === true, 'TC Ref con un caso conocido: se vincula; CAPA CERRADA: cerrada');
ok(v.porCaso['TC-OQ-004'][0].justificada === false, 'sin el campo limitacionAceptada nunca se da por justificada');
const LIM = { limitacionAceptada: true, justificacionLimitacion: 'El proveedor confirma que no se corrige en esta version.', controlCompensatorio: 'Revision manual del logo en cada reporte.' };
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004', LIM)], [{ ncId: 'NC-001', estadoCapa: 'Verificada' }])], ['TC-OQ-004']);
ok(v.porCaso['TC-OQ-004'][0].cerrada && v.porCaso['TC-OQ-004'][0].justificada, 'limitacionAceptada con justificacion + CAPA verificada: cerrada y justificada');
ok(v.porCaso['TC-OQ-004'][0].justificacion === LIM.justificacionLimitacion && v.porCaso['TC-OQ-004'][0].control === LIM.controlCompensatorio, 'la justificacion y el control compensatorio llegan al informe');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004', { limitacionAceptada: true })], [{ ncId: 'NC-001', estadoCapa: 'CERRADA' }])], ['TC-OQ-004']);
ok(v.porCaso['TC-OQ-004'][0].cerrada && !v.porCaso['TC-OQ-004'][0].justificada, 'limitacionAceptada SIN justificacion: no justifica');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004', { limitacionAceptada: true, justificacionLimitacion: '   ' })], [{ ncId: 'NC-001', estadoCapa: 'CERRADA' }])], ['TC-OQ-004']);
ok(!v.porCaso['TC-OQ-004'][0].justificada, 'justificacion solo con espacios: no justifica');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004', { limitacionAceptada: 'true', justificacionLimitacion: 'x' })], [{ ncId: 'NC-001', estadoCapa: 'CERRADA' }])], ['TC-OQ-004']);
ok(!v.porCaso['TC-OQ-004'][0].justificada, 'limitacionAceptada que no es booleano verdadero (texto): no justifica');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004', { limitacionAceptada: false, justificacionLimitacion: 'texto' })], [{ ncId: 'NC-001', estadoCapa: 'CERRADA' }])], ['TC-OQ-004']);
ok(!v.porCaso['TC-OQ-004'][0].justificada, 'justificacion con la casilla en "no": no justifica');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004', LIM)], [{ ncId: 'NC-001', estadoCapa: 'EN CURSO' }])], ['TC-OQ-004']);
ok(!v.porCaso['TC-OQ-004'][0].cerrada && v.porCaso['TC-OQ-004'][0].justificada, 'CAPA en curso: abierta, aunque declare la limitacion (el dictamen exige ademas que este cerrada)');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004')], [{ ncId: 'NC-001', estadoCapa: 'CERRADA', limitacionAceptada: true, justificacionLimitacion: 'x' }])], ['TC-OQ-004']);
ok(!v.porCaso['TC-OQ-004'][0].justificada, 'la casilla vive en el hallazgo: lo que diga la CAPA ya no cuenta');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004')], [])], ['TC-OQ-004']);
ok(v.porCaso['TC-OQ-004'][0].cerrada === false, 'hallazgo sin CAPA: abierto');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004')], [{ ncId: 'NC-001', estadoCapa: 'CERRADA' }, { ncId: 'NC-001', estadoCapa: 'EN CURSO' }])], ['TC-OQ-004']);
ok(v.porCaso['TC-OQ-004'][0].cerrada === false, 'una de dos CAPA sigue en curso: abierto');
v = vincular([ncrDoc([hz('NC-001', 'TC-OQ-004, TC-OQ-005'), hz('NC-002', ''), hz('NC-003', '—')], [])], ['TC-OQ-004', 'TC-OQ-005']);
ok(Object.keys(v.porCaso).length === 0 && v.sinVinculo === 3, 'TC Ref vacio o con varios casos: no se inventa el vinculo (3 sin vincular)');
v = vincular([ncrDoc([hz('NC-001', 'TC-IQ-001')], [])], ['TC-OQ-004'], { todos: ['TC-IQ-001', 'TC-OQ-004'] });
ok(Object.keys(v.porCaso).length === 0 && v.sinVinculo === 0, 'un hallazgo de un caso real del proyecto que no esta en este informe no es un problema de vinculo');
v = vincular([ncrDoc([hz('NC-001', 'TC-IQ-001')], [])], ['TC-OQ-004']);
ok(v.sinVinculo === 1, 'un hallazgo que no coincide con ningun caso conocido cuenta como sin vinculo');
v = vincular([ncrDoc([hz('NC-001', 'tc-oq-004')], [])], ['TC-OQ-004']);
ok(!!v.porCaso['TC-OQ-004'], 'el vinculo no distingue mayusculas');
v = vincular([{ type: 'URS', data: { secciones: [] } }, null, ncrDoc([null, hz('NC-1', 'TC-OQ-004')])], ['TC-OQ-004']);
ok(v.hayNcr && v.porCaso['TC-OQ-004'].length === 1, 'documentos o hallazgos nulos en el paquete no rompen');

// ---- rangos de pasos ----
ok(rangos([1, 2, 3, 5]) === '#001–#003, #005' && rangos([7]) === '#007' && rangos([]) === '' && rangos([3, 1, 2, 2]) === '#001–#003', 'compacta los pasos consecutivos');

process.exit(fallos ? (console.log('informe-ejecutado-dictamen: FALLARON ' + fallos), 1) : (console.log('informe-ejecutado-dictamen: TODO OK'), 0));
