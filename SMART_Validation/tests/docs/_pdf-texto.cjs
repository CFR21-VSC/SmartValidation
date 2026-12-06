// Texto de un PDF REAL por pagina (pdftotext del sistema). Para las pruebas que miran lo que de verdad sale impreso.
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');

function paginas(buffer) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'sv-pdf-'));
  const f = path.join(dir, 'doc.pdf');
  try {
    fs.writeFileSync(f, buffer);
    const out = execFileSync('pdftotext', ['-layout', '-enc', 'UTF-8', f, '-'], { encoding: 'utf8', maxBuffer: 1 << 28 });
    const pags = out.split('\f');
    if (pags.length && pags[pags.length - 1].trim() === '') pags.pop();
    return pags;
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
}
// Una pagina «en blanco»: solo encabezado y pie (sin cuerpo). Se descuentan lineas de encabezado/pie: <= 4 lineas con texto.
const lineasConTexto = (p) => p.split('\n').filter(l => l.trim()).length;
module.exports = { paginas, lineasConTexto };
