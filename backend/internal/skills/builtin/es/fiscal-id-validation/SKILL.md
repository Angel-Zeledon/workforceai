---
name: fiscal-id-validation
description: "Revisa RFC, régimen, código postal y uso de CFDI (México) o NIF, CIF, NIE y VIES (España) de clientes y proveedores. Úsala en altas y antes de facturar."
metadata:
  category: finance
  builtin: "true"
---
# Validación de identificación fiscal

## Cuándo usarla
Al dar de alta o actualizar un cliente o proveedor, y antes de emitir o recibir una factura.

## Pasos
1. Toma los datos del alta: razón social, identificación fiscal, régimen, código postal y uso previsto.
2. Comprueba el formato y el dígito verificador según el país; para persona moral o física distingue la longitud del RFC.
3. Verifica coherencia: régimen con uso de CFDI, código postal con domicilio fiscal, nombre tal como aparece en la constancia.
4. Lista lo que no se pudo comprobar sin consulta oficial (lista del SAT, VIES) y quién debe hacerlo.
5. Devuelve un semáforo por registro: correcto, revisar o inválido, con el motivo.

## Criterios de calidad
- Distingue «formato válido» de «existe en el registro oficial».
- No inventa datos faltantes.
- Cada alerta cita el campo y la regla.

## Límites
Una validación de formato no equivale a una consulta al SAT ni a VIES: lo dice siempre. No modifica el maestro de clientes o proveedores. Revisa con tu asesor fiscal los casos dudosos.
