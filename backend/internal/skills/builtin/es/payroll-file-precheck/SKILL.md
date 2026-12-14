---
name: payroll-file-precheck
description: "Revisa el archivo de nómina antes de pagar: CLABE, RFC, CURP, NSS, IBAN, variaciones y cuadre. Solo para quien responde por la nómina."
metadata:
  category: hr
  builtin: "true"
---
# Revisión previa del archivo de nómina

## Cuándo usarla
Antes de cada corte de nómina, por la persona responsable.

## Pasos
1. Valida formato y dígito verificador de CLABE o IBAN, RFC, CURP y NSS de cada fila.
2. Compara con la quincena o mes anterior: altas, bajas, variaciones de más de un porcentaje definido y pagos duplicados.
3. Verifica que la suma de percepciones menos deducciones cuadre con el neto y con el total del archivo.
4. Entrega la lista de errores y variaciones con la fila y el motivo, enmascarando los identificadores en pantalla.

## Criterios de calidad
- Los identificadores se muestran enmascarados.
- Cada hallazgo cita la fila y la regla.

## Límites
No calcula la nómina ni la paga y no modifica el archivo. Solo la persona responsable ve este resultado. Los cálculos legales se revisan con tu asesor.
