---
name: rrm-generator
description: Genera el JSON de un documento RRM (Regulatory Requirements Matrix / Matriz de Requerimientos Regulatorios) para la Validation Suite de DRP Assurance. Documento DIFERENCIADOR del paquete: una matriz por norma (ANMAT Disp. 4159/2023 Anexo 6, 21 CFR Part 11, EU GMP Annex 11, GAMP 5), una fila por punto, con estado coloreado (CUMPLE/PARCIAL/GAP/N/A) y trazabilidad a URS, RA y TC-OQ, con un único formato para todos los proyectos. Usar cuando el usuario tiene HLRA, URS y RA aprobados. El JSON resultante es input directo del renderer RRM — no debe contener Markdown, ni notas, ni texto fuera del objeto JSON.
---

# RRM Generator — Validation Suite

Generador del documento **RRM (Regulatory Requirements Matrix / Matriz de Requerimientos Regulatorios)**, ex-MCN.

> **Antes de empezar**: leer [`_LECCIONES-APRENDIDAS.md`](./_LECCIONES-APRENDIDAS.md) para reglas comunes (anchos de tabla, márgenes, layouts densos, etc.). Este skill solo cubre lo específico del RRM.

## Cuándo usar este skill

- El usuario ya tiene **HLRA, URS y RA aprobados** (inputs principales).
- Necesita demostrar cumplimiento regulatorio de forma sistemática y auditable.
- El RRM es **el documento que da respuesta inmediata ante una auditoría** ANMAT, FDA o EMA: su valor está en la trazabilidad cruzada.
- Inputs típicos: URS (cada punto normativo se mapea a uno o más URS), HLRA (GAPs e IRO global), RA (riesgos individuales), VP (marco normativo y categoría GAMP), conocimiento de las normas aplicables.

## Output esperado

**Un único objeto JSON** que valide contra el schema de la Validation Suite. Sin texto fuera del JSON.

## Un único formato para todas las RRM

Todas las RRM de todos los proyectos salen con **la misma estructura**, la de abajo. No se agregan secciones de Responsabilidades, Definiciones y Referencias (no forman parte del formato). Lo que cambia entre proyectos es el contenido, no la estructura.

## Estructura del JSON RRM

### Header / Metadata

```json
{
  "schemaVersion": "1.0",
  "type": "RRM",
  "package": { /* mismo de HLRA/VP/URS/RA */ },
  "document": {
    "code": "RRM-<CODIGO>",
    "titleEs": "MATRIZ DE REQUERIMIENTOS REGULATORIOS",
    "titleEn": "REGULATORY REQUIREMENTS MATRIX (RRM)",
    "headerTitle": "Matriz de Requerimientos Regulatorios (RRM)",
    "version": "<X.Y>",
    "issueDate": "<...>",
    "status": "Aprobado | Borrador",
    "processOwner": "<NOMBRE>",
    "gampCategory": "<de HLRA>",
    "normativeFramework": "<lista de normas>",
    "extras": {
      "Documento base (URS)": "URS-<CODE> v<X> — <N> requerimientos",
      "IRO Global (HLRA)": "<N> — <NIVEL>",
      "Normas mapeadas": "<N> normas: ANMAT, FDA, EMA, ISPE",
      "GAPs identificados": "<N> (<X> Mayores / <Y> Menores) — todos con controles compensatorios"
    }
  },
  "trazabilidad": {
    "recibeDe": ["URS", "HLRA", "RA"],
    "alimentaA": ["MTR", "POQ"]
  },
  "secciones": [...]
}
```

## Secciones obligatorias del RRM (en este orden)

| # | Sección | `tipo` |
|---|---|---|
| 1 | PROPÓSITO Y ALCANCE | `texto` |
| 2 | ALCANCE | `lista-incluido-excluido` |
| 3 | METODOLOGÍA DE MAPEO | `texto` |
| 4 | Una matriz por norma (ver 4) | `tabla-norma` (una por norma) |
| 5 | ANÁLISIS DE BRECHAS REGULATORIAS + tarjetas GAP | `tabla` + `tarjeta-gap-rrm` (solo si hay GAPs) |
| 6 | RESUMEN DE CUMPLIMIENTO POR MARCO NORMATIVO | `tabla` |
| 7 | CONCLUSIÓN NORMATIVA | `caja-conclusion` |

### 1. PROPÓSITO Y ALCANCE (`tipo: "texto"`)

Dos bloques de texto (`bloques: [{ "texto": "..." }, { "texto": "..." }]`). Mencionar SIEMPRE:
- Demuestra cumplimiento regulatorio sistemático y trazable del sistema.
- Vinculación URS ↔ norma ↔ RA ↔ TC-OQ.
- Permite respuesta inmediata ante una auditoría (interna o regulatoria).
- Las fuentes de input: URS, normas aplicables, hallazgos de HLRA/RA, test cases del POQ.

### 2. ALCANCE (`tipo: "lista-incluido-excluido"`)

```json
{
  "tipo": "lista-incluido-excluido",
  "titulo": "ALCANCE",
  "subIncluido": "2.1 Incluido",
  "incluido": ["..."],
  "subExcluido": "2.2 Excluido",
  "excluido": ["..."]
}
```

- **Incluido típico**: sistema completo, módulos, roles, mercados regulatorios (Argentina/USA/Europa).
- **Excluido típico**: infraestructura calificada por proveedor, funcionalidades de versión Pro, y cualquier punto o capítulo de norma que se excluya con justificación (referenciar el GAP si corresponde).

### 3. METODOLOGÍA DE MAPEO (`tipo: "texto"`)

Dos bloques de texto: (1) cómo se mapea cada punto de cada norma a URS, RA y TC-OQ y cómo se asigna el estado; (2) criterio de aplicabilidad y de exclusión (qué significa `Sí`, `No` y `Ref.`, y cómo se cuenta la cobertura). Nombrar las normas mapeadas con su nombre exacto (ver reglas).

### 4. Una matriz por norma (`tipo: "tabla-norma"`) — UNA POR NORMA

**Esta es la sección principal del documento.** Una `tabla-norma` por cada norma del marco, en este orden: **ANMAT Disp. 4159/2023 Anexo 6**, **21 CFR Part 11**, **EU GMP Annex 11**, **GAMP 5 (2da Ed., 2022)**. Si el marco normativo del proyecto incluye otra norma aplicable (por ejemplo ICH Q9 R1), se agrega con el mismo formato a continuación.

Cada tabla tiene:
- `titulo`: `<NORMA EN MAYÚSCULAS> — MATRIZ DE CUMPLIMIENTO` (EU Annex 11: `(REFERENCIA ARMÓNICA)`; 21 CFR Part 11: `(REFERENCIA INTERNACIONAL)`; GAMP 5: `— MARCO METODOLÓGICO`).
- `intro`: norma de referencia y aplicabilidad al sistema (un párrafo).
- `cobertura`: línea de resumen con la forma `N puntos evaluados | N CUMPLEN | N PARCIAL | N GAP | N N/A (detalle de los N/A) | Cobertura aplicable: X%`.
- `filas`: **UNA FILA POR PUNTO** de la norma (no por numeral), agrupadas con filas `subheader` temáticas.

```json
{
  "tipo": "tabla-norma",
  "titulo": "ANMAT DISP. 4159/2023 ANEXO 6 — MATRIZ DE CUMPLIMIENTO",
  "intro": "Norma de referencia y aplicabilidad al sistema.",
  "cobertura": "17 puntos evaluados | 14 CUMPLEN | 0 PARCIAL | 0 GAP | 3 N/A (Puntos 11, 15 y 4a) | Cobertura aplicable: 100%",
  "filas": [
    { "subheader": "PARTE GENERAL — GESTIÓN DEL CICLO DE VIDA" },
    {
      "punto": "1",
      "requisito": "Texto resumido del requisito normativo",
      "aplica": "Sí",
      "estado": "CUMPLE",
      "urs": "URS-001 | URS-NF-003",
      "raRef": "RA-001 | HLRA §6 | GAP-001",
      "tcOq": "TC-OQ-001",
      "observaciones": "Control aplicado y justificación. Numerales considerados: 1.1, 1.2."
    }
  ]
}
```

#### Campos de cada fila

- `punto`: el punto de la norma (`1`, `4a`, `§11.10(a)`, `Cap. 4`). **Una fila por punto**: los numerales o incisos que el punto abarca NO son filas; se listan dentro de `observaciones` («Numerales considerados: …»).
- `requisito`: texto resumido, en lenguaje claro (no copiar la norma textual).
- `aplica`: `Sí`, `No` o `Ref.` (`Ref.` = el punto es solo de referencia, no exigible al sistema; se cuenta como N/A). Las demás variantes («Parcial», «Si») no se usan.
- `estado`: `CUMPLE`, `PARCIAL`, `GAP` o `N/A` (palabra exacta, ver reglas).
- `urs`, `raRef`, `tcOq`: referencias concretas (ver reglas de contenido).
- `observaciones`: el control concreto que justifica el estado y los numerales considerados.

#### Agrupaciones temáticas sugeridas (filas `subheader`)

Una fila `{ "subheader": "..." }` por grupo temático, antes de las filas de ese grupo.

- **ANMAT Disp. 4159/2023 Anexo 6** (17 puntos; los puntos 5, 6, 9, 10, 11, 13, 15, 16 y 17 no tienen subnumerales y se citan por punto, nunca «9.1»; los demás tienen los numerales del catálogo normativo `js/normativa-catalogo.json`): `PARTE GENERAL — GESTIÓN DEL CICLO DE VIDA` (1–3) · `VALIDACIÓN Y CICLO DE VIDA DEL SISTEMA` (4, 4a) · `INTEGRIDAD DE DATOS Y REGISTROS ELECTRÓNICOS` (5–8) · `AUDIT TRAIL Y CONTROL DE CAMBIOS` (9–11) · `SEGURIDAD, FIRMAS ELECTRÓNICAS E INCIDENTES` (12–15) · `CONTINUIDAD DE NEGOCIO Y ARCHIVADO` (16, 17).
- **21 CFR Part 11**, por Subpart: `SUBPART A — GENERAL` (§11.1, §11.3) · `SUBPART B — ELECTRONIC RECORDS` (§11.10(a) a (k)) · `SUBPART B — FIRMAS EN REGISTROS` (§11.50, §11.70) · `SUBPART C — ELECTRONIC SIGNATURES` (§11.100, §11.200, §11.300). Un punto por inciso de §11.10 y uno por sección; los incisos de §11.200 y §11.300 se listan en `observaciones`.
- **EU GMP Annex 11** (17 puntos, equivalentes a ANMAT): `GESTIÓN DEL RIESGO Y PERSONAL` (1–3) · `VALIDACIÓN DEL SISTEMA` (4, 4.8) · `INTEGRIDAD DE DATOS` (5–8) · `AUDIT TRAIL Y GESTIÓN DE CAMBIOS` (9–11) · `SEGURIDAD, FIRMAS Y CONTINUIDAD` (12–17).
- **GAMP 5 2da Ed. (2022)**: `CLASIFICACIÓN DE SOFTWARE Y ENFOQUE BASADO EN RIESGO` · `CICLO DE VIDA Y ESPECIFICACIONES` · `PRUEBAS, DOCUMENTACIÓN E INTEGRIDAD DE DATOS`. La cobertura de esta tabla se escribe `N principios/capítulos evaluados | ... | Cobertura: X%`.

#### Estados coloreados (el renderer aplica el color automáticamente)

- **CUMPLE** → verde `#1E7E34` con fondo `#E8F5E9`
- **PARCIAL** → naranja `#B85F0F` con fondo `#FFF4E5`
- **GAP** (o "NO CUMPLE") → rojo `#A52A2A` con fondo `#FDECEA`
- **N/A** → gris `#717D8A` con fondo `#F4F6F8`

### 5. ANÁLISIS DE BRECHAS REGULATORIAS (GAP ANALYSIS) — solo si hay GAPs

> Esta sección es **OPCIONAL**, supeditada a la existencia de GAPs.
> - Si el sistema **NO tiene GAPs** → omitirla completa (la conclusión lo dice) o reemplazarla por una `caja-nota` con el texto: "No se identificaron brechas regulatorias durante el mapeo realizado."
> - Si el sistema **SÍ tiene GAPs** → tabla resumen + 1 tarjeta detallada por GAP.

#### 5.1 Tabla resumen (`tipo: "tabla"`)

```json
{
  "tipo": "tabla",
  "titulo": "ANÁLISIS DE BRECHAS REGULATORIAS — RESUMEN",
  "intro": "Texto introductorio.",
  "columnas": ["GAP-ID", "Tipo", "Norma", "Impacto", "URS Afectados", "Estado"],
  "widths": [50, 60, 90, 75, 100, 80],
  "filas": [
    ["GAP-001", "NC Menor", "ANMAT §9", "BAJO", "URS-XXX", { "text": "Control comp. definido", "color": "#B85F0F", "bold": true }]
  ]
}
```

#### 5.2 Tarjeta detallada por GAP (`tipo: "tarjeta-gap-rrm"`)

Una tarjeta por cada GAP:

```json
{
  "tipo": "tarjeta-gap-rrm",
  "id": "GAP-002",
  "severidad": "GAP Mayor",
  "titulo": "Sin Firma Electrónica Nativa",
  "norma": "ANMAT Disp. 4159/2023 Anexo 6, punto 14 | 21 CFR Part 11 Subpart C | EU Annex 11 §14",
  "requisito": "Texto del requisito normativo violado",
  "impacto": "MEDIO — texto del impacto GxP",
  "descripcion": "Texto descriptivo del GAP",
  "ursAfectados": "URS-XXX | URS-YYY",
  "controlesCompensatorios": ["Control 1 ...", "Control 2 ..."],
  "accion": "Texto de acción requerida",
  "requiereFirma": true
}
```

- `severidad`: `GAP Mayor` | `GAP Menor` | `NC Crítico` | `NC Menor`. El renderer pinta el encabezado por severidad (rojo = Mayor/Crítico, naranja = Menor).
- `controlesCompensatorios`: array (lista numerada) o string (párrafo).
- `requiereFirma`: `true` solo en GAPs Mayores / NC Críticos (banner «REQUIERE FIRMA FORMAL DEL PROCESS OWNER + GERENTE QA»).

### 6. RESUMEN DE CUMPLIMIENTO POR MARCO NORMATIVO (`tipo: "tabla"`)

Una fila por tabla-norma. **Columnas exactas** (en este orden y con estos nombres): `Marco Normativo`, `Evaluados`, `CUMPLE`, `PARCIAL`, `GAP`, `N/A`, `Cobertura`.

```json
{
  "tipo": "tabla",
  "titulo": "RESUMEN DE CUMPLIMIENTO POR MARCO NORMATIVO",
  "columnas": ["Marco Normativo", "Evaluados", "CUMPLE", "PARCIAL", "GAP", "N/A", "Cobertura"],
  "widths": [135, 55, 50, 50, 40, 40, 85],
  "filas": [
    ["ANMAT Disp. 4159/2023 Anexo 6", { "text": "17", "alignment": "center" }, { "text": "14", "alignment": "center", "color": "#1E7E34", "bold": true }, { "text": "0", "alignment": "center" }, { "text": "0", "alignment": "center" }, { "text": "3", "alignment": "center", "color": "#717D8A" }, { "text": "100%", "alignment": "center", "bold": true }]
  ]
}
```

Los números de cada fila **coinciden con el conteo de las filas de la tabla-norma y con su línea `cobertura`**. Colores manuales en celdas: verde (`#1E7E34`) CUMPLE, naranja (`#B85F0F`) PARCIAL, rojo (`#A52A2A`) GAP, gris (`#717D8A`) N/A.

### 7. CONCLUSIÓN NORMATIVA (`tipo: "caja-conclusion"`)

Caja de conclusión con `titulo: "CONCLUSIÓN NORMATIVA"`, `conclusion` (la frase de cierre), `decision` (`APROBADO` / `APROBADO CON OBSERVACIONES` / `NO APROBADO`), `color` (`success` / `warning` / `error`) y `detalles` o `parrafos` con:
1. Nivel de cumplimiento por marco (cifras del resumen).
2. GAPs identificados y sus controles compensatorios.
3. Valor del RRM como documento de referencia para auditorías.
4. **DECISIÓN explícita**: estado del sistema y firmas requeridas para avanzar a la siguiente fase.

## Regla de cobertura

**Cobertura aplicable = CUMPLE / (evaluados − N/A)**, con la cifra real, redondeada al entero. Se calcula con los conteos reales de las filas; no se estima.

- **Nunca «100 %» si hay algún PARCIAL o GAP** en la tabla (con 1 PARCIAL sobre 17 evaluados y 3 N/A: 13/14 = 93 %).
- Los puntos con `aplica = Ref.` o `No` y `estado = N/A` no entran en el divisor.
- La misma cifra va en la línea `cobertura` de la tabla-norma, en la columna `Cobertura` del resumen y en la conclusión.

## Reglas de contenido

1. **`requisito` en lenguaje claro y abreviado** (no copiar la norma textual).
   - ✅ «Audit trail debe registrar creación, modificación y borrado de registros GxP.»
   - ❌ copy-paste de 200 palabras de la norma original.
2. **`urs` con referencia concreta** (`URS-001 al URS-016 | URS-NF-001`). Usar solo IDs de `validReferenceIds.allUrsIds` del Context Pack. Si no hay URS asociado: «—».
3. **`raRef`** referencia el riesgo (`RA-001 al RA-006`, `GAP-002`, `HLRA §6`). Solo IDs de `validReferenceIds.allRaIds`. Si no aplica: «—».
4. **`tcOq`** referencia el test case del POQ (`TC-OQ-001 al TC-OQ-008`; de IQ: `TC-IQ-XXX`; pendiente: «—»).
5. **`observaciones`** documenta el control concreto que justifica el estado y lista los numerales considerados.
   - ✅ «Bloqueo automático tras 5 intentos (URS-003). Audit trail con IP. Numerales considerados: 12.1, 12.2.»
   - ❌ «El sistema cumple esta norma.»
6. Estados típicos: CUMPLE 75-95 %, PARCIAL 0-15 %, GAP 0-5 %, N/A con justificación documentada. Más de 10 % en GAP: el sistema requiere rediseño antes de validar.

### GAPs y firma formal

- **GAP Menor / NC Menor**: corrección documental o procedimental. NO requiere firma formal (`requiereFirma: false`).
- **GAP Mayor / NC Crítico**: limitación funcional aceptada con controles compensatorios. **REQUIERE firma formal de Process Owner + Gerente QA** (`requiereFirma: true`).

---

## Reglas estrictas (NUNCA violar)

1. **Output: solo el objeto JSON.** Sin Markdown, sin notas, sin texto explicativo.
2. **Cada `estado` es uno de**: `CUMPLE`, `PARCIAL`, `GAP`, `N/A`. Sin variantes («Conforme», «Cumple parcial»): el renderer colorea por palabra exacta.
3. **`aplica` es uno de**: `Sí`, `No`, `Ref.`.
4. **`type: "RRM"`** siempre en mayúsculas.
5. **`document.extras` incluye** `"Documento base (URS)"`, `"IRO Global (HLRA)"`, `"Normas mapeadas"` y `"GAPs identificados"`.
6. **Anchos de `tabla-norma` y de `tarjeta-gap-rrm` son fijos** en el renderer (no configurar).
7. **Sección de GAPs supeditada a su existencia.** Sin GAPs: omitirla o reemplazarla por el mensaje breve. NO incluir tarjetas vacías.
8. **`requiereFirma: true` solo en GAPs Mayores / NC Críticos.**
9. **Trazabilidad**: cada fila de `tabla-norma` tiene al menos `urs` o `raRef` poblado. Excepción: las filas N/A pueden llevar «—» en ambos.
10. **Nombres**: la norma argentina es **«ANMAT Disp. 4159/2023 Anexo 6»**; nunca «Anexo 5» (el Anexo 5 de ANMAT no forma parte de este marco).
11. **Siglas vigentes**: `IRO` (no «RAI»), `RRM` (no «MCN»).
12. **Equivalencias ANMAT ↔ EU Annex 11**: en la tabla de EU Annex 11, las observaciones mencionan la equivalencia («Equivalente a ANMAT punto X») para no duplicar el texto.
13. **21 CFR Part 11 Subpart C** sin firma electrónica nativa: los puntos van como `N/A` con justificación y se referencia el GAP correspondiente.
14. **No incluir** secciones de Responsabilidades, Definiciones y Abreviaturas ni Referencias Documentales: no forman parte del formato.
15. IDs de nuevos GAP/URS/RA: solo los que autoriza el Context Pack (`idInventory`, `validReferenceIds`); nunca inventar ni saltar.

---

## Ejemplo de input mínimo

> "Generá el RRM para <SISTEMA> (<CÓDIGO>). Tengo HLRA, URS y RA aprobados, con los GAPs identificados y su severidad. Mercados: Argentina, USA, Europa. Process Owner: <NOMBRE>."

El skill genera el JSON RRM completo con:
- Propósito y alcance, alcance incluido/excluido y metodología de mapeo.
- Cuatro matrices por norma (ANMAT, 21 CFR Part 11, EU Annex 11, GAMP 5), una fila por punto, con subencabezados temáticos, `aplica`, estado coloreado y trazabilidad URS ↔ RA ↔ TC-OQ, cada una con su línea de cobertura.
- Análisis de brechas con una tarjeta por GAP (solo si hay GAPs).
- Resumen de cumplimiento por marco normativo (7 columnas) y conclusión normativa con decisión.
