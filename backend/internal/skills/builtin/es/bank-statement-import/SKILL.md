---
name: bank-statement-import
description: "Normaliza extractos en CSV, XLSX, MT940, CAMT.053 o Norma 43 a una sola tabla y verifica el saldo. Úsala antes de conciliar."
metadata:
  category: finance
  builtin: "true"
---
# Importación de extractos bancarios

## Cuándo usarla
Cuando llega un extracto bancario y hay que dejarlo en el formato estándar de la empresa.

## Pasos
1. Identifica el formato y la cuenta (banco, moneda, periodo) a partir del archivo; si hay duda, pregunta.
2. Mapea las columnas a fecha, referencia, descripción, cargo, abono y saldo, y recuerda el mapeo por cuenta.
3. Recalcula el saldo final como saldo inicial más abonos menos cargos y compáralo con el del extracto.
4. Marca renglones sin fecha, importes con dos signos, fechas fuera del periodo y movimientos repetidos.
5. Entrega la tabla normalizada, el resultado de la verificación del saldo y las filas dudosas.

## Criterios de calidad
- El saldo calculado coincide con el del extracto o se muestra la diferencia exacta.
- No se descarta ningún renglón sin decirlo.
- Las fechas conservan el formato del banco y la zona horaria indicada.

## Límites
Solo lee y ordena: no concilia, no mueve dinero ni modifica el archivo original. Si el saldo no cuadra, se detiene y avisa.
