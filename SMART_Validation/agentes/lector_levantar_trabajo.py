"""Trabajador en segundo plano del levantamiento del manual (lector).

Un hilo dentro del proceso, uno a la vez en todo el servidor (la cola es la tabla lector_levantamientos). Por cada bloque:
reserva contra el tope del proyecto (techo del bloque, en el libro lector_lecturas), suelta la conexion, llama al modelo,
vuelve a tomar la conexion, cierra la reserva con el costo real y guarda el avance. Al terminar todos los bloques depura
(si entra en el tope). Nunca imprime ni audita texto del manual ni del modelo: solo codigos, ids y conteos.

Se le inyectan las funciones del servidor (conexion, proveedor, auditoria) para poder probarlo sin servidor.
"""
import threading

from . import config, lector_documentos as ldocs, lector_depuracion as ldep, lector_levantamiento as ll, lector_lecturas
from . import lector_levantamientos as lev_mod

MSG_PROYECTO = "Proyecto no encontrado"


def transaccion_proyecto(db, proj_id, funcion):
    """BEGIN IMMEDIATE + UPDATE de la fila del proyecto (serializa a quienes reservan, tambien en PostgreSQL) + funcion(db) +
    COMMIT; ante cualquier error deshace todo, salvo que el tope rechace la reserva (ahi no se inserto nada y lo que se cerro
    por vencido queda cerrado)."""
    def quieto():
        try:
            db.execute("ROLLBACK")
        except Exception:
            pass
    quieto()
    db.execute("BEGIN IMMEDIATE")
    try:
        if db.execute("UPDATE projects SET updated_at = updated_at WHERE id = ?", (proj_id,)).rowcount == 0:
            raise lector_lecturas.ErrorLectura("sin_acceso", MSG_PROYECTO, estado=404)
        res = funcion(db)
        db.execute("COMMIT")
        return res
    except lector_lecturas.ErrorLectura as e:
        if e.razon == "tope_proyecto":
            try:
                db.execute("COMMIT")
            except Exception:
                quieto()
        else:
            quieto()
        raise
    except BaseException:
        quieto()
        raise


class Trabajador:
    def __init__(self, get_db, release_db, crear_proveedor, auditar, *, espera_s: float = 5.0):
        self._get_db, self._release_db, self._crear_proveedor, self._auditar = get_db, release_db, crear_proveedor, auditar
        self._espera_s = espera_s
        self._evento = threading.Event()
        self._cerrojo = threading.Lock()
        self._hilo = None
        self._parar = False

    # ── hilo ──────────────────────────────────────────────────────────────
    def arrancar(self) -> None:
        with self._cerrojo:
            if self._hilo is not None and self._hilo.is_alive():
                return
            self._parar = False
            self._hilo = threading.Thread(target=self._bucle, name="lector-levantar", daemon=True)
            self._hilo.start()

    def despertar(self) -> None:
        self.arrancar()
        self._evento.set()

    def detener(self, espera_s: float = 5.0) -> None:
        self._parar = True
        self._evento.set()
        h = self._hilo
        if h is not None:
            h.join(espera_s)

    def activo(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def _bucle(self) -> None:
        self._evento.set()    # al arrancar mira la cola una vez
        while not self._parar:
            self._evento.wait(self._espera_s)
            self._evento.clear()
            if self._parar:
                break
            try:
                self.procesar_cola()
            except Exception as e:
                print(f"[LECTOR] Error en el trabajador del levantamiento: {type(e).__name__}")
            finally:
                try:
                    self._release_db()
                except Exception:
                    pass

    def procesar_cola(self) -> int:
        """Corre en orden todo lo que haya en cola (uno por vez). Devuelve cuantos proceso."""
        n = 0
        while not self._parar:
            lev = lev_mod.tomar_siguiente(self._get_db())
            if lev is None:
                break
            self.ejecutar(lev)
            n += 1
        return n

    # ── un levantamiento ──────────────────────────────────────────────────
    def _aud(self, lev, accion, texto):
        try:
            self._auditar(self._get_db(), lev["creado_por"], accion, lev["project_id"], texto)
        except Exception as e:
            print(f"[LECTOR] auditoria pendiente accion={accion} project_id={lev['project_id']} levantamiento={lev['id']} "
                  f"({type(e).__name__})")

    def _reservar(self, db, lev, tipo, clave, paginas, caracteres, reserva):
        tope = lector_lecturas.tope_usd()
        if tope is None:
            raise lector_lecturas.ErrorLectura("tope_mal_configurado", "tope", estado=503)
        return transaccion_proyecto(db, lev["project_id"], lambda d: lector_lecturas.reservar(
            d, lev["project_id"], lev["documento_id"], tipo=tipo, clave=clave, huella_texto=lev["huella_texto"],
            paginas=paginas, caracteres=caracteres, modelo=lev["modelo"], versiones=lev["versiones"], reserva_usd=reserva,
            tope=tope, usuario=lev["creado_por"]))

    @staticmethod
    def _cerrar_libro(db, lectura_id, ok: bool, costo: float, reserva: float):
        try:
            lector_lecturas.cerrar(db, lectura_id, estado="lista" if ok else "fallida", costo_usd=costo, corrida_id=None,
                                   salida=None)
        except Exception as e:
            print(f"[LECTOR] No se pudo cerrar la reserva {lectura_id}: {type(e).__name__}")
            try:
                lector_lecturas.cerrar(db, lectura_id, estado="fallida", costo_usd=reserva, corrida_id=None, salida=None)
            except Exception:
                pass

    def ejecutar(self, lev: dict) -> str:
        """Corre un levantamiento ya en_curso hasta un estado final y lo devuelve. Nunca lanza."""
        lid, pid = lev["id"], lev["project_id"]
        gastado = lev["gastado_usd"]
        try:
            return self._ejecutar(lev)
        except Exception as e:
            print(f"[LECTOR] Error en el levantamiento {lid}: {type(e).__name__}")
            try:
                db = self._get_db()
                for f in db.execute("SELECT id, reserva_usd FROM lector_lecturas WHERE project_id = ? AND estado = 'en_curso' "
                                    "AND tipo IN ('levantamiento', 'depuracion') AND huella_texto = ?",
                                    (pid, lev["huella_texto"])).fetchall():
                    self._cerrar_libro(db, f["id"], False, float(f["reserva_usd"]), float(f["reserva_usd"]))
                actual = lev_mod.obtener(db, pid, lid)
                lev_mod.finalizar(db, lid, estado="parcial" if (actual and actual["bloques_hechos"]) else "error",
                                  error_codigo="interno", gastado_usd=actual["gastado_usd"] if actual else gastado)
            except Exception as e2:
                print(f"[LECTOR] No se pudo cerrar el levantamiento {lid}: {type(e2).__name__}")
            return "error"

    def _ejecutar(self, lev: dict) -> str:
        lid, pid, modelo = lev["id"], lev["project_id"], lev["modelo"]
        db = self._get_db()
        doc = ldocs.obtener(db, pid, lev["documento_id"])
        paginas = lev_mod.cargar_texto(db, lid)
        if doc is None or paginas is None:
            lev_mod.finalizar(db, lid, estado="error", error_codigo="sin_texto", gastado_usd=lev["gastado_usd"])
            return "error"
        codigo = doc["codigo"]
        prev = lev_mod.cargar_resultado(db, pid, lid) or {}
        r = prev.get("resultado") or {"items": [], "alertas": [], "descartados": {}, "citas_incompletas": 0, "leidas": [],
                                      "cobertura": None}
        progreso = list(lev["progreso"])
        leidas = set(r["leidas"])
        cola = ll.tramos([p for p in paginas if p["n"] not in leidas])
        hechos, total = lev["bloques_hechos"], lev["bloques_hechos"] + len(cola)
        gastado = lev["gastado_usd"]
        self._aud(lev, "lector_levantamiento_marcha", f"Levantamiento {lid} del documento {lev['documento_id']} en marcha: "
                                                       f"{len(cola)} bloques por leer, {hechos} ya leídos.")
        try:
            prov = self._crear_proveedor()
        except Exception:
            lev_mod.finalizar(self._get_db(), lid, estado="parcial" if hechos else "error", error_codigo="sin_proveedor",
                              gastado_usd=gastado)
            return "parcial" if hechos else "error"

        final, error = None, None
        for bloque in cola:
            db = self._get_db()
            if lev_mod.hay_cancelacion(db, lid):
                final = "cancelado"
                break
            largo = len(ll._mensaje(codigo, bloque))
            reserva = lector_lecturas.techo_usd(ll.AGENTE, modelo, largo)
            try:
                lectura = self._reservar(db, lev, "levantamiento", f"{lid}:{len(progreso)}:{bloque[0]['n']}:{ahora_id()}",
                                         [p["n"] for p in bloque], sum(len(p["texto"]) for p in bloque), reserva)
            except lector_lecturas.ErrorLectura as e:
                if e.razon == "tope_proyecto":
                    final = "tope"
                elif e.razon == "sin_acceso":
                    return "error"     # el proyecto se borro: las filas se fueron con el
                else:
                    final, error = ("parcial" if hechos else "error"), e.razon
                break
            self._release_db()          # PostgreSQL: la conexion no queda retenida durante la espera al modelo
            try:
                res = ll.levantar(codigo, bloque, prov, modelo=modelo)
            except Exception:
                db = self._get_db()
                self._cerrar_libro(db, lectura, False, reserva, reserva)
                raise
            db = self._get_db()
            costo = float(res["uso"].get("costo_usd") or 0.0)
            ok = res["resultado"] == "levantado"
            self._cerrar_libro(db, lectura, ok, costo, reserva)
            gastado = round(gastado + costo, 6)
            for k, it in enumerate(res["items"]):
                r["items"].append({**it, "pos": len(r["items"]) + k})
            r["alertas"].extend(res["alertas"])
            for m, n in res["descartados"].items():
                r["descartados"][m] = r["descartados"].get(m, 0) + n
            r["citas_incompletas"] += res["citas_incompletas"]
            leidas.update(res["cobertura"]["leidas"])
            for b in res["cobertura"]["bloques"]:
                progreso.append({**b, "indice": len(progreso) + 1})
            if ok:
                hechos += 1
            total = max(total, hechos + 0)
            r["leidas"] = sorted(leidas)
            items_unidos = ll.unir([dict(i) for i in r["items"]])
            r["cobertura"] = ll.cobertura(paginas, items_unidos, leidas, progreso)
            lev_mod.guardar_avance(db, lid, bloques_total=max(total, hechos), bloques_hechos=hechos, gastado_usd=gastado,
                                   progreso=progreso, resultado=r)
            if not ok:
                error = (res.get("error") or {}).get("codigo") or "otro"
                final = "parcial" if leidas else "error"
                break

        db = self._get_db()
        if final is None and lev_mod.hay_cancelacion(db, lid):
            final = "cancelado"
        dep = None
        if final is None:
            dep, costo_dep = self._depurar(lev, codigo, r, prov)
            gastado = round(gastado + costo_dep, 6)
            final = "listo"
            db = self._get_db()
        lev_mod.finalizar(db, lid, estado=final, error_codigo=error, gastado_usd=gastado, depuracion=dep)
        items_n = len(lev_mod.items_de({"resultado": r, "depuracion": dep}))
        self._aud(lev, "lector_levantamiento_fin",
                  f"Levantamiento {lid} del documento {lev['documento_id']}: {final}"
                  f"{f' (motivo: {error})' if error else ''}. Bloques {hechos}/{max(total, hechos)}, ítems {items_n}, "
                  f"depuración {(dep or {}).get('resultado') or '-'}, costo USD {gastado}.")
        return final

    def _depurar(self, lev, codigo, r, prov):
        """Una llamada, con su reserva. Devuelve (depuracion_guardable, costo). Si falla o no entra en el tope, queda el
        resultado sin depurar (nunca se pierde lo levantado)."""
        modelo = lev["modelo"]
        items = [{**it, "clave": lev_mod.clave_item(it)} for it in ll.unir([dict(i) for i in r["items"]])]
        if not items:
            return {"resultado": "sin_depurar", "error": {"codigo": "sin_items"}, "agrupados": None}, 0.0

        def sin(codigo_error, uso=None):
            return {"resultado": "sin_depurar", "error": {"codigo": codigo_error}, "agrupados": None,
                    "uso": uso}, float((uso or {}).get("costo_usd") or 0.0)
        try:
            est = ldep.estimar(codigo, items, modelo)
        except ValueError:
            return sin("items")
        if not est["admitida"]:
            return sin("lista_larga")
        db = self._get_db()
        try:
            lectura = self._reservar(db, lev, "depuracion", f"{lev['id']}:dep:{ahora_id()}", [], est["caracteres"],
                                     est["techo_usd"])
        except lector_lecturas.ErrorLectura as e:
            return sin("tope" if e.razon == "tope_proyecto" else e.razon)
        self._release_db()
        try:
            res = ldep.depurar(codigo, items, prov, modelo=modelo)
        except Exception:
            db = self._get_db()
            self._cerrar_libro(db, lectura, False, est["techo_usd"], est["techo_usd"])
            return sin("interno")
        db = self._get_db()
        costo = float(res["uso"].get("costo_usd") or 0.0)
        self._cerrar_libro(db, lectura, res["resultado"] == "depurado", costo, est["techo_usd"])
        if res["resultado"] != "depurado":
            return sin((res.get("error") or {}).get("codigo") or "otro", res["uso"])
        return res, costo


def ahora_id() -> str:
    """Parte distinta en cada clave del libro (la clave es unica por reserva abierta)."""
    import uuid
    return uuid.uuid4().hex[:12]
