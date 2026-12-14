---
name: spend-commitment-control
description: "Controla el compromiso de gasto contra el presupuesto de cada centro de costo y evalúa a los proveedores cada mes. Úsala al cierre de mes."
metadata:
  category: procurement
  builtin: "true"
---
# Gasto contra presupuesto por centro de costo

## Cuándo usarla
Para ver cuánto está comprometido y gastado frente al presupuesto.

## Pasos
1. Toma el presupuesto del centro de costo y las órdenes abiertas y facturas del periodo.
2. Calcula presupuesto, comprometido, ejercido y disponible.
3. Marca los centros que pasarían su tope con las órdenes en curso y qué política aplica (avisar, pedir aprobación del excedente o detener).
4. Resume el desempeño de proveedores: entregas a tiempo, calidad y precio contra contrato.

## Criterios de calidad
- Las sumas cuadran con las órdenes y facturas citadas.
- Respeta la regla de tope elegida por la empresa.

## Límites
No libera excedentes ni cancela órdenes: lo hace quien aprueba el excedente.
