// Defectos encontrados al revisar el informe de pruebas ejecutadas y el AEX con datos reales (js/pdf-exportacion.js,
// js/validation-suite/core/aex-custodia.js). Node puro: vm con el codigo real; datos sinteticos, sin navegador ni servidor.
// Regla de fondo: nunca se muestra un dato inventado o por defecto como si fuera real; si falta, «—» / «Sin resultado».
const fs = require('fs'), path = require('path'), vm = require('vm');
const SV = path.resolve(__dirname, '..', '..');
const sb = { console, JSON, Math, Number, String, parseInt, isFinite, Set, Map, WeakMap, Date, Array, Object, RegExp, Intl, setTimeout, clearTimeout, TextEncoder, atob, btoa };
sb.window = sb; sb.document = { createElement: () => ({}) };
vm.createContext(sb);
for (const rel of ['js/validation-suite/core/tema-documentos.js', 'js/validation-suite/core/aex-custodia.js', 'js/pdf-exportacion.js']) vm.runInContext(fs.readFileSync(path.join(SV, rel), 'utf8'), sb, { filename: rel });
const AC = sb.ValidationSuite.aexCustodia;
const f = (n) => vm.runInContext(n, sb);

let fallos = 0;
const ok = (c, m) => { console.log((c ? 'OK   ' : 'FALLA') + ' ' + m); if (!c) fallos++; };
const j = (x) => JSON.stringify(x);
const fechaAr = (iso) => new Date(iso).toLocaleDateString('es-AR', { day: '2-digit', month: '2-digit', year: 'numeric' });
const hoyAr = fechaAr(new Date());

// ---- A. fecha de finalizacion: la app escribe finalizedDate; nunca la fecha de exportar ----
{
  const ctx = { projectName: 'P', protocol: 'OQ', section: 'S', folderName: 'S', executorGlobal: 'X' };
  const vieja = '2026-03-15T15:00:00.000Z';
  const conc = (t) => j(f('buildTestConclusionPage')(t, ctx, true));
  ok(conc({ name: 'T', finalized: true, resultado: 'PASA', finalizedDate: vieja }).includes(fechaAr(vieja)), 'A: la conclusion de la prueba muestra la fecha de finalizedDate');
  ok(conc({ name: 'T', finalized: true, resultado: 'PASA', finalizationDate: vieja }).includes(fechaAr(vieja)), 'A: acepta finalizationDate de datos viejos');
  const sin = conc({ name: 'T', finalized: true, resultado: 'PASA' });
  ok(!sin.includes(hoyAr) && /Fecha de finalizaci[^"]*","—"|"—"/.test(sin) && sin.includes('"—"'), 'A: sin fecha guardada muestra «—», no la fecha de exportar (' + hoyAr + ')');
  const portada = (tests) => j(f('buildProjectCoverPage')({ systemInfo: { nombreSistema: 'S' }, tests, groups: [] }, { totalEvidences: 1, totalGroups: 1, totalTests: tests.length }, {}));
  ok(portada([{ finalized: true, finalizedDate: vieja }]).includes(fechaAr(vieja)), 'A: la portada del proyecto toma la fecha de finalizedDate');
  const pSin = portada([{ finalized: true }]);
  ok(!pSin.includes('"' + hoyAr + '"') || !/Fecha de finalizaci/.test(pSin), 'A: portada con todo finalizado pero sin fecha: no rotula la fecha de hoy como finalizacion');
}

// ---- C. sinonimos historicos del resultado (una sola normalizacion) ----
{
  const n = f('_pdfResultadoNorm');
  const casos = { 'Falla': 'NO PASA', 'FALLA': 'NO PASA', 'No cumple': 'NO PASA', 'NOK': 'NO PASA', 'FAIL': 'NO PASA', 'PASÓ': 'PASA', 'Paso': 'PASA', 'OK': 'PASA', 'Pasa': 'PASA',
    'Pasa con obs.': 'PASA CON OBSERVACIONES', 'PASA CON OBS': 'PASA CON OBSERVACIONES', 'Pasa con observaciones': 'PASA CON OBSERVACIONES', 'N/A': 'NO APLICA', 'No aplica': 'NO APLICA' };
  Object.keys(casos).forEach(k => ok(n(k) === casos[k], 'C: «' + k + '» -> ' + casos[k] + ' (da «' + n(k) + '»)'));
  ['', null, undefined, 'Pendiente', 'En curso', 'xyz', 'Pasa parcialmente'].forEach(k => ok(n(k) === '', 'C: «' + k + '» no es inequivoco: queda sin resultado'));
}

// ---- B. totales coherentes con el dictamen ----
{
  const est = f('_pdfEstadisticasPruebas');
  const e = est([{ resultado: 'PASA' }, { resultado: '' }, { resultado: 'Falla' }, { resultado: 'rarisimo' }, { resultado: 'PASA CON OBSERVACIONES' }, {}]);
  ok(e.pasa === 1 && e.noPasa === 1 && e.pasaObs === 1 && e.sinResultado === 3, 'B: las pruebas sin resultado o con un valor desconocido NO suman como aprobadas (' + j(e) + ')');
  const resumen = j(f('buildProjectExecutiveSummary')({ systemInfo: { nombreSistema: 'S' }, groups: [{ id: 'g', name: 'G' }], tests: [{ groupId: 'g', resultado: 'PASA' }, { groupId: 'g', resultado: '' }] },
    { fechaInicio: '01/01/2026', fechaFin: '02/01/2026', gampCategory: '4', criticidad: 'Alta' }, Object.assign({ totalGroups: 1, totalTests: 2, totalEvidences: 0 }, est([{ resultado: 'PASA' }, { resultado: '' }]))));
  ok(resumen.includes('"50%"') && !resumen.includes('"100%"'), 'B: una prueba sin resultado no se cuenta como conforme: conformidad 50%, no 100%');
  ok(/sin resultado/i.test(resumen), 'B: el resumen muestra la fila «Sin resultado»');
  const cel = j(f('_pdfResultadoCelda')(''));
  ok(cel.includes('Sin resultado') && !cel.includes('"PASA"'), 'B: la celda de resultado vacia dice «Sin resultado», no PASA');
  const st = f('calculateFolderStats')([{ finalized: true, evidences: [{ resultado: 'Falla' }, { resultado: 'PASA' }, { resultado: '' }, { isEmpty: true }] }]);
  ok(st.noPasa === 1 && st.pasa === 1 && st.sinResultado === 1, 'B: calculateFolderStats normaliza («Falla» cuenta como NO PASA) y separa los sin resultado');
  // paso sin resultado: no se inventa PASA
  const { casos } = f('_pdfArmarCasos')([{ id: 't_1', tcId: 'TC-OQ-001', evidences: [{ step: 1, uid: 'a', resultado: '', image: 'data:image/png;base64,AA' }] }], { idsEv: new Map(), huellas: new Map(), packageDocs: [] });
  ok(casos[0].pasos[0].resultado === '', 'B: un paso sin resultado queda sin resultado (no PASA)');
}

// ---- D. codigo de reserva unico y estable ----
{
  const ids = ['test_1767225600000_a1b2c3d4e', 'test_1767225600000_x9y8z7w6v', 'test_1767225600000_0_q1w2e3r4t'];
  const ts = ids.map(id => ({ id, groupId: 'g', evidences: [], name: id }));
  const cod = AC.codigosDeCasos(ts);
  const lista = ts.map(t => cod.get(t));
  ok(new Set(lista).size === 3 && lista.every(c => /^TEST-[A-Z0-9]{6,}/.test(c)), 'D: tres pruebas importadas juntas, sin tcId, tienen tres codigos distintos (' + lista.join(', ') + ')');
  ok(!lista.some(c => /test_17/i.test(c)), 'D: el codigo ya no es «TEST-test_17x»');
  ok(AC.codigosDeCasos(ts).get(ts[1]) === lista[1] && AC.codigosDeCasos([ts[1]]).get(ts[1]) === lista[1], 'D: el codigo es estable (no depende del resto del conjunto)');
  const num = [{ id: 1234567890123, tcId: '' }, { id: 5, tcId: '' }];
  let c2; try { c2 = AC.codigosDeCasos(num); } catch (e) { c2 = null; }
  ok(c2 && new Set(num.map(t => c2.get(t))).size === 2, 'D: ids numericos no revientan');
  const choque = [{ id: 'a_AAAAAA' , tcId: '' }, { id: 'b_xAAAAAA', tcId: '' }];
  const c3 = AC.codigosDeCasos(choque);
  ok(c3.get(choque[0]) !== c3.get(choque[1]), 'D: si dos ids terminan igual se desempata (' + c3.get(choque[0]) + ' / ' + c3.get(choque[1]) + ')');
  // el informe: dos casos sin tcId = dos casos, con EV propios y dictamen propio
  const mk = (id, res) => ({ id, groupId: 'g', name: 'P' + id, resultado: res, evidences: [{ step: 1, uid: id, resultado: 'PASA', image: 'data:image/png;base64,AA' }] });
  const t1 = mk(ids[0], 'PASA'), t2 = mk(ids[1], 'NO PASA');
  const grupos = [{ id: 'g', protocolId: 'p' }];
  const idsEv = f('_pdfIdentificadoresEv')([t1, t2], grupos);
  const { casos } = f('_pdfArmarCasos')([t1, t2], { idsEv, huellas: new Map(), packageDocs: [] });
  ok(casos[0].id !== casos[1].id && idsEv.get(t1.evidences[0]) !== idsEv.get(t2.evidences[0]), 'D: el informe da dos casos con codigos y EV distintos (' + casos[0].id + ', ' + casos[1].id + ')');
  const d = f('_pdfCalcularDictamen')(casos);
  ok(d.total === 2 && d.pasan === 1 && d.noPasan === 1 && d.clave === 'NO_CUMPLE', 'D: el dictamen cuenta los dos casos (uno pasa, uno no)');
  // y es el MISMO codigo que arma el AEX
  ok(casos[0].id === cod.get(t1) || casos[0].id === AC.codigosDeCasos([t1, t2]).get(t1), 'D: informe y AEX usan el mismo codigo de reserva');
  let rompe = false; try { f('_pdfCodigoCaso')({ id: 99 }); } catch (e) { rompe = true; }
  ok(!rompe, 'D: _pdfCodigoCaso con id numerico no revienta');
}

// ---- E. «paso N»: solo la referencia exacta ----
{
  const p = AC.pasoDeReferencia;
  ok(p('Paso 3') === 3 && p('paso3') === 3 && p('  PASO  12 ') === 12, 'E: «Paso 3», «paso3», «PASO 12» son pasos');
  ok(p('TC-OQ-001 / Paso 3', 'TC-OQ-001') === 3 && p('TC-OQ-001 · paso 4', 'TC-OQ-001') === 4 && p('TC-OQ-001 - Paso 5', 'TC-OQ-001') === 5, 'E: «TC / Paso N» con el codigo del propio caso');
  ok(p('TC-OQ-002 / Paso 3', 'TC-OQ-001') === null, 'E: el prefijo de OTRO caso no vale');
  ok(p('verificar el paso 2 del instalador') === null && p('ver paso 2') === null && p('Paso 2 del instalador') === null, 'E: texto libre con «paso N» adentro no es una referencia');
  ok(p('') === null && p(null) === null && p('Paso') === null, 'E: vacio o sin numero: null');
  const proc = [{ paso: 1, instruccion: 'uno' }, { paso: 2, instruccion: 'dos' }, { paso: 3, instruccion: 'tres' }];
  const pp = f('_pdfPasoProcedimiento');
  const test = { id: 't_1', tcId: 'TC-OQ-001', protocolGuidance: { procedimiento: proc } };
  ok(pp({ criterioRef: 'Paso 2' }, test).instruccion === 'dos', 'E: «Paso 2» trae la instruccion del paso 2');
  ok(pp({ criterioRef: 'verificar el paso 2 del instalador' }, test) === null, 'E: texto libre no trae ninguna instruccion');
  ok(pp({ criterioRef: 'Paso 7' }, test) === null, 'E: un paso que no existe NO cae al indice (no muestra la instruccion de otro paso)');
  ok(pp({ criterioRef: 'Paso 2' }, { id: 't', tcId: 'X', protocolGuidance: { procedimiento: [{ instruccion: 'a' }, { instruccion: 'b' }] } }).instruccion === 'b', 'E: sin numero de paso en el procedimiento, el paso es su posicion (igual que el AEX)');
  const r = AC.referenciaDe('verificar el paso 2 del instalador', [], true);
  ok(r.txt !== 'paso 2', 'E: el AEX no rotula «paso 2» un texto libre (' + r.txt + ')');
  ok(AC.referenciaDe('Paso 2', [], true).txt === 'paso 2', 'E: el AEX sigue rotulando «paso 2» la referencia exacta');
}

// ---- F. vinculo NCR -> caso ----
{
  const v = f('_pdfVincularNcr');
  const ncr = (refs) => [{ type: 'NCR', data: { secciones: [{ tipo: 'ncr-registro-hallazgos', hallazgos: refs.map((r, i) => ({ id: 'NC-00' + (i + 1), tcRef: r, limitacionAceptada: true, justificacionLimitacion: 'ok' })) },
    { tipo: 'ncr-plan-capa', capas: refs.map((r, i) => ({ ncId: 'NC-00' + (i + 1), estadoCapa: 'Cerrada' })) }] } }];
  const tcs = ['TC-OQ-001', 'TC-OQ-002', 'TC-OQ-003'];
  const r = v(ncr(['TC-OQ-001.', '(TC-OQ-002)', 'TC-OQ-3']), tcs);
  ok(r.porCaso['TC-OQ-001'] && r.porCaso['TC-OQ-002'] && r.porCaso['TC-OQ-003'] && r.sinVinculo === 0, 'F: «TC-OQ-001.», «(TC-OQ-002)» y «TC-OQ-3» vinculan con su caso (' + Object.keys(r.porCaso).join(',') + ')');
  const r2 = v(ncr(['TC-OQ-77', 'cualquier cosa', '']), tcs);
  ok(r2.sinVinculo === 3 && Object.keys(r2.porCaso).length === 0, 'F: lo que no coincide con ningun caso cuenta como sin vinculo (' + r2.sinVinculo + ')');
  const r3 = v(ncr(['TC-OQ-77']), tcs, { todos: ['TC-OQ-001', 'TC-OQ-77'] });
  ok(r3.sinVinculo === 0, 'F: un caso que existe pero esta fuera de este informe no es un problema de vinculo');
  const r4 = v(ncr(['TC-OQ-001']), tcs, { ambiguos: new Set(['TC-OQ-001']) });
  ok(r4.sinVinculo === 1 && !r4.porCaso['TC-OQ-001'], 'F: el mismo TC en dos protocolos del informe no se vincula (ambiguo) y se avisa');
  const r5 = v(ncr(['TC-OQ-001 TC-OQ-002']), tcs);
  ok(r5.sinVinculo === 1, 'F: citar varios casos sigue sin vincular');
  // limitacion aceptada reconocida -> el dictamen llega a «Cumple con limitaciones aceptadas»
  const { casos } = f('_pdfArmarCasos')([{ id: 't1', tcId: 'TC-OQ-001', resultado: 'NO PASA', evidences: [] }], { idsEv: new Map(), huellas: new Map(), packageDocs: ncr(['(TC-OQ-1).']) });
  ok(f('_pdfCalcularDictamen')(casos).clave === 'CUMPLE_LIMITACIONES', 'F: con la referencia escrita «(TC-OQ-1).» el dictamen llega a «Cumple con limitaciones aceptadas»');
}

// ---- G. codigo del informe de carpeta unico por carpeta ----
{
  const cod = f('_pdfCodigoCarpeta');
  const grupos = ['group_1767225600000_0_aaa', 'group_1767225600000_1_bbb', 'group_1767225600000_2_ccc', 'singuion'].map(id => ({ id, protocolId: 'p' }));
  const codigos = grupos.map(g => cod(g, { code: 'IOQ' }, grupos));
  ok(new Set(codigos).size === 4, 'G: cuatro carpetas de una misma importacion dan cuatro codigos (' + codigos.join(', ') + ')');
  ok(!codigos.some(c => /undefined/.test(c)), 'G: ninguna dice «undefined» (id sin guion bajo incluido)');
  ok(cod(grupos[1], { code: 'IOQ' }, grupos) === codigos[1], 'G: es estable');
}

// ---- H. id del hallazgo automatico unico por caso ----
{
  const ids = AC.idsHallazgosAutomaticos;
  const m = ids(['TC-OQ-AUTH', 'TC-OQ-001', 'TC-IQ-001', 'TC-OQ-002']);
  const v = Array.from(m.values());
  ok(new Set(v).size === 4 && v.every(x => /^NC-\d{3,4}$/.test(x)), 'H: cuatro casos, cuatro ids NC-### distintos y validos (' + v.join(', ') + ')');
  ok(m.get('TC-OQ-AUTH') !== 'NC-000', 'H: un codigo sin numero final ya no da NC-000');
  ok(ids(['TC-OQ-001', 'TC-OQ-002']).get('TC-OQ-002') === 'NC-002' && ids(['TC-OQ-001']).get('TC-OQ-001') === 'NC-001', 'H: el caso normal conserva los digitos finales (NC-001, NC-002)');
  ok(ids(['TC-OQ-AUTH', 'TC-OQ-001', 'TC-IQ-001']).get('TC-OQ-AUTH') === ids(['TC-IQ-001', 'TC-OQ-AUTH', 'TC-OQ-001']).get('TC-OQ-AUTH'), 'H: no depende del orden en que se entregan los codigos');
}

// ---- K. menores ----
{
  ok(f('_pdfFechaHora')('basura') === '—' && f('_pdfFechaHora')('') === '—' && f('_pdfFechaHora')(null) === '—', 'K: _pdfFechaHora no imprime «Invalid Date»: «—»');
  ok(f('_pdfNumPaso')({}) === '—' && f('_pdfNumPaso')({ step: 3 }) === '#003', 'K: _pdfNumPaso sin step da «—», no «#undefined»');
  ok(AC.tamanoLegible('') === '—' && AC.tamanoLegible(0) === '—' && AC.tamanoLegible(2048) === '2,0 KB', 'K: tamanoLegible vacio o 0 da «—»');
  const items = f('_pdfItemsContexto')({}, { ev: { step: 1, exif: { cameraMake: 'Marca', cameraModel: 'Modelo', captureDate: '2026-01-01' } }, id: 'EV-001', referencia: 'x', resultado: 'PASA', fecha: '', quien: '', observacion: '', huella: '' });
  const exif = items.find(i => i.l === 'EXIF');
  ok(exif && /Marca/.test(exif.v) && /Modelo/.test(exif.v) && /2026-01-01/.test(exif.v), 'K: el EXIF del informe lee cameraMake/cameraModel/captureDate');
  const ctl = AC.controles([], []);
  ok(ctl.every(c => c.estado !== 'Conforme'), 'K: AEX sin evidencias: ningun control dice «Conforme» por vacio (' + ctl.map(c => c.estado + '/' + c.resultado).join(', ') + ')');
  ok(ctl.some(c => c.resultado === 'no comprobable'), 'K: AEX sin evidencias: los controles dicen «no comprobable»');
  ok(AC.fechaLocal(new Date(2026, 0, 5, 23, 30)) === '2026-01-05' && /^\d{4}-\d{2}-\d{2}$/.test(AC.fechaLocal()), 'K: fechaLocal da la fecha del reloj local (a las 23:30 sigue siendo el mismo dia), para nombres de archivo');
  const dur = f('_pdfDuracionDias');
  ok(dur('x', 'y') === '—' && dur('01/01/2026', '03/01/2026') !== '—', 'K: la duracion con fechas ilegibles da «—» (no «NaN días»)');
}

// ---- L. hoja del dictamen: «CASOS EJECUTADOS» cuenta solo los que tienen resultado (4 de 5), no los 5 aplicables ----
{
  const mk = (c) => Object.assign({ pasos: [], ncrs: [], observaciones: 0, obsPasos: [], urs: [], ursTxt: [] }, c);
  const casos = [{ id: 'TC-1', resultado: 'PASA' }, { id: 'TC-2', resultado: 'PASA' }, { id: 'TC-3', resultado: 'NO PASA' }, { id: 'TC-4', resultado: 'PASA CON OBSERVACIONES' },
    { id: 'TC-5', resultado: '' }, { id: 'TC-6', resultado: 'No aplica' }].map(mk);
  let hoja = null;
  try { hoja = j(f('_pdfHojaDictamen')(casos, { hayNcr: false }, new Map(), [], 'DICTAMEN', null)); } catch (e) { console.log('  (error al armar la hoja: ' + e.message + ')'); }
  ok(!!hoja && /"4 de 5"/.test(hoja), 'L: con 5 aplicables y uno sin resultado, el recuadro dice «4 de 5» (no 5)');
  const todos = j(f('_pdfHojaDictamen')(casos.slice(0, 4), { hayNcr: false }, new Map(), [], 'DICTAMEN', null));
  ok(/"4 de 4"/.test(todos), 'L: con todos ejecutados dice «4 de 4»');
}

// ---- M. lo ESPERADO del caso: por paso solo si hay procedimiento; casos por criterios (IQ) lo muestran una vez arriba del caso ----
{
  const ev = (n, extra) => Object.assign({ step: n, uid: 'u' + n, resultado: 'PASA', description: 'Descripcion del paso ' + n, operacion: 'Operacion ' + n, image: 'data:image/png;base64,AA' }, extra || {});
  const bloque = (g, evidencias) => {
    const t = { id: 't_1', tcId: 'TC-IQ-001', name: 'Caso de prueba', resultado: 'PASA', evidences: evidencias, protocolGuidance: g };
    const { casos } = f('_pdfArmarCasos')([t], { idsEv: new Map(), huellas: new Map(), packageDocs: [] });
    return f('_pdfBloqueCaso')(casos[0], {});
  };
  const celdas = (n) => j(n);
  // 1. por criterios
  const crit = bloque({ schemaModo: 'criterios', procedimiento: [], criterios: ['Sitio accesible por HTTPS.', 'Respuesta 200.'], evidenciaEsperada: 'Captura de la pantalla principal.', criterioAceptacion: '' }, [ev(1), ev(2)]);
  const bc = crit.table.body;
  ok(crit.table.widths.length === 5 && bc.every(r => r.length === 5), 'M1: caso por criterios: tabla de 5 columnas');
  ok(!celdas(bc).includes('ESPERADO'), 'M1: sin columna ESPERADO');
  ok(bc.length === 6 && celdas(bc[2]).includes('Criterios de aceptación:') && celdas(bc[2]).includes('Sitio accesible por HTTPS.') && celdas(bc[2]).includes('Respuesta 200.') && celdas(bc[2]).includes('Evidencia esperada: ') && celdas(bc[2]).includes('Captura de la pantalla principal.'), 'M1: una fila de criterios y evidencia esperada, debajo de la linea de requisito (fila 3 de ' + bc.length + ')');
  ok(bc[2][0].colSpan === 5 && celdas(bc[1]).includes('Sin requisito vinculado'), 'M1: la fila de criterios ocupa todo el ancho (colSpan 5) y va despues de la linea de requisito');
  ok(crit.table.headerRows === 4, 'M1: la fila nueva es encabezado (headerRows 4: titulo, contexto, criterios, cabecera)');
  ok(!bc.slice(3).some(r => r.some(c => c && (c.text === '—'))), 'M1: ninguna celda de pasos con «—» de esperado');
  // 2. con procedimiento: como antes
  const proc = bloque({ schemaModo: 'procedimiento', procedimiento: [{ paso: 1, instruccion: 'Abrir el sitio', resultadoEsperado: 'Se ve la pantalla de acceso' }, { paso: 2, instruccion: 'Ingresar', resultadoEsperado: 'Se abre el panel' }], criterios: ['No debe aparecer'] }, [ev(1, { criterioRef: 'Paso 1' }), ev(2, { criterioRef: 'Paso 2' })]);
  const bp = proc.table.body;
  ok(proc.table.widths.length === 6 && bp.every(r => r.length === 6) && celdas(bp[2]).includes('ESPERADO'), 'M2: caso con procedimiento: 6 columnas con ESPERADO');
  ok(celdas(bp).includes('Se ve la pantalla de acceso') && celdas(bp).includes('Se abre el panel'), 'M2: el esperado de cada paso sale en su fila');
  ok(bp.length === 5 && proc.table.headerRows === 3 && !celdas(bp).includes('Criterios de aceptación'), 'M2: sin fila de criterios (3 filas de encabezado), igual que antes');
  // 3. sin procedimiento ni criterios
  const nada = bloque({}, [ev(1), ev(2)]);
  ok(nada.table.widths.length === 5 && !celdas(nada.table.body).includes('ESPERADO') && nada.table.body.length === 5 && nada.table.headerRows === 3 && !celdas(nada.table.body).includes('Criterios') && !celdas(nada.table.body).includes('Evidencia esperada'), 'M3: sin procedimiento ni criterios: 5 columnas, sin fila ni texto inventado');
  // 4. solo evidencia esperada / criterioAceptacion
  const soloEv = bloque({ evidenciaEsperada: 'Solo la captura' }, [ev(1)]);
  ok(celdas(soloEv.table.body[2]).includes('Evidencia esperada: ') && !celdas(soloEv.table.body[2]).includes('Criterios de aceptación'), 'M4: solo evidencia esperada: aparece sin el rotulo de criterios');
  const acept = bloque({ criterios: ['Uno'], criterioAceptacion: 'Aceptacion general' }, [ev(1)]);
  ok(celdas(acept.table.body[2]).includes('Aceptacion general') && celdas(acept.table.body[2]).includes('Uno'), 'M4: criterioAceptacion se suma a los criterios');
  // 5. sin evidencias
  const sinEv = bloque({ criterios: ['Criterio A'], evidenciaEsperada: 'Captura B' }, []);
  ok(!sinEv.table && celdas(sinEv.stack).includes('Criterio A') && celdas(sinEv.stack).includes('Captura B') && celdas(sinEv.stack).includes('no tiene evidencias'), 'M5: caso sin evidencias: tambien muestra los criterios');
  const sinEv2 = bloque({}, []);
  ok(!celdas(sinEv2.stack).includes('Criterios') && !celdas(sinEv2.stack).includes('Evidencia esperada'), 'M5: caso sin evidencias ni criterios: no agrega nada');
  // 6. texto plano
  const xss = bloque({ criterios: ['<b>negrita</b> & "comillas"'] }, [ev(1)]);
  ok(celdas(xss.table.body[2]).includes('• <b>negrita</b> & \\"comillas\\"'), 'M6: el criterio del usuario va como texto literal');
  // 7. criterios largos con muchos pasos: la estimacion no se rompe y la tabla sigue coherente
  const largo = bloque({ criterios: Array.from({ length: 12 }, (_, i) => 'Criterio largo numero ' + i + ' ' + 'texto '.repeat(40)) }, Array.from({ length: 9 }, (_, i) => ev(i + 1)));
  ok(largo.table.widths.length === 5 && largo.table.body.every(r => r.length === 5) && largo.table.body.length === 3 + 1 + 9, 'M7: criterios largos con 9 pasos: 5 columnas y filas completas (' + largo.table.body.length + ')');
}

console.log(fallos ? 'informe-datos-reales: FALLARON ' + fallos : 'informe-datos-reales: TODO OK');
process.exit(fallos ? 1 : 0);
