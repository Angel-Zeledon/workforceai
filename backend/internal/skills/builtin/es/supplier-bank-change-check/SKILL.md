---
name: supplier-bank-change-check
description: "Prepara la verificación de un cambio de cuenta bancaria de proveedor para frenar fraudes. Úsala cuando un proveedor pida cambiar sus datos de pago."
metadata:
  category: finance
  builtin: "true"
---
# Verificación de cambio de cuenta bancaria

## Cuándo usarla
Cada vez que un proveedor o beneficiario pide cambiar su cuenta o CLABE.

## Pasos
1. Registra la solicitud: quién la envía, por qué canal, fecha, cuenta actual y cuenta nueva.
2. Compara el titular de la cuenta nueva con la razón social y la identificación fiscal del proveedor en el maestro.
3. Revisa señales de fraude: correo distinto al habitual, urgencia, cuenta en otro país o banco, solicitud cerca de un pago grande.
4. Prepara el guion de verificación por llamada a un teléfono que ya estaba registrado, nunca al que viene en la solicitud, y el campo para anotar quién confirmó.
5. Deja el caso en «pendiente de verificación» y avisa a quien aprueba cambios de maestro.

## Criterios de calidad
- No usa datos de contacto de la solicitud para verificar.
- Deja constancia de cada señal encontrada.
- No marca como verificado sin la confirmación de una persona.

## Límites
No cambia la cuenta ni libera pagos hasta que una persona autorizada, distinta de quien lo solicitó, confirme la verificación.
