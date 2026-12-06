// Glifos de la fuente embebida: todo caracter no ASCII que el codigo de los documentos (templates/ y core/) escribe como
// texto tiene que existir en las cuatro variantes de la Roboto de lib/vfs_fonts.js (o estar sustituido al dibujar por
// document-renderer.js). Si no, pdfMake lo dibuja como un cuadrito vacio. Lee la tabla cmap de cada TTF (formatos 4 y 12).
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SV = path.resolve(__dirname, '..', '..');
let fallos = 0;
const ok = (cond, msg) => { console.log((cond ? 'OK   ' : 'FALLA') + ' ' + msg); if (!cond) fallos++; };

function cmap(buf) {
  const n = buf.readUInt16BE(4); let off = 0;
  for (let i = 0; i < n; i++) { const o = 12 + i * 16; if (buf.toString('ascii', o, o + 4) === 'cmap') off = buf.readUInt32BE(o + 8); }
  const cps = new Set();
  const nt = buf.readUInt16BE(off + 2);
  for (let i = 0; i < nt; i++) {
    const sub = off + buf.readUInt32BE(off + 4 + i * 8 + 4);
    const fmt = buf.readUInt16BE(sub);
    if (fmt === 4) {
      const sc = buf.readUInt16BE(sub + 6) / 2;
      const fin = sub + 14, ini = fin + sc * 2 + 2, delta = ini + sc * 2, rango = delta + sc * 2;
      for (let s = 0; s < sc; s++) {
        const e = buf.readUInt16BE(fin + s * 2), b = buf.readUInt16BE(ini + s * 2), ro = buf.readUInt16BE(rango + s * 2);
        for (let c = b; c <= e && c < 0xFFFF; c++) {
          let g;
          if (ro === 0) g = (c + buf.readInt16BE(delta + s * 2)) & 0xFFFF;
          else { const p = rango + s * 2 + ro + (c - b) * 2; g = buf.readUInt16BE(p); if (g) g = (g + buf.readInt16BE(delta + s * 2)) & 0xFFFF; }
          if (g) cps.add(c);
        }
      }
    } else if (fmt === 12) {
      const ng = buf.readUInt32BE(sub + 12);
      for (let g = 0; g < ng; g++) { const o = sub + 16 + g * 12; for (let c = buf.readUInt32BE(o); c <= buf.readUInt32BE(o + 4); c++) cps.add(c); }
    }
  }
  return cps;
}

const sandbox = { }; sandbox.window = sandbox; sandbox.self = sandbox; sandbox.this = sandbox;
vm.runInNewContext(fs.readFileSync(path.join(SV, 'lib', 'vfs_fonts.js'), 'utf8'), sandbox);
const vfs = (sandbox.pdfMake && sandbox.pdfMake.vfs) || {};
const ttfs = Object.keys(vfs).filter(k => /^Roboto-.*\.ttf$/i.test(k));   // las de texto corrido (DancingScript solo firma)
ok(ttfs.length === 4, 'fuentes embebidas: ' + ttfs.join(', '));
const cubiertos = ttfs.map(k => cmap(Buffer.from(vfs[k], 'base64')));
const enTodas = (cp) => cubiertos.every(s => s.has(cp));

// sustituciones que document-renderer.js hace al dibujar (GLIFOS_SIN_COBERTURA)
const rend = fs.readFileSync(path.join(SV, 'js/validation-suite/core/document-renderer.js'), 'utf8');
const sustituidos = new Set([...(rend.match(/const GLIFOS_SIN_COBERTURA = \{([\s\S]*?)\};/) || ['', ''])[1].matchAll(/'(.)'\s*:/g)].map(m => m[1].codePointAt(0)));

const dirs = ['js/validation-suite/templates', 'js/validation-suite/core'].map(d => path.join(SV, d));
// project-folder.js arma archivos de texto del ZIP y la consola, no el PDF
const archivos = dirs.flatMap(d => fs.readdirSync(d).filter(f => f.endsWith('.js') && f !== 'project-folder.js').map(f => path.join(d, f)));
const mal = new Map();
for (const f of archivos) {
  const src = fs.readFileSync(f, 'utf8').split('\n');
  src.forEach((linea, i) => {
    const t = linea.trim();
    if (t.startsWith('//') || t.startsWith('*') || t.startsWith('/*') || /PENDIENTES_SIN_EQUIVALENTE/.test(t)) return;      // comentarios y la lista declarada de pendientes
    const codigo = linea.replace(/\/\/.*$/, (m) => (/['"`]/.test(linea.slice(0, linea.indexOf(m))) ? m : ''));
    for (const ch of codigo) {
      const cp = ch.codePointAt(0);
      if (cp < 0x80 || (cp >= 0x300 && cp <= 0x36F) || enTodas(cp) || sustituidos.has(cp)) continue;   // 0300-036F: rangos de regex que quitan acentos
      const k = 'U+' + cp.toString(16).toUpperCase().padStart(4, '0') + ' ' + ch;
      if (!mal.has(k)) mal.set(k, []);
      mal.get(k).push(path.relative(SV, f).split(path.sep).join('/') + ':' + (i + 1));
    }
  });
}
ok(mal.size === 0, 'todo caracter de texto de templates/ y core/ existe en la fuente (o se sustituye al dibujar)' +
  (mal.size ? '\n' + [...mal].map(([k, v]) => '      ' + k + ' en ' + v.slice(0, 4).join(', ')).join('\n') : ''));
console.log(fallos ? `\n${fallos} FALLA(S)` : '\nTodo OK');
process.exit(fallos ? 1 : 0);

module.exports = { cmap };
