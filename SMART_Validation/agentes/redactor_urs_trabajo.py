"""Trabajador en segundo plano del redactor de URS.

Un hilo dentro del proceso, uno a la vez en todo el servidor (la cola es la tabla redactor_urs_trabajos). Por cada tanda: mira que
siga vigente (cancelacion, consentimiento, fuentes sin cambios, maximo confirmado), reserva contra el tope del proyecto (libro
propio, sumado al tope compartido), suelta la conexion, llama al modelo, vuelve a tomar la conexion, registra la corrida, cierra
la reserva con el costo real y guarda las propuestas y el avance. Las tandas ya hechas no se repiten al reanudar.
Nunca imprime ni audita texto de las fuentes ni del modelo: solo codigos, ids y conteos.

Se le inyectan las funciones del servidor (conexion, proveedor, auditoria, lectura de fuentes, consentimiento) para poder probarlo
sin servidor.
"""
import threading
import time
import uuid

from . import bitacora, lector_lecturas, redactor_urs_almacen as alm, redactor_urs_documento as doc
from . import redactor_urs_fuentes as fu, redactor_urs_modelo as mod
from .lector_levantar_trabajo import CODIGOS_SIN_COSTO, _ProveedorLatido, transaccion_proyecto

_EPS = 1e-6


class Trabajador:
    def __init__(self, get_db, release_db, crear_proveedor, auditar, leer_fuentes, consentimiento_vigente, *, espera_s: float = 300.0,
                 tomar_lugar=None, soltar_lugar=None, espera_lugar_s: float = 0.5):
        self._get_db, self._release_db, self._crear_proveedor, self._auditar = get_db, release_db, crear_proveedor, auditar
        self._leer_fuentes, self._consentimiento = leer_fuentes, consentimiento_vigente
        self._espera_s = espera_s
        self._tomar_lugar = tomar_lugar or (lambda: True)       # lugar entre las llamadas simultaneas al modelo del servidor
        self._soltar_lugar = soltar_lugar or (lambda: None)
        self._espera_lugar_s = espera_lugar_s
        self._evento = threading.Event()
        self._cerrojo = threading.Lock()
        self._hilo = None
        self._parar = False
        self._duenio = uuid.uuid4().hex      # token de este proceso: marca las filas que el trabajador tiene en curso

    # ── hilo ──────────────────────────────────────────────────────────────
    def arrancar(self) -> None:
        with self._cerrojo:
            if self._hilo is not None and self._hilo.is_alive():
                return
            self._parar = False
            self._hilo = threading.Thread(target=self._bucle, name="redactor-urs", daemon=True)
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
                print(f"[REDACTOR-URS] Error en el trabajador: {type(e).__name__}")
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
        while not self._parar:
            trabajo = alm.tomar_siguiente(self._get_db(), self._duenio)
            if trabajo is None:
                break
            self.ejecutar(trabajo)
            n += 1
        return n

    def _limpiar_restos(self) -> None:
        """Un en_curso con mi token y sin nada corriendo es un cierre que fallo: se vuelve a intentar cerrarlo."""
        for t in alm.en_curso_de(self._get_db(), self._duenio):
            if t is not None:
                self._cerrar_roto(t)

    # ── un trabajo ────────────────────────────────────────────────────────
    def _aud(self, trabajo, accion, texto):
        try:
            self._auditar(self._get_db(), alm.usuario_de(trabajo), accion, trabajo["project_id"], texto)
        except Exception as e:
            print(f"[REDACTOR-URS] auditoria pendiente accion={accion} project_id={trabajo['project_id']} trabajo={trabajo['id']} "
                  f"({type(e).__name__})")

    def _barridas(self, trabajo, barridas):
        if barridas:
            self._aud(trabajo, "redactor_urs_barrido",
                      f"Trabajo {trabajo['id']}: {len(barridas)} reserva(s) vencida(s) cerrada(s) al reservar, "
                      f"USD {round(sum(m for _i, m in barridas), 6)} cobrados (ids {', '.join(i for i, _m in barridas)}).")

    def _cerrar_libro(self, trabajo, db, reserva_id, ok: bool, costo: float, reserva: float, corrida_id=None):
        try:
            cerrada = alm.cerrar_reserva(db, reserva_id, estado="lista" if ok else "fallida", costo_usd=costo, corrida_id=corrida_id)
            if not cerrada and costo > reserva + _EPS:
                # la reserva ya estaba cerrada (vencida) cobrando solo la reserva: se anota lo que faltaba
                self._aud(trabajo, "redactor_urs_diferencia",
                          f"Trabajo {trabajo['id']}: la reserva {reserva_id} ya estaba cerrada; costo real USD {round(costo, 6)}, "
                          f"reserva USD {round(reserva, 6)}, diferencia USD {round(costo - reserva, 6)}.")
        except Exception as e:
            print(f"[REDACTOR-URS] No se pudo cerrar la reserva {reserva_id}: {type(e).__name__}")
            try:
                alm.cerrar_reserva(db, reserva_id, estado="fallida", costo_usd=reserva)
            except Exception:
                pass

    def _latir(self, tid, reserva_id):
        try:
            db = self._get_db()
            alm.latido(db, tid, self._duenio)
            alm.refrescar_reserva(db, reserva_id)
        except Exception:
            pass
        finally:
            try:
                self._release_db()
            except Exception:
                pass

    def _lugar(self, tid) -> str:
        """Espera (sin reservar nada) a que haya lugar entre las llamadas simultaneas al modelo del servidor. Devuelve
        'ok', 'cancelar', 'perdido' o 'parar'."""
        while not self._parar:
            sit = alm.situacion(self._get_db(), tid, self._duenio)
            if sit != "sigo":
                return sit
            if self._tomar_lugar():
                return "ok"
            alm.latido(self._get_db(), tid, self._duenio)
            time.sleep(self._espera_lugar_s)
        return "parar"

    def _cerrar_roto(self, trabajo) -> None:
        """Cierra lo que quedo abierto de un trabajo que fallo: reservas del libro (cobrando la reserva) y la fila."""
        tid, pid = trabajo["id"], trabajo["project_id"]
        db = self._get_db()
        for rid, monto in alm.reservas_abiertas(db, pid, tid):
            self._cerrar_libro(trabajo, db, rid, False, monto, monto)
        actual = alm.obtener(db, pid, tid)
        alm.finalizar(db, tid, estado="parcial" if (actual and actual["tandas_hechas"]) else "error", error_codigo="interno",
                      gastado_usd=actual["gastado_usd"] if actual else trabajo["gastado_usd"], duenio=self._duenio)

    def ejecutar(self, trabajo: dict) -> str:
        """Corre un trabajo ya en_curso hasta un estado final y lo devuelve. Nunca lanza. Si no puede cerrarlo, la fila queda con
        mi token y la vuelta siguiente del bucle vuelve a intentarlo."""
        tid = trabajo["id"]
        try:
            return self._ejecutar(trabajo)
        except Exception as e:
            print(f"[REDACTOR-URS] Error en el trabajo {tid}: {type(e).__name__}")
            try:
                self._cerrar_roto(trabajo)
            except Exception as e2:
                print(f"[REDACTOR-URS] No se pudo cerrar el trabajo {tid}: {type(e2).__name__} (se reintenta)")
                self._evento.set()
            return "error"

    def _ejecutar(self, trabajo: dict) -> str:
        tid, pid, modelo = trabajo["id"], trabajo["project_id"], trabajo["modelo"]
        progreso = list(trabajo["progreso"])
        descartados = dict(trabajo["descartados"])
        hechas = {p["tanda"] for p in progreso if p.get("resultado") == "redactado"}
        gastado, techo = trabajo["gastado_usd"], trabajo["techo_usd"]
        pendientes = [t for t in trabajo["plan"] if t["id"] not in hechas]
        existentes_texto = [e["texto"] for t in trabajo["plan"] for e in t.get("existentes") or [] if isinstance(e.get("texto"), str)]
        self._aud(trabajo, "redactor_urs_marcha", f"Trabajo {tid} en marcha: {len(pendientes)} tandas por redactar, {len(hechas)} ya hechas.")
        try:
            prov = self._crear_proveedor()
        except Exception:
            alm.finalizar(self._get_db(), tid, estado="parcial" if hechas else "error", error_codigo="sin_proveedor",
                          gastado_usd=gastado, duenio=self._duenio)
            return "parcial" if hechas else "error"

        final, error = None, None
        for tanda in pendientes:
            db = self._get_db()
            sit = alm.situacion(db, tid, self._duenio)
            if sit == "perdido":
                return "perdido"
            if sit == "cancelar":
                final = "cancelado"
                break
            if not self._consentimiento(db, pid):
                final, error = "parcial", "sin_consentimiento"
                break
            fuentes = self._leer_fuentes(db, pid)
            if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
                final, error = "parcial", "fuentes_cambiaron"
                break
            paquete = fuentes["paquete"]
            mensaje = mod.mensaje_usuario(tanda, paquete)
            reserva = lector_lecturas.techo_usd(mod.AGENTE, modelo, len(mensaje))
            if gastado + reserva > techo + _EPS:      # lo que la persona confirmo como maximo no se pasa
                final, error = "tope", "maximo"
                break
            lugar = self._lugar(tid)
            if lugar in ("perdido", "parar"):
                return lugar
            if lugar == "cancelar":
                final = "cancelado"
                break
            if not self._consentimiento(self._get_db(), pid):       # se vuelve a mirar: pudo retirarse mientras esperaba lugar
                self._soltar_lugar()
                final, error = "parcial", "sin_consentimiento"
                break
            tope = lector_lecturas.tope_usd()
            barridas = []
            try:
                if tope is None:
                    raise lector_lecturas.ErrorLectura("tope_mal_configurado", "tope", estado=503)
                n = alm.reservas_de_tanda(db, pid, tid, tanda["id"]) + 1
                reserva_id = transaccion_proyecto(db, pid, lambda d: alm.reservar(
                    d, pid, tid, clave=f"{tid}:{tanda['id']}:{n}", reserva_usd=reserva, tope=tope, usuario=alm.usuario_de(trabajo),
                    barridas=barridas))
            except lector_lecturas.ErrorLectura as e:
                self._soltar_lugar()
                if e.razon == "sin_acceso":
                    return "error"     # el proyecto se borro: las filas se fueron con el
                if e.razon == "tope_proyecto":
                    final, error = "tope", "tope_proyecto"
                else:
                    final, error = ("parcial" if hechas else "error"), e.razon
                break
            except alm.ErrorRedactor as e:
                self._soltar_lugar()
                final, error = ("parcial" if hechas else "error"), e.razon
                break
            except BaseException:
                self._soltar_lugar()
                raise
            self._barridas(trabajo, barridas)
            self._release_db()          # PostgreSQL: la conexion no queda retenida durante la espera al modelo
            try:
                try:
                    res = mod.redactar_tanda(tanda, paquete, _ProveedorLatido(prov, lambda: self._latir(tid, reserva_id)),
                                             modelo=modelo, tope_usd=reserva)
                finally:
                    self._soltar_lugar()
            except Exception:
                self._cerrar_libro(trabajo, self._get_db(), reserva_id, False, reserva, reserva)
                raise
            db = self._get_db()          # la conexion de antes no se reutiliza
            costo = float(res["uso"].get("costo_usd") or 0.0)
            ok = res["resultado"] == "redactado"
            if ok:
                # pasada global: contra lo ya propuesto en las otras tandas y contra todo el URS existente (no solo el del grupo)
                previos = [f["texto"] for f in alm.filas_de(db, tid) if f["tanda"] != tanda["id"] and f["estado"] != "descartado"]
                res["requisitos"], extra = mod.descartar_repetidos(res["requisitos"], previos, existentes_texto)
                res["descartados"] = dict(res["descartados"])
                for motivo, k in extra.items():
                    res["descartados"][motivo] = res["descartados"].get(motivo, 0) + k
            cod = (res.get("error") or {}).get("codigo") or "otro"
            if not ok and costo <= 0 and res["resultado"] != "tope" and cod in CODIGOS_SIN_COSTO:
                costo = reserva             # no hay forma de saber si se cursó: se cobra la reserva
            corrida = self._registrar_corrida(db, trabajo, tanda, mensaje, res, costo)
            self._cerrar_libro(trabajo, db, reserva_id, ok, costo, reserva, corrida)
            gastado = round(gastado + costo, 6)
            for motivo, k in res["descartados"].items():
                descartados[motivo] = descartados.get(motivo, 0) + k
            progreso.append({"tanda": tanda["id"], "resultado": res["resultado"], "requisitos": len(res["requisitos"]),
                             "descartados": dict(res["descartados"]), "costo_usd": round(costo, 6),
                             "intentos": res["uso"].get("intentos", 0), "error": None if ok else cod})
            if ok:
                if not alm.agregar_propuestas(db, tid, pid, tanda["id"], self._con_criticidad(res["requisitos"], paquete), self._duenio):
                    return "perdido"        # la fila ya no es mia: no se sigue gastando ni escribiendo
                hechas.add(tanda["id"])
            if not alm.guardar_avance(db, tid, tandas_hechas=len(hechas), gastado_usd=gastado, progreso=progreso,
                                      descartados=descartados, duenio=self._duenio):
                return "perdido"
            if not ok:
                if res["resultado"] == "tope":
                    final, error = "parcial", "tope_tanda"
                else:
                    final, error = ("parcial" if hechas else "error"), cod
                break

        db = self._get_db()
        sit = alm.situacion(db, tid, self._duenio)
        if sit == "perdido":
            return "perdido"
        if final is None:
            final = "cancelado" if sit == "cancelar" else "listo"
        elif final != "cancelado" and sit == "cancelar":
            final, error = "cancelado", None
        if not alm.finalizar(db, tid, estado=final, error_codigo=error, gastado_usd=gastado, duenio=self._duenio):
            return "perdido"
        self._aud(trabajo, "redactor_urs_fin",
                  f"Trabajo {tid}: {final}{f' (motivo: {error})' if error else ''}. Tandas {len(hechas)}/{trabajo['tandas_total']}, "
                  f"descartados {sum(descartados.values())}, costo USD {gastado}.")
        return final

    @staticmethod
    def _con_criticidad(requisitos: list, paquete: dict) -> list:
        """La criticidad propuesta sale del HLRA cuando el requisito apunta a una funcion que la trae; si no, la del modelo."""
        salida = []
        for r in requisitos:
            crit, origen = doc.criticidad_sugerida(r, paquete["hlra"])
            salida.append({**r, "criticidad_propuesta": crit, "criticidad_hlra": crit if origen == "hlra" else None})
        return salida

    def _registrar_corrida(self, db, trabajo, tanda, mensaje: str, res: dict, costo: float):
        """Una corrida por tanda en la bitacora: huella y tamano de la entrada, resultado y uso; nunca el texto de los requisitos."""
        uso = dict(res["uso"])
        uso["costo_usd"] = costo
        registro = {"resultado": res["resultado"], "uso": uso, "error": res["error"], "categoria_propuesta": None,
                    "tanda": tanda["id"], "requisitos": len(res["requisitos"]), "descartados": res["descartados"]}
        try:
            return bitacora.registrar(db, agente=mod.AGENTE, project_id=trabajo["project_id"], usuario=alm.usuario_de(trabajo),
                                      entrada=mensaje, salida=registro)
        except Exception as e:
            print(f"[REDACTOR-URS] No se pudo registrar la corrida: {type(e).__name__}")
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            return None
