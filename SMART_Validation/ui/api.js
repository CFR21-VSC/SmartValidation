// Cliente de la API del mismo origen. La sesion viaja por cookie HttpOnly; aca no se guarda nada sensible.
export class ErrorApi extends Error {
  constructor(estado, mensaje) {
    super(mensaje || 'Error ' + estado);
    this.estado = estado;
  }
}

export async function api(ruta, opciones) {
  const { metodo = 'GET', cuerpo, limiteMs = 20000 } = opciones || {};
  const control = new AbortController();
  const reloj = setTimeout(() => control.abort(), limiteMs);
  let resp;
  try {
    const init = { method: metodo, credentials: 'same-origin', signal: control.signal, headers: {} };
    if (cuerpo !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(cuerpo);
    }
    resp = await fetch(ruta, init);
  } catch (e) {
    throw new ErrorApi(0, e && e.name === 'AbortError' ? 'El servidor tardó demasiado en responder' : 'No se pudo conectar con el servidor');
  } finally {
    clearTimeout(reloj);
  }
  if (resp.status === 401) {
    location.replace('/login.html');
    throw new ErrorApi(401, 'Sesión vencida');
  }
  const datos = await resp.json().catch(() => ({}));
  if (!resp.ok || datos.ok === false) {
    throw new ErrorApi(resp.status, (datos && datos.error) || 'Error ' + resp.status);
  }
  return datos;
}
