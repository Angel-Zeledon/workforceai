# Política y plan de respuesta a incidentes

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]
> Este plan **no se ha probado** con un ejercicio (brecha G-02).

## 1. Qué es un incidente
Cualquier evento que comprometa o pueda comprometer la confidencialidad, integridad o disponibilidad: acceso no autorizado, fuga de datos, caída del servicio, comportamiento anómalo de un agente, vulnerabilidad explotada, pérdida de credenciales.

## 2. Herramientas de contención que existen hoy
- Interruptor de emergencia por empresa: `server ctl freeze|lockdown|release` (actúa directamente en la base de datos y se registra).
- Parada por departamento (interruptor de oficina) y detección de anomalías de agentes.
- Revocación de sesiones, tokens SCIM y conexiones; rotación de secretos (`docs/DEPLOY.md`).
- Revocación de la llave propia (BYOK): los datos cifrados quedan ilegibles y la plataforma falla cerrada.
- Verificación de integridad de la auditoría: `server ctl audit-verify`.

## 3. Severidades
Las mismas P1–P4 de `sla.md`.

## 4. Fases
1. **Detección y reporte:** por monitoreo, por un cliente o por el canal de divulgación (`/.well-known/security.txt`; contacto [COMPLETAR]). Todo el personal reporta de inmediato al responsable de incidentes [COMPLETAR].
2. **Clasificación:** el responsable asigna severidad y abre el registro (qué, cuándo, quién, sistemas, datos).
3. **Contención:** con las herramientas de la sección 2; preservar evidencia (exportar la auditoría antes de cambiar nada).
4. **Erradicación y recuperación:** corregir la causa; restaurar desde respaldo si hace falta (`continuidad-y-recuperacion.md`).
5. **Comunicación:** a los clientes afectados sin demora injustificada; a la autoridad de protección de datos en 72 h si hay brecha de datos personales (RGPD) [COMPLETAR plantilla y quién firma]. Los incidentes con impacto se publican en `/estado` (en construcción en esta rama).
6. **Revisión posterior:** informe en 5 días laborales con causa raíz y acciones, con seguimiento (G-12).

## 5. Objetivos, aún no implementados
Guardia 24x7, ejercicio de simulación anual, plantillas de notificación aprobadas por asesoría legal, contacto con autoridades.
