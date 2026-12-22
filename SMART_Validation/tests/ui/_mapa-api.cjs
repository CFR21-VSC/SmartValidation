// Ayuda de los e2e de Mapi: arma mapas por la API desde la pagina (misma sesion), sin proveedor. Datos inventados.
const K = ['op', 'paso', 'paso_b', 'campo', 'valor', 'accion_dato', 'fuera_sistema', 'despues_de', 'hasta', 'salidas', 'fuente', 'cita', 'funcion_id', 'motivo'];

function crear(page, pid, prefijo) {
  const base = '/api/projects/' + pid + '/mapeador' + (prefijo || '');
  const llamar = (ruta, cuerpo) => page.evaluate(async ([u, c]) => {
    const r = await fetch(u, c === undefined ? { credentials: 'same-origin' } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, credentials: 'same-origin', body: JSON.stringify(c) });
    return { estado: r.status, ...(await r.json()) };
  }, [base + ruta, cuerpo]);
  // Mapa en linea P1..Pn completo (quien/donde/dato), confirmado; con `cerrar` queda cerrado. `textos[i]` reemplaza el texto del paso i+1.
  async function lineal(n, { cerrar = false, textos = [] } = {}) {
    const ops = [];
    for (let i = 1; i <= n; i++) {
      ops.push({ op: 'agregar_paso', valor: textos[i - 1] || 'Paso ' + i, ...(i > 1 ? { despues_de: 'P' + (i - 1) } : {}) });
      ops.push({ op: 'modificar_paso', paso: 'P' + i, campo: 'quien', valor: 'Calidad' });
      ops.push({ op: 'modificar_paso', paso: 'P' + i, campo: 'donde', valor: 'LIMS', fuera_sistema: false });
      ops.push({ op: 'modificar_paso', paso: 'P' + i, campo: 'dato', valor: 'Dato ' + i, accion_dato: 'crea' });
    }
    ops.push({ op: 'marcar_fin', paso: 'P' + n });
    let rev = 0;
    for (let i = 0; i < ops.length; i += 20) {
      const r = await llamar('/editar', { rev, operaciones: ops.slice(i, i + 20).map((o) => ({ ...o })) });
      if (r.estado !== 200) throw new Error('editar ' + r.estado + ' ' + JSON.stringify(r).slice(0, 200));
      rev = r.rev;
    }
    for (let i = 1; i <= n; i++) {
      const r = await llamar('/confirmar', { rev, paso: 'P' + i, accion: 'paso' });
      if (r.estado !== 200) throw new Error('confirmar ' + r.estado + ' ' + JSON.stringify(r).slice(0, 200));
      rev = r.rev;
    }
    if (cerrar) {
      const r = await llamar('/cerrar', { rev });
      if (r.estado !== 200) throw new Error('cerrar ' + r.estado + ' ' + JSON.stringify(r).slice(0, 200));
      rev = r.rev;
    }
    return rev;
  }
  return { llamar, lineal, estado: () => llamar(prefijo ? '/estado' : '') };
}

module.exports = { crear, K };
