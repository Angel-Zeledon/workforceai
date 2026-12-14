# FLOWDOCS: files that still describe the flow bar or the old pipeline parts

Terms: `flow bar|barra de flujo|Review & run|Revisar y ejecutar|Steps in order|Pasos en orden|Explore the data|Explorar los datos` (branch feat/studio-v2-flowstate). Count per file, then the lines.

Now: no step bar on any page. The pipeline page has the steps 1 Data, 2 Columns, 3 Models, 4 Train, 5 Results, 6 Deploy (es: Datos, Columnas, Modelos, Entrenar, Resultados, Desplegar); sidebar pages are histories with "Open in pipeline" / "Abrir en el pipeline". "Review & run" is Train; "Steps in order" is "Transformations in order" / "Transformaciones en orden"; "Explore the data" in the editor is "See the data" / "Ver los datos". Monitor is not a pipeline step: it is in the deployment page. "en" and "es" files come in pairs. questions.yaml is the exam bank (its tests: services/api/tests/test_academy_catalog.py). Screenshots showing the bar need retaking.

## apps/learn/content
- apps/learn/content/courses/foundations/en/data/split-and-validate.mdx (1: lines 31)
- apps/learn/content/courses/foundations/en/monitoring/close-the-loop.mdx (1: lines 33)
- apps/learn/content/courses/foundations/en/navigation/open-the-demo.mdx (2: lines 11,29)
- apps/learn/content/courses/foundations/en/navigation/tour-the-app.mdx (7: lines 3,14,18,28,29,45,50)
- apps/learn/content/courses/foundations/en/pipelines/choose-algorithms.mdx (2: lines 30,40)
- apps/learn/content/courses/foundations/en/pipelines/create-a-pipeline.mdx (3: lines 18,25,28)
- apps/learn/content/courses/foundations/en/pipelines/preprocessing-steps.mdx (3: lines 11,29,31)
- apps/learn/content/courses/foundations/en/pipelines/why-preprocessing.mdx (2: lines 34,35)
- apps/learn/content/courses/foundations/en/training/start-a-run.mdx (3: lines 20,27,29)
- apps/learn/content/courses/foundations/es/data/split-and-validate.mdx (1: lines 32)
- apps/learn/content/courses/foundations/es/monitoring/close-the-loop.mdx (1: lines 34)
- apps/learn/content/courses/foundations/es/navigation/open-the-demo.mdx (2: lines 12,30)
- apps/learn/content/courses/foundations/es/navigation/tour-the-app.mdx (7: lines 4,15,19,29,30,46,51)
- apps/learn/content/courses/foundations/es/pipelines/choose-algorithms.mdx (2: lines 31,41)
- apps/learn/content/courses/foundations/es/pipelines/create-a-pipeline.mdx (3: lines 19,26,29)
- apps/learn/content/courses/foundations/es/pipelines/preprocessing-steps.mdx (3: lines 12,30,32)
- apps/learn/content/courses/foundations/es/pipelines/why-preprocessing.mdx (2: lines 35,36)
- apps/learn/content/courses/foundations/es/training/start-a-run.mdx (3: lines 21,28,30)
- apps/learn/content/lessons/en/craft/ml-workflow.mdx (3: lines 22,103,109)
- apps/learn/content/lessons/en/data/exploratory-data-analysis.mdx (1: lines 116)
- apps/learn/content/lessons/en/features/feature-engineering.mdx (1: lines 23)
- apps/learn/content/lessons/en/features/feature-selection.mdx (1: lines 23)
- apps/learn/content/lessons/en/features/pca.mdx (1: lines 23)
- apps/learn/content/lessons/en/supervised/classification-basics.mdx (1: lines 22)
- apps/learn/content/lessons/es/craft/ml-workflow.mdx (2: lines 23,104)
- apps/learn/content/lessons/es/data/exploratory-data-analysis.mdx (1: lines 117)
- apps/learn/content/lessons/es/features/feature-engineering.mdx (1: lines 24)
- apps/learn/content/lessons/es/features/feature-selection.mdx (1: lines 24)
- apps/learn/content/lessons/es/features/pca.mdx (1: lines 24)
- apps/learn/content/lessons/es/supervised/classification-basics.mdx (1: lines 23)

## apps/site/content
- apps/site/content/docs/en/concepts/pipelines.mdx (3: lines 21,37,51)
- apps/site/content/docs/en/getting-started/quickstart.mdx (2: lines 56,69)
- apps/site/content/docs/en/getting-started/sign-in.mdx (1: lines 100)
- apps/site/content/docs/en/getting-started/tour.mdx (3: lines 3,39,59)
- apps/site/content/docs/en/guides/pipelines/pipeline-studio.mdx (6: lines 50,56,93,95,140,146)
- apps/site/content/docs/en/index.mdx (1: lines 20)
- apps/site/content/docs/en/modeling/preprocessing.mdx (2: lines 15,17)
- apps/site/content/docs/es/concepts/pipelines.mdx (3: lines 22,38,52)
- apps/site/content/docs/es/getting-started/quickstart.mdx (2: lines 57,70)
- apps/site/content/docs/es/getting-started/sign-in.mdx (1: lines 101)
- apps/site/content/docs/es/getting-started/tour.mdx (3: lines 4,40,60)
- apps/site/content/docs/es/guides/pipelines/pipeline-studio.mdx (7: lines 51,57,94,96,139,141,147)
- apps/site/content/docs/es/index.mdx (1: lines 21)
- apps/site/content/docs/es/modeling/preprocessing.mdx (2: lines 16,18)

## services/api/pycaret_server/academy
- services/api/pycaret_server/academy/courses/foundations/questions.yaml (4: lines 55,56,298,299)
