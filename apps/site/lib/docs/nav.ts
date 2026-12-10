/**
 * Docs navigation: sections and page order. Generated from the sitemap in
 * docs/superpowers/specs/2026-11-21-docs-learning-design.md;
 * edit by hand from now on. Page titles come from each page's frontmatter
 * (per locale); section titles are translated here.
 */
export interface DocsNavSection {
  id: string;
  title: { en: string; es: string };
  /** Page slugs relative to /docs ('' is the docs home). */
  items: string[];
}

export const DOCS_NAV: DocsNavSection[] = [
  {
    id: 'getting-started',
    title: { en: 'Getting started', es: 'Primeros pasos' },
    items: [
      '',
      'getting-started/what-is-mlflow',
      'getting-started/sign-in',
      'getting-started/tour',
      'getting-started/quickstart',
      'getting-started/start-from-a-question',
    ],
  },
  {
    id: 'concepts',
    title: { en: 'Concepts', es: 'Conceptos' },
    items: [
      'concepts/workspaces-and-projects',
      'concepts/data',
      'concepts/pipelines',
      'concepts/runs-and-model-candidates',
      'concepts/models-and-registry',
      'concepts/deployments-and-monitoring',
      'concepts/roles-and-permissions',
    ],
  },
  {
    id: 'guides',
    title: { en: 'Guides', es: 'Guías' },
    items: [
      'guides/data/add-data',
      'guides/data/connections',
      'guides/data/explore',
      'guides/data/classify-images',
      'guides/data/data-doctor',
      'guides/data/classify-text',
      'guides/data/label-and-extract',
      'guides/data/ask-your-documents',
      'guides/data/customers',
      'guides/data/metric-definitions',
      'guides/data/labeling',
      'guides/data/feature-store',
      'guides/pipelines/pipeline-studio',
      'guides/pipelines/templates-and-wizard',
      'guides/pipelines/orchestration',
      'guides/runs/read-a-run',
      'guides/runs/improve-a-model',
      'guides/runs/uplift',
      'guides/runs/import-runs',
      'guides/runs/reports',
      'guides/models/registry',
      'guides/models/responsible-ai',
      'guides/deployments/deploy-and-test',
      'guides/deployments/batch-predictions',
      'guides/deployments/recommender',
      'guides/deployments/scheduled-predictions',
      'guides/deployments/actions-after-prediction',
      'guides/deployments/sheets-and-excel',
      'guides/deployments/model-approvals',
      'guides/deployments/model-monitoring',
      'guides/deployments/test-with-your-data',
      'guides/deployments/serving-runtimes',
      'guides/deployments/rollouts',
      'guides/deployments/async-and-streaming',
      'guides/notebooks-and-analyses',
      'guides/ai-advisor',
      'guides/settings/workspace-settings',
      'guides/settings/integrations-and-automation',
      'guides/service-status',
      'guides/account',
    ],
  },
  {
    id: 'tasks',
    title: { en: 'Machine learning tasks', es: 'Tareas de machine learning' },
    items: [
      'tasks/classification',
      'tasks/regression',
      'tasks/clustering',
      'tasks/anomaly-detection',
      'tasks/time-series',
    ],
  },
  {
    id: 'modeling',
    title: { en: 'Modeling reference', es: 'Referencia de modelado' },
    items: [
      'modeling/preprocessing',
      'modeling/algorithms',
      'modeling/hyperparameters',
      'modeling/cross-validation',
      'modeling/metrics',
    ],
  },
  {
    id: 'training',
    title: { en: 'Training from code', es: 'Entrenamiento desde código' },
    items: [
      'training/cli',
      'training/project-file',
      'training/custom-jobs',
      'training/distributed',
      'training/environments',
      'training/model-packages',
      'training/autologging',
    ],
  },
  {
    id: 'deploy',
    title: { en: 'Deploy anywhere', es: 'Despliega donde quieras' },
    items: [
      'deploy/overview',
      'deploy/docker',
      'deploy/aws',
      'deploy/azure',
      'deploy/gcp',
      'deploy/kubernetes',
      'deploy/download-model',
    ],
  },
  {
    id: 'monitoring',
    title: { en: 'Monitoring', es: 'Monitorización' },
    items: [
      'monitoring/drift-and-alerts',
      'monitoring/retraining',
      'monitoring/real-results',
      'monitoring/check-on-new-data',
      'monitoring/external-models',
      'monitoring/slos-and-load-tests',
    ],
  },
  {
    id: 'model-validation',
    title: { en: 'Model validation', es: 'Validación de modelos' },
    items: [
      'model-validation/validation-report',
      'model-validation/independent-validation',
      'model-validation/reason-codes',
      'model-validation/fairness-at-the-decision',
      'model-validation/evidence-pack',
      'model-validation/audit-log-integrity',
    ],
  },
  {
    id: 'api',
    title: { en: 'REST API', es: 'API REST' },
    items: [
      'api/overview',
      'api/authentication',
      'api/api-keys',
      'api/errors-and-rate-limits',
      'api/pagination-and-idempotency',
      'api/webhooks',
      'api/image-classification',
      'api/text-classification',
      'api/llm-endpoints',
      'api/llm-evaluation',
      'api/finetune',
      'api/prompts',
      'api/llm-tracing',
      'api/track-experiments',
      'api/mlflow-protocol',
    ],
  },
  {
    id: 'mcp',
    title: { en: 'MCP', es: 'MCP' },
    items: [
      'mcp/quickstart',
      'mcp/server',
    ],
  },
  {
    id: 'self-hosting',
    title: { en: 'Self-hosting', es: 'Autoalojamiento' },
    items: [
      'self-hosting/install',
      'self-hosting/configuration',
      'self-hosting/domains-and-tls',
      'self-hosting/backups-and-upgrades',
      'self-hosting/kubernetes',
      'self-hosting/serving-runtimes',
      'self-hosting/platform-admin',
    ],
  },
  {
    id: 'security',
    title: { en: 'Security', es: 'Seguridad' },
    items: [
      'security/overview',
      'security/trust',
      'security/status',
    ],
  },
  {
    id: 'resources',
    title: { en: 'Resources', es: 'Recursos' },
    items: [
      'resources/evaluation-and-license',
      'resources/faq',
      'resources/glossary',
      'resources/changelog',
    ],
  },
];
