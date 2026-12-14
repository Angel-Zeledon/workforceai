# Datos personales y retención de datos del proveedor del modelo

Documento para la revisión de seguridad del comprador corporativo. Dice qué datos salen hacia el proveedor del modelo,
cuáles no, qué se conserva y dónde, y qué controla cada quien.

## 1. Identificadores personales: enmascarados por defecto

Antes de que cualquier texto llegue al modelo (instrucciones, archivos, resultados de herramientas que el runtime
devuelve al modelo, historial de chat), el runtime (`agent-runtime/app/pii.py`) cambia cada identificador por un
marcador estable dentro de esa solicitud, por ejemplo `[CURP-1]`. El mismo valor recibe el mismo marcador, de modo que
el modelo puede referirse a él sin conocerlo.

| Identificador | Cómo se reconoce (validación estricta) |
|---|---|
| CURP | estructura completa, clave de estado y fecha real |
| RFC (persona física y moral) | estructura y fecha real |
| DNI y NIE (España) | letra de control |
| IBAN | longitud por país y dígito de control (mod 97) |
| CLABE (México) | dígito de control; no se parte un número más largo |
| NSS / seguro social | dígito de control y una palabra de contexto delante («NSS», «seguro social»…) |
| Pasaporte | solo con la palabra «pasaporte»/«passport» delante |
| Código de diagnóstico (CIE-10/ICD-10) | solo tras «diagnóstico», «CIE-10», «ICD-10» |

Se reconocen con espacios, guiones, en minúsculas, partidos en dos líneas, y dentro de JSON o CSV. Lo que se parece
pero no valida (un número de 18 dígitos con dígito de control incorrecto, un código de producto, un folio) no se toca.
Tarjetas y credenciales siguen el camino anterior (`redact.py`, `[REDACTED:tipo]`) y nunca se restauran.

### Qué recupera la persona

Cada solicitud tiene su propio mapa marcador-valor, que vive solo en memoria durante esa solicitud. Al volver la
respuesta, los marcadores se reemplazan por los valores reales de **esa misma** solicitud (por eso el entregable es
útil para quien escribió o subió los datos). Un marcador escrito por una persona o plantado en un archivo se neutraliza
(`[CURP-1]` pasa a `(CURP-1)`) y nunca se restaura; un marcador de otra solicitud no existe aquí. La auditoría de
pensamiento (traza) muestra el texto ya enmascarado, tal como lo vio el modelo.

### Modos por departamento

El servidor decide; la pantalla solo informa.

- `mask` (por defecto): se enmascara y la respuesta recupera los valores.
- `strict`: se enmascara y la respuesta conserva los marcadores.
- `allow`: el departamento declaró que su tarea necesita los identificadores tal cual (p. ej. nómina); no se enmascara.

El modo se guarda por departamento en la base de datos (tabla `office_pii_modes`, migración 1180; un departamento sin
fila está en `mask`) y se cambia en las instrucciones del departamento («Datos personales del departamento»):

- **Cambiar**: solo la función de administración de la plataforma (TI) o la de cumplimiento (`PUT /offices/{id}/pii-mode`).
- **Ver**: quien puede entrar al departamento. **Pedir un cambio**: el líder del departamento
  (`POST /offices/{id}/pii-mode/request`); la solicitud queda en la auditoría y no cambia nada por sí sola.
- **Auditoría**: cada cambio (`pii_mode.changed`: quién, cuándo, modo anterior y nuevo) y cada solicitud
  (`pii_mode.requested`) quedan en el registro de auditoría.
- **Alcance**: el modo viaja con cada llamada al runtime del departamento desde el que se pide el trabajo (tareas,
  chat, planes, revisiones, divisiones...), no solo con las tareas.

`PII_DEFAULT_MODE` (runtime) cambia el modo de las solicitudes que llegan sin modo; por defecto `mask`. Un valor
desconocido siempre cae en `mask`. Ninguna pantalla ni agente puede bajar la protección por su cuenta.

### Límites conocidos

- No entiende texto libre de salud («tiene diabetes») ni nombres propios, domicilios o teléfonos: reconoce códigos,
  no frases. Para datos de salud en texto libre, use un proveedor con contrato de no retención y acuerdo de
  tratamiento de datos (sección 2) y limite qué departamentos los manejan.
- Un identificador mal escrito (un dígito de más o de menos) no valida y por eso no se enmascara.
- En `strict` y `mask`, los nombres de archivo que contienen un identificador se ven con marcador; el runtime devuelve
  los valores reales en los argumentos de herramientas solo en `mask`.

## 2. Retención de datos en el proveedor del modelo

| Proveedor | Qué hace la plataforma | Qué debe contratar la empresa |
|---|---|---|
| OpenAI | Cada solicitud va con `store: false` (variable `LLM_ZERO_RETENTION`, activa por defecto) solo al endpoint oficial. No se usa la API de Responses con estado ni `previous_response_id`: el historial lo guarda la plataforma, no el proveedor. | Acuerdo de tratamiento de datos y, si su política lo exige, retención cero a nivel de organización/proyecto (la API retiene hasta 30 días para detectar abusos salvo que se apruebe ZDR). |
| Anthropic | La API comercial no entrena con los datos enviados. No hay parámetro por solicitud: la retención depende del contrato. | Retención cero a nivel de cuenta si lo requiere. |
| Gemini, DeepSeek, Kimi, endpoint propio | La plataforma no puede forzar la retención desde la solicitud. | Contrato del proveedor; o un endpoint propio (vLLM/Ollama) dentro de su red, que no sale a un tercero. |

`LLM_ZERO_RETENTION=0` solo debe usarse para depurar. La plataforma usa la clave de la empresa si esta la configuró
(trae su propio proveedor): en ese caso la retención la gobiernan los términos de su cuenta.

## 3. Qué se conserva y dónde

| Dato | Dónde | Cuánto |
|---|---|---|
| Texto enviado al modelo y respuesta | Solo en la solicitud en curso; el runtime no persiste el contenido (no tiene base de datos; sus registros apuntan a códigos de error y los mensajes de error se depuran de credenciales) | El tiempo de la llamada |
| Mapa marcador-valor | Memoria del proceso del runtime, una instancia por solicitud | Se descarta al terminar la solicitud |
| Resultados, conversaciones, memoria y archivos | Base de datos y almacenamiento de objetos de la plataforma (en el VPS de la empresa o del operador), separados por oficina | Según la política de conservación de la empresa (retención legal, exportación y auditoría las gobierna cumplimiento) |
| Auditoría de pensamiento (traza) | Base de datos de la plataforma; ya enmascarada | Según la política de auditoría |
| Proveedor del modelo | Ver sección 2 | Ver sección 2 |

## 4. Cómo verificarlo

- `agent-runtime/tests/test_pii.py`: valores partidos en líneas, en JSON/CSV, en minúsculas, con espacios y guiones;
  cerca-de-valores que no deben enmascararse; la restauración nunca cruza solicitudes; un marcador escrito por la
  persona no restaura nada; los tres modos; `store: false` solo en el endpoint oficial de OpenAI.
- `agent-runtime/tests/test_store_false_on_the_wire.py`: un servidor falso captura el cuerpo JSON real de la solicitud a
  OpenAI y comprueba que lleva `"store": false` (y que no lo lleva con `LLM_ZERO_RETENTION=0`).
- Con la traza activada, el campo `user`/`system` muestra exactamente lo que vio el modelo.

## 5. Retención cero obligatoria, región y llave propia (Ola C/D)

Pantalla: Ajustes › Protección de datos (TI o cumplimiento). Backend: `internal/dataguard`, `internal/byok`,
`agent-runtime/app/providers.py` (único punto por donde pasa cualquier proveedor, también los de respaldo).

**Retención cero por proveedor.** Con la regla activa solo responde un proveedor que la garantice:

| Proveedor | Modo | Cómo se cumple |
|---|---|---|
| OpenAI (endpoint oficial) | `request` | `store: false` en cada solicitud |
| Azure OpenAI | `contract` | `store: false` y además la empresa confirma su contrato |
| Anthropic, Gemini, DeepSeek, Kimi, endpoint propio, OpenAI con proxy | `contract` | la empresa confirma (atestación, queda en auditoría) que su contrato incluye retención cero |

Sin atestación el proveedor se bloquea con un motivo claro; nunca se envía "por otra vía". La exigencia de un
departamento baja por el árbol: gana la más estricta y un subdepartamento no puede relajarla.

**Región de los datos.** Por empresa: región base, regiones permitidas y región de cada proveedor. Un proveedor sin región
conocida o fuera de las permitidas se descarta, incluido como respaldo (`candidates()` aplica el filtro una sola vez).

**Llave propia (BYOK).** Cifrado de sobre: una llave de datos por empresa, envuelta por el servicio de llaves de la
empresa (interfaz KMS; el adaptador local es solo para pruebas y exige `BYOK_LOCAL_KMS=on`). Revocarla hace ilegibles
los archivos de Drive y las claves del almacén y la plataforma falla cerrada (código `data_key_revoked`). Una revocación
del lado del KMS se respeta al vencer la caché de 30 s. No cubre aún los blobs de artefactos ni las tablas de Postgres.

**Grupo de empresas (holding).** Aplica un mínimo (retención cero, regiones) a todas las empresas del grupo: la empresa
puede ser más estricta, nunca más laxa; regiones disjuntas dejan "ninguna". La dirección del grupo solo ve contadores
consolidados; no hay ninguna ruta que lea archivos, memoria o conversaciones de una empresa.

**Entradas** (API, correo por departamento, widget): ver `backend/internal/channels`. Cada una actúa con los permisos de su
patrocinador, limitada al subárbol de su departamento, con límite diario y auditoría `channel:<id>`. El correo exige
dirección secreta + token y SPF/DKIM en pase; el widget exige origen exacto y un token ligado a empresa, canal y visitante.

## 6. Llaves en un KMS de la nube (llave propia y llave de la plataforma)

Adaptadores en `backend/internal/kms`: AWS KMS, Google Cloud KMS, Azure Key Vault y HashiCorp Vault Transit. Sirven a las dos cosas: la llave propia del cliente (BYOK, `internal/byok`) y la llave que cifra las credenciales de la plataforma (`internal/vault`). `CONNECTIONS_KEK` (entorno) sigue existiendo solo para desarrollo.

- Credenciales del despliegue, por entorno: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`; `GCP_KMS_SERVICE_ACCOUNT_JSON` o `GCP_KMS_SERVICE_ACCOUNT_FILE`; `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`; `VAULT_ADDR`, `VAULT_TOKEN` o `VAULT_TOKEN_FILE`, `VAULT_NAMESPACE`. Solo se activa el proveedor cuyas variables estén presentes.
- Llave de la plataforma: `PLATFORM_KMS_KIND` (`aws-kms`, `gcp-kms`, `azure-keyvault`, `vault-transit`), `PLATFORM_KMS_KEY` y, al rotar, `PLATFORM_KMS_PREVIOUS` (las llaves anteriores siguen sirviendo para descifrar).
- Llave de cada empresa: la empresa indica el tipo y su ARN / URI (Ajustes › Protección de datos). Una referencia que no corresponde al tipo nunca se envía al KMS.
- Se distingue una llave revocada (deshabilitada, borrada o sin acceso: los datos de esa empresa dejan de poder abrirse) de una caída o un límite de peticiones (no es revocación; se reintenta). Restaurar la llave restaura el acceso.
- Se usa envoltura de la llave de datos (el KMS nunca ve los datos). Las pruebas usan servidores simulados; no hay llamadas reales a la nube.

## 7. Envío del registro de auditoría al SIEM (OpenTelemetry, syslog, webhook)

`backend/internal/siem`. Cada empresa configura destinos (solo la función de administración de la plataforma, en Ajustes › Registro de auditoría hacia tu SIEM): OTLP/HTTP logs, syslog RFC 5424 sobre TLS con formato CEF y webhook HTTPS firmado (`X-AIWOS-Signature`).

- Orden y sin pérdidas: el emisor lee la cadena de hashes en orden y guarda por destino un cursor (secuencia y hash) que solo avanza tras la confirmación del destino. Si el destino se cae horas, al volver recibe todo lo pendiente sin huecos. Entrega al menos una vez: tras una caída entre el envío y el guardado del cursor se reenvía el mismo lote con la misma clave de idempotencia (`X-AIWOS-Idempotency-Key`), para que el destino lo descarte.
- Reintentos con espera creciente (5 s × 3^n, tope 15 min); el estado y el atraso (entradas y antigüedad) se ven en la pantalla.
- Integridad: antes de enviar cada página se verifica la cadena (hueco, hash, encadenamiento, empresa) y, al llegar al final, que el último hash siga siendo el enviado. Si se detecta manipulación, el destino pasa a «detenido: cadena alterada», no se envía más historia falsa y solo TI puede reanudar desde el estado actual tras revisarlo.
- Datos: nunca salen secretos. Modos de datos personales: ocultos (por defecto), solo lo esencial, detalle completo. Las credenciales del destino se guardan cifradas y no se pueden volver a ver. Las direcciones internas se rechazan.
- `SIEM_STREAM=off` desactiva el emisor en un despliegue.

## 8. Un registro de auditoría completo por ejecución

Cada tarea escribe una entrada `execution.recorded` en la cadena de auditoría: identificador de traza (W3C), fecha, empresa, oficina, persona, agente y su versión de producción con su huella, hash de las entradas, documentos y memoria consultados, llamadas a herramientas (nombre, clase, decisión), aprobadores, hash y titular de la salida, y coste. Se ve en la sesión (`sessiontrace`, con la secuencia y el hash de la cadena) y en el paquete de auditoría (`executions.json`). La cabecera `traceparent` se envía al runtime y a las llamadas salientes de los conectores, de modo que la misma traza aparece en los registros de todos los sistemas.
