# Política de seguridad de la información

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]
> Convención: lo que dice «hoy» existe; lo marcado «objetivo, aún no implementado» no existe todavía. Esta política no declara ninguna certificación.

## 1. Propósito y alcance
Proteger la confidencialidad, integridad y disponibilidad de los datos de las empresas clientes de mymlflow Office y de los sistemas que los tratan. Aplica a todo el personal, contratistas y sistemas que operan el producto (aplicación, API, runtime de agentes, base de datos, respaldos, código y cuentas del operador).

## 2. Principios
1. **Controles deterministas en el servidor.** Un modelo de lenguaje puede ser engañado por texto no confiable; por eso el daño se limita con permisos, aprobaciones y topes en el backend, no con instrucciones en el prompt.
2. **Aislamiento por empresa y por oficina.** Hoy: seguridad a nivel de fila en Postgres con rol sin privilegios de omisión.
3. **Mínimo privilegio.** Roles y funciones separadas; las acciones sensibles piden aprobación humana.
4. **Todo queda registrado.** Hoy: auditoría con hash encadenado y verificable (`server ctl audit-verify`).
5. **Fallar cerrado.** Hoy: sin clave de cifrado la bóveda no guarda secretos; una llave revocada hace ilegibles los datos.
6. **Honestidad.** No se afirman certificaciones ni controles que no existan.

## 3. Roles
- **Dueño:** aprueba políticas y el riesgo residual.
- **Responsable de seguridad:** [COMPLETAR] (objetivo, aún no designado).
- **Responsable de privacidad:** [COMPLETAR] (objetivo, aún no designado).
- **Todo el personal:** cumple las políticas asociadas y reporta eventos.

## 4. Requisitos
- Gestión de riesgos: evaluación y registro de riesgos al menos una vez al año (objetivo, aún no implementado).
- Acceso: ver `control-de-acceso.md`. Cambios: `gestion-de-cambios.md`. Incidentes: `respuesta-a-incidentes.md`. Continuidad: `continuidad-y-recuperacion.md`. Proveedores: `gestion-de-proveedores.md`. Datos: `clasificacion-y-retencion-de-datos.md`. Uso aceptable: `uso-aceptable.md`. IA: `gobierno-de-ia.md`.
- Cifrado: TLS en tránsito (hoy, automático con Caddy); secretos cifrados con AES-256-GCM en la bóveda; llave propia de la empresa (BYOK) disponible para archivos de la unidad y claves del almacén.
- Vulnerabilidades: análisis de dependencias en CI (hoy, no bloqueante); prueba de penetración independiente anual (objetivo, aún no implementado).
- Formación: formación anual de seguridad y uso de IA para el personal (objetivo, aún no implementado).

## 5. Cumplimiento y excepciones
Las excepciones se piden por escrito al dueño, con motivo, riesgo y fecha de caducidad. El incumplimiento puede dar lugar a medidas según el contrato laboral [COMPLETAR].

## 6. Revisión
Anual y tras cualquier incidente grave o cambio significativo.
