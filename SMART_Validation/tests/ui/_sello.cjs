// Lee un JSON generado por Python solo si su sello (<ruta>.sello) corresponde a este arbol y a los armadores actuales: si esta viejo
// o lo escribio otro worktree, falla en vez de probar sobre un documento que no es el actual.
const fs = require('fs'), path = require('path'), crypto = require('crypto');
const RAIZ = path.resolve(__dirname, '..', '..');
const AYUDA = 'Regeneralo con: python -m pytest tests/test_redactor_numeracion_documentos.py tests/test_redactor_hlra_documento.py tests/test_redactor_vp.py tests/test_redactor_ra_documento.py tests/test_redactor_ira_documento.py -q';

function huellaArmador() {
  const h = crypto.createHash('sha256');
  const dir = path.join(RAIZ, 'agentes');
  const nombres = fs.readdirSync(dir).filter((n) => n.endsWith('.py')).sort();
  for (const n of nombres) {
    h.update(Buffer.concat([Buffer.from(n), Buffer.from([0]), fs.readFileSync(path.join(dir, n)), Buffer.from([0])]));
  }
  return h.digest('hex');
}

function leerGenerado(ruta) {
  const sello = ruta + '.sello';
  if (!fs.existsSync(sello)) throw new Error('El JSON generado no tiene sello (' + path.basename(ruta) + '). ' + AYUDA);
  const s = JSON.parse(fs.readFileSync(sello, 'utf8'));
  const crudo = fs.readFileSync(ruta);
  if (path.resolve(s.arbol || '') !== RAIZ) throw new Error('El JSON generado es de otro arbol de trabajo (' + path.basename(ruta) + '). ' + AYUDA);
  if (s.huella !== huellaArmador()) throw new Error('El JSON generado es de una version vieja del armador (' + path.basename(ruta) + '). ' + AYUDA);
  if (s.json !== crypto.createHash('sha256').update(crudo).digest('hex')) throw new Error('El JSON generado cambio despues de sellarse. ' + AYUDA);
  return JSON.parse(crudo.toString('utf8'));
}

module.exports = { leerGenerado, huellaArmador };
