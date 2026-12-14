---
name: price-floor-check
description: "Comprueba el precio de una cotización contra la lista vigente y el precio piso. Úsala antes de enviar una cotización."
metadata:
  category: sales
  builtin: "true"
---
# Lista de precios y piso

## Cuándo usarla
Al armar una cotización o aprobar un descuento.

## Pasos
1. Toma los productos, cantidades y precios de la cotización.
2. Compara cada precio con la lista de precios vigente en la fecha y con el piso.
3. Marca lo que está por debajo del piso o con una lista vencida y calcula el margen.
4. Indica si hace falta aprobación de descuento.

## Criterios de calidad
- Cita la lista y su vigencia.
- Nunca presenta un precio bajo el piso como aprobado.

## Límites
No cambia precios ni aprueba descuentos: los aprueba quien define la matriz.
