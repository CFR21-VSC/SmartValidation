"""Gasto total de un proyecto en TODOS los agentes (modulo neutral: lo usan Mapi y, al unir las ramas, tambien Reedi).

Funcion pura sobre la conexion de server._get_db(): solo SELECT literales, sin tocar transacciones (nunca ROLLBACK: se
llama dentro de la transaccion serializada de quien reserva). Las tablas opcionales se consultan solo si su modulo dice que
existen (tabla_disponible()), nunca con try/except.
  gastado   = corridas registradas (agent_runs, todos los agentes)
            + lecturas de Reedi cerradas sin corrida (levantamiento y depuracion)
            + gasto de turnos de Mapi cerrados que no llegaron a registrar corrida (corrida_id NULL)
            + reservas del redactor de URS cerradas sin corrida (redactor_urs_reservas, corrida_id NULL)
  reservado = reservas en curso del lector + reservas en curso de Mapi + reservas en curso del redactor de URS
"""
from . import lector_lecturas, mapeador_almacen, redactor_urs_almacen


def gasto_total(db, project_id: str) -> dict:
    gastado = float(db.execute("SELECT COALESCE(SUM(costo_usd), 0) AS s FROM agent_runs WHERE project_id = ?",
                               (project_id,)).fetchone()["s"])
    reservado = 0.0
    if mapeador_almacen.tabla_disponible():
        gastado += float(db.execute(
            "SELECT COALESCE(SUM(COALESCE(costo_usd, 0)), 0) AS s FROM mapeador_turnos WHERE project_id = ? "
            "AND estado <> 'en_curso' AND corrida_id IS NULL", (project_id,)).fetchone()["s"])
        reservado += float(db.execute(
            "SELECT COALESCE(SUM(reserva_usd), 0) AS s FROM mapeador_turnos WHERE project_id = ? AND estado = 'en_curso'",
            (project_id,)).fetchone()["s"])
    if lector_lecturas.tabla_disponible():
        # Lecturas cerradas sin corrida (el levantamiento y la depuración no escriben agent_runs): su costo solo está acá.
        gastado += float(db.execute(
            "SELECT COALESCE(SUM(COALESCE(costo_usd, 0)), 0) AS s FROM lector_lecturas WHERE project_id = ? "
            "AND estado <> 'en_curso' AND corrida_id IS NULL", (project_id,)).fetchone()["s"])
        reservado += float(db.execute(
            "SELECT COALESCE(SUM(reserva_usd), 0) AS s FROM lector_lecturas WHERE project_id = ? AND estado = 'en_curso'",
            (project_id,)).fetchone()["s"])
    if redactor_urs_almacen.tabla_disponible():
        gastado += float(db.execute(
            "SELECT COALESCE(SUM(COALESCE(costo_usd, 0)), 0) AS s FROM redactor_urs_reservas WHERE project_id = ? "
            "AND estado <> 'en_curso' AND corrida_id IS NULL", (project_id,)).fetchone()["s"])
        reservado += float(db.execute(
            "SELECT COALESCE(SUM(reserva_usd), 0) AS s FROM redactor_urs_reservas WHERE project_id = ? AND estado = 'en_curso'",
            (project_id,)).fetchone()["s"])
    return {"gastado_usd": gastado, "reservado_usd": reservado}
