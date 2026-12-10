# Prompt para la siguiente sesión (olas A-D) — 2026-12-09

Copia y pega esto en Claude Code en la computadora nueva, dentro del repositorio (`git pull` primero):

---

Lee `CLAUDE.md` y `docs/plans/2026-12-09-siguiente-sesion-olas.md`. Sigue con todas las olas sin parar, con varios
agentes en paralelo (worktrees, modelo sonnet), hasta terminarlas todas; prueba absolutamente todo e intenta romperlo.
Al final: respaldo, despliegue y prueba en producción con cuentas de prueba (`/auth/trial`), y push a main.

---

## Estado al cerrar la sesión (todo está en `main`)

### Fusionado en main
- **A · Firmas donde firma un profesional** (6c25a360 + pruebas 8f78df5a).
- **A · Descuento y margen + funciones incompatibles (SoD) + periodos cerrados** (rama SoD): matriz de autoridad con
  % de descuento y margen mínimo (también leídos del texto), SoD entre solicitudes distintas (alta/cambio de proveedor,
  cambio bancario, pago, asiento), flujo `supplier_bank_change.json` con verificación por llamada, cierre de periodo por
  firma del contralor y reapertura auditada (`POST /periods/{period}/reopen`). Ajustes → Reglas de aprobación.
- **A · Datos personales** (rama PII): `agent-runtime/app/pii.py` enmascara CURP, RFC, DNI/NIE, IBAN, CLABE, NSS,
  pasaporte, CIE-10 antes del modelo; modo por departamento (`mask`/`strict`/`allow`) en BD (migración 1180,
  `internal/piimode`, `GET/PUT /offices/{id}/pii-mode`); `store: false` en OpenAI (`LLM_ZERO_RETENTION`);
  `docs/seguridad-datos-y-retencion.md`.
- **B · Funciones de dirección** (finanzas decide excedentes, cumplimiento, menú TI).
- **B · Imputación (chargeback)** por centro de costos, cierre y exportación (migración 1140), pestaña en Dirección
  solo para finanzas.
- **B · Registro de agentes externos** (migraciones 1120/1121): registro, llamadas gobernadas, panel de inventario en el
  directorio de agentes.
- **B · Árbol de departamentos** (migración 1100): padre, liderazgo de rama, mover, subdepartamentos, límites y reglas
  que bajan por el árbol (gana el más estricto), selector de oficina en árbol.
- **A · Decisiones sobre personas — a medias** (commit «wip:» de la rama people): categoría en la ficha y detector de
  frases conectado a `runTaskOnce` con firma obligatoria. Ver pendientes.

### Verificado sobre main al cerrar
`go build ./...` y `go vet ./...` limpios; frontend `check:i18n` 0 problemas, `tsc --noEmit` limpio, `test:unit`
977/977.

### Verificación que FALTA sobre main (la máquina vieja no daba)
1. `cd backend && go vet ./... && go test ./...` completo.
2. Postgres completo: `TEST_DATABASE_URL=... go test -p 1 -timeout 90m ./internal/infrastructure/postgres/...`
   (nuevas migraciones 1100, 1120, 1121, 1140, 1180 nunca pasaron juntas; `TestPGDepartmentTree` y
   `pii_modes_pg_test.go` sin confirmar).
3. Runtime: `agent-runtime/.venv/Scripts/python -m pytest`.
4. Frontend: `npm run test:unit`, `npm run check:i18n`, `npx tsc --noEmit -p .`, `npx eslint` (hay un import sin usar
   `ReactNode` en `OfficesPanel.tsx`).
5. Revisar a mano los conflictos que resolví al fusionar: imports de `backend/internal/api/router.go`, lista de
   `test:unit` en `frontend/package.json`, y las claves añadidas al final de `frontend/src/lib/i18n/{es,en,pt}.json`.

### Pendientes por ola
**A (auditoría de negocio 2026-12-09)**
- Decisiones sobre personas: pruebas adversarias (quien pide firma vía delegado; frase dentro de un documento citado no
  dispara), `PeopleDecisionScope` en `cmd` (lector de la ficha) + `SetPeopleDecisions`, frontend (`people_decisions` en
  `DATA_CATEGORIES` de `intakeLogic.ts`, nivel alto, i18n, test con longitud 6).
- Fuentes por entregable: NO empezado. Registrar automáticamente desde `rs.seenOf(t.ID)` (`evidence.go`) en
  `StructuredOutput.Sources` (archivo+versión+hash, consulta de conector, memoria, tareas previas), marcar «sin fuentes»
  en entregables financieros, `ReviewedBy` al firmar, lista «Fuentes» en la vista del entregable, archivo de fuentes en
  `audit/bundle.go` `WriteZip`.
- SoD: añadir al ledger también a quien APRUEBA un alta/cambio de proveedor; prueba HTTP de la reapertura de periodo.
- PII: la solicitud de cambio del líder solo deja auditoría; avisar a TI/cumplimiento. Salud en texto libre y nombres no
  se detectan (documentado).

**B (agentes pausados)**
- Árbol: vista de Dirección en árbol, vista previa antes de mover, fusionar y borrado suave de ramas, techos de
  autonomía heredados y reparto de presupuesto por rama.
- Agentes externos: opción de empresa «permitir red interna» (hoy se rechaza siempre), vista de coste por departamento.
- Directorio SSO/SCIM (auditoría `estructura-y-personas.md` #5 y `adopcion-y-despliegue.md` #4): departamento y jefe
  desde el IdP, altas/bajas/cambios de área que quitan accesos.
- Piloto (`dinero-compra-y-precios.md` #6, `adopcion-y-despliegue.md` #3): piloto acotado con patrocinador, personas
  nombradas, criterios de éxito y fecha de decisión.
- Conservación de documentos por tipo (`datos-y-conocimiento.md` #4 y #6).
- Ajustes del cierre: hecho dentro de SoD (preparador ≠ revisor, firma, periodo bloqueado).

**C (brechas frente a competidores)**: ERP vía conectores MCP, centro de pruebas/evaluaciones por lotes, retención cero
(configuración hecha; falta por proveedor distinto de OpenAI), entornos y promoción (ALM), identidad del agente, traza de
sesión, disparadores por eventos, DLP por conector y agente.

**D (segundo Top-15)**: revisiones de acceso, observabilidad/SLO, holding (varias empresas), residencia/BYOK, puntos de
entrada genéricos, publicación con evaluaciones obligatorias.

### Notas
- Números de migración usados: 1100, 1120, 1121, 1140, 1180. Usar 1200+ para lo nuevo.
- Hay más de 150 worktrees viejos en `.claude/worktrees/`: limpiarlos (`git worktree prune` y borrar los ya
  fusionados) antes de lanzar más agentes; ralentizan git.
- Tres pruebas de plantillas de flujo quedaron desactualizadas tras las firmas (6c25a360); la rama SoD las actualizó.
