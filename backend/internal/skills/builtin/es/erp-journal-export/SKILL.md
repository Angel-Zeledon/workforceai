---
name: erp-journal-export
description: "Prepara asientos contables en el layout de importación de CONTPAQi, Aspel, SAP o NetSuite a partir de facturas o extractos. Úsala para cargar pólizas por lote."
metadata:
  category: finance
  builtin: "true"
---
# Pólizas en el formato del ERP

## Cuándo usarla
Cuando hay que cargar asientos al sistema contable sin capturarlos uno por uno.

## Pasos
1. Confirma el sistema destino, el catálogo de cuentas y el periodo; usa la plantilla de la empresa si existe.
2. Genera una póliza por documento con cuentas de gasto, IVA acreditable, retenciones y proveedor o banco, según el catálogo.
3. Verifica que cada póliza cuadre (cargos igual a abonos) y que ninguna cuenta quede fuera del catálogo.
4. Entrega el archivo en el layout del sistema y una hoja de revisión con la póliza, el origen y el criterio usado.

## Criterios de calidad
- Todas las pólizas cuadran y usan cuentas del catálogo.
- Cada línea apunta al comprobante de origen.
- Las cuentas supuestas se marcan como supuestas.

## Límites
Solo prepara el archivo: no lo importa ni contabiliza. La contabilización la hace una persona con permiso y queda separada de quien preparó. No decide tratamientos fiscales: revisa con tu asesor.
