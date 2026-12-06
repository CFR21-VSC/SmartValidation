// Franjas que no quedan huerfanas, con el PDF REAL y datos 100 % sinteticos. Se barre el largo del relleno que precede al caso
// (para que caiga justo al pie de una pagina) y en el texto del PDF se comprueba:
//   1. RRM, tabla-norma: la franja de un grupo (subencabezado de ancho completo) esta en la misma pagina que la primera fila de su
//      grupo (nunca es la ultima fila de una pagina con sus puntos en la siguiente);
//   2. RRM, tarjeta-gap-rrm alta (no entra en una pagina): la franja «REQUIERE FIRMA FORMAL» esta entera y en la misma pagina que
//      la ultima fila de la tarjeta, y el encabezado de la tarjeta en la misma pagina que su primera fila;
//   3. la matriz sigue siendo una sola tabla: un solo encabezado de columnas por pagina y anchos iguales en las filas franja+primera fila.
const fs = require('fs');
const path = require('path');
const M = require('./_motor-pdf.cjs');
const { paginas } = require('./_pdf-texto.cjs');

let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

const plantilla = JSON.parse(fs.readFileSync(path.join(M.SV, 'js', 'validation-suite', 'fixtures', 'rrm-template-vacio.json'), 'utf8'));

function base() {
  const d = JSON.parse(JSON.stringify(plantilla));
  d.package = { code: 'SIS-X', systemName: 'Sistema Sintetico', systemVersion: '1.0', systemSubtitle: 'Prueba', client: 'Cliente de Prueba', qmsLabel: 'Sistema de Gestión de Calidad GxP', year: 2026 };
  d.document.code = 'RRM-SIS-X-001'; d.document.issueDate = '1 diciembre 2026'; d.document.processOwner = 'Responsable de Prueba'; d.document.gampCategory = 'GAMP 4';
  d.document.normativeFramework = 'ANMAT Disp. 4159/2023 Anexo 6';
  d.document.extras = { 'Documento base (URS)': 'URS-SIS-X-001 v1.0', 'IRO Global (HLRA)': '12 — BAJO', 'Normas mapeadas': '1 norma', 'GAPs identificados': '1' };
  return d;
}
const relleno = (k) => ({ tipo: 'texto', titulo: 'RELLENO', bloques: Array.from({ length: k }, (_, i) => ({ texto: 'Parrafo de relleno numero ' + i + '.' })) });
const fila = (punto, marca) => ({ punto, requisito: 'Requisito de prueba ' + marca + ' con un texto de unos cuantos renglones para que la fila tenga altura propia', aplica: 'Sí', estado: 'CUMPLE', urs: 'URS-001', raRef: 'RA-001', tcOq: 'TC-OQ-001', observaciones: 'Observacion ' + marca });

function docNorma(k) {
  const d = base();
  const filas = [];
  for (let g = 0; g < 6; g++) {
    filas.push({ subheader: 'FRANJA' + g + ' grupo tematico de prueba' });
    for (let r = 0; r < 3; r++) filas.push(fila(String(g) + '.' + r, 'PTO' + g + 'X' + r + 'FIN'));
  }
  d.secciones = [relleno(k), { tipo: 'tabla-norma', titulo: 'NORMA DE PRUEBA — MATRIZ', intro: 'Intro de prueba.', cobertura: '18 puntos | 18 CUMPLEN', filas }];
  return d;
}

function docTarjeta(k) {
  const d = base();
  d.secciones = [relleno(k), {
    tipo: 'tarjeta-gap-rrm', id: 'GAP-9', severidad: 'GAP Mayor', titulo: 'TARJETAALTA',
    norma: 'NORMAINI norma de prueba', requisito: 'Requisito de prueba. ' + 'Texto del requisito. '.repeat(20), impacto: 'ALTO — impacto de prueba. ' + 'Texto del impacto. '.repeat(20),
    descripcion: 'Descripcion de prueba. ' + 'Texto de la descripcion. '.repeat(30), ursAfectados: 'URS-001',
    controlesCompensatorios: Array.from({ length: 8 }, (_, i) => 'Control compensatorio ' + i + '. ' + 'Texto del control. '.repeat(14)),
    accion: 'ACCIONFIN accion requerida de prueba.', requiereFirma: true
  }];
  return d;
}

// tabla generica (la del URS: columnas + subencabezados de grupo con filas de 2-3 renglones)
function docTablaGrupos(k) {
  const d = base();
  const filas = [];
  for (let g = 0; g < 7; g++) {
    filas.push({ subheader: 'GRP' + g + ' Grupo de requisitos de prueba' });
    for (let r = 0; r < 2; r++) filas.push(['URS-' + g + r, 'Fuente de prueba', 'El sistema debera cumplir el requisito de prueba numero ' + g + r + ' con un texto de varios renglones para que la fila tenga altura propia FIN' + g + 'X' + r, 'M', 'ALTO']);
  }
  d.secciones = [relleno(k), { tipo: 'tabla', titulo: 'REQUISITOS DE PRUEBA', columnas: ['URS-ID', 'Fuente', 'El sistema DEBERÁ...', 'Tipo', 'Criticidad'], widths: [45, 80, 250, 35, 50], filas }];
  return d;
}

const pag = (pags, re) => pags.findIndex(p => re.test(p));

(async () => {
  const m = await M.abrir();
  try {
    // 1: franja de grupo con su primera fila
    {
      const mal = [];
      let paginasMax = 0;
      for (let k = 0; k <= 70; k += 2) {
        const r = await m.dibujar(docNorma(k));
        if (!r.ok) throw new Error('no dibuja la norma con relleno ' + k + ': ' + r.error);
        const pags = paginas(r.buffer); paginasMax = Math.max(paginasMax, pags.length);
        for (let g = 0; g < 6; g++) {
          const a = pag(pags, new RegExp('FRANJA' + g + ' ')), b = pag(pags, new RegExp('PTO' + g + 'X0FIN'));
          if (a < 0 || b < 0 || a !== b) mal.push(k + ':' + g);
        }
      }
      ok(mal.length === 0, 'tabla-norma: la franja de cada grupo esta en la pagina de su primera fila' + (mal.length ? ' (falla con relleno:grupo ' + mal.slice(0, 8).join(' ') + ')' : ''));
    }
    // 2: tarjeta con firma formal
    {
      const mal = [], malCab = [];
      let alguna = false;
      for (let k = 0; k <= 70; k += 2) {
        const r = await m.dibujar(docTarjeta(k));
        if (!r.ok) throw new Error('no dibuja la tarjeta con relleno ' + k + ': ' + r.error);
        const pags = paginas(r.buffer);
        const pBanner = pag(pags, /REQUIERE FIRMA FORMAL DEL PROCESS OWNER \+ GERENTE QA/), pAccion = pag(pags, /ACCIONFIN/);
        const pCab = pag(pags, /TARJETAALTA/), pNorma = pag(pags, /NORMAINI/);
        if (pBanner < 0 || pAccion < 0 || pBanner !== pAccion) mal.push(k);
        if (pCab < 0 || pNorma < 0 || pCab !== pNorma) malCab.push(k);
        if (pags.filter(p => /Controles Compensatorios/.test(p)).length > 0 && pags.some((p, i) => i > 0 && /Control compensatorio 7/.test(p) && /Control compensatorio 0/.test(pags[i - 1] || ''))) alguna = true;
      }
      ok(mal.length === 0, 'tarjeta-gap-rrm: la franja «REQUIERE FIRMA FORMAL» esta entera y en la pagina de la ultima fila de la tarjeta' + (mal.length ? ' (falla con relleno ' + mal.slice(0, 8).join(',') + ')' : ''));
      ok(malCab.length === 0, 'tarjeta-gap-rrm: el encabezado de la tarjeta esta en la pagina de su primera fila' + (malCab.length ? ' (falla con relleno ' + malCab.slice(0, 8).join(',') + ')' : ''));
      ok(alguna, 'la tarjeta de prueba es de las que se parten entre paginas (el caso no es trivial)');
    }
    // 2b: tabla generica (URS) con subencabezados: la franja del grupo va con su primera fila
    {
      const mal = [];
      for (let k = 0; k <= 70; k += 2) {
        const r = await m.dibujar(docTablaGrupos(k));
        if (!r.ok) throw new Error('no dibuja la tabla de grupos con relleno ' + k + ': ' + r.error);
        const pags = paginas(r.buffer);
        for (let g = 0; g < 7; g++) {
          const a = pag(pags, new RegExp('GRP' + g + ' ')), b = pag(pags, new RegExp('FIN' + g + 'X0'));
          if (a < 0 || b < 0 || a !== b) mal.push(k + ':' + g);
        }
      }
      ok(mal.length === 0, 'tabla generica con subencabezados (URS): la franja de cada grupo esta en la pagina de su primera fila' + (mal.length ? ' (falla con relleno:grupo ' + mal.slice(0, 8).join(' ') + ')' : ''));
    }
    // 3: la matriz sigue siendo UNA tabla: un solo encabezado de columnas por pagina (se repite solo al continuar en otra pagina) y
    //    las filas franja+primera fila (tabla anidada) usan los mismos anchos que la tabla madre
    {
      const mal = [];
      for (let k = 0; k <= 70; k += 5) {
        const r = await m.dibujar(docNorma(k));
        const pags = paginas(r.buffer);
        pags.forEach((p, i) => { const n = (p.match(/Requisito Normativo/g) || []).length; if (n > 1) mal.push(k + ':p' + (i + 1) + '=' + n); });
      }
      ok(mal.length === 0, 'un solo encabezado de columnas por pagina en la matriz' + (mal.length ? ' (' + mal.slice(0, 6).join(' ') + ')' : ''));
      await m.dibujar(docNorma(0));
      const t = await m.page.evaluate(() => {
        const res = { tablas8: 0, anidadas: 0, mismosAnchos: true };
        (function rec(n, anid) { if (Array.isArray(n)) n.forEach(x => rec(x, anid)); else if (n && typeof n === 'object') {
          if (n.table && n.table.widths && n.table.widths.length === 8) { if (anid) { res.anidadas++; if (n.table.widths.join() !== res.w) res.mismosAnchos = false; } else { res.tablas8++; res.w = n.table.widths.join(); } }
          if (n.table) n.table.body.forEach(f => f.forEach(c => rec(c, true)));
          ['stack', 'columns'].forEach(k => rec(n[k], anid)); } })(window.__ultimo.definicion.content, false);
        return res;
      });
      ok(t.tablas8 === 1, 'la matriz es una sola tabla (no una por grupo)' + ' (' + t.tablas8 + ')');
      ok(t.anidadas === 6 && t.mismosAnchos, 'cada franja de grupo va fundida con su primera fila en una tabla anidada con los mismos anchos (6)' + ' (' + t.anidadas + ')');
    }
  } finally { await m.cerrar(); }
  console.log(fallos ? '\n' + fallos + ' FALLA(S)' : '\nTODO OK');
  process.exit(fallos ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
