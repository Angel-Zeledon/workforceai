---
name: framework-contract-tracking
description: "Sigue el consumo, los precios y los vencimientos de contratos marco y detecta compras fuera de contrato. Úsala cada mes."
metadata:
  category: procurement
  builtin: "true"
---
# Contratos marco y compras fuera de contrato

## Cuándo usarla
Para saber cuánto se ha consumido de cada contrato marco y qué se compra sin él.

## Pasos
1. Lee los contratos marco: proveedor, precios, monto máximo y vigencia.
2. Cruza las órdenes de compra del periodo y calcula el consumo y el saldo.
3. Detecta precios distintos al contrato, compras al mismo proveedor sin contrato y contratos por vencer.
4. Entrega la tabla y las acciones para el comprador.

## Criterios de calidad
- Cada diferencia cita contrato y orden.
- Los vencimientos usan la fecha del contrato.

## Límites
No renegocia ni cancela contratos: informa al responsable de compras.
