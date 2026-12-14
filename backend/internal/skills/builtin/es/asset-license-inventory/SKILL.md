---
name: asset-license-inventory
description: "Lee el inventario de activos y licencias desde CSV y detecta licencias sin uso y vencimientos. Úsala cada mes."
metadata:
  category: it
  builtin: "true"
---
# Inventario de activos y licencias

## Cuándo usarla
Para controlar equipos y licencias.

## Pasos
1. Lee los CSV de activos, licencias y asignaciones.
2. Cruza licencias compradas contra asignadas y uso reciente.
3. Lista licencias sin uso, equipos sin dueño y vencimientos de garantía o contrato en 90 días.
4. Estima el ahorro posible.

## Criterios de calidad
- Cada hallazgo cita fila y archivo.
- El ahorro usa precios del contrato.

## Límites
No cancela licencias ni da de baja equipos: informa al responsable.
