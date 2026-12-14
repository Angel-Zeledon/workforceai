# Capacitación y certificaciones (2026-12-06)

Pedido del dueño: «tiene que hacer certificaciones como los learning de mymlflow.com y stockai.com, revisa sus webs y
cópialos, está medio inspirado en los módulos de Azure».

Referencias del mismo dueño, revisadas el 2026-12-06:
- **learning.mlflow.es** (código: `~/Documents/mlflow-es/apps/learn` + `services/api/mlflow_es_server/api/academy.py`):
  curso → módulos → pasos (5-8 min, «App» o «Concepto»), página de curso con «qué aprenderás», examen de
  certificación (30 preguntas al azar, 60 min, aprobado con 24 = 80 %, reintento a las 24 h), certificado con código
  verificable públicamente.
- **learning.stockai.es** (código: `~/Documents/forecasting/Frontend/src/components/learning/*`,
  `src/app/capacitacion/*`, `src/i18n/learningQuiz.ts`): dentro de la misma app Next.js en `/capacitacion`; **rutas por
  rol** (Compras, Bodega, Gerencia, Administración) con sus lecciones; cada lección con test de práctica (la primera
  opción es la correcta en los datos, la pantalla las baraja, explicación en cada respuesta, repetición libre); un
  examen corregido en el servidor (las preguntas del examen no viajan al navegador con su respuesta); verificación por
  código (`SAI-AB12-CD34`); panel **«Mi equipo»** para el administrador con quién estudió, aprobó y se certificó, y CSV.
- **Microsoft Learn / Azure** (inspiración de estructura, sin copiar textos ni marca): rutas de aprendizaje por rol,
  módulos con unidades y comprobación de conocimientos, certificaciones por nivel (Fundamentos, Asociado, Experto).

## Qué construimos

Un centro de capacitación dentro de la app, en `/capacitacion` (público para leer; examen con la cuenta de la app),
con **tres rutas de aprendizaje y tres certificaciones, una por nivel de vista del corporativo** (ver CLAUDE.md):

| Ruta (id) | Para quién | Certificación | Nivel |
|---|---|---|---|
| `empleado` | quien trabaja con su agente o sus agentes | Usuario certificado de mymlflow Oficinas | Fundamentos |
| `lider` | responsable de un departamento | Líder de departamento certificado | Asociado |
| `direccion` | dueño y administradores | Administrador certificado de mymlflow Oficinas | Experto |

Cada ruta: 4-6 módulos; cada módulo: 3-6 unidades (5-10 min) y una comprobación de conocimientos de práctica (4-6
preguntas). Ninguna ruta exige la anterior para estudiar; el examen de `lider` y `direccion` tampoco exige el de
`empleado` (se recomienda en la página).

**Examen** (igual en las tres): 30 preguntas al azar del banco de esa certificación (banco ≥ 60, distintas de las de
práctica), 60 min con el reloj del servidor, aprobado con 24 (80 %), reintento a las 24 h de un suspenso. Las respuestas
se guardan en el servidor según se marcan; un examen cuyo tiempo acaba se corrige con lo guardado. Un aprobado emite un
certificado con código `WFA-XXXX-XXXX` (Crockford base32) a nombre de la persona.

**Verificación pública**: `/capacitacion/verificar?codigo=…` muestra nombre, certificación, nivel, fecha y si es
válido. Sin el correo ni la empresa de la persona.

**Mi equipo** (`/capacitacion/equipo`): dueño y administradores ven a toda la empresa; un líder, a las personas de sus
departamentos. Por persona: departamento, unidades completadas por ruta, certificaciones (fecha) y último intento.
Descarga CSV.

Idioma: interfaz en es/en/pt (claves `learn.*`); **contenido de lecciones y exámenes en español en esta entrega** (en
inglés/portugués la página lo avisa en una línea). Sin PDF ni correo en esta entrega: la página del certificado se puede
imprimir.

## Reglas de contenido

- Todo lo que una lección o pregunta afirma de la app es lo que la app hace hoy, comprobado en el código (rutas de
  `frontend/src/app`, textos de `frontend/src/lib/i18n/es.json`, reglas en `backend/internal`). Nada inventado: si
  una función no existe, no se enseña. Se cita la pantalla con el nombre que lleva en la app.
- Español claro, frases cortas, sin emojis, sin métricas de «ahorras N personas», sin texto técnico salvo donde la
  ruta `direccion` lo necesite (y explicado).
- Cada unidad: `aprenderas` (2-4 objetivos), cuerpo en bloques, opcional `en_la_app` (pasos concretos en la pantalla
  que corresponde, con su ruta) y `errores` (errores comunes).

## Formato de los datos

**Contenido de práctica** (viaja al navegador): `frontend/src/content/capacitacion/<ruta>.json`:

```json
{
  "id": "empleado", "nivel": "fundamentos", "horas": 3,
  "titulo": "…", "resumen": "…", "para_quien": "…", "objetivos": ["…"],
  "certificacion": { "id": "empleado", "titulo": "Usuario certificado de mymlflow Oficinas" },
  "modulos": [
    { "id": "primeros-pasos", "titulo": "…", "descripcion": "…",
      "unidades": [
        { "id": "abre-tu-chat", "titulo": "…", "minutos": 6, "tipo": "app",
          "aprenderas": ["…"],
          "bloques": [ { "tipo": "texto", "texto": "…" }, { "tipo": "pasos", "items": ["…"] },
                       { "tipo": "nota", "texto": "…" } ],
          "en_la_app": { "ruta": "/asistente", "pasos": ["…"] },
          "errores": ["…"] } ],
      "practica": [ { "q": "…", "options": ["correcta", "…", "…"], "why": "…" } ] } ]
}
```
`tipo` de unidad: `app` (práctica en la pantalla) o `concepto`. Ids en minúsculas con guiones, únicos en la ruta. **La
primera opción de cada pregunta es la correcta** (la pantalla baraja). Ids de unidad globales: `<ruta>/<modulo>/<unidad>`.

**Banco del examen** (solo en el servidor, embebido): `backend/internal/academy/exams/<ruta>.json`:

```json
{ "cert": "empleado", "questions": [ { "id": "e-001", "module": "primeros-pasos", "q": "…",
   "options": ["correcta", "…", "…", "…"], "why": "…" } ] }
```
Mismo convenio: la primera opción es la correcta; el servidor baraja y guarda el orden mostrado. ≥ 60 preguntas, todos
los módulos cubiertos, ninguna igual a una de práctica.

## API (`/api/v1/academy`, Go)

- `GET /academy/certifications` público: el catálogo `[{id, title, level, questions: 30, minutes: 60, pass: 24}]`.
- `GET /academy/certificates/{code}` público: `{code, full_name, cert, title, level, issued_at, valid}` o 404.
- Con sesión de la app (cualquier rol, cuentas de prueba incluidas):
  - `GET /academy/me` → `{progress: ["empleado/primeros-pasos/abre-tu-chat", …], certs: [{cert, status: none|open|passed|failed, code?, issued_at?, best?, retry_at?, exam_id?}]}`.
  - `PUT /academy/progress` `{unit, done}` → 204 (valida que la unidad exista en el catálogo de unidades que el
    backend conoce: lo comprueba contra los ids del banco/catálogo embebido; ids desconocidos → 400).
  - `POST /academy/exams` `{cert}` → el examen abierto o uno nuevo: `{id, cert, ends_at, questions: [{q, options}], answers: [n|null]}`; 429 con `retry_at` si aún no puede reintentar; 409 si ya está aprobada.
  - `PUT /academy/exams/{id}/answers` `{answers}` → 204 (hasta `ends_at` + 60 s de margen).
  - `POST /academy/exams/{id}/submit` `{answers}` → `{score, total, pass, passed, by_module: [{module, right, total}], code?, retry_at?}`.
  - Un examen vencido se corrige al consultarlo (`GET /academy/me` o `submit`).
- `GET /academy/team` (dueño/admin: toda la empresa; líder: sus departamentos; otros 403) → `{rows: [{user_id, name, email, offices, progress: {empleado: n, lider: n, direccion: n}, certs: [{cert, issued_at, code}], last_attempt}]}`; `?format=csv` devuelve CSV (UTF-8 con BOM, `;` no: coma, cabeceras en español).

Tablas (migración `840_academy.sql`): `academy_progress(org_id, user_id, unit_id, done_at, PK(org_id,user_id,unit_id))`,
`academy_exams(id, org_id, user_id, cert, items jsonb, answers jsonb, started_at, ends_at, submitted_at, score, passed)`,
`academy_certificates(code PK, org_id, user_id, cert, full_name, issued_at, exam_id)`. Store en memoria y en Postgres,
como el resto del backend. Límite de uso: el mismo limitador por usuario de la API.

El catálogo de unidades que valida `PUT /progress` lo genera el backend del mismo JSON del frontend: un `go:generate`
o una copia embebida `backend/internal/academy/units.json` (solo ids y módulo) que una prueba compara con
`frontend/src/content/capacitacion/*.json`.

## Pantallas (Next.js, fuera del grupo `(app)`, como `/prueba`)

- `/capacitacion`: portada: tres rutas como tarjetas (nivel, horas, módulos, certificación), «Verificar un
  certificado», «Mi equipo» si corresponde, progreso si hay sesión.
- `/capacitacion/[ruta]`: la ruta: para quién, qué aprenderás, módulos con sus unidades y minutos, progreso, bloque de
  la certificación («Presentar el examen»).
- `/capacitacion/[ruta]/[modulo]/[unidad]`: la unidad: migas, «Unidad n de m», minutos, objetivos, bloques, «En la app»
  (con enlace a la pantalla), errores comunes, «Marcar como hecha», anterior/siguiente; al final del módulo, la
  comprobación de práctica (como el QuizRunner de StockAI: baraja, corrige al momento, explica, repetir).
- `/capacitacion/[ruta]/examen`: como LearningExam de StockAI sin el paso del correo (usa la sesión; si no hay, lleva al
  login y vuelve): reglas → examen (puntos por pregunta, reloj, guardado continuo) → resultado por módulo → certificado.
- `/capacitacion/certificado/[codigo]`: el certificado imprimible; `/capacitacion/verificar`: formulario + resultado.
- `/capacitacion/equipo`: la tabla de Mi equipo + CSV.
- Entrada desde la app: «Capacitación» en el menú de la cuenta y en la columna de la vista simple.

Estilo: el de la app (blanco, azul #0A66C2, IBM Plex Sans, esquinas ~10 px), legible a 375 px, sin emojis.
