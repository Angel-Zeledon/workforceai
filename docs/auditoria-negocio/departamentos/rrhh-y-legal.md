# Recursos Humanos y Legal y Cumplimiento: cómo trabajan hoy y cómo conseguir fricción cero (2026-12-13)

Alcance: investigación sin cambios de código. Dos departamentos de un corporativo grande con oficinas y subdepartamentos
(México primero, España después, LatAm donde aplique). Se compara con el código de `main` en `1ec03b47`.

Convenciones de confianza (se usan en todo el documento):
- **[V]** verificado en una fuente de la sección «Fuentes» (casi siempre un despacho, un proveedor o un blog; pocas veces la norma oficial).
- **[CG]** conocimiento general mío, sin fuente abierta en esta sesión. Debe confirmarlo el área jurídica antes de convertirlo en regla del producto.
- **[NV]** no verificado, o las fuentes se contradicen.
- Las cifras de proveedores (Docusign, Harvey, Ironclad, Personio, Genesys) son de parte interesada y se marcan así.

Documentos previos que no se repiten aquí: `2026-12-09-comparativa-lideres-y-logica-por-departamento.md` (ya cubre decisión
sobre personas, datos personales y transparencia salarial UE), `estructura-y-personas.md` (acceso excepcional por caso,
lectura de chats por país), `docs/competitive-review-2026-12-no-tecnicos.md` (redline, playbook, carpeta vigilada,
formularios guiados).

---

## 0. Resumen ejecutivo

1. **Lo que ya tenemos es una buena base de gobierno, no de trabajo.** Decisión sobre personas con firma humana, enmascarado de
   identificadores por oficina, conservación legal, lectura de chats por país, exportación de cumplimiento: son las partes que
   un comité de empresa o un CISO preguntan primero. Lo que no tenemos es el *objeto de trabajo* de cada área: la plantilla
   del contrato de la empresa, el calendario de vencimientos, el archivo de nómina de su proveedor, el expediente del empleado.
2. **Cero fricción en estas dos áreas significa tres cosas distintas:** (a) que el agente trabaje *sobre el archivo y el
   formato que ya usan* (Word con control de cambios, Excel de nómina, PDF de CV), no sobre un chat; (b) que *nada salga ni
   se decida sin la persona que ya firmaba eso*, y que quede quién y por qué; (c) que *el sindicato, el comité o el DPO
   puedan leer en una hoja qué hace cada agente* sin pedir una reunión. De las tres, la (c) es la que más bloquea en España
   y la que menos tenemos.
3. **Las cinco cosas con más valor por esfuerzo:** playbook de cláusulas + redline en Word; calendario de vencimientos y
   renovaciones de contratos con avisos; paquete de transparencia para representantes de los trabajadores (art. 64.4.d ET,
   art. 26(7) AI Act); revisión previa de archivos de nómina (cuadre, no cálculo); casos confidenciales de RR. HH. y
   canal de denuncias con acceso restringido.
4. **Riesgo de producto a evitar:** presentarse como «nómina» o «asesor legal». No timbramos CFDI, no presentamos SUA/RED/Siltra,
   no firmamos. El valor es **preparar, cuadrar, avisar y dejar trazabilidad** en torno al sistema que ya usan (Workday,
   SuccessFactors, Runa, Worky, A3, Meta4, DocuSign, Ironclad, SharePoint).

---

## 1. RECURSOS HUMANOS

### 1.1 Reclutamiento y selección

**Ritmo.** Es por requisición, no por calendario: se abre una vacante cuando hay presupuesto aprobado; el ciclo típico es
publicar, filtrar CV, entrevistas por rondas, oferta, aceptación, verificación de antecedentes y fecha de ingreso. Los picos son
inicio de año (presupuesto aprobado) y después de cierres de bonos [CG]. Reclutamiento masivo (operaciones, tiendas) tiene
volúmenes de cientos de CV por vacante; el corporativo de oficina, decenas.

**Documentos.** CV (PDF, Word, a veces foto escaneada), perfil de LinkedIn, descripción de puesto (DP), requisición (formato
con centro de costos, salario, justificación), guía de entrevista, scorecard, oferta (carta oferta con salario, prestaciones,
fecha), pruebas psicométricas (resultado de un tercero), referencias, estudio socioeconómico/antecedentes en México
(requiere consentimiento y aviso de privacidad) [CG].

**Sistemas.** ATS: Greenhouse, iCIMS, Workday Recruiting, SuccessFactors Recruiting, Taleo, Lever; en LatAm también Bumeran,
Computrabajo, OCC y bolsas internas. Un corporativo suele tener el ATS integrado con el HRIS (Workday/SuccessFactors) y con
firma electrónica para la oferta [CG].

**Quién aprueba.** Presupuesto de plantilla (finanzas/FP&A), requisición (líder de área y RR. HH.), banda salarial (compensaciones),
oferta fuera de banda (dirección de RR. HH.), contrato (legal o formato preaprobado) [CG].

**Normas.**
- AI Act (UE): sistemas de IA para reclutar, filtrar, evaluar candidatos, asignar tareas, vigilar y evaluar desempeño, o decidir
  promociones y despidos son de alto riesgo (anexo III, empleo) [V: DLA Piper, Morgan Lewis]. Fecha de aplicación: varias fuentes
  hablan de **2 de diciembre de 2027** para sistemas autónomos del anexo III por el paquete Ómnibus digital; una fuente se
  contradice sobre si ya está en vigor [NV, ver Fuentes]. El art. 26(7) (el empleador informa a representantes y a las
  personas afectadas antes de usar un sistema de alto riesgo en el trabajo) se considera vigente aunque se pospongan fechas
  [V: Freshfields, análisis de 2026; no leí el texto del Reglamento].
- RGPD art. 22: decisión solo automatizada sobre una persona necesita excepción; la guía del Ministerio de Trabajo español
  entiende que «intervención humana significativa» exige que una persona con competencia y autoridad valore toda la
  información en cada decisión [V: Garrigues].
- EE. UU. como señal: *Mobley v. Workday* (N.D. Cal., 3:23-cv-00770) sigue adelante como acción colectiva por edad; resoluciones
  de 2026 admiten reclamaciones de impacto dispar y añaden reclamaciones estatales, y los comentaristas leen que alcanza
  también al proveedor [V: Bloomberg Law, HR Dive, Fisher Phillips; solo pleadings, no fondo]. Útil como argumento de compras:
  «el sesgo del filtro lo paga quien lo usa».
- Directiva UE 2023/970 de transparencia salarial: ya en la comparativa anterior (rango salarial, sin preguntar salario anterior).
- México: no discriminar en ofertas (LFT, art. 3 y 133) [CG]; datos del candidato: aviso de privacidad y la nueva LFPDPPP
  (publicada el 20-03-2025, vigente desde el 21-03-2025; autoridad: Secretaría Anticorrupción y Buen Gobierno) [V: EY, Baker McKenzie, KPMG].

**Fricciones con IA.** (1) Miedo del reclutador a que «la IA lo reemplace» y miedo del candidato a un filtro opaco. (2) Sesgo y
responsabilidad legal (Mobley). (3) Confidencialidad: el CV tiene CURP/NSS/foto/edad. (4) El hiring manager quiere «el top 5», no
una explicación. Lo que reduce la fricción en despliegues exitosos: IA que *ordena y resume pero la decisión de avanzar o
descartar es de una persona que deja el motivo*; la prueba de valor inmediato en la primera semana; y campeones entre los pares
[V: Gartner abstract mar-2026, SHRM/Deloitte sobre redes de campeones, Personio; todos de opinión, no medición].

**Quick wins semana 1.**
| Entrada | Salida | Quién aprueba |
|---|---|---|
| 1 DP existente (Word/PDF) + banda salarial | DP con lenguaje neutro, rango visible donde aplique, sin requisitos discriminatorios; lista de cambios respecto al original | El hiring manager |
| 30–200 CV en PDF + la DP + criterios definidos por el líder | Tabla (Excel) con evidencia citada por criterio, sin puntaje total ni «descartar»; los candidatos con CV ilegible o escaneado van aparte | La persona de RR. HH. avanza o descarta con motivo (ya existe la firma humana) |
| Guía de entrevista + competencias | Guía con preguntas, rúbrica y lista de preguntas prohibidas | Reclutador |
| Carta oferta de la empresa (Word) + datos de la persona | Oferta rellenada **sobre su plantilla**, con cambios marcados y campos fuera de banda resaltados | RR. HH. y, si sale de banda, compensaciones |

### 1.2 Onboarding y offboarding

**Ritmo.** Ingreso: el trámite se concentra entre la firma y el día 1 (alta en IMSS en México dentro de los 5 días hábiles
posteriores al ingreso [CG]; en España el alta en la Seguridad Social es **previa** al inicio de la prestación, y el contrato se
comunica a SEPE por Contrat@ en un plazo corto [CG, no verificado, mi búsqueda no lo encontró]). Fin de mes: altas y bajas
alimentan la nómina. Baja: finiquito/liquidación (México: finiquito, y en despido, indemnización; ratificación ante autoridad
cuando aplica [CG]) y cierre de accesos el mismo día.

**Documentos.** Contrato individual, aviso de privacidad, carta de aceptación, CURP, RFC, constancia de situación fiscal,
comprobante de domicilio, INE, acta de nacimiento, CLABE, número de seguro social, examen médico, reglamento interior de trabajo,
política de uso de IA y de datos [CG]. España: DNI/NIE, nº de afiliación, IBAN, modelo 145 (retenciones IRPF), contrato y
anexos [CG]. Baja: carta de renuncia o aviso de terminación, finiquito, constancia de baja, certificado de empresa (España),
devolución de equipo, acta de entrega [CG].

**Sistemas.** Workday/SuccessFactors/BambooHR/Factorial/Personio/Runa/Worky para el expediente; ServiceNow o Jira para el
trabajo de TI (equipos, accesos); firma electrónica para contratos. Lo que ya tenemos como plantilla de flujo:
`employee_onboarding.json` (preparar, equipo, nómina, aprobación humana de la nómina, documentos, primera semana).

**Quién aprueba.** Alta en nómina (RR. HH. + nómina), contrato (legal o formato ya aprobado), accesos (TI + jefe), baja
(RR. HH. + legal si es despido, jurídico laboral siempre) [CG].

**Fricciones.** El empleado nuevo comparte documentos personales por correo; RR. HH. no quiere que pasen por un modelo; TI
exige accesos mínimos. El **offboarding** es donde hay más riesgo (despido mal documentado, exempleado con acceso) y
**no tenemos flujo** (verificado: sin coincidencias de «offboarding»/«finiquito» en `backend/internal/catalog`, `roles`, `projects`).

**Quick wins.**
| Entrada | Salida |
|---|---|
| Expediente de nuevo ingreso en una carpeta (INE, CURP, RFC, constancia, CLABE) | Lista de qué falta y qué está vencido o ilegible, **sin copiar los números al texto del agente** (modo de identificadores en `piimode`); correo de recordatorio al empleado en borrador |
| Fecha de ingreso + puesto | Cronograma del primer día/semana/mes con responsables y recordatorios a TI, jefe, nómina |
| Aviso de baja + fecha | Lista de cierre (accesos, equipo, finiquito, pendientes) y borrador del cálculo del finiquito **para que lo verifique nómina**, no para pagar |

### 1.3 Nómina — México

**Ritmo y calendario.** Periodos semanales, catorcenales, quincenales o mensuales; la mayoría de los corporativos pagan
**quincenal** (corte el 15 y el último día) [CG]. Cada periodo: incidencias (faltas, incapacidades, horas extra, bonos,
préstamos), pre-nómina, revisión, dispersión bancaria y **CFDI de nómina** (complemento de nómina 1.2) timbrado a través de un
PAC [CG; las fuentes abiertas que recuperé no lo detallan]. Obligaciones periódicas:
- **IMSS cuotas obrero-patronales: el plazo vence el día 17 del mes siguiente** (art. 39 LSS); las ordinarias se pagan por mes
  y las de **Infonavit y retiro, cesantía y vejez por bimestre** [V: SDV, Siempre al Día, IDC Online]. Fechas 2026 por bimestre:
  17 de marzo, 18 de mayo, y para mayo–junio el 17 o el 20 de julio según la fuente [NV]. Se calcula en **SUA**, se sube a
  **SIPARE** y se paga con línea de captura [V].
- UMA diaria 2026: $117.31; tope del salario base de cotización: 25 UMA [V: SDV].
- **ICSOE (IMSS) y SISUB (Infonavit):** informativas **cuatrimestrales** para quien subcontrata servicios especializados o es REPSE; se presentan hasta el
  **17 de enero, mayo y septiembre** (o el día hábil siguiente) [V: Praxium, Mondaq, IMSS]. Multa citada: 500 a 2,000 UMA [V: un
  blog; NV].
- **Aguinaldo**: a más tardar el 20 de diciembre (LFT art. 87, mínimo 15 días) [CG]. **PTU**: 10 % de la utilidad fiscal, se paga
  dentro de los 60 días siguientes a la declaración anual (30 de mayo para personas morales) [CG]. **Prima vacacional** y
  **vacaciones** (12 días mínimo desde el primer año tras la reforma de 2022, vigentes en 2023) [CG].
- **ISR retenido** y **ISN** (estatal; p. ej. CDMX 4 % desde 2025 según un blog [NV]); declaración mensual de retenciones
  el 17 de cada mes [V: calendario general].
- **Declaración anual de sueldos** y constancias: la constancia de sueldos pasa a ser el CFDI de nómina [CG].
- **Reducción de jornada a 40 horas:** reforma al art. 123 publicada en el DOF el 3 de marzo de 2026; **48 h en 2026, 46 en 2027, 44
  en 2028, 42 en 2029 y 40 en 2030**; arranca el 1 de enero de 2027; no puede bajar salarios ni prestaciones; falta ajuste de ley
  secundaria y hay discrepancia sobre el régimen de horas extra [V: Cuatrecasas, Infobae, EY; ley secundaria NV]. **Es una novedad
  de 2027 que toca nómina, turnos y horas extra de todos los clientes de México.**
- **NOM-035 (riesgo psicosocial) y REPSE** (servicios especializados): ver 1.8 y 2.7.

**Documentos de nómina (columnas típicas).** El archivo que RR. HH. y nómina se pasan cada periodo es un Excel o CSV con:
número de empleado, nombre, RFC, CURP, NSS, centro de costos, puesto, fecha de ingreso, salario diario, salario diario integrado
(SDI), días trabajados, faltas, incapacidades (folio), horas extra dobles/triples, bonos, comisiones, vales, fondo de ahorro,
préstamos, descuentos (Infonavit, FONACOT, pensión alimenticia), percepciones, deducciones, ISR, subsidio, IMSS obrero, neto,
CLABE, banco [CG; es el esquema común, la columna exacta depende del proveedor].

**Sistemas.** Runa, Worky, Nomipaq/CONTPAQi Nóminas, ADP, SAP SuccessFactors Employee Central Payroll, Workday Payroll, Meta4,
ASPEL NOI [CG]. El corporativo grande tiene el cálculo en el sistema y **un Excel de conciliación** donde hacen revisiones.

**Quién aprueba.** Nómina calcula, RR. HH. valida, finanzas autoriza la dispersión, tesorería paga; **quien captura no autoriza el pago**
(segregación de funciones) [CG].

**Fricciones.** (1) El archivo trae los identificadores que `piimode` oculta por defecto: hay que habilitar el modo permisivo para
nómina o el agente no puede cuadrar nada. (2) Confidencialidad del salario: lo ve poca gente. (3) Un error en la dispersión es
irreversible: el área no tolera «casi correcto». **Posicionamiento seguro: el agente no calcula la nómina, la *revisa*.**

**Quick wins.**
| Entrada | Salida | Control |
|---|---|---|
| Archivo de nómina del periodo + el del anterior | Lista de **diferencias**: altas/bajas, variaciones de neto > X %, empleados sin CLABE o con CLABE inválida (18 dígitos y dígito de control), RFC o CURP con formato inválido, salarios bajo mínimo, duplicados, incapacidades sin folio, SDI sobre tope de 25 UMA | La persona de nómina marca cada excepción como resuelta; nada se modifica en el archivo original |
| Archivo de nómina + incidencias | Cuadre percepciones − deducciones = neto por fila y total contra el total del CFDI/dispersión | Resultado con sus fuentes (archivo, hoja, filas) |
| Calendario | Recordatorios con fecha: cierre de incidencias, 17 de cada mes (IMSS, ISR), 17 de ene/may/sep (ICSOE/SISUB), 20 de diciembre (aguinaldo) | Propone, no ejecuta |

### 1.4 Nómina — España

**Ritmo.** Nómina mensual (12 o 14 pagas, o 12 con pagas prorrateadas) [CG].
- **Seguridad Social (RED Directo / Siltra):** la **presentación** de la liquidación vence a las 23:59 del penúltimo día natural
  del mes y el **pago** el último día natural; hay recargo si se paga después (10 % en el primer mes, 20 % desde el segundo en un
  resumen oficial; versiones distintas de la misma página) [V: administracion.gob.es; recargos NV].
- **IRPF:** modelo 111 trimestral (en abril, julio, octubre y enero, hasta el día 20) y **modelo 190** resumen anual en enero
  (con cambios aplicables al ejercicio 2025) [V parcial: fuentes de terceros discrepan en el día exacto; confirmar con el calendario de la AEAT 2026].
- **Registro de jornada:** obligatorio desde 2019 (art. 34.9 ET) en cualquier formato; el real decreto que lo hace **digital** y
  con trazabilidad **no está publicado en el BOE en diciembre de 2026**; la reducción a 37,5 horas **no se ha consolidado** [V:
  Cuatrecasas, HSF Kramer; blogs de proveedores de fichaje se contradicen: NV].
- **Contratos:** comunicación al SEPE (Contrat@) y registro en el sistema; convenios colectivos (REGCON) [CG, no verificado].
- **Planes de igualdad y registro retributivo** (50+ empleados), **cuota de discapacidad del 2 %** (50+), **canal de denuncias**
  (50+, Ley 2/2023) [CG para igualdad y discapacidad; V para el canal].

**Sistemas.** A3 Nómina (Wolters Kluwer), Meta4/PeopleNet, SAP, Sage, Factorial, Personio, Cegid, Woffu para fichaje [CG].
**Gestorías laborales** hacen la nómina de muchas medianas empresas (no de un gran corporativo) [CG].

**Fricciones.** El **convenio colectivo** decide plus, antigüedad, categorías, jornada y vacaciones; sin el convenio correcto el
agente se equivoca. Hay cientos de convenios sectoriales y de empresa. Se resuelve con un archivo del convenio aplicable
**aprobado por RR. HH.** y citado por cláusula, no con el conocimiento del modelo.

**Quick wins.** Mismos controles de archivo que en México adaptados (IBAN válido, NSS de 12 dígitos, base de cotización entre
mínimo y máximo del grupo, IRPF a cero sin motivo); cuadre contra el fichero de bases de Siltra (FAN/CRA son nombres de ficheros de
la liquidación: usar con cuidado [NV]); recordatorios 20 de abril/julio/octubre/enero (111) y penúltimo/último día del mes.

### 1.5 Evaluación de desempeño, formación y compensación

**Ritmo.** Ciclo anual (objetivos en enero, medio año en junio–julio, cierre y calibración en noviembre–febrero, revisión salarial
en marzo–abril o en enero según la compañía) [CG]. Formación: plan anual con horas obligatorias (seguridad, NOM-035 y PLD en
México; prevención y protección de datos en España) [CG].

**Documentos.** Autoevaluación, evaluación del jefe, evaluación 360, matriz 9-box, acta de calibración, plan de desarrollo,
carta de aumento o de bono, matriz de capacitación.

**Sistemas.** Workday, SuccessFactors Performance & Goals, Lattice, Culture Amp, Factorial Performance, Cornerstone, SAP
SuccessFactors Learning, Degreed, plataformas LMS [CG].

**Normas.** Evaluar desempeño con IA es alto riesgo (AI Act anexo III) [V]. Una calificación que decide un bono o un aumento es
decisión sobre una persona: **ya la cubre `application/peopledecision.go` (categoría `performance`)**.

**Fricciones.** El miedo al «jefe espía»: un agente que resume el trabajo de una persona se vive como vigilancia. En Alemania el
comité de empresa puede imponer cese de herramientas capaces de vigilar (BetrVG §87(1) nº 6; ya en `estructura-y-personas.md`).
En España el comité tiene derecho de información y consulta (ver 1.7).

**Quick wins.** Resumen de feedback 360 anonimizado con umbral mínimo de respondientes; borrador de plan de desarrollo a partir
de la matriz de competencias; matriz de formación vencida (quién debe NOM-035/PLD/RGPD) con recordatorios. Nunca puntaje ni
ranking propuestos sin firma humana.

### 1.6 Relaciones laborales, comités y sindicatos

**Ritmo.** Negociación del contrato colectivo (México: revisión salarial anual y revisión integral cada dos años [CG]; España:
convenio con vigencia pactada y comisiones paritarias), reuniones del comité de empresa o del comité de seguridad e higiene,
procesos disciplinarios y conciliación previa.

**Normas.**
- España: art. 64.4.d ET (Real Decreto-ley 9/2021, «ley rider»): el comité de empresa tiene derecho a ser informado de **los
  parámetros, reglas e instrucciones** en que se basan los algoritmos o sistemas de IA que afectan a decisiones que pueden incidir
  en las condiciones de trabajo, incluido el acceso al empleo y el mantenimiento, y la elaboración de perfiles [V: Garrigues,
  Cuatrecasas]. La **Guía del Ministerio de Trabajo (junio de 2022)** [V: Garrigues] pide informar: qué tecnología y en qué decisiones;
  si es de caja negra o de aprendizaje continuo; el producto y su certificación; el grado de intervención humana cualificada; perfiles
  y variables, su ponderación, reglas, datos de entrenamiento, métricas de precisión o error y auditorías de impacto; consecuencias
  para la persona y para la igualdad entre mujeres y hombres. **No exige el código fuente** [V: Cuatrecasas]. La guía interpreta
  además que la empresa debe **consultar** (art. 64.5 ET) la introducción del algoritmo, y que la información debe darse **antes** de
  usarlo y ante cualquier cambio de variables o parámetros [V: Garrigues]. Una sentencia reciente reconoce vulneración de libertad
  sindical por no responder a delegados sobre un algoritmo [V: Cuatrecasas, un caso].
- El **V AENC** (acuerdo nacional de empleo y negociación colectiva, 2023) recomienda dar a la representación información «transparente
  y comprensible» sobre IA en procesos de RR. HH. [V]; si se renovó con un VI AENC y con qué texto: **NV**.
- Ley 15/2022 de igualdad de trato (art. 23, sesgos en algoritmos) [CG].
- México: contratos colectivos con legitimación y registro ante el Centro Federal de Conciliación y Registro Laboral (reforma de
  2019) [CG]; el sindicato y el patrón negocian condiciones, y una herramienta que mide productividad entra en el ámbito del
  reglamento interior de trabajo y de la NOM-037 sobre teletrabajo [CG].
- Alemania/UE: ya en `estructura-y-personas.md`.

**Fricción.** Es la que más tiempo hace perder. Los equipos de RR. HH. no saben qué contestar si el comité pregunta «¿qué datos
usa, quién lo ve, quién decide?». Lo que lo desatasca: **un documento de una o dos hojas por agente, firmado por Legal, que el
comité puede leer sin reunión**, y una vía para que el comité reciba avisos de cambios. Ver cambio C-03.

### 1.7 Expedientes de personal y casos laborales

**Documentos.** Expediente único por empleado (contrato, anexos, evaluaciones, amonestaciones, incapacidades, nómina). Casos:
acoso, discriminación, denuncia, investigación disciplinaria, demanda laboral.

**Normas.** Datos sensibles de salud (incapacidades, diagnósticos) con tratamiento reforzado (LFPDPPP 2025 y RGPD art. 9) [CG
para el RGPD; V para la fecha de la ley mexicana]. Conservación mínima de expedientes (México: 5 años en general para
documentos laborales [CG]; España: nóminas 4 años, registro de jornada 4 años [CG parcialmente]) y **conservación legal** cuando hay litigio.

**Fricciones.** Un caso de acoso o una investigación tiene que ser visible solo para su instructor; el líder del departamento no
lo debe ver aunque vea el resto de su oficina. Hoy, la oficina es la frontera de privacidad y el acceso excepcional por caso está
en el documento `estructura-y-personas.md` como cambio propuesto, no implementado.

**Quick wins.** Resumen de un expediente con documentos faltantes y vencidos (exámenes médicos, contratos temporales por vencer);
cronología de un caso a partir de documentos que la persona sube; borrador de acta. Todo en un caso confidencial (C-06).

### 1.8 Cumplimiento laboral propio de México (calendario)

NOM-035-STPS-2018: política, identificación de trabajadores expuestos a acontecimientos traumáticos severos, medidas de prevención;
evaluación de factores de riesgo psicosocial cuando hay más de 15 trabajadores (guía I, II, III según el tamaño) [V parcial: STPS
guía, Fisher Phillips; el umbral por tamaño lo cita una fuente, confirmar]. La norma **no obliga a un instrumento psicológico
específico** [V: guía STPS]. Multas citadas: 250 a 5,000 UMA (art. 994 LFT) [V: un despacho; NV]. NOM-037 (teletrabajo), NOM-036
(ergonomía), y capacitación y adiestramiento: constancias DC-3 [CG].

---

## 2. LEGAL Y CUMPLIMIENTO

### 2.1 Contratos: revisión, negociación, firma, repositorio y vencimientos

**Ritmo.** Es de flujo continuo con picos de fin de trimestre (ventas) y de renovación (proveedores, arrendamientos, licencias).
La carga se reparte entre **NDAs y contratos estándar** (volumen alto, riesgo bajo), **MSAs y contratos con clientes** (negociación),
**contratos con proveedores** (compras) y **laborales** (RR. HH.). Los vencimientos y renovaciones automáticas son la causa clásica
de pérdidas: un contrato se renueva solo por falta de aviso a tiempo [CG].

**Documentos.** NDA, MSA, SOW, órdenes de compra, contratos de arrendamiento, de licencia, de servicios, de distribución, laborales,
poderes; **playbook** (posturas aceptables, alternativas y escalamiento por cláusula), matriz de aprobaciones, plantillas
preaprobadas, actas y registro de obligaciones.

**Sistemas.** **CLM:** Ironclad, Icertis, DocuSign CLM, Agiloft, Conga, ContractPodAi, SpotDraft; **firma:** DocuSign, Adobe Sign,
Firmamex y otros PSC en México; **repositorio:** SharePoint/OneDrive, iManage, NetDocuments; **IA legal:** Harvey, Spellbook, Luminance,
Thomson Reuters CoCounsel, Claude/Cowork [V para existencia; CG para el uso por corporativos de LatAm: en México y España muchos aún
trabajan en Word, correo y SharePoint].

**Quién aprueba.** Playbook: el director jurídico. Contratos dentro del playbook: el abogado o incluso el solicitante en
autoservicio; fuera del playbook: el jurídico, y sobre un importe: finanzas y/o dirección (matriz de poderes); firma: el
**apoderado** con facultades suficientes [CG].

**Normas.**
- **México:** el contrato electrónico y la firma electrónica tienen reconocimiento en el Código de Comercio (art. 89 y siguientes) y
  en la Ley de Firma Electrónica Avanzada; la firma electrónica simple y la avanzada (p. ej. la e.firma del SAT) tienen alcance
  probatorio distinto, y **no todo documento necesita una constancia NOM-151** (conservación de mensajes de datos con un prestador
  acreditado), pero la constancia da fecha cierta e integridad [V: Docusign, Sovos, IDC Online; casi todo de proveedores; confirmar
  con el jurídico]. Pemex hizo obligatoria la firma electrónica en sus contratos desde 2022 [V: Sovos; parte interesada].
- **España:** Reglamento eIDAS (firma electrónica simple, avanzada y cualificada) [CG].
- **Privilegio:** lo que se pone en un chat con la abogada es información confidencial y, en muchos países, privilegiada. Nuestro
  `legal.json` ya declara `sensitive_data: ["legal_privilege"]` [V: código].

**Fricciones con IA.** (1) **Exactitud y verificación**: el abogado necesita ver la cláusula original y la fuente, no un resumen
[V: Docusign sobre la exactitud como primera prueba; parte interesada]. (2) **Control de cambios**: si el agente reescribe un Word sin
marcar los cambios, el abogado pierde la confianza el primer día. (3) **Playbook**: sin playbook el agente opina por su cuenta;
con playbook ayuda a revisar y no reemplaza [V: Ironclad; parte interesada]. (4) **Confidencialidad entre áreas**: un contrato con
un cliente no debe salir en una búsqueda de otro departamento. (5) **Responsabilidad profesional**: el abogado firma, no el modelo.
Cifras de proveedor (no independientes): 37 % de tiempo ahorrado en revisión y evaluación de riesgos, 13 % de equipos usando
agentes en el ciclo del contrato, 92 % de profesionales con algún uso de IA [V: Docusign/Deloitte, Ironclad 2026; NV como medición].
Un ejemplo de despliegue estructurado: Ironclad exige dueños, plazos, capacitación obligatoria, una «carta de IA» que define dónde
la persona sigue siendo responsable y revisión trimestral del playbook por un comité [V: Ironclad, parte interesada].

**Quick wins semana 1.**
| Entrada | Salida | Control |
|---|---|---|
| NDA recibido de la contraparte (Word/PDF) + el NDA tipo de la empresa | Tabla cláusula por cláusula contra el NDA tipo: coincide / difiere / falta, con la cita literal y la página; **semáforo** y **propuesta de redacción** como control de cambios | El abogado acepta o rechaza cada cambio |
| 20 contratos vigentes en una carpeta (PDF) | Tabla de **fechas clave**: partes, objeto, vigencia, renovación automática, plazo de preaviso, importe, ley y fuero, firma; las dudas marcadas con su fuente | El abogado corrige la tabla (se vuelve el repositorio) |
| La tabla anterior | **Calendario de vencimientos**: lista de los que vencen o se renuevan en 90 días, con **la fecha límite de aviso** (vencimiento menos preaviso) y un recordatorio al responsable | Aviso al responsable del contrato |
| Playbook en Word del equipo | Playbook estructurado (cláusula, postura, alternativa, escalamiento) con las citas a su fuente | Aprueba el director jurídico |

### 2.2 Poderes, sociedades y gobierno corporativo

**Ritmo.** Anual (asamblea ordinaria dentro de los cuatro meses posteriores al cierre en México, aprobación de cuentas en España en
los seis primeros meses, depósito de cuentas) [CG, no verificado]; por evento (cambio de administrador, aumento de capital,
otorgamiento o revocación de poderes).

**Documentos.** Escrituras y estatutos, **poderes notariales** (pleitos y cobranzas, actos de administración, actos de dominio;
revocaciones), libros de actas y de socios, actas de asamblea y de consejo, registro de beneficiario controlador, certificados
de existencia, constancias de situación fiscal [CG].

**Sistemas.** Diligent Boards/Entities, BoardEffect, Athennian, hojas de Excel y carpetas en SharePoint; en México, notaría y
Registro Público de Comercio; en España, Registro Mercantil [CG].

**Aprobaciones.** Consejo y asamblea; el secretario del consejo y el director jurídico [CG].

**Fricción.** La matriz de poderes (quién puede firmar qué y hasta cuánto) es la fuente de verdad para decidir **quién firma un
contrato**. Hoy nuestra matriz de aprobaciones por importe vive en el servidor (`policy/governance.go`), pero no está ligada al
**poder notarial** real de la persona.

**Quick wins.** Tabla de poderes vigentes por apoderado y límite, con vencimientos y fecha de revocación; lista de actas
pendientes; calendario societario.

### 2.3 Litigios y requerimientos

**Ritmo.** Los plazos procesales mandan (días hábiles, notificaciones por boletín o por LexNET en España) [CG]. Un requerimiento de
autoridad (SAT, UIF, STPS, AEPD) tiene plazo corto. La **conservación legal** debe empezar en cuanto hay expectativa de litigio.

**Documentos.** Demanda, contestación, pruebas, acuerdos, sentencia, expediente del despacho externo, bitácora de plazos,
reserva contable (provisión). Sistemas: gestores de expedientes (Lex Machina no aplica en LatAm), hojas de Excel, el despacho externo.

**Fricciones.** Confidencialidad estricta; el despacho externo tiene su propio sistema; nada se puede perder. **Aquí ya tenemos
mucho:** conservación legal (`legalhold`), exportación de cumplimiento (`compliance`), bitácora a prueba de manipulación (`audit/chain.go`).

**Quick wins.** Cronología del expediente a partir de documentos; **calendario de plazos** con aviso; resumen para dirección con
exposición económica a partir de la bitácora que el jurídico alimenta; búsqueda y exportación por caso.

### 2.4 Privacidad y protección de datos

**Normas.**
- México: nueva **LFPDPPP** vigente desde el 21 de marzo de 2025, deroga la de 2010, y las funciones del INAI pasan a la
  **Secretaría Anticorrupción y Buen Gobierno** [V: EY, Baker McKenzie, KPMG, Hogan Lovells]. Detalle de cambios en aviso, derechos
  ARCO y transferencias: **NV** (no leí el texto).
- España/UE: RGPD, LOPDGDD; la AEPD; la evaluación de impacto cuando se trata a gran escala o con perfiles; **registro de
  actividades de tratamiento**; DPO [CG]. AI Act: alfabetización en IA (art. 4) y alto riesgo en empleo [V parcialmente].
- Privacidad como pregunta de compras: ver `docs/seguridad-datos-y-retencion.md` (retención cero en OpenAI con `store: false`;
  Anthropic por contrato; versión del 2026-12 revisada por mí solo en las líneas citadas).

**Fricción.** El DPO pide el **registro de tratamientos** de cada agente: qué datos, para qué, base legal, destinatarios (el
modelo y su proveedor), plazo de conservación y transferencias internacionales. Hoy no lo producimos.

**Quick wins.** Generar el borrador del registro de tratamientos y de la evaluación de impacto de cada agente a partir de su ficha
(datos, herramientas, conexiones, retención); responder una solicitud ARCO/DSAR con la lista de dónde hay datos de la persona (sin
enviarla).

### 2.5 Compliance penal, canal de denuncias y ética

**Normas.**
- España **Ley 2/2023**: canal interno obligatorio desde **50 trabajadores**; acuse de recibo a los **7 días naturales**; respuesta
  en **máximo 3 meses**, ampliable otros 3 con motivo; **responsable del sistema** independiente; confidencialidad y prohibición de
  represalias; multas para personas jurídicas hasta 1.000.000 € [V: AEPD, Legiscope, Legalitas; sanción NV]. Responsabilidad penal de la
  persona jurídica (art. 31 bis del Código Penal) y modelo de prevención de delitos [CG].
- México: art. 11 Bis del Código Penal Federal y 421 del Código Nacional de Procedimientos Penales (responsabilidad de personas
  morales; programa de integridad atenúa) [CG, no verificado]; Ley General de Responsabilidades Administrativas para quien contrata con
  gobierno [CG].

**Fricciones.** La denuncia es **el dato más sensible del corporativo**: ni el líder del departamento denunciado, ni el administrador de
TI, ni el agente de otro departamento deben verla. Un empleado que teme que su denuncia aparezca en un resumen no la presenta. **El
chat con el agente nunca debe ser el canal de denuncias** y un agente que recibe un relato de acoso por chat debe orientar al
canal real sin retener el contenido más de lo necesario.

**Quick wins.** Orientación a la persona que describe un incidente (a quién acudir, plazos, derechos), sin registrar ni resumir
el relato; tabla de plazos de un caso con alertas de 7 días y 3 meses al responsable del sistema.

### 2.6 Prevención de lavado de dinero (PLD/AML) y sanciones

**Normas.**
- México, **LFPIORPI** (actividades vulnerables, fracciones del art. 17): avisos a la UIF a más tardar el **día 17 del mes siguiente** al
  que se acumula el monto; informe en cero si no hubo operaciones; umbrales en veces de la UMA por fracción; en 2026 hay reforma del
  reglamento (enfoque basado en riesgo, beneficiario controlador ampliado) y, desde el 30 de noviembre de 2026, los avisos de 24 horas
  van por el portal SPPLD [V: SAT guía, IMCP boletines abril-marzo 2026; el SPPLD lo dice una fuente de terceros: NV].
- España: Ley 10/2010 y su reglamento (sujetos obligados, diligencia debida, comunicación al SEPBLAC) [CG, no verificado].
- Sanciones OFAC/UE/ONU y PEP: ya en la comparativa anterior (alta de cliente).

**Fricciones.** El área de cumplimiento no acepta «el agente decidió que es limpio»: cada revisión de contraparte necesita la
lista usada, la fecha y quién aprobó. **La IA solo puede proponer y documentar.**

### 2.7 Regulatorio sectorial y REPSE

REPSE (México): registro obligatorio para quien presta servicios especializados; informativas ICSOE y SISUB cuatrimestrales ya
descritas en 1.3 [V]; el renovación del registro cada tres años y el aviso de contratos **no los pude verificar** [NV].
Sector financiero, salud, energía y telecom tienen reguladores propios (CNBV, COFEPRIS, CRE, IFT/CRT en México; Banco de España,
CNMV, AESIA en España) [CG]: cada cliente trae su propio calendario regulatorio y no se puede pre-cargar desde aquí.

---

## 3. Lo que tenemos hoy frente a lo que piden (sí / parcial / no)

| Capacidad | Estado | Dónde está o qué falta |
|---|---|---|
| Plantillas de flujo de contratación, ingreso y revisión de contrato | **Parcial** | `backend/internal/catalog/data/workflows/hiring_process.json` (v3: lenguaje neutro, rango salarial, aprobación de la vacante por persona distinta, guía sin preguntas prohibidas, bloqueo de anuncios discriminatorios), `employee_onboarding.json` (v2), `contract_review.json` (v1: clasifica, revisa responsabilidad/rescisión/confidencialidad/jurisdicción, resume, **prepara observaciones sin enviarlas**). Sin flujo de baja ni de renovación. |
| Decisión sobre personas con firma humana y motivo | **Sí** | `backend/internal/application/peopledecision.go` (empleo, crédito, desempeño, disciplina; quien pidió no puede firmar), `intake/intake.go` (categoría en la ficha), prueba `peopledecision_flow_test.go` |
| Enmascarado de identificadores nacionales por oficina | **Sí** | `backend/internal/piimode/piimode.go` (Mask, Strict, Allow, por departamento, auditado; lo cambia TI o cumplimiento), `agent-runtime/app/pii.py` (CURP, RFC, NSS, DNI/NIE, IBAN, CLABE, pasaporte, CIE-10) |
| Lectura de chats según país, base legal y bitácora | **Sí** | `backend/internal/chatread/chatread.go` (por defecto nadie lee; el país puede permitirlo con base legal registrada; el empleado ve la regla y cada lectura) |
| Conservación legal | **Sí** | `backend/internal/legalhold/legalhold.go` (empresa, departamento o persona; no se muestra a los cubiertos) |
| Búsqueda y exportación de cumplimiento | **Sí** | `backend/internal/compliance/compliance.go` (conversaciones, solicitudes, aprobaciones, auditoría; ZIP con índice; cada búsqueda auditada) |
| Bitácora a prueba de manipulación | **Sí** | `backend/internal/audit/chain.go`, `audit/bundle.go` |
| Retención de documentos | **Sí** | `backend/internal/docretention/` |
| Ausencias y suplentes en aprobaciones | **Sí** | `backend/internal/absences/absences.go` |
| Edición de Word | **Parcial** | `backend/internal/officedoc/edit_docx.go` reemplaza texto **en su sitio sin control de cambios ni comentarios** (verificado); redline en curso según el dueño; sin edición de encabezados, pies, notas ni cuadros de texto (comentario del propio archivo) |
| Plantillas de documentos de la empresa respetando formato | **Parcial** | `backend/internal/officetemplates/` es «guardar un departamento como plantilla» (agentes, instrucciones, flujos), **no** plantillas de documentos (carta oferta, NDA). `backend/internal/requestlib/` tiene la biblioteca de pedidos con huecos |
| Biblioteca de playbook por empresa | **No** | Solo `workflows/contract_review.json`; ya señalado como P1 en `docs/competitive-review-2026-12-no-tecnicos.md` (fila 15) |
| Calendario de vencimientos y renovaciones de contratos | **No** | No hay modelo de contrato ni fechas clave. `backend/internal/contract/` es el contrato **comercial con nosotros** (bolsa de consumo), no el de cliente de la empresa. Hay disparadores por horario (`backend/internal/triggers/schedule.go`) que servirían de base |
| Entrega a firma electrónica (DocuSign, Adobe Sign, PSC mexicano) | **No** | Sin conector. En `docs/competitive-review-2026-11.md` DocuSign aparece como conector de la competencia |
| Carpeta vigilada con extracción a tabla | **Parcial** | `backend/internal/artifacts/statement_import.go` y disparadores; sin «carpeta vigilada» (fila 9 del review) |
| Conectores de HRIS, ATS, nómina | **No** | Solo genéricos (`connections/customapi`, base de datos, MCP propio, SharePoint/Google Drive con permisos por persona, `extdocs`). El rol `hr` lista las herramientas `ats` y `email`, y `legal` lista `contract_review` y `docs` en `roles/templates/*.json`; en `backend/internal/tools/` **no encontré** una implementación de `ats` (NV si existe en otro paquete) |
| Revisión de archivos de nómina | **No** | `piimode` permite `allow` para nómina, pero no hay chequeos de formato (CLABE, RFC, CURP, NSS, IBAN), de variación ni de cuadre |
| Caso confidencial de RR. HH. o de Legal con acceso restringido | **No** | Propuesto en `estructura-y-personas.md` (acceso excepcional por caso), no implementado; `legalhold` y `compliance` cubren conservación y exportación, no el *acceso interno por caso* |
| Paquete de transparencia para el comité de empresa o el sindicato | **No** | Hay datos de base (ficha del agente, `intake`, auditoría, `chatread`), pero no un documento de salida |
| Registro de tratamientos y evaluación de impacto por agente | **No** | `docs/seguridad-datos-y-retencion.md` es texto interno, no un documento generado por agente |
| Canal de denuncias | **No** | Ninguna coincidencia de «denuncia»/«whistleblow» en el backend (verificado) |
| Glosario de la empresa (términos propios) | **No** | Ninguna coincidencia de «glosario»/«glossary» en el backend (verificado). Hay reglas de la casa (`houserules/`) y memoria (`memory/`) |
| Calendario regulatorio (nómina, IMSS, PLD, plazos de canal) | **No** | `triggers/schedule.go` permite recordatorios, sin calendario precargado por país |
| Prueba de sesgo o de impacto adverso para filtros de CV | **No** | Sin métricas. Decisión final humana sí está |

---

## 4. Cambios propuestos para fricción cero

Cada cambio dice entrada, salida y tamaño (S: días, M: 1–2 semanas, L: más). Reutilizan piezas existentes cuando se puede.

**C-01. Playbook de cláusulas + redline en Word (Legal).** *M-L, en dependencia del redline en curso.*
Biblioteca por empresa: cláusula, postura aceptable, alternativa, escalamiento, ley/país, y **quién la aprobó** y cuándo
(versionada; solo el director jurídico la publica). El agente la cita al marcar un contrato y produce **control de cambios nativo con
comentarios**, nunca texto reemplazado en silencio. Cada observación enlaza a la cláusula original. Semáforo por cláusula.
Reutiliza `officedoc` y `workflows/contract_review.json` (pasa de v1 a v2 con el paso de «contra el playbook»). La importación del
playbook existente en Word conserva su texto y estructura y marca lo que no pudo leer.

**C-02. Calendario de contratos con vencimientos y renovaciones (Legal).** *M.*
Modelo mínimo de contrato (partes, vigencia, renovación automática, **preaviso**, importe, responsable, fuente) alimentado por la
extracción de la carpeta; **fecha límite de aviso = vencimiento − preaviso**; avisos a 90/60/30 días al responsable y a Legal; vista
por oficina (el líder ve los de su rama) y filtro de «renovación automática sin responsable». La persona confirma cada fila una
vez. Reutiliza disparadores por horario y notificaciones. Es el cambio con **valor visible en la primera semana** para Legal.

**C-03. Paquete de transparencia para comité de empresa, sindicato y DPO (RR. HH., Legal).** *M.*
Un documento generado desde la ficha de cada agente, listo para el art. 64.4.d ET y el art. 26(7) del AI Act, con los apartados que pide
la Guía del Ministerio de Trabajo: qué decisiones toca, tecnología y producto, grado de intervención humana (la firma de
`peopledecision`), variables y reglas **en lenguaje llano**, datos que ve (modo de `piimode`), quién puede leer los chats
(`chatread`), cómo se corrige o se apela, métricas de calidad y auditorías, y **historial de cambios** con aviso al comité
cuando cambian parámetros. Exportable en Word/PDF, versionado, con la firma de Legal. No incluye código fuente (no se exige).

**C-04. Revisión previa de archivos de nómina (RR. HH.).** *M.*
Perfil de nómina por país (México, España) que recibe el Excel/CSV del periodo y devuelve una hoja de excepciones: formato y dígito
verificador de CLABE/IBAN, RFC/CURP/NSS, salario bajo mínimo, SDI sobre tope de 25 UMA, duplicados, empleados sin cuenta, variaciones
sobre el periodo anterior, cuadre de totales. **Solo lectura; nada se escribe en el archivo.** Exige modo `allow` en esa oficina
(con aviso a TI y cumplimiento, ya existente). Sin calcular ISR ni cuotas (eso es del sistema de nómina). Tablas de UMA y bases
las carga cada cliente con fecha (no hardcode).

**C-05. Plantillas de documento del cliente conservando su formato (RR. HH., Legal).** *M.*
Importar la carta oferta, el NDA, el contrato individual del cliente en Word, detectar campos variables (con los formularios
tipados de `requestlib`: texto, fecha, lista, persona, importe, archivo) y rellenarlos **sin alterar estilos, encabezados ni
numeración**. Hoy `officedoc/edit_docx.go` ya conserva todo salvo el texto; falta tratar encabezados, pies y cuadros de texto (el
propio archivo lo marca) y registrar la plantilla aprobada y su versión.

**C-06. Caso confidencial (RR. HH., Legal, Cumplimiento).** *M-L.*
Objeto «caso» (acoso, denuncia, investigación, litigio) con instructor, miembros nombrados, motivo, fechas y bitácora; el contenido
es **invisible al líder del departamento, a TI y a otras oficinas**; el empleado denunciado no se entera mientras Legal lo decida; la
exportación pasa por el mismo caso. Es el mismo mecanismo que «acceso excepcional por caso» de `estructura-y-personas.md`: se
implementa una vez y sirve a RR. HH. y a Legal. Reutiliza `legalhold` (conservación) y `compliance` (exportación).

**C-07. Entrega a firma electrónica (Legal, RR. HH.).** *M por proveedor.*
Primero el **traspaso, no la firma**: el agente prepara el sobre (documento final, firmantes según la matriz de poderes, orden,
fecha límite) y lo deja **listo para enviar desde DocuSign/Adobe Sign** con un clic de la persona; opcional: conector oficial
que lo crea en borrador. Después de firmado, el agente archiva el PDF, lee fechas clave y alimenta C-02. En México, indicar
si se necesita **constancia NOM-151** según la política del cliente. No firmamos por nadie.

**C-08. Matriz de poderes y firmantes (Legal).** *S-M.*
Tabla por apoderado: facultades, límite, vigencia, escritura. El flujo de revisión muestra «quién puede firmar este contrato» a
partir de importe y tipo. Se conecta con `policy/governance.go` como regla informativa (no sustituye a la matriz de aprobaciones).

**C-09. Calendarios regulatorios precargados por país (RR. HH., Legal).** *S.*
México: 17 de cada mes (IMSS mensual, ISR retenido), bimestres IMSS/Infonavit, 17 ene/may/sep (ICSOE/SISUB), 20 diciembre
(aguinaldo), 30 de mayo (PTU), 17 de cada mes (avisos PLD), 1 de enero 2027 (jornada 46 h). España: penúltimo/último día del mes
(RED), trimestres IRPF (111), enero (190), plazos del canal (7 días, 3 meses). Editable por la empresa y con **fecha de revisión y
fuente** de cada regla; **marcado como orientación, no como asesoría**.

**C-10. Offboarding y renovación como flujos (RR. HH.).** *S.*
Plantillas nuevas: baja (cierre de accesos, equipo, finiquito para verificación de nómina, comunicaciones) y renovación de
contrato (decisión humana, ver C-02). Mismos pasos de aprobación del `employee_onboarding.json`.

**C-11. Registro de tratamientos y evaluación de impacto generados (Legal/DPO).** *M.*
Generación por agente desde su ficha: datos, finalidad, base, destinatarios (proveedor del modelo), conservación, transferencias.
Con la firma del DPO; versionado; vinculado al paquete C-03.

**C-12. Carpeta vigilada de CV y de contratos (RR. HH., Legal).** *M.*
Ya señalada (fila 9). Nuevo aquí: tabla de **candidatos con evidencia por criterio y sin puntaje total** y tabla de **contratos**
(C-02). Con registro de ejecuciones.

**C-13. Pruebas de impacto adverso en selección (RR. HH.).** *M.*
Si hay datos del ATS, una comparación periódica de tasas de avance por grupo (solo con datos que el cliente ya recopila legalmente),
**para el comité y el DPO**, sin usarla para decidir. No hay datos propios: depende del cliente [NV de aplicabilidad por país; en la
UE y en México la recopilación de datos de grupo protegido tiene limitaciones].

**C-14. Glosario y términos de la casa (RR. HH., Legal).** *S.*
Lista de términos propios del cliente (nombres de puestos, tipos de contrato, siglas de áreas, nombres de planes de compensación,
cómo llaman a sus «bandas») cargable por Excel, aplicada a los agentes del departamento y visible para quien la edita. Hoy
`houserules/` y `memory/` dan una base, sin vista de glosario.

**C-15. Conectores de lectura a HRIS y a firma (RR. HH., Legal).** *L.*
Workday, SuccessFactors, Factorial/Personio, Runa/Worky (lectura del directorio y de movimientos), DocuSign/Adobe Sign (estado de
sobres). Antes de construir: usar el MCP propio y la API propia (ya existen) con una **guía de conexión por proveedor** por cliente.

**C-16. Guía de «cómo reaccionar» del agente ante un relato sensible (RR. HH.).** *S.*
Regla de casa por defecto en la oficina de RR. HH.: ante acoso, violencia, salud o denuncia, orientar al canal oficial, no
resumir ni conservar más texto del necesario, y no ofrecer opiniones legales. Con prueba.

**C-17. Calendario de formación y constancias (RR. HH.).** *S.*
Quién debe NOM-035, PLD, RGPD, seguridad; vencimientos y recordatorios; sin evaluar a nadie.

**C-18. Playbook de privacidad para solicitudes de derechos (Legal).** *S.*
Lista de dónde hay datos de una persona (agentes, archivos, memoria, conversaciones) para atender ARCO/DSAR, con plazo y aprobación.

### Métricas de éxito (qué medir en cada área)

| Área | Métrica | Fuente de dato |
|---|---|---|
| Legal | Tiempo de primera revisión de un NDA (de recibido a observaciones) y % de NDAs resueltos dentro del playbook sin abogado; **cero renovaciones automáticas no planeadas**; contratos con fecha clave confirmada / contratos totales | Registro de ejecuciones, C-02 |
| Legal | % de observaciones del agente aceptadas por el abogado (calidad), y % de cláusulas «no encontradas» que sí estaban (omisiones) | Aceptar/rechazar cambios en C-01 |
| RR. HH. | Tiempo de cierre de nómina (de incidencias a dispersión) y **errores de dispersión por periodo** (objetivo cero); excepciones encontradas por el agente que la persona confirmó | C-04 |
| RR. HH. | Tiempo hasta primera lista corta; % de vacantes con rango salarial visible donde lo exige la ley; % de decisiones de candidatos con motivo escrito (debe ser 100 %) | `peopledecision` |
| Confianza | % de empleados que usan el agente en la primera semana; solicitudes de información del comité/sindicato resueltas sin reunión; quejas por vigilancia (objetivo cero) | Adopción y C-03 |
| Gobierno | Días hasta responder a un requerimiento (exportación); vencimientos de aviso de canal cumplidos (7 días, 3 meses) | `compliance`, C-06 |

---

## 5. Tabla priorizada (impacto en adopción en estas dos áreas, esfuerzo)

| # | Cambio | Área | Impacto | Esfuerzo | Prioridad |
|---|---|---|---|---|---|
| 1 | C-01 Playbook de cláusulas + redline nativo en Word | Legal | Muy alto | M-L | **P0** |
| 2 | C-02 Calendario de contratos (vencimientos, preaviso, renovaciones) | Legal | Muy alto | M | **P0** |
| 3 | C-03 Paquete de transparencia para comité, sindicato y DPO | RR. HH./Legal | Muy alto (desbloquea España) | M | **P0** |
| 4 | C-04 Revisión previa de archivos de nómina (México y España) | RR. HH. | Muy alto | M | **P0** |
| 5 | C-06 Caso confidencial (acoso, denuncia, investigación, litigio) | RR. HH./Legal | Muy alto | M-L | **P0** |
| 6 | C-05 Plantillas del cliente (carta oferta, NDA, contrato) conservando formato | RR. HH./Legal | Alto | M | **P1** |
| 7 | C-07 Entrega a firma electrónica (DocuSign/Adobe/PSC) y archivo posterior | Legal | Alto | M | **P1** |
| 8 | C-09 Calendarios regulatorios por país con fuente y fecha | RR. HH./Legal | Alto | S | **P1** |
| 9 | C-12 Carpeta vigilada de CV y de contratos | RR. HH./Legal | Alto | M | **P1** |
| 10 | C-11 Registro de tratamientos y evaluación de impacto por agente | Legal/DPO | Alto | M | **P1** |
| 11 | C-16 Regla por defecto ante relatos sensibles en RR. HH. | RR. HH. | Alto | S | **P1** |
| 12 | C-10 Flujos de baja y de renovación | RR. HH. | Medio-alto | S | **P1** |
| 13 | C-08 Matriz de poderes y firmantes | Legal | Medio-alto | S-M | **P2** |
| 14 | C-14 Glosario y términos de la casa | RR. HH./Legal | Medio | S | **P2** |
| 15 | C-18 Solicitudes de derechos (ARCO/DSAR) | Legal | Medio | S | **P2** |
| 16 | C-17 Calendario de formación y constancias | RR. HH. | Medio | S | **P2** |
| 17 | C-15 Conectores de lectura a HRIS y firma | RR. HH./Legal | Alto | L | **P2** |
| 18 | C-13 Pruebas de impacto adverso en selección | RR. HH. | Medio | M | **P3** |
| 19 | Flujo de canal de denuncias propio (no por chat) | Legal | Medio; riesgo alto de hacerlo mal | L | **P3** (decisión del dueño: ¿somos el canal o solo lo orientamos?) |
| 20 | Conocimiento de convenio colectivo por archivo aprobado (España) | RR. HH. | Medio | M | **P3** |

---

## 6. Preguntas para el dueño

1. ¿Somos el **canal de denuncias** de la empresa o solo orientamos hacia el suyo? (Recomiendo lo segundo hasta tener C-06: un canal mal
   protegido es peor que no tenerlo.)
2. ¿Aceptamos que el agente de nómina **nunca calcule** y solo revise? (Es lo que recomiendo; evita ser un sistema de nómina.)
3. ¿Qué país después de México y España para el calendario regulatorio? Colombia, Chile y Perú tienen otros ritmos (no investigados aquí).
4. ¿Permitimos importar el playbook existente tal cual y marcamos lo ilegible, o exigimos la plantilla estructurada? (Recomiendo importar.)

---

## 7. Lo que no pude verificar

- Fechas exactas de pago bimestral IMSS/Infonavit de mayo–junio 2026 (17 o 20 de julio según la fuente).
- Estado exacto del Ómnibus digital del AI Act (una fuente dice en vigor desde el 27 de julio de 2026, la misma fuente mantiene la fecha de agosto de 2026; otras fuentes dicen que el anexo III se difiere al 2 de diciembre de 2027).
- Texto oficial del art. 26(7) del AI Act en español, del art. 64.4.d ET consolidado y de la Guía de Trabajo completa (solo vi resúmenes de despachos).
- Si el V AENC se renovó (VI AENC) y con qué texto de IA.
- Día exacto de presentación del modelo 111 y del 190 en 2026 (las fuentes difieren; confirmar con la AEAT).
- Plazos de Contrat@/SEPE, del alta del trabajador en España y en México, cuota de discapacidad y planes de igualdad (conocimiento general).
- Derechos ARCO y aviso de privacidad bajo la nueva LFPDPPP (no leí el texto).
- Renovación del REPSE cada tres años y aviso de contratos.
- Multas de NOM-035 y de ICSOE/SISUB (una fuente comercial cada una).
- Umbrales PLD 2026 por fracción y el portal SPPLD para avisos de 24 horas.
- Cifras de adopción de proveedores (Docusign, Ironclad, Harvey, Personio, Genesys): son de parte interesada.
- No encontré un caso verificable de despliegue de IA en RR. HH. con medición independiente (Unilever, Siemens u otros); lo que hay son recomendaciones.
- La existencia de una implementación de la herramienta `ats` en el backend.
- Todos los puntos marcados [CG] en este documento.

---

## Fuentes

**México: seguridad social, nómina y calendario**
- Calendario bimestral IMSS 2026: https://sdv.com.mx/recursos/pago-cuotas-imss-bimestral/
- Aportaciones Infonavit y RCV 2026: https://siemprealdia.co/mexico/derecho-laboral/aportaciones-al-infonavit-y-rcv/
- Factores de cuotas 2026 (IDC Online): https://idconline.mx/seguridad-social/2026/02/09/factores-de-las-cuotas-y-aportaciones-2026
- Pago oportuno IMSS (SUA): https://www.imss.gob.mx/sites/all/statics/sua/pdf/19_pago_oportuno.pdf
- ICSOE (IMSS): https://imss.gob.mx/icsoe
- ICSOE y SISUB, qué son: https://praxiumconsultores.com/blog/icsoe-sisub-que-son
- REPSE, obligaciones enero–abril 2026 (Mondaq): https://www.mondaq.com/mexico/outsourcing/1805770/companies-with-repse-registration-obligations-januaryapril-2026
- Calendario fiscal 2026 (Siempre al Día): https://siemprealdia.co/mexico/recursos/calendario-fiscal-2026-en-pdf/
- Reducción de jornada a 40 horas (Cuatrecasas): https://www.cuatrecasas.com/es/latam/laboral/art/mexico-reduccion-jornada-laboral
- Reducción de jornada (EY Law Flash): https://www.ey.com/es_mx/technical/tax/boletines-fiscales/ey-law-flash-reduccion-jornada-laboral-mexico
- Reducción de jornada, tabla por años (Bloomberg Línea): https://www.bloomberglinea.com/latinoamerica/mexico/jornada-laboral-de-40-horas-en-mexico-tabla-por-anos-con-la-reduccion-gradual/
- Qué deben hacer las empresas antes de enero de 2027 (Infobae): https://www.infobae.com/mexico/2026/05/13/reforma-laboral-40-horas-que-deben-hacer-las-empresas-antes-de-que-arranque-la-reduccion-en-enero-de-2027/
- NOM-035, guía informativa de la STPS: https://www.gob.mx/cms/uploads/attachment/file/807419/NOM035_guia.pdf
- NOM-035 en el DOF: https://dof.gob.mx/normasOficiales.php?codp=7415&view=si
- NOM-035, sanciones 2026: https://capacitaciondepersonal.com.mx/multas-stps-2025-nom-035-sanciones-laborales-mexico/
- NOM-035, obligaciones por tamaño (El Contribuyente): https://www.elcontribuyente.mx/2026/12/nom-035-que-debe-cumplir-tu-empresa-segun-su-numero-de-trabajadores/

**México: privacidad, firma y PLD**
- Nueva LFPDPPP, texto en la Cámara de Diputados: https://www.diputados.gob.mx/LeyesBiblio/ref/lfpdppp.htm
- EY sobre la nueva LFPDPPP: https://www.ey.com/es_mx/technical/tax/boletines-fiscales/nueva-ley-federal-proteccion-datos-personal-posesion-particulares
- Baker McKenzie: https://insightplus.bakermckenzie.com/bm/data-technology/mexico-from-2010-to-2025-evolution-of-the-new-federal-law-on-the-protection-of-personal-data-held-by-private-parties
- Hogan Lovells: https://www.hoganlovells.com/es/publications/mexicos-new-federal-data-protection-law-what-it-means-for-companies
- KPMG: https://kpmg.com/mx/es/tendencias/2025/04/flash-nueva-ley-federal-de-proteccion-de-datos-personales-en-posesion-de-los-particulares.html
- NOM-151 (Docusign México): https://www.docusign.com/es-mx/blog/nom-151
- Validez de las firmas electrónicas (Docusign México): https://www.docusign.com/es-mx/blog/legalidad-de-las-firmas-electronicas
- Cómo garantizar la validez de las firmas electrónicas (IDC Online): https://idconline.mx/corporativo/2026/04/21/como-garantizar-la-validez-de-las-firmas-electronicas-en-los-contratos-digitales
- Reglas para prestadores de servicios de certificación (DOF): https://dof.gob.mx/nota_detalle_popup.php?codigo=5522462
- PLD, guía de acumulación y presentación de avisos 2026 (SAT): https://www.sat.gob.mx/minisitio/ActividadesVulnerables/documentos/GuiaAcumulacionPresentacionAvisos2026.pdf
- Reglamento de la LFPIORPI (reforma marzo 2026): https://www.diputados.gob.mx/LeyesBiblio/regley/Reg_LFPIORPI_ref01_27mar26.doc
- Boletín PLD del IMCP, abril 2026: https://imcp.org.mx/wp-content/uploads/2026/04/Bol_PLD_182_abril_26.pdf

**España**
- Guía del Ministerio de Trabajo sobre algoritmos: https://www.mites.gob.es/ficheros/ministerio/inicio_destacados/Guia_Algoritmos_ES.pdf
- Garrigues, alcance de las obligaciones de información: https://www.garrigues.com/es_ES/noticia/ministerio-trabajo-interpreta-alcance-obligaciones-empresariales-informacion-uso-algoritmos
- Cuatrecasas, el deber no incluye el código fuente: https://www.cuatrecasas.com/es/spain/articulo/el-deber-de-informacion-algoritmica-en-el-ambito-laboral-no-incluye-desvelar-el-codigo-fuente
- Cuatrecasas, llega a los tribunales: https://www.cuatrecasas.com/es/portugal/laboral/art/obligacion-informacion-algoritmica-llega-tribunales
- BOE, Real Decreto-ley 9/2021: https://www.boe.es/boe/dias/2021/05/12/pdfs/BOE-A-2021-7840.pdf
- Registro de jornada digital (Cuatrecasas): https://www.cuatrecasas.com/es/spain/laboral/art/registro-jornada-laboral-espana-rd
- Registro de jornada (HSF Kramer): https://www.hsfkramer.com/es/notes/madrid/2025-posts/ebulletin-digitalizacion-del-registro-de-jornada-novedades-y-obligaciones-octubre-2025
- Pago de cotizaciones sociales (administración.gob.es): https://administracion.gob.es/pag_Home/Tu-espacio-europeo/derechos-obligaciones/empresas/empleados/seguridad-social/cotizaciones-sociales.html
- Calendario del contribuyente 2026 (AEAT): https://sede.agenciatributaria.gob.es/Sede/ayuda/calendario-contribuyente/calendario-contribuyente-2026/plazos-presentacion-autoliquidaciones-domiciliacion-bancaria.html
- Modelo 111 y 190 (resumen de terceros): https://accounts-os.com/es/deadlines/modelo-111-190-withholdings-spain
- Canal de denuncias, Ley 2/2023 (Legiscope): https://www.legiscope.com/blog/canal-denuncias-ley-2-2023.html
- Procedimiento de gestión de informaciones (AEPD): https://www.aepd.es/documento/procedimiento-gestion-de-informaciones.pdf
- Canal de denuncias (Legalitas): https://www.legalitas.com/actualidad/canal-de-denuncias
- V AENC (CCOO): https://docpublicos.ccoo.es/cendoc/066397VacuerdoAENC.pdf
- UGT, digitalización e IA (FES): https://futureofwork.fes.de/news-list/e/commitment-from-the-spanish-trade-union-movement.html

**UE: AI Act y RR. HH.**
- Parlamento Europeo, Ómnibus digital sobre IA: https://www.europarl.europa.eu/legislative-train/package-digital-package/file-digital-omnibus-on-ai
- EPRS, nota sobre el Ómnibus: https://www.europarl.europa.eu/RegData/etudes/BRIE/2026/782651/EPRS_BRI%282026%29782651_EN.pdf
- DLA Piper, aplazamiento de alto riesgo: https://knowledge.dlapiper.com/dlapiperknowledge/globalemploymentlatestdevelopments/2026/The-Digital-AI-Omnibus-Proposed-deferral-of-high-risk-AI-obligations-under-the-AI-Act
- Taylor Wessing, acuerdo político: https://www.taylorwessing.com/de/insights-and-events/insights/2026/05/the-eu-digital-omnibus-on-ai-what-the-political-deal-means
- Servicio del AI Act de la Comisión, art. 26: https://ai-act-service-desk.ec.europa.eu/fr/ai-act/article-26
- Freshfields, el papel de los representantes de los trabajadores: https://www.freshfields.com/en/our-thinking/blogs/technology-quotient/eu-ai-act-unpacked-17-the-role-of-employee-representatives-102jnt2
- Crowell, IA y RR. HH. en la UE: https://conventuslaw.com/report/artificial-intelligence-and-human-resources-in-the-eu-a-2026-legal-overview/
- Texto del art. 26 (artificialintelligenceact.eu): https://artificialintelligenceact.eu/es/article/26/

**Sesgo y litigios**
- Mobley v. Workday, Bloomberg Law: https://news.bloomberglaw.com/employment/workday-ai-bias-suit-to-go-forward-as-age-claim-class-action
- HR Dive sobre la resolución parcial: https://www.hrdive.com/news/workday-partial-loss-judge-refuses-claims-dismissal/814227/
- Fisher Phillips, seis puntos: https://www.fisherphillips.com/en/insights/insights/discrimination-lawsuit-over-workdays-ai-hiring-tools-can-proceed-as-class-action-6-things

**Adopción y despliegue (opinión o parte interesada)**
- Personio, confianza en despliegues de IA: https://www.personio.com/en-gb/blog/trust-during-ai-rollouts/
- Personio, guía de IA en RR. HH.: https://www.personio.com/en-gb/hr-lexicon/ai-in-hr-guide/
- Gartner, confianza como barrera: https://www.gartner.com/en/documents/7652661
- Genesys, confianza en RR. HH. con IA: https://www.genesys.com/blog/post/building-trust-in-the-age-of-ai-driven-hr
- SHRM, construir confianza en la IA: https://www.shrm.org/in/topics-tools/flagships/ai-hi/building-trust-in-ai
- Ironclad, adopción de IA en jurídico corporativo: https://ironcladapp.com/resources/articles/ai-adoption-in-corporate-legal
- Ironclad, playbook para IA: https://ironcladapp.com/resources/articles/how-to-build-legal-playbook-for-ai
- Docusign, IA en contratos, eficiencia y confianza: https://www.docusign.com/resources/guides/legal-contract-ai-balancing-efficiency-and-trust-for-in-house-teams
- Harvey, gestión de contratos con IA: https://www.harvey.ai/blog/ai-contract-management-for-legal-teams
- SpotDraft, referencias de tiempo de ciclo: https://www.spotdraft.com/blog/contract-cycle-time-benchmarks

**Documentos internos citados**
- `docs/auditoria-negocio/2026-12-09-comparativa-lideres-y-logica-por-departamento.md`
- `docs/auditoria-negocio/estructura-y-personas.md`
- `docs/competitive-review-2026-12-no-tecnicos.md`, `docs/competitive-review-2026-11.md`
- `docs/seguridad-datos-y-retencion.md`
