# Mover una organización entre la demo alojada y su instalación

**Estado: pendiente de construir (brecha conocida).** Hoy existe la **exportación completa de una organización**
(`internal/tenantdata`, la misma de la exportación RGPD: manifiesto, tablas y archivos). **No existe todavía la importación** en otra
instalación (reasignar claves foráneas, idempotencia, firma del paquete, rechazo entre versiones sin migración).

Camino manual mientras tanto: empiece en la instalación propia con datos nuevos (la demo es para probar); si necesita traer datos,
pídalo al proveedor como servicio profesional (migración asistida con `pg_dump` filtrado por organización + copia de objetos).

Diseño previsto de la importación: paquete firmado con el manifiesto de `tenantdata` + objetos; verificación de firma y de versión
del esquema (rechazo si el origen es de una versión sin migración posible); importación en una transacción con identificadores
estables para que reintentar sea idempotente; informe de lo importado.
