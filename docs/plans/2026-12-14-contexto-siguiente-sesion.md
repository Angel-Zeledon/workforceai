# Contexto para la siguiente sesión (2026-12-14)

Léelo junto con `CLAUDE.md` (decisiones del dueño) y `docs/plans/2026-12-14-traspaso-despliegue.md` (cómo desplegar).

## 0. Un solo repositorio

Desde el 2026-12-14 este repo (`Angel-Zeledon/workforceai`) contiene las dos apps: Office en la raíz y el antiguo
repo mlflow completo, con su historia, en `mlflow/` (`mlflow/apps/web` = Labs, `mlflow/apps/portal`,
`mlflow/apps/site`, `mlflow/apps/learn`). El repo `Angel-Zeledon/mlflow` queda como histórico; no se sube nada allí.
Donde este documento dice «repo mlflow», léase la carpeta `mlflow/`.

## 1. Qué es el producto ahora

**Una sola marca: mymlflow.** Dos productos **independientes** (cada uno con sus cuentas, su instalación y su licencia
on-premise), que se presentan así:

| Producto | Nombre en pantalla | Dirección | Código |
|---|---|---|---|
| **mymlflow Office** | es «mymlflow Oficinas», en «mymlflow Office», pt «mymlflow Escritórios» | office.mymlflow.com | **este repo** (`Documents/angel/workforceai`) |
| **mymlflow Labs** | es «mymlflow Laboratorio», en «mymlflow Labs» | labs.mymlflow.com (antes app.) | repo `Documents/angel/mlflow`, `apps/web` |
| Portal | «¿A dónde quieres ir?» | app.mymlflow.com | repo mlflow, `apps/portal` (nuevo) |
| Landing + documentación | — | mymlflow.com (`/office`, `/labs`, `/docs/office/...`; Labs conserva las rutas `/docs` de siempre) | repo mlflow, `apps/site` |
| Aprendizaje | — | learning.mymlflow.com (`/office`, `/labs`; cursos en `/courses/<id>/...`) | repo mlflow, `apps/learn` |

**Cómo se presentan (decisión del dueño):** Office es el **producto principal y completo**: una oficina cubre todo lo
que un corporativo necesita para dar IA a cada departamento. Labs es la **ampliación** para el equipo que necesite ML
avanzado (entrenar, desplegar y vigilar modelos propios): allí tiene todo lo que su equipo necesita. Office va siempre
primero; Labs nunca como producto par.

**Modelo de negocio:** se vende on-premise con licencia, no suscripción. Cada empresa conecta el modelo de IA que
quiera (sus claves de OpenAI/Anthropic/Azure… o un modelo local: vLLM, Ollama…). Nada depende de nuestros servidores;
la versión alojada es demo y prueba. Office no tiene precio publicado («Contactar ventas»); Labs sí (licencia).

**La marca vieja «AI Workforce OS» / WorkforceAI / workforceai.es ya no se muestra.** Se mantienen a propósito los
identificadores técnicos: módulo Go `aiworkforce/backend`, rutas del VPS `/opt/workforceai`, `metadata.app=workforceai`
de facturación, comando `/workforce` de Slack, correo `no-reply@workforceai.es` (decisión: se deja así por ahora).
workforceai.es redirige (308) a mymlflow.com/es/office y app.workforceai.es a office.mymlflow.com. La carpeta
`landing/` de este repo está retirada (su contenido se portó a `apps/site`).

## 2. Estado al cerrar esta sesión

**En `main` de este repo y en GitHub:** todo lo de las olas, seguridad, interfaz por perfil, departamentos, canales
(Teams/Office/Slack/Gmail/API), kits de capacidades (16, con 3 de datos), «(?)», on-premise, MCP del sistema, voz,
sonidos, almacenes Snowflake/BigQuery/Databricks (solo lectura, probados contra simulaciones), botón de volver a una
versión de agente, versión del agente en trazas, la marca mymlflow Office y los enlaces a mymlflow.com/learning.
La historia de `main` se reescribió para quitar un binario de 73 MB (ver el traspaso de despliegue).

**En ramas del repo mlflow, sin integrar en su `main` (cada una en su worktree):**
- `feat/unify-portal` (`Documents/angel/mlflow-unify-portal`): `apps/portal` + Labs movido a labs. (código, SDK, MCP,
  infra/Caddy con redirecciones 308 de app.→labs.). Visto en capturas: bien.
- `feat/unify-learn-split` (`mlflow-unify-learn-split`): learning dividido Oficinas/Laboratorio; cursos con
  `product`; cursos nuevos de Office `office-getting-started`, `office-department-leaders`, `office-management`
  (desde la guía de usuario) y `ai-agents-for-data-teams`.
- `feat/unify-site-merge` (`mlflow-unify-site-merge`): portada mymlflow, `/office`, `/labs`, documentación de Office
  (24 páginas en/es) con selector de producto.
Ya se avisó a la sesión que mantiene el repo mlflow; avisarla otra vez antes de integrar en su `main`.

**En curso al cerrar (pueden haber terminado):**
- Capturas nuevas de Office: `Documents/angel/office-shots/{es,en}/*.webp` + `manifest.json` (scripts sin commit
  `scripts/dev/e2e/shots.mjs`/`shots.sh`).
- Capturas nuevas de Labs: `Documents/angel/labs-shots/` (`docs-img/` reemplaza con el mismo nombre las de
  `apps/site/public/docs/img`; `learn/` para los pasos de los cursos de Labs) + `manifest.json`.
- Un agente corrigiendo fallos vistos en las capturas de Office (rama `worktree-agent-…` en `.claude/worktrees/`):
  idiomas mezclados en catálogo, aprobaciones y chat; `aiworkforce` en la tarjeta MCP; `SKILL.md` y `fs · write`
  visibles; comprobar que carga IBM Plex Sans.
- Suite de Postgres de este repo en Docker; única falla vista: `TestBreakingTheDisputePauseWithEuphemismsAndTricks`
  (intermitente por tiempo con la máquina cargada; repetirla sola).

## 3. Lo que falta, en orden

Hecho y en GitHub (`main`, 2026-12-14): capturas nuevas de las dos apps en documentación y learning; landing, docs,
learning y portal unidos; páginas legales unificadas (Costa Rica como ley principal) y consentimiento en Office;
ruteo de modelos en pantalla; confirmación MCP en «Te necesitan»; formulario de almacenes; portugués en el servidor;
limpieza de código y de la landing vieja; todo en un solo repo (`mlflow/`).

1. **Revisión en navegador** (Playwright en Docker) de mymlflow.com (portada, `/office`, `/labs`, `/legal`, docs),
   learning y el portal, a 1280 y 375 px. Solo el portal se ha visto en pantalla.
2. **Despliegue** en la otra máquina siguiendo `docs/plans/2026-12-14-traspaso-despliegue.md`: respaldo, DNS,
   Office, Labs/portal/site/learning desde `mlflow/`, passkeys de Labs con RP ID `mymlflow.com`, prueba con cuentas
   de prueba (`/auth/trial` en Office, «Try the demo» en Labs), nunca con datos reales.

**Decisiones o datos del dueño pendientes:**
- Datos reales del titular para las páginas legales (`mlflow/apps/site/lib/legal-entity.ts`): razón social, cédula
  jurídica, domicilio completo, si hay DPO, proveedor y región del VPS. Hoy: «mymlflow», «en trámite», San José.
- Crear `privacy@`, `legal@` (y `security@`) en mymlflow.com o dar otros. Correo de envío de Office sigue en
  `no-reply@workforceai.es` (decisión: así por ahora).
- **Revisión por un abogado** de las páginas legales antes de publicar; en particular, si la Ley 8968 exige inscribir
  bases de datos ante PRODHAB y la vigencia de la Ley 21.719 de Chile.
- Marca de IA en el borrador del complemento de Gmail (hoy no la lleva).
- Revocar el token de GitHub que se pegó en el chat cuando ya no haga falta; archivar el repo `Angel-Zeledon/mlflow`.

**Huecos de producto conocidos (para próximas sesiones):**
- Conectores del catálogo (SharePoint, Drive, Slack, Gmail…) y almacenes (Snowflake, BigQuery, Databricks, incluida
  la firma por par de claves) probados solo contra simulaciones, nunca contra cuentas reales.
- Instalación on-premise nunca hecha en el centro de datos de un cliente; modelo local no medido con GPU real.
- Portugués pendiente en el servidor: las ~264 habilidades iniciales (`skills/builtin/pt` no existe), catálogos
  grandes de plantillas de proyectos y de workflows/packs, la tienda (~975 textos), briefs largos de demodata, la
  descripción de invitaciones de calendario, alias de comandos; la lista exacta está en la prueba
  `internal/i18nguard`.
- Derechos de las personas (`docs/compliance/legal-mapping.md`): falta que la persona pida su propio borrado, una
  pantalla única de rectificación, registro de solicitudes, explicación de decisiones automatizadas y notificación
  de brechas automatizada (hoy solo documentada).
- La confirmación MCP en «Te necesitan» no llega en vivo (se refresca cada 2 min; dura 10).
- Labs: 26 archivos de prueba de `mlflow/apps/web` (46 pruebas) fallan ya en el `main` anterior (no es regresión;
  algunas por `localStorage` en jsdom con Node reciente); 38 pasos de cursos de Labs sin captura (necesitan proveedor
  de IA configurado o datos de ejemplo); 3 notebooks de ~51 MB en la historia de `mlflow/` (se pueden purgar).
- Capturas de Office: el modo voz no tiene captura (el navegador de pruebas no tiene micrófono); `office-mcp` sale a
  media página.
- Prueba intermitente por tiempo con la máquina cargada: `TestBreakingTheDisputePauseWithEuphemismsAndTricks` y
  `TestStalledRetryRerunsTheSameExecutionOnceAndIsIdempotent` (pasan solas).

## 4. Cómo se trabaja aquí

- Todo lo que ve el dueño, en español. Agentes en paralelo con worktrees y modelo Sonnet cuando el dueño lo pide.
- **Docker para todo** (decisión del dueño): `scripts/dev/dtest.sh` (`pg-up`, `go`, `gopg`, `py`, `fe`, `ferun`);
  app completa en local con `scripts/dev/e2e/stack.sh up` (http://localhost:58080) y recorrido `tour.sh`.
  Si otra sesión necesita Docker, coordinar. Fallback local: Go en `~/.local/toolchains/go/bin`, Node del sistema con
  `frontend/node_modules`, Python en `agent-runtime/.venv`.
- Labs en local para capturas: receta en `mlflow/handoff/testrig` (contenedores `mm-shots-api` y
  `mm-shots-web`, http://127.0.0.1:3020, «Try the demo»).
- Push a GitHub: la credencial está en el llavero de macOS (token del dueño). El dueño la pegó en el chat: recomendar
  revocarla cuando ya no haga falta.
- Migraciones nuevas de Office: usadas hasta la 1661 (1650 consentimiento legal, 1660 topes de modelo por
  departamento, 1661 confirmaciones MCP). Seguir desde la 1670.
- El repo mlflow ya está dentro de este (`mlflow/`): no se sube nada a `Angel-Zeledon/mlflow`. Los cursos de Labs
  de learning no se reescriben, solo se etiquetan (petición de la sesión que los escribió).
