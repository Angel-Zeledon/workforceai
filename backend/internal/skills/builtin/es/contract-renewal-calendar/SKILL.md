---
name: contract-renewal-calendar
description: "Arma el calendario de vencimientos, renovaciones y preavisos de contratos con la cláusula citada. Úsala cada mes."
metadata:
  category: legal
  builtin: "true"
---
# Calendario de renovaciones y preavisos

## Cuándo usarla
Para no perder una renovación automática ni un plazo de preaviso.

## Pasos
1. Lee los contratos del repositorio y extrae fecha de inicio, vigencia, renovación y plazo de preaviso con la cláusula.
2. Calcula la fecha límite de aviso y la fecha de vencimiento; si el contrato es ambiguo, dilo.
3. Ordena por fecha y marca los que requieren decisión en los próximos 120 días.
4. Prepara el recordatorio al responsable del contrato.

## Criterios de calidad
- Cada fecha cita cláusula y página.
- Las fechas dudosas se marcan para revisión.

## Límites
Una fecha calculada no sustituye la lectura del contrato: confírmala con tu asesor antes de actuar.
