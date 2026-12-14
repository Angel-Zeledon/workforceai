# Mapa legal: qué obligación cubre cada pantalla o función de mymlflow Office

Fecha: 2026-12-14. Estado real leído del código, no una promesa. **No es asesoría legal**: un abogado debe validarlo antes de afirmarlo en público.

## Qué ley manda

- **Ley principal: Ley 8968 de Costa Rica (Protección de la Persona frente al Tratamiento de sus Datos Personales) y su reglamento; autoridad: PRODHAB.** Es la del titular del producto. Sus bases: consentimiento informado, finalidad, calidad, seguridad, y los derechos de acceso, rectificación, supresión («ARCO»), más la obligación de informar al titular al recoger sus datos.
- **El RGPD (UE/EEE), la ley mexicana (LFPDPPP, «aviso de privacidad») y las demás se aplican según el país de la persona** a la que se tratan los datos. El texto de consentimiento de la app nombra la Ley 8968 y remite a «la ley que te aplique»; el aviso de privacidad completo vive en `mymlflow.com/legal/privacy` (otro agente).
- **Reglamento de IA de la UE** (art. 50, transparencia): se aplica a lo que llegue a personas en la UE.
- **Roles.** Hospedado (nuestro VPS, demo): somos encargados del tratamiento de la empresa cliente. **On-premise: el cliente es el responsable** y publica sus propias páginas (`NEXT_PUBLIC_LEGAL_URL`); sin esa variable y sin sitios nuestros, la app no enseña enlaces legales.

## Lo que se añadió en esta rama

| Pieza | Dónde |
|---|---|
| Enlaces legales (acceso, registro, prueba, invitación, verificación, estado, menú de la cuenta) | `frontend/src/components/auth/LegalLinks.tsx`, `legalUrl(locale, page)` en `frontend/src/lib/config.ts` (`NEXT_PUBLIC_LEGAL_URL`) |
| Casilla de consentimiento, sin marcar por defecto, con enlaces | `ConsentBox` en alta de empresa, invitación y cuenta de prueba (la cuenta de prueba ya no se crea al abrir `/prueba`, sino al pulsar el botón tras marcar la casilla) |
| Rechazo en el servidor sin casilla | `auth.ErrConsentRequired` → HTTP 422 `consent_required` en `/auth/register`, `/auth/trial` y `/auth/invitations/accept`; la pantalla lo muestra en es/en/pt (`auth.err.consent`) |
| Prueba del consentimiento | tabla `legal_acceptances` (migración 1650, RLS, solo lectura y alta para el rol de la app): documento (`terms`, `privacy`), versión, idioma, vía de entrada y fecha; sin IP. `signup_intents.legal_version` guarda la versión mientras se verifica el correo en el alta «por dominio». Entra en exportación y borrado de organización; al borrar a una persona se pseudonimiza (`PersonAttribs`) |
| Versión de los documentos | `auth.LegalVersion` = `config.ts LEGAL_VERSION` (una prueba exige que sean iguales); súbela al cambiar los textos públicos |
| Aviso de IA en el chat | línea fija «Hablas con un sistema de inteligencia artificial…» sobre la caja del chat de `/asistente` |
| Aviso de IA en Slack y Teams | el mensaje de respuesta dice «Respondió *agente* (agente de IA)» (es/en/pt) |
| Marca «generado con ayuda de IA» en lo que sale | el gateway la añade al cuerpo de todo `send` y `draft` de un agente (correo); ajuste de la organización (`LabelPolicy.OutboundOff`, o modo `never`), **activado por defecto**, texto editable en es/en/pt. Ya existía para exportaciones (Word, presentaciones) y contenido de Marketing |

## Cobertura por obligación

| Obligación | Estado | Dónde está | Qué falta |
|---|---|---|---|
| **Información y consentimiento al recoger datos** (Ley 8968 art. 5; RGPD 13; LFPDPPP aviso de privacidad) | Cubierto en alta, prueba e invitación | casilla + enlaces + prueba en servidor (arriba) | El texto de `/legal/privacy` (otro agente). Las altas por SSO/SCIM no pasan por la casilla: su base es el contrato de la empresa; documentarlo en el aviso |
| **Acceso** (Ley 8968 art. 7; RGPD 15) | Cubierto | Ajustes › Datos y privacidad: «Descargar mis datos» (`GET /me/data-export`, ZIP); cumplimiento descarga los de otra persona (`/compliance/people/{id}/export`); exportación de la organización (`/org/export`) | Plazo de respuesta por escrito (RGPD 1 mes) no está en un flujo de solicitudes: hoy es la propia descarga inmediata |
| **Rectificación** (Ley 8968 art. 7; RGPD 16) | Parcial | el administrador corrige miembros y datos de departamentos; la persona cambia sus preferencias y su memoria personal (`PUT /memory/me`); **por verificar** qué datos de perfil edita ella misma | No hay una pantalla única «corregir mis datos» ni un registro de solicitudes de rectificación |
| **Supresión / olvido** (Ley 8968 art. 7; RGPD 17) | Cubierto | Administración › Cumplimiento › «Datos de una persona» (`PersonErasure`): vista previa, confirmación, retención legal que lo frena (`legalhold`), seudónimo en la auditoría, registro de borrados; borrado de toda la organización con 7 días de gracia por defecto (`/org/deletion`) | La persona no puede pedirlo ella sola desde su pantalla: lo ejecuta Cumplimiento. Falta un botón «solicitar mi borrado» que cree la solicitud |
| **Portabilidad** (RGPD 20) | Cubierto | los mismos ZIP del acceso (formato legible por máquina) | — |
| **Oposición** (Ley 8968; RGPD 21) | Parcial | la persona decide si el asistente recuerda cosas suyas (memoria personal) y ve quién puede leer sus chats (`ChatPrivacyNotice`, `/me/chat-privacy`); la empresa decide DLP y enmascarado de datos personales | No hay un «me opongo» general registrable; la oposición al tratamiento por la empresa se atiende fuera de la app |
| **Limitación** (RGPD 18) | Parcial | retención legal (`legalhold`) congela el borrado; la persona puede quedar sin acceso (baja) sin borrar sus datos | No hay un estado «tratamiento limitado» por persona |
| **Decisiones automatizadas** (RGPD 22; art. 14 de la Ley 8968 en lo que aplique) | Cubierto por diseño | los agentes proponen y la persona aprueba lo importante (aprobaciones, topes, evidencia); la traza de cada agente (`ThoughtAudit`); registro de contenido hecho con IA | Confirmar por caso de uso (selección de personal, evaluación de desempeño) que hay revisión humana y avisar al titular; no hay una pantalla específica de «explicación de la decisión» |
| **Transparencia de IA** (Reglamento de IA art. 50) | Cubierto | chat `/asistente`, Teams y Slack (marca de agente de IA), correos de agentes y exportaciones (marca configurable) | Gmail: el complemento redacta un borrador que la persona revisa y envía con su nombre; no lleva marca automática (decisión pendiente: ¿añadirla al borrador?). Respuestas por canal de entrada de correo de un departamento: revisar que pasen por el gateway |
| **Brechas** (RGPD 33–34, 72 h; Ley 8968 art. 14 y reglamento: avisar al titular y a PRODHAB) | Documentado, no automatizado | `docs/compliance/policies/respuesta-a-incidentes.md`; auditoría con cadena de hash; SIEM; estado público | Brecha **G-02** de `gaps.md`: plan probado, roles, plantilla de aviso a clientes y a la autoridad; no hay botón «notificar a los afectados» |
| **Conservación** (Ley 8968 calidad y plazo; RGPD 5.1.e) | Cubierto | Administración › Retención (`AdminRetention`, `docretention`): plazos de chats, archivos y auditoría con mínimos; la auditoría legal se conserva; cuenta de prueba: ver abajo | Plazos por tipo de dato para el aviso de privacidad (tabla única) |
| **Seguridad** (Ley 8968 art. 10; RGPD 32) | Cubierto en producto | cifrado, RLS por organización, MFA, SSO, BYOK, DLP, auditoría | Brechas de proceso en `gaps.md` |
| **Transferencias internacionales** (RGPD V; Ley 8968 art. 14) | Depende de la empresa | cada empresa elige su proveedor de IA o un modelo local; on-premise sin llamadas a nuestros servidores | Texto de transferencias en `/legal/privacy` y DPA (`/legal/dpa`) |
| **Cookies** (Directiva ePrivacy 5.3) | Cubierto, sin banner | `cookies-office.md`: todo es técnico o de preferencia, sin analítica | Página `/legal/cookies` |

## La cuenta de prueba: ¿se borra de verdad?

Sí. La cuenta caduca a las **24 h** (`DefaultTrialTTL`); el recolector (`tenantdata.Janitor`, cada 15 min) borra la cuenta y su organización **7 días después de caducar** (`DefaultTrialGrace`), es decir, unos **8 días como máximo desde que se creó**. Borra todas las tablas de la organización y deja solo un registro sin datos personales (`org_tombstones`). Si el recolector está apagado (`TENANT_JANITOR=off`) no se borra: no hacerlo en producción. Si hay una retención legal sobre la organización, el borrado espera. Dilo así en el aviso de privacidad: «las cuentas de prueba se eliminan por completo, como máximo 8 días después de crearlas».

## Pruebas que vigilan esto

- `backend/internal/auth/consent_test.go`: sin casilla no se crea la cuenta (422 `consent_required`), con casilla queda la prueba (versión, vía, idioma), cuenta de prueba e invitación.
- `backend/internal/gateway/outbound_label_test.go` y `contentops_test.go` (`TestOutboundLabelOnByDefaultAndConfigurable`): la marca de IA va en correo y borrador, una sola vez, y se apaga con el ajuste.
- `frontend/src/lib/legalUrl.test.mjs`: enlaces alojados, modo on-premise, y la versión del frontend igual a la del servidor.
- `frontend/src/lib/consentCodes.test.mjs`: el código tiene su texto en es/en/pt, la casilla empieza sin marcar y la prueba no se crea al abrir.
- `backend/internal/tenantdata` (guarda de columnas de persona y de tablas): `legal_acceptances` está clasificada.

## Pendiente (resumen)

1. Botón «solicitar mi borrado / corrección» de la persona (hoy lo hace Cumplimiento).
2. Flujo de brechas con plantilla de aviso (G-02 de `gaps.md`).
3. Marca de IA opcional en el borrador del complemento de Gmail.
4. Pantalla de decisiones automatizadas (explicación) si se usan agentes en selección o evaluación de personas.
5. Que las páginas `/legal/*` (otro agente) nombren la Ley 8968 como principal, el plazo de la cuenta de prueba y la versión `2026-12-14`.
