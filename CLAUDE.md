# AI Workforce OS — guía para Claude

## Para quién es el producto (decisión del dueño, 2026-12-06)

**Solo corporativos con varios departamentos.** Cada departamento es una oficina (la Central y RR. HH., Ventas,
Contabilidad, Legal…), con sus agentes, archivos, memoria y conversación propios, que no se cruzan con los de otra
oficina. El comprador es la empresa y la administran sus responsables.

**Se abandona la oficina "con todo" para una sola persona**: nada de autónomos, freelancers, negocio pequeño ni la
opción «solo yo» al registrarse. No se diseñan pantallas, textos, planes, plantillas ni demos para ese público.

Lo que sí sigue:
- **Vista simple** (`/asistente`): un empleado de la empresa que tiene un solo agente ve un chat tipo ChatGPT; los
  administradores ven la oficina completa. Es una pantalla para la persona dentro del corporativo, no un producto
  para particulares.
- Agentes personales de un empleado dentro de su departamento.

Ante una duda de alcance, la pregunta es: «¿sirve a un corporativo con departamentos?». Si solo tiene sentido para
una persona sola, no va.

## Cómo trabajar con el dueño

- Todo lo que el dueño ve, en español (también los encargos a los agentes).
- Estilo visual: blanco puro, azul #0A66C2, IBM Plex Sans, esquinas de ~10 px, nada infantil. La oficina siempre en 3D.
- Ninguna pantalla muestra texto técnico (códigos, `status 5xx`, JSON, nombres de excepción): todo error dice qué pasa
  y qué hacer (`frontend/src/lib/errors.ts`; la prueba `errors.test.mjs` lo vigila).
- v1 sin integraciones de un proveedor concreto (Slack, Gmail…): solo formas genéricas de importar datos.

## Pruebas

- Backend: `cd backend && go vet ./... && go test ./...`. Los tests de Postgres solo corren con `TEST_DATABASE_URL`
  (sin él se saltan y la suite parece verde).
- Runtime: `agent-runtime/.venv/Scripts/python -m pytest` (no el Python global).
- Frontend: `npm run test:unit`, `npm run check:i18n`, `npx tsc --noEmit -p .` en `frontend/`.
- Sin Docker en local (consume demasiado). Si la máquina no da para la verificación completa: lo ligero en local,
  luego respaldo, despliegue y prueba en producción.

## Producción

- VPS: `/opt/workforceai/src/deploy/vps` (`deploy.sh`, `backup.sh`; respaldo antes de cada despliegue).
- El runtime se instala con `agent-runtime/constraints.txt` (versiones exactas de producción): una versión nueva de
  `crewai` u `openai` entra solo cambiando ese archivo y pasando las pruebas.
- Pruebas en producción con una cuenta de prueba (`/auth/trial`), nunca enviando nada real desde la empresa del dueño.
