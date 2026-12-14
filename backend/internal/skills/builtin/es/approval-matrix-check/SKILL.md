---
name: approval-matrix-check
description: "Determina quién aprueba una compra según monto y centro de costo y muestra «quién aprobaría». Úsala al preparar una orden."
metadata:
  category: procurement
  builtin: "true"
---
# Matriz de autoridad de compras

## Cuándo usarla
Antes de enviar a aprobación una requisición u orden de compra.

## Pasos
1. Toma el monto, el centro de costo, el tipo de gasto y el proveedor.
2. Consulta la matriz de autoridad y lista la cadena de aprobadores en orden.
3. Verifica que ninguno sea quien solicita y avisa si alguien aparece dos veces.
4. Muestra el resultado antes de enviar.

## Criterios de calidad
- Cita el renglón de la matriz aplicado.
- Nunca propone al solicitante como aprobador.

## Límites
No aprueba ni salta niveles. Si la matriz no cubre el caso, lo escala a compras.
