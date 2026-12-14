---
name: cash-position-daily
description: "Calcula la posición de caja del día a partir de los extractos, con saldo verificado por cuenta y moneda. Úsala cada mañana."
metadata:
  category: finance
  builtin: "true"
---
# Posición de caja diaria

## Cuándo usarla
Cada día hábil, para saber cuánto efectivo hay por cuenta y moneda antes de decidir pagos.

## Pasos
1. Toma los extractos del día anterior de cada cuenta, en el formato que lleguen.
2. Verifica que el saldo final cuadre con los movimientos y anota las cuentas sin extracto.
3. Suma por moneda y por entidad, separando saldos disponibles, retenidos y en tránsito si el extracto los distingue.
4. Añade los pagos y cobros ya programados de hoy y muestra la posición proyectada del día.

## Criterios de calidad
- Las cuentas sin extracto aparecen como «sin dato», nunca como cero.
- Cada cifra cita su extracto.
- Las monedas no se mezclan sin tipo de cambio indicado.

## Límites
Informa la posición; no mueve dinero ni sugiere inversiones. Los saldos son los del banco, no una estimación.
