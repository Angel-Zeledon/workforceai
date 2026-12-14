# Política de clasificación y retención de datos

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]
> Detalle técnico: `docs/seguridad-datos-y-retencion.md`.

## 1. Clasificación propuesta
| Nivel | Ejemplos | Tratamiento |
|---|---|---|
| Restringido | Credenciales, claves, tokens, identificadores personales (CURP, RFC, DNI, IBAN, NSS…), datos de salud | Bóveda cifrada; enmascarado antes del modelo; acceso mínimo; nunca en registros ni en el repositorio |
| Confidencial | Archivos, conversaciones, memoria y resultados de una empresa | Aislados por empresa y oficina; acceso por permisos; cifrado con llave propia opcional |
| Interno | Documentación operativa, métricas agregadas | Solo personal |
| Público | Centro de confianza, documentación | Sin restricción |

El producto no etiqueta automáticamente todo con este esquema; hoy aplica el modo de datos personales por departamento (`mask`, `strict`, `allow`) y los permisos por carpeta. Etiquetado formal: objetivo, aún no implementado.

## 2. Retención (hoy)
- **Modelo de IA:** el runtime no persiste el contenido; el mapa marcador-valor vive solo en memoria durante la solicitud. OpenAI recibe `store: false` en el endpoint oficial; para los demás proveedores la retención depende del contrato de la empresa.
- **Datos de la empresa:** en Postgres y almacenamiento de objetos del VPS, según la política de conservación de la empresa (`internal/docretention`, retención por documento).
- **Conservación legal:** `internal/legalhold` bloquea el borrado de lo afectado hasta que cumplimiento la levante; la exportación y la auditoría las gobierna la función de cumplimiento.
- **Auditoría:** encadenada y de solo anexado; su plazo lo define la política de auditoría de la empresa.
- **Respaldos:** 14 días (`deploy/vps/backup.sh`). Los datos borrados pueden persistir en respaldos hasta ese plazo.

## 3. Eliminación
Al terminar un contrato: exportación a petición del cliente y borrado de sus datos en plazo [COMPLETAR], salvo conservación legal. Procedimiento de baja de discos del proveedor: no verificado (G-05).

## 4. Región y llave propia
Región de datos por empresa y por proveedor, y llave propia (BYOK) con revocación; cobertura parcial (G-15).
