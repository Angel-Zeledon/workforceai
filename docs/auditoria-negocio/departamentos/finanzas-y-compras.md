# Finanzas/Contabilidad y Compras: cómo trabajan hoy y qué cambiar para fricción cero (2026-12-13)

Alcance: corporativos grandes de habla hispana (México y España primero, LatAm después). Dos áreas: **Finanzas y
Contabilidad** (cuentas por pagar, cuentas por cobrar y cobranza, cierre mensual y anual, tesorería y bancos,
conciliaciones, impuestos, FP&A y reporting) y **Compras** (requisiciones, cotizaciones, órdenes de compra, alta y
evaluación de proveedores, contratos marco, 3-way match, gastos y viáticos).

Cómo leer las marcas:
- **[V]** verificado en una fuente de la sección «Fuentes» (la URL está citada).
- **[NV]** no verificado en esta ronda: viene de conocimiento general del dominio o de una sola fuente comercial. Confirmar
  con un contador/controller del cliente antes de usarlo en producto o en texto de venta.
- Las columnas de los Excel son **típicas observadas en la práctica**, no un estándar: cada empresa tiene las suyas. Por eso
  la conclusión de producto (sección 10) es «importar y respetar su plantilla», no «imponer la nuestra».

Lo que ya tenemos se cita con archivo. Código leído en `main` (rama limpia al empezar), sin ejecutar nada.

---

## 0. Resumen ejecutivo

1. **El hueco más grande no es la IA, es el formato.** Finanzas vive en Excel con plantillas propias, XML de CFDI/Facturae,
   extractos bancarios en formatos de cada banco y su sistema (SAP, CONTPAQi, Aspel, NetSuite…). Hoy aceptamos CSV/xlsx de
   extractos (`backend/internal/artifacts/statement_import.go`) y PDF por extracción de texto, pero **no leemos XML de CFDI**,
   no tenemos formatos bancarios (MT940, CAMT.053, Norma 43, layouts de bancos MX), ni sabemos devolver el resultado en la
   plantilla de la persona.
2. **Los controles son lo más fuerte que tenemos** y lo que un auditor pide: segregación de funciones entre acciones
   (`policy/sod.go`), matriz de autoridad por árbol (`policy/approver.go`), validación de formato de RFC/régimen/CP
   (`finrules/fiscal.go`), flujos con firmas (`catalog/data/workflows/month_close.json`, `supplier_bank_change.json`).
   Faltan los de compras (solicitar ≠ aprobar ≠ recibir ≠ pagar) y el 3-way match calculado en código, no por el modelo.
3. **Los flujos son plantillas de pasos que el modelo redacta; no hay calendario vivo.** Un cierre real tiene calendario
   (día hábil −1 a +5), responsables, dependencias entre personas y cifras que vienen del ERP. Hay cron en `triggers/schedule.go`
   pero los flujos por departamento no lo usan (lo dice `deptpacks/deptpacks.go`: «nothing is scheduled on its own»).
4. **Conectores ERP:** solo 4 perfiles (SAP S/4HANA, NetSuite, Dynamics 365, Odoo; `erpprofiles/profiles.go`). El
   corporativo mexicano típico usa además CONTPAQi, Aspel, SAP Business One, Oracle EBS/Fusion; el español, Sage, A3, Navision/
   Business Central, SAP. No existen perfiles para ellos.
5. **La confianza se gana con evidencia por celda, no con porcentaje.** Los estudios de 2026 coinciden: los directores
   financieros aceptan agentes que **proponen y pre-validan** con aprobación humana, no autónomos (IDC/Sage, CFO Dive,
   Zapier, ACCA; ver fuentes) **[V]**. Eso es exactamente nuestro modelo; hay que enseñarlo mejor (cada cifra con su origen).

---

## 1. Calendario y ritmo (México y España)

### 1.1 México

| Cuándo | Qué | Estado |
|---|---|---|
| Día 17 del mes siguiente | Pagos provisionales de ISR e IVA; retenciones; DIOT | Día 17 **[V parcial]**: varias fuentes comerciales para DIOT; una fuente dice «último día del mes» por la RMF 2026 y contradice al resto: **verificar la RMF 2026 oficial** |
| Primeros 3 días hábiles del 2.º mes posterior (personas morales); 5 (físicas) | Envío de **balanza de comprobación** mensual de la contabilidad electrónica | **[V]** texto de la regla 2.8.1.6 del SAT (vía wwwmat.sat.gob.mx). Ej.: balanza de enero se envía en los primeros 3 días de marzo |
| Con la primera balanza y cada vez que cambie | **Catálogo de cuentas** con código agrupador; si cambia, a más tardar al vencimiento de la balanza de ese mes | **[V]** regla 2.8.1.6/2.8.1.7 |
| 20 de abril del año siguiente (morales) / 22 de mayo (físicas) | **Balanza ajustada al cierre del ejercicio** | **[V]** misma regla |
| 31 de marzo (morales) / abril (físicas) | Declaración anual del ISR | **[NV]**: conocimiento general; no confirmado en esta ronda |
| Mayo (≈ 30 días tras la anual) | PTU | **[NV]** |
| Bimestral | IMSS/INFONAVIT; mensual: ISN estatal | **[NV]** |
| Siempre | Emitir/cancelar CFDI; cancelación exige motivo (01 con folio sustituto, 02, 03, 04) | **[V]** FAQ y esquema de cancelación 2026 del SAT |

Notas:
- CFDI 4.0 es la única versión válida desde el 1 de abril de 2023; en 2026 cambian catálogos, validaciones y el Anexo 29
  (segunda modificación DOF 6-nov-2026 con códigos de respuesta de cancelación) **[V]**.
- La DIOT migró a una plataforma web del SAT: los campos pasan de 25 a 54, se firma con FIEL, carga manual o archivo TXT
  y hay que manifestar que los comprobantes tienen efectos fiscales **[V]** (boletín EY, feb-2025). La afirmación de que desde
  el 1-ago-2026 es «100 % en línea sin software descargable» viene de una sola fuente comercial **[NV]**. No hay evidencia de
  precarga desde CFDI **[NV]**; sí que el SAT cruza DIOT con CFDI.
- Multas citadas por blogs ($1,400 a $34,730 por DIOT omitida; $2,080 a $6,660 por balanza extemporánea) **[NV]**.

### 1.2 España

| Cuándo | Qué | Estado |
|---|---|---|
| 1 a 20 de abril, julio, octubre; 1 a 30 de enero (4.º trimestre) | **Modelo 303** (IVA trimestral) y 390 (resumen anual, mismo plazo que el 303 del 4T) | **[V]** AEAT |
| Mensuales (SII, grandes empresas, REDEME) | La AEAT indica 1 a 20 en manual IVA 2026 y 1 a 30 en instrucciones del 303 de 2025: **contradicción**, confirmar | **[V con contradicción]** |
| Con SII | Exonera de los modelos 347 y 390 | **[V]** AEAT |
| 347 | Una fuente privada de 2026 lo pone el 2 de marzo; antes era febrero | **[NV]** |
| Plazo del SII para registrar facturas (4 días) | Dato muy extendido | **[NV]**: la búsqueda no lo confirmó |
| Modelo 200 (Impuesto sobre Sociedades) en julio; modelos 111/115 (retenciones) trimestrales; 349 | Conocimiento general | **[NV]** |
| **Verifactu** | Aplazado por RDL 15/2025 (BOE 3-dic-2025): **1-ene-2027** para sujetos al Impuesto sobre Sociedades y **1-jul-2027** para el resto; los productores de software siguen obligados | **[V]** (convalidación final: confirmar en BOE) |
| **Factura electrónica B2B (Crea y Crece)** | Desarrollada por RD 238/2026 (BOE 31-mar-2026) y Orden HAC/1028/2026; fechas escalonadas 2027-2028 según la fuente | **[V sobre la norma, NV sobre fechas]**: las fuentes se contradicen; ver BOE-A-2026-7295 |
| B2G | Facturae vía FACe obligatoria desde 2015 | **[V]** |

### 1.3 Ritmo de cada semana de un corporativo (típico, **[NV]** salvo indicación)

- **Cuentas por pagar:** recepción y captura diaria; corrida de pagos 1 a 3 veces por semana (los martes y jueves es
  habitual); el viernes se cierra la lista de la semana siguiente; fin de mes: corte de recepción de facturas (los
  proveedores reciben el aviso de la fecha límite; una fuente de checklist lo recomienda **[V]**).
- **Cuentas por cobrar:** seguimiento semanal de antigüedad; juntas de cobranza semanales con Ventas; cierre de mes con
  cortes de aplicación de pagos.
- **Cierre mensual:** ventana día hábil 1 al 5 (a veces WD+3 en multinacionales). Un cronograma publicado de ejemplo pone
  conciliaciones bancarias hacia el día 4, cuentas por cobrar/pagar y provisiones laborales hacia el día 5 y ajustes y estados
  entre los días 6 y 7 **[V como ejemplo genérico, no específico de México]**.
- **Tesorería:** posición de caja diaria por la mañana; pronóstico de 13 semanas semanal.
- **FP&A:** forecast mensual tras el cierre (WD+5 a +10), presupuesto anual en el trimestre 3-4, reporte a dirección mensual.
- **Compras:** requisiciones cada día; comité de compras o aprobación semanal; revisión trimestral de proveedores.

---

## 2. Cuentas por pagar (CxP)

**Ritmo.** Diario (captura y validación), semanal (corrida de pagos), mensual (corte, conciliación de proveedores, DIOT).

**Documentos y formatos.**
- **CFDI 4.0 XML** del proveedor (más el PDF representación impresa). Campos que importan: UUID (folio fiscal), Serie/Folio,
  Fecha, RFC y nombre emisor, RFC y nombre receptor, RégimenFiscal, UsoCFDI, FormaPago, MétodoPago (PUE/PPD), Moneda,
  TipoCambio, Subtotal, Descuento, Total, impuestos trasladados/retenidos por concepto, ClaveProdServ, ClaveUnidad,
  CondicionesDePago, complemento de pago 2.0 cuando MétodoPago es PPD. **[V parcial]**: la estructura CFDI 4.0 y Anexo 20 son
  públicos; el detalle de campos es conocimiento general **[NV]**.
- **Complemento de pago** (REP): sin él, un pago de una factura PPD no es deducible/acreditable. **[NV]**
- **Excel de la corrida de pagos / propuesta de pago**: columnas típicas: Proveedor, RFC, No. proveedor, Folio fiscal (UUID),
  Factura, Fecha factura, Fecha vencimiento, Importe, Moneda, Retenciones, Importe a pagar, Banco, Cuenta CLABE, Referencia,
  Forma de pago, Aprobó, Estatus. **[NV]**
- **Layouts de dispersión bancaria** (TXT/CSV de cada banco, SPEI masivo; en España Cuaderno 34 / transferencia SEPA
  pain.001 en XML ISO 20022). Cuaderno 34 como fichero de órdenes de transferencias **[V]**; pain.001 **[NV]** (la búsqueda no
  lo cubrió).
- **Reporte de antigüedad de saldos de proveedores** y **conciliación de estado de cuenta del proveedor** (Excel/PDF).
- **DIOT**: archivo TXT por proveedor con tipo de tercero, tipo de operación, RFC, importes por tasa (16 %, 8 %, 0 %, exento,
  retenido) **[V parcial]** TXT y 54 campos; columnas exactas **[NV]**.

**Sistemas.** SAP FI/AP (MIRO, F110 para la corrida de pagos), SAP Business One, Oracle EBS/Fusion/NetSuite, Dynamics 365
Business Central/Finance, CONTPAQi Contabilidad + Bancos, Aspel (COI, SAE), Odoo; portales bancarios (BBVA Net Cash, Santander,
Banorte Empresas, Citi, HSBC), SAT para validar CFDI y listas; Ariba/Coupa/Concur para P2P.

**Quién aprueba qué.** (patrón típico, **[NV]**) Capturista/analista de CxP registra → coordinador valida contra OC y
recepción → gerente de CxP aprueba la propuesta de pago → tesorería la libera con firmas mancomunadas (dos apoderados) y límites
por monto; pagos grandes o a proveedores nuevos suben a CFO/Director de Finanzas. El cambio de cuenta bancaria del proveedor
exige llamada de verificación a un contacto conocido (control anti-fraude).

**Controles que mira el auditor.** Segregación (quien da de alta al proveedor ≠ quien cambia su banco ≠ quien aprueba el pago),
duplicados (mismo UUID, mismo folio/importe), 3-way match, validación del CFDI contra el SAT (vigente, no cancelado), proveedor
no en lista 69-B y con opinión 32-D positiva, evidencia de aprobación con fecha y persona, límites de autoridad, cambios al
maestro de proveedores. Sobre 32-D y 69-B: la opinión positiva exige no estar en el listado definitivo 69-B y no tener créditos
fiscales firmes; conviene **revisar la lista periódicamente**, no solo al alta **[V]** (SAT ficha 1 CFF, artículos citados).

**Errores típicos.** CFDI cancelado después de registrado; RFC o régimen del receptor mal (CFDI 4.0 rechaza por nombre, CP o
régimen distintos a la constancia de situación fiscal) **[NV]**; factura PPD sin complemento de pago; duplicado con distinto folio;
tipo de cambio equivocado; cuenta bancaria cambiada por correo falso (fraude por suplantación).

**Fricción con IA.** (1) Doble captura: si el agente «lee» el PDF y luego alguien teclea en el ERP, nadie gana tiempo.
(2) No confían en importes extraídos de PDF: quieren el XML (los números salen del XML, no del modelo). (3) Miedo a que el
agente pague: debe quedarse en «propuesta». (4) El auditor pide quién aprobó y con qué evidencia. **Cómo se quitó en despliegues
buenos:** empezar por lo repetitivo y revisable (CxP, conciliaciones, comparación de reportes; el IDC lo identifica **[V]**) con
aprobación humana, y mostrar siempre la fuente del número.

**Quick wins semana 1.**
1. *Entrada:* carpeta con 50 a 300 XML de CFDI recibidos del mes. *Salida:* Excel «Registro de facturas recibidas» (una fila por
   CFDI con las columnas de arriba), con marcas de: duplicado, receptor que no coincide con el RFC de la empresa, PPD sin
   complemento, moneda extranjera sin tipo de cambio, RFC con formato inválido. Cero pasos en el ERP: la persona lo pega o lo
   importa con su layout.
2. *Entrada:* Excel de la corrida de pagos de la semana. *Salida:* el mismo Excel con 3 columnas añadidas (Duplicado posible,
   Proveedor con cambio de banco reciente, Excede límite de autoridad), sin tocar el formato.
3. *Entrada:* alta de proveedor (constancia, opinión 32-D, carátula de banco). *Salida:* ficha con RFC válido de formato,
   opinión vigente sí/no, banco coincide con el titular, lista de lo que falta; el flujo `supplier_bank_change` ya cubre la
   firma doble.

---

## 3. Cuentas por cobrar y cobranza (CxC)

**Ritmo.** Diario (aplicación de pagos), semanal (seguimiento de antigüedad, junta con Ventas), mensual (cierre de cortes, provisión
de incobrables).

**Documentos.** CFDI emitidos (XML, PDF), complementos de pago recibidos y emitidos, **Excel de antigüedad de saldos**: Cliente,
RFC, No. cliente, Ejecutivo/Vendedor, Folio fiscal, Factura, Fecha emisión, Fecha vencimiento, Moneda, Importe, Saldo, Corriente,
1-30, 31-60, 61-90, +90, Promesa de pago (fecha, monto), Estatus de disputa, Comentario. **[NV]** Estado de cuenta del cliente
(PDF/Excel), reporte de ingresos del banco (aplicación de depósitos a facturas: referencia, CLABE virtual por cliente).

**Sistemas.** SAP FI-AR/SD, Salesforce o CRM para disputas, SAE/CONTPAQi Comercial, NetSuite, Dynamics, portales de clientes grandes
(portal de proveedores del cliente donde se sube la factura y se ve la fecha de pago).

**Aprobaciones.** Crédito y límite (Ventas propone, Crédito y Cobranza aprueba, Finanzas por encima de un monto), notas de crédito,
quitas, planes de pago, escalamiento a legal, bloqueo de crédito. Ya modelado: `DutyCustomerMaster` vs `DutyCreditApprove`
(`policy/sod.go`) y `finrules/collections.go` (`EscalationLevel`, `IsCreditHold`, `IsLegalEscalation`).

**Controles de auditoría.** Antigüedad conciliada con el mayor; provisión de incobrables con criterio documentado; notas de
crédito autorizadas; aplicación de cobros sin dejar partidas sin identificar; confirmaciones de saldos de clientes.

**Errores típicos.** Pagos sin referencia que no se aplican; complementos de pago no emitidos (el cliente no puede deducir y
reclama); facturas canceladas y reexpedidas con otro folio; disputas no registradas.

**Fricción con IA.** Los correos al cliente son sensibles (relación comercial): el agente redacta, no envía; el tono varía por
cliente; Ventas no quiere que Cobranza «moleste» al cliente clave. Se resuelve con una lista de clientes «solo con visto bueno del
ejecutivo» y borradores aprobados.

**Quick wins semana 1.**
1. *Entrada:* su Excel de antigüedad actual. *Salida:* el mismo Excel con 2 columnas más (Siguiente acción sugerida y Borrador de
   mensaje por cliente) + hoja «Top 20 por riesgo».
2. *Entrada:* CFDI PPD del mes y los complementos de pago recibidos. *Salida:* lista de facturas PPD cobradas sin complemento
   de pago emitido (riesgo fiscal del cliente).
3. *Entrada:* extracto bancario del mes. *Salida:* depósitos sugeridos contra facturas abiertas por monto+referencia, los dudosos aparte.

---

## 4. Cierre mensual y anual

**Ritmo.** Mensual WD−2 a WD+5 (a veces +8 a +10 en grupos con consolidación). Anual: enero a abril (auditoría externa, balanza
ajustada, declaración anual).

**Documentos y plantillas Excel.**
- **Checklist de cierre**: Tarea, Responsable, Fecha límite (WD+n), Dependencia, Estatus, Evidencia (archivo/enlace), Revisó, Fecha
  revisión. Una plantilla publicada tiene 16 controles con responsable, dependencia, fecha y evidencia **[V]** (Simplo, Chile,
  referencia genérica).
- **Balanza de comprobación** (Cuenta, Nombre, Saldo inicial deudor/acreedor, Cargos, Abonos, Saldo final) y **balance general / estado
  de resultados** con plantilla de la empresa (agrupación gerencial distinta de la fiscal).
- **Conciliaciones** (bancos, intercompañía, cuentas puente, inventarios, activo fijo, anticipos): Cuenta, Saldo mayor, Saldo
  auxiliar/banco, Diferencia, Partidas en conciliación (fecha, importe, motivo, antigüedad), Preparó, Revisó.
- **Pólizas de ajuste/provisiones**: Tipo (diario), Número, Fecha, Concepto, Cuenta, Subcuenta/Centro de costos, Cargo, Abono,
  Referencia, UUID. En CONTPAQi existe la «hoja electrónica» de pólizas en Excel (fecha, tipo 1 ingreso/2 egreso/3 diario,
  número, concepto; luego cuenta, cargos, abonos, referencia) **[V]** con reportes de lentitud sobre ~2,000 filas.
- **Variaciones real vs presupuesto vs mes anterior** (Cuenta, Real, Presupuesto, Var $, Var %, Comentario obligatorio sobre umbral).

**Sistemas.** SAP (cierre de periodo, `F.01`, `OB52`, tareas de cierre avanzado), Oracle Close, BlackLine/FloQast/Trintech para
tareas y conciliaciones **[NV]**, Excel como pegamento; CONTPAQi/Aspel en medianos y empresas del grupo.

**Aprobaciones.** Preparador del asiento ≠ revisor ≠ quien cierra el periodo; contralor firma; CFO aprueba estados; asientos
manuales sobre un monto exigen aprobación adicional; asientos de cierre solo con ventana abierta.

**Controles del auditor.** Asientos manuales (con quién, cuándo, soporte), conciliaciones firmadas a tiempo, antigüedad de partidas
en conciliación, provisiones con soporte, cortes (cutoff) de ingresos y gastos, cambio de políticas, cierre de periodo bloqueado,
evidencia de revisión del contralor (SOX/ITGC en cotizadas). Un benchmark de ACCA: el mejor modelo aprobó menos de una cuarta
parte de tareas realistas de cierre, aunque cumplió casi tres cuartas partes de los criterios **[V]**: el cierre no se delega a
ciegas, se prepara y se revisa.

**Errores típicos.** Facturas del mes sin provisionar; intercompañía que no cuadra; tipo de cambio de cierre; asientos duplicados;
partidas antiguas en conciliaciones sin dueño; pólizas descuadradas.

**Fricción con IA.** El controller no cambia su plantilla de checklist ni su catálogo de cuentas; no acepta que «el modelo calcule»
cifras (los totales deben salir de código y de datos del ERP); el auditor externo pregunta quién preparó y quién revisó el asiento
que propuso el agente (no «lo hizo la IA»); cada trimestre cambia una fila de la plantilla y la herramienta se rompe.

**Quick wins semana 1.**
1. *Entrada:* checklist de cierre del mes anterior (su Excel) + fecha del día hábil 1. *Salida:* el mismo checklist con fechas
   calculadas, responsables arrastrados del mes anterior, y recordatorios; el agente marca lo vencido cada mañana.
2. *Entrada:* balanza del mes y del anterior (Excel/CSV del ERP). *Salida:* hoja de variaciones con cuentas que superan umbral
   (% y $), con comentario sugerido que la persona acepta o corrige; los importes son sumas calculadas en código.
3. *Entrada:* extracto bancario + auxiliar de bancos. *Salida:* conciliación con partidas en tránsito y diferencias, en su plantilla.
4. *Entrada:* catálogo de cuentas y balanza (para contabilidad electrónica). *Salida:* validación previa del XML del SAT
   (cuentas sin código agrupador, saldos que no cuadran) **[propuesto; el esquema XML del Anexo 24 es público]**.

---

## 5. Tesorería y bancos

**Ritmo.** Posición de caja diaria (AM), pagos del día, pronóstico de 13 semanas semanal, inversiones y financiamiento mensual.

**Formatos de extracto y pago.**
- **MT940 / MT942 (SWIFT)** y **CAMT.053 / CAMT.052 (ISO 20022 XML)** en bancos internacionales. BBVA indica enviar y recibir estados
  y movimientos del día en formatos MT y XML y MT940 **[V]**.
- **Layouts propios de cada banco en México** (TXT/CSV posicional). Banorte publica «Layout Estado de Cuenta Electrónico Especial Diario»
  (clave de banco, oficina, cuenta, cargo/abono por signo) **[V parcial]**; Santander, BBVA (otros), HSBC, Scotiabank, Citibanamex: **[NV]**,
  no se encontró especificación pública en la búsqueda; se obtiene del cliente.
- **CSV/Excel de portal** (el más común en la práctica: «Descargar movimientos»): Fecha, Fecha valor, Concepto/Descripción, Referencia,
  Cargo, Abono, Saldo; el orden, el formato de fecha (dd/mm/aaaa), los separadores de miles y los acentos varían. **[NV]**
- **España: Norma 43 / Cuaderno 43 (AEB)**: texto secuencial de registros de longitud fija de **80 bytes**, hasta 5 registros
  complementarios de concepto **[V]**; **Cuaderno 34** para órdenes de transferencia **[V]**; SEPA **pain.001/pain.008** **[NV]**.
- **SPEI/CEP** (comprobante electrónico de pago de Banxico) como evidencia de pago **[NV]**.

**Sistemas.** Portales bancarios, SAP Treasury/BCM, Kyriba/GTreasury, Excel con macros, ERP para bancos (CONTPAQi Bancos, SAP FF67/FEBA).

**Aprobaciones.** Firmas mancomunadas con límites por apoderado (A+B para montos altos); pagos recurrentes con plantilla;
transferencias internacionales con doble autorización; límites de inversión por política del consejo.

**Controles.** Segregación entre quien prepara y quien libera; lista de beneficiarios autorizados; conciliación diaria; límites de
sobregiro; confirmaciones bancarias para la auditoría.

**Fricción con IA.** Nadie da acceso de escritura al banco; el dato de saldo debe ser exacto al centavo; el riesgo del fraude de
cuenta cambiada; la información del banco es muy confidencial. Se resuelve con **solo lectura del extracto subido** y propuestas.

**Quick wins semana 1.** (1) *Entrada:* el extracto del banco tal cual (CSV/xlsx/MT940/N43). *Salida:* tabla normalizada +
saldo inicial/final verificado y conciliado con el saldo del propio extracto. (2) *Entrada:* extracto + calendario de pagos del Excel.
*Salida:* pronóstico a 13 semanas editable con supuestos escritos. (3) *Entrada:* extracto de varios días. *Salida:* movimientos
repetidos/atípicos (mismo importe y contraparte, fuera de horario, a una cuenta nueva).

---

## 6. Conciliaciones

Tipos: banco (la más frecuente), intercompañía, proveedores y clientes (estado de cuenta contra auxiliar), cuentas puente
(GR/IR, anticipos), tarjetas corporativas, inventarios, nómina contra bancos.

**Documentos.** Extracto, auxiliar de bancos (Excel del ERP), estado de cuenta de contraparte (PDF/Excel). Plantilla típica: dos
columnas lado a lado (Banco | Libros) con Fecha, Referencia, Importe, Estado (conciliado/en tránsito/no registrado), Folio fiscal
si hay. **[NV]**

**Controles.** Preparada y revisada por personas distintas; fecha de preparación dentro de WD+n; antigüedad de partidas; saldo
conciliado = saldo del mayor.

**Errores típicos.** Fecha de operación vs fecha valor; comisiones e IVA agrupados; depósitos agrupados de varios clientes; mismos
importes de distintos clientes; cheques en tránsito.

**Fricción.** El criterio de emparejamiento es del contador (referencias, tolerancia de días); el modelo «adivina» y a veces se
equivoca en silencio: **el emparejamiento debe ser determinista en código y el modelo solo propone los dudosos**.

**Quick win.** Conciliación con tres capas: exacto (importe+referencia), con tolerancia (importe y ±3 días), dudoso para persona;
entrega en el Excel del cliente.

---

## 7. Impuestos (México y España)

**México.**
- **CFDI 4.0:** emisión, recepción, cancelación (motivo 01/02/03/04, con sustitución y relación 04), complemento de pago 2.0, nómina 1.2,
  carta porte (logística) **[NV sobre versiones]**. Validación contra el SAT: estado del comprobante (vigente/cancelado) por
  servicio de consulta del SAT; **descarga masiva** de recibidos/emitidos con e.firma. **[NV]**: la búsqueda no confirmó los detalles
  del servicio de descarga masiva.
- **Declaraciones:** pagos provisionales (día 17), DIOT, retenciones, anual, DIM (informativas). **[NV parcial]**
- **Contabilidad electrónica:** catálogo con código agrupador (Anexo 24), balanza mensual, pólizas y auxiliares a solicitud
  **[V sobre plazos de catálogo y balanza]**.
- **Proveedores:** 32-D y 69-B (ver 2).
- **Viáticos:** deducibles con CFDI; gastos a más de 50 km del domicilio fiscal; pagos superiores a $2,000 por medios electrónicos
  (transferencia, cheque nominativo, tarjeta); con solo comprobante de transporte, deducción si se paga con tarjeta a nombre de quien
  viaja; hasta 20 % de viáticos sin CFDI con tope de $15,000 anuales pagados con tarjeta (art. 93 XVII LISR); alimentos con topes
  diarios que las fuentes dan distintos ($750 nacional / $1,500 extranjero según una; **confirmar la cifra vigente**) **[V parcial, con
  discrepancia]**.

**España.**
- **Modelos:** 303/390 (IVA), 111/115 (retenciones), 347 (terceros), 349 (intracomunitarias), 200 (sociedades). **[V]** 303/390 plazos
  y exoneración del 347/390 con SII; resto **[NV]**.
- **SII (Suministro Inmediato de Información):** envío casi en tiempo real de libros de facturas **[V que existe y exonera 347/390; plazo de 4 días NV]**.
- **Verifactu:** obligación aplazada a 2027 (sociedades 1-ene-2027, resto 1-jul-2027) **[V]**; afecta a programas de facturación; **no cambia las
  obligaciones del productor de software**. Un agente que genere facturas no es un SIF, pero debe saber a qué sistema se entregan.
- **Facturae/FACe** para B2G **[V]**; B2B electrónica según RD 238/2026 **[V sobre la norma; fechas NV]**.

**Fricción.** Cumplimiento fiscal = **riesgo legal**: el cliente exige que nada se presente solo; el modelo no debe «saber» tasas:
las tasas y plazos vienen de tablas versionadas por país (con fecha de vigencia), no de memoria del modelo. Los plazos y reglas cambian
cada año (RMF y sus modificaciones; en 2026 la 4.ª modificación de la RMF del 30-oct-2026 tocó la regla 2.8.1.6 **[NV]**).

**Quick wins.** (1) Validar formato de RFC/régimen/CP/uso de CFDI de una lista de clientes y proveedores (ya existe, ver abajo).
(2) Cruce de CFDI recibidos contra auxiliar de gastos del mes: faltan en libros / están en libros sin CFDI. (3) Pre-chequeo de DIOT:
conciliar CFDI recibidos contra lo registrado, por tasa. (4) Calendario fiscal del cliente con fechas calculadas por país con aviso.

---

## 8. FP&A, presupuestos y reporting a dirección

**Ritmo.** Forecast mensual; presupuesto anual (3.er-4.º trimestre) con rondas entre departamentos; reporte mensual a dirección y trimestral al
consejo.

**Documentos.** Plantilla Excel de presupuesto por centro de costos: Cuenta/Concepto, Centro de costos, Enero…Diciembre, Total,
Supuesto, Dueño; real vs presupuesto vs forecast; paquete de dirección (PowerPoint/PDF con 5 a 10 láminas: ingresos, EBITDA, flujo,
variaciones principales, riesgos). **[NV]**

**Sistemas.** Anaplan, Planful, SAP BPC/SAC, Oracle EPM, Adaptive, Power BI/Tableau y, sobre todo, **Excel**.

**Aprobaciones.** Presupuesto: dueño del centro de costos → Finanzas → CFO → Consejo; reasignaciones entre partidas con aprobación;
forecast sin aprobación formal pero con versión congelada.

**Controles.** Versiones congeladas, quién cambió qué y cuándo, explicación de variaciones sobre umbral, consistencia entre
paquete de dirección y el cierre contable.

**Fricción con IA.** Dirección odia las cifras «distintas» entre documentos; el modelo redacta bien pero debe tomar cifras de una sola
fuente. Cada departamento entrega presupuesto en su plantilla.

**Quick wins.** (1) *Entrada:* real y presupuesto del mes (Excel) + comentarios del mes anterior. *Salida:* hoja de variaciones y
borrador del comentario ejecutivo de una página; cada cifra enlazada a su celda de origen. (2) Consolidar presupuestos de N
departamentos que entregan en su formato a una plantilla corporativa con lista de lo que falta.

---

## 9. Compras y procurement

### 9.1 Requisiciones y órdenes de compra

**Ritmo.** Requisiciones diarias; aprobación por monto; comité semanal para compras mayores; OC emitidas a diario; revisión de entregas.

**Documentos.** *Requisición:* Folio, Fecha, Solicitante, Departamento, Centro de costos/proyecto, Descripción, Cantidad, Unidad,
Precio estimado, Moneda, Fecha requerida, Justificación, Proveedor sugerido, Presupuesto disponible. *Orden de compra:* No. OC, Proveedor,
Condiciones de pago, Incoterm, Moneda, Líneas (material/servicio, cantidad, precio unitario, IVA, fecha de entrega), Total, Contrato marco
referido. *Comparativo de cotizaciones* (cuadro comparativo): Concepto | Proveedor A | B | C con precio, plazo, condiciones, garantía,
puntuación. **[NV]**

**Sistemas.** SAP MM/S4 (ME51N, ME21N, MIGO, MIRO) con Ariba o Fieldglass; Coupa; Oracle Procurement; Dynamics; Jaggaer; portales
propios; Excel y correo en compras indirectas pequeñas. SAP reporta 30+ agentes especializados y su «Invoicing Assistant»
(captura, duplicados, excepciones, aprobaciones, disputas, fraude) **[V]**; la disponibilidad general de Joule Work y A2A se planeó
para el 4.º trimestre de 2026 **[V como plan del proveedor]**: **los grandes proveedores de ERP traen sus agentes; nuestra ventaja
es gobernar los de todos y los de terceros** (ver CLAUDE.md).

**Aprobaciones.** Matriz de autoridad por monto y categoría: p. ej. jefe de área hasta X, gerente hasta Y, director hasta Z, comité o
CFO por encima; categorías sensibles (TI, legal, consultoría) pasan por el dueño del presupuesto y/o por Legal/Seguridad. **[NV]**
Compra fuera de contrato marco o proveedor único exige justificación.

**Controles.** Segregación: quien solicita ≠ quien aprueba ≠ quien recibe ≠ quien registra la factura ≠ quien paga (en nuestro
`policy/sod.go` hoy solo cubre maestro de proveedor, banco, pago, asientos, crédito de cliente y auditoría de gastos; no hay deberes
de solicitud/aprobación de OC/recepción/registro de factura). No fraccionar compras para evitar umbrales; compra sin OC («compra
posfacturada») es un hallazgo recurrente.

**Errores típicos.** OC creada después de la factura; fraccionamiento de compras; precio distinto al contrato; proveedores duplicados
(mismo RFC con otro nombre); entrega parcial no registrada.

### 9.2 Alta y evaluación de proveedores

**Documentos.** Formato de alta (razón social, RFC/NIF, domicilio, contactos, banco y CLABE/IBAN, régimen, giro), constancia de situación
fiscal, opinión 32-D, identificación del representante, acta constitutiva, carátula bancaria, cuestionario de compliance
(anticorrupción, conflicto de interés, sanciones), referencias, certificaciones. Evaluación periódica con scorecard: calidad,
entrega a tiempo, precio, servicio, cumplimiento (pesos por categoría). **[NV]**

**Controles.** Validar RFC con la constancia; lista 69-B y 32-D (periódica, no solo al alta) **[V]**; sanciones/PEP; confirmar cuenta bancaria
por llamada; segregación del alta y del primer pago. (Ya cubierto: `finrules/fiscal.go`, `finrules/screening.go`, `supplier_bank_change.json`.)

### 9.3 3-way match y contratos marco

**3-way match.** Cada posición de la factura se compara con la OC y con la entrada de mercancía, en precio y cantidad; las **tolerancias**
son límites que fija el administrador, y al superarlas el pago se bloquea (SAP: claves de tolerancia, motivo de bloqueo «R»;
sin entrada de mercancía el match es de 2 vías) **[V]** (documentación SAP, Guru99, masteringsap). Los porcentajes recomendados **[NV]**:
dependen de la política de cada empresa (por ejemplo ±2 % precio, ±5 % cantidad es un valor típico de ejemplo, no una norma).
NetSuite y Concur aplican reglas parecidas con advertencia o bloqueo **[V]**.

**Contratos marco.** Precio y condiciones pactadas por vigencia y volumen; las OC se liberan contra el contrato; alertas de
vencimiento y de consumo del monto.

**Quick wins semana 1.**
1. *Entrada:* OC (PDF/Excel), nota de entrega y factura (XML) de un lote. *Salida:* tabla de match por línea con diferencia de precio
   y cantidad calculada en código, categoría «coincide / dentro de tolerancia / excepción» y motivo; Excel con el formato de CxP.
2. *Entrada:* 3 a 5 cotizaciones (PDF/Excel/correo pegado). *Salida:* cuadro comparativo en **su** plantilla, con TCO (costo total) y lo
   que falta de cada oferta; recomendación con razones, decisión de la persona.
3. *Entrada:* lista de proveedores activos (Excel del ERP). *Salida:* duplicados probables (mismo RFC, nombres similares, misma cuenta
   bancaria), documentos vencidos, proveedores sin compras en 12 meses.
4. *Entrada:* contrato marco (PDF) y OC del trimestre. *Salida:* consumo vs monto, precios fuera de contrato, vencimientos.

### 9.4 Gastos y viáticos

**Ritmo.** Solicitud de viaje antes; comprobación en 5 a 10 días tras el viaje; cierre mensual de tarjetas corporativas.

**Documentos.** Solicitud de anticipo, reporte de gastos (Concur/SAP Concur, Expensya, Excel): Fecha, Concepto, Categoría, Proveedor,
RFC, UUID del CFDI, Subtotal, IVA, Total, Moneda, Forma de pago (tarjeta corporativa/personal/efectivo), Proyecto/centro de costos,
Cumple política (sí/no), Motivo. Estado de cuenta de tarjeta corporativa. **[NV]** Reglas fiscales de viáticos en 7.

**Controles.** Topes de la política por categoría y nivel; duplicados de ticket; fechas fuera del viaje; fines de semana; comercios no
permitidos; CFDI del RFC correcto; cumplimiento de efectivo (> $2,000 no deducible si no es por medio electrónico **[V parcial]**).
Ya existe el flujo `expense_audit.json` con duty `expense_audit`.

**Fricción.** El empleado odia comprobar; Finanzas odia rechazar. **Éxito:** el empleado fotografía/reenvía el ticket y el CFDI y el agente
arma el reporte con política aplicada y pregunta solo lo que falta (empleado nivel 1 de `CLAUDE.md`).

---

## 10. Qué fricciones aparecen y cómo se quitan (síntesis)

| Fricción | Por qué pasa | Cómo se elimina (producto) |
|---|---|---|
| «Tengo que cambiar mi plantilla» | Cada controller tiene su Excel afinado durante años | Importar la plantilla del cliente, **aprender su mapeo** (columnas, filas de totales, hojas) y devolver el resultado **dentro de ese formato**; avisar si la plantilla cambió |
| Doble captura | El agente produce algo que luego hay que teclear | Salidas en el layout de importación del sistema (CONTPAQi, Aspel, SAP LSMW/MIGO, NetSuite CSV) o escritura directa vía MCP con aprobación |
| No confío en las cifras | El modelo «calcula» | Totales y cruces en código; cada cifra con su origen (archivo, hoja, celda) y marca de «calculado en código» vs «redactado por el agente» |
| El auditor pregunta quién lo hizo | Asientos «de la IA» sin responsable | Cada propuesta lleva preparador (persona que lo pidió), revisor distinto y evidencia; exportar el rastro por periodo |
| Segregación de funciones | Un mismo usuario aprueba lo que su agente preparó | `policy/sod.go` ya lo hace para finanzas; extender a compras |
| Cambio de plantilla/formato del banco o de la autoridad | Los formatos cambian cada año | Perfiles de formato versionados + prueba con ejemplos reales del cliente |
| No quieren acceso de escritura | Riesgo de fraude | Solo lectura por defecto; escritura siempre con aprobación y duty |
| Plazos fiscales cambian | RMF/BOE modifican fechas | Tabla de calendario por país con vigencia y fuente, no memoria del modelo |

Evidencia de adopción **[V]**: adopción de agentes en finanzas subió a 41 % en 2026 desde 24 % en 2025 (Zapier, 513 líderes), pero
solo el 30 % de quienes los usan deja que completen más del 60 % de las tareas sin intervención; dos tercios de directores
financieros de mediana empresa piden supervisión humana (Maximor, 100 CFO); IDC/Sage: 64 a 66 % interesados si hay aprobación
humana; BDO: 86 % teme que depender de la IA reduzca el juicio humano en la auditoría; EY ya delegó parte de la prueba de asientos en
agentes con modelo «human-led, agent-operated» (abr-2026). Los despliegues exitosos empiezan por AP, conciliaciones y comparación de
reportes (repetitivo, revisable, basado en reglas).

---

## 11. Qué tenemos hoy (sí / parcial / no)

| Necesidad | Estado | Dónde está / qué falta |
|---|---|---|
| Flujo de cierre de mes con firmas separadas | **Parcial** | `backend/internal/catalog/data/workflows/month_close.json` (checklist, conciliar, ajustes, revisión independiente, firma del contralor, informe). Es plantilla redactada por el modelo; no usa el calendario ni cifras del ERP |
| Equipo «Cierre contable del mes» con semana (día 1, 3, 5) | **Parcial** | `catalog/data/teams/month_close.json` (días 1, 3, 5: close, expense_audit, budget_planning). Fechas fijas, sin día hábil ni festivos |
| Cobranza con escalamiento y aprobación | **Parcial** | `workflows/collections.json`, `finrules/collections.go` (nivel por días/promesas rotas, retención de crédito, escalamiento legal). Sin lectura de CFDI/antigüedad estructurada |
| Alta/cambio de banco de proveedor con verificación | **Sí** | `workflows/supplier_bank_change.json` + `policy/sod.go` (`bank_data`, `bank_verification`, `bank_approval`) |
| Selección de proveedor | **Parcial** | `workflows/supplier_selection.json`; sin tabla comparativa en código |
| Auditoría de gastos | **Parcial** | `workflows/expense_audit.json` + deber `expense_audit` en `policy/sod.go`; sin lector de reportes de Concur ni reglas por país |
| Presupuesto anual por departamento con topes | **Sí** | `backend/internal/procurement/budget.go` (plan anual por meses, árbol), `api/procurement.go`, `api/budget_caps.go`. Ojo: es el presupuesto de **uso de la plataforma**, no el presupuesto financiero del cliente |
| Presupuesto financiero del cliente (planificación) | **Parcial** | `workflows/budget_planning.json` (flujo narrativo); no consolida las plantillas de cada área |
| Segregación de funciones | **Sí para finanzas, no para compras** | `policy/sod.go` (maestro de proveedor, banco, pago, asientos, crédito de cliente, auditoría de gastos). Faltan: solicitar OC / aprobar OC / recibir / registrar factura / pagar |
| Matriz de autoridad (DoA) | **Sí** | `policy/approver.go` (director, dueño de presupuesto, líder, líder superior, persona, posición; sube un nivel si nadie responde). Falta importar la matriz desde Excel |
| Validación de RFC/régimen/CP/uso CFDI (solo formato) | **Sí** | `finrules/fiscal.go` (`ValidateMX`, aviso de que no consulta al SAT), `api/fincontrols.go` (`POST /customers/fiscal`) |
| Lectura de XML de CFDI | **No** | No hay parser; `artifacts/statement_import.go` solo CSV/xlsx; correo sí maneja XML adjunto como archivo genérico (`inboxes/parse.go`) |
| Consulta de estatus de CFDI en el SAT, 69-B, 32-D | **No** | Diseñado como interfaz («sin verificar») en `finrules`; no hay conexión |
| Estado de cuenta bancario | **Parcial** | `artifacts/statement_import.go` (CSV/xlsx, detecta delimitador, coma decimal por idioma, tope 5,000 filas, sin fórmulas). No MT940, CAMT.053, Norma 43 ni layouts de bancos MX; tope 5 MB |
| Estado de resultados desde facturas con cuadre por código | **Sí** | `backend/internal/invoicepnl/pnl.go` + `sheet.go` (centavos enteros, duplicados, moneda sin tipo de cambio a revisión, nunca descarta una factura, genera xlsx de 3 hojas) |
| Plantillas fiscales | **Parcial** | `catalog/data/tax/mx_invoice_example.json`, `es_invoice_example.json`: ejemplos con aviso, no calendario ni tasas versionadas |
| Perfiles ERP | **Parcial** | `backend/internal/erpprofiles/profiles.go`: SAP S/4HANA, NetSuite, Dynamics 365, Odoo (herramientas, campos, eventos, qué es crítico). Faltan CONTPAQi, Aspel, SAP Business One, Oracle Fusion/EBS, Business Central, Sage, A3 |
| Programación recurrente | **Parcial** | `backend/internal/triggers/schedule.go` (cron, zona horaria, reintento seguro); los flujos por departamento no lo usan; no hay «día hábil n» |
| Biblioteca de pedidos con huecos | **Sí** | `backend/internal/requestlib/requestlib.go` (`{{mes}}`, `{{archivo}}`); paquetes en `deptpacks/packs/accounting.json` y `procurement.json` |
| Roles de finanzas y compras | **Sí** | `roles/templates/accounting.json`, `finance_treasury.json`, `procurement.json`, `internal_auditor.json`, `analyst.json` (3-way match descrito como análisis de archivos importados con revisión humana) |
| Importar y exportar la plantilla del cliente | **Parcial** | `officedoc/edit.go` edita xlsx (`set_cell`, `add_row`, `rename_sheet`), `artifacts/export.go` exporta; no hay «aprender el mapeo de mi Excel» |
| Rastro para el auditor | **Parcial/Sí** | `audit`, `sessiontrace`, `evalcenter`; falta paquete exportable por periodo «qué preparó, quién revisó» |
| Datos de ejemplo del sector | **No** | `demodata` no trae CFDI, extractos ni OC de ejemplo para finanzas |

---

## 12. Cambios propuestos (concretos, implementables)

Principios: (a) el número sale de código y datos, el modelo propone y redacta; (b) el resultado se entrega en el formato del cliente;
(c) nada se escribe en un sistema sin aprobación y deber (`duty`); (d) todo texto en pantalla en español sin términos técnicos.

1. **Lector de CFDI 4.0 (XML) y registro de facturas.** Paquete nuevo `backend/internal/cfdi/` (parser con límites, sin entidades
   externas ni DTD; pruebas con muestras). Salida: filas del tipo `invoicepnl.Invoice` y hoja «Registro de facturas» con UUID, RFC,
   régimen, uso, método de pago, impuestos por tasa. Marcas: duplicado por UUID, PPD sin complemento, receptor distinto del RFC de la
   empresa, moneda sin tipo de cambio. Conecta con `invoicepnl/pnl.go` (hoy extrae filas de PDFs con el modelo) y `finrules/fiscal.go`.
2. **Importar la plantilla Excel del cliente y respetarla.** Servicio «Mi plantilla»: se sube un Excel de ejemplo, el sistema detecta
   encabezados, hojas y filas de totales, guarda un mapeo (columna → campo canónico) por departamento y escribe los resultados dentro de ese
   formato con `officedoc/edit.go` (celdas nuevas en columnas añadidas, sin romper fórmulas ni estilos). Si faltan columnas o cambió la
   fila de encabezado, avisa antes de escribir. Archivos: `backend/internal/artifacts/` (nuevo `template_map.go`), `officedoc/`.
3. **Formatos bancarios.** Extender `artifacts/statement_import.go`: MT940, CAMT.053 (XML ISO 20022), Norma 43 (80 bytes), y perfiles
   por banco para CSV/TXT de portal (BBVA, Santander, Banorte, HSBC, Scotiabank, Citibanamex; solicitar muestras anonimizadas al
   cliente piloto porque no hay especificación pública salvo Banorte). Validar saldo inicial + movimientos = saldo final del propio
   archivo. Subir el tope por archivo y filas con paginado.
4. **Conciliación determinista en tres capas.** Nuevo `backend/internal/recon/`: exacto, con tolerancia (importe, ±N días, referencia), dudoso para
   persona; salida en la plantilla del cliente; el modelo solo redacta el motivo de lo dudoso. Reutiliza el tipo `ParsedStatement`.
5. **Calendario de cierre vivo.** Plantilla con tareas relativas al día hábil (WD−2…WD+5), responsables heredados del mes anterior,
   dependencias, calendario de festivos por país, recordatorio diario a quien tiene tareas vencidas y tablero en «Mi departamento».
   Archivos: `catalog/data/workflows/month_close.json` (añadir `due_wd`), `triggers/schedule.go` (disparo por día hábil), `deptpacks`.
   Importable desde el checklist Excel del cliente (cambio 2).
6. **Calendario fiscal por país con vigencia y fuente.** Datos versionados (`catalog/data/tax/calendar_mx.json`, `calendar_es.json`) con fecha
   de vigencia y enlace a la norma; avisos 5 y 1 días antes a responsables; el agente nunca responde un plazo sin citar su fila.
   Marcar como «verificar con tu contador» los que cambian cada año (DIOT, SII).
7. **Compras: deberes de segregación.** Añadir a `policy/sod.go`: `requisition_create`, `po_approve`, `goods_receipt`, `invoice_register`,
   con incompatibilidades (quien recibe ≠ quien registra la factura; quien aprueba la OC ≠ quien solicita; quien registra la factura ≠
   quien aprueba el pago). Usarlas en los pasos de `workflows/supplier_selection.json` y un nuevo `workflows/purchase_to_pay.json`.
8. **3-way match en código con tolerancias de la empresa.** `backend/internal/finrules/threeway.go`: compara líneas OC/recepción/factura,
   tolerancia por categoría configurable (porcentaje y monto), resultado `coincide / dentro de tolerancia / excepción` con motivo; hoja Excel.
   El rol `roles/templates/procurement.json` la llama como herramienta.
9. **Matriz de autoridad importable.** Importar el Excel de la matriz (Rol/Puesto, Tipo de gasto, Monto desde, Monto hasta, Aprobador,
   Aprobador alterno) y convertirla en reglas de `policy/approver.go` y en tramos por categoría; vista previa «¿quién aprobaría esto?»;
   ya existe la explicación de reglas (`api` de reglas de acceso con «explain»).
10. **Perfiles de ERP mexicanos y de España.** Añadir a `erpprofiles/profiles.go`: CONTPAQi (Contabilidad/Bancos/Comercial: importación
    de pólizas, hoja electrónica), Aspel (COI/SAE), SAP Business One, Oracle Fusion/EBS, Business Central, Sage, A3. Donde no haya API
    pública, perfil «archivo»: la salida es el layout de importación (póliza masiva) y no una llamada. **[NV]** que exista API abierta para
    CONTPAQi y Aspel; se requiere confirmar con cada proveedor.
11. **Salida en layouts de importación.** Generar pólizas (Tipo, Número, Fecha, Concepto, Cuenta, Cargo, Abono, Referencia, UUID) como xlsx en el
    formato de la hoja electrónica de CONTPAQi **[V que existe]**, CSV para Aspel/SAP/NetSuite; tope de ~2,000 filas por archivo en CONTPAQi
    (avisar y partir el archivo) **[V como queja de usuario, NV como límite]**.
12. **Validación contra el SAT y listas, como conectores opcionales.** Interfaces que ya prevé `finrules` («sin verificar» por defecto):
    estatus de CFDI, 69-B, 32-D, Declaración de beneficiario controlador; ejecución programada cada mes para proveedores activos (no solo al
    alta, **[V]** recomendación). Credenciales (e.firma) del cliente en la bóveda, nunca del modelo.
13. **Contabilidad electrónica: pre-validación.** Ingerir catálogo y balanza (Excel/CSV del ERP), comprobar código agrupador, saldos y
    descuadres antes de que el cliente los envíe; no los envía. Plazos de la regla 2.8.1.6 en el calendario (cambio 6).
14. **Conciliación de proveedores y de clientes con estado de cuenta de la contraparte.** Un solo componente de emparejamiento (cambio 4) con
    entradas Excel/PDF; salida: carta de diferencias.
15. **Reporte de viáticos con política por país.** Reglas de viáticos MX (más de 50 km, medios electrónicos sobre $2,000, tope de
    alimentos, CFDI) como tabla versionada **[confirmar cifras vigentes]** y España; lector de reportes exportados de Concur/Expensya; flujo
    `expense_audit.json` con lectura estructurada.
16. **Paquete para el auditor.** Exportación por periodo: asientos propuestos (quién pidió, quién revisó, cuándo), conciliaciones, firmas,
    evidencia; enlace a `audit`/`sessiontrace`; plantilla de «solicitud del auditor» (PBC list) que el agente rellena con enlaces.
17. **Cada cifra con su origen.** En chat y en archivos, marcar si una cifra es «calculada en código desde X» o «redactada por el agente»
    y enlazar a archivo/hoja/celda. Prueba automática: ningún total sin origen.
18. **Datos de ejemplo del sector.** `backend/internal/demodata`: 40 CFDI de ejemplo (con duplicado, PPD sin complemento, cancelado), extractos
    de 3 formatos, OC/recepción/factura con diferencias, matriz de autoridad, checklist de cierre; para la prueba en producción con
    `/auth/trial`.
19. **Glosario y rutas de ayuda.** Glosario ES/MX/ES-ES (abajo) accesible desde el asistente: el empleado dice «cierre», «póliza», «CxP», «CFDI»,
    «REP», «DIOT», «OC», «3-way» y el agente responde con su término; evita preguntar «¿qué es un asiento?».
20. **Métricas de éxito por departamento** (abajo) en «Mi departamento»: tiempo de cierre, % conciliado automático, excepciones por
    cada 100 facturas, propuestas aceptadas vs corregidas.
21. **Presupuestos de FP&A: consolidar plantillas de áreas.** Cada área sube su Excel de presupuesto; el sistema usa el mapeo (cambio 2),
    consolida a la plantilla corporativa, lista lo faltante y marca desviaciones; sin tocar `procurement/budget.go` (presupuesto de la
    plataforma).
22. **Factura electrónica España.** Lector de Facturae 3.2.x XML y de formatos B2B previstos por el RD 238/2026 cuando se publiquen sus
    especificaciones; interfaz para FACe (B2G) como conector opcional; calendario de Verifactu (1-ene-2027 / 1-jul-2027) en el calendario fiscal.
23. **Alertas de fraude de proveedor.** Cambios de banco recientes + primer pago + importe atípico → pausa y aprobación reforzada; ya existen
    `supplier_bank_change.json` y los deberes; añadir regla en `fin_controls` y señal en «Te necesitan».
24. **Contratos marco.** Registro de contratos marco (proveedor, vigencia, monto, precios) leído de PDF/Excel; consumo vs monto y alertas;
    OC con precio fuera de contrato se marcan; archivos: nuevo `backend/internal/framework/`, integración con `contract_review.json` de legal.
25. **Entrenamiento por rol.** Guías de cinco minutos por tarea («tu primera conciliación»), con datos de ejemplo (18); medir adopción por persona.

### Tabla priorizada

Impacto: A alto, M medio. Esfuerzo: S pequeño (≤ 1 semana), M mediano (2-4 semanas), L grande (> 1 mes). Archivos: existentes o nuevos.

| # | Cambio | Impacto | Esfuerzo | Archivos principales |
|---|---|---|---|---|
| 1 | Lector de CFDI 4.0 XML + registro de facturas con marcas | A | M | nuevo `backend/internal/cfdi/`, `invoicepnl/pnl.go`, `finrules/fiscal.go` |
| 2 | Importar y respetar la plantilla Excel del cliente (mapeo, escribir en su formato) | A | L | nuevo `artifacts/template_map.go`, `officedoc/edit.go`, `artifacts/export.go` |
| 3 | Formatos bancarios: MT940, CAMT.053, Norma 43, perfiles por banco | A | M | `artifacts/statement_import.go` |
| 4 | Conciliación determinista de 3 capas en la plantilla del cliente | A | M | nuevo `backend/internal/recon/` |
| 5 | Calendario de cierre vivo (día hábil, responsables, recordatorios) | A | M | `workflows/month_close.json`, `triggers/schedule.go`, `deptpacks` |
| 6 | Calendario fiscal MX/ES versionado con fuente y avisos | A | S | `catalog/data/tax/calendar_*.json`, `triggers` |
| 7 | Deberes de segregación de compras (solicitar, aprobar OC, recibir, registrar, pagar) | A | S | `policy/sod.go`, `workflows/supplier_selection.json`, nuevo `purchase_to_pay.json` |
| 8 | 3-way match en código con tolerancias configurables | A | M | nuevo `finrules/threeway.go`, `roles/templates/procurement.json` |
| 9 | Matriz de autoridad importable desde Excel con vista «quién aprobaría» | A | M | `policy/approver.go`, `api` de reglas |
| 10 | Perfiles ERP: CONTPAQi, Aspel, SAP B1, Oracle, Business Central, Sage, A3 | A | M | `erpprofiles/profiles.go` |
| 11 | Salida en layouts de importación (póliza masiva CONTPAQi/Aspel/SAP/NetSuite) | A | M | nuevo `backend/internal/exports/polizas.go` (o `artifacts/`) |
| 12 | Conectores opcionales SAT/listas (estatus CFDI, 69-B, 32-D) con revisión mensual | A | L | `finrules`, `connections/`, `vault` |
| 13 | Pre-validación de contabilidad electrónica (catálogo y balanza) | M | M | nuevo `finrules/contelec.go` |
| 14 | Conciliación de proveedores/clientes contra estado de cuenta de la contraparte | M | S | `recon/` (reutiliza 4) |
| 15 | Viáticos con política por país y lector de reportes de gastos | M | M | `workflows/expense_audit.json`, nuevo `finrules/expenses.go` |
| 16 | Paquete exportable para el auditor por periodo | A | M | `audit`, `sessiontrace`, `compliance` |
| 17 | Cada cifra con su origen (código vs redactado) y enlace a la celda | A | M | `artifacts/`, `chatread`, frontend |
| 18 | Datos de ejemplo del sector (CFDI, extractos, OC, matriz) | A | S | `backend/internal/demodata` |
| 19 | Glosario MX/ES dentro del asistente | M | S | `catalog`, `frontend/src/i18n` |
| 20 | Métricas de éxito por departamento en «Mi departamento» | M | S | `outcomes`, `evalcenter`, frontend |
| 21 | Consolidar presupuestos de FP&A desde plantillas de áreas | M | M | `workflows/budget_planning.json`, mapeo (2) |
| 22 | Facturae/FACe y calendario Verifactu | M | M | nuevo `backend/internal/facturae/` |
| 23 | Alerta reforzada de fraude de proveedor | M | S | `finrules`, `fincontrols`, `needsyou` |
| 24 | Contratos marco: consumo, precios y vencimientos | M | M | nuevo `backend/internal/framework/` |
| 25 | Guías por rol con datos de ejemplo | M | S | `academy` |

Orden de ataque sugerido: **semana 1-2** (6, 7, 18, 19: bajo esfuerzo, preparan la demo y el piloto); **mes 1** (1, 3, 4, 8, 10); **mes 2**
(2, 5, 9, 11, 16, 17); después 12, 13, 15, 21-24.

---

## 13. Glosario (ES-MX / ES-ES)

| Término | Significado corto |
|---|---|
| CFDI | Comprobante Fiscal Digital por Internet (factura electrónica MX); el XML con UUID es el documento válido |
| UUID / Folio fiscal | Identificador único del CFDI asignado por el PAC al timbrar |
| PAC | Proveedor autorizado de certificación que timbra el CFDI |
| PUE / PPD | Pago en una sola exhibición / Pago en parcialidades o diferido (PPD exige complemento de pago) |
| REP / Complemento de pago | CFDI que acredita el pago de una factura PPD |
| DIOT | Declaración informativa de operaciones con terceros (proveedores), día 17 **[V parcial]** |
| Contabilidad electrónica | Catálogo de cuentas con código agrupador y balanza mensual al SAT |
| 32-D | Opinión de cumplimiento de obligaciones fiscales de un contribuyente |
| 69-B / EFOS | Lista de contribuyentes con operaciones presuntamente inexistentes |
| Póliza | Asiento contable en sistemas mexicanos (tipos: ingreso, egreso, diario) |
| Balanza | Balance de comprobación |
| CxP / CxC | Cuentas por pagar / por cobrar |
| OC / Requisición / Nota de entrega | Orden de compra / solicitud interna / constancia de recepción |
| 3-way match | Cruce orden de compra, recepción y factura |
| Cuaderno 43 / Norma 43 | Fichero de extracto bancario de la AEB (España) **[V]** |
| Cuaderno 34 / SEPA pain.001 | Órdenes de transferencia en fichero **[V/NV]** |
| SII | Suministro Inmediato de Información de IVA (AEAT) |
| Modelo 303 / 390 / 347 | IVA periódico / resumen anual / operaciones con terceros |
| Verifactu | Sistema de verificación de facturas de la AEAT; obligatorio desde 2027 **[V]** |
| Facturae / FACe | Formato y punto general de facturas a la Administración (B2G) **[V]** |
| DoA | Matriz de delegación de autoridad (quién aprueba qué por monto) |
| SoD | Segregación de funciones |
| WD+n | Día hábil n después del cierre |
| TCO | Costo total de propiedad |
| Viáticos | Gastos de viaje de trabajo |

---

## 14. Métricas de éxito (por departamento y por persona)

**Finanzas / Contabilidad.**
- Días hábiles de cierre (objetivo: −1 día en el segundo mes).
- % de conciliaciones con emparejamiento automático correcto (verificado por el revisor) y tiempo de revisión por conciliación.
- % de propuestas aceptadas sin cambios / con cambios / rechazadas, con motivo.
- Excepciones detectadas antes de pagar (duplicados, banco cambiado, CFDI cancelado, PPD sin complemento) y su importe.
- Facturas procesadas por persona-semana y tiempo por factura.
- Entregas a tiempo del calendario fiscal (sin multa) y de las conciliaciones.
- Hallazgos del auditor en el periodo (meta: cero por segregación o por soporte ausente).

**Compras.**
- Tiempo de requisición a OC; % de compras con OC previa (no posfacturadas); % de excepciones de 3-way match y días para resolver.
- Ahorro vs contrato marco o vs cotización más cara (solo el comprobable).
- Proveedores duplicados/vencidos detectados.
- Comprobación de viáticos: días a comprobar, % con CFDI correcto a la primera.

**Adopción.** Personas activas por semana por área, % de tareas recurrentes cubiertas por agente, y cuántas veces se corrigió la plantilla importada
(mide la fricción del cambio 2).

---

## 15. Pendientes de verificación (para la próxima ronda)

- Plazo oficial vigente de la DIOT en la RMF 2026 (17 vs último día del mes) y fecha del cambio de plataforma.
- Plazo del SII, fecha del 347 en 2026, plazos mensuales del 303 con SII.
- Fechas del escalonado B2B del RD 238/2026 y la Orden HAC/1028/2026.
- Layouts reales de BBVA, Santander, HSBC, Scotiabank, Citibanamex (pedir muestras al cliente piloto).
- Layout oficial de importación de pólizas de CONTPAQi y de Aspel COI; si existen API abiertas; límites de filas.
- Reglas del servicio de consulta de estatus y de descarga masiva del SAT.
- Topes vigentes de alimentos en viáticos (MX) y reglas de la declaración anual 2026 (fechas).
- Complemento de pago: regla de aceptación del receptor para cancelar (solo un blog lo afirma).
- Tolerancias de 3-way match habituales por industria (ninguna fuente pública dio porcentajes).

---

## Fuentes

Búsquedas hechas el 2026-12-13; los resultados son mayormente blogs y portales comerciales, salvo los marcados «oficial».

- SAT, regla 2.8.1.7 (contiene plazos de la 2.8.1.6; balanza mensual 3 y 5 días; balanza ajustada 20 abril / 22 mayo) (oficial): https://wwwmat.sat.gob.mx/articulo/97859/regla-2.8.1.7
- SAT, Anexo 24 RMF 2026 (contabilidad electrónica) (oficial): https://sdv.com.mx/compendio/anexos-rmf-2026/anexo-24/
- SAT, Anexo 29 RMF 2026 y segunda modificación DOF 6-nov-2026 (códigos de cancelación) (oficial): https://sat.gob.mx/minisitio/NormatividadRMFyRGCE/documentos2026/rmf/anexos/SegundaModificacion_Anexo29_DOF-06112026.pdf
- SAT, esquema de cancelación de CFDI 2026 (oficial): https://www.sat.gob.mx/minisitio/Factura/documentos/Esquema_de_cancelacion_de_CFDI_2026.pdf
- SAT, preguntas frecuentes de cancelación (25-ago-2026) (oficial): https://www.sat.gob.mx/minisitio/Factura/documentos/PreguntasFrecuentes_CancelacionFactura25082026.pdf
- SAT, opinión de cumplimiento 32-D, ficha (oficial): https://www.sat.gob.mx/gobmx/Paginas/ficha_1_cff.html
- EY México, nuevo aplicativo DIOT (feb-2025): https://www.ey.com/es_mx/technical/tax/boletines-fiscales/nuevo-aplicativo-diot
- Siempre al Día, DIOT 2026 (fuente comercial; plazos y plataforma): https://siemprealdia.co/mexico/fiscal/como-diligenciar-la-diot-en-la-nueva-plataforma-del-sat/
- PwC México, RMF 2026: https://www.pwc.com/mx/es/impuestos/archivo/novedades-fiscales/2026/2026-02-resolucion-miscelanea-fiscal-rmf-2026.pdf
- El Contribuyente, balanza ajustada al cierre 2026: https://www.elcontribuyente.mx/2026/11/sat-fija-plazos-para-la-balanza-de-comprobacion-ajustada-al-cierre-2026/
- Sovos, RMF 2026 y cambios en CFDI: https://sovos.com/mx/blog/iva/rmf-2026-cambios-cfdi/
- AEAT, plazos de presentación del IVA (manual 2026): https://sede.agenciatributaria.gob.es/Sede/ayuda/manuales-videos-folletos/manuales-practicos/manual-iva-2026/capitulo-08-gestion-iva/autoliquidaciones-iva/plazos-presentacion.html
- AEAT, modelo 303 (procedimiento G414 / instrucciones 2025): https://www3.agenciatributaria.gob.es/static_files/Sede/Procedimiento_ayuda/G414/Inst_mod_303_2025.pdf
- Cuatrecasas, RDL 15/2025 (aplazamiento de Verifactu): https://www.cuatrecasas.com/es/spain/fiscalidad/art/rdl15-sistemas-informaticos-facturacion-plazo
- Garrigues, retraso de Verifactu: https://www.garrigues.com/es_ES/noticia/retrasa-entrada-vigor-verifactu
- Billin, Verifactu 2027: https://www.billin.net/blog/hacienda-retrasa-verifactu-a-2027/
- Spendesk, factura electrónica B2B (RD 238/2026): https://www.spendesk.com/es/blog/factura-electronica-b2b-obligatoria/
- BOE-A-2026-7295 (RD 238/2026, consolidado): https://boe.es/buscar/epub/2026/BOE-A-2026-7295-consolidado.epub
- BBVA México, Net Cash (MT940, MT y XML): https://www.bbva.mx/empresas/banca-electronica-y-canales/automata.content.netcash.html
- Banorte, layout del estado de cuenta diario: https://www.banorte.com/cms/empresas/tutoriales/pdf/Layout%20Estado%20de%20Cuenta%20diario.pdf
- Cajamar, Cuaderno 43: https://www.cajamar.es/storage/documents/1733/cuaderno-43.pdf
- Laboral Kutxa, información normalizada (registros de 80 bytes): https://laboralkutxa.com/pdf/es/gestion-ficheros/informacion-normalizada.pdf
- CaixaBank, Cuaderno 34: https://caixabank.cat/deployedfiles/empresas/Estaticos/pdf/Transferenciasyficheros/Q34adap.pdf
- Quipu, Norma 43: https://getquipu.com/blog/norma-43/
- ContadorMX, pólizas de Excel a CONTPAQi (hoja electrónica): https://contadormx.com/tutorial-como-enviar-polizas-de-excel-a-contpaqi-facil-y-rapido/
- elconta.mx, pólizas masivas desde XML a CONTPAQi: https://elconta.mx/polizas-masivas-desde-el-xml-a-contpaqi-contabiliza-mucho-mas-rapido/
- Viáticos 2026 (IDC): https://idconline.mx/fiscal-contable/2026/08/26/viaticos-2026-requisitos-para-deducirlos-y-evitar-isr-al-trabajador
- Viáticos, requisitos fiscales básicos (IDC): https://idconline.mx/fiscal-contable/2025/02/26/son-deducibles-los-viaticos-requisitos-fiscales-basicos
- Boletos de avión, deducibilidad (IDC, 18-jun-2026): https://idconline.mx/fiscal-contable/2026/06/18/boletos-de-avion-cuando-son-deducibles-para-una-empresa
- El Contribuyente, restaurantes y viáticos (2024): https://www.elcontribuyente.mx/2024/10/requisitos-clave-para-deducir-consumos-en-restaurantes-y-viaticos/
- Simplo, checklist de cierre mensual: https://simplo.cl/documentos/cierre-contable-mensual/
- Guru99, MIRO (verificación de facturas, tolerancias): https://www.guru99.com/es/how-to-perform-invoice-verification.html
- Mastering SAP, 3-way invoice control: https://masteringsap.com/articles/use-a-three-way-invoice-control-assessment-to-reduce-the-risk-of-fraud-and-money-loss/
- Oracle NetSuite, tolerancias: https://docs.oracle.com/en/cloud/saas/netsuite/ns-online-help/section_4212033610.html
- SAP, Invoicing Assistant (Joule): https://www.sap.com/use-cases/joule-assistant/invoicing-ai
- SAP, Business AI release highlights Q1 2026: https://news.sap.com/2026/04/sap-business-ai-release-highlights-q1-2026/
- ACCA, The agentic shift (2026): https://www.accaglobal.com/content/dam/gb/policy-and-insights/reports/2026/the-agentic-shift.pdf
- BDO, IA en juicios financieros de alto riesgo (2026): https://www.bdo.com/insights/press-releases/bdo-research-ai-moves-into-high-stakes-financial-judgments-raising-the-bar-for-governance
- Journal of Accountancy, agentic AI y confianza de CFO (feb-2026): https://www.journalofaccountancy.com/news/2026/feb/agentic-ai-is-handling-more-finance-work-but-can-cfos-trust-it/
- CFO Dive, supervisión humana (Maximor): https://www.cfodive.com/news/cfos-insist-human-oversight-ai-accounting-study-finds/810786/
- CFO Dive, adopción de agentes en finanzas (Zapier): https://www.cfodive.com/news/finance-teams-ramp-agentic-ai-adoption-zapier-survey/874855/
- Sage/IDC, resumen ejecutivo de IA agéntica: https://www.sage.com/en-us/-/media/files/sagedotcom/us/documents/pdf/cl-int-us-med-agentic-ai-research-executive-brief-tofu-exs.pdf
- AB Magazine (ACCA), agentes en auditoría (ago-2026): https://abmagazine.accaglobal.com/content/abmagazine/global/articles/2026/aug/practice/audit-s-not-so-secret-agents.html
