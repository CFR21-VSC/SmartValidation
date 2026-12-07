// Reglas de validacion de usuarios y accesos. Son las MISMAS que aplica server.py
// (_admin_user_create / _admin_user_update / _admin_user_set_password / _admin_user_pin_set,
// _MAX_USERNAME_LEN, _MAX_DISPLAYNAME_LEN, _MAX_EMAIL_LEN, _PIN_MIN_LEN, _PIN_MAX_LEN).
// El servidor sigue siendo la autoridad: esto solo evita viajes de ida y vuelta evidentes.
// Funciones puras, sin DOM.

export const REGLAS = {
  usuarioMax: 50,
  nombreMax: 100,
  emailMax: 254,
  claveMin: 8,
  claveMax: 256,
  pinMin: 6,
  pinMax: 8
};

// Roles que se pueden asignar. 'client' ya no: los clientes no ingresan a SMART Validation (las cuentas que
// ya existen se siguen listando y se pueden desactivar, pero no se crean ni se asignan nuevas).
export const ROLES = ['admin', 'analyst', 'auditor'];

// El servidor cuenta caracteres (puntos de codigo), no unidades UTF-16.
const largo = (s) => Array.from(String(s)).length;

// El servidor guarda el usuario recortado y en minusculas.
export function normalizarUsuario(valor) {
  return String(valor === null || valor === undefined ? '' : valor).trim().toLowerCase();
}

export function validarUsuario(valor) {
  const u = normalizarUsuario(valor);
  if (!u) return 'El nombre de usuario es obligatorio.';
  if (largo(u) > REGLAS.usuarioMax) return 'El nombre de usuario puede tener hasta ' + REGLAS.usuarioMax + ' caracteres.';
  return null;
}

export function validarNombre(valor, obligatorio) {
  const n = String(valor === null || valor === undefined ? '' : valor).trim();
  if (obligatorio && !n) return 'El nombre es obligatorio.';
  if (largo(n) > REGLAS.nombreMax) return 'El nombre puede tener hasta ' + REGLAS.nombreMax + ' caracteres.';
  return null;
}

export function validarEmail(valor) {
  const e = String(valor === null || valor === undefined ? '' : valor).trim().toLowerCase();
  if (!e) return null; // opcional
  if (largo(e) > REGLAS.emailMax) return 'El correo puede tener hasta ' + REGLAS.emailMax + ' caracteres.';
  if (!e.includes('@')) return 'El correo no es válido: tiene que incluir "@".';
  return null;
}

// El servidor recorta la contrasena antes de medirla.
export function validarClave(valor) {
  const c = String(valor === null || valor === undefined ? '' : valor).trim();
  if (!c) return 'Escribí la contraseña.';
  if (largo(c) < REGLAS.claveMin) return 'La contraseña debe tener al menos ' + REGLAS.claveMin + ' caracteres.';
  if (largo(c) > REGLAS.claveMax) return 'La contraseña puede tener hasta ' + REGLAS.claveMax + ' caracteres.';
  return null;
}

export function validarPin(valor, obligatorio) {
  const p = String(valor === null || valor === undefined ? '' : valor).trim();
  if (!p) return obligatorio ? 'Escribí el PIN.' : null;
  if (!/^[0-9]+$/.test(p) || p.length < REGLAS.pinMin || p.length > REGLAS.pinMax) {
    return 'El PIN debe tener entre ' + REGLAS.pinMin + ' y ' + REGLAS.pinMax + ' dígitos numéricos.';
  }
  return null;
}

export const AYUDA = {
  usuario: 'Hasta ' + REGLAS.usuarioMax + ' caracteres. Se guarda en minúsculas y no se puede cambiar después.',
  nombre: 'Hasta ' + REGLAS.nombreMax + ' caracteres.',
  email: 'Opcional, hasta ' + REGLAS.emailMax + ' caracteres. Tiene que incluir "@".',
  clave: 'Entre ' + REGLAS.claveMin + ' y ' + REGLAS.claveMax + ' caracteres.',
  pin: 'Entre ' + REGLAS.pinMin + ' y ' + REGLAS.pinMax + ' dígitos numéricos.'
};
