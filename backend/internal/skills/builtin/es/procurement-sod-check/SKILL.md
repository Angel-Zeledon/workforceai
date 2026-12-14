---
name: procurement-sod-check
description: "Comprueba que solicitar, aprobar, recibir, registrar y pagar no recaigan en la misma persona. Úsala al revisar un proceso o una cuenta."
metadata:
  category: procurement
  builtin: "true"
---
# Segregación de funciones de compra a pago

## Cuándo usarla
Al revisar una compra, un periodo o los accesos de una persona.

## Pasos
1. Toma las personas que intervinieron en cada paso de cada compra.
2. Detecta una misma persona en dos pasos incompatibles o una persona con dos cuentas.
3. Lista los conflictos con el monto involucrado.
4. Propón la corrección: otro aprobador, otro receptor o un control compensatorio.

## Criterios de calidad
- Cada conflicto cita compra, paso y personas.
- Un control compensatorio nunca sustituye la separación sin aprobación de cumplimiento.

## Límites
No cambia permisos ni bloquea pagos: informa a la persona responsable.
