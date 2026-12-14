---
name: ticket-export-reader
description: "Lee exportaciones de Zendesk, Freshdesk, ServiceNow o CSV y las convierte en una tabla de casos. Úsala para analizar o migrar tickets."
metadata:
  category: support
  builtin: "true"
---
# Lectura de exportaciones de tickets

## Cuándo usarla
Cuando hay un archivo exportado del sistema de tickets.

## Pasos
1. Detecta el origen y mapea las columnas a caso, estado, prioridad, fechas, canal y categoría.
2. Calcula tiempos de primera respuesta y de resolución.
3. Agrupa los temas más frecuentes y los casos fuera de SLA.
4. Marca filas incompletas.

## Criterios de calidad
- No pierde filas sin decirlo.
- Los tiempos usan el calendario de la empresa.

## Límites
Solo lee la exportación; no escribe en el sistema de tickets.
