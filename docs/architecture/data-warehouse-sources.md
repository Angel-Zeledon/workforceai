# Almacenes de datos en la nube (solo lectura): Snowflake, BigQuery y Databricks SQL

Continúa `database-sources.md` (PostgreSQL). Tres proveedores nuevos del registro de conexiones, `snowflake`, `bigquery` y
`databricks`, con el mismo contrato para los agentes: `db.schema` (qué tablas y columnas puede leer la credencial) y
`db.query` (una sola consulta de lectura). Código en `backend/internal/connections/warehouse`; manifiestos en
`backend/internal/connections/providers/{snowflake,bigquery,databricks}.json`; son genéricos (no los apaga
`VENDOR_INTEGRATIONS`), como `database`.

## ESTADO DE LA PRUEBA (leer antes de vender o desplegar)

**Probado solo contra simulaciones.** Las pruebas (`warehouse/*_test.go`) levantan servidores `httptest` que imitan las tres
API HTTP: demuestran lo que enviamos, cómo leemos las respuestas, los topes y los códigos de error. **No se ha probado contra
ninguna cuenta real** de Snowflake, BigQuery ni Databricks, y el código no se ha compilado en la máquina donde se escribió
(sin Go local). Antes de ofrecerlo a un cliente: compilar (`go vet ./... && go test ./...`) y probar una vez contra una cuenta de
prueba de cada almacén, comprobando en especial la forma real de las respuestas (Snowflake con resultados de varias
particiones, BigQuery con registros anidados, Databricks con `EXTERNAL_LINKS` que no usamos).

## Cómo se conecta cada uno (API HTTP con `net/http`, sin SDK)

| Almacén | API | Petición |
|---|---|---|
| Snowflake | SQL API v2 | `POST https://<cuenta>.snowflakecomputing.com/api/v2/statements` (si tarda: `GET .../statements/{handle}`; si se pasa del tiempo: `POST .../cancel`) |
| BigQuery | `jobs.query` REST | `POST https://bigquery.googleapis.com/bigquery/v2/projects/{proyecto}/queries` |
| Databricks | SQL Statement Execution API | `POST https://<servidor>/api/2.0/sql/statements/` con `wait_timeout` y `on_wait_timeout: CANCEL` |

Las direcciones nunca las escribe nadie: Snowflake se arma con la cuenta validada (`<cuenta>.snowflakecomputing.com`),
Databricks exige un dominio de Databricks (`.databricks.com`, `.azuredatabricks.net`, …) y BigQuery es fijo. Sin redirecciones.
Nada llama a servidores nuestros: todo va de la instalación del cliente al almacén del cliente.

## Credenciales

Un único secreto por conexión: un JSON (tipo de conexión `api_key`) que **ya no se pega a mano**: el formulario de cada
almacén (`frontend/src/components/connections/WarehouseForm.tsx`, conversión en `frontend/src/lib/connections/whSource.ts`)
pide campos guiados y arma el JSON al enviar. Se sella en la bóveda con el cifrado de sobre existente (igual que la
contraseña de PostgreSQL), se presta al proveedor solo durante una llamada y se registra como sospechoso para que ninguna
salida lo contenga. Nunca se muestra ni un fragmento. El token, la clave privada y el archivo de la cuenta de servicio viven en
campos sin estado (no pasan por React) y se leen una vez al enviar. Si el JSON está incompleto, `Probar` responde
`wh_not_configured`.

- **Snowflake**: `{"account","token_type":"keypair|oauth|pat","user","private_key","token","warehouse","role","database","schema"}`.
  Con `keypair` firmamos un JWT RS256 de una hora (emisor `CUENTA.USUARIO.SHA256:<huella de la clave pública>`) y lo enviamos
  como `KEYPAIR_JWT`; la clave privada debe ir sin contraseña y no sale de la bóveda.
- **BigQuery**: `{"project_id","dataset","location","max_bytes_billed","service_account":{"client_email","private_key"}}` o, para
  actuar como una persona, `{"project_id","access_token"}`. `dataset` (opcional) es el conjunto por defecto: el explorador
  empieza ahí y las tablas sin calificar se resuelven en él. El formulario solo conserva el correo y la clave del archivo.
- **Databricks**: `{"host","warehouse_id","token","catalog","schema"}`. El formulario pide la *ruta HTTP* del SQL warehouse
  (`/sql/1.0/warehouses/<id>`) y extrae el `warehouse_id`.

Los patrones `secret_regex` de los tres manifiestos usan `{2,}` (RE2 no admite repeticiones mayores de 1000: el patrón anterior
hacía entrar en pánico la creación de cualquier conexión real de estos proveedores).

### En nombre de la persona

- **Snowflake y Databricks**: si el token es el OAuth de una persona, la consulta corre con los permisos de esa persona
  (Snowflake además con el `role` indicado). Con un token de servicio o personal (PAT), corre con los de ese token.
- **BigQuery**: una **cuenta de servicio** actúa como la cuenta de servicio, **no como una persona** (BigQuery no delega por
  persona sin un cliente OAuth propio del cliente). Es la opción por defecto y está documentada así. Para ejecutar como una
  persona se pega su `access_token` OAuth.
- **Límite conocido**: no ejecutamos el flujo de consentimiento OAuth de estos tres almacenes. La dirección de inicio de sesión
  depende de cada cliente (cuenta de Snowflake, espacio de trabajo de Databricks), así que un manifiesto único no puede
  llevarla; el token OAuth se obtiene en el sistema del cliente y se pega. Renovarlo antes de que caduque es trabajo del
  administrador (la conexión pasa a «credenciales rechazadas» si caduca).

## Solo lectura, en capas

1. **Validación de la sentencia** (`warehouse/check.go`). El parser de PostgreSQL de `database/sqlcheck.go` **no sirve** para
   estos dialectos (acentos graves, `//` y `#` como comentarios, `$$`, comillas con y sin barra invertida) y el repositorio no
   tiene un parser de Snowflake, GoogleSQL ni Spark SQL; por eso la validación es **conservadora y léxica, no un parser**: una
   sola sentencia; debe empezar por SELECT, WITH, SHOW, DESCRIBE/DESC, EXPLAIN o VALUES; EXPLAIN ANALYZE no; se rechaza toda
   palabra de escritura o de sesión (INSERT, UPDATE, DELETE, MERGE, CREATE, DROP, ALTER, TRUNCATE, GRANT, COPY, CALL, SET, USE,
   INTO…) en cualquier parte fuera de literales, identificadores entre comillas y comentarios, de modo que no se cuela dentro
   de un WITH; y se rechazan por nombre las funciones que salen del almacén (`SYSTEM$…`, `EXTERNAL_QUERY`, `HTTP_REQUEST`,
   `REFLECT`, `READ_FILES`…). La sentencia se analiza dos veces (barra invertida como escape y sin ella) y solo pasa si las dos
   lecturas pasan. Puede rechazar consultas válidas (una columna llamada `INTO` o `UPDATE` hay que escribirla entre comillas).
   **No es una prueba de solo lectura**: el cierre duro es el propio almacén.
2. **El almacén**: BigQuery recibe solo el permiso `bigquery.readonly` (rechaza escrituras por sí mismo) y un tope de bytes
   facturados por consulta (`max_bytes_billed`, 10 GiB por defecto). En Snowflake y Databricks manda lo que pueda hacer el
   rol o el token: **dale siempre un rol o un token de solo lectura**.
3. **Topes nuestros**: 500 filas, 1 MiB, 2000 caracteres por celda, 30 s por consulta (el almacén cancela lo que se pasa);
   límites por minuto/hora/día del gateway como en las demás conexiones. Una consulta que supera un tope devuelve lo que cabe
   con `truncated` y `truncated_by`.

## Códigos de error (con texto en es/en/pt)

Se reutilizan los del origen PostgreSQL: `sql_empty`, `sql_too_long`, `sql_invalid`, `sql_multiple_statements`,
`sql_not_read_only`, `sql_forbidden_function`, `sql_timeout`, y `reauth_required` para credenciales rechazadas (la conexión
pide un secreto nuevo). Nuevos: `wh_not_configured` (secreto incompleto), `wh_unreachable` (no se llegó al almacén o dio
un error del servidor) y `wh_query_failed` (el almacén rechazó la consulta; el motivo se entrega al agente como texto no
fiable para que la corrija, la pantalla solo muestra la frase). Textos: `conn.db.err.wh_*` en `frontend/src/lib/i18n`;
nombres y descripciones del catálogo: `conn.provider.{snowflake,bigquery,databricks}[.desc]`; textos del formulario: `conn.wh.*`.

## Pantallas de administración

Las tres usan las mismas rutas y los mismos permisos que la base de datos propia (`connections:read` + `connections:manage`;
las rutas de una conexión de un departamento privado siguen las reglas de oficina): `POST /connections/{id}/test` («Probar
conexión»), `GET /connections/{id}/database/schema?schema=&table=` (tablas y columnas; para BigQuery el «esquema» es el
conjunto de datos) y `POST /connections/{id}/database/query` (consulta de prueba, con las reglas de los agentes). El servicio
(`connections/database_service.go`) acepta también los tres almacenes: los proveedores de `warehouse` implementan
`WarehouseExplorer` (`ExploreSchema`/`ExploreQuery`, `warehouse/explore.go`), con las mismas formas `DBSchema`/`DBResult`. Cada
llamada queda en la auditoría (`connection.db_schema_viewed`, `connection.db_test_query`) con huella y longitud del SQL, nunca el
texto. En el asistente, «Guardar y probar conexión» crea la conexión y prueba; en el panel de la conexión hay «Editar conexión»
(se escriben de nuevo los datos: el secreto está cifrado y no se puede mostrar), «Probar conexión», el explorador y la consulta.
Los errores `wh_*`, `reauth_required` y `sql_timeout` tienen texto propio (`conn.wh.err.*`); la ayuda «(?)» de cada campo está en
el registro de conceptos (`whSf*`, `whBq*`, `whDbx*`) con el permiso mínimo recomendado (rol o token de solo lectura).

## Pendiente

- Prueba contra cuentas reales de cada almacén (ver arriba), incluida la firma del JWT de par de claves de Snowflake.
- Lección en learning.mymlflow.com (apps/learn del repo mlflow) por profesión: data engineer, data scientist y data analyst.
