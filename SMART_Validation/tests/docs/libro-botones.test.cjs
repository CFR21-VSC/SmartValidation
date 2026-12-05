// Parte 3 del plan de libros: botones del menu, textos "fases" del panel del dossier y retiro de lo que no tiene llamadores.
// Prueba estatica (no abre navegador ni servidor).
const fs = require('fs');
const path = require('path');
const SV = path.join(__dirname, '..', '..');
const leer = (...p) => fs.readFileSync(path.join(SV, ...p), 'utf8');
let fallas = 0;
const ok = (c, m) => { console.log((c ? 'OK    ' : 'FALLA ') + m); if (!c) fallas++; };

const html = leer('index.html');
const menu = html.slice(html.indexOf('<span class="sp-col-title">Dossier y libros</span>'));
const menuAcotado = menu.slice(0, menu.indexOf('Libro del Validador'));
ok(/onclick="previewBookInline\(\)"/.test(menuAcotado) && /Previsualizar Libro completo/.test(menuAcotado), '3.1 el menu "Dossier y libros" tiene "Previsualizar Libro completo" (previewBookInline)');
ok(/onclick="downloadBookCompleto\(\)"/.test(menuAcotado) && /Descargar Libro completo/.test(menuAcotado), '3.1 el menu tiene "Descargar Libro completo (PDF)" (downloadBookCompleto)');
const bp = leer('js', 'validation-suite', 'ui', 'book-preview.js');
ok(/global\.previewBookInline\s*=/.test(bp) && /global\.downloadBookCompleto\s*=/.test(bp), '3.1 las dos funciones existen en book-preview.js');
ok(/previewBookTomoI\(\)/.test(menuAcotado) && /downloadBookTomoII\(\)/.test(menuAcotado), '3.1 los botones por tomo siguen');

const lm = leer('js', 'logica-modular.js');
ok(/FASE \$\{tomo\.num\}/.test(lm) && !/TOMO \$\{tomo\.num\}/.test(lm), '3.2 el panel del dossier dice FASE, no TOMO');
ok(/id="dossierTomos"/.test(html) && /getElementById\('dossierTomos'\)/.test(lm), '3.2 el id dossierTomos y las claves guardadas no cambian');
ok(!/Ver todos los tomos del dossier/.test(html), '3.2 el titulo del boton del dossier dice fases');

const bu = leer('js', 'validation-suite', 'ui', 'book-ui.js');
ok(!/previewValidationBook|generateValidationBook|_withPartnerBranding/.test(bu), '3.3 book-ui.js ya no define previewValidationBook / generateValidationBook');
ok(/showBookInfoModal/.test(bu) && /showBookInfoModal\(/.test(html), '3.3 showBookInfoModal se conserva (lo usa index.html)');
// sin llamadores en ningun lado de SMART_Validation (incluida la copia de Firmas)
function recorrer(dir, out) {
  for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
    if (f.name === 'node_modules' || f.name === '.git' || f.name === 'data') continue;
    const r = path.join(dir, f.name);
    if (f.isDirectory()) recorrer(r, out); else if (/\.(js|html|json)$/.test(f.name) && f.name !== 'libro-botones.test.cjs') out.push(r);
  }
  return out;
}
const rastro = recorrer(SV, []).filter(f => /previewValidationBook|generateValidationBook/.test(fs.readFileSync(f, 'utf8')));
ok(rastro.length === 0, '3.3 ningun archivo de SMART_Validation menciona las funciones retiradas' + (rastro.length ? ': ' + rastro.join(', ') : ''));
ok(!/bcfDesign/.test(html) && !/bcfDesign|_bcfSyncDesignStyle/.test(bp), '2.1 se retiro el selector de diseno de portada');
ok(!/decisión global "SISTEMA VALIDADO"|TAB dividers|Confirmá la decisión global/.test(html), '1.2/2.3 el modal informativo ya no habla de decision global ni de divisores');
ok(/compiladoPor/.test(bp) && /getActiveSession/.test(bp), '2.4 book-preview pasa el usuario de la sesion como compiladoPor');

console.log(fallas ? 'libro-botones: FALLARON ' + fallas : 'libro-botones: TODO OK');
process.exit(fallas ? 1 : 0);
