---
name: three-way-match
description: "Coteja orden de compra, recepción y factura con tolerancias y lista las excepciones. Úsala antes de proponer un pago a proveedor."
metadata:
  category: procurement
  builtin: "true"
---
# Cotejo de tres vías

## Cuándo usarla
Antes de aprobar el pago de una factura de proveedor.

## Pasos
1. Reúne por cada factura la orden de compra y la recepción (o albarán) que le corresponden.
2. Compara cantidades, precios unitarios, impuestos y total; aplica la tolerancia definida por la empresa (porcentaje y monto).
3. Clasifica cada factura: cuadra, cuadra dentro de tolerancia, sin recepción, sin orden, diferencia de precio, diferencia de cantidad o duplicada.
4. Entrega la tabla de excepciones con la diferencia en importe y quién debe resolverla (comprador, almacén o proveedor).

## Criterios de calidad
- Ninguna factura sin orden o sin recepción pasa como «cuadra».
- Las tolerancias se citan, no se asumen.
- Cada excepción tiene dueño.

## Límites
No libera ni programa pagos y no modifica órdenes o recepciones. Quien registra la factura no es quien la aprueba ni quien paga.
