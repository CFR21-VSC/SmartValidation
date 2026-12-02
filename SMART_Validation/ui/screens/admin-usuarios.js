// Pantalla Usuarios y accesos (Administracion). Consume la API /admin/users del servidor;
// el servidor decide los permisos, aca solo se explica y se evita pedir lo que se sabe que fallara.
import { el, vaciar } from '../dom.js';
import { api } from '../api.js';
import {
  ETIQUETA_ROL, NIVELES, AYUDA,
  validarUsuario, validarNombre, validarEmail, validarClave, validarPin, normalizarUsuario
} from '../usuarios-reglas.js';

const SOLO_SUPER = 'Solo el superadministrador';
const SOLO_SUPER_AVISO = 'Tu cuenta es administradora pero no superadministradora: podés ver los usuarios y gestionar los accesos a proyectos. '
  + 'Crear, editar, suspender, desbloquear, cambiar credenciales y eliminar usuarios es solo del superadministrador.';
// UUID bien formado que no existe: sirve para saber, sin efectos, si la cuenta es superadministradora (ver sonda()).
const UUID_SONDA = '00000000-0000-4000-8000-000000000000';

let contador = 0;
const nuevoId = (p) => p + '-' + (++contador);

class ErrorCampo extends Error {
  constructor(mensaje, campo) { super(mensaje); this.campo = campo || null; }
}

function nombreVisible(u) { return u.display_name || u.username; }

function horaLocal(segundos) {
  const f = new Date(segundos * 1000);
  const d = (n) => String(n).padStart(2, '0');
  return d(f.getHours()) + ':' + d(f.getMinutes());
}

function estaBloqueado(u) { return !!u.locked_until && u.locked_until * 1000 > Date.now(); }

// ---- Dialogos -------------------------------------------------------------------------------

// o: { titulo, intro?, campos[], textoOk?, peligro?, textoCancelar?, ancho?, primerCampo?, habilitado?(), alEnviar?(), alHecho?(r), alCerrar?() }
function crearDialogo(host, o) {
  const abridor = document.activeElement;
  const claveFoco = abridor && abridor.dataset ? abridor.dataset.foco : null;
  const idTitulo = nuevoId('sv-dlg');
  const aviso = el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert', hidden: true });
  let ocupado = false;
  const ok = o.textoOk
    ? el('button', { type: 'submit', class: 'sv-btn ' + (o.peligro ? 'sv-btn--peligro' : 'sv-btn--primario') }, o.textoOk)
    : null;
  const dlg = el('dialog', { class: 'sv-dialogo' + (o.ancho ? ' sv-dialogo--ancho' : ''), 'aria-labelledby': idTitulo });

  function refrescar() { if (ok) ok.disabled = ocupado || (o.habilitado ? !o.habilitado() : false); }
  function error(texto, campo) {
    aviso.textContent = texto;
    aviso.hidden = false;
    if (campo) { campo.setAttribute('aria-invalid', 'true'); campo.focus(); }
  }
  function limpiarError() {
    aviso.hidden = true; aviso.textContent = '';
    dlg.querySelectorAll('[aria-invalid]').forEach((c) => c.removeAttribute('aria-invalid'));
  }

  const form = el('form', {
    class: 'sv-form', novalidate: true,
    on: {
      submit: async (ev) => {
        ev.preventDefault();
        if (!o.alEnviar || ocupado || (ok && ok.disabled)) return;
        limpiarError();
        ocupado = true; refrescar();
        try {
          const r = await o.alEnviar();
          if (o.alHecho) await o.alHecho(r);
          ocupado = false;
          dlg.close();
        } catch (e) {
          ocupado = false; refrescar();
          if (e instanceof ErrorCampo) error(e.message, e.campo);
          else error(e && e.message ? e.message : 'No se pudo completar la acción.');
        }
      }
    }
  },
  el('h2', { class: 'sv-dialogo__titulo', id: idTitulo }, o.titulo),
  o.intro ? el('p', { class: 'sv-dialogo__texto' }, o.intro) : null,
  aviso,
  ...o.campos,
  el('div', { class: 'sv-dialogo__acciones' },
    el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: () => dlg.close() } }, o.textoCancelar || 'Cancelar'),
    ok));
  dlg.appendChild(form);

  dlg.addEventListener('close', () => {
    // Nada sensible queda en el DOM: se vacian los campos de clave/PIN y se quita el dialogo.
    dlg.querySelectorAll('input[type="password"]').forEach((i) => { i.value = ''; });
    dlg.remove();
    const hecho = o.alCerrar ? o.alCerrar() : null;
    // El foco vuelve al boton que abrio el dialogo (o a su equivalente si la tabla se volvio a pintar).
    Promise.resolve(hecho).then(() => {
      let destino = abridor && abridor.isConnected ? abridor : null;
      if (!destino && claveFoco) destino = host.querySelector('[data-foco="' + CSS.escape(claveFoco) + '"]');
      if (!destino) destino = host.querySelector('h1');
      if (destino) destino.focus();
    });
  });

  host.appendChild(dlg);
  refrescar();
  dlg.showModal();
  const primero = o.primerCampo || dlg.querySelector('input:not([hidden]), select, button');
  if (primero) primero.focus();
  return { dlg, error, limpiarError, refrescar };
}

function campo(etiqueta, control, ayuda) {
  const idAyuda = ayuda ? nuevoId('sv-ayuda') : null;
  if (idAyuda) control.setAttribute('aria-describedby', idAyuda);
  // El nombre accesible del campo es solo la etiqueta; la ayuda va por aria-describedby.
  const idEtiqueta = nuevoId('sv-eti');
  control.setAttribute('aria-labelledby', idEtiqueta);
  return el('label', { class: 'sv-etiqueta' }, el('span', { id: idEtiqueta }, etiqueta), control,
    ayuda ? el('span', { class: 'sv-ayuda', id: idAyuda }, ayuda) : null);
}

const entrada = (tipo, extra) => el('input', { class: 'sv-campo', type: tipo, ...(extra || {}) });
const entradaClave = () => entrada('password', { autocomplete: 'new-password' });
const entradaPin = () => entrada('password', { autocomplete: 'new-password', inputmode: 'numeric' });

function selectorRol(valor) {
  return el('select', { class: 'sv-select' },
    ['client', 'auditor', 'admin'].map((r) => el('option', { value: r, selected: r === valor }, ETIQUETA_ROL[r])));
}

// ---- Pantalla -------------------------------------------------------------------------------

// ctx: { vista, usuario?: {username, role}, vigente() }
export async function renderAdminUsuarios(ctx) {
  const vista = ctx.vista;
  const yo = ctx.usuario ? ctx.usuario.username : null;
  const titulo = el('h1', { class: 'sv-titulo', tabindex: '-1' }, 'Usuarios y accesos');
  const resumen = el('span', { class: 'sv-sub' }, '');
  const buscador = el('input', { class: 'sv-campo sv-campo--busqueda', type: 'search', placeholder: 'Nombre, usuario o correo', 'aria-label': 'Buscar usuarios' });
  const filtroRol = el('select', { class: 'sv-select sv-select--filtro', 'aria-label': 'Filtrar por rol' },
    el('option', { value: '' }, 'Todos los roles'),
    ['admin', 'auditor', 'client'].map((r) => el('option', { value: r }, ETIQUETA_ROL[r])));
  const nuevo = el('button', { type: 'button', class: 'sv-btn sv-btn--primario', 'data-foco': 'nuevo' }, 'Nuevo usuario');
  const avisos = el('div', { class: 'sv-avisos', role: 'status' });
  const cuerpo = el('div', { class: 'sv-proyectos__cuerpo' });
  vaciar(vista);
  vista.append(
    el('div', { class: 'sv-cabecera' },
      el('div', { class: 'sv-cabecera__titulos' }, titulo, resumen),
      buscador, filtroRol, nuevo),
    avisos, cuerpo);

  let usuarios = [];
  let esSuper = null; // true / false / null (no se pudo saber)

  const avisar = (texto, tipo) => {
    vaciar(avisos);
    if (texto) avisos.appendChild(el('div', { class: 'sv-aviso sv-aviso--' + (tipo || 'bien') }, texto));
  };
  const reservada = () => esSuper === false;

  // El servidor no informa en /auth/session ni en /api/me si la cuenta es superadministradora.
  // Sonda sin efectos: POST de desbloqueo sobre un usuario inexistente. Superadmin -> 404, otro admin -> 403.
  async function sonda() {
    try { await api('/admin/users/' + UUID_SONDA + '/unlock', { metodo: 'POST', cuerpo: {} }); return null; } catch (e) {
      if (e && e.estado === 403) return false;
      if (e && e.estado === 404) return true;
      return null;
    }
  }

  // Boton de fila. reservadaSuper: accion solo del superadministrador; motivo: otra razon para deshabilitar.
  function boton(texto, clave, u, accion, op) {
    const o = op || {};
    const motivo = o.motivo || (o.reservadaSuper && reservada() ? SOLO_SUPER : null);
    const b = el('button', {
      type: 'button',
      class: 'sv-btn ' + (o.peligro ? 'sv-btn--peligro' : 'sv-btn--secundario'),
      'data-foco': clave + ':' + u.id,
      'aria-label': texto + ': ' + nombreVisible(u) + (motivo ? '. ' + motivo : ''),
      'aria-disabled': motivo ? 'true' : null,
      title: motivo || null
    }, texto);
    b.addEventListener('click', () => { if (!motivo) accion(u); });
    return b;
  }

  function pildorasEstado(u) {
    const p = [];
    if (!u.is_active) p.push(el('span', { class: 'sv-pildora sv-pildora--atencion' }, 'Suspendido'));
    if (estaBloqueado(u)) p.push(el('span', { class: 'sv-pildora sv-pildora--error' }, 'Bloqueado hasta ' + horaLocal(u.locked_until)));
    if (!p.length) p.push(el('span', { class: 'sv-pildora sv-pildora--bien' }, 'Activo'));
    if (u.role === 'client' && !u.pin_set) p.push(el('span', { class: 'sv-suave sv-chico' }, 'PIN propio pendiente'));
    return el('div', { class: 'sv-pildoras' }, p);
  }

  function celdaProyectos(u) {
    if (u.role !== 'client') return 'Todos';
    const n = Number(u.project_count) || 0;
    return n === 0 ? 'Ninguno' : (n === 1 ? '1 proyecto' : n + ' proyectos');
  }

  function filaUsuario(u) {
    const soyYo = !!yo && u.username === yo;
    const acciones = [
      boton('Editar', 'editar', u, abrirEditar, { reservadaSuper: true }),
      u.role === 'client' ? boton('Accesos', 'accesos', u, abrirAccesos) : null,
      u.role === 'client'
        ? boton('Restablecer PIN', 'pin', u, abrirPin, { reservadaSuper: true })
        : boton('Cambiar contraseña', 'clave', u, abrirClave, { reservadaSuper: true }),
      boton(u.is_active ? 'Suspender' : 'Activar', 'estado', u, abrirEstado,
        { reservadaSuper: true, motivo: soyYo && u.is_active ? 'No podés suspender tu propia cuenta' : null }),
      estaBloqueado(u) ? boton('Desbloquear', 'desbloquear', u, abrirDesbloquear, { reservadaSuper: true }) : null,
      boton('Eliminar', 'eliminar', u, abrirEliminar,
        { reservadaSuper: true, peligro: true, motivo: soyYo ? 'No podés eliminar tu propia cuenta' : null })
    ];
    return el('tr', { class: u.is_active ? null : 'sv-tabla__apagada' },
      el('td', null,
        el('div', { class: 'sv-fuerte' }, nombreVisible(u)),
        el('div', { class: 'sv-codigo sv-suave' }, u.username + (soyYo ? ' (vos)' : ''))),
      el('td', null,
        ETIQUETA_ROL[u.role] || String(u.role || ''),
        soyYo && esSuper === true ? el('div', null, el('span', { class: 'sv-pildora sv-pildora--neutro' }, 'Superadministrador')) : null),
      el('td', null, pildorasEstado(u)),
      el('td', { class: 'sv-suave' }, celdaProyectos(u)),
      el('td', null, el('div', { class: 'sv-acciones-fila' }, acciones)));
  }

  function pintar() {
    vaciar(cuerpo);
    resumen.textContent = usuarios.length === 1 ? '1 usuario' : usuarios.length + ' usuarios';
    if (reservada()) cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--atencion', role: 'note' }, SOLO_SUPER_AVISO));
    nuevo.setAttribute('aria-disabled', reservada() ? 'true' : 'false');
    nuevo.title = reservada() ? SOLO_SUPER : '';
    const q = buscador.value.trim().toLowerCase();
    const rol = filtroRol.value;
    const visibles = usuarios.filter((u) => (!rol || u.role === rol)
      && (!q || [u.username, u.display_name, u.email].some((v) => v && String(v).toLowerCase().includes(q))));
    if (!usuarios.length) {
      cuerpo.appendChild(el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Todavía no hay usuarios')));
      return;
    }
    if (!visibles.length) {
      cuerpo.appendChild(el('div', { class: 'sv-vacio' }, el('p', { class: 'sv-vacio__titulo' }, 'Ningún usuario coincide con el filtro')));
      return;
    }
    cuerpo.appendChild(el('div', { class: 'sv-tabla-caja' },
      el('table', { class: 'sv-tabla sv-tabla--usuarios' },
        el('thead', null, el('tr', null,
          ['Nombre', 'Rol', 'Estado', 'Proyectos', 'Acciones'].map((t) => el('th', { scope: 'col' }, t)))),
        el('tbody', null, visibles.map(filaUsuario)))));
  }

  async function cargar(conSonda) {
    if (!usuarios.length) {
      vaciar(cuerpo);
      cuerpo.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando usuarios…'));
    }
    try {
      const [datos, sup] = await Promise.all([
        api('/admin/users'),
        conSonda || esSuper === null ? sonda() : Promise.resolve(esSuper)
      ]);
      if (!ctx.vigente()) return;
      esSuper = sup;
      usuarios = Array.isArray(datos.users) ? datos.users : [];
      pintar();
    } catch (e) {
      if (!ctx.vigente()) return;
      vaciar(cuerpo);
      resumen.textContent = '';
      if (e && e.estado === 403) {
        cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, 'No tenés permiso para ver esta sección.'));
        nuevo.hidden = true; buscador.hidden = true; filtroRol.hidden = true;
        return;
      }
      cuerpo.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' },
        'No se pudieron cargar los usuarios. ' + (e && e.message ? e.message : ''), ' ',
        el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: () => cargar(true) } }, 'Reintentar')));
    }
  }

  const tras = (mensaje) => async () => { avisar(mensaje); await cargar(false); };
  const llamar = (ruta, metodo, cuerpoPeticion) => api(ruta, { metodo, cuerpo: cuerpoPeticion });
  const ruta = (u, sufijo) => '/admin/users/' + encodeURIComponent(u.id) + (sufijo || '');

  // ---- Nuevo usuario ----
  nuevo.addEventListener('click', () => {
    if (reservada()) return;
    const iUsuario = entrada('text', { autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false' });
    const iNombre = entrada('text', { autocomplete: 'off' });
    const iEmail = entrada('text', { autocomplete: 'off', inputmode: 'email' });
    const iRol = selectorRol('client');
    const iClave = entradaClave();
    const iPin = entradaPin();
    const cClave = campo('Contraseña inicial', iClave, AYUDA.clave + ' Tendrá que cambiarla al ingresar por primera vez.');
    const cPin = campo('PIN inicial (opcional)', iPin, AYUDA.pin + ' Es la credencial con la que el cliente ingresa la primera vez; sin PIN no podrá ingresar hasta que se le restablezca uno.');
    const alternar = () => { const c = iRol.value === 'client'; cPin.hidden = !c; cClave.hidden = c; };
    iRol.addEventListener('change', alternar);
    alternar();
    crearDialogo(vista, {
      titulo: 'Nuevo usuario', primerCampo: iUsuario, textoOk: 'Crear usuario',
      campos: [campo('Usuario', iUsuario, AYUDA.usuario), campo('Nombre', iNombre, AYUDA.nombre + ' Si lo dejás vacío se usa el usuario.'),
        campo('Correo electrónico', iEmail, AYUDA.email), campo('Rol', iRol), cClave, cPin],
      alEnviar: async () => {
        const rol = iRol.value;
        let m = validarUsuario(iUsuario.value); if (m) throw new ErrorCampo(m, iUsuario);
        m = validarNombre(iNombre.value, false); if (m) throw new ErrorCampo(m, iNombre);
        m = validarEmail(iEmail.value); if (m) throw new ErrorCampo(m, iEmail);
        const usuario = normalizarUsuario(iUsuario.value);
        const cuerpoPeticion = { username: usuario, display_name: iNombre.value.trim() || usuario, role: rol };
        if (iEmail.value.trim()) cuerpoPeticion.email = iEmail.value.trim();
        if (rol === 'client') {
          m = validarPin(iPin.value, false); if (m) throw new ErrorCampo(m, iPin);
          if (iPin.value.trim()) cuerpoPeticion.pin = iPin.value.trim();
        } else {
          m = validarClave(iClave.value); if (m) throw new ErrorCampo(m, iClave);
          cuerpoPeticion.password = iClave.value.trim();
        }
        await llamar('/admin/users', 'POST', cuerpoPeticion);
        return usuario;
      },
      alHecho: (usuario) => tras('Usuario creado: ' + usuario + '.')()
    });
  });

  // ---- Editar ----
  function abrirEditar(u) {
    const iNombre = entrada('text', { autocomplete: 'off' }); iNombre.value = u.display_name || '';
    const iEmail = entrada('text', { autocomplete: 'off', inputmode: 'email' }); iEmail.value = u.email || '';
    const iRol = selectorRol(u.role);
    crearDialogo(vista, {
      titulo: 'Editar a ' + u.username, primerCampo: iNombre, textoOk: 'Guardar cambios',
      campos: [campo('Nombre', iNombre, AYUDA.nombre), campo('Correo electrónico', iEmail, AYUDA.email),
        campo('Rol', iRol, 'Cambiar el rol no cambia las credenciales: si pasa de Cliente a Administrador o Auditor, definile una contraseña.')],
      alEnviar: async () => {
        let m = validarNombre(iNombre.value, true); if (m) throw new ErrorCampo(m, iNombre);
        m = validarEmail(iEmail.value); if (m) throw new ErrorCampo(m, iEmail);
        const cambios = {};
        if (iNombre.value.trim() !== (u.display_name || '')) cambios.display_name = iNombre.value.trim();
        if (iEmail.value.trim().toLowerCase() !== (u.email || '')) cambios.email = iEmail.value.trim();
        if (iRol.value !== u.role) cambios.role = iRol.value;
        if (!Object.keys(cambios).length) throw new ErrorCampo('No hay cambios para guardar.', iNombre);
        await llamar(ruta(u), 'PATCH', cambios);
      },
      alHecho: tras('Cambios guardados en ' + u.username + '.')
    });
  }

  // ---- Credenciales ----
  function abrirClave(u) {
    const iClave = entradaClave(); const iRepetir = entradaClave();
    crearDialogo(vista, {
      titulo: 'Cambiar contraseña de ' + u.username, primerCampo: iClave, textoOk: 'Cambiar contraseña',
      campos: [campo('Contraseña nueva', iClave, AYUDA.clave), campo('Repetir contraseña', iRepetir)],
      alEnviar: async () => {
        const m = validarClave(iClave.value); if (m) throw new ErrorCampo(m, iClave);
        if (iClave.value.trim() !== iRepetir.value.trim()) throw new ErrorCampo('Las contraseñas no coinciden.', iRepetir);
        await llamar(ruta(u, '/password'), 'POST', { password: iClave.value.trim() });
      },
      alHecho: tras('Contraseña de ' + u.username + ' actualizada.')
    });
  }

  function abrirPin(u) {
    const iPin = entradaPin(); const iRepetir = entradaPin();
    crearDialogo(vista, {
      titulo: 'Restablecer PIN de ' + u.username, primerCampo: iPin, textoOk: 'Restablecer PIN',
      intro: 'El cliente va a tener que definir su propio PIN de firma la próxima vez que ingrese.',
      campos: [campo('PIN nuevo', iPin, AYUDA.pin), campo('Repetir PIN', iRepetir)],
      alEnviar: async () => {
        const m = validarPin(iPin.value, true); if (m) throw new ErrorCampo(m, iPin);
        if (iPin.value.trim() !== iRepetir.value.trim()) throw new ErrorCampo('Los PIN no coinciden.', iRepetir);
        await llamar(ruta(u, '/pin'), 'POST', { pin: iPin.value.trim() });
      },
      alHecho: tras('PIN de ' + u.username + ' restablecido.')
    });
  }

  // ---- Estado, desbloqueo, eliminacion ----
  function abrirEstado(u) {
    const suspender = !!u.is_active;
    crearDialogo(vista, {
      titulo: (suspender ? 'Suspender a ' : 'Activar a ') + u.username, textoOk: suspender ? 'Suspender' : 'Activar', peligro: suspender,
      intro: suspender ? nombreVisible(u) + ' no va a poder ingresar hasta que lo actives de nuevo.' : nombreVisible(u) + ' va a poder ingresar otra vez.',
      campos: [],
      alEnviar: () => llamar(ruta(u), 'PATCH', { is_active: !suspender }),
      alHecho: tras(u.username + (suspender ? ' suspendido.' : ' activado.'))
    });
  }

  function abrirDesbloquear(u) {
    crearDialogo(vista, {
      titulo: 'Desbloquear a ' + u.username, textoOk: 'Desbloquear',
      intro: 'La cuenta está bloqueada por intentos fallidos de ingreso. Al desbloquearla se reinicia el contador.',
      campos: [],
      alEnviar: () => llamar(ruta(u, '/unlock'), 'POST', {}),
      alHecho: tras(u.username + ' desbloqueado.')
    });
  }

  function abrirEliminar(u) {
    const iConfirma = entrada('text', { autocomplete: 'off', autocapitalize: 'off', spellcheck: 'false' });
    const d = crearDialogo(vista, {
      titulo: 'Eliminar a ' + u.username, textoOk: 'Eliminar usuario', peligro: true, primerCampo: iConfirma,
      intro: 'Se elimina la cuenta de ' + nombreVisible(u) + ' y sus accesos a proyectos. No se puede deshacer.',
      campos: [campo('Para confirmar, escribí el usuario: ' + u.username, iConfirma)],
      habilitado: () => iConfirma.value.trim() === u.username,
      alEnviar: () => llamar(ruta(u), 'DELETE'),
      alHecho: tras(u.username + ' eliminado.')
    });
    iConfirma.addEventListener('input', () => d.refrescar());
  }

  // ---- Accesos a proyectos ----
  function abrirAccesos(u) {
    const lista = el('div', { class: 'sv-accesos' });
    let d = null;
    const aviso = (m) => d.error(m);

    async function pintarAccesos() {
      vaciar(lista);
      lista.appendChild(el('p', { class: 'sv-cargando', role: 'status' }, 'Cargando accesos…'));
      let acceso; let proyectos;
      try {
        const [det, pr] = await Promise.all([api(ruta(u)), api('/api/projects')]);
        acceso = (det.user && Array.isArray(det.user.access)) ? det.user.access : [];
        proyectos = Array.isArray(pr.projects) ? pr.projects : [];
      } catch (e) {
        vaciar(lista);
        lista.appendChild(el('div', { class: 'sv-aviso sv-aviso--error', role: 'alert' }, 'No se pudieron cargar los accesos. ' + (e && e.message ? e.message : ''), ' ',
          el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', on: { click: pintarAccesos } }, 'Reintentar')));
        return;
      }
      vaciar(lista);
      d.limpiarError();
      const conAcceso = new Set(acceso.map((a) => a.project_id));
      lista.appendChild(el('h3', { class: 'sv-subtitulo' }, 'Proyectos con acceso'));
      if (!acceso.length) {
        lista.appendChild(el('p', { class: 'sv-suave' }, 'Todavía no tiene acceso a ningún proyecto.'));
      } else {
        lista.appendChild(el('ul', { class: 'sv-lista-accesos' }, acceso.map((a) => filaAcceso(a))));
      }
      const libres = proyectos.filter((p) => !conAcceso.has(p.id));
      const sProyecto = el('select', { class: 'sv-select', 'aria-label': 'Proyecto' },
        el('option', { value: '' }, libres.length ? 'Elegí un proyecto' : 'No quedan proyectos para otorgar'),
        libres.map((p) => el('option', { value: p.id }, p.name || p.id)));
      const sNivel = el('select', { class: 'sv-select', 'aria-label': 'Nivel de acceso' },
        el('option', { value: 'read' }, NIVELES.read), el('option', { value: 'sign' }, NIVELES.sign));
      const otorgar = el('button', { type: 'button', class: 'sv-btn sv-btn--primario' }, 'Otorgar acceso');
      otorgar.addEventListener('click', async () => {
        d.limpiarError();
        if (!sProyecto.value) { d.error('Elegí un proyecto.', sProyecto); return; }
        otorgar.disabled = true;
        try {
          await llamar(ruta(u, '/access'), 'POST', { project_id: sProyecto.value, access_level: sNivel.value });
          await pintarAccesos();
        } catch (e) { otorgar.disabled = false; aviso(e && e.message ? e.message : 'No se pudo otorgar el acceso.'); }
      });
      if (!libres.length) { sProyecto.disabled = true; sNivel.disabled = true; otorgar.disabled = true; }
      lista.appendChild(el('h3', { class: 'sv-subtitulo' }, 'Otorgar acceso'));
      lista.appendChild(el('div', { class: 'sv-otorgar' }, sProyecto, sNivel, otorgar));
    }

    function filaAcceso(a) {
      const nombre = a.project_name || a.project_id;
      const nivelNuevo = a.access_level === 'sign' ? 'read' : 'sign';
      const acciones = el('div', { class: 'sv-acciones-fila' });
      const normal = () => {
        vaciar(acciones);
        const cambiar = el('button', { type: 'button', class: 'sv-btn sv-btn--secundario', 'aria-label': (nivelNuevo === 'sign' ? 'Pasar a firma' : 'Pasar a lectura') + ': ' + nombre },
          nivelNuevo === 'sign' ? 'Pasar a firma' : 'Pasar a lectura');
        cambiar.addEventListener('click', async () => {
          d.limpiarError(); cambiar.disabled = true;
          try { await llamar(ruta(u, '/access'), 'POST', { project_id: a.project_id, access_level: nivelNuevo }); await pintarAccesos(); }
          catch (e) { cambiar.disabled = false; aviso(e && e.message ? e.message : 'No se pudo cambiar el nivel.'); }
        });
        const revocar = el('button', { type: 'button', class: 'sv-btn sv-btn--peligro', 'aria-label': 'Revocar acceso: ' + nombre }, 'Revocar');
        revocar.addEventListener('click', () => {
          vaciar(acciones);
          const si = el('button', { type: 'button', class: 'sv-btn sv-btn--peligro', 'aria-label': 'Sí, revocar el acceso a ' + nombre }, 'Sí, revocar');
          const no = el('button', { type: 'button', class: 'sv-btn sv-btn--discreto', on: { click: () => { normal(); } } }, 'No');
          si.addEventListener('click', async () => {
            d.limpiarError(); si.disabled = true;
            try { await llamar(ruta(u, '/access/' + encodeURIComponent(a.project_id)), 'DELETE'); await pintarAccesos(); }
            catch (e) { si.disabled = false; aviso(e && e.message ? e.message : 'No se pudo revocar el acceso.'); }
          });
          acciones.append(el('span', { class: 'sv-suave' }, '¿Revocar el acceso?'), si, no);
          si.focus();
        });
        acciones.append(cambiar, revocar);
      };
      normal();
      return el('li', { class: 'sv-acceso' },
        el('div', { class: 'sv-acceso__nombre' },
          el('span', { class: 'sv-fuerte' }, nombre),
          el('span', { class: 'sv-codigo sv-suave' }, a.project_id)),
        el('span', { class: 'sv-pildora ' + (a.access_level === 'sign' ? 'sv-pildora--atencion' : 'sv-pildora--neutro') }, NIVELES[a.access_level] || String(a.access_level)),
        acciones);
    }

    d = crearDialogo(vista, {
      titulo: 'Accesos a proyectos de ' + u.username, ancho: true, textoCancelar: 'Cerrar',
      intro: 'Un cliente solo ve los proyectos a los que tiene acceso.',
      campos: [lista],
      alCerrar: () => cargar(false)
    });
    pintarAccesos();
  }

  buscador.addEventListener('input', pintar);
  filtroRol.addEventListener('change', pintar);
  // Los botones reservados quedan accesibles (aria-disabled) pero no actuan; "Nuevo usuario" tambien.
  await cargar(true);
  return titulo;
}

