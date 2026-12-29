"""Trabajador en segundo plano del levantamiento del manual (lector).

Un hilo dentro del proceso, uno a la vez en todo el servidor (la cola es la tabla lector_levantamientos). Por cada bloque:
reserva contra el tope del proyecto (techo del bloque, en el libro lector_lecturas), suelta la conexion, llama al modelo,
vuelve a tomar la conexion, cierra la reserva con el costo real y guarda el avance. Al terminar todos los bloques depura
(si entra en el tope). Nunca imprime ni audita texto del manual ni del modelo: solo codigos, ids y conteos.

Se le inyectan las funciones del servidor (conexion, proveedor, auditoria) para poder probarlo sin servidor.
"""
import threading
import time
import uuid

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


class _ProveedorLatido:
    """Envuelve al proveedor: antes de CADA intento al modelo marca que el trabajo sigue vivo (latido del levantamiento y de
    su reserva del libro), asi un bloque largo con reintentos no se confunde con uno colgado."""

    def __init__(self, proveedor, latir):
        self._prov, self._latir = proveedor, latir

    def __getattr__(self, nombre):
        return getattr(self._prov, nombre)

    def pedir(self, **kw):
        self._latir()
        return self._prov.pedir(**kw)


_EPS = 1e-6
CODIGOS_SIN_COSTO = ("conexion", "otro")   # un llamado que fallo asi puede haberse cursado igual: se cobra la reserva


def costo_con_reserva(costo: float, resultado: str, codigo, reserva: float) -> float:
    """Regla comun a Reedi, los redactores y Mapi: una llamada fallida por conexion u otro error, sin uso informado, no se da por gratis
    (no hay forma de saber si el proveedor la curso): se cobra la reserva entera. El tope no cobra reserva."""
    return reserva if costo <= 0 and resultado != "tope" and codigo in CODIGOS_SIN_COSTO else costo


class Trabajador:
    def __init__(self, get_db, release_db, crear_proveedor, auditar, *, espera_s: float = 300.0, tomar_lugar=None,
                 soltar_lugar=None, espera_lugar_s: float = 0.5, consentimiento_vigente=None):
        # consentimiento_vigente(db, pid) -> bool: se mira antes de CADA llamada al modelo; sin el, el trabajo queda parcial.
        self._consentimiento = consentimiento_vigente or (lambda db, pid: False)      # falla cerrado
        self._get_db, self._release_db, self._crear_proveedor, self._auditar = get_db, release_db, crear_proveedor, auditar
        self._espera_s = espera_s
        self._tomar_lugar = tomar_lugar or (lambda: True)       # lugar entre las llamadas simultaneas al modelo del servidor
        self._soltar_lugar = soltar_lugar or (lambda: None)
        self._espera_lugar_s = espera_lugar_s
        self._evento = threading.Event()
        self._cerrojo = threading.Lock()
        self._hilo = None
        self._parar = False
        self._duenio = uuid.uuid4().hex      # token de este proceso: marca las filas que el trabajador tiene en curso
        self._ultimo_mantenimiento = 0.0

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
        # Sin cola no consulta: duerme hasta que `despertar` (iniciar/reanudar) lo llame; el plazo largo solo cubre un
        # despertar perdido y el mantenimiento (textos vencidos).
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
                self._evento.set()   # se reintenta en la vuelta siguiente (p. ej. un cierre que fallo)
                time.sleep(min(5.0, self._espera_s))
            finally:
                try:
                    self._release_db()
                except Exception:
                    pass

    def procesar_cola(self) -> int:
        """Corre en orden todo lo que haya en cola (uno por vez). Devuelve cuantos proceso."""
        n = 0
        self._limpiar_restos()
        self._mantenimiento()
        while not self._parar:
            lev = lev_mod.tomar_siguiente(self._get_db(), self._duenio)
            if lev is None:
                break
            self.ejecutar(lev)
            n += 1
        return n

    def _mantenimiento(self) -> None:
        """Una vez cada diez minutos: borra el texto que ya no corresponde y el de lo que quedo a medias hace mas de 7 dias."""
        if time.monotonic() - self._ultimo_mantenimiento < 600 and self._ultimo_mantenimiento:
            return
        self._ultimo_mantenimiento = time.monotonic()
        try:
            lev_mod.purgar_textos(self._get_db())
            for lid, pid in lev_mod.vencer_textos(self._get_db()):
                self._auditar(self._get_db(), "sistema", "lector_levantamiento_texto_vencido", pid,
                              f"Levantamiento {lid}: se borró el texto guardado (más de 7 días sin continuar).")
        except Exception as e:
            print(f"[LECTOR] mantenimiento del levantamiento ({type(e).__name__})")

    def _limpiar_restos(self) -> None:
        """Un en_curso con mi token y sin nada corriendo es un cierre que fallo: se vuelve a intentar cerrarlo."""
        for lev in lev_mod.en_curso_de(self._get_db(), self._duenio):
            if lev is not None:
                self._cerrar_roto(lev)

    # ── un levantamiento ──────────────────────────────────────────────────
    def _aud(self, lev, accion, texto):
        try:
            self._auditar(self._get_db(), lev_mod.usuario_de(lev), accion, lev["project_id"], texto)
        except Exception as e:
            print(f"[LECTOR] auditoria pendiente accion={accion} project_id={lev['project_id']} levantamiento={lev['id']} "
                  f"({type(e).__name__})")

    def _barridas(self, lev, barridas):
        if barridas:
            self._aud(lev, "lector_levantamiento_barrido",
                      f"Levantamiento {lev['id']}: {len(barridas)} reserva(s) vencida(s) cerrada(s) al reservar, "
                      f"USD {round(sum(m for _i, m in barridas), 6)} cobrados (ids {', '.join(i for i, _m in barridas)}).")

    def _reservar(self, db, lev, tipo, clave, paginas, caracteres, reserva, barridas=None):
        tope = lector_lecturas.tope_usd()
        if tope is None:
            raise lector_lecturas.ErrorLectura("tope_mal_configurado", "tope", estado=503)
        return transaccion_proyecto(db, lev["project_id"], lambda d: lector_lecturas.reservar(
            d, lev["project_id"], lev["documento_id"], tipo=tipo, clave=clave, huella_texto=lev["huella_texto"],
            paginas=paginas, caracteres=caracteres, modelo=lev["modelo"], versiones=lev["versiones"], reserva_usd=reserva,
            tope=tope, usuario=lev_mod.usuario_de(lev), barridas=barridas))

    def _cerrar_libro(self, lev, db, lectura_id, ok: bool, costo: float, reserva: float):
        try:
            cerrada = lector_lecturas.cerrar(db, lectura_id, estado="lista" if ok else "fallida", costo_usd=costo,
                                             corrida_id=None, salida=None)
            if not cerrada and costo > reserva + _EPS:
                # la reserva ya estaba cerrada (vencida) cobrando solo la reserva: se anota lo que faltaba
                self._aud(lev, "lector_levantamiento_diferencia",
                          f"Levantamiento {lev['id']}: la reserva {lectura_id} ya estaba cerrada; costo real USD {round(costo, 6)}, "
                          f"reserva USD {round(reserva, 6)}, diferencia USD {round(costo - reserva, 6)}.")
        except Exception as e:
            print(f"[LECTOR] No se pudo cerrar la reserva {lectura_id}: {type(e).__name__}")
            try:
                lector_lecturas.cerrar(db, lectura_id, estado="fallida", costo_usd=reserva, corrida_id=None, salida=None)
            except Exception:
                pass

    def _latir(self, lid, lectura):
        try:
            db = self._get_db()
            lev_mod.latido(db, lid, self._duenio)
            lev_mod.refrescar_reserva(db, lectura)
        except Exception:
            pass
        finally:
            try:
                self._release_db()
            except Exception:
                pass

    def _lugar(self, lid) -> str:
        """Espera (sin reservar nada) a que haya lugar entre las llamadas simultaneas al modelo del servidor. Devuelve
        'ok', 'cancelar', 'perdido' o 'parar'."""
        while not self._parar:
            sit = lev_mod.situacion(self._get_db(), lid, self._duenio)
            if sit != "sigo":
                return sit
            if self._tomar_lugar():
                return "ok"
            lev_mod.latido(self._get_db(), lid, self._duenio)
            time.sleep(self._espera_lugar_s)
        return "parar"

    def _cerrar_roto(self, lev) -> None:
        """Cierra lo que quedo abierto de un levantamiento que fallo: reservas del libro (cobrando la reserva) y la fila."""
        lid, pid = lev["id"], lev["project_id"]
        db = self._get_db()
        for f in db.execute("SELECT id, reserva_usd FROM lector_lecturas WHERE project_id = ? AND estado = 'en_curso' "
                            "AND tipo IN ('levantamiento', 'depuracion') AND huella_texto = ?",
                            (pid, lev["huella_texto"])).fetchall():
            self._cerrar_libro(lev, db, f["id"], False, float(f["reserva_usd"]), float(f["reserva_usd"]))
        actual = lev_mod.obtener(db, pid, lid)
        lev_mod.finalizar(db, lid, estado="parcial" if (actual and actual["bloques_hechos"]) else "error",
                          error_codigo="interno", gastado_usd=actual["gastado_usd"] if actual else lev["gastado_usd"],
                          duenio=self._duenio)

    def ejecutar(self, lev: dict) -> str:
        """Corre un levantamiento ya en_curso hasta un estado final y lo devuelve. Nunca lanza. Si no puede cerrarlo, la fila
        queda con mi token y la vuelta siguiente del bucle vuelve a intentarlo."""
        lid = lev["id"]
        try:
            return self._ejecutar(lev)
        except Exception as e:
            print(f"[LECTOR] Error en el levantamiento {lid}: {type(e).__name__}")
            try:
                self._cerrar_roto(lev)
            except Exception as e2:
                print(f"[LECTOR] No se pudo cerrar el levantamiento {lid}: {type(e2).__name__} (se reintenta)")
                self._evento.set()
            return "error"

    def _ejecutar(self, lev: dict) -> str:
        lid, pid, modelo = lev["id"], lev["project_id"], lev["modelo"]
        db = self._get_db()
        doc = ldocs.obtener(db, pid, lev["documento_id"])
        paginas = lev_mod.cargar_texto(db, lid)
        if doc is None or paginas is None:
            lev_mod.finalizar(db, lid, estado="error", error_codigo="sin_texto", gastado_usd=lev["gastado_usd"], duenio=self._duenio)
            return "error"
        codigo = doc["codigo"]
        prev = lev_mod.cargar_resultado(db, pid, lid) or {}
        r = prev.get("resultado") or {"items": [], "alertas": [], "descartados": {}, "citas_incompletas": 0, "leidas": [],
                                      "cobertura": None}
        progreso = list(lev["progreso"])
        leidas = set(r["leidas"])
        cola = ll.tramos([p for p in paginas if p["n"] not in leidas])
        hechos, total = lev["bloques_hechos"], lev["bloques_hechos"] + len(cola)
        gastado, techo = lev["gastado_usd"], lev["techo_usd"]
        self._aud(lev, "lector_levantamiento_marcha", f"Levantamiento {lid} del documento {lev['documento_id']} en marcha: "
                                                       f"{len(cola)} bloques por leer, {hechos} ya leídos.")
        try:
            prov = self._crear_proveedor()
        except Exception:
            lev_mod.finalizar(self._get_db(), lid, estado="parcial" if hechos else "error", error_codigo="sin_proveedor",
                              gastado_usd=gastado, duenio=self._duenio)
            return "parcial" if hechos else "error"

        final, error = None, None
        for bloque in cola:
            db = self._get_db()
            sit = lev_mod.situacion(db, lid, self._duenio)
            if sit == "perdido":
                return "perdido"
            if sit == "cancelar":
                final = "cancelado"
                break
            if not self._consentimiento(db, pid):      # consentimiento retirado a mitad del trabajo: no sale nada mas
                final, error = ("parcial" if hechos else "error"), "sin_consentimiento"
                break
            largo = len(ll._mensaje(codigo, bloque))
            reserva = lector_lecturas.techo_usd(ll.AGENTE, modelo, largo)
            if gastado + reserva > techo + _EPS:      # lo que la persona confirmo como maximo no se pasa
                final, error = "tope", "maximo"
                break
            lugar = self._lugar(lid)
            if lugar == "perdido" or lugar == "parar":
                return lugar
            if lugar == "cancelar":
                final = "cancelado"
                break
            if not self._consentimiento(self._get_db(), pid):      # se vuelve a mirar: pudo retirarse mientras esperaba lugar
                self._soltar_lugar()
                final, error = ("parcial" if hechos else "error"), "sin_consentimiento"
                break
            barridas = []
            try:
                lectura = self._reservar(self._get_db(), lev, "levantamiento",
                                         f"{lid}:{len(progreso)}:{bloque[0]['n']}:{ahora_id()}",
                                         [p["n"] for p in bloque], sum(len(p["texto"]) for p in bloque), reserva, barridas)
            except lector_lecturas.ErrorLectura as e:
                self._soltar_lugar()
                if e.razon == "tope_proyecto":
                    final = "tope"
                elif e.razon == "sin_acceso":
                    return "error"     # el proyecto se borro: las filas se fueron con el
                else:
                    final, error = ("parcial" if hechos else "error"), e.razon
                break
            except BaseException:
                self._soltar_lugar()
                raise
            self._barridas(lev, barridas)
            self._release_db()          # PostgreSQL: la conexion no queda retenida durante la espera al modelo
            try:
                try:
                    res = ll.levantar(codigo, bloque, _ProveedorLatido(prov, lambda: self._latir(lid, lectura)), modelo=modelo,
                                      tope_usd=reserva)
                finally:
                    self._soltar_lugar()
            except Exception:
                self._cerrar_libro(lev, self._get_db(), lectura, False, reserva, reserva)
                raise
            db = self._get_db()
            costo = float(res["uso"].get("costo_usd") or 0.0)
            ok = res["resultado"] == "levantado"
            cod = (res.get("error") or {}).get("codigo") or "otro"
            if not ok:
                costo = costo_con_reserva(costo, res["resultado"], cod, reserva)      # sin uso informado no se da por gratis
            self._cerrar_libro(lev, db, lectura, ok, costo, reserva)
            gastado = round(gastado + costo, 6)
            base = len(r["items"])
            for k, it in enumerate(res["items"]):
                r["items"].append({**it, "pos": base + k})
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
            if not lev_mod.guardar_avance(db, lid, bloques_total=max(total, hechos), bloques_hechos=hechos, gastado_usd=gastado,
                                          progreso=progreso, resultado=r, duenio=self._duenio):
                return "perdido"        # la fila ya no es mia (cancelada, vencida o reiniciada): no se sigue gastando
            if not ok:
                if res["resultado"] == "tope":
                    error, final = "tope_bloque", "parcial"
                else:
                    error = cod
                    final = "parcial" if leidas else "error"
                break

        db = self._get_db()
        sit = lev_mod.situacion(db, lid, self._duenio)
        if sit == "perdido":
            return "perdido"
        if final is None and sit == "cancelar":
            final = "cancelado"
        dep = None
        if final is None and not self._consentimiento(db, pid):
            final, error = "parcial", "sin_consentimiento"
        if final is None:
            dep, costo_dep = self._depurar(lev, codigo, r, prov, gastado, techo)
            gastado = round(gastado + costo_dep, 6)
            db = self._get_db()
            sit = lev_mod.situacion(db, lid, self._duenio)
            if sit == "perdido":
                return "perdido"
            final = "cancelado" if sit == "cancelar" else "listo"
        if not lev_mod.finalizar(db, lid, estado=final, error_codigo=error, gastado_usd=gastado, depuracion=dep,
                                 duenio=self._duenio):
            return "perdido"
        items_n = len(lev_mod.items_de({"resultado": r, "depuracion": dep}))
        self._aud(lev, "lector_levantamiento_fin",
                  f"Levantamiento {lid} del documento {lev['documento_id']}: {final}"
                  f"{f' (motivo: {error})' if error else ''}. Bloques {hechos}/{max(total, hechos)}, ítems {items_n}, "
                  f"depuración {(dep or {}).get('resultado') or '-'}, costo USD {gastado}.")
        return final

    def _depurar(self, lev, codigo, r, prov, gastado, techo):
        """Una llamada, con su reserva. Devuelve (depuracion_guardable, costo). Si falla o no entra en el tope, queda el
        resultado sin depurar (nunca se pierde lo levantado)."""
        modelo, lid = lev["modelo"], lev["id"]
        unidos = ll.unir([dict(i) for i in r["items"]])
        items = [{**it, "clave": lev_mod.clave_item(it)} for it in unidos]
        if not items:
            return {"resultado": "sin_depurar", "error": {"codigo": "sin_items"}, "agrupados": None}, 0.0

        def sin(codigo_error, uso=None, costo=None):
            return {"resultado": "sin_depurar", "error": {"codigo": codigo_error}, "agrupados": None,
                    "uso": uso}, float((uso or {}).get("costo_usd") or 0.0) if costo is None else costo
        try:
            est = ldep.estimar(codigo, items, modelo)
        except ValueError:
            return sin("items")
        if not est["admitida"]:
            return sin("lista_larga")
        if gastado + est["techo_usd"] > techo + _EPS:
            return sin("tope")
        lugar = self._lugar(lid)
        if lugar != "ok":
            return sin("tope")      # sin lugar para llamar (cancelado o perdido): el que sigue lo resuelve
        barridas = []
        try:
            lectura = self._reservar(self._get_db(), lev, "depuracion", f"{lid}:dep:{ahora_id()}", [], est["caracteres"],
                                     est["techo_usd"], barridas)
        except lector_lecturas.ErrorLectura as e:
            self._soltar_lugar()
            return sin("tope" if e.razon == "tope_proyecto" else e.razon)
        except BaseException:
            self._soltar_lugar()
            raise
        self._barridas(lev, barridas)
        self._release_db()
        try:
            try:
                res = ldep.depurar(codigo, items, _ProveedorLatido(prov, lambda: self._latir(lid, lectura)), modelo=modelo,
                                   tope_usd=est["techo_usd"])
            finally:
                self._soltar_lugar()
        except Exception:
            self._cerrar_libro(lev, self._get_db(), lectura, False, est["techo_usd"], est["techo_usd"])
            return sin("interno", costo=est["techo_usd"])
        db = self._get_db()
        costo = float(res["uso"].get("costo_usd") or 0.0)
        bien = res["resultado"] == "depurado"
        cod = (res.get("error") or {}).get("codigo") or "otro"
        if not bien and costo <= 0 and cod in CODIGOS_SIN_COSTO:
            costo = est["techo_usd"]
        self._cerrar_libro(lev, db, lectura, bien, costo, est["techo_usd"])
        if not bien:
            return sin(cod, res["uso"], costo)
        # Que ítem absorbió a cuál (por clave estable): las decisiones de los absorbidos pasan al que queda.
        clave_de = {i["id"]: i["clave"] for i in items}
        absorbidos = {}
        for it in res["items"]:
            for ap in it.get("apariciones") or []:
                if ap["id"] != it["id"] and ap["id"] in clave_de and clave_de[ap["id"]] != it.get("clave"):
                    absorbidos[clave_de[ap["id"]]] = it["clave"]
        return {**res, "absorbidos": absorbidos}, costo


def ahora_id() -> str:
    """Parte distinta en cada clave del libro (la clave es unica por reserva abierta)."""
    return uuid.uuid4().hex[:12]
