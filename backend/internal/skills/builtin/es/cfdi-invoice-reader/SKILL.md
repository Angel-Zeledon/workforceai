---
name: cfdi-invoice-reader
description: "Convierte CFDI 4.0 (ingreso, pago 2.0, nómina 1.2) o Facturae a una tabla con marcas de revisión. Úsala al recibir lotes de facturas XML."
metadata:
  category: finance
  builtin: "true"
---
# Lectura de CFDI a tabla

## Cuándo usarla
Para pasar facturas electrónicas a una tabla que contabilidad pueda revisar y conciliar, sin teclear.

## Pasos
1. Lee cada XML con la herramienta de hojas y extrae UUID, fecha, emisor y receptor (RFC), uso de CFDI, método y forma de pago, moneda, subtotal, impuestos y total.
2. Para un complemento de pago, lista cada documento relacionado con su saldo anterior, importe pagado y saldo insoluto.
3. Verifica que subtotal más impuestos menos retenciones cuadre con el total y marca las diferencias.
4. Marca duplicados por UUID, fechas fuera del periodo, RFC con formato inválido y monedas distintas a la del periodo.
5. Entrega la tabla con una columna «revisar» y el motivo, y la lista de archivos que no pudo leer.

## Criterios de calidad
- Cada fila conserva el nombre del archivo de origen.
- Las sumas cuadran al centavo o la fila queda marcada.
- No se corrige ningún dato del comprobante: solo se señala.

## Límites
No consulta al SAT ni valida el sello: indica que la vigencia debe comprobarse en el portal. No registra pólizas ni paga. Fiscalmente, revisa con tu asesor.
