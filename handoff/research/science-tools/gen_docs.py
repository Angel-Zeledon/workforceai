"""Generate the science guides (en + es) into apps/site/content/docs. Run once; the output is committed."""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[3] / "apps/site/content/docs"
UPDATED = "2026-12-14"

COMMON_EN = """
## Where it runs and how it is kept

Every run is a bounded calculation: its own process with a time limit, a memory limit and no network. A formula you type is read by a safe parser and is never executed as code. Results are stored in **History**, and from there you can **Track** them (a tracking run with parameters, metrics and the result as JSON and LaTeX), add them to a **Report**, or repeat them as a **Sweep**.

Evaluation accounts have every feature with volume caps (seconds per run, points per sweep, saved reports). The page shows them and the error names the cap you reached.

From a notebook: `client.science.run("{first}", ...)`.
"""
COMMON_ES = """
## Dónde corre y cómo se guarda

Cada ejecución es un cálculo acotado: tiene su propio proceso con límite de tiempo, límite de memoria y sin red. Una fórmula que escribes la lee un analizador seguro y nunca se ejecuta como código. Los resultados quedan en el **Historial**, y desde allí puedes **Registrarlos** (una ejecución de seguimiento con parámetros, métricas y el resultado en JSON y LaTeX), añadirlos a un **Informe** o repetirlos como **Barrido**.

Las cuentas de evaluación tienen todas las funciones con topes de volumen (segundos por ejecución, puntos por barrido, informes guardados). La página los muestra y el error indica el tope alcanzado.

Desde un notebook: `client.science.run("{first}", ...)`.
"""

AREAS = {
    "statistics": {
        "first": "stats.ttest",
        "en": ("Statistics", "Hypothesis tests, regression and GLM, mixed models, power analysis and Bayesian estimates on your data.",
               "The statistics tools take a table (paste it, or pick a dataset and its columns) and run a test or a model, returning tables, plots and the key numbers.",
               ["**Describe and check**: summary statistics per column; normality (Shapiro-Wilk, D'Agostino, Anderson-Darling).",
                "**Compare groups**: t-tests (one sample, two sample Welch or pooled, paired) with confidence interval and Cohen d; one-way and two-way ANOVA with Tukey post-hoc; Mann-Whitney, Wilcoxon and Kruskal-Wallis; chi-square and Fisher exact.",
                "**Relate variables**: Pearson, Spearman and Kendall correlation matrices; OLS and weighted regression; generalized linear models (logit, Poisson, gamma); mixed models with random intercepts and slopes.",
                "**Plan and correct**: multiple-testing correction (Bonferroni, Holm, Benjamini-Hochberg); power and sample size for t-tests, proportions and ANOVA, solving for whichever of n, effect or power you leave empty; bootstrap confidence intervals.",
                "**Bayesian**: beta-binomial proportions, A/B comparison with the probability that B beats A, normal mean with unknown variance, and conjugate Bayesian linear regression with a predictive band."],
               "Pick a significance level before you look at the result. A small p-value says the data are unlikely under the null hypothesis, not that the effect is large: read the effect size and the interval next to it. With few observations, prefer the non-parametric versions or the bootstrap."),
        "es": ("Estadística", "Pruebas de hipótesis, regresión y GLM, modelos mixtos, análisis de potencia y estimaciones bayesianas sobre tus datos.",
               "Las herramientas de estadística reciben una tabla (pégala, o elige un conjunto de datos y sus columnas) y ejecutan una prueba o un modelo, devolviendo tablas, gráficos y las cifras clave.",
               ["**Describir y comprobar**: estadísticos resumen por columna; normalidad (Shapiro-Wilk, D'Agostino, Anderson-Darling).",
                "**Comparar grupos**: pruebas t (una muestra, dos muestras Welch o agrupada, pareada) con intervalo de confianza y d de Cohen; ANOVA de uno y dos factores con Tukey; Mann-Whitney, Wilcoxon y Kruskal-Wallis; chi-cuadrado y Fisher exacto.",
                "**Relacionar variables**: matrices de correlación de Pearson, Spearman y Kendall; regresión OLS y ponderada; modelos lineales generalizados (logit, Poisson, gamma); modelos mixtos con intercepto y pendiente aleatorios.",
                "**Planificar y corregir**: corrección por pruebas múltiples (Bonferroni, Holm, Benjamini-Hochberg); potencia y tamaño de muestra para pruebas t, proporciones y ANOVA, despejando lo que dejes vacío entre n, efecto y potencia; intervalos de confianza bootstrap.",
                "**Bayesiano**: proporciones beta-binomial, comparación A/B con la probabilidad de que B supere a A, media normal con varianza desconocida y regresión lineal bayesiana conjugada con banda predictiva."],
               "Elige el nivel de significancia antes de mirar el resultado. Un valor p pequeño dice que los datos son poco probables bajo la hipótesis nula, no que el efecto sea grande: lee el tamaño del efecto y el intervalo a su lado. Con pocas observaciones, prefiere las versiones no paramétricas o el bootstrap."),
    },
    "symbolic-math": {
        "first": "cas.simplify",
        "en": ("Symbolic math", "Simplify, differentiate, integrate, solve and typeset formulas exactly.",
               "The symbolic tools work with exact expressions and show every result as typeset math (LaTeX and MathML). Type formulas the way you write them: `x^2`, `sin(x)/x`, `2(x+1)`, `[[1,2],[3,4]]`.",
               ["**Algebra**: simplify, expand, factor, evaluate with substituted values to any number of digits.",
                "**Calculus**: derivatives of any order and in several variables, indefinite and definite integrals (including infinite limits), limits from either side, Taylor and Laurent series.",
                "**Equations**: solve equations and systems for chosen variables, real or complex, and ordinary differential equations with initial conditions.",
                "**Matrices**: determinant, inverse, rank, eigenvalues and eigenvectors, nullspace, and solving A x = b.",
                "**Typesetting and plots**: turn a formula into LaTeX and MathML, and plot a function over a range with singularities masked."],
               "Formulas are read by a safe parser: only known functions and constants exist (`sin`, `exp`, `log`, `sqrt`, `gamma`, `erf`, `pi`, `e`, `oo` ...), and nothing you type is run as code. Huge powers and factorials are refused with a clear message."),
        "es": ("Matemática simbólica", "Simplifica, deriva, integra, resuelve y compone fórmulas de forma exacta.",
               "Las herramientas simbólicas trabajan con expresiones exactas y muestran cada resultado como matemática compuesta (LaTeX y MathML). Escribe las fórmulas como las escribes a mano: `x^2`, `sin(x)/x`, `2(x+1)`, `[[1,2],[3,4]]`.",
               ["**Álgebra**: simplificar, expandir, factorizar, evaluar con valores sustituidos con los dígitos que quieras.",
                "**Cálculo**: derivadas de cualquier orden y en varias variables, integrales indefinidas y definidas (con límites infinitos), límites por cualquier lado, series de Taylor y Laurent.",
                "**Ecuaciones**: resolver ecuaciones y sistemas para las variables elegidas, reales o complejas, y ecuaciones diferenciales ordinarias con condiciones iniciales.",
                "**Matrices**: determinante, inversa, rango, valores y vectores propios, espacio nulo y resolución de A x = b.",
                "**Composición y gráficos**: convertir una fórmula a LaTeX y MathML, y graficar una función en un rango con las singularidades enmascaradas."],
               "Las fórmulas las lee un analizador seguro: solo existen funciones y constantes conocidas (`sin`, `exp`, `log`, `sqrt`, `gamma`, `erf`, `pi`, `e`, `oo` ...) y nada de lo que escribes se ejecuta como código. Las potencias y factoriales enormes se rechazan con un mensaje claro."),
    },
    "numerical-solvers": {
        "first": "numeric.ode_ivp",
        "en": ("Numerical solvers", "Solve differential equations, optimise, find roots and integrate numerically.",
               "Use these when there is no closed form. Functions and equations are typed as formulas in named variables and parameters.",
               ["**ODEs**: initial value problems for systems (RK45, Radau, BDF, LSODA) with a plot of every state and a phase plot; boundary value problems.",
                "**PDEs**: 1-D heat (Crank-Nicolson), 1-D wave (with a stability check), 1-D advection-diffusion (with Peclet and CFL warnings) and 2-D Poisson / Laplace on a rectangle, shown as heat maps.",
                "**Optimisation**: minimise an expression with bounds and constraints (L-BFGS-B, SLSQP, Nelder-Mead, differential evolution) and linear programs with shadow prices.",
                "**Roots, integrals, interpolation, sensitivity**: scalar and system roots, definite and improper integrals with an error estimate, splines, and local sensitivities of a model to its parameters."],
               "Grids, steps and function evaluations are capped. A solve that does not converge returns the best result with a warning; a failure explains what to change."),
        "es": ("Solvers numéricos", "Resuelve ecuaciones diferenciales, optimiza, halla raíces e integra numéricamente.",
               "Úsalos cuando no hay forma cerrada. Las funciones y ecuaciones se escriben como fórmulas en variables y parámetros con nombre.",
               ["**EDO**: problemas de valor inicial para sistemas (RK45, Radau, BDF, LSODA) con gráfico de cada estado y retrato de fase; problemas de valores en la frontera.",
                "**EDP**: calor 1-D (Crank-Nicolson), onda 1-D (con verificación de estabilidad), advección-difusión 1-D (con avisos de Peclet y CFL) y Poisson / Laplace 2-D en un rectángulo, mostrados como mapas de calor.",
                "**Optimización**: minimizar una expresión con cotas y restricciones (L-BFGS-B, SLSQP, Nelder-Mead, evolución diferencial) y programas lineales con precios sombra.",
                "**Raíces, integrales, interpolación, sensibilidad**: raíces escalares y de sistemas, integrales definidas e impropias con estimación de error, splines y sensibilidades locales de un modelo respecto de sus parámetros."],
               "Las mallas, los pasos y las evaluaciones de la función tienen tope. Si una resolución no converge devuelve el mejor resultado con un aviso; un fallo explica qué cambiar."),
    },
    "units-uncertainty": {
        "first": "units.convert",
        "en": ("Units and uncertainty", "Convert units, check dimensions and propagate measurement uncertainty.",
               "Quantities carry their units, and results carry their uncertainty.",
               ["**Convert** between SI, laboratory and imperial units (including temperature scales) with a dimensional check that names incompatible dimensions.",
                "**Dimensional analysis** of a formula of quantities, flagging sums of unlike dimensions.",
                "**Constants** from the CODATA table with their uncertainty.",
                "**Uncertainty propagation**: linear (GUM) with sensitivity coefficients, contribution percentages and an uncertainty budget plot, optionally with correlations; and Monte Carlo with normal, uniform, triangular or lognormal inputs and a fixed seed.",
                "**Significant figures**: round a value with its uncertainty and format it as 1.234(5) or in scientific notation."],
               "Use the linear method when uncertainties are small and the formula is smooth; compare it with Monte Carlo when you are not sure. The two numbers are shown side by side."),
        "es": ("Unidades e incertidumbre", "Convierte unidades, revisa dimensiones y propaga la incertidumbre de medida.",
               "Las cantidades llevan sus unidades y los resultados llevan su incertidumbre.",
               ["**Convertir** entre unidades SI, de laboratorio e imperiales (incluidas las escalas de temperatura) con verificación dimensional que nombra las dimensiones incompatibles.",
                "**Análisis dimensional** de una fórmula de cantidades, señalando sumas de dimensiones distintas.",
                "**Constantes** de la tabla CODATA con su incertidumbre.",
                "**Propagación de incertidumbre**: lineal (GUM) con coeficientes de sensibilidad, porcentajes de contribución y gráfico del presupuesto de incertidumbre, con correlaciones opcionales; y Monte Carlo con entradas normales, uniformes, triangulares o lognormales y semilla fija.",
                "**Cifras significativas**: redondea un valor con su incertidumbre y lo da como 1,234(5) o en notación científica."],
               "Usa el método lineal cuando las incertidumbres son pequeñas y la fórmula es suave; compáralo con Monte Carlo si dudas. Los dos números se muestran juntos."),
    },
    "design-of-experiments": {
        "first": "doe.full_factorial",
        "en": ("Design of experiments", "Build experiment plans (factorial, response surface, space filling) and read their effects.",
               "Plan the runs before you do them, then analyse the results.",
               ["**Screening and factorial**: full factorial with centre points and replicates, fractional factorial from generators such as D=ABC with the alias structure, and Plackett-Burman style screening designs.",
                "**Response surface**: Box-Behnken and central composite (circumscribed, inscribed, face-centred, rotatable).",
                "**Space filling**: Latin hypercube and Sobol sequences scaled to your bounds, and D-optimal designs with their D-efficiency.",
                "**Analyse**: main effects and interactions on coded factors, an effects table, half-normal data, ANOVA and a quadratic response-surface fit with a predicted optimum."],
               "Run order is randomised with a seed you can repeat. Designs come out in coded units (-1, +1) and in your real units."),
        "es": ("Diseño de experimentos", "Arma planes de experimentos (factoriales, superficie de respuesta, llenado de espacio) y lee sus efectos.",
               "Planifica las corridas antes de hacerlas y luego analiza los resultados.",
               ["**Cribado y factoriales**: factorial completo con puntos centrales y réplicas, factorial fraccionado a partir de generadores como D=ABC con la estructura de alias, y diseños de cribado tipo Plackett-Burman.",
                "**Superficie de respuesta**: Box-Behnken y compuesto central (circunscrito, inscrito, centrado en las caras, rotable).",
                "**Llenado de espacio**: hipercubo latino y secuencias de Sobol escaladas a tus límites, y diseños D-óptimos con su D-eficiencia.",
                "**Analizar**: efectos principales e interacciones sobre factores codificados, tabla de efectos, datos half-normal, ANOVA y ajuste cuadrático de superficie de respuesta con el óptimo previsto."],
               "El orden de las corridas se aleatoriza con una semilla repetible. Los diseños salen en unidades codificadas (-1, +1) y en tus unidades reales."),
    },
    "molecules": {
        "first": "chem.descriptors",
        "en": ("Molecules", "Check molecules, compute descriptors, compare structures and predict properties.",
               "Paste SMILES, one per line, or take them from a dataset column.",
               ["**Formula and mass** from a formula or SMILES, with composition and an isotope pattern; **balance a reaction** and find the limiting reagent and theoretical yield.",
                "**Validate** SMILES with canonical form, formula and mass per row.",
                "**Descriptors**: logP, molar refractivity, TPSA, hydrogen-bond donors and acceptors, rotatable bonds, rings, with Lipinski and Veber flags.",
                "**Similarity and substructure**: Morgan fingerprints with Tanimoto or Dice ranking and a similarity matrix; SMARTS search with match counts; a 2-D drawing with optional highlight.",
                "**Property prediction**: a QSAR model on your table (fingerprints plus descriptors, ridge and random forest, cross-validated error, predicted-versus-observed plot) and quick rule-based estimates such as ESOL solubility."],
               "Structure handling uses RDKit, an optional library (extra `science`). Without it, formula, mass and stoichiometry still work and the other tools say which library is missing. A QSAR model is only as good as its training set: read the cross-validated error, not the training fit."),
        "es": ("Moléculas", "Revisa moléculas, calcula descriptores, compara estructuras y predice propiedades.",
               "Pega SMILES, uno por línea, o tómalos de una columna de un conjunto de datos.",
               ["**Fórmula y masa** desde una fórmula o SMILES, con composición y patrón isotópico; **balancea una reacción** y halla el reactivo limitante y el rendimiento teórico.",
                "**Validar** SMILES con forma canónica, fórmula y masa por fila.",
                "**Descriptores**: logP, refractividad molar, TPSA, donantes y aceptores de enlaces de hidrógeno, enlaces rotables, anillos, con indicadores de Lipinski y Veber.",
                "**Similitud y subestructura**: huellas de Morgan con ranking Tanimoto o Dice y matriz de similitud; búsqueda SMARTS con conteo de coincidencias; dibujo 2-D con resaltado opcional.",
                "**Predicción de propiedades**: un modelo QSAR sobre tu tabla (huellas más descriptores, ridge y bosque aleatorio, error validado de forma cruzada, gráfico predicho contra observado) y estimaciones rápidas por reglas como la solubilidad ESOL."],
               "El manejo de estructuras usa RDKit, una biblioteca opcional (extra `science`). Sin ella siguen funcionando fórmula, masa y estequiometría, y las demás herramientas indican qué biblioteca falta. Un modelo QSAR vale lo que su conjunto de entrenamiento: lee el error de validación cruzada, no el ajuste del entrenamiento."),
    },
    "spectra-signals": {
        "first": "signal.find_peaks",
        "en": ("Spectra and signals", "Filter, find peaks, correct baselines and transform spectra and time signals.",
               "Choose the x and y columns of a table (time, wavelength, wavenumber, 2-theta...).",
               ["**Frequency**: amplitude spectrum and Welch power spectral density with a window of your choice, dominant frequencies, spectrogram.",
                "**Clean**: Butterworth low, high, band-pass and band-stop (zero phase), Savitzky-Golay, moving average and median filters; baseline correction (asymmetric least squares, polynomial, rolling minimum); normalisation (min-max, area, SNV, vector).",
                "**Measure**: peak finding with position, height, prominence, FWHM and area; integration between limits; Savitzky-Golay derivatives; noise and signal-to-noise estimates; cross-correlation lag.",
                "**Reshape**: resample to a uniform grid or decimate with anti-aliasing."],
               "Filters run forward and backward so peaks do not shift. Plots are thinned to a sensible number of points; calculations use all of them."),
        "es": ("Espectros y señales", "Filtra, encuentra picos, corrige líneas base y transforma espectros y señales.",
               "Elige las columnas x e y de una tabla (tiempo, longitud de onda, número de onda, 2-theta...).",
               ["**Frecuencia**: espectro de amplitud y densidad espectral de potencia de Welch con la ventana que elijas, frecuencias dominantes, espectrograma.",
                "**Limpiar**: Butterworth pasa-bajos, pasa-altos, pasa-banda y rechaza-banda (fase cero), Savitzky-Golay, medias móviles y filtros de mediana; corrección de línea base (mínimos cuadrados asimétricos, polinómica, mínimo móvil); normalización (min-max, área, SNV, vectorial).",
                "**Medir**: búsqueda de picos con posición, altura, prominencia, FWHM y área; integración entre límites; derivadas de Savitzky-Golay; estimaciones de ruido y relación señal-ruido; retardo por correlación cruzada.",
                "**Remodelar**: remuestrear a una malla uniforme o diezmar con anti-aliasing."],
               "Los filtros corren hacia delante y hacia atrás para que los picos no se desplacen. Los gráficos se reducen a una cantidad razonable de puntos; los cálculos usan todos."),
    },
    "curve-fitting": {
        "first": "fitting.curve_fit",
        "en": ("Curve fitting", "Fit models to measurements with confidence intervals and compare them.",
               "Fit a built-in model or type your own formula in x and named parameters.",
               ["**Model library**: linear, polynomial, exponential decay and rise, bi-exponential, power law, logarithmic, Gaussian, Lorentzian, pseudo-Voigt, logistic, Hill, Michaelis-Menten, Arrhenius, Langmuir, Boltzmann, sine, and `custom`.",
                "**Results**: parameters with standard error and 95% interval, R2, adjusted R2, RMSE, chi-square when you give uncertainties, AIC and BIC, residual plot, fit plot with a confidence band, the correlation of parameters and the fitted formula in LaTeX. Optional bootstrap intervals.",
                "**Compare models** by AIC, BIC and Akaike weights on the same data; **global fits** that share parameters across datasets; **multi-peak fits** started from detected peaks.",
                "**Predict** from a fitted model and build **calibration curves** with inverse prediction, LOD and LOQ."],
               "Bounds and fixed parameters help a stubborn fit; if it does not converge the message says how to improve the starting values."),
        "es": ("Ajuste de curvas", "Ajusta modelos a mediciones con intervalos de confianza y compáralos.",
               "Ajusta un modelo incorporado o escribe tu propia fórmula en x y parámetros con nombre.",
               ["**Biblioteca de modelos**: lineal, polinómico, decaimiento y crecimiento exponencial, biexponencial, ley de potencias, logarítmico, gaussiano, lorentziano, pseudo-Voigt, logístico, Hill, Michaelis-Menten, Arrhenius, Langmuir, Boltzmann, seno y `custom`.",
                "**Resultados**: parámetros con error estándar e intervalo del 95%, R2, R2 ajustado, RMSE, chi-cuadrado si das incertidumbres, AIC y BIC, gráfico de residuos, gráfico del ajuste con banda de confianza, correlación de parámetros y la fórmula ajustada en LaTeX. Intervalos bootstrap opcionales.",
                "**Comparar modelos** por AIC, BIC y pesos de Akaike sobre los mismos datos; **ajustes globales** que comparten parámetros entre conjuntos; **ajustes de varios picos** iniciados desde los picos detectados.",
                "**Predecir** con un modelo ajustado y construir **curvas de calibración** con predicción inversa, LOD y LOQ."],
               "Las cotas y los parámetros fijos ayudan a un ajuste difícil; si no converge, el mensaje indica cómo mejorar los valores iniciales."),
    },
    "instrument-files": {
        "first": "labio.parse_jcamp",
        "en": ("Instrument files", "Read instrument files (JCAMP-DX, mzML, delimited exports, plate readers) into tables.",
               "Upload the file (up to 8 MB) and get a table you can send straight to the other tools.",
               ["**JCAMP-DX** spectra (IR, NMR, UV, MS), including the compressed number formats, with metadata and a plot.",
                "**mzML** mass spectrometry: total ion chromatogram, a table of scans and the spectrum of the scan you choose.",
                "**Delimited exports** with metadata header lines: delimiter, header row, decimal comma, units row and encoding are detected.",
                "**Plate readers**: 96 and 384-well grids (text or .xlsx) turned into a long table with a plate heat map.",
                "**Two-column XY files** such as XRD 2-theta."],
               "Files are read safely: XML with entity or doctype declarations is refused, archives are size-checked and nothing is executed. Other formats can be converted to one of these or read in a notebook."),
        "es": ("Archivos de instrumentos", "Lee archivos de instrumentos (JCAMP-DX, mzML, exportaciones delimitadas, lectores de placas) como tablas.",
               "Sube el archivo (hasta 8 MB) y obtén una tabla que puedes enviar directo a las otras herramientas.",
               ["Espectros **JCAMP-DX** (IR, RMN, UV, MS), incluidos los formatos numéricos comprimidos, con metadatos y gráfico.",
                "Espectrometría de masas **mzML**: cromatograma de ion total, tabla de escaneos y el espectro del escaneo que elijas.",
                "**Exportaciones delimitadas** con líneas de metadatos: se detectan el delimitador, la fila de encabezado, la coma decimal, la fila de unidades y la codificación.",
                "**Lectores de placas**: cuadrículas de 96 y 384 pocillos (texto o .xlsx) convertidas en una tabla larga con un mapa de calor de la placa.",
                "**Archivos XY de dos columnas** como XRD en 2-theta."],
               "Los archivos se leen con seguridad: se rechaza el XML con declaraciones de entidad o doctype, se verifica el tamaño de los archivos comprimidos y nada se ejecuta. Otros formatos se pueden convertir a uno de estos o leer en un notebook."),
    },
}

REPORTS = {
    "en": ("Science reports, sweeps and tracking", "Keep results, repeat them over a range of parameters, and turn them into documents with LaTeX and math.",
           """The **Science** page (in the Analyze group) has four tabs: **Tools**, **History**, **Sweeps** and **Reports**.

## History and tracking

Every successful run is stored with its parameters and result. Open one to reload the form. **Track** saves it as a tracking run of a project: parameters, numeric results as metrics, and `result.json` and `result.tex` as files.

## Sweeps

A sweep runs one tool over a range of one or more numeric parameters: a **grid** (list of values, or linear or logarithmic ranges), or a **Latin hypercube**, **Sobol** or **random** sample with a fixed seed. Choose an output metric to see it plotted against the varied parameter (a line for one axis, a heat map for two).

Two places to run it: **local** (a few bounded processes on the server) or **compute agents** (your own machines, including nodes of a compute pool). An agent takes a point with a lease, runs it on its machine and sends back only numbers; a silent agent loses the lease and the point is leased again. Update the agent so it advertises science support. Cancel at any time.

## Reports

A report is a list of blocks: headings, text (Markdown with `$inline$` and `$$display$$` math), equations in LaTeX, and results from History. Each embedded result carries its tool, parameters and time so the document says how every number was produced. Export as **Markdown**, **LaTeX** (compiles with `amsmath`) or **HTML** (self-contained, math as MathML, no scripts).

Math shows in the page as MathML, which current browsers render natively. Typing LaTeX gives a live preview.
""",
           """Evaluation accounts have caps on points per sweep, saved reports and seconds per run; the page shows them."""),
    "es": ("Informes, barridos y seguimiento de ciencia", "Guarda resultados, repítelos sobre un rango de parámetros y conviértelos en documentos con LaTeX y matemática.",
           """La página **Ciencia** (en el grupo Analizar) tiene cuatro pestañas: **Herramientas**, **Historial**, **Barridos** e **Informes**.

## Historial y seguimiento

Cada ejecución correcta se guarda con sus parámetros y su resultado. Ábrela para recargar el formulario. **Registrar** la guarda como una ejecución de seguimiento de un proyecto: parámetros, resultados numéricos como métricas y `result.json` y `result.tex` como archivos.

## Barridos

Un barrido ejecuta una herramienta sobre un rango de uno o más parámetros numéricos: una **malla** (lista de valores o rangos lineales o logarítmicos), o una muestra de **hipercubo latino**, **Sobol** o **aleatoria** con semilla fija. Elige una métrica de salida para verla graficada contra el parámetro que varía (una línea con un eje, un mapa de calor con dos).

Dos lugares donde correrlo: **local** (unos pocos procesos acotados en el servidor) o **agentes de cómputo** (tus propias máquinas, incluidos los nodos de un pool de cómputo). Un agente toma un punto con un arriendo, lo corre en su máquina y devuelve solo números; un agente que se queda en silencio pierde el arriendo y el punto se arrienda de nuevo. Actualiza el agente para que anuncie soporte de ciencia. Puedes cancelar en cualquier momento.

## Informes

Un informe es una lista de bloques: títulos, texto (Markdown con matemática `$en línea$` y `$$destacada$$`), ecuaciones en LaTeX y resultados del Historial. Cada resultado incrustado lleva su herramienta, parámetros y hora, de modo que el documento dice cómo se obtuvo cada número. Expórtalo como **Markdown**, **LaTeX** (compila con `amsmath`) o **HTML** (autocontenido, matemática en MathML, sin scripts).

La matemática se ve en la página como MathML, que los navegadores actuales muestran de forma nativa. Al escribir LaTeX verás una vista previa en vivo.
""",
           """Las cuentas de evaluación tienen topes de puntos por barrido, informes guardados y segundos por ejecución; la página los muestra."""),
}

OVERVIEW = {
    "en": ("Science tools", "Statistics, symbolic maths, numerical solvers, units, experiment design, molecules, spectra and curve fitting in one workbench.",
           """The **Science** page adds tools for statisticians, mathematicians, physicists and chemists. It changes nothing in the rest of the app: open it from **Analyze**.

Pick an area, pick a tool, fill the form (every field has a **(?)** that explains it, and **Fill example** loads a working case), and run. Results come back as tables, plots, typeset equations and key numbers.

| Area | Guide |
|---|---|
| Statistics | [Statistics](/docs/guides/science/statistics/) |
| Symbolic math | [Symbolic math](/docs/guides/science/symbolic-math/) |
| Numerical solvers | [Numerical solvers](/docs/guides/science/numerical-solvers/) |
| Units and uncertainty | [Units and uncertainty](/docs/guides/science/units-uncertainty/) |
| Design of experiments | [Design of experiments](/docs/guides/science/design-of-experiments/) |
| Molecules | [Molecules](/docs/guides/science/molecules/) |
| Spectra and signals | [Spectra and signals](/docs/guides/science/spectra-signals/) |
| Curve fitting | [Curve fitting](/docs/guides/science/curve-fitting/) |
| Instrument files | [Instrument files](/docs/guides/science/instrument-files/) |

See also [reports, sweeps and tracking](/docs/guides/science/reports-sweeps/).

## Install

The tools run on SciPy, statsmodels and SymPy. Molecule handling and the long tail of units use RDKit and Pint: `pip install "pycaret-server[science]"`. Without them the related tools say which library is missing.

## From a notebook

```python
res = client.science.run("units.convert", values="1, 2.5", from_unit="atm", to_unit="Pa")
res.table()                      # a pandas DataFrame
client.science.describe("stats.ttest")  # parameters, help and an example
```
""", ""),
    "es": ("Herramientas de ciencia", "Estadística, matemática simbólica, solvers numéricos, unidades, diseño de experimentos, moléculas, espectros y ajuste de curvas en un solo banco de trabajo.",
           """La página **Ciencia** agrega herramientas para estadísticos, matemáticos, físicos y químicos. No cambia nada del resto de la app: ábrela desde **Analizar**.

Elige un área, elige una herramienta, completa el formulario (cada campo tiene un **(?)** que lo explica, y **Rellenar ejemplo** carga un caso que funciona) y ejecuta. Los resultados llegan como tablas, gráficos, ecuaciones compuestas y cifras clave.

| Área | Guía |
|---|---|
| Estadística | [Estadística](/docs/guides/science/statistics/) |
| Matemática simbólica | [Matemática simbólica](/docs/guides/science/symbolic-math/) |
| Solvers numéricos | [Solvers numéricos](/docs/guides/science/numerical-solvers/) |
| Unidades e incertidumbre | [Unidades e incertidumbre](/docs/guides/science/units-uncertainty/) |
| Diseño de experimentos | [Diseño de experimentos](/docs/guides/science/design-of-experiments/) |
| Moléculas | [Moléculas](/docs/guides/science/molecules/) |
| Espectros y señales | [Espectros y señales](/docs/guides/science/spectra-signals/) |
| Ajuste de curvas | [Ajuste de curvas](/docs/guides/science/curve-fitting/) |
| Archivos de instrumentos | [Archivos de instrumentos](/docs/guides/science/instrument-files/) |

Mira también [informes, barridos y seguimiento](/docs/guides/science/reports-sweeps/).

## Instalación

Las herramientas corren sobre SciPy, statsmodels y SymPy. El manejo de moléculas y la cola larga de unidades usan RDKit y Pint: `pip install "pycaret-server[science]"`. Sin ellas, las herramientas relacionadas indican qué biblioteca falta.

## Desde un notebook

```python
res = client.science.run("units.convert", values="1, 2.5", from_unit="atm", to_unit="Pa")
res.table()                      # a pandas DataFrame
client.science.describe("stats.ttest")  # parameters, help and an example
```
""", ""),
}


def front(title: str, desc: str) -> str:
    t = title.replace('"', "'")
    d = desc.replace('"', "'")
    return f'---\ntitle: "{t}"\ndescription: "{d}"\nstatus: complete\nupdated: "{UPDATED}"\nlessons: []\n---\n\n'


def write(lang: str, slug: str, text: str) -> None:
    p = ROOT / lang / "guides" / "science" / f"{slug}.mdx"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf8")


for lang in ("en", "es"):
    common = COMMON_EN if lang == "en" else COMMON_ES
    for slug, a in AREAS.items():
        title, desc, intro, bullets, note = a[lang]
        body = front(title, desc) + intro + "\n\n## Tools\n\n" + "\n".join(f"- {b}" for b in bullets)
        body += ("\n\n## Good to know\n\n" if lang == "en" else "\n\n## Conviene saber\n\n") + note + "\n"
        body += common.replace("{first}", a["first"])
        write(lang, slug, body)
    title, desc, text, tail = REPORTS[lang]
    write(lang, "reports-sweeps", front(title, desc) + text + "\n" + tail + "\n")
    title, desc, text, _ = OVERVIEW[lang]
    write(lang, "overview", front(title, desc) + text)
print("ok")
