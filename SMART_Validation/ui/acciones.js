// Acciones de la pagina clasica tal como las muestra el marco. Modulo puro: sin DOM.
// Las claves (key) nunca se tocan: solo se normaliza el texto que se pinta y se decide que va a la vista y que a "Mas acciones".

export const MAX_VISIBLES = 4;
const MAX_PALABRA_SIGLA = 4;   // una palabra en mayusculas de hasta 4 letras se toma por sigla (PDF, HLRA)

// Rotulo legible: sin emojis ni simbolos sueltos, espacios normales, sin frases enteras en MAYUSCULAS.
export function rotuloAccion(label) {
  let t = typeof label === 'string' ? label : '';
  t = t.replace(/[\p{Extended_Pictographic}\u{FE0E}\u{FE0F}\u{200D}\u{20E3}]/gu, ' ');
  t = t.replace(/\s+/g, ' ').trim();
  t = t.replace(/^[^\p{L}\p{N}¿¡(«"]+/u, '').replace(/[^\p{L}\p{N}?!.)»"…]+$/u, '').trim();
  if (!t) return 'Acción';
  const palabras = t.split(/[\s/]+/);
  const gritando = t === t.toUpperCase() && t !== t.toLowerCase() && palabras.some((p) => p.length > MAX_PALABRA_SIGLA);
  if (gritando) {
    t = t.split(/(\s+)/).map((p) => (p.length > MAX_PALABRA_SIGLA ? p.toLowerCase() : p)).join('');
    t = t.charAt(0).toUpperCase() + t.slice(1);
  }
  return t;
}

// claves: acciones de la seccion (ya filtradas por rol); disponibles: lo que lista la clasica; principales: claves a la vista.
// Devuelve { visibles, primaria, resto }: la primera visible es la primaria; el resto va a "Mas acciones" en el orden de la seccion.
export function repartirAcciones(claves, disponibles, principales) {
  const mapa = new Map((disponibles || []).map((a) => [a.key, a]));
  const todas = (claves || []).map((k) => mapa.get(k)).filter(Boolean);
  const orden = Array.isArray(principales) ? principales : todas.map((a) => a.key);
  const visibles = [];
  for (const k of orden) {
    const a = mapa.get(k);
    if (a && claves.includes(k) && !visibles.includes(a)) visibles.push(a);
    if (visibles.length === (Array.isArray(principales) ? MAX_VISIBLES : 3)) break;
  }
  return { visibles, primaria: visibles[0] || null, resto: todas.filter((a) => !visibles.includes(a)) };
}
