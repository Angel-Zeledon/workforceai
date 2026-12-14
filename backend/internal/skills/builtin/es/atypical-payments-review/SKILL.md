---
name: atypical-payments-review
description: "Detecta pagos repetidos, fuera de horario, a cuentas nuevas o de importe redondo. Úsala sobre extractos y propuestas de pago."
metadata:
  category: finance
  builtin: "true"
---
# Revisión de movimientos atípicos

## Cuándo usarla
Al revisar movimientos del banco o una propuesta de pagos antes de liberarla.

## Pasos
1. Toma los movimientos del periodo y el historial de beneficiarios de los últimos meses.
2. Marca pagos repetidos al mismo beneficiario e importe, pagos a una cuenta que aparece por primera vez, importes redondos inusuales y movimientos fuera del horario habitual.
3. Marca pagos cercanos al límite de aprobación y pagos fraccionados que juntos lo superan.
4. Ordena los hallazgos por importe y explica en una frase por qué cada uno llamó la atención.

## Criterios de calidad
- Son señales, no acusaciones: la redacción lo deja claro.
- Cada hallazgo cita fecha, importe y beneficiario.
- Se indica cuántos movimientos se revisaron.

## Límites
No bloquea ni revierte pagos. Entrega la lista a la persona responsable, que decide qué verificar.
