// RRM: un unico formato. Se dibuja con el PDF REAL (a) la plantilla vacia y (b) un RRM sintetico con el formato nuevo (subencabezados
// tematicos, columna Aplica, linea de cobertura por norma, resumen de 7 columnas, conclusion normativa) y se comprueba en el texto del
// PDF que cada seccion y la linea de cobertura aparecen, y que las secciones fuera del formato (Responsabilidades, Definiciones,
// Referencias) no se dibujan. Tambien el aviso minimo del validador (tabla-norma sin cobertura o filas sin «aplica»).
// Datos 100 % sinteticos.
const fs = require('fs');
const path = require('path');
const M = require('./_motor-pdf.cjs');
const { paginas } = require('./_pdf-texto.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const plantilla = JSON.parse(fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'fixtures', 'rrm-template-vacio.json'), 'utf8'));

const fila = (punto, requisito, aplica, estado, obs) => ({ punto, requisito, aplica, estado, urs: estado === 'N/A' ? '—' : 'URS-001', raRef: estado === 'N/A' ? '—' : 'RA-001', tcOq: estado === 'N/A' ? '—' : 'TC-OQ-001', observaciones: obs });
const norma = (titulo, grupos, cobertura) => ({
  tipo: 'tabla-norma', titulo, intro: 'Norma de referencia de prueba y su aplicabilidad al sistema sintetico.', cobertura,
  filas: grupos.reduce((a, g) => a.concat([{ subheader: g.nombre }], g.filas), [])
});

function sintetico() {
  const d = JSON.parse(JSON.stringify(plantilla));
  d.package = { code: 'SIS-X', systemName: 'Sistema Sintetico', systemVersion: '1.0', systemSubtitle: 'Prueba', client: 'Cliente de Prueba', qmsLabel: 'Sistema de Gestión de Calidad GxP', year: 2026 };
  d.document.code = 'RRM-SIS-X-001'; d.document.issueDate = '1 diciembre 2026'; d.document.processOwner = 'Responsable de Prueba'; d.document.gampCategory = 'GAMP 4';
  d.document.normativeFramework = 'ANMAT Disp. 4159/2023 Anexo 6, 21 CFR Part 11, EU GMP Annex 11, GAMP 5';
  d.document.extras = { 'Documento base (URS)': 'URS-SIS-X-001 v1.0 — 10 requerimientos', 'IRO Global (HLRA)': '12 — BAJO', 'Normas mapeadas': '4 normas', 'GAPs identificados': '0' };
  d.secciones = [
    { tipo: 'texto', titulo: 'PROPÓSITO Y ALCANCE', bloques: [{ texto: 'Texto de propósito sintético.' }, { texto: 'Texto de alcance sintético.' }] },
    { tipo: 'lista-incluido-excluido', titulo: 'ALCANCE', subIncluido: '2.1 Incluido', incluido: ['Sistema completo'], subExcluido: '2.2 Excluido', excluido: ['Infraestructura del proveedor'] },
    { tipo: 'texto', titulo: 'METODOLOGÍA DE MAPEO', bloques: [{ texto: 'Se mapea cada punto a URS, RA y TC-OQ.' }] },
    norma('ANMAT DISP. 4159/2023 ANEXO 6 — MATRIZ DE CUMPLIMIENTO', [
      { nombre: 'PARTE GENERAL — GESTIÓN DEL CICLO DE VIDA', filas: [fila('1', 'Requisito uno', 'Sí', 'CUMPLE', 'Numerales considerados: 1.1.'), fila('2', 'Requisito dos', 'Sí', 'PARCIAL', 'Control parcial.')] },
      { nombre: 'VALIDACIÓN Y CICLO DE VIDA DEL SISTEMA', filas: [fila('4a', 'Migración de datos', 'No', 'N/A', 'No aplica al sistema.')] }
    ], '3 puntos evaluados | 1 CUMPLEN | 1 PARCIAL | 0 GAP | 1 N/A (Punto 4a) | Cobertura aplicable: 50%'),
    norma('21 CFR PART 11 — MATRIZ DE CUMPLIMIENTO (REFERENCIA INTERNACIONAL)', [
      { nombre: 'SUBPART A — GENERAL', filas: [fila('§11.1', 'Alcance FDA', 'Ref.', 'N/A', 'Solo referencia.')] },
      { nombre: 'SUBPART B — ELECTRONIC RECORDS', filas: [fila('§11.10(a)', 'Validación del sistema', 'Sí', 'CUMPLE', 'Validado.')] }
    ], '2 artículos evaluados | 1 CUMPLEN | 0 PARCIAL | 0 GAP | 1 N/A (§11.1) | Cobertura aplicable: 100%'),
    { tipo: 'tabla', titulo: 'RESUMEN DE CUMPLIMIENTO POR MARCO NORMATIVO', columnas: ['Marco Normativo', 'Evaluados', 'CUMPLE', 'PARCIAL', 'GAP', 'N/A', 'Cobertura'], widths: [135, 55, 50, 50, 40, 40, 85],
      filas: [['ANMAT Disp. 4159/2023 Anexo 6', '3', '1', '1', '0', '1', '50%'], ['21 CFR Part 11', '2', '1', '0', '0', '1', '100%']] },
    { tipo: 'caja-conclusion', titulo: 'CONCLUSIÓN NORMATIVA', conclusion: 'Conclusión sintética del mapeo.', decision: 'APROBADO CON OBSERVACIONES', color: 'warning', detalles: ['Detalle uno.', 'Detalle dos.'] }
  ];
  return d;
}

(async () => {
  const m = await M.abrir();
  try {
    // (a) plantilla vacia
    const rv = await m.dibujar(plantilla);
    ok(rv.ok, 'la plantilla vacía se dibuja (' + (rv.error || 'sin error') + ')');
    if (rv.ok) {
      const t = paginas(rv.buffer).join('\n');
      for (const s of ['PROPÓSITO Y ALCANCE', 'ALCANCE', 'METODOLOGÍA DE MAPEO', 'ANMAT DISP. 4159/2023 ANEXO 6', '21 CFR PART 11', 'EU GMP ANNEX 11', 'GAMP 5 2DA ED.', 'RESUMEN DE CUMPLIMIENTO POR MARCO NORMATIVO', 'CONCLUSIÓN NORMATIVA']) {
        ok(t.toUpperCase().includes(s.toUpperCase()), 'plantilla vacía: aparece «' + s + '»');
      }
    }
    ok(!plantilla.secciones.some(s => /RESPONSABILIDADES|DEFINICIONES|REFERENCIAS/i.test(s.titulo || '')), 'la plantilla no trae Responsabilidades, Definiciones ni Referencias');
    ok(plantilla.secciones.filter(s => s.tipo === 'tabla-norma').length === 4, 'la plantilla trae una tabla-norma por norma (4)');

    // (b) RRM sintetico con el formato nuevo
    const d = sintetico();
    const r = await m.dibujar(d);
    ok(r.ok, 'el RRM sintético se dibuja (' + (r.error || 'sin error') + ')');
    if (r.ok) {
      const pags = paginas(r.buffer);
      const t = pags.join('\n').replace(/\s+/g, ' ');
      const T = t.toUpperCase();
      for (const s of ['PROPÓSITO Y ALCANCE', '2.1 Incluido', '2.2 Excluido', 'METODOLOGÍA DE MAPEO', 'ANMAT DISP. 4159/2023 ANEXO 6 — MATRIZ DE CUMPLIMIENTO', '21 CFR PART 11 — MATRIZ DE CUMPLIMIENTO',
        'PARTE GENERAL — GESTIÓN DEL CICLO DE VIDA', 'SUBPART B — ELECTRONIC RECORDS', 'RESUMEN DE CUMPLIMIENTO POR MARCO NORMATIVO', 'CONCLUSIÓN NORMATIVA']) {
        ok(T.includes(s.toUpperCase()), 'RRM sintético: aparece «' + s + '»');
      }
      ok(t.includes('Cobertura aplicable: 50%') && t.includes('Cobertura aplicable: 100%'), 'RRM sintético: aparecen las dos líneas de cobertura');
      ok(t.includes('3 puntos evaluados | 1 CUMPLEN | 1 PARCIAL | 0 GAP | 1 N/A (Punto 4a)'), 'RRM sintético: la línea de cobertura se dibuja completa');
      for (const c of ['Marco Normativo', 'Evaluados', 'CUMPLE', 'PARCIAL', 'GAP', 'N/A', 'Cobertura']) ok(t.includes(c), 'resumen: columna «' + c + '»');
      ok(/Aplic\./.test(t) && t.includes('Ref.'), 'tabla-norma: columna Aplic. y valor Ref.');
      ok(!/RESPONSABILIDADES|DEFINICIONES Y ABREVIATURAS|REFERENCIAS DOCUMENTALES/.test(T), 'RRM sintético: no dibuja Responsabilidades, Definiciones ni Referencias');
    }

    // aviso minimo del validador (el motor de PDF no lo carga: se agrega el script)
    await m.page.addScriptTag({ path: path.join(M.SV, 'js', 'validation-suite', 'core', 'document-validator.js') });
    const v = await m.page.evaluate(([bien, vacia]) => {
      const f = window.ValidationSuite.validators.RRM;
      return { existe: typeof f === 'function', bien: f(bien), vacia: f(vacia) };
    }, [d, plantilla]);
    ok(v.existe, 'existe el validador de RRM');
    ok(v.bien && v.bien.valid && v.bien.warnings.length === 0 && v.bien.errors.length === 0, 'RRM sintético completo: sin avisos ni errores');
    const sinCobertura = JSON.parse(JSON.stringify(d)); sinCobertura.secciones.find(s => s.tipo === 'tabla-norma').cobertura = '';
    sinCobertura.secciones.find(s => s.tipo === 'tabla-norma').filas.find(f => f.punto === '1').aplica = '';
    const v2 = await m.page.evaluate((x) => window.ValidationSuite.validators.RRM(x), sinCobertura);
    ok(v2.valid && v2.errors.length === 0 && v2.warnings.length === 2, 'tabla-norma sin cobertura y fila sin «aplica»: 2 avisos, ningún error (' + v2.warnings.length + ')');
  } finally { await m.cerrar(); }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
