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

1. Integrar los arreglos de las capturas en `main`, rehacer las capturas afectadas (`shots.sh` con `ONLY=…`).
2. Meter las capturas en la documentación (`<Screenshot src=…>` de `apps/site`) y en las lecciones (`apps/learn`),
   Office y Labs. Sustituir las imágenes viejas de `apps/site/public/office/` (marca antigua).
3. Revisar en navegador (Playwright en Docker) portada, `/office`, `/labs`, docs, learning y portal, en 1280 y 375 px.
4. Integrar las tres ramas en `main` de mlflow (avisando a su sesión), push de los dos repos.
5. Despliegue en la otra máquina siguiendo el traspaso: respaldo, DNS, despliegue de Office, Labs, portal, site y
   learning; prueba con cuentas de prueba (`/auth/trial` en Office, «Try the demo» en Labs), nunca con datos reales.

**Decisiones abiertas del dueño:** páginas legales propias de Office (hoy el pie enlaza las de Labs); contacto de
ventas/seguridad de Office (provisional `sales@mlfly.es`); mover el correo de envío al dominio mymlflow.

**Huecos de producto conocidos:** conectores del catálogo (SharePoint/Drive…) probados solo con simulación;
almacenes sin formulario propio ni explorador de esquema; ruteo de modelos por niveles solo por configuración;
instalación on-premise nunca hecha en el centro de datos de un cliente.

## 4. Cómo se trabaja aquí

- Todo lo que ve el dueño, en español. Agentes en paralelo con worktrees y modelo Sonnet cuando el dueño lo pide.
- **Docker para todo** (decisión del dueño): `scripts/dev/dtest.sh` (`pg-up`, `go`, `gopg`, `py`, `fe`, `ferun`);
  app completa en local con `scripts/dev/e2e/stack.sh up` (http://localhost:58080) y recorrido `tour.sh`.
  Si otra sesión necesita Docker, coordinar. Fallback local: Go en `~/.local/toolchains/go/bin`, Node del sistema con
  `frontend/node_modules`, Python en `agent-runtime/.venv`.
- Labs en local para capturas: receta en `handoff/testrig` del repo mlflow (contenedores `mm-shots-api` y
  `mm-shots-web`, http://127.0.0.1:3020, «Try the demo»).
- Push a GitHub: la credencial está en el llavero de macOS (token del dueño). El dueño la pegó en el chat: recomendar
  revocarla cuando ya no haga falta.
- Migraciones nuevas: la última usada es 1640; reservados 1650–1669 (no usados). Seguir desde 1650.
- Coordinación con la sesión del repo mlflow («Pull del repositorio»): no tocar sus ramas `feat/studio-*`; avisar
  antes de integrar en su `main`; ella pidió no reescribir los cursos de Labs, solo etiquetarlos.
