# AI Workforce OS on-premise

AI Workforce OS se instala en la infraestructura de la empresa (centro de datos, nube privada, incluso sin Internet) y se compra
con **licencia**, no con suscripción. Nada del producto depende de servidores del proveedor: no hay verificación de licencia «por
Internet», ni telemetría, ni fuentes ni recursos externos. El modelo de IA lo elige cada empresa (propio o de un proveedor
externo con sus claves).

| Guía | Para quién |
|---|---|
| [requisitos.md](requisitos.md) | Arquitectura de TI: tamaños S/M/L y GPUs para modelos propios |
| [instalacion.md](instalacion.md) | Instalar con Helm (Kubernetes) o Docker Compose (un servidor) |
| [sin-conexion.md](sin-conexion.md) | Instalación aislada (air-gapped), paquete firmado, aprobación de actualizaciones |
| [modelos.md](modelos.md) | vLLM, Ollama, LM Studio, TGI, Azure OpenAI y proveedores externos con sus claves |
| [licencia.md](licencia.md) | Cómo funciona la licencia, qué pasa al vencer, emisión (proveedor) |
| [respaldo.md](respaldo.md) | Respaldo, restauración, PITR, simulacro de desastre |
| [actualizacion.md](actualizacion.md) | Actualizar, migraciones y plan de vuelta atrás |
| [seguridad.md](seguridad.md) | Endurecimiento (estilo CIS), SSO/SCIM, observabilidad, paquete de soporte |
| [exportar-importar.md](exportar-importar.md) | Mover una organización entre la demo alojada y la instalación propia |

Herramientas del propio servidor (`server ctl …`): `doctor`, `support-bundle`, `license-show`, `license-verify`,
`license-fingerprint`; del proveedor: `license-keygen`, `license-issue`.
