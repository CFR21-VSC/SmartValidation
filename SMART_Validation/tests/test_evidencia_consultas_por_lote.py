"""N+1 en evidencias: POST /evidence/batch y la subida masiva hacen consultas constantes (no una por id).
Mismo servidor de prueba que test_rendimiento_servidor (R2 falso + conteo de SQL), base descartable."""
import base64
import sqlite3

from test_rendimiento_servidor import Ent, PNG_BYTES, P, cid, ent, uri  # noqa: F401  (ent es la fixture)


def _selects_evidencia(lineas):
    return [l for l in lineas if l.startswith("sql SELECT") and "FROM evidence_images" in l]


def test_batch_hace_una_consulta_de_imagenes_sea_cual_sea_el_tamano(ent):
    def lote(n):
        return ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/batch",
                          json={"ids": [cid(f"pre{i}") for i in range(n)]})
    r3, l3 = ent.medir(lambda: lote(3))
    r20, l20 = ent.medir(lambda: lote(20))
    assert r3.status_code == r20.status_code == 200
    assert len(r3.json()["results"]) == 3 and len(r20.json()["results"]) == 20
    assert all(v and v.startswith("data:image/png") for v in r20.json()["results"].values())
    assert len(_selects_evidencia(l3)) == len(_selects_evidencia(l20)) == 1, (l3, l20)


def test_batch_mantiene_null_para_ajenos_inexistentes_e_invalidos(ent):
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence/batch",
                   json={"ids": [cid("pre1"), cid("noexiste"), "otro_proyecto_x", "con espacio", 5, cid("enr2")]})
    res = r.json()["results"]
    assert res[cid("pre1")].startswith("data:image/png")
    assert res[cid("noexiste")] is None and res["otro_proyecto_x"] is None
    assert res[cid("enr2")] == "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
    assert "con espacio" not in res and list(res)[0] == cid("pre1")


def test_subida_masiva_consultas_constantes(ent):
    def subir(prefijo, n):
        return ent.llamar("ana", "POST", f"/api/projects/{P}/evidence",
                          json={"images": {cid(f"{prefijo}{i}"): uri(f"{prefijo}{i}") for i in range(n)}})
    r3, l3 = ent.medir(lambda: subir("a", 3))
    r15, l15 = ent.medir(lambda: subir("b", 15))
    assert r3.json() == {"ok": True, "saved": 3} and r15.json() == {"ok": True, "saved": 15}
    assert len(_selects_evidencia(l3)) == len(_selects_evidencia(l15)), (_selects_evidencia(l3), _selects_evidencia(l15))
    assert len(_selects_evidencia(l15)) <= 3     # prefetch de filas + uso del proyecto + tamano de lo que se reemplaza
    # reenviar lo mismo: idempotente (igual), sin escrituras nuevas
    r, lin = ent.medir(lambda: subir("b", 15))
    assert r.json() == {"ok": True, "saved": 15}
    assert not [l for l in lin if l.startswith("sql INSERT INTO evidence_images")]


def test_subida_masiva_sigue_rechazando_ids_de_otro_proyecto(ent):
    c = sqlite3.connect(ent.db)
    otro = "proj_1900000702_bbbbbb_PLA-001_evidence_x"
    c.execute("INSERT INTO evidence_images (compound_id, project_id, data, size_bytes, updated_at, sha256) "
              "VALUES (?,?,?,?,?,?)", (otro, "proj_1900000702_bbbbbb", uri("z"), 10, 1.0, "d" * 64))
    c.commit()
    c.close()
    r = ent.llamar("ana", "POST", f"/api/projects/{P}/evidence", json={"images": {cid("buena"): uri("buena"), otro: uri("y")}})
    assert r.status_code == 403
    c = sqlite3.connect(ent.db)
    assert c.execute("SELECT COUNT(*) FROM evidence_images WHERE compound_id=?", (cid("buena"),)).fetchone()[0] == 0
    c.close()


