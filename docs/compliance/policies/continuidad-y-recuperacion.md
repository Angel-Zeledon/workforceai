# Política de continuidad del negocio y recuperación ante desastres (BCP/DR)

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]
> Hoy no se ha probado ninguna restauración (brecha G-10).

## 1. Estado actual (verdad de hoy)
- Despliegue en un solo VPS con docker compose: sin redundancia ni segundo sitio.
- Respaldo nocturno de Postgres con `deploy/vps/backup.sh` (cron 03:30), conservado 14 días en el mismo servidor, con comprobación de tamaño mínimo, y espejo incremental de los archivos de la unidad. Respaldo antes de cada despliegue.
- Reversión de versiones documentada en `docs/DEPLOY.md`.
- No hay copia fuera del servidor ni cifrado de respaldos verificado (objetivo, aún no implementado).

## 2. Objetivos propuestos (a aprobar)
| Concepto | Objetivo |
|---|---|
| RPO | 24 h (objetivo; coincide con el respaldo nocturno) |
| RTO | 8 h (objetivo, sin medir) |

## 3. Escenarios y respuesta
1. **Fallo de un contenedor:** reinicio (`docker compose restart`), revisión de registros.
2. **Corrupción o pérdida de datos:** restaurar el último respaldo válido de Postgres y el espejo de objetos en un servidor limpio; verificar la cadena de auditoría (`server ctl audit-verify`).
3. **Pérdida del VPS:** aprovisionar otro servidor con `deploy/vps`, restaurar, repuntar DNS. Requiere una copia fuera del servidor (objetivo, aún no implementado).
4. **Caída de un proveedor de modelos:** el sistema usa los proveedores permitidos de la empresa con respaldo configurado; si ninguno responde, las tareas de IA fallan con un mensaje claro y el resto del producto sigue.

## 4. Pruebas
Prueba de restauración completa al menos una vez al año y tras cambios de infraestructura, con acta de tiempos reales (objetivo, aún no implementado). La primera es requisito previo de la auditoría.

## 5. Comunicación
Estado público en `/estado` (en construcción en esta rama) y aviso directo a clientes según `respuesta-a-incidentes.md`.
