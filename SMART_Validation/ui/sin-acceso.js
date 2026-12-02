// Pagina /sin-acceso.html: unica accion, cerrar la sesion y volver al login. Sin datos del usuario ni de proyectos.
document.getElementById('cerrar-sesion').addEventListener('click', async () => {
  try {
    await fetch('/auth/logout', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' }, body: '{}'
    });
  } catch (_) { /* igual se va al login */ }
  location.replace('/login.html');
});
