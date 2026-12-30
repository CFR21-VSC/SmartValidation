"""Trabajador en segundo plano de los redactores (cualquier tipo de documento).

Un hilo dentro del proceso, uno a la vez en todo el servidor (la cola es la tabla redactor_trabajos, de todos los tipos). El perfil de cada
trabajo sale del trabajo (nunca de una ruta). Por cada tanda: mira que siga vigente (cancelacion, consentimiento, fuentes sin cambios,
maximo confirmado), reserva contra el tope del proyecto (libro propio, sumado al tope compartido), suelta la conexion, llama al modelo,
vuelve a tomar la conexion, registra la corrida, cierra la reserva con el costo real y guarda los items y el avance. Las tandas ya
hechas no se repiten al reanudar. Si el tipo esta apagado o no tiene perfil, el trabajo se cierra sin reservar ni llamar al proveedor.
Nunca imprime ni audita texto de las fuentes ni del modelo: solo codigos, ids y conteos.

Se le inyectan las funciones del servidor (conexion, proveedor, auditoria, lectura de fuentes, consentimiento) para poder probarlo
sin servidor.
"""
import threading
from functools import partial
import time
import uuid

from . import bitacora, config, lector_lecturas, redactor_base_almacen as alm, redactor_perfiles, verificador_items as vi
from . import redactor_urs_fuentes as fu
from .lector_levantar_trabajo import CODIGOS_SIN_COSTO, _ProveedorLatido, costo_con_reserva, transaccion_proyecto

_EPS = 1e-6


AVISOS_DE_CONTEXTO = ("item_citado_sin_lugar", "regla_sin_frs_donde_colgar", "pagina_citada_sin_lugar", "pagina_recortada", "detalle_sin_fuente")      # se cuentan junto a los descartes, pero no son elementos descartados


def _sin_aceptados(ok: bool, res: dict) -> bool:
    """El modelo devolvio elementos y el verificador los descarto a todos (no pasa en silencio)."""
    return bool(ok and not res["items"] and sum(k for m, k in res["descartados"].items() if m not in AVISOS_DE_CONTEXTO) > 0)


def unir_vinculos(vincular, vinculos, otras, actualizar):
    """(items a conservar, fusionados). Escribe el vinculo en la fila que lo recibe con `actualizar(fila_id, campos[, origenes, texto]) -> bool`; si no se pudo
    escribir (la fila ya no esta propuesta o el trabajo ya no es mio), esa fila deja de ser un destino y el funcional se conserva: un URS
    nunca queda sin FRS porque el vinculo no se guardo. Acotado: cada vuelta descarta al menos una fila."""
    restantes = list(otras)
    while True:
        sueltos, cambios, fusionados = vincular(vinculos, restantes)
        fallidos = {cambio[0] for cambio in cambios if not actualizar(*cambio)}
        if not fallidos:
            return sueltos, fusionados
        restantes = [f for f in restantes if f["id"] not in fallidos]


class Trabajador:
    def __init__(self, get_db, release_db, crear_proveedor, auditar, leer_fuentes, consentimiento_vigente, *, perfiles_de=None,
                 tipo_habilitado=None, espera_s: float = 300.0, tomar_lugar=None, soltar_lugar=None, espera_lugar_s: float = 0.5,
                 verificar_lote=None, armar_lote=None, verificacion_habilitada=None):
        self._get_db, self._release_db, self._crear_proveedor, self._auditar = get_db, release_db, crear_proveedor, auditar
        self._leer_fuentes, self._consentimiento = leer_fuentes, consentimiento_vigente      # leer_fuentes(db, pid, tipo)
        self._perfiles_de = perfiles_de or redactor_perfiles.perfil_de
        self._tipo_habilitado = tipo_habilitado or (lambda tipo: True)
        # Segunda lectura de los items (solo los trabajos creados con ella y los tipos que la declaran). Sin el interruptor, apagada.
        self._verificar_lote = verificar_lote or vi.verificar_lote
        self._armar_lote = armar_lote or vi.armar_lote
        self._verificacion_habilitada = verificacion_habilitada or (lambda tipo: False)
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
            self._hilo = threading.Thread(target=self._bucle, name="redactor", daemon=True)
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
                print(f"[REDACTOR] Error en el trabajador: {type(e).__name__}")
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
    def _fuentes_de(self, db, pid, tipo, alcance=None):
        if alcance:
            return self._leer_fuentes(db, pid, tipo, alcance)
        return self._leer_fuentes(db, pid, tipo)

    @staticmethod
    def _accion(trabajo, perfil, sufijo):
        return f"{perfil.agente if perfil is not None else 'redactor_' + str(trabajo.get('tipo', '')).lower()}_{sufijo}"

    def _aud(self, trabajo, perfil, sufijo, texto):
        accion = self._accion(trabajo, perfil, sufijo)
        try:
            self._auditar(self._get_db(), alm.usuario_de(trabajo), accion, trabajo["project_id"], texto)
        except Exception as e:
            print(f"[REDACTOR] auditoria pendiente accion={accion} project_id={trabajo['project_id']} trabajo={trabajo['id']} "
                  f"({type(e).__name__})")

    def _barridas(self, trabajo, perfil, barridas):
        if barridas:
            self._aud(trabajo, perfil, "barrido",
                      f"Trabajo {trabajo['id']}: {len(barridas)} reserva(s) vencida(s) cerrada(s) al reservar, "
                      f"USD {round(sum(m for _i, m in barridas), 6)} cobrados (ids {', '.join(i for i, _m in barridas)}).")

    def _repesca(self, trabajo, perfil, tipo, pid, gastado, techo, progreso, ronda) -> list:
        """Tras la ultima tanda: lo que el modelo omitio o se descarto y dejo un item sin cubrir se vuelve a pedir en tandas propias, con el
        mismo tope de gasto (si no entra, no se pide y la cobertura lo sigue mostrando). Las tandas nuevas quedan en el plan."""
        db = self._get_db()
        fuentes = self._fuentes_de(db, pid, trabajo["tipo"], trabajo.get("alcance"))
        if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
            return []
        paquete = fuentes["paquete"]
        filas = alm.filas_de(db, trabajo["id"])
        if perfil.repesca_informada is not None:
            nuevas = perfil.repesca_informada(filas, paquete, trabajo["plan"], progreso, ronda)
        else:
            nuevas = perfil.repesca(filas, paquete, trabajo["plan"])
        if not nuevas:
            return []
        reserva = lector_lecturas.techo_usd(perfil.agente, trabajo["modelo"], len(perfil.mensaje_usuario(nuevas[0], paquete)))
        if gastado + reserva > techo:
            self._aud(trabajo, perfil, "repesca", f"Trabajo {trabajo['id']}: {len(nuevas)} tanda(s) de repesca no entran en el maximo confirmado.")
            return []
        if not alm.agregar_tandas(db, trabajo["id"], nuevas, self._duenio):
            return []
        trabajo["plan"] = list(trabajo["plan"]) + nuevas
        trabajo["tandas_total"] = len(trabajo["plan"])
        self._aud(trabajo, perfil, "repesca", f"Trabajo {trabajo['id']}: {len(nuevas)} tanda(s) de repesca para lo que quedo sin cubrir.")
        return nuevas

    def _segunda_busqueda(self, trabajo, perfil, tipo, pid, gastado, techo, hechas) -> list:
        """Las tandas optativas que declare el perfil, despues de las repescas. Si la primera no entra en lo confirmado no se agrega ninguna."""
        db = self._get_db()
        fuentes = self._fuentes_de(db, pid, trabajo["tipo"], trabajo.get("alcance"))
        if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
            return []
        paquete = fuentes["paquete"]
        nuevas = perfil.segunda_busqueda(alm.filas_de(db, trabajo["id"]), paquete, trabajo["plan"], hechas)
        if not nuevas:
            return []
        if gastado + lector_lecturas.techo_usd(perfil.agente, trabajo["modelo"], len(perfil.mensaje_usuario(nuevas[0], paquete))) > techo:
            self._aud(trabajo, perfil, "busqueda", f"Trabajo {trabajo['id']}: la segunda busqueda no entra en el maximo confirmado.")
            return []
        if not alm.agregar_tandas(db, trabajo["id"], nuevas, self._duenio):
            return []
        trabajo["plan"] = list(trabajo["plan"]) + nuevas
        trabajo["tandas_total"] = len(trabajo["plan"])
        refs = sorted({r for t in nuevas for r in t.get("paginas_logica") or []})
        self._aud(trabajo, perfil, "busqueda", f"Trabajo {trabajo['id']}: segunda busqueda en {len(nuevas)} tanda(s), "
                                               f"{sum(len(t['items']) for t in nuevas)} requisito(s), paginas {', '.join(refs)}.")
        return nuevas

    def _retirar(self, trabajo, perfil, descartados, de_la_tanda) -> None:
        """Descarta (queda a la vista y se puede recuperar) lo que otra tanda dejo sin objeto, y lo cuenta."""
        db = self._get_db()
        for fila_id, motivo in perfil.retirar(alm.filas_de(db, trabajo["id"])):
            if alm.descartar_por_consolidacion(db, trabajo["id"], fila_id, None, self._duenio, motivo=motivo):
                for cuenta in (descartados, de_la_tanda):
                    cuenta[motivo] = cuenta.get(motivo, 0) + 1

    def _poner_marcadores(self, trabajo, perfil, tipo, pid, hechas) -> bool:
        """Al terminar la repesca, lo que se volvio a pedir y sigue sin cubrir queda a la vista con un marcador. False = ya no es mio.
        Sin las fuentes originales no se escribe nada: la cobertura y la autoverificacion lo siguen mostrando."""
        if not any(t.get("sin_marcadores") and t["id"] in hechas for t in trabajo["plan"]):
            return True
        db = self._get_db()
        fuentes = self._fuentes_de(db, pid, trabajo["tipo"], trabajo.get("alcance"))
        if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
            return True
        nuevos = perfil.marcadores(alm.filas_de(db, trabajo["id"]), fuentes["paquete"], trabajo["plan"], hechas)
        for tanda_id in dict.fromkeys(i["tanda"] for i in nuevos):
            de_tanda = [{**i, "campos": perfil.campos_de_item(i)} for i in nuevos if i["tanda"] == tanda_id]
            if not alm.agregar_items(db, trabajo["id"], pid, tanda_id, de_tanda, self._duenio, sumar=True):
                return False
        return True

    def _cerrar_libro(self, trabajo, perfil, db, reserva_id, ok: bool, costo: float, reserva: float, corrida_id=None):
        try:
            cerrada = alm.cerrar_reserva(db, reserva_id, estado="lista" if ok else "fallida", costo_usd=costo, corrida_id=corrida_id)
            if not cerrada and costo > reserva + _EPS:
                # la reserva ya estaba cerrada (vencida) cobrando solo la reserva: se anota lo que faltaba
                self._aud(trabajo, perfil, "diferencia",
                          f"Trabajo {trabajo['id']}: la reserva {reserva_id} ya estaba cerrada; costo real USD {round(costo, 6)}, "
                          f"reserva USD {round(reserva, 6)}, diferencia USD {round(costo - reserva, 6)}.")
        except Exception as e:
            print(f"[REDACTOR] No se pudo cerrar la reserva {reserva_id}: {type(e).__name__}")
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
            self._cerrar_libro(trabajo, None, db, rid, False, monto, monto)
        actual = alm.obtener(db, pid, tid)
        gastado = actual["gastado_usd"] if actual else trabajo["gastado_usd"]
        # «solo verifica» se decide con lo que el trabajo traia AL EMPEZAR la pasada: una primera corrida que redacto su ultima tanda y se
        # rompe despues (repesca, verificacion) no es una pasada de solo verificacion y no se cierra como listo
        hechas_al_empezar = {p["tanda"] for p in trabajo["progreso"] if p.get("resultado") == "redactado"}
        if self._solo_verifica(trabajo, hechas_al_empezar):       # una pasada que solo verificaba no degrada el trabajo
            alm.finalizar(db, tid, estado="listo", error_codigo=None, gastado_usd=gastado, duenio=self._duenio)
            return
        final = "parcial" if (actual and actual["tandas_hechas"]) else "error"
        alm.finalizar(db, tid, estado=final, error_codigo="interno", gastado_usd=gastado, duenio=self._duenio)
        try:
            perfil = self._perfiles_de(trabajo["tipo"])
        except Exception:
            perfil = None
        self._aud(trabajo, perfil, "fin", f"Trabajo {tid}: {final} (motivo: interno). Costo USD {gastado}.")

    def ejecutar(self, trabajo: dict) -> str:
        """Corre un trabajo ya en_curso hasta un estado final y lo devuelve. Nunca lanza. Si no puede cerrarlo, la fila queda con
        mi token y la vuelta siguiente del bucle vuelve a intentarlo."""
        tid = trabajo["id"]
        try:
            return self._ejecutar(trabajo)
        except Exception as e:
            print(f"[REDACTOR] Error en el trabajo {tid}: {type(e).__name__}")
            try:
                self._cerrar_roto(trabajo)
            except Exception as e2:
                print(f"[REDACTOR] No se pudo cerrar el trabajo {tid}: {type(e2).__name__} (se reintenta)")
                self._evento.set()
            return "error"

    def _ejecutar(self, trabajo: dict) -> str:
        tid, pid, modelo, tipo = trabajo["id"], trabajo["project_id"], trabajo["modelo"], trabajo["tipo"]
        progreso = list(trabajo["progreso"])
        descartados = dict(trabajo["descartados"])
        hechas = {p["tanda"] for p in progreso if p.get("resultado") == "redactado"}
        gastado, techo = trabajo["gastado_usd"], trabajo["techo_usd"]
        solo_verifica = self._solo_verifica(trabajo, hechas)     # nada por redactar: lo que pase, el trabajo sigue listo
        try:
            perfil = self._perfiles_de(tipo)
        except KeyError:
            if solo_verifica:
                return self._cerrar_listo(tid, gastado)
            alm.finalizar(self._get_db(), tid, estado="error", error_codigo="interno", gastado_usd=gastado, duenio=self._duenio)
            return "error"
        if not self._tipo_habilitado(tipo):
            if solo_verifica:
                self._aud(trabajo, perfil, "fin", f"Trabajo {tid}: listo (la segunda lectura no se hizo: tipo apagado).")
                return self._cerrar_listo(tid, gastado)
            final = "parcial" if hechas else "error"
            alm.finalizar(self._get_db(), tid, estado=final, error_codigo="apagado", gastado_usd=gastado, duenio=self._duenio)
            self._aud(trabajo, perfil, "fin", f"Trabajo {tid}: {final} (motivo: apagado). Tandas {len(hechas)}/{trabajo['tandas_total']}.")
            return final
        pendientes = [t for t in trabajo["plan"] if t["id"] not in hechas and not t.get("dirigida")]      # las dirigidas son de la consolidacion
        existentes_texto = [e["texto"] for t in trabajo["plan"] for e in t.get("existentes") or [] if isinstance(e.get("texto"), str)]
        self._aud(trabajo, perfil, "marcha", f"Trabajo {tid} en marcha: {len(pendientes)} tandas por redactar, {len(hechas)} ya hechas.")
        try:
            prov = self._crear_proveedor()
        except Exception:
            if solo_verifica:
                self._aud(trabajo, perfil, "fin", f"Trabajo {tid}: listo (la segunda lectura no se hizo: sin proveedor).")
                return self._cerrar_listo(tid, gastado)
            alm.finalizar(self._get_db(), tid, estado="parcial" if hechas else "error", error_codigo="sin_proveedor",
                          gastado_usd=gastado, duenio=self._duenio)
            return "parcial" if hechas else "error"

        final, error = None, None
        cola = list(pendientes)
        quiere_verificar = self._quiere_verificar(trabajo, perfil)
        # la repesca tiene las rondas que declare el perfil (una si no dice); una pasada que solo verifica no vuelve a pedir redaccion
        rondas = max([t.get("ronda", 1) for t in trabajo["plan"] if str(t["id"]).startswith("R") and not t.get("dirigida")], default=0)
        if quiere_verificar and not pendientes:
            rondas = perfil.rondas_repesca
        buscado = False
        while True:
            if not cola and final is None and rondas < perfil.rondas_repesca:
                rondas += 1
                cola = self._repesca(trabajo, perfil, tipo, pid, gastado, techo, progreso, rondas)
                if not cola:
                    rondas = perfil.rondas_repesca
            if not cola and final is None and not buscado and not solo_verifica:
                buscado = True
                cola = self._segunda_busqueda(trabajo, perfil, tipo, pid, gastado, techo, hechas)
            if not cola:
                break
            tanda = cola.pop(0)
            optativa = tanda.get("modo") is not None      # la segunda busqueda: sin gasto o con falla, el documento sale igual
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
            fuentes = self._fuentes_de(db, pid, tipo, trabajo.get("alcance"))
            if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
                final, error = "parcial", "fuentes_cambiaron"
                break
            paquete = fuentes["paquete"]
            mensaje = perfil.mensaje_usuario(tanda, paquete)
            reserva = lector_lecturas.techo_usd(perfil.agente, modelo, len(mensaje))
            if gastado + reserva > techo:      # lo que la persona confirmo como maximo no se pasa (comparacion exacta, sin redondeo)
                if optativa:
                    self._aud(trabajo, perfil, "busqueda", f"Trabajo {tid}: la tanda {tanda['id']} no entra en el maximo confirmado.")
                    continue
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
                if optativa and e.razon == "tope_proyecto":
                    self._aud(trabajo, perfil, "busqueda", f"Trabajo {tid}: la tanda {tanda['id']} no entra en el tope del proyecto.")
                    continue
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
            self._barridas(trabajo, perfil, barridas)
            self._release_db()          # PostgreSQL: la conexion no queda retenida durante la espera al modelo
            try:
                try:
                    res = perfil.redactar_tanda(tanda, paquete, _ProveedorLatido(prov, lambda: self._latir(tid, reserva_id)),
                                                modelo=modelo, tope_usd=reserva)
                finally:
                    self._soltar_lugar()
            except Exception:
                self._cerrar_libro(trabajo, perfil, self._get_db(), reserva_id, False, reserva, reserva)
                raise
            db = self._get_db()          # la conexion de antes no se reutiliza
            costo = float(res["uso"].get("costo_usd") or 0.0)
            ok = res["resultado"] == "redactado"
            if ok:
                # pasada global: contra lo ya propuesto en las otras tandas y contra lo que ya tiene el documento existente
                otras = [f for f in alm.filas_de(db, tid) if f["tanda"] != tanda["id"] and f["estado"] != "descartado"]
                previos = [f["texto"] for f in otras]

                def actualizar(fila_id, campos, origenes=None, texto=None):
                    return alm.actualizar_campos(db, tid, fila_id, perfil.residual.marcar(campos) if perfil.residual else campos,
                                                 self._duenio, origenes=origenes, texto=texto)
                for fila_id, campos in perfil.anotar_tanda(tanda, paquete, otras):
                    actualizar(fila_id, campos)
                sueltos, fusionados = unir_vinculos(perfil.vincular, res.get("vinculos") or [], otras, actualizar)
                # lo que repite una fila de otra tanda le suma sus datos en vez de perderlos (mismo mecanismo: si no se puede escribir, se conserva)
                propios, unidos = unir_vinculos(partial(perfil.fusionar, paquete=paquete), res["items"], otras, actualizar)
                res["items"] = list(propios) + list(sueltos)
                res["items"], extra = perfil.repetidos(res["items"], previos, existentes_texto, previas=otras)
                if fusionados:
                    extra = {**extra, "duplica_interfaz": extra.get("duplica_interfaz", 0) + fusionados}
                if unidos:
                    extra = {**extra, perfil.motivo_fusion: extra.get(perfil.motivo_fusion, 0) + unidos}
                res["descartados"] = dict(res["descartados"])
                for motivo, k in extra.items():
                    res["descartados"][motivo] = res["descartados"].get(motivo, 0) + k
            cod = (res.get("error") or {}).get("codigo") or "otro"
            if not ok:
                costo = costo_con_reserva(costo, res["resultado"], cod, reserva)      # sin uso informado no se da por gratis
            corrida = self._registrar_corrida(db, perfil, trabajo, tanda, mensaje, res, costo)
            self._cerrar_libro(trabajo, perfil, db, reserva_id, ok, costo, reserva, corrida)
            gastado = round(gastado + costo, 6)
            for motivo, k in res["descartados"].items():
                descartados[motivo] = descartados.get(motivo, 0) + k
            progreso.append({"tanda": tanda["id"], "resultado": res["resultado"], "requisitos": len(res["items"]),
                             "descartados": dict(res["descartados"]), "costo_usd": round(costo, 6),
                             "intentos": res["uso"].get("intentos", 0), "error": None if ok else cod,
                             "sin_aceptados": _sin_aceptados(ok, res)})   # devolvio items y se descartaron todos: no pasa en silencio
            if ok and res.get("urs_descartados"):
                progreso[-1]["urs_descartados"] = res["urs_descartados"]
            if ok and res.get("urs_cifras"):
                progreso[-1]["urs_cifras"] = res["urs_cifras"]      # solo URS, campo y cifra normalizada
            if ok and res.get("al_ira"):
                progreso[-1]["al_ira"] = res["al_ira"]
            if ok and res.get("reglas_descartadas"):
                progreso[-1]["reglas_descartadas"] = res["reglas_descartadas"]      # solo URS y codigo del motivo
            if ok:
                items = [{**it, "campos": perfil.campos_de_item(it)} for it in perfil.enriquecer(res["items"], paquete)]
                if perfil.residual is not None:       # falla cerrado: nada baja por un control hasta que la segunda lectura lo sostenga
                    items = [{**it, "campos": perfil.residual.marcar(it["campos"])} if it["clase"] == "riesgo" else it for it in items]
                if quiere_verificar and self._verificacion_habilitada(tipo):     # la pregunta de una brecha inferida solo con la segunda lectura encendida
                    items = [{**it, "marcas": self._marcas_de(perfil, it, paquete)} for it in items]
                if not alm.agregar_items(db, tid, pid, tanda["id"], items, self._duenio):
                    return "perdido"        # la fila ya no es mia: no se sigue gastando ni escribiendo
                if res.get("documento") and not alm.guardar_propuesta_documento(db, tid, res["documento"], self._duenio):
                    return "perdido"
                hechas.add(tanda["id"])
                self._retirar(trabajo, perfil, descartados, progreso[-1]["descartados"])
                for fila_id, campos in perfil.anotar_descartes(alm.filas_de(db, tid), progreso):
                    alm.actualizar_campos(db, tid, fila_id, campos, self._duenio)
            if not alm.guardar_avance(db, tid, tandas_hechas=len(hechas), gastado_usd=gastado, progreso=progreso,
                                      descartados=descartados, duenio=self._duenio):
                return "perdido"
            if not ok and not optativa:
                if res["resultado"] == "tope":
                    final, error = "parcial", "tope_tanda"
                else:
                    final, error = ("parcial" if hechas else "error"), cod
                break

        if perfil.marcadores is not None and not self._poner_marcadores(trabajo, perfil, tipo, pid, hechas):
            return "perdido"

        if final is None and perfil.residual is not None:
            # Lectura obligatoria de los residuales (no depende del interruptor del verificador). Lo que no se lea queda sin bajar.
            gastado, info = self._leer_residuales(trabajo, perfil, prov, gastado, techo, len(hechas), progreso, descartados)
            if info["perdido"]:
                return "perdido"
            if info["cancelado"]:
                final = "cancelado"

        if final is None and perfil.consolidacion is not None and not perfil.consolidacion.hecha(progreso):
            # Lectura del documento entero, despues de todo lo demas. Si no se hace, el guardado lo muestra como hallazgo.
            gastado, info = self._consolidar(trabajo, perfil, prov, gastado, techo, len(hechas), progreso, descartados)
            if info["perdido"]:
                return "perdido"
            if info["cancelado"]:
                final = "cancelado"

        if final is None and perfil.rehacer is not None and perfil.consolidacion is not None:
            # Lo que la lectura del documento entero senalo se rehace, una sola vez: no se vuelve a consolidar.
            gastado, info, nuevas = self._rehacer_exclusiones(trabajo, perfil, prov, gastado, techo, hechas, progreso, descartados)
            if not info["perdido"] and not info["cancelado"]:
                gastado, info, de_bloqueo = self._pedir_bloqueos(trabajo, perfil, prov, gastado, techo, hechas, progreso, descartados)
                nuevas |= de_bloqueo
            if not info["perdido"] and not info["cancelado"] and nuevas and perfil.residual is not None:
                gastado, info = self._leer_residuales(trabajo, perfil, prov, gastado, techo, len(hechas), progreso, descartados, solo=nuevas)
            if not info["perdido"] and not info["cancelado"]:
                gastado, info = self._rehacer_controles(trabajo, perfil, prov, gastado, techo, len(hechas), progreso, descartados)
            if info["perdido"]:
                return "perdido"
            if info["cancelado"]:
                final = "cancelado"

        if final is None and perfil.rehacer is not None:
            self._retirar_inoperantes(trabajo, perfil)       # sin modelo: antes de la coherencia, que reescribe el fundamento

        if final is None and perfil.coherencia is not None and not perfil.coherencia.hecha(progreso):
            # Ultima lectura: cada fila en su estado final. Si no se hace, el guardado lo muestra como hallazgo.
            gastado, info = self._leer_coherencia(trabajo, perfil, prov, gastado, techo, len(hechas), progreso, descartados)
            if info["perdido"]:
                return "perdido"
            if info["cancelado"] and not solo_verifica:
                final = "cancelado"

        if final is None and perfil.consolidacion is not None:
            self._revisar_criticas(trabajo, perfil)       # despues de todo lo que pudo mover requisitos

        if final is None and quiere_verificar:
            # Segunda lectura: despues de la ultima tanda y la repesca y antes de cerrar. Un fallo, el tope o el interruptor apagado dejan
            # los items `sin_verificar` con su causa; no degradan el trabajo (continuar volveria a pagar redaccion).
            gastado, info = self._verificar(trabajo, perfil, prov, gastado, techo, len(hechas), progreso, descartados)
            if info["perdido"]:
                return "perdido"
            if info["cancelado"] and not solo_verifica:      # detener solo la verificacion nunca destruye lo ya hecho y decidido
                final = "cancelado"
        db = self._get_db()
        sit = alm.situacion(db, tid, self._duenio)
        if sit == "perdido":
            return "perdido"
        if final is None:
            final = "cancelado" if sit == "cancelar" and not solo_verifica else "listo"
        elif final != "cancelado" and sit == "cancelar":
            final, error = "cancelado", None
        if not alm.finalizar(db, tid, estado=final, error_codigo=error, gastado_usd=gastado, duenio=self._duenio):
            return "perdido"
        self._aud(trabajo, perfil, "fin",
                  f"Trabajo {tid}: {final}{f' (motivo: {error})' if error else ''}. Tandas {len(hechas)}/{trabajo['tandas_total']}, "
                  f"descartados {sum(descartados.values())}, costo USD {gastado}.")
        return final

    # ── segunda lectura de los residuales ─────────────────────────────────
    def _leer_residuales(self, trabajo, perfil, prov, gastado, techo, n_hechas, progreso, descartados, solo=None):
        """Lee por lotes las filas cuyo residual quedo esperando. Cada lote toma su reserva y la cierra como una tanda (clave
        `<trabajo>:L<n>:<k>`). Ante cualquier freno o falla las filas quedan como estaban (sin bajar y avisadas). Devuelve (gastado, info:
        perdido, cancelado). Nunca imprime ni audita texto."""
        tid, pid, tipo, modelo = trabajo["id"], trabajo["project_id"], trabajo["tipo"], trabajo["modelo"]
        lectura, info = perfil.residual, {"perdido": False, "cancelado": False}
        db = self._get_db()
        pendientes = [f for f in lectura.filas_pendientes(alm.filas_de(db, tid)) if solo is None or f["id"] in solo]
        lotes, costo_total, leidas, bajan, causa = 0, 0.0, 0, 0, None
        while leidas < len(pendientes):
            pedazo = pendientes[leidas:leidas + config.RA_RESIDUAL_LOTE]
            db = self._get_db()
            sit = alm.situacion(db, tid, self._duenio)
            if sit != "sigo":
                info["perdido" if sit == "perdido" else "cancelado"] = True
                break
            if not self._consentimiento(db, pid):
                causa = "sin_consentimiento"
                break
            fuentes = self._fuentes_de(db, pid, tipo, trabajo.get("alcance"))
            if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
                causa = "fuentes_cambiaron"
                break
            lote = lectura.armar_lote(pedazo, fuentes["paquete"])
            reserva = lector_lecturas.techo_usd(lectura.AGENTE, modelo, len(lote["mensaje"]))
            if gastado + reserva > techo:
                causa = "maximo"
                break
            lugar = self._lugar(tid)
            if lugar in ("perdido", "parar"):
                info["perdido"] = True
                break
            if lugar == "cancelar":
                info["cancelado"] = True
                break
            tope = lector_lecturas.tope_usd()
            barridas = []
            try:
                if tope is None:
                    raise lector_lecturas.ErrorLectura("tope_mal_configurado", "tope", estado=503)
                k = alm.reservas_de_tanda(db, pid, tid, f"L{lotes + 1}") + 1
                reserva_id = transaccion_proyecto(db, pid, lambda d: alm.reservar(
                    d, pid, tid, clave=f"{tid}:L{lotes + 1}:{k}", reserva_usd=reserva, tope=tope, usuario=alm.usuario_de(trabajo),
                    barridas=barridas))
            except lector_lecturas.ErrorLectura as e:
                self._soltar_lugar()
                if e.razon == "sin_acceso":
                    info["perdido"] = True
                causa = e.razon
                break
            except alm.ErrorRedactor as e:
                self._soltar_lugar()
                causa = e.razon
                break
            except BaseException:
                self._soltar_lugar()
                raise
            self._barridas(trabajo, perfil, barridas)
            self._release_db()
            try:
                try:
                    res = lectura.verificar_lote(lote, _ProveedorLatido(prov, lambda: self._latir(tid, reserva_id)), modelo=modelo,
                                                 tope_usd=reserva)
                finally:
                    self._soltar_lugar()
            except Exception:
                self._cerrar_libro(trabajo, perfil, self._get_db(), reserva_id, False, reserva, reserva)
                raise
            db = self._get_db()
            ok = res["resultado"] == "verificado"
            cod = (res.get("error") or {}).get("codigo") or "otro"
            costo = float(res["uso"].get("costo_usd") or 0.0)
            if not ok:
                costo = costo_con_reserva(costo, res["resultado"], cod, reserva)
            corrida = self._registrar_residual(db, trabajo, lectura, lote, res, costo)
            self._cerrar_libro(trabajo, perfil, db, reserva_id, ok, costo, reserva, corrida)
            gastado = round(gastado + costo, 6)
            costo_total = round(costo_total + costo, 6)
            lotes += 1
            if not alm.guardar_avance(db, tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso, descartados=descartados,
                                      duenio=self._duenio):
                info["perdido"] = True
                break
            if not ok:
                causa = cod
                break              # no se sigue pagando contra un servicio caido o una respuesta que no se entiende
            for fila, it in zip(pedazo, lote["items"]):
                campos = lectura.aplicar(fila["campos"], res["veredictos"].get(it["id"]), it["fuente"], it["control"], it["apto"])
                if alm.actualizar_campos(db, tid, fila["id"], campos, self._duenio):
                    bajan += any(campos[r + "_propuesta"] < campos[r[0] + "_propuesta"] for r in ("Pres", "Dres"))
            leidas += len(pedazo)
        if info["perdido"] or not pendientes:
            return gastado, info
        progreso.append({"tanda": "RESIDUAL", "resultado": "verificado" if leidas >= len(pendientes) else "parcial", "lotes": lotes,
                         "costo_usd": costo_total, "filas": len(pendientes), "bajan": bajan, "causa": causa})
        if not alm.guardar_avance(db, tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso, descartados=descartados,
                                  duenio=self._duenio):
            info["perdido"] = True
            return gastado, info
        self._aud(trabajo, perfil, "residual",
                  f"Trabajo {tid}: segunda lectura de {len(pendientes)} residual(es) en {lotes} lote(s): {bajan} sostenido(s), "
                  f"{len(pendientes) - bajan} sin bajar{f' (causa: {causa})' if causa else ''}, costo USD {costo_total}.")
        return gastado, info

    def _registrar_residual(self, db, trabajo, lectura, lote, res, costo):
        """Una corrida por lote: la entrada va como huella y largo; la salida lleva ids de fila y respuestas cerradas, nunca la cita."""
        uso = dict(res["uso"])
        uso["costo_usd"] = costo
        votos = res["veredictos"]
        registro = {"resultado": res["resultado"], "uso": uso, "error": res["error"], "categoria_propuesta": None,
                    "items": [{"id": i["fila_id"], **{k: votos[i["id"]][k] for k in ("efecto", "misma_funcion", "eludible", "impide_esta_falla",
                                                                         "revela_esta_falla")}}
                              for i in lote["items"] if i["id"] in votos]}
        try:
            return bitacora.registrar(db, agente=lectura.AGENTE, project_id=trabajo["project_id"], usuario=alm.usuario_de(trabajo),
                                      entrada=lote["mensaje"], salida=registro)
        except Exception as e:
            print(f"[REDACTOR] No se pudo registrar la corrida: {type(e).__name__}")
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            return None

    # ── consolidacion del documento entero ────────────────────────────────
    def _consolidar(self, trabajo, perfil, prov, gastado, techo, n_hechas, progreso, descartados):
        """Una llamada por parte (normalmente una), cada una con su reserva (clave `<trabajo>:C<n>:<k>`). Lo que las partes leidas senalen lo
        aplica el perfil de forma determinista. Cualquier freno o falla deja la entrada `no_realizada` con su causa. Devuelve (gastado, info:
        perdido, cancelado). Nunca imprime ni audita texto."""
        tid, pid, tipo, modelo = trabajo["id"], trabajo["project_id"], trabajo["tipo"], trabajo["modelo"]
        cons, info = perfil.consolidacion, {"perdido": False, "cancelado": False}
        db = self._get_db()
        fuentes = self._fuentes_de(db, pid, tipo, trabajo.get("alcance"))
        causa, lotes, respuestas, costo_total, paquete = None, [], [], 0.0, None
        if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
            causa = "fuentes_cambiaron"
        else:
            paquete = fuentes["paquete"]
            lotes = cons.partes(alm.filas_de(db, tid), paquete)
            if not lotes:
                return gastado, info       # no hay nada que leer
        for n, lote in enumerate(lotes, 1):
            db = self._get_db()
            sit = alm.situacion(db, tid, self._duenio)
            if sit != "sigo":
                info["perdido" if sit == "perdido" else "cancelado"] = True
                return gastado, info
            if not self._consentimiento(db, pid):
                causa = "sin_consentimiento"
                break
            reserva = lector_lecturas.techo_usd(cons.AGENTE, modelo, len(lote["mensaje"]))
            if gastado + reserva > techo:
                causa = "maximo"
                break
            lugar = self._lugar(tid)
            if lugar in ("perdido", "parar"):
                info["perdido"] = True
                return gastado, info
            if lugar == "cancelar":
                info["cancelado"] = True
                return gastado, info
            tope = lector_lecturas.tope_usd()
            barridas = []
            try:
                if tope is None:
                    raise lector_lecturas.ErrorLectura("tope_mal_configurado", "tope", estado=503)
                k = alm.reservas_de_tanda(db, pid, tid, f"C{n}") + 1
                reserva_id = transaccion_proyecto(db, pid, lambda d: alm.reservar(
                    d, pid, tid, clave=f"{tid}:C{n}:{k}", reserva_usd=reserva, tope=tope, usuario=alm.usuario_de(trabajo), barridas=barridas))
            except lector_lecturas.ErrorLectura as e:
                self._soltar_lugar()
                if e.razon == "sin_acceso":
                    info["perdido"] = True
                    return gastado, info
                causa = e.razon
                break
            except alm.ErrorRedactor as e:
                self._soltar_lugar()
                causa = e.razon
                break
            except BaseException:
                self._soltar_lugar()
                raise
            self._barridas(trabajo, perfil, barridas)
            self._release_db()
            try:
                try:
                    res = cons.verificar_lote(lote, _ProveedorLatido(prov, lambda: self._latir(tid, reserva_id)), modelo=modelo, tope_usd=reserva)
                finally:
                    self._soltar_lugar()
            except Exception:
                self._cerrar_libro(trabajo, perfil, self._get_db(), reserva_id, False, reserva, reserva)
                raise
            db = self._get_db()
            ok = res["resultado"] == "verificado"
            cod = (res.get("error") or {}).get("codigo") or "otro"
            costo = float(res["uso"].get("costo_usd") or 0.0)
            if not ok:
                costo = costo_con_reserva(costo, res["resultado"], cod, reserva)
            corrida = self._registrar_consolidacion(db, trabajo, cons, lote, res, costo)
            self._cerrar_libro(trabajo, perfil, db, reserva_id, ok, costo, reserva, corrida)
            gastado = round(gastado + costo, 6)
            costo_total = round(costo_total + costo, 6)
            if not alm.guardar_avance(db, tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso, descartados=descartados,
                                      duenio=self._duenio):
                info["perdido"] = True
                return gastado, info
            if not ok:
                causa = cod
                break
            respuestas.append((lote, res["veredicto"]))
        completa = bool(lotes) and len(respuestas) == len(lotes)
        db = self._get_db()
        informe = {"fusiones": [], "contradicciones": [], "exclusiones": [], "avisos": {}}
        if paquete is not None:
            hecho = cons.aplicar(alm.filas_de(db, tid), respuestas, paquete, completa=completa)
            for fila_id, (campos, origenes) in hecho["campos"].items():
                alm.actualizar_campos(db, tid, fila_id, campos, self._duenio, origenes=origenes)
            for fila_id, en_id in hecho["descartar"]:
                alm.descartar_por_consolidacion(db, tid, fila_id, en_id, self._duenio)
            informe = hecho["informe"]
            if hecho["descartar"]:
                descartados["duplicado_consolidacion"] = descartados.get("duplicado_consolidacion", 0) + len(hecho["descartar"])
        progreso.append({"tanda": "CONSOLIDA", "resultado": "consolidado" if completa else "no_realizada", "partes": len(lotes),
                         "costo_usd": costo_total, "causa": causa, **informe})
        if not alm.guardar_avance(db, tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso, descartados=descartados,
                                  duenio=self._duenio):
            info["perdido"] = True
            return gastado, info
        self._aud(trabajo, perfil, "consolidacion",
                  f"Trabajo {tid}: consolidacion {'hecha' if completa else 'no realizada'} en {len(lotes)} parte(s): "
                  f"{sum(f['n'] for f in informe['fusiones'])} fila(s) fusionada(s), {len(informe['contradicciones'])} contradiccion(es), "
                  f"{sum(informe['avisos'].values())} aviso(s){f' (causa: {causa})' if causa else ''}, costo USD {costo_total}.")
        return gastado, info

    def _registrar_consolidacion(self, db, trabajo, cons, lote, res, costo):
        """Una corrida por parte: la entrada va como huella y largo; la salida lleva solo conteos, nunca ids de texto ni citas."""
        uso = dict(res["uso"])
        uso["costo_usd"] = costo
        v = res["veredicto"] or {}
        registro = {"resultado": res["resultado"], "uso": uso, "error": res["error"], "categoria_propuesta": None,
                    "conteos": {k: len(x) for k, x in v.items()}}
        try:
            return bitacora.registrar(db, agente=cons.AGENTE, project_id=trabajo["project_id"], usuario=alm.usuario_de(trabajo),
                                      entrada=lote["mensaje"], salida=registro)
        except Exception as e:
            print(f"[REDACTOR] No se pudo registrar la corrida: {type(e).__name__}")
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            return None

    # ── lo que la consolidacion senalo se rehace ──────────────────────────
    def _llamada_reservada(self, trabajo, perfil, gastado, techo, paso, reserva, llamar, registrar):
        """Una llamada con su reserva (clave `<trabajo>:<paso>:<k>`), con los mismos frenos que una tanda. Devuelve (causa, res, costo):
        causa None si se llamo; «perdido», «cancelado» o el codigo del freno si no. Un corte sin uso informado cobra la reserva."""
        tid, pid = trabajo["id"], trabajo["project_id"]
        db = self._get_db()
        sit = alm.situacion(db, tid, self._duenio)
        if sit != "sigo":
            return ("perdido" if sit == "perdido" else "cancelado"), None, 0.0
        if not self._consentimiento(db, pid):
            return "sin_consentimiento", None, 0.0
        if gastado + reserva > techo:
            return "maximo", None, 0.0
        lugar = self._lugar(tid)
        if lugar in ("perdido", "parar"):
            return "perdido", None, 0.0
        if lugar == "cancelar":
            return "cancelado", None, 0.0
        tope = lector_lecturas.tope_usd()
        barridas = []
        try:
            if tope is None:
                raise lector_lecturas.ErrorLectura("tope_mal_configurado", "tope", estado=503)
            k = alm.reservas_de_tanda(db, pid, tid, paso) + 1
            reserva_id = transaccion_proyecto(db, pid, lambda d: alm.reservar(
                d, pid, tid, clave=f"{tid}:{paso}:{k}", reserva_usd=reserva, tope=tope, usuario=alm.usuario_de(trabajo), barridas=barridas))
        except lector_lecturas.ErrorLectura as e:
            self._soltar_lugar()
            return ("perdido" if e.razon == "sin_acceso" else e.razon), None, 0.0
        except alm.ErrorRedactor as e:
            self._soltar_lugar()
            return e.razon, None, 0.0
        except BaseException:
            self._soltar_lugar()
            raise
        self._barridas(trabajo, perfil, barridas)
        self._release_db()
        try:
            try:
                res = llamar(lambda prov: _ProveedorLatido(prov, lambda: self._latir(tid, reserva_id)))
            finally:
                self._soltar_lugar()
        except Exception:
            self._cerrar_libro(trabajo, perfil, self._get_db(), reserva_id, False, reserva, reserva)
            raise
        db = self._get_db()
        ok = res["resultado"] in ("redactado", "verificado")
        costo = float(res["uso"].get("costo_usd") or 0.0)
        if not ok:
            costo = costo_con_reserva(costo, res["resultado"], (res.get("error") or {}).get("codigo") or "otro", reserva)
        corrida = registrar(db, res, costo)
        self._cerrar_libro(trabajo, perfil, db, reserva_id, ok, costo, reserva, corrida)
        return None, res, costo

    def _paquete_vigente(self, trabajo):
        fuentes = self._fuentes_de(self._get_db(), trabajo["project_id"], trabajo["tipo"], trabajo.get("alcance"))
        if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
            return None
        return fuentes["paquete"]

    def _rehacer_exclusiones(self, trabajo, perfil, prov, gastado, techo, hechas, progreso, descartados):
        """Cada requisito que la consolidacion senalo como mal excluido y no tiene resultado anotado: si ya tiene riesgos (y ese era el
        motivo), la exclusion se descarta; si no, una tanda de repesca dirigida. Devuelve (gastado, info, ids de las filas nuevas).
        Sin una llamada completa no se anota resultado y queda como estaba (aviso y hallazgo)."""
        tid, pid, modelo = trabajo["id"], trabajo["project_id"], trabajo["modelo"]
        info, nuevas = {"perdido": False, "cancelado": False}, set()
        entrada = perfil.consolidacion.entrada(progreso) or {}
        rh, hechos = perfil.rehacer, 0
        for senal in [x for x in entrada.get("exclusiones") or [] if "r" not in x]:
            paquete = self._paquete_vigente(trabajo)
            if paquete is None:
                break
            urs_id = senal["urs"]
            filas = alm.filas_de(self._get_db(), tid)
            excluidas = rh.exclusiones_de(filas, urs_id)
            antes = rh.filas_con_riesgo(filas, urs_id)
            if not excluidas:
                senal["r"] = "sin_exclusion"
                continue
            reemplazo = next(iter(sorted(antes)), None)
            if senal["m"] == "ya_tiene_riesgos" and antes:
                resultado = "ya_tenia_riesgo"
            else:
                tanda = rh.tanda_dirigida(urs_id, paquete, trabajo["plan"], bool(antes))
                mensaje = perfil.mensaje_usuario(tanda, paquete)
                reserva = lector_lecturas.techo_usd(perfil.agente, modelo, len(mensaje))
                causa, res, costo = self._llamada_reservada(
                    trabajo, perfil, gastado, techo, tanda["id"], reserva,
                    lambda envolver: perfil.redactar_tanda(tanda, paquete, envolver(prov), modelo=modelo, tope_usd=reserva),
                    lambda db, r, c: self._registrar_corrida(db, perfil, trabajo, tanda, mensaje, r, c))
                if causa is not None:
                    info.update(perdido=causa == "perdido", cancelado=causa == "cancelado")
                    break
                gastado = round(gastado + costo, 6)
                if res["resultado"] != "redactado":
                    if not alm.guardar_avance(self._get_db(), tid, tandas_hechas=len(hechas), gastado_usd=gastado, progreso=progreso,
                                              descartados=descartados, duenio=self._duenio):
                        info["perdido"] = True
                    break
                if not self._guardar_dirigida(trabajo, perfil, paquete, tanda, urs_id, res, costo, hechas, progreso, descartados):
                    info["perdido"] = True
                    break
                ahora = rh.filas_con_riesgo(alm.filas_de(self._get_db(), tid), urs_id)
                nuevas |= ahora - antes
                reemplazo = next(iter(sorted(ahora - antes)), None)
                resultado = "riesgo_redactado" if ahora - antes else "sin_riesgo_valido"
            senal["r"] = resultado
            db = self._get_db()
            if resultado != "sin_riesgo_valido":
                quedan = {x["urs"] for x in entrada["exclusiones"] if x.get("r") in (None, "sin_riesgo_valido")}
                for f in excluidas:
                    campos = rh.campos_sin_la_exclusion(f, urs_id, quedan)
                    if campos is None:
                        alm.descartar_por_consolidacion(db, tid, f["id"], reemplazo, self._duenio, motivo="exclusion_reemplazada")
                    else:
                        alm.actualizar_campos(db, tid, f["id"], campos, self._duenio)
                descartados["exclusion_reemplazada"] = descartados.get("exclusion_reemplazada", 0) + 1
            hechos += 1
            if not alm.guardar_avance(db, tid, tandas_hechas=len(hechas), gastado_usd=gastado, progreso=progreso, descartados=descartados,
                                      duenio=self._duenio):
                info["perdido"] = True
                break
        if hechos:
            self._aud(trabajo, perfil, "consolidacion",
                      f"Trabajo {tid}: {hechos} exclusion(es) senalada(s) revisada(s), {len(nuevas)} riesgo(s) nuevo(s).")
        return gastado, info, nuevas

    def _pedir_bloqueos(self, trabajo, perfil, prov, gastado, techo, hechas, progreso, descartados):
        """El riesgo de que un bloqueo exigido no actue y que falta: una repesca dirigida por requisito, con el cupo que dice el perfil. Lo que
        no entra o no llega queda como hallazgo del guardado. Devuelve (gastado, info, ids de las filas nuevas)."""
        tid, modelo = trabajo["id"], trabajo["modelo"]
        info, nuevas, rh = {"perdido": False, "cancelado": False}, set(), perfil.rehacer
        entrada = perfil.consolidacion.entrada(progreso)
        paquete = self._paquete_vigente(trabajo) if entrada is not None else None
        if paquete is None:
            return gastado, info, nuevas
        for urs_id in rh.bloqueos_a_pedir(alm.filas_de(self._get_db(), tid), paquete, entrada):
            paquete = self._paquete_vigente(trabajo)
            if paquete is None:
                break
            antes = rh.filas_con_riesgo(alm.filas_de(self._get_db(), tid), urs_id)
            tanda = rh.tanda_dirigida(urs_id, paquete, trabajo["plan"], True, rh.MOTIVO_BLOQUEO)
            mensaje = perfil.mensaje_usuario(tanda, paquete)
            reserva = lector_lecturas.techo_usd(perfil.agente, modelo, len(mensaje))
            causa, res, costo = self._llamada_reservada(
                trabajo, perfil, gastado, techo, tanda["id"], reserva,
                lambda envolver: perfil.redactar_tanda(tanda, paquete, envolver(prov), modelo=modelo, tope_usd=reserva),
                lambda db, r, c: self._registrar_corrida(db, perfil, trabajo, tanda, mensaje, r, c))
            if causa is not None:
                info.update(perdido=causa == "perdido", cancelado=causa == "cancelado")
                break
            gastado = round(gastado + costo, 6)
            if res["resultado"] != "redactado":
                if not alm.guardar_avance(self._get_db(), tid, tandas_hechas=len(hechas), gastado_usd=gastado, progreso=progreso,
                                          descartados=descartados, duenio=self._duenio):
                    info["perdido"] = True
                break
            if not self._guardar_dirigida(trabajo, perfil, paquete, tanda, urs_id, res, costo, hechas, progreso, descartados,
                                          aviso="redactado_por_bloqueo"):
                info["perdido"] = True
                break
            agregadas = rh.filas_con_riesgo(alm.filas_de(self._get_db(), tid), urs_id) - antes
            nuevas |= agregadas
            entrada.setdefault("bloqueos", []).append({"urs": urs_id, "r": "riesgo_redactado" if agregadas else "sin_riesgo_valido"})
            if not alm.guardar_avance(self._get_db(), tid, tandas_hechas=len(hechas), gastado_usd=gastado, progreso=progreso,
                                      descartados=descartados, duenio=self._duenio):
                info["perdido"] = True
                break
        if nuevas:
            self._aud(trabajo, perfil, "consolidacion", f"Trabajo {tid}: {len(nuevas)} riesgo(s) de bloqueo nuevo(s).")
        return gastado, info, nuevas

    def _guardar_dirigida(self, trabajo, perfil, paquete, tanda, urs_id, res, costo, hechas, progreso, descartados,
                          aviso: str = "redactado_por_exclusion") -> bool:
        """Guarda de una tanda dirigida solo los riesgos de ese requisito (una exclusion no se admite). La tanda entra al plan si dejo
        algo. False = el trabajo ya no es mio."""
        tid, pid = trabajo["id"], trabajo["project_id"]
        db = self._get_db()
        otras = [f for f in alm.filas_de(db, tid) if f["estado"] != "descartado"]
        vinculos = [v for v in res.get("vinculos") or [] if urs_id in v["item"]["campos"]["urs"]]
        vinculadas = []

        def anotar(fila_id, campos, origenes=None):
            ok = alm.actualizar_campos(db, tid, fila_id, perfil.residual.marcar(campos) if perfil.residual else campos, self._duenio,
                                       origenes=origenes)
            vinculadas.append(fila_id)
            return ok
        sueltos, _n = unir_vinculos(perfil.vincular, vinculos, otras, anotar)
        propios = [i for i in list(res["items"]) + list(sueltos) if i.get("clase") != "exclusion"]
        previos = [f["texto"] for f in otras]
        existentes = [e["texto"] for t in trabajo["plan"] for e in t.get("existentes") or [] if isinstance(e.get("texto"), str)]
        items, extra = perfil.repetidos(propios, previos, existentes, previas=otras)
        items = [i for i in items if i["clase"] == "riesgo" and urs_id in i["campos"]["urs"]]
        for motivos in (res["descartados"], extra):
            for motivo, k in motivos.items():
                descartados[motivo] = descartados.get(motivo, 0) + k
        if not items and not vinculadas:
            if res.get("al_ira"):      # lo que se saco por ser solo de infraestructura igual queda a la vista, en la entrada de la consolidacion
                entrada = perfil.consolidacion.entrada(progreso)
                if entrada is not None:
                    entrada["al_ira"] = list(entrada.get("al_ira") or []) + list(res["al_ira"])
            return True
        guardar = []
        for it in perfil.enriquecer(items, paquete):
            campos = perfil.campos_de_item(it)
            campos = perfil.residual.marcar(campos) if perfil.residual else campos
            guardar.append({**it, "campos": {**campos, "consolidacion": [{"c": aviso}]}})
        if not alm.agregar_tandas(db, tid, [tanda], self._duenio):
            return False
        trabajo["plan"] = list(trabajo["plan"]) + [tanda]
        trabajo["tandas_total"] = len(trabajo["plan"])
        if not alm.agregar_items(db, tid, pid, tanda["id"], guardar, self._duenio):
            return False
        hechas.add(tanda["id"])
        progreso.append({"tanda": tanda["id"], "resultado": "redactado", "requisitos": len(guardar), "descartados": dict(res["descartados"]),
                         "costo_usd": round(costo, 6), "intentos": res["uso"].get("intentos", 0), "error": None, "sin_aceptados": False,
                         **({"al_ira": res["al_ira"]} if res.get("al_ira") else {})})
        return True

    def _rehacer_controles(self, trabajo, perfil, prov, gastado, techo, n_hechas, progreso, descartados):
        """Los controles que la consolidacion senalo y la fila no usa, por lotes, con la lectura de residuales. Lo que no se lea queda con
        su aviso. Devuelve (gastado, info)."""
        tid, modelo = trabajo["id"], trabajo["modelo"]
        info = {"perdido": False, "cancelado": False}
        rh, lectura = perfil.rehacer, perfil.residual
        entrada = perfil.consolidacion.entrada(progreso)
        if lectura is None or entrada is None:
            return gastado, info
        pendientes = rh.controles_pendientes(alm.filas_de(self._get_db(), tid))
        n, resultados = 0, {}
        for desde in range(0, len(pendientes), config.RA_RESIDUAL_LOTE):
            paquete = self._paquete_vigente(trabajo)
            if paquete is None:
                break
            pedazo = pendientes[desde:desde + config.RA_RESIDUAL_LOTE]
            por_id = {f["id"]: f for f in alm.filas_de(self._get_db(), tid)}
            lote = lectura.armar_lote([rh.para_leer(por_id[fid], aviso) for fid, aviso in pedazo], paquete)
            reserva = lector_lecturas.techo_usd(lectura.AGENTE, modelo, len(lote["mensaje"]))
            n += 1
            causa, res, costo = self._llamada_reservada(
                trabajo, perfil, gastado, techo, f"K{n}", reserva,
                lambda envolver: lectura.verificar_lote(lote, envolver(prov), modelo=modelo, tope_usd=reserva),
                lambda db, r, c: self._registrar_residual(db, trabajo, lectura, lote, r, c))
            if causa is not None:
                info.update(perdido=causa == "perdido", cancelado=causa == "cancelado")
                break
            gastado = round(gastado + costo, 6)
            db = self._get_db()
            ok = res["resultado"] == "verificado"
            if ok:
                for (fid, aviso), it in zip(pedazo, lote["items"]):
                    fila = next(f for f in alm.filas_de(db, tid) if f["id"] == fid)
                    campos, origenes, resultado = rh.aplicar_control(fila, aviso, res["veredictos"].get(it["id"]), it["fuente"], paquete)
                    if alm.actualizar_campos(db, tid, fid, campos, self._duenio, origenes=origenes):
                        entrada.setdefault("controles", []).append({"fila": fid, "r": resultado})
                        resultados[resultado] = resultados.get(resultado, 0) + 1
                        avisos = entrada.get("avisos") or {}
                        if resultado in ("sumado", "sin_efecto") and avisos.get("control_no_aprovechado"):
                            avisos["control_no_aprovechado"] -= 1
                            if resultado == "sumado":
                                avisos["control_sumado"] = avisos.get("control_sumado", 0) + 1
                            if not avisos["control_no_aprovechado"]:
                                del avisos["control_no_aprovechado"]
            if not alm.guardar_avance(db, tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso, descartados=descartados,
                                      duenio=self._duenio):
                info["perdido"] = True
                break
            if not ok:
                break
        if resultados:
            self._aud(trabajo, perfil, "consolidacion", f"Trabajo {tid}: controles senalados leidos: "
                      + ", ".join(f"{k} {v}" for k, v in sorted(resultados.items())) + ".")
        return gastado, info

    def _retirar_inoperantes(self, trabajo, perfil):
        """El control que la cadena ya juzgo inoperante sale de la fila y queda anotado como considerado (sin llamada al modelo)."""
        tid, n = trabajo["id"], 0
        db = self._get_db()
        for fila in alm.filas_de(db, tid):
            hecho = perfil.rehacer.retirar_inoperante(fila)
            if hecho and alm.actualizar_campos(db, tid, fila["id"], hecho[0], self._duenio, origenes=hecho[1]):
                n += 1
        if n:
            self._aud(trabajo, perfil, "consolidacion", f"Trabajo {tid}: {n} control(es) que no se cuentan, quedan a la vista en su fila.")

    def _revisar_criticas(self, trabajo, perfil):
        """Ningun requisito de criticidad alta queda sin riesgo sin que se vea: la exclusion se senala (sin llamada al modelo)."""
        tid, paquete = trabajo["id"], self._paquete_vigente(trabajo)
        if paquete is None:
            return
        db = self._get_db()
        for fila_id, campos in perfil.consolidacion.revisar_criticas(alm.filas_de(db, tid), paquete).items():
            alm.actualizar_campos(db, tid, fila_id, campos, self._duenio)

    # ── coherencia de cada fila con su estado final ───────────────────────
    def _leer_coherencia(self, trabajo, perfil, prov, gastado, techo, n_hechas, progreso, descartados):
        """Lee por lotes las filas todavia no leidas (clave `<trabajo>:H<n>:<k>`) y aplica lo que el perfil decida. La entrada nace
        `no_realizada` y solo pasa a `leida` si se leyo todo: cualquier freno o falla queda a la vista. Devuelve (gastado, info: perdido,
        cancelado). Nunca imprime ni audita texto."""
        tid, modelo = trabajo["id"], trabajo["modelo"]
        coh, info = perfil.coherencia, {"perdido": False, "cancelado": False}
        pendientes = coh.pendientes(alm.filas_de(self._get_db(), tid), progreso)
        entrada = {"tanda": coh.PASO, "resultado": "no_realizada", "lotes": 0, "costo_usd": 0.0, "filas": len(pendientes), "leidas": [],
                   "reescritos": 0, "corregidos": 0, "avisos": {}, "causa": None}
        progreso.append(entrada)
        paquete = self._paquete_vigente(trabajo)
        if paquete is not None and pendientes:      # lo que se corrige sin modelo va antes: la lectura ve la fila ya corregida
            db = self._get_db()
            for fid, campos in coh.preparar(pendientes, paquete).items():
                alm.actualizar_campos(db, tid, fid, campos, self._duenio)
            ids = {f["id"] for f in pendientes}
            pendientes = [f for f in alm.filas_de(db, tid) if f["id"] in ids]
        # el conteo del bloque es el de las filas que muestran el aviso (tambien las que corrigio la lectura de residuales), una sola vez
        contadas = {i for p in progreso for i in p.get("corregidas") or []}
        corregidas = [f["id"] for f in pendientes if f["id"] not in contadas and coh.con_inicial_corregida(f)]
        if corregidas:
            entrada["corregidas"] = corregidas
            entrada["corregidos"] = entrada["avisos"]["inicial_d_corregido"] = len(corregidas)

        def guardar() -> bool:
            return alm.guardar_avance(self._get_db(), tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso,
                                      descartados=descartados, duenio=self._duenio)
        for n, desde in enumerate(range(0, len(pendientes), config.RA_COHERENCIA_LOTE), 1):
            paquete = self._paquete_vigente(trabajo)
            if paquete is None:
                entrada["causa"] = "fuentes_cambiaron"
                break
            pedazo = pendientes[desde:desde + config.RA_COHERENCIA_LOTE]
            lote = coh.armar_lote(pedazo, paquete)
            reserva = lector_lecturas.techo_usd(coh.AGENTE, modelo, len(lote["mensaje"]))
            causa, res, costo = self._llamada_reservada(
                trabajo, perfil, gastado, techo, f"H{n}", reserva,
                lambda envolver: coh.verificar_lote(lote, envolver(prov), modelo=modelo, tope_usd=reserva),
                lambda db, r, c: self._registrar_coherencia(db, trabajo, coh, lote, r, c))
            if causa is not None:
                info.update(perdido=causa == "perdido", cancelado=causa == "cancelado")
                entrada["causa"] = causa
                break
            gastado = round(gastado + costo, 6)
            entrada["costo_usd"] = round(entrada["costo_usd"] + costo, 6)
            entrada["lotes"] = n
            if res["resultado"] != "verificado":
                entrada["causa"] = (res.get("error") or {}).get("codigo") or "otro"
                break
            db = self._get_db()
            hecho = coh.aplicar(alm.filas_de(db, tid), lote, res["veredictos"], paquete, trabajo["plan"])
            escritas = [fid for fid, campos in hecho["campos"].items() if alm.actualizar_campos(db, tid, fid, campos, self._duenio)]
            sin_escribir = set(hecho["campos"]) - set(escritas)      # no cuentan como leidas: la lectura queda incompleta, a la vista
            fuera = [fid for fid in hecho.get("descartar") or []
                     if alm.descartar_por_consolidacion(db, tid, fid, None, self._duenio, motivo="riesgo_sobre_alcance")]
            sin_escribir |= set(hecho.get("descartar") or []) - set(fuera)
            if fuera:
                descartados["riesgo_sobre_alcance"] = descartados.get("riesgo_sobre_alcance", 0) + len(fuera)
                if len(fuera) == len(hecho["descartar"]):      # con un riesgo sin descartar, excluir su requisito se contradiria
                    for item in hecho["excluir"]:
                        if not alm.agregar_items(db, tid, trabajo["project_id"], item["tanda"], [item], self._duenio, sumar=True):
                            info["perdido"] = True
                            return gastado, info
            entrada["leidas"] += [f["id"] for f in pedazo if f["id"] not in sin_escribir]
            if sin_escribir:
                entrada["causa"] = "sin_escribir"
                break
            for clave in ("reescritos", "corregidos"):
                entrada[clave] += hecho["informe"][clave]
            for codigo, k in hecho["informe"]["avisos"].items():
                entrada["avisos"][codigo] = entrada["avisos"].get(codigo, 0) + k
            if not guardar():
                info["perdido"] = True
                break
        if info["perdido"]:
            return gastado, info
        if len(entrada["leidas"]) >= len(pendientes):
            entrada["resultado"] = "leida"
        if not guardar():
            info["perdido"] = True
            return gastado, info
        motivo = f" (causa: {entrada['causa']})" if entrada["causa"] else ""
        self._aud(trabajo, perfil, "coherencia",
                  f"Trabajo {tid}: coherencia {'leida' if entrada['resultado'] == 'leida' else 'no realizada'}: {len(entrada['leidas'])} de "
                  f"{len(pendientes)} fila(s), {entrada['reescritos']} fundamento(s) reescrito(s), {entrada['corregidos']} valor(es) inicial(es) "
                  f"corregido(s){motivo}, "
                  f"costo USD {entrada['costo_usd']}.")
        return gastado, info

    def _registrar_coherencia(self, db, trabajo, coh, lote, res, costo):
        """Una corrida por lote: la entrada va como huella y largo; la salida lleva ids de fila y valores cerrados, nunca texto."""
        uso = dict(res["uso"])
        uso["costo_usd"] = costo
        votos = res["veredictos"]
        registro = {"resultado": res["resultado"], "uso": uso, "error": res["error"], "categoria_propuesta": None,
                    "items": [{"id": i["fila_id"], "inicial_descuenta": votos[i["id"]]["inicial_descuenta"],
                               "deteccion_inicial": votos[i["id"]]["deteccion_inicial"],
                               "requisitos_ajenos": len(votos[i["id"]]["requisitos_ajenos"]), "reescribe": bool(votos[i["id"]]["fundamento"])}
                              for i in lote["items"] if i["id"] in votos]}
        try:
            return bitacora.registrar(db, agente=coh.AGENTE, project_id=trabajo["project_id"], usuario=alm.usuario_de(trabajo),
                                      entrada=lote["mensaje"], salida=registro)
        except Exception as e:
            print(f"[REDACTOR] No se pudo registrar la corrida: {type(e).__name__}")
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            return None

    # ── segunda lectura ───────────────────────────────────────────────────
    @staticmethod
    def _solo_verifica(trabajo, hechas) -> bool:
        """Una pasada sin tandas por redactar de un trabajo que hace la segunda lectura (p. ej. «verificar lo pendiente»)."""
        return bool((trabajo.get("versiones") or {}).get("verificador")) and bool(trabajo["plan"]) \
            and all(t["id"] in hechas for t in trabajo["plan"] if not t.get("dirigida"))

    def _cerrar_listo(self, tid, gastado) -> str:
        """Cierra una pasada de solo verificacion como `listo` (sin error): lo no verificado queda sin veredicto y se puede reintentar."""
        if not alm.finalizar(self._get_db(), tid, estado="listo", error_codigo=None, gastado_usd=gastado, duenio=self._duenio):
            return "perdido"
        return "listo"

    @staticmethod
    def _marcas_de(perfil, item, paquete) -> dict:
        """La marca de pregunta (brecha inferida) de un item recien redactado. Ante un fallo del perfil, una brecha se pregunta."""
        try:
            inferida = bool(perfil.verificacion.es_inferida(item, paquete))
        except Exception:
            inferida = item.get("clase") == "brecha"
        return {"_pregunta": {"inf": True}} if inferida else {}

    @staticmethod
    def _quiere_verificar(trabajo, perfil) -> bool:
        """El trabajo decide al crearse si verifica (`versiones.verificador`); sin eso o sin la declaracion del tipo, nada cambia."""
        return getattr(perfil, "verificacion", None) is not None and bool((trabajo.get("versiones") or {}).get("verificador"))

    def _verificar(self, trabajo, perfil, prov, gastado, techo, n_hechas, progreso, descartados):
        """Segunda lectura de los items propuestos que todavia no tienen veredicto, en lotes de hasta 15. Cada lote usa la reserva y el cierre
        del libro como una tanda (clave `<trabajo>:V<n>:<k>`). Devuelve (gastado, info); info: perdido, cancelado, lotes, costo_usd,
        veredictos {veredicto: n} y causas {causa: n}. Nunca imprime ni audita texto: solo ids, conteos y codigos."""
        tid, pid, tipo = trabajo["id"], trabajo["project_id"], trabajo["tipo"]
        ver = perfil.verificacion
        info = {"perdido": False, "cancelado": False, "lotes": 0, "costo_usd": 0.0, "veredictos": {}, "causas": {}}
        modelo_v = config.modelo_de(vi.AGENTE)
        db = self._get_db()
        fuentes = self._fuentes_de(db, pid, tipo, trabajo.get("alcance"))
        filas = alm.filas_de(db, tid)
        pendientes = alm.filas_por_verificar(filas, ver.clases)
        if not pendientes:
            return gastado, info
        listos, resultados = [], {}
        if not fuentes.get("ok") or fu.huella_paquete(fuentes["paquete"]) != trabajo["huella_fuentes"]:
            entradas = [{"fila_id": f["id"], "texto": f["texto"], "fuentes": []} for f in pendientes]
            por_fila = {e["fila_id"]: e for e in entradas}
            cambiaron = True
        else:
            entradas = ver.items(pendientes, fuentes["paquete"])
            por_fila = {e["fila_id"]: e for e in entradas}
            cambiaron = False

        def sin_verificar(entrada, causa):
            resultados[entrada["fila_id"]] = {"v": "sin_verificar", "m": "ninguno", "f": [], "c": causa, "vv": alm.VERSION_VERIFICADOR,
                                              "th": alm.huella_texto_visto(vi._san(entrada["texto"]))}
            info["causas"][causa] = info["causas"].get(causa, 0) + 1

        for f in pendientes:        # lo que no se puede armar (sin fuentes, texto o fuente demasiado largos) queda sin verificar, a la vista
            e = por_fila.get(f["id"])
            if e is None:
                continue
            if cambiaron:
                sin_verificar(e, "fuentes_cambiaron")
                continue
            try:
                self._armar_lote([{"id": "i01", "texto": e["texto"], "fuentes": e["fuentes"]}])
                listos.append(e)
            except ValueError:
                sin_verificar(e, "lote_invalido")

        def guardar(parcial) -> bool:
            return not parcial or alm.guardar_veredictos(self._get_db(), perfil, tid, pid, parcial, self._duenio)

        def resto(causa):
            for e in listos[consumidos:]:
                sin_verificar(e, causa)

        consumidos, n = 0, 0
        while consumidos < len(listos):
            pedazo = listos[consumidos:consumidos + vi.LOTE_MAX]
            n += 1
            lote = self._armar_lote([{"id": f"i{k:02d}", "texto": e["texto"], "fuentes": e["fuentes"]} for k, e in enumerate(pedazo, 1)])
            db = self._get_db()
            sit = alm.situacion(db, tid, self._duenio)
            if sit == "perdido":
                info["perdido"] = True
                break
            if sit == "cancelar":
                info["cancelado"] = True
                break
            if not self._verificacion_habilitada(tipo):
                resto("apagado")
                break
            if not self._consentimiento(db, pid):
                resto("sin_consentimiento")
                break
            fr = self._fuentes_de(db, pid, tipo, trabajo.get("alcance"))
            if not fr.get("ok") or fu.huella_paquete(fr["paquete"]) != trabajo["huella_fuentes"]:
                resto("fuentes_cambiaron")
                break
            reserva = lector_lecturas.techo_usd(vi.AGENTE, modelo_v, len(lote["mensaje"]))
            if gastado + reserva > techo:
                resto("tope")
                break
            lugar = self._lugar(tid)
            if lugar in ("perdido", "parar"):
                info["perdido"] = True
                break
            if lugar == "cancelar":
                info["cancelado"] = True
                break
            if not self._consentimiento(self._get_db(), pid):
                self._soltar_lugar()
                resto("sin_consentimiento")
                break
            tope = lector_lecturas.tope_usd()
            barridas = []
            try:
                if tope is None:
                    raise lector_lecturas.ErrorLectura("tope_mal_configurado", "tope", estado=503)
                k = alm.reservas_de_tanda(db, pid, tid, f"V{n}") + 1
                reserva_id = transaccion_proyecto(db, pid, lambda d: alm.reservar(
                    d, pid, tid, clave=f"{tid}:V{n}:{k}", reserva_usd=reserva, tope=tope, usuario=alm.usuario_de(trabajo), barridas=barridas))
            except lector_lecturas.ErrorLectura as e:
                self._soltar_lugar()
                if e.razon == "sin_acceso":
                    info["perdido"] = True      # el proyecto se borro: las filas se fueron con el
                    break
                resto("tope" if e.razon == "tope_proyecto" else "sin_reserva")
                break
            except alm.ErrorRedactor:
                self._soltar_lugar()
                resto("sin_reserva")
                break
            except BaseException:
                self._soltar_lugar()
                raise
            self._barridas(trabajo, perfil, barridas)
            self._release_db()
            try:
                try:
                    res = self._verificar_lote(lote, _ProveedorLatido(prov, lambda: self._latir(tid, reserva_id)), modelo=modelo_v, tope_usd=reserva)
                finally:
                    self._soltar_lugar()
            except Exception:
                # el verificador no tendria que lanzar: si lo hace, el lote se cobra con la reserva y queda sin verificar (falla cerrada)
                self._cerrar_libro(trabajo, perfil, self._get_db(), reserva_id, False, reserva, reserva)
                gastado = round(gastado + reserva, 6)
                info["costo_usd"] += reserva
                resto("error_proveedor")
                break
            db = self._get_db()
            ok = res["resultado"] == "verificado"
            costo = float(res["uso"].get("costo_usd") or 0.0)
            cod = (res.get("error") or {}).get("codigo") or "otro"
            if not ok:
                costo = costo_con_reserva(costo, res["resultado"], cod, reserva)      # sin uso informado no se da por gratis
            lote_res = {}
            for it, r in zip(pedazo, res["items"]):
                visto = next(x["texto_visto"] for x in lote["items"] if x["id"] == r["id"])
                lote_res[it["fila_id"]] = {"v": r["veredicto"], "m": r["motivo"], "f": r["fragmentos"], "c": r["causa"], "vv": alm.VERSION_VERIFICADOR,
                                           "th": alm.huella_texto_visto(visto)}
                v = r["veredicto"]
                info["veredictos"][v] = info["veredictos"].get(v, 0) + 1
                if r["causa"]:
                    info["causas"][r["causa"]] = info["causas"].get(r["causa"], 0) + 1
            corrida = self._registrar_verificacion(db, perfil, trabajo, n, lote, res, lote_res, [e["fila_id"] for e in pedazo], costo)
            self._cerrar_libro(trabajo, perfil, db, reserva_id, ok, costo, reserva, corrida)
            gastado = round(gastado + costo, 6)
            info["costo_usd"] = round(info["costo_usd"] + costo, 6)
            info["lotes"] += 1
            consumidos += len(pedazo)
            if not guardar(lote_res) or not alm.guardar_avance(db, tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso,
                                                                descartados=descartados, duenio=self._duenio):
                info["perdido"] = True
                break
            if res["resultado"] == "error_proveedor":
                resto("error_proveedor")        # un fallo del proveedor corta la fase: no se sigue pagando contra un servicio caido
                break
        if info["perdido"]:
            return gastado, info
        if not guardar(resultados):      # lo que quedo sin verificar (y su causa) se anota; lo cancelado queda sin veredicto
            info["perdido"] = True
            return gastado, info
        if info["lotes"] or resultados:
            sinv = sum(info["causas"].values())
            progreso.append({"tanda": "VERIF", "resultado": "verificado" if not sinv else "parcial", "lotes": info["lotes"],
                             "costo_usd": round(info["costo_usd"], 6), "causas": dict(sorted(info["causas"].items()))})
            if not alm.guardar_avance(self._get_db(), tid, tandas_hechas=n_hechas, gastado_usd=gastado, progreso=progreso,
                                      descartados=descartados, duenio=self._duenio):
                info["perdido"] = True
                return gastado, info
            v = info["veredictos"]
            self._aud(trabajo, perfil, "verificacion",
                      f"Trabajo {tid}: segunda lectura de {len(pendientes)} item(s) en {info['lotes']} lote(s): sostenido {v.get('sostenido', 0)}, "
                      f"parcial {v.get('parcial', 0)}, no sostenido {v.get('no_sostenido', 0)}, sin verificar {sum(info['causas'].values())}"
                      f"{' (causas: ' + ', '.join(f'{c} {k}' for c, k in sorted(info['causas'].items())) + ')' if info['causas'] else ''}, "
                      f"costo USD {round(info['costo_usd'], 6)}.")
        return gastado, info

    def _registrar_verificacion(self, db, perfil, trabajo, n, lote, res, lote_res, fila_ids, costo):
        """Una corrida por lote en la bitacora (agente `verificador`): la entrada va como huella y largo; la salida lleva solo ids de fila,
        veredicto, motivo, desplazamientos y causa. Nunca el texto de un item, de un fragmento ni de una fuente."""
        uso = dict(res["uso"])
        uso["costo_usd"] = costo
        registro = {"resultado": res["resultado"], "uso": uso, "error": res["error"], "categoria_propuesta": None, "lote": n,
                    "items": [{"id": i, **{k: lote_res[i][k] for k in ("v", "m", "f", "c")}} for i in fila_ids]}
        try:
            return bitacora.registrar(db, agente=vi.AGENTE, project_id=trabajo["project_id"], usuario=alm.usuario_de(trabajo),
                                      entrada=lote["mensaje"], salida=registro)
        except Exception as e:
            print(f"[REDACTOR] No se pudo registrar la corrida: {type(e).__name__}")
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            return None

    def _registrar_corrida(self, db, perfil, trabajo, tanda, mensaje: str, res: dict, costo: float):
        """Una corrida por tanda en la bitacora: huella y tamano de la entrada, resultado y uso; nunca el texto de los items."""
        uso = dict(res["uso"])
        uso["costo_usd"] = costo
        registro = {"resultado": res["resultado"], "uso": uso, "error": res["error"], "categoria_propuesta": None,
                    "tanda": tanda["id"], "requisitos": len(res["items"]), "descartados": res["descartados"]}
        try:
            return bitacora.registrar(db, agente=perfil.agente, project_id=trabajo["project_id"], usuario=alm.usuario_de(trabajo),
                                      entrada=mensaje, salida=registro)
        except Exception as e:
            print(f"[REDACTOR] No se pudo registrar la corrida: {type(e).__name__}")
            try:
                db.execute("ROLLBACK")
            except Exception:
                pass
            return None
