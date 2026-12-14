# Política de gestión de proveedores y subprocesadores

> **BORRADOR — pendiente de aprobación del dueño.** Responsable: [COMPLETAR] · Versión: 0.1 · Aprobada el: [COMPLETAR] · Próxima revisión: [COMPLETAR]

## 1. Inventario actual
La lista pública está en el centro de confianza (`mymlflow.com/docs/office/trust/subprocessors` (repo mlflow, `apps/site`)) y se obtiene del código y la configuración: proveedor del VPS (nombre por publicar, [COMPLETAR]), proveedores de modelos (Google Gemini, DeepSeek, Anthropic, OpenAI, Kimi), SMTP, notificaciones push del navegador, búsqueda web y almacenamiento S3 (todos opcionales y activos solo si el operador los configura), y GitHub/GHCR sin datos de clientes. La ubicación de procesamiento de cada proveedor no está verificada: [COMPLETAR].

## 2. Reglas
1. **Alta de un proveedor:** el responsable registra qué datos recibe, su finalidad, país, y comprueba su seguridad (informe SOC 2 o ISO 27001, política de retención). Se firma un acuerdo de tratamiento de datos (DPA) cuando recibe datos personales (objetivo, aún no implementado como proceso).
2. **Modelos de IA:** el operador fija un techo (`ALLOWED_PROVIDERS`) y cada empresa puede restringir más; un proveedor excluido ni siquiera se usa como respaldo. Retención cero y región por proveedor se pueden exigir por empresa (`internal/dataguard`); sin la atestación el proveedor se bloquea.
3. **Datos mínimos:** los identificadores personales se enmascaran antes de salir hacia el modelo (modo por departamento).
4. **Revisión anual** de cada proveedor crítico: informes de seguridad, incidentes, cambios de condiciones (objetivo, aún no implementado).
5. **Baja:** retirar credenciales, solicitar la eliminación de datos y actualizar la lista pública.
6. **Cambios:** un subprocesador nuevo se publica en la lista antes de usarse con datos de clientes; plazo de aviso a los clientes: [COMPLETAR].

## 3. Proveedores críticos y qué falta
Hosting del VPS (informe de seguridad física y de disponibilidad no recopilado) y proveedores de modelos (DPA y retención contratada por cada empresa o por el operador). Ver G-05.
