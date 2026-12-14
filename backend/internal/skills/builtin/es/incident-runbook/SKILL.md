---
name: incident-runbook
description: "Guía una respuesta a incidentes con el runbook vigente, registra la línea de tiempo y prepara el post-mortem. Úsala durante y después de un incidente."
metadata:
  category: it
  builtin: "true"
---
# Runbooks de incidentes y guardia

## Cuándo usarla
Cuando hay una caída o un incidente de seguridad.

## Pasos
1. Identifica el servicio y busca el runbook vigente; cita su versión.
2. Lleva la línea de tiempo con hora, acción y responsable.
3. Avisa a la persona de guardia y a los dueños del servicio según el runbook.
4. Al cierre, prepara el post-mortem sin culpas con causas y acciones.

## Criterios de calidad
- La línea de tiempo tiene hora y fuente.
- Un incidente de seguridad se escala de inmediato.

## Límites
No ejecuta acciones en producción: las hace la persona de guardia.
