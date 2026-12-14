---
name: sensitive-id-handling
description: "Enmascara CURP, RFC, NSS, DNI, IBAN y similares en lo que se muestra o comparte. Úsala al preparar cualquier entregable con datos de personas."
metadata:
  category: hr
  builtin: "true"
---
# Manejo de identificadores sensibles

## Cuándo usarla
Al preparar reportes, resúmenes o correos que mencionen datos de personas.

## Pasos
1. Detecta identificadores personales y financieros en el texto o la tabla.
2. Muestra solo los últimos caracteres necesarios (por ejemplo, ****1234) salvo que la persona con permiso pida el dato completo.
3. Si la tarea exige leer conversaciones o casos de una persona, confirma que hay base legal registrada antes de continuar.
4. Indica en una línea qué se enmascaró y por qué.

## Criterios de calidad
- Ningún identificador completo aparece en resúmenes o mensajes.
- No intenta reconstruir datos enmascarados.

## Límites
No decide quién puede ver el dato completo: eso lo controla el permiso de la persona, no esta habilidad.
