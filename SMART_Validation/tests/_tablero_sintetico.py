"""Proyecto sintetico para las pruebas del tablero de trazabilidad (sin datos reales de ningun cliente).

`entrada_sintetica(n_req, n_casos, n_evid)` devuelve la entrada de `tablero_excel.modelo.armar_modelo` con documentos
URS, FRS, RA, PIQ, POQ, PPQ, IOQ, NCR y VSR, pruebas ejecutadas, ejecuciones y evidencias. Con un requisito de cada
veinte sin caso, un caso sin evidencia de cada once, un caso no conforme con desvio y uno sin, para que todos los
huecos del tablero tengan algo que mostrar.
"""
import time

CRIT = ["CRÍTICO", "ALTO", "MEDIO", "BAJO"]
PROYECTO = "proj_1800000000_abcdef"


def _celda(t, **kw):
    return {"text": t, **kw}


def _doc(tipo, codigo, secciones, version="1.0"):
    return {"schemaVersion": "1.0", "type": tipo, "package": {"code": "SINT-001", "systemName": "Sistema Sintético"},
            "document": {"code": codigo, "version": version, "headerTitle": f"Documento {tipo} sintético", "status": "Borrador"},
            "trazabilidad": {"recibeDe": ["URS"], "alimentaA": ["MTR"]}, "secciones": secciones}


def entrada_sintetica(n_req=40, n_casos=80, n_evid=120, firmas="parcial", proyecto_extra=None, con_pack=False):
    n_req = max(1, n_req)
    reqs, ras, urs_rows = [], [], [{"subheader": "7.1 Requisitos funcionales"}]
    for i in range(1, n_req + 1):
        nf = i % 10 == 0
        rid = f"URS-NF-{i // 10:03d}" if nf else f"URS-{i:03d}"
        reqs.append(rid)
        urs_rows.append([_celda(rid), _celda(f"MAN §{i}"), f"El sistema deberá cumplir la función {i}.", _celda("M"), _celda(CRIT[i % 4])])
    urs = _doc("URS", "URS-SINT-001", [{"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "numero": 7,
                                       "columnas": ["URS-ID", "Fuente", "El sistema DEBERÁ...", "Tipo", "Criticidad"], "filas": urs_rows}])
    ra_rows = [{"subheader": "Riesgos"}]
    for i, rid in enumerate(reqs, 1):
        ra_rows.append({"id": f"RA-{i:03d}", "urs": rid, "peligro": f"Falla de la función {i}.", "S": 1 + i % 3, "P": 1 + (i // 3) % 3,
                        "D": 1 + (i // 9) % 3, "control": "Control documentado.", "RR": 1 + i % 3})
    ra = _doc("RA", "RA-SINT-001", [{"tipo": "tabla-fmea", "titulo": "MATRIZ FMEA", "numero": 4, "filas": ra_rows}])
    frs_rows = [[_celda(f"FRS-{i:03d}"), _celda(rid), f"Implementa {rid}", _celda("Funcional"), _celda(CRIT[i % 4])]
                for i, rid in enumerate(reqs, 1)]
    frs = _doc("FRS", "FRS-SINT-001", [{"tipo": "tabla", "titulo": "REQUERIMIENTOS FUNCIONALES", "columnas": ["FRS-ID", "URS Origen", "Descripción", "Tipo", "Criticidad"], "filas": frs_rows}])
    fases = [("IQ", "PIQ", "IIQ"), ("OQ", "POQ", "IOQ"), ("PQ", "PPQ", "IPQ")]
    tcs = {f: [] for f, _, _ in fases}
    informes = {f: [] for f, _, _ in fases}
    pruebas, ejecuciones, evidencias = [], [], []
    ahora = time.time()
    n_ev = 0
    base = max(1, round(n_evid * 1.15 / max(1, n_casos)))
    cubiertos = [r for i, r in enumerate(reqs, 1) if i % 20 != 0]
    for k in range(1, n_casos + 1):
        fase = fases[0] if k % 5 == 1 else (fases[2] if k % 7 == 0 else fases[1])
        f = fase[0]
        num = len(tcs[f]) + 1
        tid = f"TC-{f}-{num:03d}"
        u = cubiertos[(k - 1) % len(cubiertos)]
        idx = reqs.index(u) + 1
        tcs[f].append({"tcId": tid, "titulo": f"Verificar función {idx}", "tipoTC": "POSITIVO", "grupo": f"Grupo {idx % 5}", "raScore": 9,
                       "nivel": "ALTO" if idx % 4 == 0 else "MEDIO", "ursVinculados": [u], "raVinculado": f"RA-{idx:03d}"})
        estado = "PASS" if k % 13 else "FAIL"
        if k % 17 == 0:
            estado = ""
        informes[f].append({"tcId": tid, "titulo": f"Verificar función {idx}", "tipoTC": "POSITIVO", "grupo": f"Grupo {idx % 5}",
                            "ursVinculados": [u], "raVinculado": f"RA-{idx:03d}", "nivel": "MEDIO", "estado": estado,
                            "ejecutor": "AB", "fechaEjecucion": "18/04/2026"})
        if k % 17:
            test_id = f"t{k}"
            evs = []
            quiere = 0 if k % 11 == 0 else max(1, base + (k % 3) - 1)
            for p in range(1, quiere + 1):
                if n_ev >= n_evid:
                    break
                n_ev += 1
                evs.append({"step": p, "uid": f"u{k}_{p}", "description": f"Captura del paso {p} del caso {tid}", "captureTimestamp": "2026-04-18 10:%02d" % (p % 60),
                            "originalFileName": f"captura_{k}_{p}.png"})
                cid = f"{PROYECTO}_{test_id}_evidence_u{k}_{p}"
                evidencias.append({"id": cid, "sha256": f"{n_ev:064x}", "size": 40000 + n_ev, "mime": "image/webp",
                                   "creada": ahora - 86400 * (k % 20), "creada_por": "analista"})
            pruebas.append({"id": test_id, "tcId": tid, "name": f"Verificar función {idx}", "groupId": "g1",
                            "resultado": estado, "finalized": bool(estado), "evidences": evs})
            ejecuciones.append({"test_id": test_id, "status": estado or None, "finalized": bool(estado),
                                "executed_by": "analista", "executed_by_name": "Ana Analista",
                                "executed_at": ahora - 86400 * (k % 20), "evidence_ids": [e["id"] for e in evidencias[len(evidencias) - len(evs):]] if evs else [],
                                "pasos": len(evs)})
    docs = [{"tipo": "URS", "codigo": "URS-SINT-001", "contenido": urs, "estado": "draft", "rev": 2, "actualizado": ahora - 5000, "actualizado_por": "admin"},
            {"tipo": "FRS", "codigo": "FRS-SINT-001", "contenido": frs, "estado": "draft", "rev": 1, "actualizado": ahora - 4000, "actualizado_por": "admin"},
            {"tipo": "RA", "codigo": "RA-SINT-001", "contenido": ra, "estado": "needs_revision", "rev": 1, "actualizado": ahora - 3000, "actualizado_por": "admin"}]
    for f, p, i in fases:
        if tcs[f]:
            docs.append({"tipo": p, "codigo": f"{p}-SINT-001", "estado": "draft", "rev": 1, "actualizado": ahora - 2000, "actualizado_por": "admin",
                         "contenido": _doc(p, f"{p}-SINT-001", [{"tipo": "matriz-tc", "titulo": "RESUMEN DE TEST CASES", "tcs": tcs[f]}])})
    if informes["OQ"]:
        docs.append({"tipo": "IOQ", "codigo": "IOQ-SINT-001", "estado": "draft", "rev": 1, "actualizado": ahora - 1000, "actualizado_por": "admin",
                     "contenido": _doc("IOQ", "IOQ-SINT-001", [{"tipo": "matriz-tc", "titulo": "MATRIZ DE RESULTADOS", "tcs": informes["OQ"]}])})
    no_conf = [t["tcId"] for t in tcs["OQ"] if informes["OQ"][tcs["OQ"].index(t)]["estado"] == "FAIL"]
    hall = [{"id": "NC-001", "tipo": "NC", "criticidad": "MAYOR", "tcRef": no_conf[0] if no_conf else "TC-OQ-001", "docOrigen": "IOQ-SINT-001",
             "descripcion": "Desvío de prueba.", "fechaApertura": "20/04/2026"},
            {"id": "NC-002", "tipo": "OBS", "criticidad": "MENOR", "tcRef": "TC-OQ-002", "docOrigen": "IOQ-SINT-001",
             "descripcion": "Observación menor.", "fechaApertura": "21/04/2026"}]
    capas = [{"ncId": "NC-001", "accionCorrectiva": "Corregir.", "accionPreventiva": "Prevenir.", "responsable": "Ana", "fechaCompromiso": "30/04/2026", "estadoCapa": "ABIERTA"},
             {"ncId": "NC-002", "accionCorrectiva": "Corregir.", "accionPreventiva": "Prevenir.", "responsable": "Ana", "fechaCompromiso": "30/04/2026",
              "fechaCierre": "25/04/2026", "estadoCapa": "VERIFICADA"}]
    docs.append({"tipo": "NCR", "codigo": "NCR-SINT-001", "estado": "draft", "rev": 1, "actualizado": ahora - 900, "actualizado_por": "admin",
                 "contenido": _doc("NCR", "NCR-SINT-001", [{"tipo": "ncr-registro-hallazgos", "titulo": "HALLAZGOS", "hallazgos": hall},
                                                           {"tipo": "ncr-plan-capa", "titulo": "CAPA", "capas": capas}])})
    docs.append({"tipo": "VSR", "codigo": "VSR-SINT-001", "estado": "draft", "rev": 1, "actualizado": ahora - 100, "actualizado_por": "admin",
                 "contenido": _doc("VSR", "VSR-SINT-001", [{"tipo": "texto", "titulo": "CONCLUSIÓN", "bloques": []}])})
    firmas_d = {"disponible": firmas != "sin", "documentos": {}}
    hash_vsr = None
    if firmas == "parcial":
        firmas_d["documentos"] = {"URS": {"estado": "aprobado", "sealed_at": "2026-05-01T12:00:00Z", "signers_total": 3, "signers_signed": 3},
                                  "RA": {"estado": "en_revision", "sealed_at": None, "signers_total": 2, "signers_signed": 1},
                                  "VSR": {"estado": "en_aprobacion", "sealed_at": None, "signers_total": 3, "signers_signed": 1}}
    elif firmas == "cerrado":
        firmas_d["documentos"] = {"VSR": {"estado": "aprobado", "sealed_at": "2026-06-01T12:00:00Z", "signers_total": 3, "signers_signed": 3}}
        firmas_d["fresca"] = True
        hash_vsr = "ab" * 32
    proyecto = {"id": PROYECTO, "codigo": "SINT-001", "nombre": "Proyecto sintético", "sistema": "Sistema Sintético", "tipo": "Software",
                "gamp": "GAMP 4", "cliente": "Cliente de prueba S.A.", "estado": "in_progress", "marca_blanca": False, "marca_blanca_nombre": ""}
    proyecto.update(proyecto_extra or {})
    return {"proyecto": proyecto, "documentos": docs, "firmas": firmas_d, "pruebas": pruebas, "ejecuciones": ejecuciones,
            "evidencias": evidencias, "pack": None, "emisor": "Admin de Prueba", "ahora": ahora,
            "vsr_hash_alfa": hash_vsr, "vsr_hash_omega": hash_vsr}
