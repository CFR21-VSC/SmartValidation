"""Modelo -> libro de openpyxl: hojas, indicadores, graficos nativos y formato.

Identidad visual DRP (folleto y tapas de libros): azul oscuro #203B4F dominante, verde lima #BFDF37 solo como acento, Calibri. Sin formulas
(salvo las reglas de formato condicional), sin macros, sin vinculos externos. Todo texto que empieza con = + - @ o
tabulacion se escribe como texto literal.
"""
import re
import time

from openpyxl import Workbook
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.chart import BarChart, LineChart, PieChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.chart.text import RichText
from openpyxl.drawing.text import CharacterProperties, Paragraph, ParagraphProperties
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.hyperlink import Hyperlink

from .modelo import (CRITICIDADES, FASES, NIVELES, R_CONFORME, R_NA, R_NO, R_OBS, R_PEND, R_CURSO, SIN_DATO)

# Paleta DRP (la del folleto y las tapas de los libros: tema-documentos.js, caratulaLibro). Todo color del libro sale de aca.
NAVY = "203B4F"          # azul oscuro DRP: portada y bandas de titulo (dominante)
AZUL = "2F5573"          # azul medio de la misma familia: encabezados de tabla y bandas de seccion
AZUL_SUAVE = "5F829C"    # azul claro de la familia: series secundarias de los graficos
LIMA = "BFDF37"          # verde lima DRP: acento (filetes, realce de tarjetas, pestanas). NUNCA para un estado
SUBTEXTO = "C3D0DC"      # texto secundario sobre el azul oscuro
BANDA = "EEF3F7"         # tinte muy claro de la familia: rayado de filas y fondo de tarjetas
GRIS_TXT, GRIS_LINEA = "465B6E", "D3DCE5"      # gris azulado: textos secundarios, lineas, titulos y ejes de graficos
TEXTO, LINK, BLANCO = "1B2B38", "1D5A93", "FFFFFF"
# Semantica de estados (distinguible sin conocer la marca): verde / ambar / rojo / gris; el lima no participa.
VERDE, VERDE_F = "1B5E20", "DCEFDC"
AMBAR, AMBAR_F = "7A4F00", "FFF0C7"
ROJO, ROJO_F = "8B1A1A", "F8D7D7"
GRIS_F = "E6EBF0"
OBS_T, OBS_F = "2F5A2A", "E3F1DE"                     # conforme con observaciones
G_OK, G_OBS, G_NO, G_PEND, G_NA, G_CURSO, G_OTRO = "2E7D32", "6FAF63", "C62828", "E0A100", "9AA5B1", "6C8EAD", "607D8B"

HOJAS = {"tablero": "Tablero", "traz": "Trazabilidad", "casos": "Casos de prueba", "evid": "Evidencias", "riesgos": "Riesgos",
         "desvios": "Desvíos", "docs": "Documentos", "huecos": "Huecos", "leer": "Cómo leer este libro",
         "obs": "Observaciones del armado", "apoyo": "Datos de apoyo"}
HEAD_ROW = 5
MAX_CELDA = 800

F_BASE = Font(name="Calibri", size=10, color=TEXTO)
F_NEG = Font(name="Calibri", size=10, bold=True, color=TEXTO)
F_ENC = Font(name="Calibri", size=10, bold=True, color=BLANCO)
F_LINK = Font(name="Calibri", size=10, color=LINK, underline="single")
THIN = Side(style="thin", color=GRIS_LINEA)
B_FILA = Border(bottom=THIN)
B_CAJA = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _fill(c):
    return PatternFill("solid", start_color=c, end_color=c)


class PlazoVencido(RuntimeError):
    pass


class Ctx:
    def __init__(self, modelo, emision_id, org, limite=None):
        self.m = modelo
        self.emision = emision_id
        self.org = org
        self.limite = limite
        self.filas = {}          # {clave de hoja: {id: fila}}

    def vigilar(self):
        if self.limite is not None and time.monotonic() > self.limite:
            raise PlazoVencido("Se superó el tiempo máximo para armar el libro.")


# ── escritura segura ─────────────────────────────────────────────────────────

_PROHIBIDOS = re.compile("[\ud800-\udfff\ufffe\uffff]")      # sustitutos sueltos y no-caracteres: rompen el XML o el guardado


def limpio(v, maximo=MAX_CELDA):
    s = _PROHIBIDOS.sub(" ", ILLEGAL_CHARACTERS_RE.sub(" ", "" if v is None else str(v)))
    return s[:maximo - 1] + "…" if len(s) > maximo else s


def poner(ws, fila, col, valor, *, font=F_BASE, fill=None, align=None, border=None, fmt=None, maximo=MAX_CELDA):
    """Escribe una celda. Un texto que empieza con = + - @ tabulacion o retorno queda como texto literal."""
    c = ws.cell(row=fila, column=col)
    if isinstance(valor, bool) or valor is None:
        valor = "" if valor is None else ("Sí" if valor else "No")
    if isinstance(valor, (int, float)):
        c.value = valor
        if fmt:
            c.number_format = fmt
    else:
        s = limpio(valor, maximo)
        c.value = s
        if s and s[0] in "=+-@\t\r":
            c.data_type = "s"
            c.quotePrefix = True
    c.font = font
    if fill:
        c.fill = _fill(fill)
    c.alignment = align or Alignment(vertical="top", wrap_text=True)
    if border:
        c.border = border
    return c


def enlazar(ws, celda, hoja, fila, col=1):
    """Hipervinculo interno (sin relacion externa) a la celda indicada de otra hoja."""
    destino = f"'{hoja}'!{L(col)}{fila}"
    celda.hyperlink = Hyperlink(ref=celda.coordinate, location=destino, display=str(celda.value or ""))
    celda.font = F_LINK


def _pie_encabezado(ws, ctx, nombre_hoja):
    m = ctx.m
    esc = lambda t: limpio(t, 80).replace("&", "&&")
    proy = m.meta["codigo"] or m.meta["nombre"]
    ws.oddHeader.left.text = f"Proyecto: {esc(proy)}"
    ws.oddHeader.left.size = 9
    ws.oddHeader.center.text = "PRELIMINAR - validación no cerrada" if m.preliminar else esc(nombre_hoja)
    ws.oddHeader.center.size = 9
    ws.oddHeader.center.font = "Calibri,Bold"
    ws.oddHeader.right.text = f"Emitido: {esc(m.meta['emitido'])}"
    ws.oddHeader.right.size = 9
    ws.oddFooter.left.text = ("Tablero de trazabilidad" + (f" - {esc(ctx.org)}" if ctx.org else "")
                              + (" - PRELIMINAR" if m.preliminar else ""))
    ws.oddFooter.left.size = 8
    ws.oddFooter.center.text = "Página &P de &N"
    ws.oddFooter.center.size = 8
    ws.oddFooter.right.text = f"Emisión {esc(ctx.emision)}"
    ws.oddFooter.right.size = 8


def _imprimir(ws, ctx, nombre, ult_col, ult_fila, horizontal=True, repetir=True):
    ws.page_setup.orientation = "landscape" if horizontal else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = ws.page_margins.right = 0.4
    ws.page_margins.top, ws.page_margins.bottom = 0.7, 0.7
    ws.print_area = f"A1:{L(ult_col)}{max(ult_fila, HEAD_ROW + 1)}"
    if repetir:
        ws.print_title_rows = f"{HEAD_ROW}:{HEAD_ROW}"
    ws.print_options.horizontalCentered = True
    _pie_encabezado(ws, ctx, nombre)


def _marca(ws, ctx, fila, ult_col):
    """Fila con la marca de PRELIMINAR (en grande) o la nota de copia controlada."""
    ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=ult_col)
    if ctx.m.preliminar:
        c = poner(ws, fila, 1, "PRELIMINAR — validación no cerrada. " + ctx.m.motivo_preliminar, font=Font(name="Calibri", size=11, bold=True, color=ROJO),
                  fill=ROJO_F, align=Alignment(vertical="center", wrap_text=True))
    else:
        c = poner(ws, fila, 1, "Versión definitiva: el informe final de validación (VSR) está aprobado y sellado en Omega.",
                  font=Font(name="Calibri", size=10, bold=True, color=VERDE), fill=VERDE_F, align=Alignment(vertical="center"))
    ws.row_dimensions[fila].height = 22 if not ctx.m.preliminar else 32


def _titulo(ws, ctx, titulo, subtitulo, ult_col):
    ws.sheet_view.showGridLines = False
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ult_col)
    poner(ws, 1, 1, titulo, font=Font(name="Calibri", size=16, bold=True, color=BLANCO), fill=NAVY,
          align=Alignment(vertical="center", indent=1))
    for c in range(2, ult_col + 1):
        ws.cell(row=1, column=c).fill = _fill(NAVY)
    ws.row_dimensions[1].height = 30
    for c in range(1, min(3, ult_col) + 1):          # filete corto lima bajo el titulo
        ws.cell(row=1, column=c).border = Border(bottom=Side(style="thick", color=LIMA))
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ult_col)
    poner(ws, 2, 1, subtitulo, font=Font(name="Calibri", size=10, italic=True, color=GRIS_TXT),
          align=Alignment(vertical="center", indent=1))
    _marca(ws, ctx, 3, ult_col)
    ws.sheet_properties.tabColor = LIMA


# ── reglas de formato condicional (color + texto) ────────────────────────────

ESTILOS = {
    "resultado": {R_CONFORME: (VERDE_F, VERDE), R_OBS: (OBS_F, OBS_T), R_NO: (ROJO_F, ROJO), R_PEND: (AMBAR_F, AMBAR), R_CURSO: (AMBAR_F, AMBAR),
                  R_NA: (GRIS_F, GRIS_TXT), "Otro resultado": (GRIS_F, GRIS_TXT), "Sin caso": (ROJO_F, ROJO),
                  "Fuera del alcance": (GRIS_F, GRIS_TXT)},
    "nivel": {"ALTO": (ROJO_F, ROJO), "MEDIO": (AMBAR_F, AMBAR), "BAJO": (VERDE_F, VERDE)},
    "crit": {"CRÍTICO": (ROJO_F, ROJO), "ALTO": (ROJO_F, ROJO), "MEDIO": (AMBAR_F, AMBAR), "BAJO": (VERDE_F, VERDE)},
    "desvio": {"Abierto": (ROJO_F, ROJO), "Cerrado": (VERDE_F, VERDE), "Aceptado como limitación": (AMBAR_F, AMBAR)},
    "sev": {"Crítico": (ROJO_F, ROJO), "Mayor": (AMBAR_F, AMBAR), "Menor": (GRIS_F, GRIS_TXT)},
    "evid": {"Guardada": (VERDE_F, VERDE), "Referenciada, falta en el almacén": (ROJO_F, ROJO), "Guardada, sin caso asociado": (AMBAR_F, AMBAR)},
    "omega": {"Aprobado y sellado": (VERDE_F, VERDE), "En aprobación": (AMBAR_F, AMBAR), "En revisión": (AMBAR_F, AMBAR),
              "No enviado a Omega": (GRIS_F, GRIS_TXT)},
    "alfa": {"Borrador": (AMBAR_F, AMBAR), "Requiere revisión": (AMBAR_F, AMBAR)},
}


def _reglas(ws, rango, primera, col, familia):
    celda = f"{L(col)}{primera}"
    for texto, (fondo, tinta) in ESTILOS[familia].items():
        ws.conditional_formatting.add(rango, CellIsRule(operator="equal", formula=[f'"{texto}"'], fill=_fill(fondo),
                                                        font=Font(color=tinta, bold=True), stopIfTrue=True))
    if familia in ("omega", "resultado", "nivel"):
        ws.conditional_formatting.add(rango, FormulaRule(formula=[f'LEFT({celda},8)="Sin dato"'], fill=_fill(GRIS_F),
                                                         font=Font(color=GRIS_TXT, italic=True), stopIfTrue=True))


# ── tabla generica ───────────────────────────────────────────────────────────

class Col:
    def __init__(self, titulo, ancho, getter, familia=None, centro=False, enlace=None, numero=False):
        self.titulo, self.ancho, self.get, self.familia = titulo, ancho, getter, familia
        self.centro, self.enlace, self.numero = centro, enlace, numero


def _lista(v):
    return "\n".join(str(x) for x in v) if v else ""


def hoja_tabla(wb, ctx, clave, titulo, subtitulo, cols, filas, congelar_cols=1, horizontal=True):
    nombre = HOJAS[clave]
    ws = wb.create_sheet(nombre)
    n = len(cols)
    _titulo(ws, ctx, titulo, subtitulo, n)
    for i, c in enumerate(cols, 1):
        ws.column_dimensions[L(i)].width = c.ancho
        poner(ws, HEAD_ROW, i, c.titulo, font=F_ENC, fill=AZUL, border=B_CAJA,
              align=Alignment(horizontal="center", vertical="center", wrap_text=True))
    ws.row_dimensions[HEAD_ROW].height = 42
    primera = HEAD_ROW + 1
    if not filas:
        ws.merge_cells(start_row=primera, start_column=1, end_row=primera, end_column=n)
        poner(ws, primera, 1, f"{SIN_DATO}: no hay registros para esta hoja.", font=Font(name="Calibri", size=10, italic=True, color=GRIS_TXT))
        ult = primera
    else:
        for r, fila in enumerate(filas, primera):
            if r % 200 == 0:
                ctx.vigilar()
            for i, c in enumerate(cols, 1):
                v = c.get(fila)
                if isinstance(v, (list, tuple)):
                    v = _lista(v)
                cel = poner(ws, r, i, v if v is not None else "", border=B_FILA, fmt="0.0%" if c.numero == "pct" else None,
                            align=Alignment(vertical="top", wrap_text=True, horizontal="center" if c.centro else None),
                            font=F_NEG if i == 1 else F_BASE)
                if c.enlace:
                    dest = c.enlace(fila)
                    if dest:
                        enlazar(ws, cel, dest[0], dest[1])
        ult = primera + len(filas) - 1
        ws.auto_filter.ref = f"A{HEAD_ROW}:{L(n)}{ult}"
        # filas alternadas que sobreviven al filtro, y estados con color + texto
        ws.conditional_formatting.add(f"A{primera}:{L(n)}{ult}", FormulaRule(
            formula=[f"MOD(SUBTOTAL(103,$A${primera}:$A{primera}),2)=0"], fill=_fill(BANDA)))
        for i, c in enumerate(cols, 1):
            if c.familia:
                _reglas(ws, f"{L(i)}{primera}:{L(i)}{ult}", primera, i, c.familia)
    ws.freeze_panes = f"{L(congelar_cols + 1)}{primera}"
    _imprimir(ws, ctx, nombre, n, ult, horizontal)
    return ws


# ── hojas de datos ───────────────────────────────────────────────────────────

def _mapa_filas(ctx):
    base = HEAD_ROW + 1
    m = ctx.m
    ctx.filas["traz"] = {q["id"]: base + i for i, q in enumerate(m.requisitos)}
    ctx.filas["casos"] = {c["id"]: base + i for i, c in enumerate(m.casos)}
    ctx.filas["evid"] = {e["id"]: base + i for i, e in enumerate(m.evidencias)}
    ctx.filas["riesgos"] = {r["id"]: base + i for i, r in enumerate(m.riesgos)}
    ctx.filas["desvios"] = {d["id"]: base + i for i, d in enumerate(m.desvios)}
    ctx.filas["docs"] = {d["codigo"]: base + i for i, d in enumerate(m.documentos)}
    evid_por_caso = {}
    for e in m.evidencias:
        if e["caso"]:
            evid_por_caso.setdefault(e["caso"], e["id"])
    ctx.filas["primera_evid"] = evid_por_caso


def _al(ctx, clave, ident):
    """(hoja, fila) del primer id de `ident` (texto o lista) que exista en la hoja `clave`."""
    for x in ident if isinstance(ident, (list, tuple)) else [ident]:
        f = ctx.filas.get(clave, {}).get(x)
        if f:
            return HOJAS[clave], f
    return None


def _fase_texto(c):
    return c["fase"]


def hoja_trazabilidad(wb, ctx):
    m = ctx.m
    ras = {r["id"]: r for r in m.riesgos}

    def ra_txt(q):
        return [f"{r} ({ras[r]['nivel']})" if r in ras else f"{r} (no existe en el RA)" for r in q["ras"]]

    cols = [
        Col("Requisito (URS)", 14, lambda q: q["id"], enlace=lambda q: _al(ctx, "casos", sum((q["casos"][f] for f in FASES), []) + q["otros_casos"])),
        Col("Tipo", 12, lambda q: "No funcional" if q["nf"] else "Funcional"),
        Col("Descripción", 48, lambda q: q["descripcion"] or SIN_DATO),
        Col("Criticidad", 11, lambda q: q["criticidad"], "crit", True),
        Col("Alcance", 12, lambda q: "Fuera del alcance" if q["fuera_alcance"] else "En alcance"),
        Col("Requisito(s) FRS", 14, lambda q: q["frs"] or "Sin FRS"),
        Col("Riesgo(s) RA y su nivel", 18, ra_txt, enlace=lambda q: _al(ctx, "riesgos", q["ras"])),
        Col("Nivel de riesgo máximo", 12, lambda q: q["nivel_max"], "nivel", True),
        Col("Casos IQ", 13, lambda q: q["casos"]["IQ"] or "Sin caso", enlace=lambda q: _al(ctx, "casos", q["casos"]["IQ"])),
        Col("Casos OQ", 13, lambda q: q["casos"]["OQ"] or "Sin caso", enlace=lambda q: _al(ctx, "casos", q["casos"]["OQ"])),
        Col("Casos PQ", 13, lambda q: q["casos"]["PQ"] or "Sin caso", enlace=lambda q: _al(ctx, "casos", q["casos"]["PQ"])),
        Col("Resultado global", 16, lambda q: q["resultado"], "resultado", True),
        Col("Casos finalizados", 12, lambda q: f"{q['n_finalizados']} de {q['n_casos']}", centro=True),
        Col("Evidencias", 10, lambda q: q["n_evid"], centro=True, numero=True),
        Col("Desvío(s) NCR", 13, lambda q: q["desvios"] or "Ninguno", enlace=lambda q: _al(ctx, "desvios", q["desvios"])),
        Col("Deriva de", 28, lambda q: ("Fuente: " + q["fuente"]) if q["fuente"] else SIN_DATO),
        Col("Dónde está", 40, lambda q: q["donde"]),
    ]
    return hoja_tabla(wb, ctx, "traz", "TRAZABILIDAD — de cada requisito a sus casos, evidencias y desvíos",
                      "Una fila por requisito del URS. El ID de cada columna lleva al detalle en su hoja (se enlaza el primero de la celda).",
                      cols, m.requisitos, congelar_cols=1)


def _donde_evidencia(c):
    if not c.get("test_id"):
        return "Esta prueba no está cargada en Alfa (sin ejecución registrada)."
    base = f"Alfa → Ejecución → prueba «{c['id']}»"
    falta = f" Faltan {c['n_evid_faltan']} referenciada(s) que no están guardadas." if c.get("n_evid_faltan") else ""
    if not c["n_evid"]:
        return base + ": sin evidencias guardadas." + falta
    return base + f": {c['n_evid']} evidencia(s) guardada(s). Ver la hoja «Evidencias» (filtrar por este caso)." + falta


def hoja_casos(wb, ctx):
    m = ctx.m
    reqs = {q["id"] for q in m.requisitos}
    cols = [
        Col("Caso de prueba", 14, lambda c: c["id"]),
        Col("Fase", 7, lambda c: c["fase"], centro=True),
        Col("Título", 44, lambda c: c["titulo"] or SIN_DATO),
        Col("Grupo", 20, lambda c: c["grupo"] or SIN_DATO),
        Col("Requisito(s) de origen", 16, lambda c: c["urs"] or "Sin requisito", enlace=lambda c: _al(ctx, "traz", c["urs"])),
        Col("Riesgo de origen", 12, lambda c: c["ra"] or "Sin riesgo", enlace=lambda c: _al(ctx, "riesgos", c["ra"])),
        Col("Criticidad (nivel de riesgo)", 12, lambda c: c["criticidad"], "nivel", True),
        Col("Resultado", 16, lambda c: c["resultado"], "resultado", True),
        Col("De dónde sale el resultado", 22, lambda c: c["fuente_resultado"]),
        Col("Finalizada", 11, lambda c: "Sí" if c["finalizada"] else "No", centro=True),
        Col("Ejecutó", 18, lambda c: c["ejecutor"] or SIN_DATO),
        Col("Fecha y hora de ejecución", 16, lambda c: c["fecha_ejec"] or SIN_DATO),
        Col("Evidencias", 10, lambda c: c["n_evid"], centro=True, numero=True),
        Col("Evidencias que faltan", 12, lambda c: c["n_evid_faltan"], centro=True, numero=True),
        Col("Dónde encontrar la evidencia", 40, _donde_evidencia, enlace=lambda c: _al(ctx, "evid", ctx.filas["primera_evid"].get(c["id"], ""))),
        Col("Desvío asociado", 13, lambda c: c["desvios"] or "Ninguno", enlace=lambda c: _al(ctx, "desvios", c["desvios"])),
        Col("Dónde está definido el caso", 40, lambda c: c["donde"] or ("Solo en Alfa (no figura en un protocolo)" if c.get("solo_alfa") else SIN_DATO)),
    ]
    return hoja_tabla(wb, ctx, "casos", "CASOS DE PRUEBA — qué hay que buscar y dónde",
                      "Una fila por caso. «Dónde encontrar la evidencia» dice en qué parte de Alfa está cada captura.",
                      cols, m.casos, congelar_cols=1)


def _tam(e):
    b = e.get("bytes")
    return round(b / 1024, 1) if isinstance(b, int) and b >= 0 else None


def hoja_evidencias(wb, ctx):
    m = ctx.m
    cols = [
        Col("Evidencia (identificador)", 36, lambda e: e["id"]),
        Col("Caso de prueba", 14, lambda e: e["caso"] or "Sin caso", enlace=lambda e: _al(ctx, "casos", e["caso"])),
        Col("Paso", 7, lambda e: e["paso"] or "", centro=True),
        Col("Fecha y hora", 17, lambda e: e["capturada"] or e["subida_en"] or SIN_DATO),
        Col("Descripción", 40, lambda e: e["descripcion"] or SIN_DATO),
        Col("Archivo original", 24, lambda e: e["archivo"] or SIN_DATO),
        Col("Huella SHA-256", 30, lambda e: e["huella"] or SIN_DATO),
        Col("Tamaño (KB)", 10, lambda e: _tam(e) if _tam(e) is not None else "", centro=True, numero=True),
        Col("Estado", 22, lambda e: e["estado"], "evid", True),
        Col("Deriva de", 22, lambda e: [x for x in (e["urs"] + ([e["ra"]] if e["ra"] else []))] or SIN_DATO),
        Col("Dónde está", 44, lambda e: (f"Alfa → Ejecución → «{e['caso']}»" + (f" → paso {e['paso']}" if e["paso"] else "")
                                        + "; almacén de evidencias del servidor" if e["caso"] else "Almacén de evidencias del servidor (sin caso asociado)")),
    ]
    return hoja_tabla(wb, ctx, "evid", "EVIDENCIAS — una fila por captura",
                      "La huella permite comprobar que la imagen guardada no cambió. «Estado» avisa si falta en el almacén.",
                      cols, m.evidencias, congelar_cols=1)


def _escala_txt(r):
    return f"S{r['S']} × P{r['P']} × D{r['D']}" if r["S"] is not None else SIN_DATO


def hoja_riesgos(wb, ctx):
    m = ctx.m
    cols = [
        Col("Riesgo (RA)", 12, lambda r: r["id"]),
        Col("Requisito(s) de origen", 16, lambda r: r["urs"] or "Sin requisito", enlace=lambda r: _al(ctx, "traz", r["urs"])),
        Col("Peligro / modo de falla", 46, lambda r: r["peligro"] or SIN_DATO),
        Col("S × P × D", 14, _escala_txt, centro=True),
        Col("Índice inicial", 9, lambda r: r["indice"] if r["indice"] is not None else "", centro=True, numero=True),
        Col("Nivel inicial", 11, lambda r: r["nivel"], "nivel", True),
        Col("Índice residual (RR)", 10, lambda r: r["rr"] if r["rr"] is not None else "", centro=True, numero=True),
        Col("Nivel residual", 11, lambda r: r["nivel_res"], "nivel", True),
        Col("Control", 44, lambda r: r["control"] or SIN_DATO),
        Col("Casos que lo cubren", 14, lambda r: r["casos"] or "Sin caso", enlace=lambda r: _al(ctx, "casos", r["casos"])),
        Col("Resultado", 16, lambda r: r["resultado"], "resultado", True),
        Col("Dónde está", 40, lambda r: r["donde"]),
    ]
    return hoja_tabla(wb, ctx, "riesgos", "RIESGOS — nivel antes y después de la mitigación",
                      "Los niveles salen de la escala del propio RA (la misma que usa el motor de coherencia).", cols, m.riesgos, congelar_cols=1)


def hoja_desvios(wb, ctx):
    m = ctx.m
    cols = [
        Col("Desvío (NCR)", 12, lambda d: d["id"]),
        Col("Tipo", 10, lambda d: d["tipo"] or SIN_DATO, centro=True),
        Col("Criticidad", 13, lambda d: d["criticidad"], centro=True),
        Col("Caso(s) de prueba", 14, lambda d: d["casos"] or "Sin caso", enlace=lambda d: _al(ctx, "casos", d["casos"])),
        Col("Requisito(s) afectados", 15, lambda d: d["urs"] or SIN_DATO, enlace=lambda d: _al(ctx, "traz", d["urs"])),
        Col("Riesgo(s)", 12, lambda d: d["ra"] or SIN_DATO, enlace=lambda d: _al(ctx, "riesgos", d["ra"])),
        Col("Descripción", 50, lambda d: d["descripcion"] or SIN_DATO),
        Col("Apertura", 12, lambda d: d["apertura"] or SIN_DATO, centro=True),
        Col("Estado de la CAPA", 18, lambda d: d["capa_estado"]),
        Col("Cierre", 12, lambda d: d["cierre"] or "—", centro=True),
        Col("Responsable", 18, lambda d: d["responsable"] or SIN_DATO),
        Col("Estado", 14, lambda d: d["estado"], "desvio", True),
        Col("Dónde está", 40, lambda d: d["donde"]),
    ]
    return hoja_tabla(wb, ctx, "desvios", "DESVÍOS — no conformidades y su cierre",
                      "Tomados de la NCR (registro de hallazgos y plan de CAPA). Abierto = sin CAPA verificada.", cols, m.desvios, congelar_cols=1)


def hoja_documentos(wb, ctx):
    m = ctx.m
    cols = [
        Col("Tipo", 8, lambda d: d["tipo"], centro=True),
        Col("Código", 24, lambda d: d["codigo"]),
        Col("Título", 40, lambda d: d["titulo"] or SIN_DATO),
        Col("Versión", 9, lambda d: d["version"], centro=True),
        Col("Revisión en Alfa", 10, lambda d: d["rev"] if d["rev"] is not None else "", centro=True, numero=True),
        Col("Estado en Alfa", 16, lambda d: d["estado_alfa"], "alfa", True),
        Col("Estado en Omega", 24, lambda d: d["estado_omega"], "omega", True),
        Col("Sellado el", 18, lambda d: d["sellado"] or "—", centro=True),
        Col("Firmantes", 11, lambda d: d["firmantes"] or "—", centro=True),
        Col("Última modificación", 16, lambda d: d["modificado"] or SIN_DATO, centro=True),
        Col("Modificó", 16, lambda d: d["modificado_por"] or SIN_DATO),
        Col("Recibe de", 18, lambda d: d["recibe_de"] or SIN_DATO),
        Col("Alimenta a", 18, lambda d: d["alimenta_a"] or SIN_DATO),
    ]
    return hoja_tabla(wb, ctx, "docs", "DOCUMENTOS — estado y firmas",
                      "El estado de aprobación lo da Omega (Alfa solo conoce borrador o requiere revisión).", cols, m.documentos, congelar_cols=2)


def _enlace_hueco(ctx):
    def f(h):
        for clave in ("casos", "traz", "riesgos", "desvios", "evid"):
            r = _al(ctx, clave, h["elemento"])
            if r:
                return r
        return None
    return f


def hoja_huecos(wb, ctx):
    m = ctx.m
    cols = [
        Col("Gravedad", 11, lambda h: h["severidad"], "sev", True),
        Col("Tipo de hueco", 34, lambda h: h["tipo"]),
        Col("Elemento", 22, lambda h: h["elemento"] or SIN_DATO, enlace=_enlace_hueco(ctx)),
        Col("Detalle", 62, lambda h: h["detalle"] or SIN_DATO),
        Col("Documento", 24, lambda h: h["documento"] or "—"),
        Col("Quién lo detectó", 26, lambda h: h["fuente"]),
    ]
    return hoja_tabla(wb, ctx, "huecos", "HUECOS — lo que falta o no cierra",
                      "Cobertura, referencias y numeración vienen del motor de coherencia; el resto lo calcula este tablero.",
                      cols, m.huecos, congelar_cols=2)


def hoja_observaciones(wb, ctx):
    m = ctx.m
    filas = [{"n": i, **o} for i, o in enumerate(m.observaciones, 1)]
    cols = [Col("N°", 6, lambda o: o["n"], centro=True, numero=True), Col("Tipo", 30, lambda o: o["tipo"]),
            Col("Dónde", 36, lambda o: o["donde"] or "—"), Col("Detalle", 90, lambda o: o["detalle"])]
    return hoja_tabla(wb, ctx, "obs", "OBSERVACIONES DEL ARMADO — datos que faltaban o estaban mal",
                      "Lo que el tablero no pudo leer o tuvo que interpretar. Corregirlo en los documentos y volver a emitir.", cols, filas, congelar_cols=1)


# ── cómo leer este libro ─────────────────────────────────────────────────────

def hoja_leer(wb, ctx):
    m = ctx.m
    ws = wb.create_sheet(HOJAS["leer"])
    ancho = 4
    _titulo(ws, ctx, "CÓMO LEER ESTE LIBRO", "Qué es, de dónde sale cada hoja y qué significan los colores.", ancho)
    for c, w in zip((1, 2, 3, 4), (26, 40, 40, 40)):
        ws.column_dimensions[L(c)].width = w
    fila = [5]

    def parrafo(txt, negrita=False, alto=None, color=None, fill=None):
        r = fila[0]
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ancho)
        poner(ws, r, 1, txt, font=Font(name="Calibri", size=10, bold=negrita, color=color or TEXTO), fill=fill,
              align=Alignment(vertical="top", wrap_text=True), maximo=3000)
        ws.row_dimensions[r].height = alto or max(16, 14 * (len(txt) // 150 + 1))
        fila[0] += 1

    def seccion(t):
        fila[0] += 1
        r = fila[0]
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ancho)
        poner(ws, r, 1, t, font=Font(name="Calibri", size=12, bold=True, color=BLANCO), fill=AZUL, align=Alignment(vertical="center", indent=1))
        ws.row_dimensions[r].height = 22
        fila[0] += 1

    seccion("1. Qué es")
    parrafo("Es la copia controlada de la trazabilidad de la validación del proyecto, armada por Alfa con los documentos y las ejecuciones que "
            "tenía cargados en el momento de la emisión. Sirve para encontrar rápido qué caso de prueba o qué evidencia hay que buscar y de qué "
            "requisito o riesgo deriva. No reemplaza a los documentos firmados: los remite (columna «Dónde está»).")
    parrafo(f"Emisión: {ctx.emision}. Emitido por {m.meta['emisor']} el {m.meta['emitido']} (hora de Argentina). "
            "Verificable contra el registro de auditoría de Alfa.", negrita=True)
    parrafo(("PRELIMINAR: " + m.motivo_preliminar + " Sirve para preparar auditorías; no es el tablero definitivo.") if m.preliminar else
            "Definitivo: el informe final de validación (VSR) figura aprobado y sellado en Omega.", color=ROJO if m.preliminar else VERDE, negrita=True)
    seccion("2. Qué hay en cada hoja")
    for h, t in (("Tablero", "Portada: indicadores, gráficos y estado de cada documento."),
                 ("Trazabilidad", "Una fila por requisito: sus FRS, riesgos, casos IQ/OQ/PQ, resultado, evidencias y desvíos."),
                 ("Casos de prueba", "Una fila por caso: de qué requisito y riesgo deriva, resultado, quién y cuándo, y dónde está la evidencia."),
                 ("Evidencias", "Una fila por captura: caso, fecha, descripción, huella SHA-256 y estado."),
                 ("Riesgos", "Nivel inicial y residual de cada riesgo y los casos que lo cubren."),
                 ("Desvíos", "No conformidades (NCR) y estado de su CAPA."),
                 ("Documentos", "Estado en Alfa y en Omega (aprobado y sellado, en revisión...) y firmas."),
                 ("Huecos", "Lo que falta: requisitos sin caso, casos sin evidencia, referencias a IDs que no existen, saltos de numeración."),
                 ("Observaciones del armado", "Datos que faltaban o estaban mal escritos en los documentos; se muestran como «Sin dato».")):
        parrafo(f"{h}: {t}")
    seccion("3. Leyenda de colores (siempre con texto: el color solo acompaña)")
    for texto, (f, t) in (("Conforme / Cerrado / Aprobado y sellado / Guardada", (VERDE_F, VERDE)),
                          ("Pendiente / Aceptado / En revisión / MEDIO", (AMBAR_F, AMBAR)),
                          ("No conforme / Abierto / Falta en el almacén / ALTO / Crítico", (ROJO_F, ROJO)),
                          ("Sin dato / No aplica / Fuera del alcance", (GRIS_F, GRIS_TXT))):
        parrafo(texto, negrita=True, fill=f, color=t, alto=18)
    parrafo("Las filas alternan un fondo suave para leer mejor; el fondo se reajusta solo cuando se filtra.")
    seccion("4. Columnas que conviene entender")
    for t in ("Deriva de: de dónde sale el dato (fuente del requisito, requisitos y riesgo de un caso).",
              "Dónde está: documento, sección y fila donde se puede ver el dato original, o la ruta dentro de Alfa para la evidencia.",
              "Resultado: si hay una ejecución cargada en Alfa, manda ella; solo si no la hay se usa el proyecto guardado y, en su defecto, el informe (IIQ/IOQ/IPQ). Un caso con datos guardados pero sin finalizar (reabierto o guardado automáticamente) figura «En curso» y no cuenta como ejecutado ni como conforme. La columna «De dónde sale el resultado» lo dice. «Resultado global» de un requisito es el peor de sus casos.",
              "% conforme = casos conformes (con o sin observaciones) sobre casos ejecutados. % ejecutado = casos con resultado sobre casos totales.",
              "Criticidad de un caso: nivel del riesgo que cubre (ALTO, MEDIO o BAJO); si no tiene riesgo, el nivel que declara el protocolo.",
              "Los IDs azules son enlaces: llevan a la fila del mismo elemento en otra hoja. Si la celda tiene varios IDs, el enlace va al primero."):
        parrafo(t)
    seccion("5. Cómo usar los filtros")
    parrafo("Cada hoja de datos tiene filtros en el encabezado (flecha de cada columna). Elegí los valores que querés ver; para volver, borrá el filtro. "
            "Los encabezados y la primera columna quedan fijos al desplazarte. No se pueden ocultar filas ni columnas ni cambiar su ancho: el libro se muestra siempre completo.")
    parrafo("No se puede ordenar: Excel solo permite ordenar celdas desbloqueadas, y este libro está bloqueado. Las filas ya vienen ordenadas por ID.")
    seccion("6. Copia controlada: qué protege y qué no")
    parrafo("Este libro sale bloqueado con una contraseña que se generó al azar al emitirlo y que nadie conoce ni se guardó: las hojas y la estructura "
            "no se pueden modificar desde Excel. Si necesitás otra copia, volvé a emitirla desde Alfa.", negrita=True)
    parrafo("Aviso honesto: el bloqueo de Excel evita la edición accidental o casual. No es cifrado ni firma electrónica: un programa especializado puede "
            "quitar la protección. La garantía de integridad es otra: al emitir el libro, Alfa registró en su auditoría la huella SHA-256 del archivo "
            "con quién, cuándo y los conteos. Para comprobarlo, calculá la huella del archivo y verificala contra el registro de auditoría de Alfa "
            "(ruta de verificación de emisiones del proyecto). Si la huella no figura, el archivo fue modificado o no salió de Alfa.")
    parrafo("La huella no puede estar dentro del propio archivo (se calcula después). Por eso el libro lleva solo el identificador de la emisión: "
            f"{ctx.emision}.")
    ws.sheet_properties.tabColor = AZUL
    _imprimir(ws, ctx, HOJAS["leer"], ancho, fila[0], horizontal=False, repetir=False)
    return ws


# ── datos de apoyo, gráficos y tablero ───────────────────────────────────────

def _apoyo(wb, ctx):
    """Hoja oculta (y protegida) con los datos de los graficos. Devuelve {nombre: (hoja, fila_ini, n_filas, n_cols)}."""
    m = ctx.m
    ws = wb.create_sheet(HOJAS["apoyo"])
    bloques, fila = {}, 1

    def bloque(nombre, encabezado, filas):
        nonlocal fila
        if not filas:
            return
        for j, h in enumerate(encabezado, 1):
            poner(ws, fila, j, h, font=F_NEG)
        for i, f in enumerate(filas, 1):
            for j, v in enumerate(f, 1):
                poner(ws, fila + i, j, v)
        bloques[nombre] = (fila, len(filas), len(encabezado))
        fila += len(filas) + 3

    g = m.graficos
    bloque("cobertura", ["Criticidad", "Con caso", "Sin caso"], g["cobertura"])
    if g["resultado_fase"]:
        series = [("Conforme", 1), ("Conforme con observaciones", 2), ("No conforme", 3), ("Pendiente", 4), ("No aplica", 5), ("En curso", 6)]
        usadas = [(n, i) for n, i in series if any(f[i] for f in g["resultado_fase"])]
        bloque("fase", ["Fase"] + [n for n, _ in usadas], [[f[0]] + [f[i] for _, i in usadas] for f in g["resultado_fase"]])
    bloque("riesgos", ["Nivel", "Inicial", "Residual"], g["riesgos"])
    bloque("desvios", ["Estado", "Desvíos"], g["desvios"])
    if g["evid_por_caso"] and any(n for _, n in g["evid_por_caso"]):
        bloque("evid", ["Evidencias por caso", "Casos"], g["evid_por_caso"])
    bloque("avance", ["Día", "Casos ejecutados ese día", "Acumulado"], g["avance"])
    ws.sheet_state = "hidden"
    ws.sheet_properties.tabColor = AZUL
    return ws, bloques


def _estilo_serie(s, color):
    s.graphicalProperties.solidFill = color
    s.graphicalProperties.line.solidFill = color


def _etiquetas(valor=True, porcentaje=False):
    d = DataLabelList()
    d.showVal, d.showPercent = valor, porcentaje
    d.showSerName = d.showCatName = d.showLegendKey = d.showLeaderLines = False
    return d


def _cp(tam, negrita=False):
    return CharacterProperties(sz=tam, b=negrita, solidFill=GRIS_TXT)


def _titulo_chart(ch, texto):
    ch.title = texto
    ch.title.overlay = False
    for par in ch.title.tx.rich.p:                    # titulo en el gris azulado de la familia
        par.pPr = ParagraphProperties(defRPr=_cp(1100, True))
        for run in par.r or []:
            run.rPr = _cp(1100, True)


def _ejes(ch, titulo_x=None, titulo_y=None):
    ch.x_axis.delete = False
    ch.y_axis.delete = False
    for eje in (ch.x_axis, ch.y_axis):
        eje.txPr = RichText(p=[Paragraph(pPr=ParagraphProperties(defRPr=_cp(900)), endParaRPr=_cp(900))])
    if ch.legend is not None:
        ch.legend.position = "b"
        ch.legend.overlay = False
    ch.width, ch.height = 15.0, 7.8


def _graficos(wsa, bloques):
    out = []

    def ref(nombre, col, con_titulo=True):
        f, n, nc = bloques[nombre]
        return Reference(wsa, min_col=col, min_row=f if con_titulo else f + 1, max_row=f + n)

    def cats(nombre):
        f, n, _ = bloques[nombre]
        return Reference(wsa, min_col=1, min_row=f + 1, max_row=f + n)

    if "cobertura" in bloques:
        ch = BarChart(); ch.type = "bar"; ch.grouping = "stacked"; ch.overlap = 100
        _titulo_chart(ch, "Cobertura de requisitos por criticidad")
        for col, color in ((2, NAVY), (3, G_NO)):
            ch.add_data(ref("cobertura", col), titles_from_data=True)
            _estilo_serie(ch.series[-1], color)
        ch.set_categories(cats("cobertura")); _ejes(ch, None, "Requisitos")
        out.append(ch)
    if "fase" in bloques:
        ch = BarChart(); ch.type = "col"; ch.grouping = "stacked"; ch.overlap = 100
        _titulo_chart(ch, "Resultado de los casos por fase (IQ / OQ / PQ)")
        f, n, nc = bloques["fase"]
        colores = {"Conforme": G_OK, "Conforme con observaciones": G_OBS, "No conforme": G_NO, "Pendiente": G_PEND, "No aplica": G_NA, "En curso": G_CURSO}
        for col in range(2, nc + 1):
            ch.add_data(Reference(wsa, min_col=col, min_row=f, max_row=f + n), titles_from_data=True)
            _estilo_serie(ch.series[-1], colores.get(str(wsa.cell(row=f, column=col).value), G_OTRO))
        ch.set_categories(cats("fase")); _ejes(ch, "Fase de calificación", "Casos")
        out.append(ch)
    if "riesgos" in bloques:
        ch = BarChart(); ch.type = "col"; ch.grouping = "clustered"
        _titulo_chart(ch, "Riesgos por nivel: antes y después de la mitigación")
        for col, color in ((2, NAVY), (3, LIMA)):
            ch.add_data(ref("riesgos", col), titles_from_data=True)
            _estilo_serie(ch.series[-1], color)
        ch.dataLabels = _etiquetas()
        ch.set_categories(cats("riesgos")); _ejes(ch, "Nivel de riesgo", "Riesgos")
        out.append(ch)
    if "desvios" in bloques:
        ch = PieChart(); _titulo_chart(ch, "Desvíos por estado")
        ch.add_data(ref("desvios", 2), titles_from_data=True); ch.set_categories(cats("desvios"))
        ch.dataLabels = _etiquetas(True, False)
        ch.legend.position = "b"; ch.width, ch.height = 15.0, 7.8
        from openpyxl.chart.series import DataPoint
        f, n, _ = bloques["desvios"]
        for i in range(n):
            pt = DataPoint(idx=i)
            e = wsa.cell(row=f + 1 + i, column=1).value
            pt.graphicalProperties.solidFill = {"Abierto": G_NO, "Cerrado": G_OK}.get(e, G_PEND)
            ch.series[0].dPt.append(pt)
        out.append(ch)
    if "evid" in bloques:
        ch = BarChart(); ch.type = "col"; ch.grouping = "clustered"
        _titulo_chart(ch, "Distribución: evidencias por caso de prueba")
        ch.add_data(ref("evid", 2), titles_from_data=True); _estilo_serie(ch.series[0], AZUL_SUAVE)
        ch.dataLabels = _etiquetas()
        ch.set_categories(cats("evid")); _ejes(ch, "Evidencias por caso", "Cantidad de casos"); ch.legend = None
        out.append(ch)
    if "avance" in bloques:
        ch = LineChart(); _titulo_chart(ch, "Avance de la ejecución (casos acumulados)")
        ch.add_data(ref("avance", 3), titles_from_data=True); _estilo_serie(ch.series[0], NAVY)
        ch.set_categories(cats("avance")); _ejes(ch, "Día de ejecución", "Casos ejecutados"); ch.legend = None
        out.append(ch)
    return out


def _pct(v):
    return v if v is not None else SIN_DATO


def hoja_tablero(wb, ctx, wsa, bloques):
    m, k = ctx.m, ctx.m.kpis
    ws = wb["Tablero"]
    ncol = 12
    ws.sheet_view.showGridLines = False
    for c in range(1, ncol + 1):
        ws.column_dimensions[L(c)].width = 13.5
    # banda de marca (como la tapa DRP): azul oscuro amplio, filete corto lima, titulo blanco con una palabra en lima
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncol)
    ws.cell(row=1, column=1).value = CellRichText(
        TextBlock(InlineFont(rFont="Calibri", sz=24, b=True, color=BLANCO), "TABLERO DE TRAZABILIDAD DE LA "),
        TextBlock(InlineFont(rFont="Calibri", sz=24, b=True, color=LIMA), "VALIDACIÓN"))
    ws.cell(row=1, column=1).alignment = Alignment(vertical="center", indent=1)
    for c in range(1, ncol + 1):
        ws.cell(row=1, column=c).fill = _fill(NAVY)
        if c <= 2:                                    # filete corto lima sobre el titulo
            ws.cell(row=1, column=c).border = Border(top=Side(style="thick", color=LIMA))
    ws.row_dimensions[1].height = 58
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncol)
    poner(ws, 2, 1, (ctx.org + " · " if ctx.org else "") + "Copia controlada: libro bloqueado, verificable contra el registro de auditoría de Alfa",
          font=Font(name="Calibri", size=10, italic=True, color=SUBTEXTO), fill=NAVY, align=Alignment(vertical="center", indent=1))
    for c in range(2, ncol + 1):
        ws.cell(row=2, column=c).fill = _fill(NAVY)
    ws.row_dimensions[2].height = 22
    ws.row_dimensions[4].height = 4                   # franja lima fina al pie del bloque de titulo
    for c in range(1, ncol + 1):
        ws.cell(row=4, column=c).fill = _fill(LIMA)
    _marca(ws, ctx, 3, ncol)
    # datos del proyecto
    info = [("Proyecto", f"{m.meta['nombre']}" + (f"  ({m.meta['codigo']})" if m.meta["codigo"] else "")), ("Sistema", m.meta["sistema"]),
            ("Cliente", m.meta["cliente"]), ("Categoría GAMP", m.meta["gamp"] or SIN_DATO),
            ("Emitido el", m.meta["emitido"] + " (hora de Argentina)"), ("Emitido por", m.meta["emisor"]),
            ("Identificador de emisión", ctx.emision + " — verificable contra el registro de auditoría de Alfa")]
    r = 5
    for etiqueta, valor in info:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=ncol)
        poner(ws, r, 1, etiqueta, font=F_NEG, fill=BANDA, border=B_FILA, align=Alignment(vertical="center", indent=1))
        ws.cell(row=r, column=2).fill = _fill(BANDA)
        poner(ws, r, 3, valor, border=B_FILA, align=Alignment(vertical="center", indent=1))
        r += 1
    r += 1
    # indicadores
    def tile(fila, c0, etiqueta, valor, alerta=False, pct=False, ok=False):
        ws.merge_cells(start_row=fila, start_column=c0, end_row=fila, end_column=c0 + 1)
        ws.merge_cells(start_row=fila + 1, start_column=c0, end_row=fila + 2, end_column=c0 + 1)
        tinta = ROJO if alerta else (VERDE if ok else NAVY)
        fondo = ROJO_F if alerta else (VERDE_F if ok else BANDA)
        poner(ws, fila, c0, etiqueta, font=Font(name="Calibri", size=9, bold=True, color=GRIS_TXT), fill=fondo,
              align=Alignment(horizontal="center", vertical="center", wrap_text=True))
        ws.cell(row=fila, column=c0 + 1).fill = _fill(fondo)
        for cc in (c0, c0 + 1):
            ws.cell(row=fila, column=cc).border = Border(top=Side(style="thick", color=LIMA), left=THIN if cc == c0 else None,
                                                        right=THIN if cc == c0 + 1 else None)
        poner(ws, fila + 1, c0, valor, font=Font(name="Calibri", size=22 if not isinstance(valor, str) or len(valor) < 8 else 12, bold=True, color=tinta),
              fill=fondo, align=Alignment(horizontal="center", vertical="center"), fmt="0%" if pct and not isinstance(valor, str) else None)
        for rr in (fila + 1, fila + 2):
            for cc in (c0, c0 + 1):
                ws.cell(row=rr, column=cc).fill = _fill(fondo)
                ws.cell(row=rr, column=cc).border = Border(left=THIN if cc == c0 else None, right=THIN if cc == c0 + 1 else None,
                                                           bottom=THIN if rr == fila + 2 else None)
        ws.row_dimensions[fila].height = 20

    fila1 = [("Requisitos", k["requisitos"], False, False), ("Riesgos", k["riesgos"], False, False), ("Casos de prueba", k["casos"], False, False),
             ("Evidencias", k["evidencias"], False, False), ("Desvíos abiertos", k["desvios_abiertos"], k["desvios_abiertos"] > 0, False),
             ("Requisitos sin cobertura", k["sin_cobertura"], k["sin_cobertura"] > 0, False)]
    fila2 = [("% ejecutado", _pct(k["pct_ejecutado"]), False, True), ("% conforme (sobre ejecutados)", _pct(k["pct_conforme"]), False, True),
             ("Casos conformes", k["conformes"], False, False), ("Casos no conformes", k["no_conformes"], k["no_conformes"] > 0, False),
             ("Casos pendientes", k["pendientes"], False, False), ("Desvíos cerrados", k["desvios_cerrados"], False, False)]
    for i, (e, v, a, p) in enumerate(fila1):
        tile(r, 1 + 2 * i, e, v, alerta=a, pct=p)
    r += 4
    for i, (e, v, a, p) in enumerate(fila2):
        tile(r, 1 + 2 * i, e, v, alerta=a, pct=p, ok=(e == "% conforme (sobre ejecutados)" and k["pct_conforme"] == 1))
    r += 4
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    poner(ws, r, 1, f"Huecos detectados: {k['huecos']} ({k['huecos_criticos']} críticos) · Casos sin evidencia: {k['casos_sin_evidencia']} · "
                    f"Casos en curso (sin finalizar): {k['en_curso']} · Evidencias referenciadas que faltan: {k['evidencias_faltan']} · "
                    "Detalle en las hojas «Huecos» y «Observaciones del armado».", font=Font(name="Calibri", size=10, bold=True, color=GRIS_TXT),
          align=Alignment(vertical="center", indent=1))
    ws.row_dimensions[r].height = 22
    if k["huecos"]:
        enlazar(ws, ws.cell(row=r, column=1), HOJAS["huecos"], HEAD_ROW + 1)
    r += 2
    # gráficos
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    poner(ws, r, 1, "GRÁFICOS", font=Font(name="Calibri", size=12, bold=True, color=BLANCO), fill=AZUL, align=Alignment(vertical="center", indent=1))
    r += 1
    graficos = _graficos(wsa, bloques)
    if not graficos:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        poner(ws, r, 1, f"{SIN_DATO}: todavía no hay datos suficientes para armar gráficos.", font=Font(name="Calibri", size=10, italic=True, color=GRIS_TXT))
        r += 2
    for i, ch in enumerate(graficos):
        ws.add_chart(ch, f"{'A' if i % 2 == 0 else 'G'}{r + (i // 2) * 17}")
    if graficos:
        r += ((len(graficos) + 1) // 2) * 17 + 1
    # documentos
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
    poner(ws, r, 1, "ESTADO DE CADA DOCUMENTO", font=Font(name="Calibri", size=12, bold=True, color=BLANCO), fill=AZUL, align=Alignment(vertical="center", indent=1))
    r += 1
    cab = [("Tipo", 1, 1), ("Código", 2, 4), ("Versión", 5, 5), ("Estado en Alfa", 6, 7), ("Estado en Omega", 8, 10), ("Sellado el", 11, 12)]
    for t, a, b in cab:
        if b > a:
            ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=b)
        poner(ws, r, a, t, font=F_ENC, fill=AZUL, align=Alignment(horizontal="center", vertical="center", wrap_text=True))
        for cc in range(a, b + 1):
            ws.cell(row=r, column=cc).fill = _fill(AZUL)
    r += 1
    ini = r
    if not m.documentos:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        poner(ws, r, 1, f"{SIN_DATO}: el proyecto no tiene documentos cargados.", font=Font(name="Calibri", size=10, italic=True, color=GRIS_TXT))
        r += 1
    for d in m.documentos:
        ctx.vigilar()
        vals = [(d["tipo"], 1, 1), (d["codigo"], 2, 4), (d["version"], 5, 5), (d["estado_alfa"], 6, 7), (d["estado_omega"], 8, 10), (d["sellado"] or "—", 11, 12)]
        for v, a, b in vals:
            if b > a:
                ws.merge_cells(start_row=r, start_column=a, end_row=r, end_column=b)
            c = poner(ws, r, a, v, border=B_FILA, align=Alignment(vertical="center", wrap_text=True, horizontal="center" if a != 2 else None))
            for cc in range(a, b + 1):
                ws.cell(row=r, column=cc).border = B_FILA
        fila_doc = ctx.filas["docs"].get(d["codigo"])
        if fila_doc:
            enlazar(ws, ws.cell(row=r, column=2), HOJAS["docs"], fila_doc)
        r += 1
    if m.documentos:
        for col, fam in ((6, "alfa"), (8, "omega")):
            _reglas(ws, f"{L(col)}{ini}:{L(col)}{r - 1}", ini, col, fam)
    ws.freeze_panes = "A5"
    _imprimir(ws, ctx, "Tablero", ncol, r, horizontal=False, repetir=False)
    ws.sheet_properties.tabColor = LIMA
    ws.page_setup.fitToHeight = 0
    return ws


def construir_libro(modelo, emision_id, org, limite=None):
    """Arma el libro completo (sin proteger). `org` es el nombre que va en el encabezado ('' = sin marca)."""
    ctx = Ctx(modelo, emision_id, org, limite)
    wb = Workbook()
    wb.remove(wb.active)
    wb.create_sheet(HOJAS["tablero"])
    _mapa_filas(ctx)
    hoja_trazabilidad(wb, ctx); ctx.vigilar()
    hoja_casos(wb, ctx); ctx.vigilar()
    hoja_evidencias(wb, ctx); ctx.vigilar()
    hoja_riesgos(wb, ctx)
    hoja_desvios(wb, ctx)
    hoja_documentos(wb, ctx)
    hoja_huecos(wb, ctx); ctx.vigilar()
    hoja_leer(wb, ctx)
    hoja_observaciones(wb, ctx)
    wsa, bloques = _apoyo(wb, ctx)
    hoja_tablero(wb, ctx, wsa, bloques)
    wb.active = 0
    for ws in wb.worksheets:
        ws.sheet_view.tabSelected = ws.title == HOJAS["tablero"]
    p = wb.properties
    p.title = f"Tablero de trazabilidad - {modelo.meta['codigo'] or modelo.meta['nombre']}"[:200]
    p.subject = "Trazabilidad de la validación (copia controlada)"
    p.creator = org or "Alfa"
    p.lastModifiedBy = org or "Alfa"
    p.keywords = "trazabilidad; validación; tablero"
    p.description = f"Emisión {emision_id}. Verificable contra el registro de auditoría de Alfa."
    p.created = p.modified = __import__("datetime").datetime.fromtimestamp(modelo.meta["ahora"] or time.time(), __import__("datetime").timezone.utc).replace(tzinfo=None)
    return wb
