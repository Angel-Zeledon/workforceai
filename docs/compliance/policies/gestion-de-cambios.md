# Política de gestión de cambios

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]

## 1. Alcance
Código (backend Go, runtime Python, frontend), configuración, migraciones de base de datos e infraestructura del despliegue.

## 2. Proceso actual
1. **Control de versiones:** todo cambio vive en git; el historial es el registro de cambios.
2. **Integración continua** (`.github/workflows/ci.yml`): compilación, `go vet`, pruebas, pruebas con `-race` en paquetes críticos, pruebas del runtime, pruebas y compilación del frontend, escenario de humo y pruebas de extremo a extremo. `govulncheck`, `npm audit` y `hadolint` se ejecutan pero no bloquean (hoy).
3. **Publicación:** en `main`, las imágenes se publican a GHCR con tag `sha-<corto>`.
4. **Despliegue:** `deploy/vps/deploy.sh`, **con respaldo previo** (`backup.sh`). El runtime se instala con `agent-runtime/constraints.txt` (versiones exactas de producción).
5. **Verificación:** prueba en producción con una cuenta de prueba (`/auth/trial`), nunca enviando nada real desde una empresa cliente.
6. **Reversión:** procedimiento de rollback en `docs/DEPLOY.md`. Las migraciones tienen versión descendente (`backend/migrations/down/`).

## 3. Reglas objetivo (aún no implementadas)
- Revisión de código por una segunda persona y rama `main` protegida (objetivo, aún no implementado).
- Escaneos de seguridad bloqueantes ante hallazgos altos (objetivo, aún no implementado).
- Aprobación registrada del despliegue en producción y entorno de preproducción (objetivo, aún no implementado).
- Cambios de emergencia: se permiten con aprobación posterior del responsable en 24 h y registro del motivo.

## 4. Clasificación
Estándar (funciones, correcciones), mayor (esquema de datos, autenticación, aislamiento, cifrado, cambios de modelo o proveedor de IA; requieren evaluación de riesgo, G-01) y de emergencia.

## 5. Evidencia
Historial git y tags, ejecuciones de CI, registro de despliegues (`server ctl evidence-export` incluirá el registro de cambios por tags; en construcción en esta rama).
